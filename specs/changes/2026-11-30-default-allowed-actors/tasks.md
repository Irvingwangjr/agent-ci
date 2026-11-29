# Tasks: Fail-Closed Default `allowed_actors` and Portable Bootstrap Defaults (Issue #8)

- [x] Draft `proposal.md`, `design.md`, and `tasks.md` under `specs/changes/2026-11-30-default-allowed-actors/`
- [x] Change `RepoConfig.allowed_actors` default and `RepoConfig.from_dict()` fallback to `set()` in `agent_ci/config.py`
- [x] Update `templates/.agent-ci.*.json` to `"allowed_actors": []`
- [x] Enforce fail-closed behavior in `Orchestrator._process_repo()` and `Orchestrator._process_pr()` when `allowed_actors` is empty
- [x] Add empty `allowed_actors` warnings to `cmd_doctor()` and `cmd_status()` in `agent_ci/cli.py`
- [x] Resolve `bootstrap --allowed-actors` via `gh api user --jq .login` and infer `--control-repo` from git remote when omitted
- [x] Add unit tests in `tests/test_config.py`, `tests/test_orchestrator.py`, and `tests/test_cli.py`
- [x] Run `python3 -m unittest discover -s tests -v` and verify all tests pass
