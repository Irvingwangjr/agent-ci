# AI Agent Rules for agent-ci

1. **Spec-Driven Development**: Non-trivial architecture, state-machine, or security changes MUST follow `specs/changes/<yyyy-mm-dd>-<slug>/` (`proposal.md`, `design.md`, `tasks.md`).
2. **Zero External Dependencies**: Core runtime in `agent_ci/` MUST stay pure Python 3.9+ standard library (`json`, `subprocess`, `pathlib`, etc.) so any fresh macOS or Linux host can run it immediately with zero `pip install`.
3. **Zero Secrets in Repo**: NEVER commit tokens, OAuth cookies, `.p8` keys, local machine paths, or personal repo lists into this public repository. Machine-specific config lives strictly under `~/.config/agent-ci/`.
4. **Public-Repo Security Guardrails**:
   - NEVER execute Issues, PRs, or comments authored by accounts outside `allowed_actors`.
   - NEVER run `agy` Dev directly on the primary checkout; ALWAYS use an isolated temporary `git worktree`.
   - When `high_risk_paths` is configured (non-empty), ALWAYS enforce deterministic (non-LLM) high-risk file matching before auto-merge. Repositories may explicitly configure `"high_risk_paths": []` for full autonomy.
5. **Corporate Isolation**: NEVER register or touch corporate repositories inside personal `agent-ci` configs.
