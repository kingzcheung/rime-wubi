#!/usr/bin/env python3
"""把一个完整配置目录改造成"基本包"：去掉扩展词库文件及其 import_tables 引用。

基本包 = 只有主码表，不带 wubi86_extra / pinyin_simp_extra（也就没有热词）。
  python3 scripts/hotwords/make_base.py --root dist/base/rime-wubi-v1.0.0
"""

from __future__ import annotations

import argparse
import re
from pathlib import Path

REMOVED_DICTS = ["wubi86_extra.dict.yaml", "pinyin_simp_extra.dict.yaml"]

# 主码表 → 要摘掉的扩展词库名
IMPORTS = {
    "wubi86.dict.yaml": "wubi86_extra",
    "pinyin_simp.dict.yaml": "pinyin_simp_extra",
}


def strip_import(path: Path, module: str) -> None:
    """从 import_tables 里摘掉指定词库；列表空了就把整个键也删掉。"""
    lines = path.read_text(encoding="utf-8").splitlines()
    out, index = [], 0
    pattern = re.compile(rf"^\s*-\s*{re.escape(module)}\s*$")
    while index < len(lines):
        line = lines[index]
        if line.strip() != "import_tables:":
            out.append(line)
            index += 1
            continue
        cursor = index + 1
        items = []
        while cursor < len(lines) and lines[cursor].lstrip().startswith("- "):
            items.append(lines[cursor])
            cursor += 1
        kept = [item for item in items if not pattern.match(item)]
        if kept:
            out.append(line)
            out.extend(kept)
        index = cursor
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", required=True, help="已经复制好的配置目录")
    args = parser.parse_args()

    root = Path(args.root)
    if not root.is_dir():
        raise SystemExit(f"目录不存在：{root}")

    for name in REMOVED_DICTS:
        target = root / name
        if target.exists():
            target.unlink()
            print(f"移除 {name}")
        else:
            print(f"跳过 {name}（不存在）")

    for dict_name, module in IMPORTS.items():
        path = root / dict_name
        if not path.exists():
            continue
        strip_import(path, module)
        text = path.read_text(encoding="utf-8")
        if re.search(rf"^\s*-\s*{re.escape(module)}\s*$", text, re.M):
            raise SystemExit(f"{dict_name} 里还留着 {module} 的引用")
        print(f"{dict_name}: 摘掉 import {module}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
