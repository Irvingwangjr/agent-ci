# Design: Timeout Continuation Loop

## Timeout Detection (`agent_ci/agy_runner.py`)
`is_timeout_error(result: AgyExecutionResult) -> bool` returns `True` when:
- `not result.ok`
- `not is_quota_or_capacity_error(result)` (quota fallback takes precedence)
- Either `result.status.upper() == "TIMEOUT"` OR `TIMEOUT_ERROR_RE` (`\bprint timeout after\b|\btimed out\b`, case-insensitive) matches `result.error` or `result.stderr`.

## Worktree Progress Snapshot (`agent_ci/worktree.py`)
`WorktreeManager.get_progress_snapshot(wt_path, base_ref)` runs read-only git commands (`log --oneline <base_ref>..HEAD`, `status --short`, `diff --stat`) with `check=False` and returns a bounded summary (<= 4000 chars) so continuation turns see all prior work without hitting prompt limits.

## Continuation Loop (`agent_ci/orchestrator.py`)
`_run_dev_with_continuations(prompt, wt, cfg, base_ref)` executes `self.agy.run_dev(...)` up to `1 + max(0, cfg.max_timeout_continuations)` attempts inside the active worktree context:
- If `res.ok` or `not is_timeout_error(res)`: return immediately.
- If `is_timeout_error(res)` and budget remains: build a continuation prompt combining the original prompt with `get_progress_snapshot(wt, base_ref)` and clear instructions to keep existing work, finish only remaining items, make incremental commits, run local checks, and return structured JSON.
- If all attempts time out: return the last failed `AgyExecutionResult` so the caller escalates to `needs-human` with the timeout reason.
