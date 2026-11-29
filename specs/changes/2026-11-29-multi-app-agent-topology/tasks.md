# Tasks: 多 App Agent 组织结构

> **说明**：本轮（Issue #17）仅完成 **Phase 0 设计与评审**，不修改 `agent_ci/`、`agents/` 与 `.github/workflows/`。Phase 1～5 均为后续独立 Issue 的拆解清单，待维护者对 `design.md` 第 4.5 节拍板后按序推进。

## Phase 0：架构设计与评审（本轮范围）

- [x] 起草 `proposal.md`：明确背景、被排除方案、五层组织结构与本轮边界
- [x] 起草 `design.md`：细化分层契约、数据格式草案、公开/私有仓库隐私隔离规则
- [x] 在 `design.md` 中完成「ci-dev 的评审意见」：评估风险、架构冲突、现有能力复用与更简收敛方案
- [x] 整理 `tasks.md` 后续实现拆解
- [ ] 人工评审 `design.md`，拍板第 4.5 节的 5 项关键决策（确认原方案 vs 简化收敛方案、私有运维仓库载体、指标数据源最小闭环）

## Phase 1：知识层与规则文件（后续 Issue）

- [ ] 定义机器可读规则文件 JSON Schema（`growth-rules.schema.json`）及纯 Python 标准库校验器，显式区分 `deterministic`（确定性拦截）与 `review_checklist`（审查清单）两类规则
- [ ] 从私有增长手册「对我」各行提炼初始规则实例（存于私有仓库），覆盖：改定价需人工批准、牛群阶段不做 A/B 测试、社群不用 AI 托管账号等
- [ ] 定义中央实验日志结构化格式（`experiments.jsonl`）与按 `stage` / `domain` / `tags` 过滤检索 Top-K 摘要的工具函数，避免开工前全量读取导致上下文膨胀
- [ ] 设计私有知识库本地只读同步机制（复用 `sync_local_main`）及公/私 App 仓库防泄密边界（公开仓库禁止注入跨 App 实验日志与商业指标）

## Phase 2：App Agent 模板与职能技能骨架（后续 Issue）

- [ ] 定义每 App 差异化配置模板与 Schema（存放于 `~/.config/agent-ci/` 或私有仓库）：北极星指标、Aha 时刻、当前阶段（`cattle` / `pet`）、目标关键词、仓库可见性、知识层引用指针
- [ ] 搭建 `ug` / `ux` / `coding` 三个职能技能的骨架模板，明确牛群阶段 UX 以复用共享底层组件（付费墙、引导页模板）为主的约束
- [ ] 实现无头执行环境下的确定性技能按需加载机制（如由编排器按 Issue 标签在 Prompt 侧注入对应技能，而非依赖交互式 slash command）
- [ ] 明确共享 UX 基础组件的版本锁定与显式升级 PR 规范，防止跨 App 扇出风险

## Phase 3：发布层（发布 Agent / 确定性发布执行器）（后续 Issue）

- [ ] 定义对外动作（发帖、回评论、提交审核）的统一结构化草稿格式与幂等键（`idempotency_key`）
- [ ] 实现人工批准闸门（草稿与批准绑定内容哈希，确保线上发布内容与人工批准内容逐字一致）
- [ ] 实现平台/账号级限速器、冷却窗口、失败熔断与发布审计日志（状态存放于 `~/.local/state/agent-ci/`）
- [ ] 确立唯一出口约束：禁止 App Agent 直接调用任何外部平台写接口

## Phase 4：审查层扩展（基于 `ci-reviewer`）（后续 Issue）

- [ ] 扩展 `agy/risk-gate`：接入知识层中 `enforcement == "deterministic"` 的规则（路径匹配 + 标签/阶段规则）并补齐单元测试
- [ ] 扩展 `ci-reviewer` Prompt 装配：按当前 App 阶段与任务领域注入 `enforcement == "review_checklist"` 规则
- [ ] 在审查规范与校验逻辑中明确红线：客观规则违规记入 `blocking_issues`，主观增长/文案偏好强制归入 `nits`，防止修补循环抖动

## Phase 5：牛群层（牛群 Agent / 组合管理任务）（后续 Issue）

- [ ] 定义五个核心指标的标准快照 Schema（`metrics/<app-id>/latest.json`）及初始数据输入方式（人工周报脚本或外部统计源拉取）
- [ ] 确立非自触发标签契约（如 `agent:proposed`，不在 `MANAGED_LABELS` 内），确保所有自动开设的 Issue 必须经人工确认后再进入 `agent:ready`
- [ ] 实现定时任务：
  - [ ] 第 6 周砍/留评估（按五个核心指标对比阈值，生成人工决策简报 Issue）
  - [ ] 节点日历扫描（提前 30 天自动为匹配 App 开设 `agent:proposed` 准备 Issue）
  - [ ] 中央实验日志周期汇总与跨 App 教训提炼（生成知识层更新提议 PR）
  - [ ] App 间互推机会评估与互推提议 Issue
- [ ] 预留单 App 升级为宠物阶段（`pet`）后在 App 内部按职能拆分子 Agent 的演进接口
