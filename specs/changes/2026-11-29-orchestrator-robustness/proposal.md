# Proposal: Orchestrator Robustness Fixes (Issue #10)

## Why
Several edge cases in the orchestrator state machine, GitHub GraphQL client, and CLI polling loop can cause stuck issues, broken PR metadata, premature thread resolution, delayed auto-merge, truncated PR lists, or noisy Ctrl+C exits:

1. **Issues stuck in `agent:in-progress`**: In `_maybe_process_issue()`, `create_pr()`, `set_commit_status()`, and `comment_issue()` execute outside the `try ... except` block. If PR creation fails after pushing the branch, the exception aborts the tick and leaves the issue permanently labeled `agent:in-progress`.
2. **Unchecked self-heal result**: When local checks fail and the in-worktree self-heal retry runs, the returned `AgyExecutionResult` overwrites `res` without checking `res.ok` or `structured_output.get("ready")`. Subsequent `pr_title` / `pr_body` extraction can read from a failed or incomplete self-heal output.
3. **Over-resolving review threads**: After pushing a fix round commit, `_maybe_run_fix_round()` replies to and resolves **all** unresolved threads regardless of whether the Dev agent listed them in `addressed_threads`.
4. **Auto-merge waits an extra tick**: Step 1 of `_process_pr()` posts the `agy/risk-gate` commit status but does not update the local `checks` summary (`checks.states[STATUS_RISK_GATE]`), causing Step 3's auto-merge check to always fail on the first tick.
5. **PR list capped at 20**: `PR_GRAPHQL` queries `pullRequests(first: 20)` without pagination, causing open PRs beyond 20 to be ignored and `linked_issues` deduplication to be incomplete.
6. **Uncaught `KeyboardInterrupt` during `poll` sleep**: `cmd_poll()` calls `time.sleep(interval)` outside the `try` block, printing a traceback on Ctrl+C instead of exiting cleanly.

## What Changes
1. Move PR creation, commit status reporting, and PR-opened issue commenting inside the `try ... except` block of `_maybe_process_issue()`, ensuring failures escalate with `needs-human`, remove `agent:in-progress`, and comment on the issue.
2. Validate `heal_res.ok` and `heal_res.structured_output.get("ready")` after self-heal in `_maybe_process_issue()`, escalating to human on failure and preserving first-round `pr_title` / `pr_body` as fallbacks when self-heal succeeds.
3. Restrict thread resolution in `_maybe_run_fix_round()` strictly to thread IDs present in both `unresolved` and `res.structured_output["addressed_threads"]`.
4. Synchronize `checks.states[STATUS_RISK_GATE]` (and `checks.pending` / `checks.failed`) immediately after setting `agy/risk-gate` in `_process_pr()`.
5. Add cursor-based pagination (`pageInfo { hasNextPage endCursor }`) to `PR_GRAPHQL` and `GitHubClient.list_open_prs()`.
6. Wrap the `cmd_poll()` loop (including `time.sleep(interval)`) in an outer `try ... except KeyboardInterrupt:` so Ctrl+C exits cleanly with code `0` while retaining sleep backoff after regular poll errors.

## Non-Goals
- No changes to external dependencies (core runtime remains pure Python 3.9+ stdlib).
- No changes to `.github/workflows/*` or security boundaries (`allowed_actors`, isolated worktrees, high-risk path matching).
