# Design: Risk Gate Hardening (Issue #5)

## 1. Paginated PR File Listing (`agent_ci/github.py`)

### GraphQL Query Adjustment
Replace `files(first: 100) { nodes { path } }` in `PR_GRAPHQL` with `changedFiles`.
- Avoids relying on an unpaginated 100-item GraphQL slice.
- Provides the authoritative total file count (`changedFiles: Int`) so the REST fetcher can detect silent truncation (for example, GitHub REST API's 3000-file ceiling).

### `GitHubClient.list_pr_files(repo, pr_number, expected_count=None) -> List[str]`
- Paginates `gh api repos/{repo}/pulls/{pr_number}/files?per_page=100&page={page}` starting at `page = 1` with `retry_transient=True`.
- Validates that each page decodes as a JSON `list` of `dict` entries with non-empty string `filename`.
- For each entry, appends both `previous_filename` (if present and non-empty) and `filename` to the returned list, deduplicated while preserving order.
- Stops when `len(items) < 100`.
- Enforces `max_pages = 30` (3000 files, GitHub's REST ceiling): if page 30 still returns 100 items and `page` advances past 30, raises `RuntimeError` so oversized/truncated PRs fail closed.
- If `expected_count is not None` and `entry_count < expected_count`, raises `RuntimeError` to fail closed on incomplete responses.

## 2. Fail-Closed Risk Gate (`agent_ci/orchestrator.py`)

In `Orchestrator._process_pr()`:
```python
expected_files = pr.get("changedFiles")
risk_fetch_error: Optional[str] = None
try:
    pr_files = self.gh.list_pr_files(
        repo,
        pr_num,
        expected_count=expected_files if isinstance(expected_files, int) else None,
    )
    high_risk_hits = match_high_risk_files(pr_files, cfg.high_risk_paths)
except Exception as exc:
    risk_fetch_error = str(exc)
    high_risk_hits = []

is_high_risk = bool(high_risk_hits) or (risk_fetch_error is not None)
```

Behavior when `risk_fetch_error is not None`:
- When `risk_state_map.get(risk_key) != head_sha or checks.risk_state == "MISSING"`:
  - Sets commit status `agy/risk-gate` to `failure` (`"Risk gate failed closed: could not fetch complete PR file list"`).
  - Updates in-memory `checks` (`FAILURE`, removed from `pending`, added to `failed`) and records `risk_state_map[risk_key] = head_sha` so subsequent ticks on the same SHA do not spam status/comments.
  - If `needs-human` is not yet present: emits `risk_escalate` event (with `error`), adds `needs-human`, removes `agent:auto-merge`, and posts a PR comment explaining the fail-closed decision.
- In step 3 (Graded Auto-Merge), checks `if LABEL_AUTO_MERGE in labels and not is_high_risk:` so even a transient file-fetch failure on a subsequent tick never allows auto-merge.

## 3. Rename-Safe Local Diff (`agent_ci/worktree.py`)

Update `WorktreeManager.get_changed_files()` to pass `--no-renames`:
```python
proc = run_git(["diff", "--name-only", "--no-renames", f"{base_ref}...HEAD"], cwd=wt_path)
```
With `--no-renames`, Git represents a rename as a deletion of the old path and addition of the new path, so both paths are returned and checked by `match_high_risk_files()` before PR creation.

## 4. Protected Path Defaults & Repo Config (`agent_ci/config.py`, `.agent-ci.json`)

- Add `.agent-ci.json`, `agents/*`, `AGENTS.md`, `CLAUDE.md` to `DEFAULT_HIGH_RISK_PATHS`.
- Update `.agent-ci.json` `high_risk_paths` to protect:
  - `.github/workflows/*`
  - `.agent-ci.json`
  - `agents/*`
  - `AGENTS.md`
  - `scripts/*`
  - `agent_ci/github.py`
  - `agent_ci/orchestrator.py`
  - `agent_ci/config.py`
  - `agent_ci/worktree.py`
  - `agent_ci/agy_runner.py`
