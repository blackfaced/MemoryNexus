# 桌宠人格模型 · 语料方案与数据规范

> 为一个「实时看屏幕、偶尔冒句话」的本地桌宠，构建人格 LoRA 所需的
> **语料规范、量化指标、清洗流水线、自迭代协议**，以及配套的机器可执行工具。
>
> 全部工具纯标准库实现，无第三方依赖，离线可用。

---

## 0. 30 秒速览

| 你的问题 | 答案在哪 |
|---|---|
| 这个桌宠到底该怎么做？ | `spec/00-桌宠场景与语料需求.md` |
| 数据长什么样？ | `spec/01-数据契约.md` + `schemas/` |
| 语料去哪找、怎么配比？ | `spec/02-来源与配比.md` |
| 「人味」怎么量化？ | `spec/03-人味指标.md` + `config/human_thresholds.json` |
| 怎么清洗、怎么验收？ | `spec/04-清洗与验收.md` |
| 怎么让模型自己迭代？ | `spec/05-自迭代与语料演化.md` |

**三条最容易踩的坑（详见对应文档）：**

1. **清洗会洗掉人味** —— 规整标点、润色文本、合并短句，做的每一件事都在把模型推回助手腔。`spec/01` §4.3 列了红线，`validate_corpus.py` 会拦截。
2. **自迭代会坍缩** —— 用模型自己的输出训练模型，输出会退化（Shumailov et al., *Nature* 2024）。`spec/05` 给了三层存储防火墙 + 多样性熔断。
3. **IDLE 不能用 LoRA 训** —— 训练语料撑不起"永不重复"，训出来必然复读。`spec/00` §3.4 给了正确的做法。

---

## 1. 目录结构

```
corpus-spec/
├── spec/                          规范正文
│   ├── 00-桌宠场景与语料需求.md     产品形态 → 语料需求的翻译层
│   ├── 01-数据契约.md              记录结构、字段、渲染格式、切分与划分
│   ├── 02-来源与配比.md            来源分级、采集合规、配比方案
│   ├── 03-人味指标.md              量化指标定义与阈值（含桌宠 profile）
│   ├── 04-清洗与验收.md            清洗流水线、质量分级、验收清单
│   └── 05-自迭代与语料演化.md       自迭代机制、防坍缩、影子评测
│
├── schemas/                       JSON Schema（Draft 2020-12）
│   ├── corpus_record.schema.json      语料记录（主）
│   ├── observation_record.schema.json 观察记忆（L3）
│   ├── feedback_record.schema.json    用户反馈（Loop B）
│   └── candidate_record.schema.json   候选语料（L2）
│
├── config/
│   └── human_thresholds.json      指标阈值（含 desktop_pet / react_only profile）
│
├── templates/
│   ├── example_corpus.jsonl       示例语料（含刻意埋的坏样本）
│   └── persona_card.yaml          人格卡模板
│
└── scripts/                       工具（纯标准库）
    ├── validate_corpus.py         结构校验 + 红线检测 + PII 检测
    ├── score_humanlike.py         人味指标打分 + 多样性/坍缩监测
    ├── schema_check.py            零依赖 JSON Schema 校验器
    └── render_corpus.py           渲染成 mlx-lora 可读的训练文本
```

---

## 2. 工具用法

### 2.1 结构校验（红线检测）

```bash
python3 scripts/validate_corpus.py corpus.jsonl --profile desktop_pet
python3 scripts/validate_corpus.py corpus.jsonl --profile desktop_pet --strict
```

拦截的内容：
- 禁用预处理操作（`polish_text` / `normalize_punct` / `dedup_astral`）
- `meta.source == synthetic`（AI 生成语料红线）
- 轮次结构非法（奇数长度、不交替、首轮非 user）
- PII 泄漏（手机号/身份证/邮箱/银行卡/IP）
- 桌宠 profile 下的超长、列表、Markdown 输出
- `research_only` 语料混入训练集（`--strict` 升级为错误）

退出码：`0` 通过 / `1` 有问题 / `2` 无法校验。

### 2.2 人味指标打分

```bash
python3 scripts/score_humanlike.py corpus.jsonl \
    --profile desktop_pet \
    --out-annotated scored.jsonl \
    --out-report reports/human_ness_report.md \
    --min-grade B          # 只导出 A/B 级记录作为训练集
```

坍缩检测（对比上一轮生成集）：

```bash
python3 scripts/score_humanlike.py new_candidates.jsonl \
    --prev last_candidates.jsonl \
    --out-report reports/collapse_report.md
```

### 2.3 Schema 校验（离线环境可用）

```bash
python3 scripts/schema_check.py corpus.jsonl schemas/corpus_record.schema.json
```

### 2.4 渲染训练文本

```bash
echo '{"momo": "小魔"}' > personas.json
python3 scripts/render_corpus.py corpus.jsonl \
    -o train.jsonl \
    --persona-map personas.json \
    --format plain          # Base 模型用 plain；Instruct 用 chatml
```

输出每行 `{"text": "...", "assistant_spans": [[s,e], ...]}`，
可直接喂给 `mlx_lora`。

---

## 3. 全链路演示

```bash
cd corpus-spec

# ① 结构校验
python3 scripts/validate_corpus.py templates/example_corpus.jsonl --profile desktop_pet

# ② Schema 校验
python3 scripts/schema_check.py templates/example_corpus.jsonl schemas/corpus_record.schema.json

# ③ 人味打分 + 报告
python3 scripts/score_humanlike.py templates/example_corpus.jsonl \
    --profile desktop_pet --out-report reports/human_ness_report.md

# ④ 渲染训练文本
echo '{"momo": "小魔"}' > personas.json
python3 scripts/render_corpus.py templates/example_corpus.jsonl -o train.jsonl --persona-map personas.json
```

`templates/example_corpus.jsonl` 刻意包含 4 条坏样本
（`bad_0001`–`bad_0004`：助手味、LLM 润色红线、PII 泄漏、超长+列表），
用于演示校验器与打分器确实会拦截。

---

## 4. 从这里到第一次训练

| 步骤 | 动作 | 产出 |
|---|---|---|
| 1 | 建 `T0` 语料（自己的聊天记录/笔记） | 500+ 条锚点样本 |
| 2 | 选 1 个 T1 主社区 + 1~2 个次要社区 | 2000+ 条 |
| 3 | 人工标注 REACT（截图 + 一句评论） | 300–500 条 |
| 4 | 手写 IDLE 模板池 | 300–500 条（独立资产，不进训练） |
| 5 | 跑 ① ② ③ 三个工具 | 质检报告 |
| 6 | 建人类基线（抽 300–500 条原始样本跑打分器） | `human_baseline.json` |
| 7 | 按 `04` §4 验收清单逐条打勾 | 可训练数据集 |
| 8 | 渲染 → `mlx_lora` 训练 | adapter v1 |
| 9 | 固定评测集 + 盲测 A/B | 发布判定 |

> 步骤 6 经常被跳过，但它是唯一能告诉你"该补哪类语料"的方法。
> 差距最大的 2–3 项指标 = 最该补的数据方向。

---

## 5. 与后续工作的衔接

本规范**只覆盖语料与数据层**。未包含（但已预留接口）：

| 未覆盖 | 本规范已提供的接口 |
|---|---|
| 触发层（看屏幕、判断该不该说话） | `spec/00` §2 定义了触发层输出契约与限流参数 |
| VLM 打标 | `scene_summary` 字段即 VLM 输出 |
| 训练脚本与推理服务 | 渲染器输出格式即 `mlx-lora` 的输入契约 |
| 自迭代调度器 | `spec/05` 定义了三层存储、晋升门、熔断规则 |
| 影子评测 | `spec/05` §8 定义了评测集结构与发布门槛 |

---

## 6. 引用与依据

- **LoRA** — Hu et al., *LoRA: Low-Rank Adaptation of Large Language Models*, 2021
- **低秩更新与遗忘** — Biderman et al., *LoRA Learns Less and Forgets Less*, 2023
- **微调更新的内在维度** — Aghajanyan et al., *Intrinsic Dimensionality Explains the Effectiveness of Language Model Fine-Tuning*, 2020
- **模型坍缩** — Shumailov et al., *AI models collapse when trained on recursively generated data*, *Nature*, 2024
- **Apple Silicon LoRA 训练** — `ml-explore/mlx-lora`（Apple 官方 MLX 生态）

---

> ⚠️ **最后一句提醒**：这套规范里的所有指标都只能证明"不像 AI 助手"，
> **不能证明"像某个具体的人"**。指标管底线，盲测管上限。
> 任何一次"指标全绿"的宣告，都必须附一段人工阅读的样例作为佐证。
