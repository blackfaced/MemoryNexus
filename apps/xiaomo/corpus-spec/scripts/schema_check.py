#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
零依赖 JSON Schema 校验器（JSON Schema Draft 2020-12 子集）

支持的子集：type / required / properties / additionalProperties / enum / const /
items / minItems / maxItems / minLength / maxLength / pattern / minimum /
maximum / allOf / if-then-else / $ref（仅本文件内 #/$defs 引用）

存在的意义：有些环境（如离线沙箱、无 pip 权限的机器）装不了 jsonschema，
但语料规范必须在任何地方都能被机器校验。

用法：
  python3 schema_check.py templates/example_corpus.jsonl schemas/corpus_record.schema.json
  python3 schema_check.py data.jsonl schemas/corpus_record.schema.json --max-errors 20
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any, Dict, List

TYPE_MAP = {
    "string": str,
    "number": (int, float),
    "integer": int,
    "boolean": bool,
    "object": dict,
    "array": list,
    "null": type(None),
}


def type_ok(value: Any, expected: str) -> bool:
    if expected == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "boolean":
        return isinstance(value, bool)
    py = TYPE_MAP.get(expected)
    if py is None:
        return True
    if py is not bool and isinstance(value, bool):
        return False
    return isinstance(value, py)


class Validator:
    def __init__(self, schema: Dict[str, Any]):
        self.root = schema
        self.defs = schema.get("$defs", {})

    def resolve(self, schema: Dict[str, Any]) -> Dict[str, Any]:
        seen = 0
        while "$ref" in schema and seen < 10:
            ref = schema["$ref"]
            if ref.startswith("#/$defs/"):
                key = ref.split("/")[-1]
                schema = self.defs.get(key, {})
            else:
                break
            seen += 1
        return schema

    def validate(self, value: Any, schema: Dict[str, Any], path: str = "$") -> List[str]:
        schema = self.resolve(schema)
        errs: List[str] = []

        # type
        if "type" in schema:
            expected = schema["type"]
            opts = expected if isinstance(expected, list) else [expected]
            if not any(type_ok(value, t) for t in opts):
                errs.append(f"{path}: 类型应为 {expected}，实际 {type(value).__name__}")
                return errs

        # enum / const
        if "enum" in schema and value not in schema["enum"]:
            errs.append(f"{path}: 取值 {value!r} 不在 enum {schema['enum']} 中")
        if "const" in schema and value != schema["const"]:
            errs.append(f"{path}: 取值应为 {schema['const']!r}，实际 {value!r}")

        # 数值
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            if "minimum" in schema and value < schema["minimum"]:
                errs.append(f"{path}: {value} < minimum {schema['minimum']}")
            if "maximum" in schema and value > schema["maximum"]:
                errs.append(f"{path}: {value} > maximum {schema['maximum']}")

        # 字符串
        if isinstance(value, str):
            if "minLength" in schema and len(value) < schema["minLength"]:
                errs.append(f"{path}: 长度 {len(value)} < minLength {schema['minLength']}")
            if "maxLength" in schema and len(value) > schema["maxLength"]:
                errs.append(f"{path}: 长度 {len(value)} > maxLength {schema['maxLength']}")
            if "pattern" in schema and not re.search(schema["pattern"], value):
                errs.append(f"{path}: 不匹配 pattern {schema['pattern']!r}")

        # 数组
        if isinstance(value, list):
            if "minItems" in schema and len(value) < schema["minItems"]:
                errs.append(f"{path}: 元素数 {len(value)} < minItems {schema['minItems']}")
            if "maxItems" in schema and len(value) > schema["maxItems"]:
                errs.append(f"{path}: 元素数 {len(value)} > maxItems {schema['maxItems']}")
            # prefixItems：逐位置约束（用于表达 user/assistant 交替）
            for i, sub in enumerate(schema.get("prefixItems", [])):
                if i < len(value):
                    errs.extend(self.validate(value[i], sub, f"{path}[{i}]"))
            if "items" in schema:
                start = len(schema.get("prefixItems", []))
                for i in range(start, len(value)):
                    errs.extend(self.validate(value[i], schema["items"], f"{path}[{i}]"))

        # 对象
        if isinstance(value, dict):
            for r in schema.get("required", []):
                if r not in value:
                    errs.append(f"{path}: 缺少必填字段 `{r}`")
            props = schema.get("properties", {})
            for k, sub in props.items():
                if k in value:
                    errs.extend(self.validate(value[k], sub, f"{path}.{k}"))
            addl = schema.get("additionalProperties", True)
            if addl is not True:
                extra = [k for k in value if k not in props]
                if addl is False:
                    for k in extra:
                        errs.append(f"{path}: 不允许的额外字段 `{k}`")
                elif isinstance(addl, dict):
                    for k in extra:
                        errs.extend(self.validate(value[k], addl, f"{path}.{k}"))

        # anyOf：至少匹配一个分支
        if "anyOf" in schema:
            branch_errs = []
            matched = False
            for i, sub in enumerate(schema["anyOf"]):
                e = self.validate(value, sub, path)
                if not e:
                    matched = True
                    break
                branch_errs.append(e)
            if not matched:
                errs.append(f"{path}: 不满足 anyOf 的任何分支（首个失败分支：{branch_errs[0] if branch_errs else '?'}）")

        # not：必须不匹配
        if "not" in schema:
            if not self.validate(value, schema["not"], path):
                errs.append(f"{path}: 命中了被禁止的形态")

        # allOf
        for i, sub in enumerate(schema.get("allOf", [])):
            errs.extend(self.validate(value, sub, f"{path}#allOf[{i}]"))

        # if / then / else
        if "if" in schema:
            cond_errs = self.validate(value, schema["if"], path)
            branch = "then" if not cond_errs else "else"
            if branch in schema:
                errs.extend(self.validate(value, schema[branch], path))

        return errs


def main() -> int:
    ap = argparse.ArgumentParser(description="零依赖 JSON Schema 校验器")
    ap.add_argument("data", type=Path, help="待校验的 JSONL")
    ap.add_argument("schema", type=Path, help="Schema 文件")
    ap.add_argument("--max-errors", type=int, default=30)
    args = ap.parse_args()

    if not args.data.exists():
        print(f"[error] 找不到数据文件：{args.data}", file=sys.stderr)
        return 2
    if not args.schema.exists():
        print(f"[error] 找不到 schema：{args.schema}", file=sys.stderr)
        return 2

    schema = json.loads(args.schema.read_text(encoding="utf-8"))
    validator = Validator(schema)

    n = bad = 0
    shown = 0
    with args.data.open("r", encoding="utf-8") as f:
        for ln, line in enumerate(f, 1):
            line = line.strip()
            if not line:
                continue
            n += 1
            try:
                rec = json.loads(line)
            except json.JSONDecodeError as e:
                bad += 1
                print(f"[{ln}] JSON 解析失败：{e}")
                continue
            errs = validator.validate(rec, schema)
            if errs:
                bad += 1
                if shown < args.max_errors:
                    shown += 1
                    rid = rec.get("id", f"#{ln}")
                    print(f"❌ [{rid}]")
                    for e in errs[:4]:
                        print(f"     {e}")

    print("")
    print(f"文件：{args.data}")
    print(f"Schema：{args.schema}")
    print(f"记录数：{n}　不合规：{bad}")
    print("✅ 全部通过" if bad == 0 else "❌ 存在不合规记录")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
