import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from agent_ci.agy_runner import AgyRunner, _extract_json_envelope, _extract_json_object_from_text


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


if __name__ == "__main__":
    unittest.main()
