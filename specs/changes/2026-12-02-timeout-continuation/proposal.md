# Proposal: Timeout Continuation & Checkpoint Preservation for Large Dev Tasks

## Why
Large feature issues (e.g., multi-screen iOS milestones with SwiftData migrations, engines, UI, 5-locale strings, and visual QA) can exceed a single `agy --print-timeout` turn (previously defaulting to 20 minutes). Currently, when `agy -p` returns a timeout error (`print timeout after ...` or `TIMEOUT`), `agent-ci` exits the worktree context, deletes all partial edits/commits, and immediately adds `needs-human` — discarding 20+ minutes of work.

## What Changes
1. Add `is_timeout_error(result)` in `agent_ci/agy_runner.py` to reliably detect `TIMEOUT` status and `print timeout after ...` / `timed out` failures (distinct from quota/capacity errors).
2. Add `max_timeout_continuations` (default `3`, configured via `timeouts.max_continuations`) and raise default `dev_timeout_seconds` from `1200` to `1800` (and `2400` in `templates/.agent-ci.ios.json`).
3. Add `WorktreeManager.get_progress_snapshot(wt_path, base_ref)` in `agent_ci/worktree.py` to summarize existing commits, working-tree status, and diff stats without mutating git state.
4. Add `_run_dev_with_continuations()` in `agent_ci/orchestrator.py` for both issue development and PR fix rounds: on timeout, stay inside the same worktree and automatically continue with a fresh turn summarizing preserved progress (up to `max_timeout_continuations` extra turns).
5. Encourage incremental `git commit` checkpoints per sub-milestone in `build_dev_issue_prompt`.

## Non-Goals
- Changing `agy` CLI internals or using stateful `--conversation` resume (a fresh continuation turn in the same worktree avoids bloated context while seeing every file and commit on disk).
- Modifying read-only `ci-reviewer` timeouts or retry semantics.
