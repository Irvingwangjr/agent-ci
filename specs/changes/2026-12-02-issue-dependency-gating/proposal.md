# Proposal: Native `Depends on: #N` Issue Dependency Gating

## Why
When splitting large epics into ordered multi-part issues (e.g., Part 1 Data/Engine -> Part 2 UI -> Part 3 QA), multi-worker `agent-ci` would otherwise launch all parts in parallel against `main`, causing compilation errors and merge conflicts. Requiring humans to manually add/remove `needs-human` between stages breaks hands-free end-to-end execution.

## What Changes
1. Add `parse_issue_dependencies(body: str) -> List[int]` in `agent_ci/orchestrator.py` parsing `Depends on: #N` / `Blocked by: #N` (supporting markdown bold, comma/`and`/`&` lists, ignoring normal references like `Parent Epic: #8` or `Closes #8`).
2. Add `GitHubClient.is_issue_closed(repo, issue_number) -> bool` in `agent_ci/github.py` (idempotent, fail-closed `False` on error).
3. Gate issue eligibility in `_is_issue_eligible` and `_maybe_process_issue`: if any referenced prerequisite issue is still open (checked first against `open_issue_numbers` for zero extra API calls, then verified via `is_issue_closed`), defer the issue cleanly without adding `needs-human`. Once prerequisite issues merge and close, downstream issues automatically start on the next tick.

## Non-Goals
- Cross-repository dependency URLs (same-repo `#N` references only).
- Modifying PR processing or review flows.
