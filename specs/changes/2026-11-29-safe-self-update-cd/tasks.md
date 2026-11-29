# Tasks: Safe Self-Update CD

- [x] Draft proposal & design
- [x] Extend `RepoConfig` with `cd` fields (`cd_auto_pull_main`, `cd_post_pull_verify`, `cd_post_pull_commands`)
- [x] Add git helpers (`get_current_branch`, `get_ref_sha`, `fast_forward_pull`, `hard_reset`) in `agent_ci/worktree.py`
- [x] Implement `sync_local_main` with verification + rollback guard in `agent_ci/orchestrator.py`
- [x] Enable `cd` in `agent-ci/.agent-ci.json` and remove `agy/risk-gate` from branch-protection `required_ci_checks` templates
- [x] Add unit tests for all CD paths (clean update, dirty skip, non-main skip, diverged skip, failed verify rollback)
- [x] Run full unittest suite and verify live CD self-update
