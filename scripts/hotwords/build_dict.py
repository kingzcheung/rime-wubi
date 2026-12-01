#!/usr/bin/env python3
"""由 hotwords/accepted.tsv 生成 wubi86_hot.dict.yaml（幂等、可校验）。

  python3 scripts/hotwords/build_dict.py            # 生成/更新码表
  python3 scripts/hotwords/build_dict.py --check    # 只校验，有差异就 exit 1
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

HEADER = """# 热词码表（自动生成，请勿手工编辑）
# 数据源：hotwords/accepted.tsv
# 重新生成：python3 scripts/hotwords/build_dict.py
# 录入方式：在周度审查 Issue 里勾选，机器人开 PR
---
name: wubi86_hot
version: "1.0"
sort: by_weight
dict_grouped: true
columns:
  - text
  - code
  - weight
...
"""

MODULE = "wubi86_hot"
IMPORT_LINE = f"  - {MODULE}"


def render_dict(rows, char_codes):
    lines = [HEADER.rstrip("\n")]
    skipped = []
    groups = {}
    for row in rows:
        word = row["word"]
        code = C.word_code(word, char_codes)
        if not code:
            skipped.append((word, "有字缺全码"))
            continue
        weight = int(float(row.get("weight") or 10))
        groups.setdefault(row.get("batch") or "未分组", []).append((word, code, weight))

    for batch in sorted(groups):
        lines.append("")
        lines.append(f"## {batch}")
        for word, code, weight in sorted(groups[batch], key=lambda x: (-x[2], x[1], x[0])):
            lines.append(f"{word}\t{code}\t{weight}")

    return "\n".join(lines) + "\n", skipped


def has_import(text):
    return re.search(rf"^\s*-\s*{re.escape(MODULE)}\s*$", text, re.M) is not None


def ensure_import(check_only):
    """保证主码表的 import_tables 里带上热词表。返回是否已就绪。"""
    text = C.DICT.read_text(encoding="utf-8")
    if has_import(text):
        return True
    if check_only:
        return False

    lines = text.splitlines()
    for index, line in enumerate(lines):
        if line.strip() != "import_tables:":
            continue
        cursor = index + 1
        while cursor < len(lines) and lines[cursor].lstrip().startswith("- "):
            cursor += 1
        lines.insert(cursor, IMPORT_LINE)
        C.DICT.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return True
    raise SystemExit("wubi86.dict.yaml 里没有 import_tables 块，需要手工加一行 " + IMPORT_LINE.strip())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--accepted", default=str(C.ACCEPTED))
    parser.add_argument("--out", default=str(C.HOT_DICT))
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()

    rows = C.read_tsv(Path(args.accepted), C.ACCEPTED_COLUMNS)
    char_codes = C.load_char_codes()
    text, skipped = render_dict(rows, char_codes)

    if args.check:
        out = Path(args.out)
        if not rows:
            print("没有已收录的热词，跳过校验")
            return 0
        problems = []
        if not out.exists():
            problems.append(f"{out.name} 不存在，但 accepted.tsv 里已有 {len(rows)} 条")
        elif out.read_text(encoding="utf-8") != text:
            diff = list(
                difflib.unified_diff(
                    out.read_text(encoding="utf-8").splitlines(),
                    text.splitlines(),
                    fromfile=str(out.name),
                    tofile="<accepted.tsv 重新生成>",
                    lineterm="",
                    n=1,
                )
            )
            problems.append("码表与 accepted.tsv 不一致：\n" + "\n".join(diff[:40]))
        if not has_import(C.DICT.read_text(encoding="utf-8")):
            problems.append("wubi86.dict.yaml 的 import_tables 里缺少 wubi86_hot")
        for problem in problems:
            print(f"[fail] {problem}", file=sys.stderr)
        if problems:
            return 1
        print(f"校验通过：{len(rows)} 条")
        return 0

    if rows:
        Path(args.out).write_text(text, encoding="utf-8")
        ensure_import(check_only=False)
        print(f"生成 {Path(args.out).name}：{len(rows)} 条，按 {len({r.get('batch') for r in rows})} 个批次分组")
    else:
        print("没有已收录的热词，不生成码表")
    for word, reason in skipped:
        print(f"[skip] {word}：{reason}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
