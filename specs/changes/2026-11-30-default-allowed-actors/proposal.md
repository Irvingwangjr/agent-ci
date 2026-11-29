# Proposal: Fail-Closed Default `allowed_actors` and Portable Bootstrap Defaults (Issue #8)

## Why
Currently, `agent_ci/config.py` hardcodes `RepoConfig.allowed_actors` and `RepoConfig.from_dict()` fallback to `{"Irvingwangjr"}`, `agent_ci/cli.py` hardcodes `bootstrap --allowed-actors` to `["Irvingwangjr"]` and `--control-repo` to `"Irvingwangjr/agent-ci"`, and `templates/.agent-ci.*.json` hardcode `"allowed_actors": ["Irvingwangjr"]`.

Because `agent-ci` is a public repository:
1. Any third party who forks or installs `agent-ci` and omits `allowed_actors` in a repo's `.agent-ci.json` would have their worker silently trust and execute Issues authored by a hardcoded personal GitHub account.
2. Hardcoding a personal GitHub username/repo in core runtime code and templates conflicts with `AGENTS.md` Rule 3 (Zero Secrets / personal repo info in public repository).

## What Changes
1. **Fail-Closed `RepoConfig.allowed_actors`**:
   - Change `RepoConfig.allowed_actors` default and `RepoConfig.from_dict()` fallback from `{"Irvingwangjr"}` to `set()` (empty set).
   - Update `templates/.agent-ci.*.json` to `"allowed_actors": []` so copied templates fail closed until configured.
   - Keep this repository's own `.agent-ci.json` explicit `allowed_actors` unchanged.
2. **Orchestrator Fail-Closed Guard**:
   - When `cfg.allowed_actors` is empty, skip all Issue and PR processing in `_process_repo()` and `_process_pr()` (fail closed).
3. **Diagnostic Warnings in `doctor` and `status`**:
   - Report clear warnings in `agent-ci doctor` and `agent-ci status` JSON output whenever an enabled watched repo resolves to an empty `allowed_actors` set.
4. **Portable `bootstrap` Defaults**:
   - When `--allowed-actors` is omitted, resolve the currently authenticated GitHub user via `gh api user --jq .login` (`GitHubClient.get_authenticated_user()`) and persist it to `repos.json` (and the generated `.agent-ci.json`).
   - When `--control-repo` is omitted, infer `owner/repo` from the `agent-ci` checkout's `origin` git remote; exit with an error if it cannot be inferred.

## Non-Goals
- No external dependencies (pure Python 3.9+ stdlib only).
- No changes to `.github/workflows/*` or this repository's own `.agent-ci.json`.
- No changes to `cd.auto_pull_main` behavior (local main fast-forward does not execute untrusted Issue/PR content).
