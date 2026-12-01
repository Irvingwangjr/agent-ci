# Design: Optional `watch_roots` Auto-Discovery for Personal GitHub Repos (Issue #24)

## 1. Discovery Schema (`~/.config/agent-ci/discovery.json`)
```json
{
  "watch_roots": ["/path/to/workspace"],
  "allowed_owners": ["owner1"],
  "default_models": {
    "dev": ["gemini-4-neon-medium", "gemini-4-carbon-high", "claude-sonnet-5-5-medium"],
    "review": ["claude-sonnet-5-5-medium", "gemini-4-neon-medium", "claude-opus-5-5-high"]
  },
  "default_high_risk_paths": [],
  "exclude_repos": ["owner1/archived-repo"]
}
```
- `watch_roots` (`list[str]`): Directories whose immediate children (depth 1) are inspected. Supports `~` expansion. Non-existent or non-directory roots are skipped silently.
- `allowed_owners` (`list[str]`): Required allowlist of GitHub owner logins (matched case-insensitively). If missing or empty, discovery returns `[]` (fail closed).
- `default_models` (`dict`, optional): Optional `dev` and `review` model overrides applied to discovered repos.
- `default_high_risk_paths` (`list[str]`, optional): When present as a list, sets `high_risk_paths_override = list(default_high_risk_paths)` on discovered repos.
- `exclude_repos` (`list[str]`, optional): Case-insensitive `owner/repo` slugs to skip during discovery.

## 2. Strict GitHub Remote Parsing (`agent_ci/config.py`)
`parse_github_remote_repo(url: str) -> Optional[str]` matches only anchored `github.com` URLs:
- `https://github.com/<owner>/<repo>[.git][/]`
- `git@github.com:<owner>/<repo>[.git][/]`
- `ssh://git@github.com/<owner>/<repo>[.git][/]`

Any non-`github.com` host (e.g., `code.byted.org`, `gitlab.com`, enterprise GitHub domains, lookalike hosts such as `evil-github.com`) or malformed path returns `None`. `agent_ci/cli.py` imports and reuses this helper.

## 3. Local Discovery Flow (`discover_watched_repos`)
1. Load `discovery_file`; if absent, unreadable, not a dict, or missing non-empty `watch_roots` / `allowed_owners`, return `[]`.
2. For each root in `watch_roots`:
   - Expand `~` and resolve path; skip if it does not exist or is not a directory.
   - Iterate immediate children in sorted name order.
   - Skip hidden directories (`name.startswith(".")`), non-directories, and directories without `.git`.
   - Run `git -C <dir> remote get-url origin` with `timeout=5` (local git config read only, zero network calls). Skip on failure or timeout.
   - Parse remote URL via `parse_github_remote_repo()`. Reject if `None`.
   - Split into `owner, repo_name`; reject if `owner.lower()` is not in `allowed_owners`.
   - Skip if `owner/repo` (case-insensitive) is in `exclude_repos` or already seen (by case-insensitive slug or resolved path).
   - Construct `WatchedRepo` with:
     - `enabled=True`
     - `allowed_actors_override={owner}`
     - `dev_model_override=default_models.get("dev")`
     - `review_model_override=default_models.get("review")`
     - `high_risk_paths_override=list(default_high_risk_paths)` when `"default_high_risk_paths"` is present as a list
     - `discovered=True`

## 4. Merging & Precedence (`load_watched_repos`)
- Signature: `load_watched_repos(repos_file: Path = DEFAULT_REPOS_FILE, discovery_file: Optional[Path] = None) -> List[WatchedRepo]`.
- Resolution of `discovery_file` when omitted (`None`):
  - If `repos_file == DEFAULT_REPOS_FILE`, use `DEFAULT_DISCOVERY_FILE`.
  - Otherwise, use `repos_file.parent / "discovery.json"` so isolated temp directories in tests or custom `--repos-file` invocations do not accidentally read `~/.config/agent-ci/discovery.json`.
- Load explicit entries from `repos_file` first and track `seen_repos` (case-insensitive `owner/repo`) and `seen_paths` (resolved `local_path`).
- Append discovered entries only if neither their case-insensitive `repo` slug nor their resolved `local_path` is already present in explicit entries. Thus explicit `repos.json` entries (including `"enabled": false`) always take precedence.

## 5. CLI Visibility (`agent_ci/cli.py`)
- `cmd_status` and `cmd_doctor` call `load_watched_repos(repos_file)` and automatically reflect merged repos.
- `cmd_doctor` reports `discovery_file` path alongside `watched_repos_file`.
- `cmd_status` includes `"discovered": r.discovered` on each watched repo entry.
