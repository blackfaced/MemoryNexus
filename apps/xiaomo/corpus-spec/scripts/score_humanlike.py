#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
人味指标打分器 —— Corpus Human-ness Scorer

把 spec/03-人味指标.md 里的定义变成可计算的指标。

支持两种记录结构（由 utterance_class 区分）：
  1) 通用多轮：{"turns": [{"role": "user"|"assistant", "content": "..."}]}
  2) 桌宠单句：{"utterance_class": "REACT", "utterance_text": "...", "scene_summary": "..."}

用法：
  python3 score_humanlike.py corpus.jsonl \\
      --config ../config/human_thresholds.json \\
      --profile desktop_pet \\
      --out-annotated annotated.jsonl \\
      --out-report reports/human_ness_report.md

  # 与上一轮生成集比较，检测坍缩
  python3 score_humanlike.py new_candidates.jsonl --prev last_candidates.jsonl --out-report report.md

纯标准库实现，无第三方依赖。
"""

from __future__ import annotations

import argparse
import json
import math
import re
import statistics
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

# ----------------------------------------------------------------------------
# 文本工具
# ----------------------------------------------------------------------------

CJK_RE = re.compile(r"[一-鿿]")
SENT_SPLIT_RE = re.compile(r"[。！？!?；;\n]")
TERMINALS = set("。！？!?…～~")
QUESTION_RE = re.compile(r"[？?]|怎么办|要不要|是不是|好不好|行不行|咋办")
SOLUTION_RE = re.compile(
    r"建议|你可以|你应该|不妨|试试|推荐|方案|可以先|最好|不如|做法是|步骤"
)
MARKDOWN_RE = re.compile(r"\*\*|##|```|`|!\[[^\]]*\]\(|\[[^\]]+\]\(")


def cjk_chars(text: str) -> int:
    return len(CJK_RE.findall(text))


def safe_div(a: float, b: float) -> float:
    return a / b if b else 0.0


def percentile(values: Sequence[float], q: float) -> float:
    """线性插值分位数，q ∈ [0, 100]。"""
    if not values:
        return 0.0
    s = sorted(values)
    if len(s) == 1:
        return float(s[0])
    pos = (len(s) - 1) * (q / 100.0)
    lo = math.floor(pos)
    hi = math.ceil(pos)
    if lo == hi:
        return float(s[int(pos)])
    return float(s[lo] + (s[hi] - s[lo]) * (pos - lo))


def cv(values: Sequence[float]) -> float:
    """变异系数 σ/μ。"""
    if len(values) < 2:
        return 0.0
    mu = statistics.mean(values)
    if mu == 0:
        return 0.0
    return statistics.pstdev(values) / mu


def char_ngrams(text: str, n: int = 3) -> set:
    t = CJK_RE.sub(" ", text)
    t = re.sub(r"\s+", "", t)
    if len(t) < n:
        return {t} if t else set()
    return {t[i : i + n] for i in range(len(t) - n + 1)}


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def repeat_detail(text: str, n: int = 3) -> tuple:
    """返回 (重复 n-gram 数, n-gram 总数)。"""
    t = CJK_RE.sub(" ", text)
    t = re.sub(r"\s+", "", t)
    if len(t) < n + 1:
        return 0, 0
    grams = [t[i : i + n] for i in range(len(t) - n + 1)]
    c = Counter(grams)
    repeated = sum(v - 1 for v in c.values() if v > 1)
    return repeated, len(grams)


def repeat_ratio(text: str, n: int = 3) -> float:
    """字符 n-gram 重复占比（越高说明越复读）。"""
    dup, total = repeat_detail(text, n)
    return safe_div(dup, total) * 100.0


def punct_detail(text: str) -> tuple:
    """返回 (未以终止标点收尾的句数, 总句数)。

    注意：切句必须保留终止符，否则会把「有句号」的句子误判为「缺句号」。
    用带捕获组的 split，把分隔符交替保留下来。
    """
    parts = re.split(r"([。！？!?…])", text)
    segs: List[tuple] = []
    for i in range(0, len(parts) - 1, 2):
        seg = parts[i].strip()
        if seg:
            segs.append((seg, parts[i + 1]))
    tail = parts[-1].strip() if parts else ""
    if tail:
        segs.append((tail, ""))
    if not segs:
        return 0, 0
    bad = sum(1 for _s, d in segs if d not in TERMINALS)
    return bad, len(segs)


def punct_anomaly_ratio(text: str) -> float:
    """句子未以终止标点收尾的比例（人类常省略句号，模型极少省略）。"""
    bad, total = punct_detail(text)
    return safe_div(bad, total) * 100.0


def count_hits(text: str, markers: Iterable[str]) -> int:
    n = 0
    for m in markers:
        if m and m in text:
            n += text.count(m)
    return n


# ----------------------------------------------------------------------------
# 配置
# ----------------------------------------------------------------------------


class Config:
    def __init__(self, raw: Dict[str, Any]):
        self.raw = raw
        self.assistant_markers = raw.get("assistant_markers", {})
        self.oral_markers = raw.get("oral_markers", [])
        self.self_correct_markers = raw.get("self_correct_markers", [])
        self.hedge_markers = raw.get("hedge_markers", [])
        self.assertion_markers = raw.get("assertion_markers", [])
        self.stance_markers = raw.get("stance_markers", [])
        self.typo_patterns = raw.get("typo_patterns", [])
        self.list_line_re = re.compile(raw.get("list_line_regex", r"^\s*[-*]\s+"))
        self.profiles = raw.get("profiles", {})
        self.persona_overrides = raw.get("persona_overrides", {})
        self.diversity_guard = raw.get("diversity_guard", {})

    def profile(self, name: str) -> Dict[str, Any]:
        p = dict(self.profiles.get(name) or self.profiles.get("default") or {})
        p.pop("_comment", None)
        return p

    def for_persona(self, profile: Dict[str, Any], persona_id: Optional[str]):
        """合并角色级覆盖。底线项只允许调高（更严），不允许调低。"""
        ov = self.persona_overrides.get(persona_id or "")
        if not ov:
            return profile
        merged = dict(profile)
        for key, rule in ov.items():
            base = merged.get(key, {})
            new = dict(base)
            if "min" in rule and "min" in base:
                new["min"] = max(base["min"], rule["min"])
            elif "min" in rule:
                new["min"] = rule["min"]
            if "max" in rule and "max" in base:
                new["max"] = min(base["max"], rule["max"])
            elif "max" in rule:
                new["max"] = rule["max"]
            if "target" in rule:
                new["target"] = rule["target"]
            if "grade" in rule:
                new["grade"] = rule["grade"]
            merged[key] = new
        return merged


# ----------------------------------------------------------------------------
# 记录处理
# ----------------------------------------------------------------------------


def assistant_texts(rec: Dict[str, Any]) -> List[str]:
    """抽取一条记录的 assistant 侧文本。"""
    if rec.get("utterance_text"):
        return [rec["utterance_text"]]
    out = []
    for t in rec.get("turns", []) or []:
        if t.get("role") == "assistant":
            out.append(t.get("content", ""))
    return out


def all_texts(rec: Dict[str, Any]) -> List[str]:
    if rec.get("utterance_text"):
        return [rec["utterance_text"]]
    return [t.get("content", "") for t in rec.get("turns", []) or []]


def score_record(rec: Dict[str, Any], cfg: Config) -> Dict[str, Any]:
    """计算单条记录的人味指标。"""
    replies = assistant_texts(rec)
    joined = "".join(replies)
    total_chars = len(joined)
    n_cjk = cjk_chars(joined)

    # 助手味标记
    marker_hits = 0
    marker_breakdown: Dict[str, int] = {}
    for kind, markers in cfg.assistant_markers.items():
        h = count_hits(joined, markers)
        marker_breakdown[kind] = h
        marker_hits += h

    lengths = [len(r) for r in replies]
    lines = [ln for r in replies for ln in r.split("\n")]
    list_lines = sum(1 for ln in lines if cfg.list_line_re.match(ln))
    list_blocks = sum(
        1 for r in replies if any(cfg.list_line_re.match(ln) for ln in r.split("\n"))
    )

    typo_hits = sum(joined.count(p) for p in cfg.typo_patterns)
    first_person_hits = count_hits(joined, ["我", "我们"])
    oral_hits = count_hits(joined, cfg.oral_markers)
    self_correct_hits = count_hits(joined, cfg.self_correct_markers)
    hedge_hits = count_hits(joined, cfg.hedge_markers)
    assertion_hits = count_hits(joined, cfg.assertion_markers)
    stance_hits = count_hits(joined, cfg.stance_markers)
    markdown_hits = len(MARKDOWN_RE.findall(joined))

    # 重复度：返回 (重复 n-gram 数, n-gram 总数)，供汇总时池化计算
    dup_count, ngram_total = repeat_detail(joined)
    # 标点异常：返回 (异常句数, 总句数)
    bad_sents, tot_sents = punct_detail(joined)

    return {
        # ---- 原始计数（供汇总池化） ----
        "assistant_marker_hits": marker_hits,
        "first_person_hits": first_person_hits,
        "oral_marker_hits": oral_hits,
        "self_correct_hits": self_correct_hits,
        "hedge_hits": hedge_hits,
        "assertion_hits": assertion_hits,
        "stance_hits": stance_hits,
        "markdown_hits": markdown_hits,
        "typo_hits": typo_hits,
        "list_block_count": list_blocks,
        "list_line_count": list_lines,
        "repeat_dup_count": dup_count,
        "ngram_total": ngram_total,
        "punct_bad_sents": bad_sents,
        "punct_total_sents": tot_sents,
        # ---- 派生比率（单条记录级） ----
        "assistant_marker_breakdown": marker_breakdown,
        "assistant_marker_rate": round(safe_div(marker_hits, total_chars) * 100, 3),
        "reply_count": len(replies),
        "reply_lengths": lengths,
        "reply_len_mean": round(safe_div(sum(lengths), len(lengths)), 1),
        "total_chars": total_chars,
        "cjk_chars": n_cjk,
        "first_person_rate": round(safe_div(first_person_hits, total_chars) * 100, 3),
        "oral_marker_rate": round(safe_div(oral_hits, total_chars) * 100, 3),
        "self_correct_rate": round(safe_div(self_correct_hits, max(1, len(replies))), 3),
        "hedge_rate": round(safe_div(hedge_hits, total_chars) * 100, 3),
        "assertion_rate": round(safe_div(assertion_hits, total_chars) * 100, 3),
        "stance_marker_rate": round(safe_div(stance_hits, total_chars) * 100, 3),
        "list_block_rate": round(safe_div(list_blocks, len(replies)) * 100, 3),
        "list_line_rate": round(safe_div(list_lines, max(1, len(lines))) * 100, 3),
        "markdown_rate": round(safe_div(markdown_hits, total_chars) * 100, 3),
        "typo_rate": round(safe_div(typo_hits, total_chars) * 100, 3),
        "repeat_rate": round(safe_div(dup_count, ngram_total) * 100, 3),
        "punct_anomaly_rate": round(safe_div(bad_sents, tot_sents) * 100, 3),
        "has_solution": bool(SOLUTION_RE.search(joined)),
        "has_followup": bool(QUESTION_RE.search(joined)),
        "turn_count": len(rec.get("turns", []) or []),
    }


# ----------------------------------------------------------------------------
# 汇总
# ----------------------------------------------------------------------------


def aggregate(records: List[Dict[str, Any]], scored: List[Dict[str, Any]], profile: Dict[str, Any]) -> Dict[str, Any]:
    lengths: List[float] = []
    for s in scored:
        lengths.extend(s["reply_lengths"])
    for rec in records:
        if rec.get("utterance_text"):
            lengths.append(len(rec["utterance_text"]))

    total_chars = sum(s["total_chars"] for s in scored)
    n_replies = sum(s["reply_count"] for s in scored)
    n_records = max(1, len(scored))

    agg: Dict[str, Any] = {
        "n_records": len(records),
        "n_replies": n_replies,
        "total_chars": total_chars,
        "reply_len_mean": round(safe_div(sum(lengths), len(lengths)), 2),
        "reply_len_cv": round(cv(lengths), 3),
        "p95_p50_ratio": round(
            safe_div(percentile(lengths, 95), percentile(lengths, 50)), 3
        ),
        "short_rate": round(
            safe_div(sum(1 for x in lengths if x <= 15), len(lengths)), 3
        ),
        "long_rate": round(
            safe_div(sum(1 for x in lengths if x > 400), len(lengths)), 3
        ),
    }

    def pooled(count_key: str, denom: float) -> float:
        """汇总计数 / 汇总分母 —— 比率类指标必须池化，不能平均每条记录的比率。"""
        return round(safe_div(sum(s[count_key] for s in scored), denom) * 100, 3)

    # 每百字类指标
    agg["assistant_marker_rate"] = pooled("assistant_marker_hits", total_chars)
    agg["first_person_rate"] = pooled("first_person_hits", total_chars)
    agg["oral_marker_rate"] = pooled("oral_marker_hits", total_chars)
    agg["hedge_rate"] = pooled("hedge_hits", total_chars)
    agg["assertion_rate"] = pooled("assertion_hits", total_chars)
    agg["stance_marker_rate"] = pooled("stance_hits", total_chars)
    agg["markdown_rate"] = pooled("markdown_hits", total_chars)
    agg["typo_rate"] = pooled("typo_hits", total_chars)

    # 每回复类指标
    agg["self_correct_rate"] = pooled("self_correct_hits", n_replies)
    agg["list_block_rate"] = pooled("list_block_count", n_replies)

    # 比值型指标（分母不是字符/回复数）
    agg["repeat_rate"] = round(
        safe_div(
            sum(s["repeat_dup_count"] for s in scored),
            sum(s["ngram_total"] for s in scored),
        ) * 100,
        3,
    )
    agg["punct_anomaly_rate"] = round(
        safe_div(
            sum(s["punct_bad_sents"] for s in scored),
            sum(s["punct_total_sents"] for s in scored),
        ) * 100,
        3,
    )

    # 无弱化词时比值无定义 → None（跳过判定），由 assertion_rate 本身兜底
    agg["assertion_hedge_ratio"] = (
        round(safe_div(agg["assertion_rate"], agg["hedge_rate"]), 3)
        if agg["hedge_rate"] > 0
        else None
    )
    agg["no_solution_rate"] = round(
        safe_div(sum(1 for s in scored if not s["has_solution"]), n_records), 3
    )
    agg["followup_rate"] = round(
        safe_div(sum(1 for s in scored if s["has_followup"]), n_records), 3
    )
    agg["multi_turn_rate"] = round(
        safe_div(sum(1 for s in scored if s["turn_count"] >= 4), n_records), 3
    )
    high_noise = sum(
        1
        for r in records
        if (r.get("meta", {}) or {}).get("noise_level") == "high"
    )
    grade_d = sum(
        1 for r in records if (r.get("meta", {}) or {}).get("quality_grade") == "D"
    )
    # 过度净化检测：单条记录同时满足"零错别字 + 标点高度规整 + 无重复"视为"过于干净"
    clean = sum(
        1
        for s in scored
        if s["total_chars"] >= 20
        and s["typo_rate"] <= 0.02
        and s["punct_anomaly_rate"] < 20.0
        and s["repeat_rate"] < 0.5
    )
    agg["clean_record_rate"] = round(safe_div(clean, n_records), 3)

    agg["high_noise_rate"] = round(safe_div(high_noise, n_records), 3)
    agg["grade_d_rate"] = round(safe_div(grade_d, n_records), 3)

    max_chars = profile.get("max_reply_chars")
    if max_chars:
        over = sum(1 for x in lengths if x > max_chars)
        agg["max_len_violation_rate"] = round(safe_div(over, len(lengths)), 3)
        agg["max_reply_chars"] = max_chars

    return agg


def evaluate(
    agg: Dict[str, Any],
    profile: Dict[str, Any],
    extra: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """按阈值判定每项指标的达标情况。extra 里的指标（如多样性）一并参与判定。"""
    pool = dict(agg)
    if extra:
        pool.update({k: v for k, v in extra.items() if v is not None})
    results = []
    for key, rule in profile.items():
        if not isinstance(rule, dict) or key not in pool:
            continue
        val = pool[key]
        if val is None:
            # 指标无定义（如无弱化词时的比值）→ 跳过判定
            results.append(
                {
                    "metric": key,
                    "value": None,
                    "grade": rule.get("grade", "B"),
                    "pass": True,
                    "notes": ["无定义，已跳过"],
                    "target": rule.get("target"),
                }
            )
            continue
        ok = True
        notes = []
        if rule.get("min") is not None and val < rule["min"]:
            ok = False
            notes.append(f"低于底线 {rule['min']}")
        if rule.get("max") is not None and val > rule["max"]:
            ok = False
            notes.append(f"超过上限 {rule['max']}")
        results.append(
            {
                "metric": key,
                "value": val,
                "grade": rule.get("grade", "B"),
                "pass": ok,
                "notes": notes,
                "target": rule.get("target"),
            }
        )
    results.sort(key=lambda r: (r["pass"], r["grade"]))
    return results


def flag_record(rec: Dict[str, Any], s: Dict[str, Any], profile: Dict[str, Any]) -> List[str]:
    """单样本告警。短样本（<20 字）不做单样本判定。"""
    flags: List[str] = []
    if s["total_chars"] < 20:
        return flags

    if s["assistant_marker_hits"] >= 3:
        flags.append("assistant_heavy")
    if s["assistant_marker_rate"] > 3.0:
        flags.append("assistant_marker_rate_high")
    if s["list_block_rate"] > 40:
        flags.append("list_heavy")
    if s["markdown_rate"] > 3.0:
        flags.append("markdown_heavy")
    if s["typo_rate"] > 1.5:
        flags.append("noise_high")
    if s["typo_rate"] < 0.02 and s["punct_anomaly_rate"] < 20.0:
        flags.append("over_polished")
    if s["repeat_rate"] > 6.0:
        flags.append("repetitive")
    if s["repeat_rate"] < 0.1:
        flags.append("over_deduped")
    if s["punct_anomaly_rate"] < 0.2:
        flags.append("over_normalized")
    if s["reply_count"] > 0 and s["first_person_rate"] < 0.8:
        flags.append("low_first_person")

    max_chars = profile.get("max_reply_chars")
    if max_chars and s["reply_len_mean"] > max_chars:
        flags.append("too_long_for_profile")
    return flags


def grade_of(flags: Sequence[str]) -> str:
    if not flags:
        return "A"
    if any(f in ("assistant_heavy", "noise_high", "too_long_for_profile") for f in flags):
        return "C"
    if len(flags) >= 3:
        return "C"
    return "B"


# ----------------------------------------------------------------------------
# 多样性 / 坍缩检测
# ----------------------------------------------------------------------------


def first_token_entropy(texts: Sequence[str]) -> float:
    """首字分布的归一化熵（0~1）。过低说明所有句子都以同样的字开头。"""
    if not texts:
        return 0.0
    heads = [t.strip()[0] for t in texts if t.strip()]
    if not heads:
        return 0.0
    counts = Counter(heads)
    n = len(heads)
    h = -sum((c / n) * math.log(c / n, 2) for c in counts.values())
    return round(h / math.log(len(counts), 2), 4) if len(counts) > 1 else 0.0


def diversity_metrics(
    texts: Sequence[str],
    prev_texts: Optional[Sequence[str]] = None,
    records: Optional[Sequence[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {"n_texts": len(texts)}

    grams = [char_ngrams(t, 3) for t in texts]
    grams = [g for g in grams if g]
    if len(grams) >= 2:
        pairs, sims = 0, 0.0
        for i in range(len(grams)):
            for j in range(i + 1, len(grams)):
                sims += jaccard(grams[i], grams[j])
                pairs += 1
        out["self_bleu_proxy"] = round(sims / pairs, 4) if pairs else 0.0
    else:
        out["self_bleu_proxy"] = 0.0

    all_grams: set = set()
    for g in grams:
        all_grams |= g
    total_grams = sum(len(g) for g in grams)
    out["distinct_3"] = round(safe_div(len(all_grams), total_grams), 4)

    if prev_texts:
        prev_grams = set()
        for t in prev_texts:
            prev_grams |= char_ngrams(t, 3)
        inter = len(all_grams & prev_grams)
        union = len(all_grams | prev_grams)
        out["ngram_overlap_prev"] = round(safe_div(inter, union), 4)
        out["prev_mean_len"] = round(
            safe_div(sum(len(t) for t in prev_texts), len(prev_texts)), 2
        )
        out["len_trend"] = round(
            safe_div(sum(len(t) for t in texts), len(texts)) - out["prev_mean_len"], 2
        )
    else:
        out["ngram_overlap_prev"] = None
        out["len_trend"] = None

    out["mean_len"] = round(safe_div(sum(len(t) for t in texts), len(texts)), 2)
    out["first_token_entropy"] = first_token_entropy(texts)

    # 场景覆盖率：已覆盖的场景类型数 / 语料中出现的场景类型总数
    if records is not None:
        scen = Counter()
        for r in records:
            s = r.get("scenario_type") or r.get("trigger_event")
            if s:
                scen[s] += 1
        out["n_scenarios"] = len(scen)
        out["scenario_coverage"] = 1.0 if len(scen) else 0.0
        if scen:
            top = scen.most_common(1)[0][1]
            out["scenario_top_ratio"] = round(safe_div(top, sum(scen.values())), 4)
            out["scenario_distribution"] = dict(scen.most_common(20))
    return out


def check_guard(div: Dict[str, Any], prev_div: Optional[Dict[str, Any]], guard: Dict[str, Any]) -> List[Dict[str, Any]]:
    """熔断检查（spec/05 §7.3）。"""
    alerts: List[Dict[str, Any]] = []

    def add(name, cond, detail):
        if cond:
            alerts.append({"alert": name, "detail": detail})

    if prev_div:
        sb, psb = div.get("self_bleu_proxy"), prev_div.get("self_bleu_proxy")
        if sb is not None and psb:
            delta = sb - psb
            add(
                "self_bleu_rising",
                delta > guard.get("self_bleu_delta_max", 0.15),
                f"Δ={delta:.4f}",
            )
        d, pd_ = div.get("distinct_3"), prev_div.get("distinct_3")
        if d is not None and pd_:
            drop = (pd_ - d) / pd_ if pd_ else 0
            add(
                "distinct_n_dropping",
                drop > guard.get("distinct_n_drop_max", 0.10),
                f"drop={drop:.4f}",
            )
        ov = div.get("ngram_overlap_prev")
        if ov is not None:
            add(
                "overlap_with_prev_high",
                ov > guard.get("ngram_overlap_prev_max", 0.40),
                f"overlap={ov:.4f}",
            )
        lt = div.get("len_trend")
        if lt is not None and lt < 0:
            add(
                "length_shrinking",
                abs(lt) > guard.get("length_trend_drop_max", 0.15) * max(1, div.get("mean_len", 1)),
                f"trend={lt}",
            )
    return alerts


# ----------------------------------------------------------------------------
# 报告
# ----------------------------------------------------------------------------


def render_report(
    agg: Dict[str, Any],
    results: List[Dict[str, Any]],
    flags_summary: Counter,
    grade_dist: Counter,
    div: Dict[str, Any],
    alerts: List[Dict[str, Any]],
    profile_name: str,
) -> str:
    L: List[str] = []
    L.append("# 人味指标报告")
    L.append("")
    L.append(f"- profile：`{profile_name}`")
    L.append(f"- 记录数：{agg['n_records']}　回复数：{agg['n_replies']}　总字符：{agg['total_chars']}")
    L.append(f"- 平均回复长度：{agg['reply_len_mean']}　长度变异系数：{agg['reply_len_cv']}")
    L.append("")

    L.append("## 指标达标情况")
    L.append("")
    L.append("| 指标 | 实际值 | 目标 | 底线/上限 | 级别 | 判定 |")
    L.append("|---|---:|---:|---|---|---|")
    for r in results:
        rule_txt = ""
        target = r.get("target")
        if target is not None:
            rule_txt = f"目标 {target}"
        mark = "✅" if r["pass"] else "❌"
        note = ("（" + "；".join(r["notes"]) + "）") if r["notes"] else ""
        shown = "n/a" if r["value"] is None else r["value"]
        L.append(
            f"| `{r['metric']}` | {shown} | {target if target is not None else '—'} | "
            f"{rule_txt} | {r['grade']} | {mark}{note} |"
        )
    L.append("")

    failed = [r for r in results if not r["pass"]]
    L.append(f"**未达标项：{len(failed)} / {len(results)}**")
    if failed:
        L.append("")
        for r in failed:
            L.append(f"- `{r['metric']}` = {r['value']}（级别 {r['grade']}）——{'；'.join(r['notes'])}")
    L.append("")

    L.append("## 质量等级分布")
    L.append("")
    L.append("| 等级 | 条数 | 占比 |")
    L.append("|---|---:|---:|")
    for g in ("A", "B", "C", "D"):
        n = grade_dist.get(g, 0)
        L.append(f"| {g} | {n} | {safe_div(n, max(1, agg['n_records'])) * 100:.1f}% |")
    L.append("")

    L.append("## 单样本告警")
    L.append("")
    if not flags_summary:
        L.append("无告警。")
    else:
        L.append("| 告警 | 命中条数 | 含义 |")
        L.append("|---|---:|---|")
        meaning = {
            "assistant_heavy": "助手味标记 ≥3 次",
            "assistant_marker_rate_high": "助手味密度过高",
            "list_heavy": "列表块过多",
            "markdown_heavy": "Markdown 标记过多",
            "noise_high": "噪声过高（错别字率 >1.5%）",
            "over_polished": "疑似被润色（错别字率过低）",
            "repetitive": "重复度过高",
            "over_deduped": "疑似被过度去重",
            "over_normalized": "标点被规整（人类特征缺失）",
            "low_first_person": "第一人称密度过低",
            "too_long_for_profile": "超出 profile 长度上限",
        }
        for f, n in flags_summary.most_common():
            L.append(f"| `{f}` | {n} | {meaning.get(f, '—')} |")
    L.append("")

    L.append("## 多样性 / 坍缩监测")
    L.append("")
    for k, v in div.items():
        L.append(f"- `{k}` = {v}")
    L.append("")
    if alerts:
        L.append("### 🚨 熔断告警")
        L.append("")
        for a in alerts:
            L.append(f"- **{a['alert']}**：{a['detail']}")
        L.append("")
        L.append("> 按 spec/05 §7.3，中止本轮训练并回滚到上一个稳定 adapter。")
    else:
        L.append("> 未触发熔断条件。")
    L.append("")
    L.append("---")
    L.append("")
    L.append("> ⚠️ 指标全绿不等于人味达成。必须附带人工阅读样例作为佐证（spec/03 §11）。")
    return "\n".join(L)


# ----------------------------------------------------------------------------
# 主流程
# ----------------------------------------------------------------------------


def load_jsonl(path: Path) -> List[Dict[str, Any]]:
    out = []
    with path.open("r", encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError as e:
                print(f"[warn] {path}:{ln} JSON 解析失败：{e}", file=sys.stderr)
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="人味指标打分器")
    ap.add_argument("corpus", type=Path, help="输入 JSONL")
    ap.add_argument("--config", type=Path, default=Path(__file__).parent.parent / "config" / "human_thresholds.json")
    ap.add_argument("--profile", default="default", help="阈值 profile 名")
    ap.add_argument("--prev", type=Path, help="上一轮生成集（用于坍缩检测）")
    ap.add_argument("--out-annotated", type=Path, help="标注后的 JSONL 输出路径")
    ap.add_argument("--out-report", type=Path, help="Markdown 报告输出路径")
    ap.add_argument("--min-grade", default=None, choices=["A", "B", "C", "D"],
                    help="只输出等级不低于此的记录（用于筛训练集）")
    args = ap.parse_args()

    if not args.corpus.exists():
        print(f"[error] 找不到输入文件：{args.corpus}", file=sys.stderr)
        return 2

    cfg = Config(json.loads(args.config.read_text(encoding="utf-8")))
    profile = cfg.profile(args.profile)
    records = load_jsonl(args.corpus)
    if not records:
        print("[error] 输入为空", file=sys.stderr)
        return 2

    scored: List[Dict[str, Any]] = []
    flags_summary: Counter = Counter()
    grade_dist: Counter = Counter()
    annotated: List[Dict[str, Any]] = []

    for rec in records:
        persona_id = rec.get("persona_id")
        rec_profile = cfg.for_persona(profile, persona_id)
        s = score_record(rec, cfg)
        flags = flag_record(rec, s, rec_profile)
        grade = grade_of(flags)
        flags_summary.update(flags)
        grade_dist[grade] += 1

        new_rec = dict(rec)
        new_rec["human_metrics"] = {
            k: v for k, v in s.items() if k not in ("reply_lengths",)
        }
        new_rec["human_metrics"]["flags"] = flags
        new_rec["human_metrics"]["quality_grade_auto"] = grade
        annotated.append(new_rec)
        scored.append(s)

    agg = aggregate(records, scored, profile)

    all_texts_flat = []
    for rec in records:
        all_texts_flat.extend(assistant_texts(rec))
    div = diversity_metrics(all_texts_flat, records=records)

    prev_div = None
    if args.prev and args.prev.exists():
        prev_recs = load_jsonl(args.prev)
        prev_texts = []
        for r in prev_recs:
            prev_texts.extend(assistant_texts(r))
        prev_div = diversity_metrics(prev_texts, records=prev_recs)

    alerts = check_guard(div, prev_div, cfg.diversity_guard)

    # 多样性指标也纳入阈值判定
    div_results = evaluate(agg, profile, extra=div)
    results = sorted(
        {r["metric"]: r for r in div_results}.values(),
        key=lambda r: (r["pass"], r["grade"]),
    )

    report = render_report(agg, results, flags_summary, grade_dist, div, alerts, args.profile)

    if args.out_annotated:
        args.out_annotated.parent.mkdir(parents=True, exist_ok=True)
        order = {"A": 0, "B": 1, "C": 2, "D": 3}
        keep = []
        for rec in annotated:
            g = rec["human_metrics"]["quality_grade_auto"]
            if args.min_grade is None or order[g] <= order[args.min_grade]:
                keep.append(rec)
        with args.out_annotated.open("w", encoding="utf-8") as f:
            for rec in keep:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        print(f"[ok] 已写出 {len(keep)}/{len(annotated)} 条 → {args.out_annotated}")

    if args.out_report:
        args.out_report.parent.mkdir(parents=True, exist_ok=True)
        args.out_report.write_text(report, encoding="utf-8")
        print(f"[ok] 报告 → {args.out_report}")
    else:
        print(report)

    n_fail = sum(1 for r in results if not r["pass"])
    if alerts:
        print(f"[alert] 触发 {len(alerts)} 条熔断告警")
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
