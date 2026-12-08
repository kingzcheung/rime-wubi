#!/usr/bin/env python3
"""生成 / 更新 Release 说明里的「本次新增词条」段落。

Release 发布时跑一次：

  python3 scripts/hotwords/release_notes.py --tag 2.2.3 --previous-tag 2.2.2 --out /tmp/notes.md

想把结果并进已有的 Release 正文（保留手写的说明，重复执行不会叠加）：

  python3 scripts/hotwords/release_notes.py \\
      --tag 2.2.3 --previous-tag 2.2.2 --merge-old /tmp/body.md --out /tmp/body.new.md

词条来源是两个 git ref 的差异，不读工作区：

  hotwords/accepted.tsv      新增的已审热词（发布时才并进扩展词库）
  wubi86_extra.dict.yaml     手工新增的五笔扩展词
  pinyin_simp_extra.dict.yaml  手工新增的拼音扩展词

所以要在 tag 已提交、本地有历史的环境里跑（CI 里 checkout 用的是 fetch-depth: 0）。
省略 --previous-tag 时按「第一个 Release」处理，列出当前所有热词。
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

START = "<!-- added-words:start -->"
END = "<!-- added-words:end -->"
BLOCK_RE = re.compile(re.escape(START) + r".*?" + re.escape(END) + r"\n?", re.S)

ACCEPTED_PATH = "hotwords/accepted.tsv"


# --------------------------------------------------------------------------- git


def git_show(ref, path):
    """读某个 ref 里的文件；文件不存在（老 tag 还没有词表）时返回 None。"""
    result = subprocess.run(
        ["git", "show", f"{ref}:{path}"],
        capture_output=True,
        text=True,
    )
    return result.stdout if result.returncode == 0 else None


def require_commit(ref):
    if not ref:
        return
    result = subprocess.run(
        ["git", "rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise SystemExit(f"[fail] 找不到 {ref} 这个提交，先 git fetch --tags --force 再跑")


# ------------------------------------------------------------------------ 解析


def dict_entries(text):
    """码表文本 → {词: (编码, 权重)}；注释、分组名、YAML 表头都不算词条。"""
    entries = {}
    for line in (text or "").splitlines():
        if not line or line[0] in "#-" or line[0].isspace():
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        word, code = parts[0].strip(), parts[1].strip()
        if word and code:
            entries[word] = (code, parts[2].strip() if len(parts) > 2 else "")
    return entries


def accepted_rows(text):
    """accepted.tsv → [{word, weight, batch, added}]，第一行是表头。"""
    rows, header = [], None
    for line in (text or "").splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        parts = line.split("\t")
        if header is None:
            header = [part.strip() for part in parts]
            continue
        row = dict(zip(header, parts))
        if row.get("word"):
            rows.append(row)
    return rows


def collect(tag, previous):
    """返回 (新增热词行, 新增扩展词条)。差异只算 tag 和 previous 之间的新增。"""
    prev_hotwords = {}
    if previous:
        prev_hotwords = {row["word"] for row in accepted_rows(git_show(previous, ACCEPTED_PATH))}
    hotwords = [
        row for row in accepted_rows(git_show(tag, ACCEPTED_PATH))
        if row["word"] not in prev_hotwords
    ]

    extra = {}
    # git show 只认仓库相对路径，这两个词库都在仓库根目录
    for path, key in ((C.EXTRA, "wubi"), (C.PINYIN_EXT, "pinyin")):
        prev_entries = dict_entries(git_show(previous, path.name)) if previous else {}
        for word, (code, weight) in dict_entries(git_show(tag, path.name)).items():
            if word in prev_entries:
                continue
            entry = extra.setdefault(word, {"weight": weight})
            entry[key] = code
    # 热词是发布时才写进码表的，不该混进「手工新增」里
    for row in hotwords:
        extra.pop(row["word"], None)

    return hotwords, extra


def codes_of(word, char_codes, char_pinyin):
    return C.word_code(word, char_codes) or "—", C.word_pinyin(word, char_pinyin) or "—"


def table(rows, header):
    lines = ["| " + " | ".join(header) + " |", "| " + " | ".join("---" for _ in header) + " |"]
    lines += ["| " + " | ".join(cells) + " |" for cells in rows]
    return lines


# ------------------------------------------------------------------------ 渲染


def render(tag, previous, hotwords, extra, char_codes, char_pinyin, repo):
    lines = [START, "## 本次新增词条", ""]
    total = len(hotwords) + len(extra)
    if total:
        if previous:
            head = f"相对上一个版本 `{previous}`，本版新增 **{total}** 条词条。"
        else:
            head = f"本版（第一个 Release）共收录 **{total}** 条词条。"
        lines += [head, ""]
    elif previous:
        lines += [f"本版没有新增词条，词库与 `{previous}` 一致。", ""]
    else:
        lines += ["本版没有新增词条。", ""]

    if hotwords:
        lines += [
            f"### 热词（{len(hotwords)} 条）",
            "",
            "发布时并入 `wubi86_extra` / `pinyin_simp_extra`，装扩展包即可用。",
            "",
        ]
        rows = []
        for row in sorted(hotwords, key=lambda r: (r.get("added", ""), r["word"]), reverse=True):
            wubi, pinyin = codes_of(row["word"], char_codes, char_pinyin)
            rows.append([row["word"], wubi, pinyin, row.get("added") or row.get("batch", "")])
        lines += table(rows, ["词条", "五笔", "拼音", "收录"])
        lines.append("")

    if extra:
        lines += [
            f"### 扩展词库新增（{len(extra)} 条）",
            "",
            "直接改在 `wubi86_extra` / `pinyin_simp_extra` 里的词条。",
            "",
        ]
        rows = []
        for word in sorted(extra):
            entry = extra[word]
            rows.append([word, entry.get("wubi", "—"), entry.get("pinyin", "—"), entry.get("weight", "")])
        lines += table(rows, ["词条", "五笔", "拼音", "权重"])
        lines.append("")

    if repo and previous and previous != tag:
        compare = f"https://github.com/{repo}/compare/{previous}...{tag}"
        lines.append(f"**完整改动**（含权重调整、脚本和文档改动）：[`{previous}...{tag}`]({compare})")
        lines.append("")

    lines.append(END)
    return "\n".join(lines) + "\n"


def merge_body(old_text, block):
    """把旧的自动段落摘掉再拼回来，重复跑不会叠加。"""
    kept = BLOCK_RE.sub("", old_text or "").strip()
    return (kept + "\n\n" + block) if kept else block


def main():
    parser = argparse.ArgumentParser(description="生成 Release 说明里的新增词条段落")
    parser.add_argument("--tag", default="HEAD", help="本次发布的 tag（默认 HEAD）")
    parser.add_argument("--previous-tag", default=None, help="上一个 Release 的 tag，省略则按第一个版本处理")
    parser.add_argument("--merge-old", default=None, help="已有的 Release 正文文件，结果里会保留它")
    parser.add_argument("--out", default=None, help="输出文件，默认打印到 stdout")
    parser.add_argument("--repo", default=os.environ.get("GITHUB_REPOSITORY", ""), help="owner/name，用于生成 compare 链接")
    args = parser.parse_args()

    previous = (args.previous_tag or "").strip() or None
    if previous == args.tag:
        previous = None
    require_commit(args.tag)
    require_commit(previous)

    hotwords, extra = collect(args.tag, previous)
    block = render(
        args.tag,
        previous,
        hotwords,
        extra,
        C.load_char_codes(),
        C.load_char_pinyin(),
        args.repo,
    )

    if args.merge_old:
        old_text = Path(args.merge_old).read_text(encoding="utf-8") if Path(args.merge_old).exists() else ""
        block = merge_body(old_text, block)

    if args.out:
        Path(args.out).write_text(block, encoding="utf-8")
        print(f"新增词条：热词 {len(hotwords)} 条，扩展词库 {len(extra)} 条 -> {args.out}", file=sys.stderr)
    else:
        sys.stdout.write(block)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
