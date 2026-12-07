# 📋 Architecture Decision Records (ADR)

> 架构决策记录 - MemoryNexus 项目关键决策文档

## 📁 目录结构

```
decisions/
├── ADR-001-backend-language.md    ✅ Rust + Axum 后端选型
├── ADR-002-cognitive-lens-memory.md ✅ Cognitive Lens Memory 产品方向
├── ADR-002-storage-abstraction.md ✅ 存储层抽象设计
├── ADR-003-vector-database.md    ✅ Qdrant 向量数据库
├── ADR-004-whisper-deployment.md ✅ Whisper 语音方案
├── ADR-005-project-naming.md     ✅ 项目命名选择
├── ADR-006-cli-agent-interface.md ✅ CLI + Agent 双模式接口
├── ADR-007-development-methodology.md ✅ 开发方法论
├── ADR-008-database-design.md    ✅ 数据库设计
├── ADR-009-rust-first-backend.md ✅ Rust-first 后端主线
├── ADR-010-memory-salience.md    ✅ Memory salience 与 automatic forgetting
├── ADR-011-contradiction-lifecycle.md ✅ Contradiction 生命周期
├── ADR-012-family-shared-cognitive-space.md ✅ 家庭与共享 Cognitive Space
├── ADR-013-thought-review-ui-mvp.md ✅ Thought Review UI MVP
├── ADR-014-namespace-feedback-loop.md ✅ Namespace 与 Feedback Loop 模型
├── ADR-015-supabase-integration.md ✅ Supabase 集成边界
├── ADR-016-local-first-trace-learning-runtime.md ✅ Local-first Trace Learning Runtime
├── ADR-017-sleep-based-memory-consolidation.md ✅ Sleep-based Memory Consolidation
├── ADR-018-long-term-feedback-engine.md ✅ Long-term Feedback Engine 定位
├── ADR-019-surfaces-adapters-engine.md ✅ Surfaces / Adapters / Engine 分层
├── ADR-020-dictation-coach-first-upstream-product.md ✅ Dictation Coach 首个上游产品
├── ADR-021-external-media-evidence-references.md ✅ 外部媒体证据引用
├── ADR-022-memorynexus-brand-semantics.md ✅ MemoryNexus 品牌语义
├── ADR-023-namespace-knowledge-refresh.md ✅ Namespace Knowledge Refresh
├── ADR-024-private-mac-mini-local-lab.md ✅ Private Mac mini Local Lab
├── ADR-025-personal-feedback-dogfood.md ✅ Personal Feedback Dogfood
├── ADR-026-loose-coupled-source-adapter-sync.md ✅ Loose-Coupled Source Adapter Synchronization
├── ADR-027-sqlite-cli-minimax-feedback-kernel.md ✅ SQLite CLI Personal Experiment Feedback Kernel
├── ADR-028-shared-task-memory.md ✅ MiniMax / Codex shared task memory (current priority)
├── ADR-029-repository-memory-workflows.md ✅ 仓库记忆接入与可重复工作流（R3/R4 已实现；部署验收独立）
├── ADR-030-current-knowledge-maintenance.md ✅ 当前有效知识维护（合同已冻结，G2–G4 与只读桥已合入；现役仓库验收在 #317）
└── ADR-031-cross-host-task-relay.md 📝 跨机任务接力与记忆同步边界（设计提案；配对同步切片 #363–#371 已合入主线，完整跨机接力验收待办）
```

## 跨机接力设计提案与配对同步切片

[ADR-031](ADR-031-cross-host-task-relay.md) 与[接力合同](../docs/task-memory-cross-host-contract.md)
交付 #347 的方案比较、身份/代码/执行权边界及八类故障推演。其配对同步小切片
（[#363–#371](https://github.com/blackfaced/MemoryNexus/issues/363)，PR `#354–#373`）
已合入主线；完整多机接力与真实往返验收仍以对应 GitHub Issue 为准。当前默认方向与其他 gate 保留。

## 当前默认方向

[ADR-030](ADR-030-current-knowledge-maintenance.md) 将“当前有效知识维护”纳入规划：
先验证订正能影响下一次实际工作，再推进跨记录整理与管理页面。
[#317](https://github.com/blackfaced/MemoryNexus/issues/317) 跟踪分阶段交付；
[#318](https://github.com/blackfaced/MemoryNexus/issues/318) 合同已冻结，G2–G4（#327–#329）与只读桥（#337/#340）已合入主线。
隔离模式真实 Codex 采用已留证，现役真实仓库接入验收仍待完成。

[ADR-029](ADR-029-repository-memory-workflows.md) 定义由 Skill 识别仓库既有机制，
复用 bootstrap 和 task CLI 接入记忆，再以共用脚本完成增量、独立 Lens 消费与外部文档
维护。具体文档及调度入口属于接入配置。R2 精确合同已接受，R3/R4 通过 #316 实现；
[R1–R6 issue](../docs/repository-memory-workflows-issues.md) 中 R5 安装和 R6 真实验收仍独立
推进。MCP 与维护脚本收编留待后续。

[ADR-028](ADR-028-shared-task-memory.md) 是当前优先交付切片：同一 owner 的目录任务在
MiniMax 与 Codex 间通过本地 CLI/JSON 和 SQLite 共享任务经验。它明确重开 ADR-027 的部分
产品边界，保留本地简单部署和原个人实验 gate；不恢复旧 HTTP/Surface roadmap。

[ADR-027](ADR-027-sqlite-cli-minimax-feedback-kernel.md) 保留个人实验产品合同：本地 SQLite
权威 ledger、用例级 CLI 和 MiniMax Skill，以 Observation、Recommendation、Experiment、
Outcome 四对象支持 personal experiment feedback。它以 #274 的 MiniMax 可行性验证为实施
前置条件；#274 已通过，并确认定时任务结果采用 owner-initiated pull，而非主动推送。

ADR-001 至 ADR-026 保留为历史决策与退役 runtime 的依据；除非 ADR-027 明确保留，不应把它们
解释为新的默认实现路线。

## 📖 ADR 是什么？

ADR（Architecture Decision Record）是记录重要架构决策的文档，包含：

| 字段 | 说明 |
|------|------|
| **状态** | 已接受 / 已废弃 / 待定 |
| **背景** | 决策的背景和动机 |
| **决策** | 最终的选择和理由 |
| **后果** | 正面/负面影响 |

## 🔗 相关资源

- [架构设计文档](../docs/architecture/README.md)
- [Cognitive Lens 路线图](../docs/cognitive-lens-roadmap.md)

## 📝 如何贡献新决策

1. 创建新文件 `ADR-00X-feature-name.md`
2. 使用标准模板
3. 更新本文档目录
4. 提交 PR

## 标准模板

```markdown
# ADR-00X: 决策标题

## 状态
✅ 已接受

## 背景
...

## 决策
...

## 后果
正面：
- ...

负面：
- ...

## 相关决策
- ADR-001: ...
```
