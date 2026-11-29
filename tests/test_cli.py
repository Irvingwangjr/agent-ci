import contextlib
import io
import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

from agent_ci import __version__
from agent_ci.cli import main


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
