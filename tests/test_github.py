import subprocess
import unittest
from unittest import mock

from agent_ci.github import TRANSIENT_GH_ERROR_RE, GitHubClient


class TestGitHubClient(unittest.TestCase):
    def test_transient_regex_matches_real_5xx_not_issue_numbers(self):
        self.assertIsNotNone(TRANSIENT_GH_ERROR_RE.search("non-200 OK status code: 504 Gateway Timeout"))
        self.assertIsNotNone(TRANSIENT_GH_ERROR_RE.search("HTTP 502 Bad Gateway"))
        self.assertIsNotNone(TRANSIENT_GH_ERROR_RE.search("unexpected EOF"))
        # Must NOT match issue #1502 or SHA containing 503
        self.assertIsNone(TRANSIENT_GH_ERROR_RE.search("HTTP 404 Not Found: repos/o/r/issues/1502/labels"))
        self.assertIsNone(TRANSIENT_GH_ERROR_RE.search("commit abc503def already merged"))

    def test_run_gh_does_not_retry_non_idempotent_by_default(self):
        gh = GitHubClient()
        fail_proc = subprocess.CompletedProcess(
            args=["gh"], returncode=1, stdout="", stderr="non-200 OK status code: 504 Gateway Timeout"
        )
        with mock.patch("subprocess.run", return_value=fail_proc) as mocked_run, \
             mock.patch("time.sleep"):
            with self.assertRaises(RuntimeError):
                gh.run_gh(["pr", "comment", "1", "--body", "hi"])
            self.assertEqual(mocked_run.call_count, 1)

    def test_run_gh_retries_idempotent_calls_on_504(self):
        gh = GitHubClient()
        fail_proc = subprocess.CompletedProcess(
            args=["gh"], returncode=1, stdout="", stderr="non-200 OK status code: 504 Gateway Timeout"
        )
        ok_proc = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout='{"ok":true}', stderr="")
        with mock.patch("subprocess.run", side_effect=[fail_proc, ok_proc]) as mocked_run, \
             mock.patch("time.sleep"):
            out = gh.run_gh(["api", "user"], retry_transient=True)
            self.assertEqual(out, '{"ok":true}')
            self.assertEqual(mocked_run.call_count, 2)


if __name__ == "__main__":
    unittest.main()
