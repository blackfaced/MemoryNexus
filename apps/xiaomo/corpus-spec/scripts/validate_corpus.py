#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
语料结构校验器 —— Corpus Validator

强制执行 spec/01-数据契约.md 与 spec/04 中的硬性规则：
  · 必填字段与类型
  · 轮次结构（交替 / 偶数 / user 开头）
  · id 唯一性
  · 长度上下限
  · 禁用预处理操作（红线）
  · PII 泄漏检测
  · 桌宠 profile 的长度/列表/Markdown 上限
  · research_only 语料混入训练集

用法：
  python3 validate_corpus.py corpus.jsonl --profile desktop_pet
  python3 validate_corpus.py corpus.jsonl --profile desktop_pet --strict
  # --strict 时 research_only 语料也视为错误

退出码：0 通过 / 1 发现问题 / 2 无法校验
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional

# ----------------------------------------------------------------------------
# 常量
# ----------------------------------------------------------------------------

FORBIDDEN_OPS = {
    "polish_text": "用 LLM 润色会洗掉人味（spec/01 §4.3 红线）",
    "normalize_punct": "标点规整会抹除人类标点习惯（红线）",
    "dedup_astral": "抹平重复表达会抹除情绪强度（红线）",
}

UTTERANCE_CLASSES = {"REACT", "ASK", "IDLE", "CHITCHAT"}
SPLITS = {"train", "val", "test"}
SOURCES = {
    "self", "manual", "forum", "qa_site", "blog", "social",
    "script", "transcript", "danmaku", "synthetic",
}
RIGHTS = {"user_owned", "licensed", "public_domain", "research_only", "pending_review"}
NOISE = {"low", "medium", "high"}
GRADES = {"A", "B", "C", "D"}
LANGS = {"zh", "zh-en-mix", "en"}

PII_PATTERNS = {
    "手机号": re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)"),
    "身份证": re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)"),
    "邮箱": re.compile(r"[\w.+-]+@[\w-]+\.[\w.]+"),
    "银行卡": re.compile(r"(?<!\d)\d{16,19}(?!\d)"),
    "IPv4": re.compile(r"(?<!\d)(?:\d{1,3}\.){3}\d{1,3}(?!\d)"),
}

# 脱敏后可接受的占位符
PII_PLACEHOLDER = re.compile(r"(xxx|XXX|\*\*\*|<手机号>|<邮箱>|REDACTED)")

MAX_TURNS = 12
MIN_TURNS = 2
MAX_RECORD_CHARS = 6000


# ----------------------------------------------------------------------------
# 校验
# ----------------------------------------------------------------------------


class Issue:
    __slots__ = ("level", "code", "msg", "rec_id")

    def __init__(self, level: str, code: str, msg: str, rec_id: str = ""):
        self.level = level
        self.code = code
        self.msg = msg
        self.rec_id = rec_id

    def __repr__(self) -> str:
        where = f"[{self.rec_id}] " if self.rec_id else ""
        return f"{self.level:5s} {where}{self.code}: {self.msg}"


def validate_record(rec: Dict[str, Any], idx: int, profile: Dict[str, Any], strict: bool) -> List[Issue]:
    issues: List[Issue] = []
    rid = rec.get("id") or f"#{idx}"

    def err(code: str, msg: str):
        issues.append(Issue("ERROR", code, msg, rid))

    def warn(code: str, msg: str):
        issues.append(Issue("WARN", code, msg, rid))

    # ---- 顶层必填 ----
    if "id" not in rec or not str(rec.get("id", "")).strip():
        err("MISSING_ID", "缺少 id")
    if not rec.get("persona_id"):
        err("MISSING_PERSONA", "缺少 persona_id")
    if rec.get("dataset_split") not in SPLITS:
        err("BAD_SPLIT", f"dataset_split 非法：{rec.get('dataset_split')!r}（应为 {sorted(SPLITS)}）")

    uclass = rec.get("utterance_class")
    if uclass is not None and uclass not in UTTERANCE_CLASSES:
        err("BAD_CLASS", f"utterance_class 非法：{uclass!r}")

    # ---- 红线：禁用预处理操作 ----
    meta = rec.get("meta") or {}
    ops = meta.get("preprocess_ops") or []
    for op in ops:
        if op in FORBIDDEN_OPS:
            err("FORBIDDEN_OP", f"使用了禁用操作 `{op}`：{FORBIDDEN_OPS[op]}")

    # ---- meta 校验 ----
    for f in ("source", "captured_at", "lang", "rights", "noise_level", "quality_grade", "has_pii"):
        if f not in meta:
            err("MISSING_META", f"meta 缺少 `{f}`")
    if meta.get("source") not in SOURCES:
        err("BAD_SOURCE", f"meta.source 非法：{meta.get('source')!r}")
    if meta.get("rights") not in RIGHTS:
        err("BAD_RIGHTS", f"meta.rights 非法：{meta.get('rights')!r}")
    if meta.get("noise_level") not in NOISE:
        err("BAD_NOISE", f"meta.noise_level 非法：{meta.get('noise_level')!r}")
    if meta.get("quality_grade") not in GRADES:
        err("BAD_GRADE", f"meta.quality_grade 非法：{meta.get('quality_grade')!r}")
    if meta.get("lang") not in LANGS:
        err("BAD_LANG", f"meta.lang 非法：{meta.get('lang')!r}")
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", str(meta.get("captured_at", ""))):
        err("BAD_DATE", f"meta.captured_at 格式应为 YYYY-MM-DD：{meta.get('captured_at')!r}")
    if meta.get("rights") == "research_only":
        (err if strict else warn)(
            "RESEARCH_ONLY",
            "rights=research_only 的语料不应进入训练集（用 --strict 升级为错误）",
        )
    if meta.get("source") == "synthetic":
        err("SYNTHETIC_SOURCE", "meta.source=synthetic 在人格训练集中属红线（spec/02 §5）")

    # ---- 内容结构 ----
    turns = rec.get("turns")
    utterance = rec.get("utterance_text")

    if uclass in ("REACT", "ASK", "IDLE"):
        if not utterance:
            err("MISSING_UTTERANCE", f"utterance_class={uclass} 需要 utterance_text")
        elif not turns:
            pass  # 单句语料允许 turns 为空
        if uclass == "REACT" and not rec.get("scene_summary"):
            err("MISSING_SCENE", "REACT 类需要 scene_summary")
    elif not turns:
        err("MISSING_TURNS", "缺少 turns")
    else:
        if len(turns) < MIN_TURNS:
            err("TOO_FEW_TURNS", f"turns 少于 {MIN_TURNS}：{len(turns)}")
        if len(turns) % 2 != 0:
            err("ODD_TURNS", f"turns 数量必须为偶数：{len(turns)}")
        if len(turns) > MAX_TURNS:
            warn("MANY_TURNS", f"turns 超过 {MAX_TURNS}：{len(turns)}")
        for i, t in enumerate(turns):
            if not isinstance(t, dict):
                err("BAD_TURN", f"turns[{i}] 不是对象")
                continue
            role = t.get("role")
            if role not in ("user", "assistant"):
                err("BAD_ROLE", f"turns[{i}].role 非法：{role!r}")
            if not isinstance(t.get("content"), str) or not t.get("content", "").strip():
                err("EMPTY_CONTENT", f"turns[{i}].content 为空")
        if turns and isinstance(turns[0], dict) and turns[0].get("role") != "user":
            err("FIRST_NOT_USER", "首个 turn 必须是 user")
        for i in range(1, len(turns)):
            if isinstance(turns[i], dict) and isinstance(turns[i - 1], dict):
                if turns[i].get("role") == turns[i - 1].get("role"):
                    err("NOT_ALTERNATING", f"turns[{i - 1}] 与 turns[{i}] 角色重复：{turns[i].get('role')!r}")

    # ---- 长度 ----
    texts = []
    if utterance:
        texts.append(utterance)
    for t in turns or []:
        if isinstance(t, dict) and t.get("role") == "assistant":
            texts.append(t.get("content", ""))

    total = sum(len(t) for t in texts)
    if total > MAX_RECORD_CHARS:
        warn("LONG_RECORD", f"assistant 侧总字符 {total} 超过 {MAX_RECORD_CHARS}")

    max_chars = profile.get("max_reply_chars")
    if max_chars:
        for t in texts:
            if len(t) > max_chars:
                err("TOO_LONG", f"单条回复 {len(t)} 字，超过 profile 上限 {max_chars}")
                break

    # ---- 桌宠 profile 专属 ----
    if max_chars:
        list_re = re.compile(r"^\s*(?:[-*+•]|\d+[.)、]|[①②③④⑤⑥⑦⑧⑨⑩]|[一二三四五六七八九十]+[、.])")
        for t in texts:
            if sum(1 for ln in t.split("\n") if list_re.match(ln)) > 0:
                err("LIST_IN_PET_OUTPUT", "桌宠输出不应包含列表结构")
                break
        for t in texts:
            if re.search(r"\*\*|##|```|`", t):
                err("MARKDOWN_IN_PET_OUTPUT", "桌宠输出不应包含 Markdown 标记")
                break

    # ---- PII ----
    body = "\n".join(texts)
    for label, pat in PII_PATTERNS.items():
        m = pat.search(body)
        if m:
            snippet = m.group(0)
            if PII_PLACEHOLDER.search(snippet):
                continue
            if meta.get("has_pii"):
                warn("PII_FLAGGED", f"检测到{label}（has_pii=true）：{snippet[:6]}***")
            else:
                err("PII_LEAK", f"检测到{label}且 meta.has_pii=false：{snippet[:6]}***")

    return issues


def main() -> int:
    ap = argparse.ArgumentParser(description="语料结构校验器")
    ap.add_argument("corpus", type=Path)
    ap.add_argument("--config", type=Path, default=Path(__file__).parent.parent / "config" / "human_thresholds.json")
    ap.add_argument("--profile", default="default")
    ap.add_argument("--strict", action="store_true", help="research_only 升级为错误")
    ap.add_argument("--max-errors", type=int, default=50, help="最多打印的错误条数")
    args = ap.parse_args()

    if not args.corpus.exists():
        print(f"[error] 找不到输入文件：{args.corpus}", file=sys.stderr)
        return 2

    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    profile = (cfg.get("profiles", {}).get(args.profile) or cfg.get("profiles", {}).get("default") or {})
    profile.pop("_comment", None)

    issues: List[Issue] = []
    seen_ids: Counter = Counter()
    n = 0

    with args.corpus.open("r", encoding="utf-8") as f:
        for idx, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            n += 1
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                issues.append(Issue("ERROR", "BAD_JSON", f"第 {idx} 行 JSON 解析失败：{e}", f"#{idx}"))
                continue
            if not isinstance(rec, dict):
                issues.append(Issue("ERROR", "BAD_RECORD", f"第 {idx} 行不是对象", f"#{idx}"))
                continue
            if rec.get("id"):
                seen_ids[rec["id"]] += 1
            issues.extend(validate_record(rec, idx, profile, args.strict))

    dupes = [i for i, c in seen_ids.items() if c > 1]
    for d in dupes:
        issues.append(Issue("ERROR", "DUP_ID", f"id 重复出现 {seen_ids[d]} 次", d))

    errors = [i for i in issues if i.level == "ERROR"]
    warns = [i for i in issues if i.level == "WARN"]

    print(f"文件：{args.corpus}")
    print(f"profile：{args.profile}　记录数：{n}　唯一 id：{len(seen_ids)}")
    print(f"ERROR：{len(errors)}　WARN：{len(warns)}")
    print("")

    if errors:
        print("── 错误 ──")
        for i in errors[: args.max_errors]:
            print(f"  {i}")
        if len(errors) > args.max_errors:
            print(f"  …… 另有 {len(errors) - args.max_errors} 条")
        print("")

    if warns:
        print("── 警告 ──")
        for i in warns[: args.max_errors]:
            print(f"  {i}")
        if len(warns) > args.max_errors:
            print(f"  …… 另有 {len(warns) - args.max_errors} 条")
        print("")

    if errors:
        print("❌ 校验未通过。")
        return 1
    print("✅ 校验通过。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
