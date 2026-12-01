# Proposal: Optional `watch_roots` Auto-Discovery for Personal GitHub Repos (Issue #24)

## Why
Currently, every local repository must be manually registered in `~/.config/agent-ci/repos.json` before `agent-ci` watches it. When creating new personal GitHub repositories under a dedicated local workspace directory, forgetting to register them prevents automated Issue -> Dev -> Review workflows from running.

At the same time, developers often keep corporate repositories (e.g., hosted on internal GitLab/GitHub Enterprise instances) or third-party clones on the same machine. Auto-discovery MUST be strictly opt-in, zero-network, and fail-closed so corporate or unauthorized repositories are never touched.

## What Changes
1. **Discovery Configuration (`~/.config/agent-ci/discovery.json`)**:
   - Introduce `DEFAULT_DISCOVERY_FILE = DEFAULT_CONFIG_DIR / "discovery.json"` in `agent_ci/config.py`.
   - Support an optional JSON schema with `watch_roots`, `allowed_owners`, `default_models`, `default_high_risk_paths`, and `exclude_repos`.
   - When `discovery.json` is absent or `watch_roots` / `allowed_owners` is empty, auto-discovery is a complete no-op (100% backwards-compatible).
2. **Strict Local Auto-Discovery & Merging (`agent_ci/config.py`)**:
   - Add `parse_github_remote_repo()` with strict anchored matching limited exclusively to `github.com` HTTPS and SSH remotes.
   - Add `discover_watched_repos(discovery_file=DEFAULT_DISCOVERY_FILE)` scanning immediate child directories (depth 1, skipping hidden directories) of each existing path in `watch_roots`, reading local `git remote get-url origin` with a short timeout and zero network calls.
   - Enforce hard security guardrails: reject non-`github.com` hosts, reject owners outside `allowed_owners` (case-insensitive), skip `exclude_repos` (case-insensitive), and ensure explicit entries in `repos.json` always take precedence (including `"enabled": false` to mute a discovered repo).
   - Merge discovered repos inside `load_watched_repos()`, defaulting `discovery_file` to `repos_file.parent / "discovery.json"` when a custom `repos_file` is supplied so isolated test directories remain clean.
3. **CLI Integration (`agent_ci/cli.py`)**:
   - Reuse the strict `parse_github_remote_repo` helper from `agent_ci.config`.
   - Reflect merged watched repos cleanly in `agent-ci status` and `agent-ci doctor` (including discovery metadata).
4. **Unit Tests (`tests/test_config.py`, `tests/test_cli.py`)**:
   - Cover missing/empty `discovery.json`, HTTPS/SSH discovery, default overrides, strict rejection of corporate/non-allowed/non-git/hidden/no-origin directories, explicit `repos.json` precedence (including muting), `exclude_repos`, and CLI `status`/`doctor` output.

## Non-Goals
- No external dependencies (pure Python 3.9+ standard library only).
- No hardcoded personal usernames, repo names, or local machine paths in repository source code.
- No recursive (depth > 1) directory scanning or network calls during discovery.
- No modifications to `.github/workflows/*`.
