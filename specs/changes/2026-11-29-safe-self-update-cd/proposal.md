# Proposal: Safe Local Self-Update CD (Auto-Pull with Rollback Guard)

## Why
- When a PR merges into `origin/main` (including self-bootstrapping PRs on `agent-ci` itself), the local host checkout does not automatically fast-forward to `origin/main` or re-sync updated custom agent definitions (`agents/*.md`).
- Adding an opt-in, rollback-protected `cd` block in `.agent-ci.json` completes the full CI/CD loop while keeping developer working trees strictly protected.

## What Changes
1. Add optional `cd` section to `.agent-ci.json` (`auto_pull_main`, `post_pull_verify`, `post_pull_commands`).
2. Implement `sync_local_main()` in `agent_ci/orchestrator.py`:
   - Runs ONLY when `cd.auto_pull_main` is `true`.
   - Aborts safely (no-op) if local checkout has uncommitted changes (`git status --porcelain`) or is not currently on `default_branch`.
   - Fetches `origin/<default_branch>` and performs `git pull --ff-only origin <default_branch>` only when behind.
   - If `HEAD` is behind `origin/<default_branch>`: verifies `origin/<default_branch>` inside an isolated temporary detached worktree first (`post_pull_verify`), then re-checks clean tree & branch and runs `git pull --ff-only` (never calls `git reset --hard` on the user's primary checkout).
   - If verification and fast-forward succeed: executes `post_pull_commands` (e.g., `agent-ci install-agents`) so updated agents/code take effect on the very next daemon tick.
3. Also decouple `agy/risk-gate` from GitHub Branch Protection `required_ci_checks` (keeping `agy/risk-gate` as an auto-merge hard blocker + visible commit status so humans can still manually merge approved high-risk PRs without unlocking branch protection).

## Non-Goals
- Never force-reset dirty working trees or switch branches behind the user's back.
- Never auto-deploy App Store builds or touch corporate repositories.
