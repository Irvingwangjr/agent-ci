# Design: Safe Self-Update CD

## `.agent-ci.json` Schema Extension
```json
{
  "cd": {
    "auto_pull_main": true,
    "post_pull_verify": ["python3 -m unittest discover -s tests -v"],
    "post_pull_commands": ["agent-ci install-agents"]
  }
}
```
Note: `post_pull_commands` uses portable command names (`LaunchAgent` / `systemd` sets `PATH` including `$HOME/.local/bin`).

## Execution Flow (`sync_local_main`)
1. Skip unless `cfg.cd_auto_pull_main` is `True`.
2. Check current branch via `git rev-parse --abbrev-ref HEAD`; skip if `!= cfg.default_branch`.
3. Check `git status --porcelain`; skip if non-empty.
4. `git -c http.version=HTTP/1.1 fetch origin <default_branch>`.
5. Record `old_sha = HEAD` and `remote_sha = origin/<default_branch>`. If `old_sha == remote_sha`, no-op.
6. If `post_pull_verify` is configured, check out `remote_sha` in an isolated temporary detached worktree and run `post_pull_verify` **before** mutating the primary checkout. If verification fails, abort cleanly with `cd_verify_failed` (primary checkout is never touched and `git reset --hard` is never needed).
7. Re-check `current_branch == default_branch` and `git status --porcelain` is still empty immediately before pulling.
8. Run `git merge --ff-only <remote_sha>` to fast-forward strictly to the exact verified commit SHA (zero TOCTOU gap). If non-zero (diverged branch), skip safely with event `cd_skipped_diverged`.
9. Run `post_pull_commands` (e.g., `agent-ci install-agents`).
10. Emit `cd_updated` event with `old_sha` and `new_sha`.

## Invocation Timing
- Executed at the start of `_process_repo()` (picks up manually merged PRs too!) and immediately after a successful `auto_merge`.
