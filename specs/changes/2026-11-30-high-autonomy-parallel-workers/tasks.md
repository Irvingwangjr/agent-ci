# Tasks: High-Autonomy Mode, Git Retry & Parallel Workers

- [x] Decouple high-risk gate from `needs-human` auto-fix freeze and preserve minimal protected paths (`high_risk_paths`)
- [x] Add `TransientGitNetworkError` + 4x exponential retry in `worktree.py` and recovery in both Issue and PR fix paths
- [x] Implement 3-worker parallel `ThreadPoolExecutor`, per-repo `.git` lock, `_state_lock`, `_xcode_lock`, and `--workers` CLI flag
- [x] Switch default models to `gemini-4-neon-medium` and `claude-sonnet-5-5-medium`
- [x] Add unit tests covering transient git retry, PR fix network recovery, and 3-worker barrier parallelism
