# Tasks: Stop Infinite Auto-Review Retry Loop on Error (Issue #7)

- [x] Draft `proposal.md`, `design.md`, and `tasks.md` under `specs/changes/2026-11-30-review-error-loop/`
- [x] Update `_process_pr()` in `agent_ci/orchestrator.py` to treat `ERROR` as handled in `needs_review` and sync local `checks`/`labels` on review error
- [x] Update `_run_auto_review()` in `agent_ci/orchestrator.py` to record `state["reviewed_sha"][pr_key] = head_sha` on `review_error` and `review_readonly_violation`
- [x] Add unit tests in `tests/test_orchestrator.py` covering review error, read-only violation, `ERROR` status without local state, and retry on new commit
- [x] Run `python3 -m unittest discover -s tests -v` and verify all tests pass
