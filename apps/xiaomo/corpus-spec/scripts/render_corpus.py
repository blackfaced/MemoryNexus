#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
语料渲染器 —— Corpus Renderer

把 corpus_record JSONL 渲染成 mlx-lora 可直接读取的训练文本。

两种渲染格式（spec/01 §4）：
  · plain  —— 纯文本角色前缀。Base 模型首选，角色名即路由开关
  · chatml —— ChatML。Instruct 底座使用

推理期的输入格式必须与训练期完全一致，否则模型学不会"场景 → 反应"的映射。

用法：
  python3 render_corpus.py corpus.jsonl -o train.jsonl \\
      --persona-map personas.json --format plain

  personas.json:  {"momo": "小魔", "linwen": "林文"}
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List

DEFAULT_END = "<|end|>"
DEFAULT_ROLE = "角色"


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
                print(f"[warn] {path}:{ln} 解析失败：{e}", file=sys.stderr)
    return out


def render_plain(
    rec: Dict[str, Any],
    persona_name: str,
    end_token: str,
    include_scene: bool,
    use_context_note: bool,
) -> Dict[str, Any]:
    """纯文本格式。

    CHITCHAT:
        ### 角色：小魔
        用户：今天面试完了
        小魔：怎么个不好法
        <|end|>

    REACT:
        ### 角色：小魔
        ### 画面：你在剪辑视频，两段素材重叠
        小魔：这两段接一块儿会有点跳吧
        <|end|>
    """
    lines: List[str] = [f"### {DEFAULT_ROLE}：{persona_name}"]

    if use_context_note and rec.get("context_note"):
        lines.append(f"### 背景：{rec['context_note']}")

    uclass = rec.get("utterance_class")
    # assistant 行单独标记，用于计算 loss mask 的字符偏移
    assistant_line_idx: List[int] = []

    if uclass in ("REACT", "ASK", "IDLE"):
        if include_scene and rec.get("scene_summary"):
            lines.append(f"### 画面：{rec['scene_summary']}")
        assistant_line_idx.append(len(lines))
        lines.append(f"{persona_name}：{rec.get('utterance_text', '')}")
    else:
        for t in rec.get("turns", []) or []:
            role = t.get("role")
            content = t.get("content", "")
            if role == "user":
                lines.append(f"用户：{content}")
            else:
                assistant_line_idx.append(len(lines))
                lines.append(f"{persona_name}：{content}")

    body = "\n".join(lines)

    # 计算 assistant 段的字符偏移（供后续 loss mask 使用）
    assistant_spans: List[List[int]] = []
    if assistant_line_idx:
        offset = 0
        for i, line in enumerate(lines):
            line_len = len(line) + (1 if i < len(lines) - 1 else 0)  # +1 为换行符
            if i in assistant_line_idx:
                assistant_spans.append([offset, offset + len(line)])
            offset += line_len

    return {
        "text": body + end_token,
        "id": rec.get("id"),
        "persona_id": rec.get("persona_id"),
        "utterance_class": uclass,
        "assistant_spans": assistant_spans,
    }


def render_chatml(
    rec: Dict[str, Any],
    persona_name: str,
    end_token: str,
    include_scene: bool,
    use_context_note: bool,
) -> Dict[str, Any]:
    """ChatML 格式。Instruct 底座使用。"""
    lines: List[str] = []

    sys_parts = []
    if use_context_note and rec.get("context_note"):
        sys_parts.append(rec["context_note"])
    sys_parts.append(f"你叫{persona_name}。")
    lines.append(f"<|im_start|>system\n{' '.join(sys_parts)}<|im_end|>")

    uclass = rec.get("utterance_class")
    if uclass in ("REACT", "ASK", "IDLE"):
        if include_scene and rec.get("scene_summary"):
            lines.append(f"<|im_start|>user\n{rec['scene_summary']}<|im_end|>")
        lines.append(f"<|im_start|>assistant\n{rec.get('utterance_text', '')}<|im_end|>")
    else:
        for t in rec.get("turns", []) or []:
            tag = "user" if t.get("role") == "user" else "assistant"
            lines.append(f"<|im_start|>{tag}\n{t.get('content', '')}<|im_end|>")

    return {
        "text": "\n".join(lines),
        "id": rec.get("id"),
        "persona_id": rec.get("persona_id"),
        "utterance_class": uclass,
        "assistant_spans": [],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="语料渲染器")
    ap.add_argument("input", type=Path)
    ap.add_argument("-o", "--output", type=Path, required=True)
    ap.add_argument("--persona-map", type=Path, help="JSON: {persona_id: display_name}")
    ap.add_argument("--format", choices=["plain", "chatml"], default="plain")
    ap.add_argument("--end-token", default=DEFAULT_END)
    ap.add_argument("--no-scene", action="store_true", help="不渲染画面摘要")
    ap.add_argument("--no-context-note", action="store_true")
    ap.add_argument("--default-name", default="助手", help="persona_map 缺失时的兜底名")
    args = ap.parse_args()

    if not args.input.exists():
        print(f"[error] 找不到输入：{args.input}", file=sys.stderr)
        return 2

    pmap: Dict[str, str] = {}
    if args.persona_map and args.persona_map.exists():
        pmap = json.loads(args.persona_map.read_text(encoding="utf-8"))

    records = load_jsonl(args.input)
    if not records:
        print("[error] 输入为空", file=sys.stderr)
        return 2

    missing = sorted({r.get("persona_id", "") for r in records} - set(pmap))
    if missing:
        print(f"[warn] persona_map 缺少这些 persona_id，将使用兜底名「{args.default_name}」：{missing}")

    renderer = render_plain if args.format == "plain" else render_chatml
    args.output.parent.mkdir(parents=True, exist_ok=True)

    n = 0
    with args.output.open("w", encoding="utf-8") as f:
        for rec in records:
            name = pmap.get(rec.get("persona_id", ""), args.default_name)
            out = renderer(
                rec,
                name,
                args.end_token,
                include_scene=not args.no_scene,
                use_context_note=not args.no_context_note,
            )
            f.write(json.dumps(out, ensure_ascii=False) + "\n")
            n += 1

    print(f"[ok] 已渲染 {n} 条 → {args.output}")
    print(f"     格式：{args.format}　结束符：{args.end_token}")
    print(f"     下一步：mlx-lora --data {args.output} ...")
    return 0


if __name__ == "__main__":
    sys.exit(main())
