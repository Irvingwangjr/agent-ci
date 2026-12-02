# Tasks: `Depends on: #N` Gating

- [x] Add `GitHubClient.is_issue_closed()` in `agent_ci/github.py`
- [x] Add `parse_issue_dependencies()` and `_has_unmet_dependencies()` in `agent_ci/orchestrator.py`
- [x] Wire into `run_once`, `_is_issue_eligible`, and `_maybe_process_issue`
- [x] Add unit tests in `tests/test_orchestrator.py`
- [x] Run full `python3 -m unittest discover -s tests -v`
