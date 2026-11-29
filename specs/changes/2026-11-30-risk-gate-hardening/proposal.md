# Proposal: Risk Gate Hardening (Issue #5)

## Why
Three gaps in the deterministic high-risk file gate currently allow protected files to slip through into automated merges:
1. **>100 file bypass**: `PR_GRAPHQL` in `agent_ci/github.py` only fetches `files(first: 100)` without pagination. A PR modifying >100 files hides files beyond index 100 from `match_high_risk_files`, allowing protected files to be classified as low-risk.
2. **Rename evasion**: GitHub GraphQL `files.path` and local `WorktreeManager.get_changed_files()` (`git diff --name-only` with default rename detection) only emit the new path. Renaming or moving a protected file such as `.github/workflows/ci.yml` to a non-protected path bypasses high-risk detection.
3. **Unprotected self-configuration**: `local_checks` execute on the host with `shell=True`, yet `.agent-ci.json` (along with agent definitions and rule docs) is not included in `DEFAULT_HIGH_RISK_PATHS`. Additionally, this repository's own `.agent-ci.json` is missing `AGENTS.md`, `agent_ci/worktree.py`, and `scripts/*`.

## What Changes
1. **Full paginated PR file listing with rename support (`agent_ci/github.py`)**:
   - Query `changedFiles` in `PR_GRAPHQL` instead of truncated `files(first: 100)`.
   - Add `GitHubClient.list_pr_files(repo, pr_number, expected_count=None)` using paginated REST calls (`repos/{repo}/pulls/{pr_number}/files?per_page=100&page={page}`) that collect both `previous_filename` and `filename` for every changed file, and raise `RuntimeError` on any API failure, malformed payload, pagination cap overflow, or count mismatch.
2. **Fail-closed risk gate (`agent_ci/orchestrator.py`)**:
   - In `_process_pr()`, fetch the full file list via `self.gh.list_pr_files(...)`.
   - If fetching fails or is incomplete, fail closed: mark `agy/risk-gate` as `failure`, add `needs-human`, remove `agent:auto-merge`, post an explanatory comment, and block auto-merge.
3. **Rename-safe local diff (`agent_ci/worktree.py`)**:
   - Pass `--no-renames` to `git diff --name-only --no-renames <base>...HEAD` in `WorktreeManager.get_changed_files()` so both old and new paths are emitted on renames.
4. **Expanded default and repo high-risk paths (`agent_ci/config.py`, `.agent-ci.json`)**:
   - Add `.agent-ci.json`, `agents/*`, `AGENTS.md`, and `CLAUDE.md` to `DEFAULT_HIGH_RISK_PATHS`.
   - Update `.agent-ci.json` `high_risk_paths` to include `.agent-ci.json`, `agents/*`, `AGENTS.md`, `agent_ci/orchestrator.py`, `agent_ci/config.py`, `agent_ci/worktree.py`, `agent_ci/agy_runner.py`, and `scripts/*` (while retaining `.github/workflows/*` and `agent_ci/github.py`).
5. **Unit test coverage**:
   - Add unit tests for >100 file REST pagination, rename old-path matching (REST `previous_filename` and local `--no-renames`), `.agent-ci.json` default protection, and fail-closed escalation when PR file retrieval fails or is incomplete.

## Non-Goals
- No external dependencies (pure Python 3.9+ stdlib only).
- No changes to `templates/` or branch protection configuration.
