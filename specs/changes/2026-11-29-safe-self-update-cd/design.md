# Design: Safe Self-Update CD

## `.agent-ci.json` Schema Extension
```json
{
  "cd": {
    "auto_pull_main": true,
    "post_pull_verify": ["python3 -m unittest discover -s tests -v"],
    "post_pull_commands": ["/Users/bytedance/.local/bin/agent-ci install-agents"]
  }
}
```
Note: `post_pull_commands` supports portable command names such as `agent-ci install-agents` (LaunchAgent sets `PATH` including `~/.local/bin`).

## Execution Flow (`sync_local_main`)
1. Skip unless `cfg.cd_auto_pull_main` is `True`.
2. Check current branch via `git rev-parse --abbrev-ref HEAD`; skip if `!= cfg.default_branch`.
3. Check `git status --porcelain`; skip if non-empty.
4. `git -c http.version=HTTP/1.1 fetch origin <default_branch>`.
5. Record `old_sha = HEAD` and `remote_sha = origin/<default_branch>`. If `old_sha == remote_sha`, no-op.
6. Run `git pull --ff-only origin <default_branch>`. If non-zero (diverged branch), skip safely with event `cd_skipped_diverged`.
7. Run `post_pull_verify` commands with timeout. If any fails:
   - Run `git reset --hard <old_sha>` immediately.
   - Emit `cd_rolled_back` event with failure details.
8. Run `post_pull_commands` (e.g., `agent-ci install-agents`).
9. Emit `cd_updated` event with `old_sha` and `new_sha`.

## Invocation Timing
- Executed at the start of `_process_repo()` (picks up manually merged PRs too!) and immediately after a successful `auto_merge`.
