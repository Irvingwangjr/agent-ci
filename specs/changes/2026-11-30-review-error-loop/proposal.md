# Proposal: Stop Infinite Auto-Review Retry Loop on Error (Issue #7)

## Why
When `Orchestrator._run_auto_review()` fails (`result.ok == False`) or detects a read-only worktree violation (`has_uncommitted_changes(wt)`), it sets the `agy/code-review` commit status to `error`, adds `needs-human`, and posts a failure comment on the PR, but does **not** record `head_sha` in `state["reviewed_sha"]`.

In `_process_pr()`:
```python
needs_review = (
    reviewed_map.get(risk_key) != head_sha
    and checks.review_state not in {"SUCCESS", "FAILURE"}
)
```
Because `"ERROR"` is not in the terminal set and the review check runs before the `needs-human` hard stop, the same commit SHA re-runs LLM review and posts another failure comment on every poll tick (default 60s), causing comment spam and wasted LLM quota.

## What Changes
1. Record `state["reviewed_sha"][pr_key] = head_sha` in `_run_auto_review()` on both `review_error` (`not result.ok`) and `review_readonly_violation` paths.
2. Treat `checks.review_state == "ERROR"` as already handled in `_process_pr()` (`checks.review_state not in {"SUCCESS", "FAILURE", "ERROR"}`), so even with an empty/reset local state file, an errored review is not automatically re-run for the same SHA.
3. Synchronize local `checks` (`STATUS_CODE_REVIEW = "ERROR"`) and `labels` (`LABEL_NEEDS_HUMAN`) immediately in `_process_pr()` when `_run_auto_review()` returns `review_error` or `review_readonly_violation` so the same tick stops at the `needs-human` gate instead of falling through to automated fix rounds.
4. Add unit tests verifying that failed reviews and read-only violations do not re-run or spam comments on subsequent ticks, that `ERROR` commit status skips re-review without local state, and that pushing a new commit triggers review again.

## Non-Goals
- No automatic retry/backoff mechanism for failed reviews on the same SHA; humans retry by pushing a new commit or clearing state/status.
- No changes to external dependencies or high-risk path guardrails.
