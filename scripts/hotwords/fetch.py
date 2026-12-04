#!/usr/bin/env python3
"""抓取热词源 → 语料库（hotwords/corpus.tsv）+ 候选词表（hotwords/candidates.tsv）。

只做"采集 + 初筛"，不做发布；是否进码表由人工在 Issue 里勾选。

  python3 scripts/hotwords/fetch.py                # 抓当天
  python3 scripts/hotwords/fetch.py --days 14      # 用静态日档回填最近 14 天
  python3 scripts/hotwords/fetch.py --preview 30   # 只打印候选，不落盘
"""

from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import time
import tomllib
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as C  # noqa: E402

TZ = timezone(timedelta(hours=8))
WINDOW_DAYS = 21        # 语料窗口：跨 3 周重复出现的词才算"热"
MIN_FREQ = 3            # 窗口内至少出现 3 次
MIN_ENTROPY = 1.2       # 左右邻字熵下限，过滤"月全国国有企业"这类切分碎片
MAX_WORD_LEN = 8
STALE_DAYS = 30         # 候选超过 30 天没再出现就清掉

CORPUS_COLUMNS = ["date", "source", "heat", "text"]


def today() -> date:
    return datetime.now(TZ).date()


def http_json(url, headers, timeout, retries):
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                raw = resp.read()
                encoding = (resp.headers.get("Content-Encoding") or "").lower()
            if encoding == "gzip":
                raw = gzip.decompress(raw)
            elif encoding == "deflate":
                import zlib

                raw = zlib.decompress(raw)
            return json.loads(raw.decode("utf-8", "replace"))
        except Exception as exc:  # 网络/限流/非 JSON 一律降级跳过
            last = exc
            time.sleep(1.5 * (attempt + 1))
    raise last


def dig_any(payload, path):
    """按点号路径取值；静态镜像常常少一层 data，这里做一次兜底。"""
    value = dig(payload, path)
    if value is not None:
        return value
    parts = path.split(".")
    for index in range(1, len(parts)):
        value = dig(payload, ".".join(parts[index:]))
        if value is not None:
            return value
    return None


def dig(obj, path):
    cur = obj
    for part in path.split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        elif isinstance(cur, list) and part.isdigit() and int(part) < len(cur):
            cur = cur[int(part)]
        else:
            return None
    return cur


def first_value(item, keys):
    for key in keys or []:
        if key in item and item[key] not in (None, ""):
            return item[key]
    return None


def fetch_source(src, defaults, day):
    url = src["url"]
    is_backfill = day != today()
    if is_backfill and src.get("static"):
        url = src["static"].format(date=day.isoformat())

    payload = http_json(
        url,
        dict(defaults.get("headers", {})) | dict(src.get("headers", {})),
        int(src.get("timeout", defaults.get("timeout", 12))),
        int(src.get("retries", defaults.get("retries", 2))),
    )
    items = dig_any(payload, src["items"])
    if not isinstance(items, list):
        raise ValueError(f"{src['name']}: items 路径 {src['items']} 取不到数组")

    rows = []
    for rank, item in enumerate(items):
        if isinstance(item, str):
            text, heat = item, C.parse_heat(None, rank)
        elif isinstance(item, dict):
            text = first_value(item, src.get("title") or ["title"])
            if not text:
                continue
            body = first_value(item, src.get("body") or [])
            if body:
                text = f"{text}。{body}"
            heat = C.parse_heat(first_value(item, src.get("hot") or []), rank)
        else:
            continue
        text = C.clean_text(str(text))
        for pattern in src.get("strip", []):
            text = re.sub(pattern, "", text)
        rows.append(
            {
                "date": day.isoformat(),
                "source": src["name"],
                "heat": heat,
                "text": text,
            }
        )
    return rows


def discover_terms(sentences, known, blocklist):
    """n-gram 频次 + 左右邻字熵：窗口内反复出现且边界灵活的组合才留下。"""
    freq: Counter = Counter()
    left: dict = defaultdict(Counter)
    right: dict = defaultdict(Counter)

    for sent in sentences:
        for run in C.cjk_runs(sent):
            length = len(run)
            for n in range(2, min(MAX_WORD_LEN, length) + 1):
                for i in range(length - n + 1):
                    word = run[i : i + n]
                    freq[word] += 1
                    left[word][run[i - 1] if i > 0 else "^"] += 1
                    right[word][run[i + n] if i + n < length else "$"] += 1

    terms = {}
    for word, count in freq.items():
        if count < MIN_FREQ or not C.WORD_RE.fullmatch(word):
            continue
        if word in known or C.blocked(word, blocklist):
            continue
        if word[0] in C.STOP_EDGE or word[-1] in C.STOP_EDGE:
            continue
        if len(left[word]) < 2 or len(right[word]) < 2:
            continue
        if C.shannon(left[word]) < MIN_ENTROPY or C.shannon(right[word]) < MIN_ENTROPY:
            continue
        terms[word] = count

    # 去掉"是更长候选的子串、但频次没更高"的碎片
    kept = {}
    for word in sorted(terms, key=lambda w: (-len(w), w)):
        if any(word in longer and terms[word] <= terms[longer] for longer in kept):
            continue
        kept[word] = terms[word]
    return kept


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sources", default=str(C.HOT / "sources.toml"))
    parser.add_argument("--days", type=int, default=0, help="用静态日档回填最近 N 天语料")
    parser.add_argument("--preview", type=int, default=0, help="只打印前 N 条候选，不写文件")
    parser.add_argument(
        "--extractor",
        choices=["auto", "llm", "ngram"],
        default="auto",
        help="auto：有 DEEPSEEK_API_KEY 就用大模型，否则退回 n-gram",
    )
    parser.add_argument("--model", default="deepseek-chat")
    args = parser.parse_args()

    config = tomllib.loads(Path(args.sources).read_text(encoding="utf-8"))
    defaults = config.get("defaults", {})
    sources = [s for s in config.get("sources", []) if s.get("enabled", True)]

    char_codes = C.load_char_codes()
    blocklist = C.load_blocklist()
    rejected = C.load_json(C.REJECTED, {})
    accepted_words = {row["word"] for row in C.read_tsv(C.ACCEPTED, C.ACCEPTED_COLUMNS)}
    known = C.known_words() | accepted_words

    # 1. 采集：当天 + 可选的历史回填
    collected, failures = [], []
    days = [today()] if args.days <= 0 else [today() - timedelta(days=i) for i in range(args.days - 1, -1, -1)]
    for src in sources:
        delay = float(src.get("delay", 2))
        for day in days:
            if day != today() and src.get("kind") != "daily":
                continue
            if day != today() and not src.get("static"):
                continue
            try:
                rows = fetch_source(src, defaults, day)
                collected.extend(rows)
                print(f"[ok]   {src['name']} {day} -> {len(rows)} 条")
            except Exception as exc:
                failures.append(f"{src['name']} {day}: {exc}")
                print(f"[warn] {src['name']} {day} 失败，跳过：{exc}", file=sys.stderr)
            time.sleep(delay)

    if not collected:
        print("[warn] 没有抓到任何内容，本次不更新候选表", file=sys.stderr)
        return 0

    # 2. 语料库：按 (date, source, text) 去重，并裁掉窗口外的旧数据
    corpus = C.read_tsv(C.CORPUS, CORPUS_COLUMNS)
    seen = {(r["date"], r["source"], r["text"]) for r in corpus}
    for row in collected:
        key = (row["date"], row["source"], row["text"])
        if key not in seen:
            seen.add(key)
            corpus.append({k: str(v) for k, v in row.items()})

    cutoff = (today() - timedelta(days=WINDOW_DAYS)).isoformat()
    corpus = [r for r in corpus if r["date"] >= cutoff]
    corpus.sort(key=lambda r: (r["date"], r["source"]))

    # 3. 抽词：优先让大模型整理，没 key 或调用失败就退回 n-gram
    extractor = args.extractor
    if extractor == "auto":
        extractor = "llm" if os.environ.get("DEEPSEEK_API_KEY") else "ngram"

    if extractor == "llm":
        today_texts = [r["text"] for r in corpus if r["date"] == today().isoformat()]
        try:
            import llm as llm_mod

            items = llm_mod.extract_terms(
                today_texts,
                os.environ["DEEPSEEK_API_KEY"],
                model=args.model,
                blocked_patterns=blocklist,
            )
            # 只保留在今天的原文里真的出现过的词，挡掉模型幻觉
            grounded = {item["w"]: sum(1 for text in today_texts if item["w"] in text) for item in items}
            discovered = {w: count for w, count in grounded.items() if count > 0 and w not in known}
            print(f"[info] 大模型（{args.model}）抽出 {len(items)} 条，原文核对后保留 {len(discovered)} 条")
        except Exception as exc:
            print(f"[warn] 大模型抽取失败，退回 n-gram：{exc}", file=sys.stderr)
            discovered = discover_terms([r["text"] for r in corpus], known, blocklist)
    else:
        discovered = discover_terms([r["text"] for r in corpus], known, blocklist)

    print(f"[info] 语料 {len(corpus)} 条，本轮 {len(discovered)} 个候选词")
    print(f"[info] 已按现有词表排除：{len(known)} 条词 / {len(rejected)} 条黑历史")

    # 4. 生成候选行（用窗口内的命中情况算来源数、天数、热度）
    previous = {row["word"]: row for row in C.read_tsv(C.CANDIDATES, C.CANDIDATE_COLUMNS)}
    rows = []
    for word, freq in discovered.items():
        if word in rejected:
            continue
        hits = [r for r in corpus if word in r["text"]]
        sources_hit = sorted({r["source"] for r in hits})
        days_hit = sorted({r["date"] for r in hits})
        heat = max((float(r.get("heat") or 0) for r in hits), default=0.0)
        score = C.score_of(freq, len(sources_hit), len(days_hit))
        old = previous.get(word) or {}
        rows.append(
            {
                "word": word,
                "sources": ",".join(sources_hit),
                "heat": int(heat),
                "first_seen": min(days_hit),
                "last_seen": max(days_hit),
                "days": len(days_hit),
                "score": score,
                "flags": ",".join(C.flags_of(word, len(sources_hit), char_codes)),
                "status": old.get("status") or "pending",
            }
        )

    # 保留最近仍在出现的老候选，其余清掉，避免文件无限膨胀
    fresh = {r["word"] for r in rows}
    for word, row in previous.items():
        if word in fresh or row.get("status") == "accepted":
            continue
        # 旧候选也要重新过一遍过滤：可能这期间已经被收录/被拒绝/进了码表
        if word in known or word in rejected:
            continue
        if row.get("last_seen", "") >= cutoff:
            rows.append(row)

    rows.sort(key=lambda r: (-float(r["score"] or 0), r["word"]))

    if args.preview:
        for row in rows[: args.preview]:
            flags = f" ⚠️{row['flags']}" if row["flags"] else ""
            print(f"{row['score']:>6}  {row['word']:<8} {row['sources']} · {row['days']}天{flags}")
        return 0

    C.write_tsv(C.CORPUS, CORPUS_COLUMNS, corpus)
    C.write_tsv(C.CANDIDATES, C.CANDIDATE_COLUMNS, rows)
    print(f"[done] 候选表 {len(rows)} 条 -> {C.CANDIDATES.relative_to(C.ROOT)}")
    if failures:
        print(f"[warn] {len(failures)} 个源失败，本次结果可能不完整", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
