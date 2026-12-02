# Tasks: Timeout Continuation

- [x] Add `is_timeout_error` helper in `agent_ci/agy_runner.py`
- [x] Add `max_timeout_continuations` and raise default `dev_timeout_seconds` in `agent_ci/config.py` and iOS template
- [x] Add `WorktreeManager.get_progress_snapshot` in `agent_ci/worktree.py`
- [x] Implement `_run_dev_with_continuations` in `agent_ci/orchestrator.py` and wire into `_maybe_process_issue` & `_maybe_run_fix_round`
- [x] Add unit tests in `tests/test_agy_runner.py`, `tests/test_config.py`, and `tests/test_orchestrator.py`
- [x] Verify `python3 -m unittest discover -s tests -v` passes 100%
