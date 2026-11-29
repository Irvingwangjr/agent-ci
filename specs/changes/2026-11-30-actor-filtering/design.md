# Design: Strict Actor Filtering for Review Threads and PRs (Issue #6)

## 1. Configuration (`agent_ci/config.py`)
- Extend `RepoConfig` with:
  ```python
  trusted_bots: Set[str] = field(default_factory=set)
  ```
- In `RepoConfig.from_dict(data)`:
  - Parse `data.get("trusted_bots")` into a `Set[str]`, keeping only non-empty strings.
  - If omitted, `null`, or not a list/set/tuple, default to `set()`.
  - Filter out empty/whitespace-only entries from `allowed_actors` and `trusted_bots` so missing/null GraphQL `author.login` values can never match.

## 2. Per-Comment Thread Filtering (`agent_ci/orchestrator.py`)
- In `Orchestrator._extract_unresolved_threads(pr, cfg)`:
  - Compute `trusted_authors = cfg.allowed_actors | cfg.trusted_bots`.
  - For each unresolved, non-outdated thread:
    - Iterate over `comments` and keep only comments where `((c.get("author") or {}).get("login") or "") in trusted_authors`.
    - Map each retained comment to `{"author": ..., "body": ...[:800]}`.
    - Append the thread to `unresolved` **only if** `trusted_comments` is non-empty.
- Security properties:
  - External replies inside an owner's thread are dropped before `build_fix_prompt()` is called and never reach the Dev agent.
  - Bot-only threads (e.g., `random-app[bot]`) yield `trusted_comments == []` by default and never trigger fix rounds or perturb the fix-round dedup signature.
  - Explicitly configured `trusted_bots` (e.g., `["my-review-bot[bot]"]`) are allowed to contribute comments to fix prompts, while external replies in those same threads are still stripped.

## 3. PR Author Gate (`agent_ci/orchestrator.py`)
- In `Orchestrator._process_pr(entry, cfg, pr, state)`:
  - Extract `pr_author = ((pr.get("author") or {}).get("login") or "")`.
  - At the top of `_process_pr()`, before risk gate, auto-review, fix loop, or auto-merge:
    ```python
    if pr_author not in cfg.allowed_actors:
        return events
    ```
  - PRs created by the orchestrator itself via `gh pr create` are authored by the authenticated owner account, which is in `allowed_actors`, so normal automated flows continue unaffected.
  - `trusted_bots` is intentionally **not** included in PR author checks: bots cannot open PRs that trigger AGY execution or auto-merge.

## 4. Edge Cases
- **Missing or `null` author object** (e.g., deleted/ghost GitHub account): `author` is `None` -> normalized login is `""` -> rejected by both `cfg.allowed_actors` and `trusted_authors`.
- **Empty `trusted_bots` in `.agent-ci.json`**: behaves identically to omitted `trusted_bots` (no bot trusted).
- **Non-list `trusted_bots` value**: safely treated as empty set rather than raising or iterating characters of a string.
