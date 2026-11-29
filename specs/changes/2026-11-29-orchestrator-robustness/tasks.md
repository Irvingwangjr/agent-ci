# Tasks: Orchestrator Robustness Fixes (Issue #10)

- [x] Draft `proposal.md`, `design.md`, and `tasks.md` under `specs/changes/2026-11-29-orchestrator-robustness/`
- [x] Move `create_pr` / `set_commit_status` / `comment_issue` inside `_maybe_process_issue()` exception handler
- [x] Validate self-heal `ok` / `ready` result in `_maybe_process_issue()` and preserve first-round `pr_title` / `pr_body` fallback
- [x] Only resolve threads listed in `addressed_threads` inside `_maybe_run_fix_round()`
- [x] Sync local `checks` after setting `agy/risk-gate` status in `_process_pr()`
- [x] Add cursor pagination to `PR_GRAPHQL` and `GitHubClient.list_open_prs()`
- [x] Catch `KeyboardInterrupt` across `time.sleep(interval)` in `cmd_poll()`
- [x] Add unit tests covering all 6 fixes across `tests/test_orchestrator.py`, `tests/test_github.py`, and `tests/test_cli.py`
- [x] Run `python3 -m unittest discover -s tests -v` and verify all tests pass
