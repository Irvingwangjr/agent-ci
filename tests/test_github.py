import json
import subprocess
import unittest
from unittest import mock

from agent_ci.config import DEFAULT_HIGH_RISK_PATHS, match_high_risk_files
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

    def test_list_open_prs_paginates_across_multiple_pages(self):
        gh = GitHubClient()
        page1 = {
            "data": {
                "repository": {
                    "pullRequests": {
                        "pageInfo": {"hasNextPage": True, "endCursor": "cursor-page-1"},
                        "nodes": [{"number": 1}, {"number": 2}],
                    }
                }
            }
        }
        page2 = {
            "data": {
                "repository": {
                    "pullRequests": {
                        "pageInfo": {"hasNextPage": False, "endCursor": "cursor-page-2"},
                        "nodes": [{"number": 3}],
                    }
                }
            }
        }
        proc1 = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout=json.dumps(page1), stderr="")
        proc2 = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout=json.dumps(page2), stderr="")

        with mock.patch("subprocess.run", side_effect=[proc1, proc2]) as mocked_run:
            prs = gh.list_open_prs("Irvingwangjr/agent-ci")

        self.assertEqual([p["number"] for p in prs], [1, 2, 3])
        self.assertEqual(mocked_run.call_count, 2)
        first_cmd = mocked_run.call_args_list[0].args[0]
        second_cmd = mocked_run.call_args_list[1].args[0]
        self.assertNotIn("endCursor=cursor-page-1", first_cmd)
        self.assertIn("endCursor=cursor-page-1", second_cmd)

    def test_list_open_prs_stops_on_repeated_cursor(self):
        gh = GitHubClient()
        loop_page = {
            "data": {
                "repository": {
                    "pullRequests": {
                        "pageInfo": {"hasNextPage": True, "endCursor": "stuck-cursor"},
                        "nodes": [{"number": 42}],
                    }
                }
            }
        }
        proc = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout=json.dumps(loop_page), stderr="")

        with mock.patch("subprocess.run", side_effect=[proc, proc]) as mocked_run:
            prs = gh.list_open_prs("Irvingwangjr/agent-ci")

        self.assertEqual(mocked_run.call_count, 2)
        self.assertEqual([p["number"] for p in prs], [42])

    def test_list_pr_files_paginates_beyond_100_files(self):
        gh = GitHubClient()
        page1 = [{"filename": f"src/file_{i}.py", "status": "modified"} for i in range(100)]
        page2 = [
            {"filename": "src/file_100.py", "status": "modified"},
            {"filename": ".agent-ci.json", "status": "modified"},
        ]
        proc1 = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout=json.dumps(page1), stderr="")
        proc2 = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout=json.dumps(page2), stderr="")

        with mock.patch("subprocess.run", side_effect=[proc1, proc2]) as mocked_run:
            files = gh.list_pr_files("Irvingwangjr/agent-ci", 5, expected_count=102)

        self.assertEqual(mocked_run.call_count, 2)
        self.assertIn("repos/Irvingwangjr/agent-ci/pulls/5/files?per_page=100&page=1", mocked_run.call_args_list[0].args[0])
        self.assertIn("repos/Irvingwangjr/agent-ci/pulls/5/files?per_page=100&page=2", mocked_run.call_args_list[1].args[0])
        self.assertEqual(len(files), 102)
        self.assertIn(".agent-ci.json", files)
        self.assertEqual(match_high_risk_files(files, DEFAULT_HIGH_RISK_PATHS), [".agent-ci.json"])

    def test_list_pr_files_includes_previous_filename_on_rename(self):
        gh = GitHubClient()
        page1 = [
            {
                "filename": "docs/ci.yml",
                "previous_filename": ".github/workflows/ci.yml",
                "status": "renamed",
            }
        ]
        proc1 = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout=json.dumps(page1), stderr="")

        with mock.patch("subprocess.run", return_value=proc1):
            files = gh.list_pr_files("Irvingwangjr/agent-ci", 5, expected_count=1)

        self.assertEqual(files, [".github/workflows/ci.yml", "docs/ci.yml"])
        self.assertEqual(
            match_high_risk_files(files, DEFAULT_HIGH_RISK_PATHS),
            [".github/workflows/ci.yml"],
        )

    def test_list_pr_files_raises_on_incomplete_count(self):
        gh = GitHubClient()
        page1 = [{"filename": "src/a.py", "status": "modified"}]
        proc1 = subprocess.CompletedProcess(args=["gh"], returncode=0, stdout=json.dumps(page1), stderr="")

        with mock.patch("subprocess.run", return_value=proc1):
            with self.assertRaisesRegex(RuntimeError, "incomplete"):
                gh.list_pr_files("Irvingwangjr/agent-ci", 5, expected_count=105)

    def test_list_pr_files_raises_on_gh_error(self):
        gh = GitHubClient()
        fail_proc = subprocess.CompletedProcess(args=["gh"], returncode=1, stdout="", stderr="HTTP 500 Internal Server Error")

        with mock.patch("subprocess.run", return_value=fail_proc):
            with self.assertRaises(RuntimeError):
                gh.list_pr_files("Irvingwangjr/agent-ci", 5)


if __name__ == "__main__":
    unittest.main()
