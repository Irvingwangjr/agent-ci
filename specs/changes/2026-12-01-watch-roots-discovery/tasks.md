# Tasks: Optional `watch_roots` Auto-Discovery for Personal GitHub Repos (Issue #24)

- [x] Draft `proposal.md`, `design.md`, and `tasks.md` under `specs/changes/2026-12-01-watch-roots-discovery/`
- [x] Add `DEFAULT_DISCOVERY_FILE`, strict `parse_github_remote_repo()`, `discover_watched_repos()`, and merged `load_watched_repos()` in `agent_ci/config.py`
- [x] Reuse strict `parse_github_remote_repo()` and reflect merged repos / discovery metadata in `agent_ci/cli.py`
- [x] Add unit tests in `tests/test_config.py` and `tests/test_cli.py` covering discovery, security guardrails, precedence, exclusions, and CLI status/doctor
- [x] Run `python3 -m unittest discover -s tests -v` and verify 100% pass rate
