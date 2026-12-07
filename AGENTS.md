# AGENTS.md

MemoryNexus 是面向单 owner 的本地任务记忆与个人实验反馈内核（Rust CLI + 稳定 JSON + SQLite WAL），并包含可选 macOS 桌面客户端「小魔」。

## Agent skills

### Issue tracker

可执行任务的唯一真源是 GitHub Issues（`blackfaced/MemoryNexus`），查询实时状态优先用 `gh issue list` / `gh issue view`。See [docs/agents/issue-tracker.md](docs/agents/issue-tracker.md).

### Triage labels

五类规范分诊标签（`needs-triage`、`needs-info`、`ready-for-agent`、`ready-for-human`、`wontfix`）。See [docs/agents/triage-labels.md](docs/agents/triage-labels.md).

### Domain docs

单上下文布局（根 `GLOSSARY.md` + `decisions/`，不使用 `docs/adr/`）。See [docs/agents/domain.md](docs/agents/domain.md).

## 导航指针（按改动分支按需读取）

- **术语与域边界**：[GLOSSARY.md](GLOSSARY.md)（区分现役任务/实验术语与已冻结历史术语）。
- **任务记忆 CLI / SQLite / 跨客户端协议**（ADR-028）：[ADR-028](decisions/ADR-028-shared-task-memory.md)、[task-memory-contract.md](docs/task-memory-contract.md)、[task-memory-onboarding.md](docs/task-memory-onboarding.md)、[acceptance/task-memory-cross-client.md](docs/acceptance/task-memory-cross-client.md)。
- **仓库记忆接入、增量与 Lens 工作流**（ADR-029）：[ADR-029](decisions/ADR-029-repository-memory-workflows.md)、[repository-memory-workflows-contract.md](docs/repository-memory-workflows-contract.md)、[repository-memory-v1.md](docs/repository-memory-v1.md)。
- **当前有效知识维护与只读桥**（ADR-030 / `#317`）：[ADR-030](decisions/ADR-030-current-knowledge-maintenance.md)、[current-knowledge-contract.md](docs/current-knowledge-contract.md)。
- **跨机任务接力与配对同步**（ADR-031 / `#347`、`#363–#371`）：[ADR-031](decisions/ADR-031-cross-host-task-relay.md)、[task-memory-cross-host-contract.md](docs/task-memory-cross-host-contract.md)。
- **小魔 macOS 桌面客户端**（Swift + Python）：[apps/xiaomo/README.md](apps/xiaomo/README.md)。
- **个人实验四对象内核与收缩 gate**（ADR-027 / `#273`、`#282–#286`）：[ADR-027](decisions/ADR-027-sqlite-cli-minimax-feedback-kernel.md)、[README.md](README.md)。
- **依赖顺序与路线图总览**：[docs/TODO.md](docs/TODO.md)（静态概览，实时状态以 GitHub Issues 为准）。
- **代码评审判断标准（Review 阶段读取）**：[CODING_STANDARDS.md](CODING_STANDARDS.md)。

## 全局硬边界

- **单一内核与隔离账本**：权威状态仅保存在本地 SQLite WAL 并经由 compiled Rust CLI 读写；任务账本与个人实验账本严格分离，读取失败时直接报错，不切换库、不依赖聊天历史或隐藏记忆。
- **Owner 精确摘要确认**：所有权威写入（四对象实验记录；任务 instruction、纠正、撤回；bootstrap/apply manifest）都必须取得 owner 对该次精确内容或 manifest SHA-256 的明确确认。上游变动导致已批准摘要失效时，重新出 preview 并回到 owner 确认新摘要后再执行；`--approve <digest>` 只校验快照匹配，不能替代 owner 确认。
- **实测与模拟分离**：跨客户端或真实任务验收必须使用真实客户端与真实入口，不得仅改 `client` 标签或以模拟预检关闭真实验收票（`#301`、`#313`、`#283`）。`#301` 独立于 `#283`，不得提前触发 `#284–#286` 的 legacy 收缩删除。
- **冻结的 Legacy Runtime**：ADR-027 之前的 Rust+Axum、PostgreSQL、Qdrant、REST/MCP、Surface Gateway、`CognitiveSpace`/Adapters 处于冻结态；仅允许修复阻断安全运行、审阅或后续收缩的缺陷，不扩张功能或 schema。

## 工程与交付纪律

- 每个实现 issue 在独立 branch / worktree 上开发，不在 `main` 上直接实现；遇到跨 issue 依赖、文件 ownership 或 ADR 冲突时停止并报告。
- 除非用户明确要求，默认不执行 commit、push、创建或合并 PR、关闭 issue。
- 交付前运行与改动对应的本地验证（CI 覆盖 Rust `fmt`/`clippy`/`build`/`test`、Python 回归与 `xiaomo-macos`）；最终报告须列出：changed files、验证命令与结果、未验证项、与 ADR/issue 的偏差。
