import subprocess
import unittest
from pathlib import Path
from unittest import mock

from agent_ci.worktree import TRANSIENT_GIT_ERROR_RE, TransientGitNetworkError, run_git


class TestWorktreeGitRetry(unittest.TestCase):
    def test_transient_git_error_regex(self):
        self.assertIsNotNone(TRANSIENT_GIT_ERROR_RE.search("fatal: unable to access '...': Empty reply from server"))
        self.assertIsNotNone(TRANSIENT_GIT_ERROR_RE.search("CONNECT tunnel failed, response 502"))
        self.assertIsNotNone(TRANSIENT_GIT_ERROR_RE.search("Failed to connect to github.com port 443"))
        self.assertIsNone(TRANSIENT_GIT_ERROR_RE.search("error: pathspec 'foo' did not match any file(s)"))

    def test_run_git_retries_transient_network_error_and_succeeds(self):
        fail = subprocess.CompletedProcess(
            args=["git"], returncode=128, stdout="", stderr="fatal: Empty reply from server"
        )
        ok = subprocess.CompletedProcess(args=["git"], returncode=0, stdout="", stderr="")
        with mock.patch("subprocess.run", side_effect=[fail, ok]) as m_run, \
             mock.patch("time.sleep"):
            res = run_git(["fetch", "origin", "main"], cwd=Path("/tmp"), retry_network=True, retries=3)
        self.assertEqual(res.returncode, 0)
        self.assertEqual(m_run.call_count, 2)

    def test_run_git_raises_transient_error_after_exhausting_retries(self):
        fail = subprocess.CompletedProcess(
            args=["git"], returncode=128, stdout="", stderr="fatal: Empty reply from server"
        )
        with mock.patch("subprocess.run", return_value=fail) as m_run, \
             mock.patch("time.sleep"):
            with self.assertRaises(TransientGitNetworkError):
                run_git(["fetch", "origin", "main"], cwd=Path("/tmp"), retry_network=True, retries=3)
        self.assertEqual(m_run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
