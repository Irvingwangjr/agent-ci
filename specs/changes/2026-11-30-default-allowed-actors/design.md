# Design: Fail-Closed Default `allowed_actors` and Portable Bootstrap Defaults (Issue #8)

## 1. Config Defaults (`agent_ci/config.py`)
- Change `RepoConfig.allowed_actors` field default to `field(default_factory=set)`.
- In `RepoConfig.from_dict(data)`:
  - If `data.get("allowed_actors")` is a `list`, `set`, or `tuple`, normalize to `{a.strip() for a in actors if isinstance(a, str) and a.strip()}`.
  - Otherwise default to `set()`.
- In `load_watched_repos()`:
  - Normalize optional `allowed_actors` override similarly so empty lists/blank entries do not accidentally override with empty/invalid strings.

## 2. Orchestrator Fail-Closed Behavior (`agent_ci/orchestrator.py`)
- In `_process_repo(entry, cfg, state)`:
  - Run `self.sync_local_main(entry, cfg)` as before.
  - Immediately check `if not cfg.allowed_actors: return events` before listing or processing PRs or Issues. This avoids unnecessary GitHub API calls, guarantees fail-closed behavior for both Issues and PRs, and avoids spamming `poll` output with synthetic skip events.
- In `_process_pr(entry, cfg, pr, state)`:
  - Defense in depth: return `events` immediately if `not cfg.allowed_actors` or if `((pr.get("author") or {}).get("login") or "") not in cfg.allowed_actors`.
- In `_maybe_process_issue(...)`:
  - Existing `if author not in cfg.allowed_actors: return None` already fails closed for empty `cfg.allowed_actors`.

## 3. Warnings in `doctor` and `status` (`agent_ci/cli.py`)
- Add optional `--repos-file` (default `DEFAULT_REPOS_FILE`) to `doctor` and `status` subcommands for configurability and testability.
- In `cmd_doctor`:
  - Add `"warnings": []` to the JSON report.
  - For each enabled `WatchedRepo`, call `r.load_repo_config()`; if `not cfg.allowed_actors`, append a warning string naming `r.repo` and explaining fail-closed behavior.
- In `cmd_status`:
  - Include `"allowed_actors": sorted(cfg.allowed_actors)` on each `watched_repos` entry.
  - Add top-level `"warnings": []` (and per-repo `"warning"` field when applicable) for enabled watched repos with empty `allowed_actors`.

## 4. Portable `bootstrap` Defaults (`agent_ci/cli.py` & `templates/`)
- `parse_github_remote_repo(url: str) -> Optional[str]` parses GitHub `owner/repo` from HTTPS (`https://github.com/owner/repo[.git]`), SCP-style SSH (`git@github.com:owner/repo[.git]`), and `ssh://git@github.com/owner/repo[.git]` URLs.
- `infer_control_repo(repo_root: Path = PACKAGE_ROOT) -> Optional[str]` runs `git -C <repo_root> remote get-url origin` and parses the result with `parse_github_remote_repo`.
- In `build_parser()` for `bootstrap`:
  - `--control-repo`: `default=None` (inferred via `infer_control_repo()` if omitted; error exit 1 if unavailable).
  - `--allowed-actors`: `default=None` (resolved via `GitHubClient().get_authenticated_user()` i.e. `gh api user --jq .login` if omitted; error exit 1 if unavailable).
- Update `templates/.agent-ci.{ios,node-xhs,go,python}.json` to `"allowed_actors": []`.
- In `cmd_bootstrap()`:
  - When writing `.agent-ci.json` from the stack template, populate `"allowed_actors": allowed_actors`.
  - Pass `allowed_actors` to `register_watched_repo(...)` so it is persisted in `~/.config/agent-ci/repos.json`.
