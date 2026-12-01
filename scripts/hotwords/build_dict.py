#!/usr/bin/env python3
"""由 hotwords/accepted.tsv 生成发布用的码表：五笔 + 拼音各一份。

码表是**发布时的构建产物**，不提交到仓库；词表里只存"词"，编码现场算：
  python3 scripts/hotwords/build_dict.py             # 生成 wubi86_hot / pinyin_hot
  python3 scripts/hotwords/build_dict.py --validate  # 只校验每个词能否编码
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

HEADER = """# {title}（自动生成，请勿手工编辑）
# 数据源：hotwords/accepted.tsv
# 重新生成：python3 scripts/hotwords/build_dict.py
# 录入方式：周度审查 Issue 里勾选后关闭，机器人只保存词表；本文件在发布时现场生成
---
name: {name}
version: "1.0"
sort: by_weight
dict_grouped: true
columns:
  - text
  - code
  - weight
...
"""


def group_rows(rows, coder, label):
    """按批次分组；缺编码的词直接跳过（不写进任何一张表）。"""
    groups, skipped = {}, []
    for row in rows:
        word = row["word"]
        code = coder(word)
        if not code:
            skipped.append((word, label))
            continue
        weight = int(float(row.get("weight") or 10))
        groups.setdefault(row.get("batch") or "未分组", []).append((word, code, weight))
    return groups, skipped


def render_dict(groups, name, title):
    lines = [HEADER.format(name=name, title=title).rstrip("\n")]
    for batch in sorted(groups):
        lines.append("")
        lines.append(f"## {batch}")
        for word, code, weight in sorted(groups[batch], key=lambda item: (-item[2], item[1], item[0])):
            lines.append(f"{word}\t{code}\t{weight}")
    return "\n".join(lines) + "\n"


def ensure_import(dict_path, module, check_only=False):
    """把热词表挂到主码表的 import_tables 里。返回是否已就绪。"""
    text = Path(dict_path).read_text(encoding="utf-8")
    if re.search(rf"^\s*-\s*{re.escape(module)}\s*$", text, re.M):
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
        lines.insert(cursor, f"  - {module}")
        Path(dict_path).write_text("\n".join(lines) + "\n", encoding="utf-8")
        return True
    raise SystemExit(f"{Path(dict_path).name} 里没有 import_tables 块，需要手工加一行 - {module}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--accepted", default=str(C.ACCEPTED))
    parser.add_argument("--out", default=str(C.HOT_DICT))
    parser.add_argument("--pinyin-out", default=str(C.PINYIN_HOT))
    parser.add_argument("--validate", action="store_true", help="只校验 accepted.tsv，不写文件")
    parser.add_argument("--no-wire", action="store_true", help="不修改主码表的 import_tables")
    args = parser.parse_args()

    rows = C.read_tsv(Path(args.accepted), C.ACCEPTED_COLUMNS)
    if not rows:
        print("没有已收录的热词，不生成码表")
        return 0

    char_codes = C.load_char_codes()
    char_pinyin = C.load_char_pinyin()
    wubi_groups, wubi_skipped = group_rows(rows, lambda w: C.word_code(w, char_codes), "五笔")
    pinyin_groups, pinyin_skipped = group_rows(rows, lambda w: C.word_pinyin(w, char_pinyin), "拼音")

    problems = []
    for word, label in wubi_skipped + pinyin_skipped:
        problems.append(f"{word}：缺{label}编码（码表里没有对应的字）")

    if args.validate:
        for problem in problems:
            print(f"[fail] {problem}", file=sys.stderr)
        if problems:
            return 1
        print(f"词表校验通过：{len(rows)} 条（五笔 / 拼音都能编码）")
        return 0

    # 两张表保持同一批词：缺任一编码的词不进表
    bad = {word for word, _ in wubi_skipped + pinyin_skipped}
    usable = [row for row in rows if row["word"] not in bad]
    wubi_groups, _ = group_rows(usable, lambda w: C.word_code(w, char_codes), "五笔")
    pinyin_groups, _ = group_rows(usable, lambda w: C.word_pinyin(w, char_pinyin), "拼音")

    Path(args.out).write_text(render_dict(wubi_groups, "wubi86_hot", "热词码表 · 五笔86"), encoding="utf-8")
    Path(args.pinyin_out).write_text(render_dict(pinyin_groups, "pinyin_hot", "热词码表 · 拼音"), encoding="utf-8")
    if not args.no_wire:
        ensure_import(C.DICT, "wubi86_hot")
        ensure_import(C.PINYIN_DICT, "pinyin_hot")

    print(
        f"生成 {Path(args.out).name}（{sum(len(g) for g in wubi_groups.values())} 条）"
        f" + {Path(args.pinyin_out).name}（{sum(len(g) for g in pinyin_groups.values())} 条）"
        f"，按 {len(wubi_groups)} 个批次分组"
    )
    for problem in problems:
        print(f"[skip] {problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
