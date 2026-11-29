# Tasks: v1 Unified AGY GitHub CI/CD Pipeline

- [x] Verify `agy` headless CLI flags (`-p`, `--model`, `--output-format json`, `--json-schema`, `--disable-slash-commands`) and `agent.md` custom agent convention
- [x] Initialize `agent-ci` repository structure, `AGENTS.md`, `.gitignore`, and Spec-Driven docs
- [ ] Author native AGY Custom Agents (`agents/ci-dev/agent.md`, `agents/ci-reviewer/agent.md`) and JSON Schemas (`schemas/*.schema.json`)
- [ ] Implement zero-dep Python worker engine (`agent_ci/config.py`, `github.py`, `worktree.py`, `agy_runner.py`, `orchestrator.py`, `cli.py`)
- [ ] Implement portable installer (`scripts/install.sh`, `scripts/uninstall.sh`) supporting macOS LaunchAgent and Linux systemd
- [ ] Implement Reusable GitHub Actions workflows (`.github/workflows/reusable-*.yml` + `ci.yml`) and repo onboarding templates (`templates/*`)
- [ ] Write and pass `unittest` suite covering security allowlist, high-risk guard, retry cap, review formatting, and state transitions
- [ ] Push `Irvingwangjr/agent-ci` (Public) to GitHub, install native agents locally, and run live E2E smoke test (Issue → Auto Dev → PR → Auto Review)
- [ ] Sync `specs/baseline/` and archive completed change proposal
