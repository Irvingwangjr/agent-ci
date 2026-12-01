# Design: High-Autonomy Mode, Git Retry & Parallel Workers

## Concurrency & Locking
- `WorktreeManager._repo_lock(repo_path)`: serializes `.git` metadata operations (`fetch`, `worktree add/remove`, `branch -D`) per repo while `agy` and tests run concurrently across worktrees.
- `Orchestrator._state_lock`: guards all reads/writes to shared `state` dict and `state.json`.
- `Orchestrator._xcode_lock`: serializes `local_checks` exclusively when `cfg.stack == "ios"`.
- `Orchestrator.run_once`: discovers PRs + eligible Issues (capped at `max_workers` new issues per tick), executes tasks concurrently via `ThreadPoolExecutor(max_workers=self.max_workers)`, and runs post-merge `sync_local_main` for any repo that merged.

## Transient Network Recovery
- `run_git(..., retry_network=True, retries=4)` retries matching transient stderr errors (2s, 4s, 8s) and raises `TransientGitNetworkError` when exhausted.
- `_maybe_process_issue`: removes `agent:in-progress` and clears `dispatched_issues[key]` (no `needs-human`).
- `_maybe_run_fix_round`: restores `prev_fix_meta` so next tick retries without consuming a round or freezing on `last_sig`.
