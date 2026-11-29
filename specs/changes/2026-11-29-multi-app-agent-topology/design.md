# Design: 多 App Agent 组织结构

> 本文档分为两部分：
> - **第 1～3 节**：基于 Issue #17 提出的五层方案展开架构、数据契约与隔离边界设计。
> - **第 4 节（ci-dev 的评审意见）**：结合 `agent-ci` 现有代码实现，对本方案的风险、架构冲突、可复用资产与更简替代方案给出直接、坦诚的工程评审。

---

## 1. 总体拓扑与边界

```text
                    ┌──────────────────────────────────────────────┐
                    │       知识层（私有仓库，单一事实来源）          │
                    │  • 增长手册（Markdown × 2，只读引用，改需审批）  │
                    │  • 机器可读规则文件（growth-rules.json）       │
                    │  • 中央实验日志（experiments.jsonl，含失败）    │
                    │  • 节点日历 & 核心指标快照（私有运维数据）      │
                    └───────┬──────────────────────────┬───────────┘
                            │ 只读引用（不复制）         │ 只读5核心指标 + 汇总日志
                            ▼                          ▼
    ┌────────────────────────────────────┐   ┌───────────────────────────────┐
    │      App Agent（每 App 一个）       │   │      牛群 Agent（极薄层）      │
    │  配置：北极星/Aha/阶段/关键词        │   │  • 第 6 周砍/留评估            │
    │  技能（按需）：ug / ux / coding     │   │  • App 间互推                  │
    │  权限：仅提议（Issue / PR / 草稿）   │   │  • 节点日历提前 30 天开 Issue  │
    └───────┬───────────────────┬────────┘   │  • 汇总中央实验日志            │
            │ 代码/配置/增长 PR  │ 对外草稿    └──────────────┬────────────────┘
            ▼                   ▼                            │ 仅开提议 Issue
    ┌───────────────────┐  ┌─────────────────────────────┐   │
    │   审查 Agent       │  │         发布 Agent           │   │
    │ (ci-reviewer 扩展) │  │  • 发帖 / 回评论 / 提审      │   │
    │  • 独立只读审查     │  │  • 统一限速 & 冷却窗口       │   │
    │  • 规则合规检查     │  │  • 强制人工批准后方可执行    │   │
    └───────┬───────────┘  └──────────────┬──────────────┘   │
            ▼                             ▼                  ▼
      GitHub PR 分级合并            外部平台（商店/社群）    人工评审/决策
```

### 职责与权限隔离矩阵

| 角色 | 可读范围 | 可写范围 | 禁止事项 |
|---|---|---|---|
| **知识层** | 全站只读共享 | 仅人工审批后的 PR 合并 | 禁止 App Agent 无审批改写手册/规则 |
| **App Agent** | 本 App 仓库 + 知识层只读引用 + 相关实验日志 | 本 App 隔离分支（PR）、提议 Issue、对外草稿、实验记录草稿 | 禁止直接对外发布、禁止合并 PR、禁止修改自身阶段/砍留判定 |
| **发布 Agent** | 已批准的对外发布队列与限速状态 | 外部平台 API/CLI + 发布审计日志 | 禁止绕过人工批准、禁止修改草稿正文语义、禁止越过平台限速 |
| **审查 Agent** | PR Diff + 本仓库只读快照 + 机器可读规则 | PR Review 评论 + `agy/code-review` Commit Status | 禁止修改任何文件或执行写操作 git 命令 |
| **牛群 Agent** | 各 App 五个核心指标 + 节点日历 + 中央实验日志 | 汇总报告、跨 App 互推/砍留提议 Issue、提前 30 天节点 Issue | 禁止读取/修改具体 App 代码实现，禁止直接执行归档/下架 |

---

## 2. 分层设计

### 2.1 知识层（单一事实来源）

为了严格遵守 `AGENTS.md` 规则 2（核心运行时纯 Python 3.9+ 标准库、零第三方依赖）与规则 3（公开仓库零机密），知识层存放于**私有仓库**，并通过 `~/.config/agent-ci/` 中的本地路径指针引用，**绝不复制到各 App 仓库**。

#### A. 机器可读规则文件（`growth-rules.json`）

从两份增长手册的「对我」行动行中提炼，采用 JSON（Python `json` 标准库原生解析，无需 `PyYAML`）。每条规则显式区分**执行机制（`enforcement`）**：

```json
{
  "schema_version": 1,
  "rules": [
    {
      "id": "pricing-change-human-approval",
      "source_doc": "playbook-monetization.md#pricing",
      "stage_scope": ["cattle", "pet"],
      "domain": ["ug", "ux", "coding"],
      "enforcement": "deterministic",
      "action": "require_human_approval",
      "match": {
        "path_globs": ["*Paywall*.swift", "*StoreManager*.swift", "*Products.storekit", "*pricing*"],
        "issue_labels": ["growth:pricing"]
      },
      "summary": "涉及定价、内购档位或付费墙价格展示的改动必须人工批准，禁止自动合并。"
    },
    {
      "id": "cattle-no-ab-test",
      "source_doc": "playbook-growth.md#experimentation",
      "stage_scope": ["cattle"],
      "domain": ["ug", "ux", "coding"],
      "enforcement": "review_checklist",
      "action": "block_pr",
      "summary": "牛群阶段样本量不足，禁止引入 A/B 实验分流框架或双变体埋点，优先直接验证大改动。"
    },
    {
      "id": "no-ai-managed-community-account",
      "source_doc": "playbook-distribution.md#community",
      "stage_scope": ["cattle", "pet"],
      "domain": ["ug"],
      "enforcement": "deterministic",
      "action": "deny_auto_publish",
      "match": {
        "outbound_channels": ["community_post", "community_reply"]
      },
      "summary": "社群账号禁止 AI 全自动托管发帖/回复，所有对外草稿必须经人工确认后由发布出口执行。"
    }
  ]
}
```

#### B. 中央实验日志（`experiments.jsonl`）

采用结构化追加日志（JSON Lines），成功与失败实验一律记录，避免非结构化长文导致上下文膨胀：

```json
{
  "id": "exp-2026-001",
  "app_id": "<app-a>",
  "stage": "cattle",
  "domain": "ux",
  "hypothesis": "引导页缩短为 3 步并提前展示核心价值可提升首日激活率",
  "change_ref": "<app-a-repo>#PR-42",
  "window_days": 14,
  "metric_name": "d1_activation_rate",
  "outcome": "failed",
  "lesson": "跳过权限前置说明导致后续系统弹窗拒绝率上升",
  "tags": ["onboarding", "permission", "activation"],
  "recorded_at": "2026-11-29"
}
```

### 2.2 App Agent（按 App 拆分 + 技能按需加载）

#### A. 每 App 最小差异化配置

具体配置不写入公开仓库，存放在 `~/.config/agent-ci/apps/<app-id>.json` 或私有配置仓库中：

```json
{
  "app_id": "<app-a>",
  "repo": "<owner>/<app-a-repo>",
  "repo_visibility": "private",
  "stage": "cattle",
  "launched_at": "2026-10-15",
  "north_star_metric": "weekly_active_completers",
  "aha_moment": "用户首次完成核心任务闭环",
  "target_keywords": ["<keyword-1>", "<keyword-2>"],
  "shared_components": {
    "paywall_template_version": "v1.2.0",
    "onboarding_template_version": "v1.0.0"
  },
  "knowledge_ref": {
    "rules_profile": "default",
    "allow_cross_app_experiments": true
  }
}
```

#### B. 三个按需加载技能（Skills）

| 技能 | 覆盖场景 | 牛群阶段（`cattle`）行为约束 | 宠物阶段（`pet`）演进方向 |
|---|---|---|---|
| `ug` | ASO 元数据/关键词研究、漏斗归因分析、渠道内容起草、用户评论回复草稿 | 聚焦低成本自然流量与基础漏斗堵漏；禁用 A/B 实验；所有外发仅产出草稿 | 可引入更细粒度的留存分群、多语言本地化 ASO 与周期性增长实验 |
| `ux` | 引导页、付费墙、核心交互路径优化 | **优先复用共享底层组件**（付费墙/引导页模板），不单独设 UX Agent，不做高成本定制动效 | 升级宠物且工作量足够大后，可在 App 内部拆出独立 UX 职能工作流/子 Agent |
| `coding` | 功能实现、埋点接入、缺陷修复、单元测试与本地校验 | 复用 `agent-ci` 既有 `ci-dev` 隔离 worktree + `local_checks` 流程 | 同左，可针对大型代码库增加模块级上下文与更严格测试门禁 |

#### C. 只做提议原则

App Agent 的所有输出均停留在**待审状态**：
- 代码/文案/配置变更 → 隔离分支 + PR（经审查与门禁后合并）；
- 漏斗排查出的新待办 → 新建提议 Issue（需人工确认后进入开发队列）；
- 对外发帖/回复/提审 → 写入结构化草稿队列（交由发布出口等待人工批准）。

### 2.3 发布 Agent（对外动作唯一出口）

- **统一收口**：所有触达外部平台的写操作（应用商店提交审核/元数据更新、用户评论回复、社媒/社群发帖）严禁由 App Agent 直接触发，只能经此出口执行。
- **核心护栏**：
  1. **强制人工批准**：每条发布任务进入 `pending_approval` 状态，必须由 allowlisted 维护者显式批准（且批准动作绑定内容哈希，防止批准后被篡改）。
  2. **平台级限速与冷却**：按 `(platform, account_id)` 维度持久化计数（如每日最大发帖/回复数、最短间隔冷却时间、连续失败熔断），防止触发风控封号。
  3. **幂等与审计**：每条发布记录生成唯一 `idempotency_key` 与审计日志，避免重试导致重复发帖/重复回复。

### 2.4 审查 Agent（基于 `ci-reviewer` 扩展）

- **保持独立只读原则**：延续 `agent-ci` 的跨模型、独立会话、`--sandbox` 只读 worktree 与脏工作区强制中止机制。
- **增长类改动扩展**：
  - 将知识层中适用于当前 App `stage` 和变更 `domain` 的 `review_checklist` 规则注入审查提示词；
  - 区分**客观规则违规**（`blocking_issues`，例如牛群阶段引入了 A/B 分流、遗漏隐私清单/合规文案、硬编码未脱敏私有信息）与**主观文案/增长建议**（一律归入 `nits`，不阻塞合并）。

### 2.5 牛群 Agent（薄组合管理层）

仅消费**各 App 的五个核心指标快照**、**节点日历**与**中央实验日志**，完全隔离于各 App 仓库的源码实现细节：

1. **第 6 周砍/留判断**：对处于 `cattle` 阶段且上线满 6 周的 App，按五个核心指标对比阈值，输出「砍掉归档 / 延长观察 / 升级为宠物（`pet`）」的结构化评审结论。
2. **App 间互推**：识别受众互补的 App 组合，在交叉导流位置提出互推配置 Issue。
3. **节点日历触发**：扫描年度营销/季节性节点日历，提前 30 天为相关 App 开设准备 Issue（ASO 素材、节日活动页、版本提审排期）。
4. **实验日志汇总**：定期归并各 App 写回的实验记录，提炼跨 App 共性教训，并向知识层提议更新手册的 PR（仍需人工批准）。

---

## 3. 公开仓库与隐私隔离约束

严格遵循 `AGENTS.md` 规则 3：

| 资产类别 | 存放位置 | 是否允许进入公开 `agent-ci` 仓库 |
|---|---|---|
| 通用框架、规则 JSON Schema、技能骨架、抽象模板 | 公开仓库 `Irvingwangjr/agent-ci` | 允许 |
| 增长手册全文、提炼后的业务规则实例、实验日志 | 私有知识/运维仓库 | **禁止** |
| 具体 App 名称、仓库列表、收入/留存数据、关键词、账号凭证 | `~/.config/agent-ci/` 或私有仓库 | **禁止** |
| 本地工作区路径、限速运行态、审计日志 | `~/.local/state/agent-ci/` | **禁止** |

此外，如果某个 App 仓库本身是**公开仓库**（`repo_visibility == "public"`），执行该 App 任务时**禁止注入其他 App 的实验日志、收入指标或私有策略原文**，防止模型在公开 PR 描述、Commit 信息或代码注释中意外泄露私有商业信息。

---

## 4. ci-dev 的评审意见

> 以下基于 `agent-ci` 当前真实代码库（`agent_ci/orchestrator.py`、`agent_ci/config.py`、`agent_ci/agy_runner.py`、`agents/ci-dev/agent.md`、`agents/ci-reviewer/agent.md`、`schemas/*.schema.json`）给出坦诚评审。不同意或认为有隐患的地方直接指出，不附和原方案。

### 4.1 哪些部分 `agent-ci` 已经有了，可以直接复用？

原方案里有一大半基础设施在 `agent-ci` 现有代码里已经跑通，**不需要重造轮子**：

1. **按 App（仓库）隔离的调度与工作区机制（直接复用）**
   - `agent_ci/config.py` 中的 `WatchedRepo`（`~/.config/agent-ci/repos.json`）+ 每仓库 `.agent-ci.json`（`RepoConfig`）+ `WorktreeManager` 的隔离临时 worktree 已经天然实现了“按 App 拆、互相隔离不串上下文”。
   - **重要推论**：不需要真的为 N 个 App 定义 N 个 `agents/<app>-agent/agent.md`。只需要 **1 个通用 Worker Agent 定义 + 每 App 配置文件**，由编排器在运行时注入该 App 的配置与所需技能即可；既避免 N 份提示词漂移，也避免在公开仓库暴露具体 App 列表。
2. **确定性高风险门禁（直接复用并扩展）**
   - `agent_ci/config.py:42-53` 的 `DEFAULT_HIGH_RISK_PATHS` 已经内置了 `*Paywall*.swift`、`*StoreManager*.swift`、`*AppConfig*.swift`、`fastlane/*`、`*.entitlements`、`*Info.plist` 等路径匹配，`match_high_risk_files()` 会在 Python 层确定性拦截并自动打 `needs-human`、移除 `agent:auto-merge`。
   - 像「改定价要人工批准」这类规则，**本来就该走 `agy/risk-gate` 的确定性路径/标签规则引擎**，而不是只靠提示词提醒 Agent 自觉遵守。
3. **独立只读审查管线（直接复用）**
   - `Orchestrator._run_auto_review` + `AgyRunner.run_review` 已经具备：独立新会话、跨模型（如 Dev 用 Gemini、Review 用 Claude）、`--sandbox` 只读 worktree、执行后 `has_uncommitted_changes()` 强制完整性检查、`blocking_issues` vs `nits` 结构化 Schema 与 diff 行号校验。
4. **私有知识库自动同步（直接复用 `sync_local_main`）**
   - `agent_ci/orchestrator.py:404` 已经实现了带干净工作区校验、无 `reset --hard`、精确 SHA fast-forward 的 `sync_local_main()`，可直接用来维护本机私有知识库副本的只读同步。
5. **信任边界与权限白名单（直接复用）**
   - `allowed_actors` 白名单、拒绝 Fork PR、拒绝 Draft PR 的安全防线已在 `orchestrator.py` 中落实。

---

### 4.2 和 `agent-ci` 现有架构冲突的地方在哪？

把原方案直接塞进 `Issue → ci-dev → PR → ci-reviewer → 分级合并` 会产生 **5 处实质性架构冲突**：

1. **冲突 1：执行模型不匹配（单仓库 Issue→Commit→PR 假定 vs 非代码/跨仓库/定时任务）**
   - 现有 `Orchestrator._process_repo()` 是纯粹的**单仓库被动轮询**：每个 tick 独立遍历每个仓库，只认 GitHub Open Issue / Open PR，且强假设每次 `ci-dev` 运行都会产出新 git commit 并开 PR（`orchestrator.py:1036` 明确把 `commits_ahead == 0` 当作异常并打 `needs-human`；`schemas/dev_result.schema.json` 也强制要求 `pr_title` / `pr_body`）。
   - 而原方案中：
     - App Agent 的“漏斗排查 → 开 Issue / 起草社群回复”往往**不产生代码 commit**；
     - 牛群 Agent 是**跨所有 App 仓库 + 定时触发（Cron）**的聚合任务；
     - 发布 Agent 面对的是外部平台 API，与 git 分支/PR 生命周期完全不同。
   - **如果不改控制面抽象**，硬把这三类任务塞进 `_maybe_process_issue()`，只会把现有的简洁状态机污染成难以测试的巨石。

2. **冲突 2：沙箱与安全红线冲突（禁止读取 worktree 外部 vs 引用外部私有知识库）**
   - `agents/ci-dev/agent.md` 规则 7 明确规定：*“Never exfiltrate secrets, read `~/.ssh`, `~/.aws`, `~/.config`, or alter files outside the current worktree.”*
   - `AgyRunner.build_command` 对 `ci-reviewer` 启用了 `--sandbox`，工作目录在 `/tmp/agent-ci-worktrees/...`。
   - 如果让 Agent 在运行中自己去磁盘上读 `~/.config/agent-ci/` 或另一个目录里的私有知识仓库，**会直接打破沙箱隔离与防越权读取规则**。
   - **正确做法**：不是让 Agent 跨目录自由读文件，而是由 **Python 编排器在宿主机侧**按需抽取最小必要片段（当前 App 配置 + 命中的规则条文 + Top-K 相关实验摘要），经安全过滤后显式拼装进 Prompt（或只读挂载为受控临时上下文），同时严格限制公开仓库不能接收私有敏感内容。

3. **冲突 3：`allowed_actors` 回环自触发漏洞（严重安全隐患）**
   - 现有 `orchestrator.py:914` 用 `author in cfg.allowed_actors` 判断 Issue 是否可信（当前是本机 `gh` 登录账号）。
   - 如果未来由牛群 Agent 或 App Agent 通过本机 `gh` 自动开 Issue（例如节点日历提前 30 天开 Issue、互推 Issue、漏斗排查 Issue），GitHub 上显示的 `author` 依然是同一个 `allowed_actors` 账号！
   - 一旦自动开的 Issue 误带了 `agent:ready` 或 `agent:auto-merge`，就会形成 **无人工介入的自触发闭环**（Agent 开 Issue → Agent 写代码 → Reviewer 通过 → 自动合并）。
   - **必须增加硬约束**：任何 Agent/定时任务创建的 Issue **绝对禁止**自动打 `agent:ready` 或 `agent:auto-merge`，只能打一个不在 `MANAGED_LABELS` 里的新标签（例如 `agent:proposed`），必须由人工审查后手动切换为 `agent:ready`。

4. **冲突 4：`--disable-slash-commands` 与无头技能按需加载的确定性冲突**
   - `agent_ci/agy_runner.py:177` 显式传入了 `--disable-slash-commands`，且采用一次性无头调用 `agy -p`。
   - 原方案说“带 `ug` / `ux` / `coding` 三个技能，按需加载”。在无头 CI 模式下，如果指望模型自己决定要不要去读某个技能文件，很容易出现漏加载、误加载或不同模型行为不一致。
   - **更可靠的做法**：由编排器根据 Issue 标签（如 `skill:ug`、`skill:ux`、`skill:coding`，默认 `skill:coding`）在构造 Prompt 时**确定性注入**对应技能文档，同时限制单次任务只注入所需技能，控制上下文噪音。

5. **冲突 5：`ci-reviewer` 强绑定 diff 行号与主观增长评审的修补循环抖动**
   - 现有 `format_review_submission()`（`orchestrator.py:218-289`）与 `schemas/review_result.schema.json` 是围绕代码 diff 设计的：要求每个 `blocking_issues` 给出 `path` 与 `line`，且只要有 `blocking_issues` 就触发 `ci-dev` 自动修复最多 3 轮。
   - 如果把“增长文案够不够有吸引力”“引导页说服力够不够强”这类**主观判断**交给 `ci-reviewer` 并允许其输出 `blocking_issues`，极易导致 `ci-dev` 与 `ci-reviewer` 在文案口味上来回拉扯 3 轮后触发 `needs-human`，浪费大量 Token 且毫无产出。
   - **红线划分**：扩展 `ci-reviewer` 到增长类改动时，只有**违反机器可读客观规则**（如牛群阶段出现 A/B 测试、定价文案未走审批路径、合规缺失）才能作为 `blocking_issues`；所有增长策略/文案优化建议必须强制落入 `nits`。

---

### 4.3 我认为方案里不对或风险最高的地方

直说我的判断——原方案的大方向（按 App 拆 + 技能复用 + 知识单源 + 独立审查）**是对的**，但有 **6 个明显的问题或盲区**：

1. **「发布 Agent」不应该是一个 LLM Agent，而应该是一个确定性 Python 执行器**
   - 设想一下发布层要干什么：校验人工已批准的签名/状态 → 检查平台限速与冷却窗口 → 原封不动把批准好的正文/包提交给外部 API → 写幂等审计日志。
   - 这里面**没有任何一步需要 LLM 推理**！把发布层做成 LLM Agent 反而引入三个严重风险：（a）模型可能“好心润色”已经人工批准的文案导致线上内容与审批内容不一致；（b）外部评论原文直接进上下文会引入 Prompt Injection 风险（恶意用户评论诱导发布 Agent 回复违规内容导致封号）；（c）LLM 记不住跨进程的精确限速状态。
   - **结论**：App Agent（LLM）负责起草；人工负责批准；**确定性脚本（0 LLM）负责限速与发布**。

2. **「牛群 Agent」里 80% 的工作其实是确定性 Cron 脚本，且“第 6 周决定砍还是升级”权限表述过重**
   - 拆解牛群 Agent 的 4 项任务：
     - **节点日历提前 30 天开 Issue**：纯日期计算（`today + 30d == event_date`），用纯 Python 定时脚本最稳、0 Token 成本。
     - **第 6 周砍/留评估**：按 5 个核心指标跑阈值公式是确定性计算，根本不需要 LLM“凭感觉拍板”。而且独立 App 上线前 6 周经常受审核延期、ASO 冷启动滞后或单次推荐波动影响，**牛群层只能输出“建议砍/留的决策简报 Issue”供人工拍板，不能由 Agent 自己“决定”**。
     - **实验日志汇总**：结构化采集/归并是确定性脚本，只有“每月从失败实验里提炼 3 条规律”和“App 间互推创意”适合跑一次轻量的只读 LLM 摘要。

3. **方案缺少最关键的「指标与漏斗数据输入层」**
   - 原方案假设 App Agent 可以“按漏斗排查问题”、牛群 Agent 可以“只看各 App 的五个核心指标”，但**整个架构里没有定义数据从哪来**。
   - 当前 `agent-ci` 只有 `git` 和 `gh` 两个外部连接器，没有 App Store Connect Analytics、订阅/收入统计、埋点漏斗或 ASO 排名的数据拉取层。
   - 如果不先定义一份标准化的指标快照文件（例如由独立定时拉取脚本每周写入私有运维仓库的 `metrics/<app-id>/latest.json`），App Agent 和牛群 Agent 落地后会变成“无米之炊”，要么编造诊断结论，要么退化回人工手动贴数据。

4. **「App Agent 开工前先读一遍实验日志」很快会失效，且存在自我粉饰偏差**
   - **上下文膨胀**：几个 App 跑满半年后，如果实验日志是持续追加的 Markdown，每次开工全量塞进 Prompt 很快就会突破数万 Token，反而稀释真正相关的代码和规则注意力。必须改成结构化 JSONL + 按 `stage`/`domain`/`tags` 检索 Top-K 相关条目 + 定期把高价值教训人工晋升进手册。
   - **记录偏差**：如果实验结论完全由执行该实验的 App Agent 自己写，会出现和“砍/留决定”同样的自利偏差（倾向于把失败写成“样本不足/待继续观察”）。实验的 `outcome`（成功/失败/无显著变化）应由**指标快照的客观对比**确定，或经人工/审查层确认后再写入中央日志。

5. **公开 App 仓库 + 私有知识层的组合存在策略与数据泄露通道**
   - 个人项目里常有公开仓库与私有仓库并存。如果一个针对公开 App 仓库的 `ci-dev` 会话读到了私有增长手册、其他 App 的失败实验或营收阈值，LLM 很可能在公开的 PR Body、Commit Message 或代码注释里引用这些私有上下文（直接违反 `AGENTS.md` 规则 3）。
   - 必须在架构层明确：**公开仓库只能注入脱敏后的通用规则，禁止加载跨 App 实验日志和商业指标**，并在推送前增加敏感词/私有路径的确定性扫描。

6. **牛群阶段「共享 UX 底层组件」暗藏跨仓库扇出风险**
   - “牛群阶段共享付费墙、引导页模板”听起来很省事，但在多仓库架构下，如果做成共享包（SwiftPM / npm），一次模板改动会同时影响所有牛群 App——这实质上是**高风险扇出改动**。
   - 必须明确采用**版本锁定 + 各 App 显式升级 PR** 的方式（绝不跟随 `main` 浮动自动更新），且升级共享付费墙组件必须命中高风险门禁。

---

### 4.4 有没有更简单的拆法？（推荐收敛方案）

**有，而且简单得多。** 与其一开始就搭建 4 类 LLM Agent（App Agent、发布 Agent、审查 Agent、牛群 Agent），不如先把**“需要 LLM 推理的”**和**“需要确定性风控/调度的”**彻底切开：

| 维度 | 原方案（4 类 Agent） | 推荐简化方案（2 个 LLM Agent + 2 个确定性模块） |
|---|---|---|
| **执行层（LLM）** | 每 App 一个独立 App Agent | **复用 1 个 `ci-dev`（参数化 Worker）**：按仓库加载每 App 配置文件 + 按 Issue 标签确定性注入 `ug` / `ux` / `coding` 技能 |
| **审查层（LLM + Python）** | 独立审查 Agent | **复用 `ci-reviewer` + 扩展 `agy/risk-gate`**：硬规则全走 Python 确定性规则引擎拦截；软规则作为 checklist 注入 `ci-reviewer`（且主观文案仅作 `nits`） |
| **发布层（0 LLM）** | 发布 Agent | **确定性 Outbound Publisher（纯 Python CLI/脚本）**：草稿作为私有运维仓库的 PR → 人工合并即批准 → 脚本按原样执行、统一限速与审计 |
| **牛群管理层（极少 LLM）** | 牛群 Agent | **确定性 Portfolio Cron + 月度/周度只读摘要**：日历 T-30d 开 `agent:proposed` Issue、第 6 周 5 指标阈值评估全用 Python 脚本（0 LLM）；仅在跨 App 经验提炼/互推建议时跑 1 次只读 LLM 摘要生成 PR |

#### 为什么推荐先按简化方案落地？
1. **零新增常驻 LLM Agent 角色**：`agent-ci` 现有的 2 个 Agent（`ci-dev`、`ci-reviewer`）和 GitHub 单一控制面（PR = 审批流，Commit Status = 门禁）几乎可以原样复用。
2. **风控更硬**：对外发布、定价拦截、牛群禁 A/B、限速、非自触发标签全由确定性 Python 代码把守，不赌 LLM 的自觉性。
3. **成本和可维护性可控**：在维护 3～10 个牛群 App 的规模下，不会陷入多 Agent 通信、状态同步与提示词漂移的泥潭。
4. **完全保留向原方案演进的通道**：当某个 App 真正升级为宠物阶段（`pet`），或者外部平台交互变得高度复杂时，再把对应模块从「参数化技能 / 确定性脚本」平滑升级为独立 Agent，前面沉淀的规则文件、App 配置、实验日志和发布限速器 100% 可继续复用。

---

### 4.5 建议在进入实现前先拍板的 5 个问题

在为后续实现开 Issue 之前，建议维护者先明确以下 5 个决策：

1. **发布层定位**：是否同意把「发布 Agent」收敛为 **0 LLM 的确定性发布执行器**（草稿由 App Worker 提 PR，人工合并后由脚本限速执行）？
2. **牛群层权限与形态**：是否同意把日历提醒与第 6 周阈值检查做成**确定性定时脚本**，且砍/留判断严格停留在「生成人工决策 Issue」，不赋予自动执行权限？
3. **非自触发标签契约**：是否同意引入 `agent:proposed`（不在 `MANAGED_LABELS` 中）作为所有 Agent/定时任务自动开 Issue 的默认标签，必须由人工手动改标为 `agent:ready` 才进入开发队列？
4. **指标数据源最小闭环**：五个核心指标的初始输入方式如何落地？（例如：先由人工每周填一份简短 JSON 跑通闭环，还是第一期就接入 App Store Connect / 埋点 API 拉取脚本？）
5. **私有知识/运维仓库载体**：规则文件、实验日志、每 App 配置与对外发布草稿，是统一放在现有的私有增长手册仓库里，还是新建一个专门的私有 `ops` 仓库来承载 GitHub PR 审批流？
