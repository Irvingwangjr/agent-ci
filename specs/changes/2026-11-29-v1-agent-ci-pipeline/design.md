# Design: v1 Unified AGY GitHub CI/CD Pipeline

## Architecture Overview
- **Control Plane (GitHub)**: Holds all durable state — Issues, Labels, PRs, Review Threads, GitHub Actions Check Runs, and Commit Statuses.
- **Execution Plane (Host running `agent-ci`)**: Stateless Python 3.9+ stdlib worker polling GitHub via `gh` CLI. Acquires a file lock (`~/.local/state/agent-ci/worker.lock`) to avoid concurrent Xcode/build contention.

## Unified Label Contract
| Label | Meaning |
|---|---|
| `agent:ready` | Issue/PR managed by `agent-ci`; waits for human merge after green CI & Review |
| `agent:auto-merge` | Issue/PR eligible for automatic squash merge if low-risk, CI green, and Review approved |
| `agent:in-progress` | Worker has claimed this Issue (prevents duplicate dispatch) |
| `needs-human` | Hard stop: high-risk diff, unclear requirements, retry cap reached, or manual pause |

## State Machine (per Poll Tick)
1. **Open PRs (`agent:ready` or `agent:auto-merge`, same-repo head, not draft, no `needs-human`)**:
   - **Risk Gate**: Match changed files against `.agent-ci.json` `high_risk_paths`. Publish `agy/risk-gate` Commit Status (`success` or `failure`). If hit → add `needs-human` + post summary comment + skip auto-merge.
   - **Auto Review Gate**: If current `head_sha` has not yet been reviewed by `agy/code-review` (tracked via Commit Status + state cache):
     - Publish `agy/code-review = pending`.
     - Create read-only temporary worktree at `head_sha`.
     - Run `agy --agent ci-reviewer -p ... --model <review_model> --output-format json --json-schema schemas/review_result.schema.json --disable-slash-commands`.
     - Assert `git status --porcelain` is empty (read-only invariant).
     - Publish GitHub PR Review (`COMMENT`) with inline comments ONLY for `blocking` issues (nits go into collapsible summary so `required_conversation_resolution` never deadlocks).
     - Publish `agy/code-review = success` (if `verdict == "approve"`) or `failure` (if `verdict == "request_changes"`).
   - **Fix Loop**: If `agy/code-review == failure` OR unresolved reviewer threads exist OR a required GitHub CI check failed (and no checks are pending):
     - Check `rounds < max_rounds` (default 3). If exceeded → add `needs-human` + comment.
     - Otherwise check out PR branch in isolated worktree, feed review comments + failed CI logs to `agy --agent ci-dev`, run `local_checks`, push fix commit, reply & resolve addressed review threads via GraphQL.
   - **Graded Auto-Merge**: If `agent:auto-merge` present, `needs-human` absent, 0 high-risk files, `agy/code-review == success`, `agy/risk-gate == success`, all `required_ci_checks` == `SUCCESS`, 0 pending checks, and 0 unresolved threads:
     - Run `gh pr merge <PR> --squash --delete-branch --match-head-commit <head_sha>`.
2. **Open Issues (`agent:ready` or `agent:auto-merge`, author in `allowed_actors`, no `agent:in-progress`, no `needs-human`, no existing linked open PR)**:
   - Immediately add `agent:in-progress` and post acknowledgment comment.
   - Create isolated worktree `agent/issue-<N>` off latest `origin/<default_branch>`.
   - Run `agy --agent ci-dev -p ... --model <dev_model> --output-format json --json-schema schemas/dev_result.schema.json --disable-slash-commands`.
   - If `ready == false`: comment questions on Issue, add `needs-human`, remove `agent:in-progress`, clean up worktree.
   - Run deterministic `local_checks` (if configured). If any check fails, allow 1 in-session self-heal retry before failing safely.
   - Push branch `agent/issue-<N>`, open PR with `Closes #<N>` and matching label (`agent:ready` or `agent:auto-merge`), publish `agy/local-qa = success`, clean up worktree.

## Per-Repo Config (`.agent-ci.json`)
Zero-dependency JSON manifest at repo root declaring `stack`, `default_branch`, `local_checks`, `required_ci_checks`, `high_risk_paths`, `models` (`dev`, `review`), `max_rounds`, and `timeouts`.

## Verification Plan
- Unit tests (`unittest`) covering config parsing, high-risk glob matching, unauthorized actor rejection, state-machine routing, review payload formatting, retry cap escalation, and mock `agy` CLI invocation.
- Live E2E smoke test on `Irvingwangjr/agent-ci`: Issue → `agent-ci run-once` → isolated worktree Dev → PR created → `agent-ci run-once` → read-only Review + Commit Statuses published on GitHub.
