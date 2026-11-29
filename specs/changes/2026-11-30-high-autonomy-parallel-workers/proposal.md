# Proposal: High-Autonomy Mode, Transient Git Retry & 3-Worker Parallel Execution

## Why
- High-risk file hits previously added `needs-human`, halting automated Review/CI fix rounds even when only final merge needed human oversight.
- Transient git network/proxy errors (`Empty reply from server`, `Failed to connect`, 502/503/504) permanently escalated Issues or stranded PR fix rounds instead of retrying cleanly.
- Single-threaded polling with `-high` reasoning models serialized all 14 repositories into one slow queue.

## What Changes
1. **Decouple High-Risk Gate from Fix Loop**: High-risk matches downgrade `agent:auto-merge` → `agent:ready` and set `agy/risk-gate = failure`, without adding `needs-human` or freezing automated fix rounds. Preserve `.github/workflows/*` and `scripts/install.sh` in `agent-ci/.agent-ci.json` `high_risk_paths`.
2. **Transient Git Network Retry & Self-Healing**: 4-attempt exponential backoff on `git fetch`/`push` in `worktree.py`, raising `TransientGitNetworkError`; both Issue and PR fix paths release locks/counters cleanly without adding `needs-human`.
3. **3-Worker Parallel Execution & Medium-Tier Defaults**: `ThreadPoolExecutor(max_workers=3)` in `orchestrator.py` with per-repo `.git` metadata locks, thread-safe state locking, dedicated iOS `_xcode_lock`, `--workers` CLI flag, and faster default models (`gemini-4-neon-medium` / `claude-sonnet-5-5-medium`).

## Non-Goals
- Never relax `allowed_actors` allowlist or fork-PR rejection.
- Never run concurrent Xcode Simulator builds on the same host.
