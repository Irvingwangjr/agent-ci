# Tasks: Strict Actor Filtering for Review Threads and PRs (Issue #6)

- [x] Add `trusted_bots: Set[str]` (default empty) to `RepoConfig` and `RepoConfig.from_dict()` in `agent_ci/config.py`.
- [x] Update `Orchestrator._extract_unresolved_threads()` in `agent_ci/orchestrator.py` to filter comments per-comment against `cfg.allowed_actors | cfg.trusted_bots` and remove implicit `[bot]` trust.
- [x] Add `pr_author not in cfg.allowed_actors` guard at the entry of `Orchestrator._process_pr()` in `agent_ci/orchestrator.py`.
- [x] Add unit tests in `tests/test_config.py` for `trusted_bots` default and explicit configuration.
- [x] Add unit tests in `tests/test_orchestrator.py` verifying:
  - External user replies in an owner's review thread do not appear in the fix prompt.
  - Bot-only review threads do not trigger fix rounds by default, while explicitly configured `trusted_bots` do (and still strip external replies).
  - PRs authored by non-allowed actors are skipped before risk gate, review, fix, or merge.
- [x] Run `python3 -m unittest discover -s tests -v` and confirm all tests pass.
