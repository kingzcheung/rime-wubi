#!/usr/bin/env python3
"""热词 → 五笔码表流水线的共用工具。只用标准库，方便在 CI 里裸跑。"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HOT = ROOT / "hotwords"

DICT = ROOT / "wubi86.dict.yaml"
EXTRA = ROOT / "wubi86_extra.dict.yaml"
PINYIN_DICT = ROOT / "pinyin_simp.dict.yaml"
PINYIN_EXT = ROOT / "pinyin_simp_extra.dict.yaml"

CANDIDATES = HOT / "candidates.tsv"
CORPUS = HOT / "corpus.tsv"
ACCEPTED = HOT / "accepted.tsv"
REJECTED = HOT / "rejected.json"
BLOCKLIST = HOT / "blocklist.txt"

CJK_RUN = re.compile(r"[\u4e00-\u9fff]+")
WORD_RE = re.compile(r"[\u4e00-\u9fff]{2,8}")
CODE_RE = re.compile(r"[a-y]{1,4}")
PY_RE = re.compile(r"[a-z]{1,6}")

# 出现在词首/词尾基本可以判定是切分噪声的字
STOP_EDGE = set(
    "的了在和与及就都也很这那他她它我你您们个是而或把被让给对从到说要会可才又还并且等为以于其之上下中吗呢吧啊呀哦嗯"
)

CANDIDATE_COLUMNS = [
    "word", "sources", "heat", "first_seen", "last_seen", "days", "score", "flags", "status",
]
# 只存"词"，编码是发布构建时按码表现算的
ACCEPTED_COLUMNS = ["word", "weight", "batch", "added"]


# --------------------------------------------------------------------------- io


def read_tsv(path, columns):
    rows = []
    path = Path(path)
    if not path.exists():
        return rows
    lines = [ln for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip() and not ln.startswith("#")]
    if not lines:
        return rows
    header = lines[0].split("\t")
    for line in lines[1:]:
        parts = line.split("\t")
        row = {c: "" for c in columns}
        for i, name in enumerate(header):
            if i < len(parts):
                row[name] = parts[i]
        if row.get(columns[0]):
            rows.append(row)
    return rows


def write_tsv(path, columns, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = ["\t".join(columns)]
    for row in rows:
        out.append("\t".join(str(row.get(c, "")) for c in columns))
    path.write_text("\n".join(out) + "\n", encoding="utf-8")


def load_json(path, default):
    path = Path(path)
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return default


def save_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


# ------------------------------------------------------------------------ wubi


def load_char_codes(path=DICT):
    """从主码表里取每个汉字的最长编码（全码），用来按公式拼词码。"""
    codes = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 2:
            continue
        text, code = parts[0], parts[1]
        if not CJK_RUN.fullmatch(text) or len(text) != 1:
            continue
        if not CODE_RE.fullmatch(code):
            continue
        if text not in codes or len(code) > len(codes[text]):
            codes[text] = code
    return codes


def word_code(word, char_codes):
    """按主码表 encoder 里的规则生成词码；有字缺全码时返回 None。"""
    if not WORD_RE.fullmatch(word):
        return None
    try:
        codes = [char_codes[ch] for ch in word]
    except KeyError:
        return None

    if len(word) == 2:
        if any(len(c) < 2 for c in codes):
            return None
        return codes[0][:2] + codes[1][:2]
    if len(word) == 3:
        if len(codes[2]) < 2:
            return None
        return codes[0][0] + codes[1][0] + codes[2][:2]
    return codes[0][0] + codes[1][0] + codes[2][0] + codes[-1][0]


def load_char_pinyin(path=PINYIN_DICT):
    """从拼音码表取每个汉字权重最高的读音（多音字取最常用的那个）。"""
    best = {}
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t")
        if len(parts) < 3:
            continue
        text, code, weight = parts[0], parts[1], parts[2]
        if len(text) != 1 or not CJK_RUN.fullmatch(text):
            continue
        if not PY_RE.fullmatch(code):
            continue
        try:
            score = int(float(weight))
        except ValueError:
            score = 0
        if text not in best or score > best[text][1]:
            best[text] = (code, score)
    return {char: value[0] for char, value in best.items()}


def word_pinyin(word, char_pinyin):
    """词 → 空格分隔的拼音，如 "离岸信托" → "li an xin tuo"。"""
    if not WORD_RE.fullmatch(word):
        return None
    syllables = []
    for char in word:
        syllable = char_pinyin.get(char)
        if not syllable:
            return None
        syllables.append(syllable)
    return " ".join(syllables)


def known_words(extra_paths=()):
    """已经在码表/候选/已收录里的词，抽词时直接排除。"""
    known = set()
    for path in (DICT, EXTRA, PINYIN_DICT, PINYIN_EXT) + tuple(extra_paths):
        path = Path(path)
        if not path.exists():
            continue
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line or line.startswith("#"):
                continue
            head = line.split("\t")[0]
            if head:
                known.add(head)
    return known


# ---------------------------------------------------------------- text helpers


def clean_text(text):
    text = re.sub(r"[\u200b-\u200f\ufeff]", "", text)
    return text.strip()


def cjk_runs(text):
    return CJK_RUN.findall(clean_text(text))


def load_blocklist(path=BLOCKLIST):
    patterns = []
    path = Path(path)
    if not path.exists():
        return patterns
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        line = line.split("#")[0].strip()
        if line:
            patterns.append(re.compile(line, re.IGNORECASE))
    return patterns


def blocked(word, patterns):
    return any(p.search(word) for p in patterns)


def shannon(counter):
    """邻接字熵：左右邻字越分散，越像一个独立的词。"""
    total = sum(counter.values())
    if total <= 0:
        return 0.0
    h = 0.0
    for n in counter.values():
        p = n / total
        h -= p * _log2(p)
    return h


def _log2(x):
    import math

    return math.log2(x) if x > 0 else 0.0


def parse_heat(value, rank=0):
    """热榜里的热度格式很杂：数字、"409 万热度"、"947.5w"、纯排序。"""
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(万|亿|[wWkK])?", value.replace(",", ""))
        if m:
            num = float(m.group(1))
            unit = m.group(2)
            if unit in ("万", "w", "W"):
                num *= 10_000
            elif unit == "亿":
                num *= 100_000_000
            elif unit in ("k", "K"):
                num *= 1_000
            return num
    return float(max(0, 1000 - rank * 10))


def merge_unique(items):
    seen, out = set(), []
    for item in items:
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def score_of(freq, source_count, days):
    return round(freq + 2 * source_count + 3 * days, 1)


def flags_of(word, source_count, char_codes):
    flags = []
    if source_count <= 1:
        flags.append("单一来源")
    if len(word) > 6:
        flags.append("偏长")
    if word_code(word, char_codes) is None:
        flags.append("缺全码")
    return flags
