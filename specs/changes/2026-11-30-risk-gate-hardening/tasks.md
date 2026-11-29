# Tasks: Risk Gate Hardening (Issue #5)

- [x] Draft spec (`proposal.md`, `design.md`, `tasks.md`) under `specs/changes/2026-11-30-risk-gate-hardening/`.
- [x] Update `agent_ci/config.py` `DEFAULT_HIGH_RISK_PATHS` to include `.agent-ci.json`, `agents/*`, `AGENTS.md`, `CLAUDE.md`.
- [x] Update `.agent-ci.json` `high_risk_paths` to include `.agent-ci.json`, `agents/*`, `AGENTS.md`, `agent_ci/orchestrator.py`, `agent_ci/config.py`, `agent_ci/worktree.py`, `agent_ci/agy_runner.py`, `scripts/*`.
- [x] Update `agent_ci/worktree.py` `get_changed_files()` to use `git diff --name-only --no-renames`.
- [x] Update `agent_ci/github.py` `PR_GRAPHQL` (`changedFiles`) and implement `GitHubClient.list_pr_files()` with REST pagination, `previous_filename` inclusion, and completeness checks.
- [x] Update `agent_ci/orchestrator.py` `_process_pr()` to use `list_pr_files()` and fail closed on any error/incomplete result.
- [x] Add unit tests covering >100 file pagination, rename old-path matching (REST + local git), `.agent-ci.json` default matching, and fail-closed behavior on fetch failure.
- [x] Run `python3 -m unittest discover -s tests -v` and verify all tests pass.
