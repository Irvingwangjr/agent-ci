import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from agent_ci.agy_runner import (
    AgyExecutionResult,
    AgyRunner,
    _extract_json_envelope,
    _extract_json_object_from_text,
    is_quota_or_capacity_error,
    is_timeout_error,
)


class TestAgyRunner(unittest.TestCase):
    def test_build_command_dev_vs_readonly(self):
        runner = AgyRunner(agy_bin="/usr/local/bin/agy-us")
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/usr/local/bin/agy-us"):
            dev_cmd = runner.build_command(
                prompt="fix bug",
                agent_name="ci-dev",
                model="gemini-4-neon-high",
                schema_path=Path("/tmp/dev.json"),
                timeout_seconds=600,
                readonly=False,
            )
            rev_cmd = runner.build_command(
                prompt="review diff",
                agent_name="ci-reviewer",
                model="claude-opus-5-5-high",
                schema_path=Path("/tmp/rev.json"),
                timeout_seconds=300,
                readonly=True,
            )
        self.assertIn("--agent", dev_cmd)
        self.assertIn("ci-dev", dev_cmd)
        self.assertIn("--mode", dev_cmd)
        self.assertIn("--dangerously-skip-permissions", dev_cmd)
        self.assertIn("--disable-slash-commands", dev_cmd)
        self.assertNotIn("--sandbox", dev_cmd)

        self.assertIn("--sandbox", rev_cmd)
        self.assertNotIn("--dangerously-skip-permissions", rev_cmd)
        self.assertIn("ci-reviewer", rev_cmd)

    def test_extract_json_envelope_with_noisy_prefix(self):
        raw = "Starting router...\n" + json.dumps({"status": "SUCCESS", "structured_output": {"ok": True}})
        env = _extract_json_envelope(raw)
        self.assertEqual(env["status"], "SUCCESS")
        self.assertEqual(env["structured_output"], {"ok": True})

    def test_run_parses_structured_output(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        fake_stdout = json.dumps({
            "conversation_id": "conv-123",
            "status": "SUCCESS",
            "response": '{"verdict":"approve","summary":"ok","blocking_issues":[],"nits":[]}',
            "structured_output": {
                "verdict": "approve",
                "summary": "LGTM",
                "blocking_issues": [],
                "nits": ["minor naming"],
            },
            "duration_seconds": 3.2,
        })
        fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=fake_stdout, stderr="")
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", return_value=fake_proc):
            res = runner.run_review("review", Path("/tmp"), "claude-opus-5-5-high")
        self.assertTrue(res.ok)
        self.assertEqual(res.conversation_id, "conv-123")
        self.assertEqual(res.structured_output["verdict"], "approve")

    def test_extract_fenced_json_fallback_when_structured_output_omitted(self):
        fenced = 'Task completed.\n\n```json\n{"ready": true, "pr_title": "feat: x", "pr_body": "body", "summary": "done"}\n```\n'
        parsed = _extract_json_object_from_text(fenced)
        self.assertEqual(parsed["ready"], True)
        self.assertEqual(parsed["pr_title"], "feat: x")

        runner = AgyRunner(agy_bin="/bin/echo")
        fake_stdout = json.dumps({
            "conversation_id": "conv-fenced",
            "status": "SUCCESS",
            "response": fenced,
            "duration_seconds": 5.0,
        })
        fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=fake_stdout, stderr="")
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", return_value=fake_proc):
            res = runner.run_dev("impl", Path("/tmp"), "gemini-4-neon-high")
        self.assertTrue(res.ok)
        self.assertEqual(res.structured_output["ready"], True)

    def test_arbitrary_prose_dict_rejected_by_schema_validation(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        fake_stdout = json.dumps({
            "conversation_id": "conv-bad",
            "status": "SUCCESS",
            "response": 'I looked at {"labels": ["agent:ready"]} in the diff and finished.',
            "duration_seconds": 2.0,
        })
        fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=fake_stdout, stderr="")
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", return_value=fake_proc):
            res = runner.run_review("review", Path("/tmp"), "claude-opus-5-5-high")
        self.assertFalse(res.ok)
        self.assertIn("missing required schema keys", res.error)
        self.assertEqual(res.model_used, "claude-opus-5-5-high")

    def test_single_string_model_sets_model_used_and_no_fallback(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        fake_stdout = json.dumps({
            "conversation_id": "conv-single",
            "status": "SUCCESS",
            "structured_output": {
                "verdict": "approve",
                "summary": "LGTM",
                "blocking_issues": [],
                "nits": [],
            },
        })
        fake_proc = subprocess.CompletedProcess(args=[], returncode=0, stdout=fake_stdout, stderr="")
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", return_value=fake_proc) as mocked_run:
            res = runner.run_review("review", Path("/tmp"), "claude-opus-5-5-high")
        self.assertTrue(res.ok)
        self.assertEqual(res.model_used, "claude-opus-5-5-high")
        self.assertEqual(res.attempted_models, ["claude-opus-5-5-high"])
        self.assertEqual(res.fallback_from, "")
        self.assertFalse(res.used_fallback)
        self.assertEqual(mocked_run.call_count, 1)

    def test_fallback_chain_downgrades_on_quota_error(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        quota_fail = subprocess.CompletedProcess(
            args=[],
            returncode=1,
            stdout="",
            stderr="Error 429 RESOURCE_EXHAUSTED: model quota exceeded for claude-opus-5-5-high",
        )
        fallback_ok = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({
                "conversation_id": "conv-fb",
                "status": "SUCCESS",
                "structured_output": {
                    "verdict": "approve",
                    "summary": "Approved via fallback",
                    "blocking_issues": [],
                    "nits": [],
                },
            }),
            stderr="",
        )
        chain = [
            "claude-opus-5-5-high",
            "claude-sonnet-5-5-high",
            "gemini-4-neon-xhigh",
        ]
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", side_effect=[quota_fail, fallback_ok]) as mocked_run:
            res = runner.run_review("review", Path("/tmp"), chain)

        self.assertTrue(res.ok)
        self.assertEqual(res.model_used, "claude-sonnet-5-5-high")
        self.assertEqual(res.attempted_models, ["claude-opus-5-5-high", "claude-sonnet-5-5-high"])
        self.assertEqual(res.fallback_from, "claude-opus-5-5-high")
        self.assertTrue(res.used_fallback)
        self.assertEqual(mocked_run.call_count, 2)
        first_cmd = mocked_run.call_args_list[0].args[0]
        second_cmd = mocked_run.call_args_list[1].args[0]
        self.assertEqual(first_cmd[first_cmd.index("--model") + 1], "claude-opus-5-5-high")
        self.assertEqual(second_cmd[second_cmd.index("--model") + 1], "claude-sonnet-5-5-high")

    def test_no_fallback_on_schema_error(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        bad_schema_proc = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({
                "conversation_id": "conv-schema-err",
                "status": "SUCCESS",
                "response": 'Reviewed quota handling: {"labels": ["agent:ready"]}',
            }),
            stderr="",
        )
        chain = ["claude-opus-5-5-high", "claude-sonnet-5-5-high"]
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", return_value=bad_schema_proc) as mocked_run:
            res = runner.run_review("review", Path("/tmp"), chain)

        self.assertFalse(res.ok)
        self.assertEqual(mocked_run.call_count, 1)
        self.assertEqual(res.model_used, "claude-opus-5-5-high")
        self.assertEqual(res.attempted_models, ["claude-opus-5-5-high"])
        self.assertFalse(res.used_fallback)
        self.assertIn("missing required schema keys", res.error)

    def test_no_fallback_on_prose_only_schema_error_mentioning_quota(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        prose_only_proc = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({
                "conversation_id": "conv-prose-only",
                "status": "SUCCESS",
                "response": (
                    "I reviewed the quota, rate limit, 429, and capacity exhaustion "
                    "handling in agy_runner.py and everything looks good."
                ),
            }),
            stderr="",
        )
        chain = ["claude-opus-5-5-high", "claude-sonnet-5-5-high"]
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", return_value=prose_only_proc) as mocked_run:
            res = runner.run_review("review", Path("/tmp"), chain)

        self.assertFalse(res.ok)
        self.assertEqual(res.structured_output, {})
        self.assertEqual(mocked_run.call_count, 1)
        self.assertEqual(res.model_used, "claude-opus-5-5-high")
        self.assertEqual(res.attempted_models, ["claude-opus-5-5-high"])
        self.assertFalse(res.used_fallback)
        self.assertIn("payload is not a non-empty JSON object", res.error)

    def test_timeout_without_quota_does_not_fallback_but_quota_timeout_does(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        chain = ["gemini-4-neon-high", "gemini-4-carbon-high"]

        plain_timeout = subprocess.TimeoutExpired(cmd=["agy"], timeout=60, output="", stderr="")
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", side_effect=[plain_timeout]) as mocked_run:
            res = runner.run_dev("impl", Path("/tmp"), chain, timeout_seconds=60)
        self.assertFalse(res.ok)
        self.assertEqual(res.status, "TIMEOUT")
        self.assertEqual(mocked_run.call_count, 1)
        self.assertEqual(res.model_used, "gemini-4-neon-high")

        quota_timeout = subprocess.TimeoutExpired(
            cmd=["agy"], timeout=60, output="", stderr="HTTP 429 rate limit exceeded, backing off"
        )
        fallback_ok = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=json.dumps({
                "status": "SUCCESS",
                "structured_output": {
                    "ready": True,
                    "pr_title": "feat: fallback",
                    "pr_body": "body",
                    "summary": "done",
                },
            }),
            stderr="",
        )
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", side_effect=[quota_timeout, fallback_ok]) as mocked_run:
            res2 = runner.run_dev("impl", Path("/tmp"), chain, timeout_seconds=60)
        self.assertTrue(res2.ok)
        self.assertEqual(mocked_run.call_count, 2)
        self.assertEqual(res2.model_used, "gemini-4-carbon-high")
        self.assertEqual(res2.fallback_from, "gemini-4-neon-high")

    def test_full_chain_exhaustion_returns_clear_error(self):
        runner = AgyRunner(agy_bin="/bin/echo")
        chain = [
            "claude-opus-5-5-high",
            "claude-sonnet-5-5-high",
            "gemini-4-neon-xhigh",
        ]
        failures = [
            subprocess.CompletedProcess(args=[], returncode=1, stdout="", stderr="quota exceeded"),
            subprocess.CompletedProcess(
                args=[],
                returncode=0,
                stdout=json.dumps({"status": "ERROR", "error": "429 Too Many Requests"}),
                stderr="",
            ),
            subprocess.CompletedProcess(
                args=[],
                returncode=1,
                stdout="model overloaded: insufficient capacity",
                stderr="",
            ),
        ]
        with mock.patch("agent_ci.agy_runner.resolve_agy_binary", return_value="/bin/echo"), \
             mock.patch("subprocess.run", side_effect=failures) as mocked_run:
            res = runner.run_review("review", Path("/tmp"), chain)

        self.assertFalse(res.ok)
        self.assertEqual(mocked_run.call_count, 3)
        self.assertEqual(res.attempted_models, chain)
        self.assertEqual(res.model_used, "gemini-4-neon-xhigh")
        self.assertEqual(res.fallback_from, "claude-opus-5-5-high")
        self.assertIn("All models in fallback chain exhausted", res.error)
        self.assertIn("claude-opus-5-5-high", res.error)
        self.assertIn("gemini-4-neon-xhigh", res.error)

    def test_is_quota_or_capacity_error_classification(self):
        positive_errors = [
            "Model quota exceeded",
            "insufficient_quota",
            "rate limit reached",
            "rate_limit_error",
            "HTTP 429 Too Many Requests",
            "RESOURCE_EXHAUSTED",
            "Server at capacity",
            "upstream overloaded_error",
            "tokens exhausted",
        ]
        for msg in positive_errors:
            with self.subTest(msg=msg):
                self.assertTrue(
                    is_quota_or_capacity_error(AgyExecutionResult(ok=False, status="ERROR", error=msg))
                )

        negative_cases = [
            AgyExecutionResult(ok=True, status="SUCCESS", error="quota"),
            AgyExecutionResult(ok=False, status="TIMEOUT", error="agy timed out after 480s"),
            AgyExecutionResult(
                ok=False,
                status="SUCCESS",
                structured_output={"labels": ["agent:ready"]},
                raw_response="quota 429 capacity",
                error="agy returned status=SUCCESS with invalid structured_output (missing required schema keys)",
            ),
            AgyExecutionResult(
                ok=False,
                status="SUCCESS",
                structured_output={},
                raw_response="Reviewed quota, rate limit, 429, and capacity logic in prose only",
                error="agy returned status=SUCCESS with invalid structured_output (payload is not a non-empty JSON object)",
            ),
            AgyExecutionResult(ok=False, status="ERROR", error="Failed on issue #429 commit abc429def"),
        ]
        for case in negative_cases:
            with self.subTest(case=case):
                self.assertFalse(is_quota_or_capacity_error(case))

    def test_is_timeout_error_classification(self):
        positives = [
            AgyExecutionResult(
                ok=False,
                status="ERROR",
                error="print timeout after 20m0s with the turn still in progress; the response is partial",
            ),
            AgyExecutionResult(ok=False, status="TIMEOUT", error="agy timed out after 1200s"),
            AgyExecutionResult(ok=False, status="ERROR", stderr="request timed out waiting for tool"),
        ]
        for case in positives:
            with self.subTest(positive=case):
                self.assertTrue(is_timeout_error(case))

        negatives = [
            AgyExecutionResult(ok=True, status="SUCCESS", error="print timeout after 20m0s"),
            AgyExecutionResult(ok=False, status="ERROR", error="quota exceeded; print timeout after 20m0s"),
            AgyExecutionResult(ok=False, status="ERROR", error="syntax error in app.py"),
        ]
        for case in negatives:
            with self.subTest(negative=case):
                self.assertFalse(is_timeout_error(case))


if __name__ == "__main__":
    unittest.main()
