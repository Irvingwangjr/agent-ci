"""Isolated git worktree lifecycle management."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterator, Optional

DEFAULT_WORKTREE_ROOT = Path(tempfile.gettempdir()) / "agent-ci-worktrees"


def _slug(value: str) -> str:
    return re.sub(r"[^a-zA-Z0-9._-]+", "-", value).strip("-") or "repo"


def run_git(args: list[str], cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git"] + args,
        cwd=str(cwd),
        text=True,
        capture_output=True,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed in {cwd}: {proc.stderr.strip()}")
    return proc


class WorktreeManager:
    """Creates and always cleans up isolated git worktrees so primary checkouts stay untouched."""

    def __init__(self, root: Path = DEFAULT_WORKTREE_ROOT) -> None:
        self.root = root

    def _cleanup(self, repo_path: Path, wt_path: Path) -> None:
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

        run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", base_branch], cwd=repo_path)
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

        run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", branch_name], cwd=repo_path)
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

        run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", head_branch], cwd=repo_path, check=False)
        run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", commit_sha], cwd=repo_path, check=False)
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
        run_git(args, cwd=wt_path)

    @staticmethod
    def get_changed_files(wt_path: Path, base_ref: str) -> list[str]:
        proc = run_git(["diff", "--name-only", f"{base_ref}...HEAD"], cwd=wt_path)
        return [line.strip() for line in proc.stdout.splitlines() if line.strip()]

    @staticmethod
    def get_current_branch(repo_path: Path) -> str:
        return run_git(["rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_path).stdout.strip()

    @staticmethod
    def fetch_branch(repo_path: Path, branch: str) -> None:
        run_git(["-c", "http.version=HTTP/1.1", "fetch", "origin", branch], cwd=repo_path)

    @staticmethod
    def get_ref_sha(repo_path: Path, ref: str) -> str:
        return run_git(["rev-parse", ref], cwd=repo_path).stdout.strip()

    @staticmethod
    def fast_forward_pull(repo_path: Path, branch: str) -> bool:
        proc = run_git(
            ["-c", "http.version=HTTP/1.1", "pull", "--ff-only", "origin", branch],
            cwd=repo_path,
            check=False,
        )
        return proc.returncode == 0

    @staticmethod
    def hard_reset(repo_path: Path, commit_sha: str) -> None:
        run_git(["reset", "--hard", commit_sha], cwd=repo_path)
