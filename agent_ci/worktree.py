"""Isolated git worktree lifecycle management."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from typing import Dict, Iterator, Optional, Tuple

DEFAULT_WORKTREE_ROOT = Path(tempfile.gettempdir()) / "agent-ci-worktrees"

TRANSIENT_GIT_ERROR_RE = re.compile(
    r"(?i)(empty reply from server|failed to connect|couldn't connect to server|"
    r"connect tunnel failed|http2 framing|connection reset|recv failure|"
    r"operation timed out|tls handshake timeout|ssl_connect|could not resolve host|"
    r"the requested url returned error:\s*5\d\d|\b50[234]\b)"
)


class TransientGitNetworkError(RuntimeError):
    """Raised when git fetch/push fails due to transient network/proxy issues after retries."""


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-") or "repo"


def run_git(
    args: list[str],
    cwd: Path,
    check: bool = True,
    retry_network: bool = False,
    retries: int = 4,
) -> subprocess.CompletedProcess:
    attempts = retries if retry_network else 1
    proc = None
    for attempt in range(attempts):
        proc = subprocess.run(
            ["git"] + args,
            cwd=str(cwd),
            text=True,
            capture_output=True,
        )
        if proc.returncode == 0:
            return proc
        err_text = proc.stderr.strip()
        is_transient = bool(TRANSIENT_GIT_ERROR_RE.search(err_text))
        if retry_network and is_transient and attempt < attempts - 1:
            time.sleep(2 * (2 ** attempt))
            continue
        if check:
            msg = f"git {' '.join(args)} failed in {cwd}: {err_text}"
            if retry_network and is_transient:
                raise TransientGitNetworkError(msg)
            raise RuntimeError(msg)
        return proc
    assert proc is not None
    return proc


class WorktreeManager:
    """Creates and always cleans up isolated git worktrees so primary checkouts stay untouched."""

    def __init__(self, root: Path = DEFAULT_WORKTREE_ROOT) -> None:
        self.root = root
        self._meta_lock = threading.Lock()
        self._repo_locks: Dict[Path, threading.Lock] = {}

    def _repo_lock(self, repo_path: Path) -> threading.Lock:
        resolved = repo_path.resolve()
        with self._meta_lock:
            lock = self._repo_locks.get(resolved)
            if lock is None:
                lock = threading.Lock()
                self._repo_locks[resolved] = lock
            return lock

    def _cleanup(self, repo_path: Path, wt_path: Path) -> None:
        with self._repo_lock(repo_path):
            if wt_path.exists():
                run_git(["worktree", "remove", "--force", str(wt_path)], cwd=repo_path, check=False)
            if wt_path.exists():
                shutil.rmtree(wt_path, ignore_errors=True)
            run_git(["worktree", "prune"], cwd=repo_path, check=False)

    @contextlib.contextmanager
    def checkout_new_branch(
        self,
        repo_path: Path,
        repo_slug: str,
        branch_name: str,
        base_branch: str = "main",
    ) -> Iterator[Path]:
        self.root.mkdir(parents=True, exist_ok=True)
        wt_path = self.root / f"{_slug(repo_slug)}-{_slug(branch_name)}"
        self._cleanup(repo_path, wt_path)

        with self._repo_lock(repo_path):
            run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", base_branch], cwd=repo_path, retry_network=True)
            # Reset local branch if a stale failed attempt left it behind
            run_git(["branch", "-D", branch_name], cwd=repo_path, check=False)
            run_git(
                ["worktree", "add", "-b", branch_name, str(wt_path), f"origin/{base_branch}"],
                cwd=repo_path,
            )
        try:
            yield wt_path
        finally:
            self._cleanup(repo_path, wt_path)

    @contextlib.contextmanager
    def checkout_existing_branch(
        self,
        repo_path: Path,
        repo_slug: str,
        branch_name: str,
    ) -> Iterator[Path]:
        self.root.mkdir(parents=True, exist_ok=True)
        wt_path = self.root / f"{_slug(repo_slug)}-fix-{_slug(branch_name)}"
        self._cleanup(repo_path, wt_path)

        with self._repo_lock(repo_path):
            run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", branch_name], cwd=repo_path, retry_network=True)
            run_git(["branch", "-D", branch_name], cwd=repo_path, check=False)
            run_git(
                ["worktree", "add", "-b", branch_name, str(wt_path), f"origin/{branch_name}"],
                cwd=repo_path,
            )
        try:
            yield wt_path
        finally:
            self._cleanup(repo_path, wt_path)

    @contextlib.contextmanager
    def checkout_detached_sha(
        self,
        repo_path: Path,
        repo_slug: str,
        head_branch: str,
        commit_sha: str,
    ) -> Iterator[Path]:
        self.root.mkdir(parents=True, exist_ok=True)
        wt_path = self.root / f"{_slug(repo_slug)}-review-{commit_sha[:10]}"
        self._cleanup(repo_path, wt_path)

        with self._repo_lock(repo_path):
            run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", head_branch], cwd=repo_path, check=False, retry_network=True)
            run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", commit_sha], cwd=repo_path, check=False, retry_network=True)
            run_git(["worktree", "add", "--detach", str(wt_path), commit_sha], cwd=repo_path)
        try:
            yield wt_path
        finally:
            self._cleanup(repo_path, wt_path)

    @staticmethod
    def has_uncommitted_changes(wt_path: Path) -> bool:
        proc = run_git(["status", "--porcelain"], cwd=wt_path)
        return bool(proc.stdout.strip())

    @staticmethod
    def get_head_sha(wt_path: Path) -> str:
        return run_git(["rev-parse", "HEAD"], cwd=wt_path).stdout.strip()

    @staticmethod
    def commits_ahead(wt_path: Path, base_ref: str) -> int:
        proc = run_git(["rev-list", "--count", f"{base_ref}..HEAD"], cwd=wt_path)
        return int(proc.stdout.strip() or "0")

    @staticmethod
    def push_branch(wt_path: Path, branch_name: str, force_with_lease: bool = False) -> None:
        args = ["-c", "http.version=HTTP/1.1", "push", "-u", "origin", branch_name]
        if force_with_lease:
            args.insert(3, "--force-with-lease")
        run_git(args, cwd=wt_path, retry_network=True)

    @staticmethod
    def get_changed_files(wt_path: Path, base_ref: str) -> list[str]:
        proc = run_git(["diff", "--name-only", "--no-renames", f"{base_ref}...HEAD"], cwd=wt_path)
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]

    @staticmethod
    def get_current_branch(repo_path: Path) -> str:
        return run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_path).stdout.strip()

    @staticmethod
    def fetch_branch(repo_path: Path, branch: str) -> None:
        run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", branch], cwd=repo_path, retry_network=True)

    @staticmethod
    def get_ref_sha(repo_path: Path, ref: str) -> str:
        return run_git(["rev-parse", ref], cwd=repo_path).stdout.strip()

    @staticmethod
    def fast_forward_to_sha(repo_path: Path, commit_sha: str) -> bool:
        proc = run_git(
            ["merge", "--ff-only", commit_sha],
            cwd=repo_path,
            check=False,
        )
        return proc.returncode == 0

    @staticmethod
    def hard_reset(repo_path: Path, commit_sha: str) -> None:
        run_git(["reset", "--hard", commit_sha], cwd=repo_path)

    @staticmethod
    def start_merge_origin_branch(wt_path: Path, base_branch: str) -> Tuple[bool, list[str]]:
        """Fetch origin/<base_branch> and attempt merge; return (clean_merged, conflicted_files)."""
        run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", base_branch], cwd=wt_path, retry_network=True)
        proc = run_git(["merge", f"origin/{base_branch}", "--no-edit"], cwd=wt_path, check=False)
        if proc.returncode == 0:
            return True, []
        u = run_git(["diff", "--name-only", "--diff-filter=U"], cwd=wt_path, check=False)
        conflicted = [line.strip() for line in u.stdout.splitlines() if line.strip()]
        return False, conflicted

    @staticmethod
    def get_progress_snapshot(wt_path: Path, base_ref: str) -> str:
        """Return a bounded read-only summary of commits and working-tree progress for timeout continuation."""
        log_proc = run_git(["log", "--oneline", f"{base_ref}..HEAD"], cwd=wt_path, check=False)
        status_proc = run_git(["status", "--short"], cwd=wt_path, check=False)
        diff_proc = run_git(["diff", "--stat"], cwd=wt_path, check=False)
        commits = (log_proc.stdout or "").strip() or "(none yet)"
        status = (status_proc.stdout or "").strip() or "(clean working tree)"
        diff_stat = (diff_proc.stdout or "").strip() or "(no unstaged diff)"
        summary = (
            f"### Existing Commits Ahead of `{base_ref}`\n```\n{commits[:1200]}\n```\n\n"
            f"### Working Tree (`git status --short`)\n```\n{status[:1200]}\n```\n\n"
            f"### Unstaged Diff Stat (`git diff --stat`)\n```\n{diff_stat[:1200]}\n```"
        )
        return summary[:4000]
