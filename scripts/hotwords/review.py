#!/usr/bin/env python3
"""把候选词渲染成 Issue 勾选清单，并把勾选结果写回词表。

  python3 scripts/hotwords/review.py render --batch 2026-12-02 --out issue.md
  python3 scripts/hotwords/review.py apply  --body issue.md --batch 2026-12-02
"""

from __future__ import annotations

import argparse
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

TZ = timezone(timedelta(hours=8))
LINE_RE = re.compile(r"^- \[([ xX])\]\s+([\u4e00-\u9fff]{2,8})")

HEADER = """<!-- hotwords:auto batch={batch} -->
## 热词候选 · {batch}

待审 **{count}** 条，其中 **{flagged}** 条标了 ⚠️。

**怎么审**：勾选 = 收进词库，不勾 = 丢弃（会写进 `hotwords/rejected.json`，以后不再出现）。

- 没有标记的默认已勾选，觉得不该收就取消掉；
- 带 ⚠️ 的默认没勾，确认能用再勾上；
- 勾完**直接关闭这个 Issue**，机器人按勾选结果写进词表。

⚠️ 这个 Issue 每天 23:20 会被当天的候选**覆盖**（勾选会重置）；
不勾任何词就关闭 = 什么都不做（防止误关导致整批被丢）。
"""


def today_iso():
    return datetime.now(TZ).date().isoformat()


def weight_of(row):
    days = int(float(row.get("days") or 1))
    sources = len([s for s in (row.get("sources") or "").split(",") if s])
    weight = 6 + 2 * days + 3 * max(0, sources - 1)
    return max(5, min(40, weight))


def cmd_render(args):
    rows = [r for r in C.read_tsv(args.candidates, C.CANDIDATE_COLUMNS) if r.get("status") == "pending"]

    # 兜底过滤：候选表可能比仓库里的词表旧，出 Issue 前再按实际情况排一遍
    accepted = {r["word"] for r in C.read_tsv(C.ACCEPTED, C.ACCEPTED_COLUMNS)}
    rejected = set(C.load_json(C.REJECTED, {}))
    known = C.known_words() | accepted
    before = len(rows)
    rows = [r for r in rows if r["word"] not in known and r["word"] not in rejected]
    if before != len(rows):
        print(f"过滤掉已收录/已拒绝/已在词表的旧候选 {before - len(rows)} 条")
    rows.sort(key=lambda r: (-float(r.get("score") or 0), r["word"]))
    selected = rows[: args.limit]

    lines = [
        HEADER.format(
            batch=args.batch,
            count=len(selected),
            flagged=sum(1 for r in selected if r.get("flags")),
        )
    ]
    for row in selected:
        flags = f" ⚠️{row['flags'].replace(',', ' / ')}" if row.get("flags") else ""
        sources = row.get("sources", "").replace(",", "/")
        checked = " " if row.get("flags") else "x"
        lines.append(
            f"- [{checked}] {row['word']}{flags} · {sources} · {row.get('days', '1')}天 · 权重 {weight_of(row)}"
        )
    body = "\n".join(lines) + "\n"
    Path(args.out).write_text(body, encoding="utf-8")
    print(f"渲染 {len(selected)} 条候选 -> {args.out}")
    return 0


def parse_body(body):
    checked, unchecked = [], []
    for line in body.splitlines():
        match = LINE_RE.match(line.strip())
        if not match:
            continue
        (checked if match.group(1).lower() == "x" else unchecked).append(match.group(2))
    return checked, unchecked


def cmd_apply(args):
    body = Path(args.body).read_text(encoding="utf-8")
    checked, unchecked = parse_body(body)
    if not checked and not unchecked:
        print("Issue 正文里没有找到勾选项，什么都不做", file=sys.stderr)
        return 0
    if not checked:
        print("没有勾选任何词，本次不做改动；如果确实要全部丢弃，请手动改 rejected.json", file=sys.stderr)
        return 0

    candidates = {r["word"]: r for r in C.read_tsv(args.candidates, C.CANDIDATE_COLUMNS)}
    accepted = C.read_tsv(C.ACCEPTED, C.ACCEPTED_COLUMNS)
    accepted_words = {r["word"] for r in accepted}
    known = C.known_words()
    char_codes = C.load_char_codes()
    char_pinyin = C.load_char_pinyin()
    rejected = C.load_json(C.REJECTED, {})

    added, skipped = 0, []
    for word in checked:
        if word in accepted_words:
            continue
        if word in known:
            skipped.append((word, "码表里已存在"))
            continue
        if not C.word_code(word, char_codes):
            skipped.append((word, "有字缺五笔全码，需要手工补"))
            continue
        if not C.word_pinyin(word, char_pinyin):
            skipped.append((word, "有字缺拼音，需要手工补"))
            continue
        row = candidates.get(word, {})
        accepted.append(
            {
                "word": word,
                "weight": weight_of(row),
                "batch": args.batch,
                "added": today_iso(),
            }
        )
        accepted_words.add(word)
        rejected.pop(word, None)  # 之前被拒过又重新勾上的，清掉记忆
        added += 1
        if word in candidates:
            candidates[word]["status"] = "accepted"

    dropped = 0
    for word in unchecked:
        if word in accepted_words:
            skipped.append((word, "已收录，忽略这次取消勾选"))
            continue
        rejected[word] = {"reason": "人工取消", "date": today_iso()}
        if word in candidates:
            candidates[word]["status"] = "rejected"
        dropped += 1

    C.write_tsv(C.ACCEPTED, C.ACCEPTED_COLUMNS, accepted)
    C.write_tsv(
        args.candidates,
        C.CANDIDATE_COLUMNS,
        sorted(candidates.values(), key=lambda r: (-float(r.get("score") or 0), r["word"])),
    )
    C.save_json(C.REJECTED, rejected)

    print(f"收录 {added} 条，剔除 {dropped} 条")
    for word, reason in skipped:
        print(f"[skip] {word}：{reason}", file=sys.stderr)
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["render", "apply"])
    parser.add_argument("--batch", "--week", dest="batch", default="")
    parser.add_argument("--out", default="issue.md")
    parser.add_argument("--body", default="issue.md")
    parser.add_argument("--limit", type=int, default=60)
    parser.add_argument("--candidates", default=str(C.CANDIDATES))
    args = parser.parse_args()
    if not args.batch:
        args.batch = today_iso()

    if args.command == "render":
        return cmd_render(args)
    return cmd_apply(args)


if __name__ == "__main__":
    raise SystemExit(main())
