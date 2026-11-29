# Design: Orchestrator Robustness Fixes (Issue #10)

## 1. Issue Processing Exception Boundary (`_maybe_process_issue`)
- Keep the isolated worktree context manager (`with self.worktrees.checkout_new_branch(...) as wt:`) inside the `try:` block so worktree cleanup finishes before GitHub PR creation.
- Move `pr_title`/`pr_body` assembly, `self.gh.create_pr(...)`, `self.gh.set_commit_status(...)`, and `self.gh.comment_issue(...)` inside the same `try:` block.
- On any exception:
  1. Add `LABEL_NEEDS_HUMAN` to the issue.
  2. Remove `LABEL_IN_PROGRESS` from the issue.
  3. Post an error comment explaining the failure (guarded so a comment failure cannot leave the tick crashed after labels were updated).
  4. Return `{"repo": repo, "issue": issue_num, "action": "issue_exception", "error": str(exc)}`.
- Keep optional `chain_review` after the `try/except` block since the PR is already created and will be processed on subsequent ticks if chaining fails.

## 2. Self-Heal Result Validation & Metadata Fallback (`_maybe_process_issue`)
- Preserve round-1 output (`first_output = dict(res.structured_output or {})`) after round 1 passes `res.ok and res.structured_output.get("ready")`.
- Store the self-heal result in a separate variable `heal_res = self.agy.run_dev(...)`.
- Immediately check `if not heal_res.ok or not (heal_res.structured_output or {}).get("ready"):`:
  - Escalate to human (`LABEL_NEEDS_HUMAN`, remove `LABEL_IN_PROGRESS`, comment with reason) and return `action: "issue_needs_human"` without pushing or creating a PR.
- If self-heal is ready and local checks pass, resolve PR metadata with first-round fallback:
  - `pr_title = str(final_output.get("pr_title") or first_output.get("pr_title") or f"feat: resolve #{issue_num} {issue['title']}")`
  - `pr_body_core = str(final_output.get("pr_body") or first_output.get("pr_body") or final_output.get("summary") or first_output.get("summary") or "")`

## 3. Targeted Thread Resolution (`_maybe_run_fix_round`)
- Extract `addressed_threads` from `res.structured_output.get("addressed_threads")`.
- Normalize to a `set[str]` of non-empty string thread IDs (empty set if missing or not a list).
- Iterate over `unresolved` and call `self.gh.reply_and_resolve_thread(th["thread_id"], ...)` ONLY when `th["thread_id"] in addressed_ids`.
- Unaddressed threads remain open; unknown IDs not present in `unresolved` are ignored.

## 4. Local Check State Sync After Risk Gate (`_process_pr`)
- Inside `if not self.dry_run:` right after `self.gh.set_commit_status(repo, head_sha, STATUS_RISK_GATE, ...)`:
  - On high-risk (`failure`): set `checks.states[STATUS_RISK_GATE] = "FAILURE"`, remove `STATUS_RISK_GATE` from `checks.pending` if present, and append to `checks.failed` if not present.
  - On low-risk (`success`): set `checks.states[STATUS_RISK_GATE] = "SUCCESS"`, and remove `STATUS_RISK_GATE` from `checks.pending` and `checks.failed` if present.
- Enables Step 3 (`auto_merge`) to evaluate `checks.risk_state == "SUCCESS"` on the same tick.

## 5. Cursor Pagination for `list_open_prs` (`agent_ci/github.py`)
- Update `PR_GRAPHQL` signature to `query($owner: String!, $name: String!, $endCursor: String)` and pass `after: $endCursor` to `pullRequests(...)`.
- Select `pageInfo { hasNextPage endCursor }` alongside `nodes`.
- Loop in `GitHubClient.list_open_prs(repo)`:
  - Omit `-f endCursor=...` on page 1; pass `-f endCursor=<cursor>` on subsequent pages.
  - Accumulate `nodes` into `all_prs`.
  - Stop when `not hasNextPage`, `not endCursor`, or `endCursor` was already seen (cycle guard).

## 6. Graceful `KeyboardInterrupt` Handling in `cmd_poll` (`agent_ci/cli.py`)
- Wrap the `while True:` loop (including `time.sleep(interval)`) in an outer `try ... except KeyboardInterrupt:` that prints `\n[agent-ci] Stopped.` and returns `0`.
- Keep the inner `try ... except Exception as exc:` around each tick so transient errors log to stderr and still sleep `interval` seconds before retrying.
