# 人味指标报告

- profile：`desktop_pet`
- 记录数：11　回复数：13　总字符：340
- 平均回复长度：24.38　长度变异系数：0.663

## 指标达标情况

| 指标 | 实际值 | 目标 | 底线/上限 | 级别 | 判定 |
|---|---:|---:|---|---|---|
| `assistant_marker_rate` | 4.118 | 0.3 | 目标 0.3 | A | ❌（超过上限 1.5） |
| `first_person_rate` | 1.176 | 3.0 | 目标 3.0 | A | ❌（低于底线 1.5） |
| `oral_marker_rate` | 0.882 | 4.0 | 目标 4.0 | A | ❌（低于底线 2.0） |
| `stance_marker_rate` | 0.0 | 2.5 | 目标 2.5 | A | ❌（低于底线 1.0） |
| `typo_rate` | 0.0 | 0.4 | 目标 0.4 | A | ❌（低于底线 0.02） |
| `repeat_rate` | 18.519 | 1.5 | 目标 1.5 | A | ❌（超过上限 12.0） |
| `grade_d_rate` | 0.091 | 0.0 | 目标 0.0 | A | ❌（超过上限 0.0） |
| `max_len_violation_rate` | 0.143 | 0.0 | 目标 0.0 | A | ❌（超过上限 0.02） |
| `assertion_rate` | 0.0 | 3.5 | 目标 3.5 | B | ❌（低于底线 2.0） |
| `scenario_top_ratio` | 0.875 | 0.2 | 目标 0.2 | B | ❌（超过上限 0.35） |
| `multi_turn_rate` | 0.091 | 0.25 | 目标 0.25 | C | ❌（低于底线 0.1） |
| `reply_len_cv` | 0.663 | 0.7 | 目标 0.7 | A | ✅ |
| `short_rate` | 0.333 | 0.3 | 目标 0.3 | A | ✅ |
| `list_block_rate` | 0.0 | 3.0 | 目标 3.0 | A | ✅ |
| `markdown_rate` | 0.0 | 0.0 | 目标 0.0 | A | ✅ |
| `no_solution_rate` | 0.818 | 0.45 | 目标 0.45 | A | ✅ |
| `high_noise_rate` | 0.0 | 0.0 | 目标 0.0 | A | ✅ |
| `clean_record_rate` | 0.182 | 0.3 | 目标 0.3 | A | ✅ |
| `distinct_3` | 0.7143 | 0.7 | 目标 0.7 | A | ✅ |
| `self_bleu_proxy` | 0.1192 | 0.15 | 目标 0.15 | A | ✅ |
| `first_token_entropy` | 0.9639 | 0.8 | 目标 0.8 | A | ✅ |
| `p95_p50_ratio` | 3.235 | 3.0 | 目标 3.0 | B | ✅ |
| `long_rate` | 0.0 | 0.15 | 目标 0.15 | B | ✅ |
| `hedge_rate` | 0.0 | 1.5 | 目标 1.5 | B | ✅ |
| `assertion_hedge_ratio` | n/a | 1.8 | 目标 1.8 | B | ✅（无定义，已跳过） |
| `punct_anomaly_rate` | 34.783 | 45.0 | 目标 45.0 | B | ✅ |
| `self_correct_rate` | 7.692 | 1.0 | 目标 1.0 | C | ✅ |
| `followup_rate` | 0.273 | 0.18 | 目标 0.18 | C | ✅ |

**未达标项：11 / 28**

- `assistant_marker_rate` = 4.118（级别 A）——超过上限 1.5
- `first_person_rate` = 1.176（级别 A）——低于底线 1.5
- `oral_marker_rate` = 0.882（级别 A）——低于底线 2.0
- `stance_marker_rate` = 0.0（级别 A）——低于底线 1.0
- `typo_rate` = 0.0（级别 A）——低于底线 0.02
- `repeat_rate` = 18.519（级别 A）——超过上限 12.0
- `grade_d_rate` = 0.091（级别 A）——超过上限 0.0
- `max_len_violation_rate` = 0.143（级别 A）——超过上限 0.02
- `assertion_rate` = 0.0（级别 B）——低于底线 2.0
- `scenario_top_ratio` = 0.875（级别 B）——超过上限 0.35
- `multi_turn_rate` = 0.091（级别 C）——低于底线 0.1

## 质量等级分布

| 等级 | 条数 | 占比 |
|---|---:|---:|
| A | 5 | 45.5% |
| B | 3 | 27.3% |
| C | 3 | 27.3% |
| D | 0 | 0.0% |

## 单样本告警

| 告警 | 命中条数 | 含义 |
|---|---:|---|
| `over_deduped` | 4 | 疑似被过度去重 |
| `low_first_person` | 4 | 第一人称密度过低 |
| `over_polished` | 3 | 疑似被润色（错别字率过低） |
| `over_normalized` | 3 | 标点被规整（人类特征缺失） |
| `assistant_heavy` | 2 | 助手味标记 ≥3 次 |
| `assistant_marker_rate_high` | 2 | 助手味密度过高 |
| `too_long_for_profile` | 2 | 超出 profile 长度上限 |
| `repetitive` | 2 | 重复度过高 |

## 多样性 / 坍缩监测

- `n_texts` = 13
- `self_bleu_proxy` = 0.1192
- `distinct_3` = 0.7143
- `ngram_overlap_prev` = None
- `len_trend` = None
- `mean_len` = 26.15
- `first_token_entropy` = 0.9639
- `n_scenarios` = 2
- `scenario_coverage` = 1.0
- `scenario_top_ratio` = 0.875
- `scenario_distribution` = {'scene_changed': 7, 'error_detected': 1}

> 未触发熔断条件。

---

> ⚠️ 指标全绿不等于人味达成。必须附带人工阅读样例作为佐证（spec/03 §11）。