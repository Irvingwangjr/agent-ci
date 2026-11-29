# Design: Stop Infinite Auto-Review Retry Loop on Error (Issue #7)

## 1. Terminal Review States in `_process_pr()`
- Update `needs_review` in `agent_ci/orchestrator.py`:
  ```python
  needs_review = (
      reviewed_map.get(risk_key) != head_sha
      and checks.review_state not in {"SUCCESS", "FAILURE", "ERROR"}
  )
  ```
- Rationale:
  - `SUCCESS` and `FAILURE` represent completed reviews (`approve` / `request_changes`).
  - `ERROR` represents a terminal reviewer failure or read-only violation escalated to `needs-human`.
  - Treating `ERROR` as handled prevents re-runs even if local `state.json` is cleared or moved to another host.
  - Pushing a new commit changes `head_sha` (where `reviewed_map.get(risk_key) != new_sha` and `agy/code-review` status on `new_sha` is `MISSING`), naturally re-enabling review.

## 2. Persist `reviewed_sha` on Review Failures in `_run_auto_review()`
- In `_run_auto_review()`:
  - Inside `if self.worktrees.has_uncommitted_changes(wt):`, set `state.setdefault("reviewed_sha", {})[pr_key] = head_sha` after posting the status, label, and comment.
  - Inside `if not result.ok:`, set `state.setdefault("reviewed_sha", {})[pr_key] = head_sha` after posting the status, label, and comment.
- This ensures subsequent ticks with the same `state` skip `_run_auto_review()` immediately, even if GitHub's `statusCheckRollup` has not yet reflected the `error` status.

## 3. Same-Tick State Synchronization in `_process_pr()`
- Immediately after `rev_event = self._run_auto_review(entry, cfg, pr, state)`:
  - When `rev_event.get("action") in {"review_error", "review_readonly_violation"}`:
    - Set `checks.states[STATUS_CODE_REVIEW] = "ERROR"`.
    - Add `STATUS_CODE_REVIEW` to `checks.failed` if not already present.
    - Add `LABEL_NEEDS_HUMAN` to the local `labels` set so the `if LABEL_NEEDS_HUMAN in labels: return events` guard halts the tick cleanly without entering the automated fix loop.

## 4. Verification Plan
- Add unit tests in `tests/test_orchestrator.py`:
  1. `test_review_error_does_not_rerun_on_subsequent_ticks`: `run_review` returns `ok=False`; two consecutive `_process_pr` calls invoke `run_review` once and `comment_pr` once, and record `state["reviewed_sha"][pr_key] == head_sha`.
  2. `test_review_readonly_violation_does_not_rerun_on_subsequent_ticks`: dirty worktree after `run_review`; two consecutive `_process_pr` calls invoke `run_review` once and `comment_pr` once.
  3. `test_review_error_status_skips_rerun_even_without_local_state`: PR already has `agy/code-review` in `ERROR` state with empty `state={}`; `_process_pr` does not call `run_review`.
  4. `test_review_retries_when_new_commit_pushed_after_error`: after a review error on `sha1`, pushing `sha2` triggers `run_review` again.
