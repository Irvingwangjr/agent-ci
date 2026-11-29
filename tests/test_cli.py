import contextlib
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from agent_ci import TEMPLATES_DIR, __version__
from agent_ci.cli import main, render_caller_workflow


class TestCli(unittest.TestCase):
    def test_version_subcommand(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = main(["version"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(buf.getvalue()), {"version": __version__})

    def test_agent_ci_script_version(self):
        script = Path(__file__).resolve().parent.parent / "scripts" / "agent-ci"
        proc = subprocess.run(
            [sys.executable, str(script), "version"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0)
        self.assertEqual(proc.stderr, "")
        self.assertEqual(json.loads(proc.stdout), {"version": __version__})

    def test_render_caller_workflow_pins_tag_and_sha(self):
        tpl = (TEMPLATES_DIR / "caller-agent-ci.yml").read_text(encoding="utf-8")
        sha = "a" * 40
        rendered_sha = render_caller_workflow(tpl, "Irvingwangjr/agent-ci", sha)
        self.assertIn(f"uses: Irvingwangjr/agent-ci/.github/workflows/reusable-risk-gate.yml@{sha}", rendered_sha)
        self.assertNotIn("{{CONTROL_REPO}}", rendered_sha)
        self.assertNotIn("{{CONTROL_REF}}", rendered_sha)

        rendered_tag = render_caller_workflow(tpl, "Irvingwangjr/agent-ci", "v0.1.0")
        self.assertIn("uses: Irvingwangjr/agent-ci/.github/workflows/reusable-risk-gate.yml@v0.1.0", rendered_tag)

        with self.assertRaises(ValueError):
            render_caller_workflow(tpl, "Irvingwangjr/agent-ci", "   ")
        with self.assertRaises(ValueError):
            render_caller_workflow(tpl, "Irvingwangjr/agent-ci", "v1\ninjected: true")

    def test_bootstrap_writes_pinned_control_ref_and_warns_on_main(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            repo_dir = tmp_path / "demo"
            repo_dir.mkdir()
            repos_file = tmp_path / "repos.json"

            out_buf = io.StringIO()
            err_buf = io.StringIO()
            with mock.patch("agent_ci.cli.GitHubClient") as mock_gh:
                with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    code = main([
                        "bootstrap",
                        "--repo", "Irvingwangjr/demo",
                        "--local-path", str(repo_dir),
                        "--stack", "python",
                        "--control-ref", "v0.2.0",
                        "--repos-file", str(repos_file),
                    ])
            self.assertEqual(code, 0)
            self.assertEqual(err_buf.getvalue(), "")
            payload = json.loads(out_buf.getvalue())
            self.assertEqual(payload["control_ref"], "v0.2.0")
            wf_text = (repo_dir / ".github" / "workflows" / "agent-ci-risk-gate.yml").read_text(encoding="utf-8")
            self.assertIn("reusable-risk-gate.yml@v0.2.0", wf_text)
            mock_gh.return_value.ensure_labels.assert_called_once_with("Irvingwangjr/demo")

            out_buf2 = io.StringIO()
            err_buf2 = io.StringIO()
            with mock.patch("agent_ci.cli.GitHubClient"):
                with contextlib.redirect_stdout(out_buf2), contextlib.redirect_stderr(err_buf2):
                    code2 = main([
                        "bootstrap",
                        "--repo", "Irvingwangjr/demo",
                        "--local-path", str(repo_dir),
                        "--stack", "python",
                        "--force",
                        "--repos-file", str(repos_file),
                    ])
            self.assertEqual(code2, 0)
            self.assertIn("[WARNING]", err_buf2.getvalue())
            self.assertIn("mutable branch 'main'", err_buf2.getvalue())

    def test_poll_handles_keyboard_interrupt_during_sleep(self):
        out = io.StringIO()
        fake_orch = mock.Mock()
        fake_orch.run_once.return_value = {"events": []}

        @contextlib.contextmanager
        def fake_lock(_path):
            yield True

        with mock.patch("agent_ci.cli.load_watched_repos", return_value=[]), \
             mock.patch("agent_ci.cli.host_lock", side_effect=fake_lock), \
             mock.patch("agent_ci.cli.Orchestrator", return_value=fake_orch), \
             mock.patch("agent_ci.cli.time.sleep", side_effect=KeyboardInterrupt) as mocked_sleep, \
             contextlib.redirect_stdout(out):
            code = main(["poll", "--interval", "15"])

        self.assertEqual(code, 0)
        mocked_sleep.assert_called_once_with(15)
        self.assertIn("[agent-ci] Stopped.", out.getvalue())

    def test_poll_sleeps_after_tick_error_and_stops_on_keyboard_interrupt(self):
        out = io.StringIO()
        err = io.StringIO()

        with mock.patch("agent_ci.cli.load_watched_repos", side_effect=RuntimeError("boom")), \
             mock.patch("agent_ci.cli.time.sleep", side_effect=KeyboardInterrupt) as mocked_sleep, \
             contextlib.redirect_stdout(out), \
             contextlib.redirect_stderr(err):
            code = main(["poll", "--interval", "20"])

        self.assertEqual(code, 0)
        mocked_sleep.assert_called_once_with(20)
        self.assertIn("[agent-ci] Poll error: boom", err.getvalue())
        self.assertIn("[agent-ci] Stopped.", out.getvalue())


if __name__ == "__main__":
    unittest.main()
