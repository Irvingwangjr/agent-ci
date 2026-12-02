"""GitHub API and CLI wrapper built strictly on `gh`."""

from __future__ import annotations

import json
import re
import subprocess
import time
import urllib.parse
from typing import Any, Dict, List, Optional, Set, Tuple

from .config import REVIEW_ROUND_MARKER, STANDARD_LABELS

PR_GRAPHQL = """
query($owner: String!, $name: String!, $endCursor: String) {
  repository(owner: $owner, name: $name) {
    pullRequests(states: OPEN, first: 20, after: $endCursor, orderBy: {field: UPDATED_AT, direction: DESC}) {
      pageInfo {
        hasNextPage
        endCursor
      }
      nodes {
        number
        title
        body
        url
        headRefName
        headRefOid
        baseRefName
        isDraft
        mergeable
        mergeStateStatus
        headRepository { nameWithOwner }
        author { login }
        labels(first: 20) { nodes { name } }
        changedFiles
        closingIssuesReferences(first: 10) { nodes { number title } }
        comments(last: 50) {
          nodes {
            body
            author { login }
          }
        }
        reviews(last: 50) {
          nodes {
            body
            state
            author { login }
          }
        }
        commits(last: 1) {
          nodes {
            commit {
              oid
              statusCheckRollup {
                contexts(first: 50) {
                  nodes {
                    __typename
                    ... on CheckRun {
                      name
                      status
                      conclusion
                      detailsUrl
                    }
                    ... on StatusContext {
                      context
                      state
                      description
                    }
                  }
                }
              }
            }
          }
        }
        reviewThreads(first: 50) {
          nodes {
            id
            isResolved
            isOutdated
            path
            line
            comments(first: 10) {
              nodes {
                author { login }
                body
                createdAt
              }
            }
          }
        }
      }
    }
  }
}
"""


def parse_diff_valid_lines(diff_text: str) -> Dict[str, Set[int]]:
    """Return mapping of repo-relative file path -> set of valid RIGHT-side line numbers in the diff."""
    valid: Dict[str, Set[int]] = {}
    current_file: Optional[str] = None
    right_line = 0
    in_hunk = False

    hunk_re = re.compile(r"^@@ -\d+(?:,\d+)? \+(\d+)(?:,\d+)? @@")

    for line in diff_text.splitlines():
        if line.startswith("+++ b/"):
            current_file = line[6:].strip()
            valid.setdefault(current_file, set())
            in_hunk = False
            continue
        if line.startswith("+++ /dev/null"):
            current_file = None
            in_hunk = False
            continue
        if line.startswith("diff --git "):
            in_hunk = False
            continue

        m = hunk_re.match(line)
        if m and current_file is not None:
            right_line = int(m.group(1))
            in_hunk = True
            continue

        if not in_hunk or current_file is None:
            continue

        if line.startswith("+") and not line.startswith("+++"):
            valid[current_file].add(right_line)
            right_line += 1
        elif line.startswith(" "):
            valid[current_file].add(right_line)
            right_line += 1
        elif line.startswith("-"):
            # Deleted line only advances old/left side
            continue
        elif line.startswith("\\"):
            # "\ No newline at end of file"
            continue

    return valid


TRANSIENT_GH_ERROR_RE = re.compile(
    r"(?i)\b(?:http\s+50[234]|status\s+code:\s*50[234]|bad\s+gateway|service\s+unavailable|"
    r"gateway\s+timeout|connection\s+reset|unexpected\s+eof|i/o\s+timeout|tls\s+handshake\s+timeout)\b"
)


class GitHubClient:
    """Thin wrapper over `gh` CLI for GitHub Issues, PRs, Reviews, Statuses, and Merging."""

    def run_gh(
        self,
        args: List[str],
        input_data: Optional[str] = None,
        check: bool = True,
        retry_transient: bool = False,
        retries: int = 3,
    ) -> str:
        """Execute a `gh` command; only retry transient 5xx/network errors when caller marks it idempotent."""
        attempts = retries if retry_transient else 1
        last_proc = None
        for attempt in range(attempts):
            proc = subprocess.run(
                ["gh"] + args,
                input=input_data,
                text=True,
                capture_output=True,
            )
            last_proc = proc
            if proc.returncode == 0:
                return proc.stdout
            if attempt < attempts - 1 and TRANSIENT_GH_ERROR_RE.search(proc.stderr or ""):
                time.sleep(2 * (attempt + 1))
                continue
            break
        if check and last_proc is not None and last_proc.returncode != 0:
            raise RuntimeError(f"gh {' '.join(args)} failed: {last_proc.stderr.strip()}")
        return last_proc.stdout if last_proc is not None else ""

    def get_authenticated_user(self) -> str:
        out = self.run_gh(["api", "user", "--jq", ".login"], retry_transient=True)
        return out.strip()

    def get_repo_info(self, repo: str) -> Dict[str, Any]:
        out = self.run_gh(["api", f"repos/{repo}"], retry_transient=True)
        return json.loads(out)

    def ensure_labels(self, repo: str) -> None:
        for name, color, desc in STANDARD_LABELS:
            self.run_gh([
                "label", "create", name,
                "--repo", repo,
                "--color", color,
                "--description", desc,
                "--force",
            ], retry_transient=True)

    def list_open_issues(self, repo: str, limit: int = 30) -> List[Dict[str, Any]]:
        out = self.run_gh([
            "issue", "list",
            "--repo", repo,
            "--state", "open",
            "--limit", str(limit),
            "--json", "number,title,body,author,labels,url,updatedAt,comments",
        ], retry_transient=True)
        return json.loads(out)

    def is_issue_closed(self, repo: str, issue_number: int) -> bool:
        """Return True only when the issue is confirmed CLOSED (fail-closed False on error)."""
        try:
            out = self.run_gh(
                ["api", f"repos/{repo}/issues/{issue_number}", "--jq", ".state"],
                retry_transient=True,
            )
            return out.strip().upper() == "CLOSED"
        except Exception:
            return False

    def list_open_prs(self, repo: str) -> List[Dict[str, Any]]:
        owner, name = repo.split("/", 1)
        all_prs: List[Dict[str, Any]] = []
        cursor: Optional[str] = None
        seen_cursors: Set[str] = set()
        seen_numbers: Set[int] = set()
        while True:
            args = [
                "api", "graphql",
                "-f", f"query={PR_GRAPHQL}",
                "-f", f"owner={owner}",
                "-f", f"name={name}",
            ]
            if cursor:
                args.extend(["-f", f"endCursor={cursor}"])
            out = self.run_gh(args, retry_transient=True)
            data = json.loads(out)
            pr_conn = data["data"]["repository"]["pullRequests"]
            for node in pr_conn.get("nodes") or []:
                num = node.get("number")
                if num is not None:
                    if num in seen_numbers:
                        continue
                    seen_numbers.add(num)
                all_prs.append(node)
            page_info = pr_conn.get("pageInfo") or {}
            next_cursor = page_info.get("endCursor")
            if not page_info.get("hasNextPage") or not next_cursor or next_cursor in seen_cursors:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
        return all_prs

    def list_pr_files(
        self,
        repo: str,
        pr_number: int,
        expected_count: Optional[int] = None,
    ) -> List[str]:
        """Fetch all changed file paths for a PR via REST pagination, including rename old paths.

        Raises RuntimeError on any API error, malformed payload, or incomplete/truncated list.
        """
        paths: List[str] = []
        seen_paths: Set[str] = set()
        entry_count = 0
        page = 1
        per_page = 100
        max_pages = 30  # GitHub REST /pulls/{n}/files caps at 3000 files

        while True:
            if page > max_pages:
                raise RuntimeError(
                    f"PR #{pr_number} file list exceeded REST pagination limit ({max_pages * per_page} files)"
                )
            out = self.run_gh(
                ["api", f"repos/{repo}/pulls/{pr_number}/files?per_page={per_page}&page={page}"],
                retry_transient=True,
            )
            try:
                items = json.loads(out)
            except Exception as exc:
                raise RuntimeError(f"Failed to parse PR #{pr_number} files page {page}: {exc}") from exc

            if not isinstance(items, list):
                raise RuntimeError(f"Unexpected PR #{pr_number} files response type: {type(items).__name__}")

            for item in items:
                if not isinstance(item, dict):
                    raise RuntimeError(f"Unexpected PR #{pr_number} file entry: {type(item).__name__}")
                entry_count += 1
                filename = item.get("filename")
                prev_filename = item.get("previous_filename")
                if not isinstance(filename, str) or not filename.strip():
                    raise RuntimeError(f"PR #{pr_number} file entry missing valid filename")
                for candidate in (prev_filename, filename):
                    if isinstance(candidate, str) and candidate.strip() and candidate not in seen_paths:
                        seen_paths.add(candidate)
                        paths.append(candidate)

            if len(items) < per_page:
                break
            page += 1

        if expected_count is not None and entry_count < expected_count:
            raise RuntimeError(
                f"PR #{pr_number} file list incomplete: fetched {entry_count}, expected {expected_count}"
            )
        return paths

    def get_pr_diff(self, repo: str, pr_number: int) -> str:
        return self.run_gh(["pr", "diff", str(pr_number), "--repo", repo], retry_transient=True)

    def get_failed_ci_logs(self, repo: str, head_sha: str, max_chars: int = 8000) -> str:
        """Fetch concise failed job logs for workflow runs matching head_sha."""
        try:
            runs_raw = self.run_gh([
                "api", f"repos/{repo}/actions/runs?head_sha={head_sha}&per_page=10",
                "--jq", ".workflow_runs[] | select(.conclusion == \"failure\" or .conclusion == \"timed_out\") | .id",
            ], retry_transient=True)
        except Exception:
            return ""
        run_ids = [line.strip() for line in runs_raw.splitlines() if line.strip()]
        chunks: List[str] = []
        for run_id in run_ids[:3]:
            proc = subprocess.run(
                ["gh", "run", "view", run_id, "--repo", repo, "--log-failed"],
                text=True,
                capture_output=True,
            )
            if proc.stdout.strip():
                chunks.append(f"=== Failed Workflow Run {run_id} ===\n{proc.stdout.strip()[-3500:]}")
        combined = "\n\n".join(chunks)
        return combined[-max_chars:]

    def add_issue_label(self, repo: str, issue_number: int, label: str) -> None:
        self.run_gh(
            ["api", "-X", "POST", f"repos/{repo}/issues/{issue_number}/labels", "--input", "-"],
            input_data=json.dumps({"labels": [label]}),
            retry_transient=True,
        )

    def remove_issue_label(self, repo: str, issue_number: int, label: str) -> None:
        encoded = urllib.parse.quote(label, safe="")
        self.run_gh(
            ["api", "-X", "DELETE", f"repos/{repo}/issues/{issue_number}/labels/{encoded}"],
            check=False,
            retry_transient=True,
        )

    def comment_issue(self, repo: str, issue_number: int, body: str) -> None:
        self.run_gh(["issue", "comment", str(issue_number), "--repo", repo, "--body", body])

    def create_pr(
        self,
        repo: str,
        base: str,
        head: str,
        title: str,
        body: str,
        labels: Optional[List[str]] = None,
    ) -> Tuple[int, str]:
        args = [
            "pr", "create",
            "--repo", repo,
            "--base", base,
            "--head", head,
            "--title", title,
            "--body", body,
        ]
        url = self.run_gh(args).strip().splitlines()[-1].strip()
        m = re.search(r"/pull/(\d+)$", url)
        pr_num = int(m.group(1)) if m else 0
        if pr_num and labels:
            for lbl in labels:
                self.add_pr_label(repo, pr_num, lbl)
        return pr_num, url

    def add_pr_label(self, repo: str, pr_number: int, label: str) -> None:
        self.add_issue_label(repo, pr_number, label)

    def remove_pr_label(self, repo: str, pr_number: int, label: str) -> None:
        self.remove_issue_label(repo, pr_number, label)

    def comment_pr(self, repo: str, pr_number: int, body: str) -> None:
        self.run_gh(["pr", "comment", str(pr_number), "--repo", repo, "--body", body])

    def set_commit_status(
        self,
        repo: str,
        commit_sha: str,
        context: str,
        state: str,
        description: str,
        target_url: Optional[str] = None,
    ) -> None:
        payload: Dict[str, Any] = {
            "state": state,  # error | failure | pending | success
            "context": context,
            "description": description[:140],
        }
        if target_url:
            payload["target_url"] = target_url
        self.run_gh(
            [
                "api", "-X", "POST",
                f"repos/{repo}/statuses/{commit_sha}",
                "--input", "-",
            ],
            input_data=json.dumps(payload),
            retry_transient=True,
        )

    def create_pr_review(
        self,
        repo: str,
        pr_number: int,
        commit_sha: str,
        body: str,
        inline_comments: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Post a COMMENT review with validated inline comments; gracefully fallback on 422."""
        payload: Dict[str, Any] = {
            "commit_id": commit_sha,
            "body": body,
            "event": "COMMENT",
        }
        if inline_comments:
            payload["comments"] = inline_comments

        proc = subprocess.run(
            [
                "gh", "api", "-X", "POST",
                f"repos/{repo}/pulls/{pr_number}/reviews",
                "--input", "-",
            ],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
        )
        if proc.returncode == 0:
            return

        # Fallback: if GitHub rejected an inline line mapping (HTTP 422), post body-only review
        if inline_comments:
            extra = "\n\n#### Findings (fallback from inline comments)\n" + "\n".join(
                f"- `{c['path']}:{c.get('line', 0)}`: {c['body']}" for c in inline_comments
            )
            fallback_payload = {
                "commit_id": commit_sha,
                "body": body + extra,
                "event": "COMMENT",
            }
            self.run_gh(
                [
                    "api", "-X", "POST",
                    f"repos/{repo}/pulls/{pr_number}/reviews",
                    "--input", "-",
                ],
                input_data=json.dumps(fallback_payload),
            )
            return

        raise RuntimeError(f"Failed to post PR review on {repo}#{pr_number}: {proc.stderr.strip()}")

    def reply_and_resolve_thread(self, thread_id: str, reply_body: str) -> None:
        self.run_gh([
            "api", "graphql",
            "-f", "query=mutation($id:ID!,$body:String!){addPullRequestReviewThreadReply(input:{pullRequestReviewThreadId:$id,body:$body}){comment{id}}}",
            "-f", f"id={thread_id}",
            "-f", f"body={reply_body}",
        ], check=False)
        self.run_gh([
            "api", "graphql",
            "-f", "query=mutation($id:ID!){resolveReviewThread(input:{threadId:$id}){thread{isResolved}}}",
            "-f", f"id={thread_id}",
        ], check=False)

    def update_pr_branch(self, repo: str, pr_number: int) -> bool:
        proc = subprocess.run(
            ["gh", "api", "-X", "PUT", f"repos/{repo}/pulls/{pr_number}/update-branch"],
            text=True,
            capture_output=True,
        )
        return proc.returncode == 0

    def merge_pr_squash(self, repo: str, pr_number: int, head_sha: str) -> None:
        self.run_gh([
            "pr", "merge", str(pr_number),
            "--repo", repo,
            "--squash",
            "--delete-branch",
            "--match-head-commit", head_sha,
        ])

    def count_review_rounds(self, pr: Dict[str, Any]) -> int:
        count = 0
        for c in (pr.get("comments") or {}).get("nodes") or []:
            if REVIEW_ROUND_MARKER in (c.get("body") or ""):
                count += 1
        for r in (pr.get("reviews") or {}).get("nodes") or []:
            if REVIEW_ROUND_MARKER in (r.get("body") or ""):
                count += 1
        return count

    def configure_public_governance(
        self,
        repo: str,
        branch: str,
        required_checks: List[str],
        enforce_admins: bool = True,
    ) -> Dict[str, Any]:
        """Configure repo merge settings, labels, and branch protection (Public / Pro repos)."""
        self.run_gh([
            "api", "-X", "PATCH", f"repos/{repo}",
            "-F", "allow_auto_merge=true",
            "-F", "delete_branch_on_merge=true",
            "-F", "allow_squash_merge=true",
        ], check=False)
        self.ensure_labels(repo)
        payload = {
            "required_status_checks": {
                "strict": True,
                "contexts": required_checks,
            },
            "enforce_admins": enforce_admins,
            "required_pull_request_reviews": {
                "dismiss_stale_reviews": True,
                "require_code_owner_reviews": False,
                "required_approving_review_count": 0,
            },
            "restrictions": None,
            "required_linear_history": False,
            "allow_force_pushes": False,
            "allow_deletions": False,
            "required_conversation_resolution": True,
        }
        proc = subprocess.run(
            [
                "gh", "api", "-X", "PUT",
                f"repos/{repo}/branches/{branch}/protection",
                "-H", "Accept: application/vnd.github+json",
                "--input", "-",
            ],
            input=json.dumps(payload),
            text=True,
            capture_output=True,
        )
        if proc.returncode != 0:
            return {"branch_protection_applied": False, "note": proc.stderr.strip()}
        return {"branch_protection_applied": True, "required_checks": required_checks}
