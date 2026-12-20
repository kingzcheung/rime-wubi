#!/usr/bin/env python3
"""把 hotwords/accepted.tsv 里的词并进现有的扩展词库，发布时执行。

  wubi86_extra.dict.yaml     ← 五笔码（追加到 "## 热词" 分组）
  pinyin_simp_extra.dict.yaml  ← 拼音码（追加到文件末尾的标记块）

这两个词库本来就已被 wubi86.dict.yaml / pinyin_simp.dict.yaml import，
所以合并之后不需要改任何 import_tables，也不需要新增码表文件。

  python3 scripts/hotwords/merge_extra.py             # 合并（release 里用）
  python3 scripts/hotwords/merge_extra.py --validate  # 只校验词表能否编码
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

GROUP_TITLE = "热词"
MARKER = "# [hotwords] 发布时合并的热词，勿手工编辑"


def merge_grouped(path, entries):
    """往带 ## 分组的码表里写一组热词；同名的旧分组会先被清掉。"""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    kept, skipping = [], False
    for line in lines:
        if line.startswith("## "):
            skipping = line.strip() == f"## {GROUP_TITLE}"
            if not skipping:
                kept.append(line)
            continue
        if skipping:
            continue
        kept.append(line)

    while kept and not kept[-1].strip():
        kept.pop()
    kept.append("")
    kept.append(f"## {GROUP_TITLE}")
    for word, code, weight in sorted(entries, key=lambda item: (-item[2], item[1], item[0])):
        kept.append(f"{word}\t{code}\t{weight}")
    Path(path).write_text("\n".join(kept) + "\n", encoding="utf-8")


def merge_flat(path, entries):
    """往无分组的码表末尾追加标记块；重复执行时先截掉上一次的块。"""
    lines = Path(path).read_text(encoding="utf-8").splitlines()
    marker_at = next((i for i, line in enumerate(lines) if line.startswith(MARKER)), None)
    if marker_at is not None:
        lines = lines[:marker_at]

    while lines and not lines[-1].strip():
        lines.pop()
    lines.append("")
    lines.append(MARKER)
    for word, code, weight in sorted(entries, key=lambda item: (-item[2], item[1], item[0])):
        lines.append(f"{word}\t{code}\t{weight}")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")


def build_entries(rows, coder, label):
    entries, skipped = [], []
    for row in rows:
        word = row["word"]
        code = coder(word)
        if not code:
            skipped.append((word, label))
            continue
        entries.append((word, code, int(float(row.get("weight") or 10))))
    return entries, skipped


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--accepted", default=str(C.ACCEPTED))
    parser.add_argument("--wubi-dict", default=str(C.EXTRA))
    parser.add_argument("--pinyin-dict", default=str(C.PINYIN_EXT))
    parser.add_argument("--validate", action="store_true", help="只校验 accepted.tsv，不写文件")
    args = parser.parse_args()

    rows = C.read_tsv(Path(args.accepted), C.ACCEPTED_COLUMNS)
    if not rows:
        print("没有已收录的热词，扩展词库保持不变")
        return 0

    char_codes = C.load_char_codes()
    char_pinyin = C.load_char_pinyin()
    wubi_entries, wubi_skipped = build_entries(rows, lambda w: C.word_code(w, char_codes), "五笔")
    pinyin_entries, pinyin_skipped = build_entries(rows, lambda w: C.word_pinyin(w, char_pinyin), "拼音")

    problems = [f"{word}：缺{label}编码（码表里没有对应的字）" for word, label in wubi_skipped + pinyin_skipped]
    if args.validate:
        for problem in problems:
            print(f"[fail] {problem}", file=sys.stderr)
        if problems:
            return 1
        print(f"词表校验通过：{len(rows)} 条（五笔 / 拼音都能编码）")
        return 0

    # 两张词库保持同一批词：缺任一编码的词都不合并
    bad = {word for word, _ in wubi_skipped + pinyin_skipped}
    usable = [row for row in rows if row["word"] not in bad]
    wubi_entries, _ = build_entries(usable, lambda w: C.word_code(w, char_codes), "五笔")
    pinyin_entries, _ = build_entries(usable, lambda w: C.word_pinyin(w, char_pinyin), "拼音")

    merge_grouped(args.wubi_dict, wubi_entries)
    merge_flat(args.pinyin_dict, pinyin_entries)

    print(
        f"合并进扩展词库：{Path(args.wubi_dict).name} {len(wubi_entries)} 条，"
        f"{Path(args.pinyin_dict).name} {len(pinyin_entries)} 条"
    )
    for problem in problems:
        print(f"[skip] {problem}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
