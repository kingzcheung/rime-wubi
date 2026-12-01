#!/usr/bin/env python3
"""调用 DeepSeek 大模型，从当天新闻/热榜文本里整理热词和流行词。

只需要标准库。API 文档：https://api-docs.deepseek.com/zh-cn/
环境变量：DEEPSEEK_API_KEY
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.request

BASE_URL = "https://api.deepseek.com"
DEFAULT_MODEL = "deepseek-chat"
CJK_WORD = re.compile(r"[\u4e00-\u9fff]{2,8}")

SYSTEM_PROMPT = """你是中文输入法词库的编辑，负责从每日新闻和热榜里整理「热词」和「流行词」。

收录标准：
- 2~8 个汉字，是一个词或固定短语，不能是整句；
- 热词：新政策、新产业、新技术、新概念、事件代称，例如「低空经济」「具身智能」「新质生产力」；
- 流行词：网络流行语、新出现的说法，例如「搭子」「松弛感」；
- 要求这个词今后仍可能被使用，纯当日事件的一句话概括不要。

必须排除：
- 人名、地名、机构名、公司名、产品型号（除非已经变成通用说法）；
- 纯英文、字母缩写、数字、标点；
- 「中国」「今年」「网友」「专家」这类通用词；
- 广告、标题党、明星八卦、政治敏感内容。

输出格式（只输出 JSON，不要解释，不要 markdown 代码块）：
{"words": [{"w": "低空经济", "type": "热词", "conf": 0.9}]}

同一次输出里不要重复，最多 60 条，按可用程度从高到低排序。"""


def _post(api_key, payload, timeout=120, retries=2):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {api_key}",
        "Accept": "application/json",
    }
    last = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(f"{BASE_URL}/chat/completions", data=body, headers=headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8", "replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            last = RuntimeError(f"HTTP {exc.code}: {detail}")
            if exc.code in (400, 401, 402, 422):  # key 错误/余额不足，重试没意义
                break
        except Exception as exc:
            last = exc
        time.sleep(2 * (attempt + 1))
    raise last


def _parse_content(content):
    content = content.strip()
    content = re.sub(r"^```(?:json)?\s*|\s*```$", "", content)
    data = json.loads(content)
    words = []
    for item in data.get("words", []):
        if isinstance(item, str):
            words.append({"w": item, "type": "热词", "conf": 0.5})
        elif isinstance(item, dict):
            word = str(item.get("w") or item.get("word") or "").strip()
            if word:
                words.append(
                    {
                        "w": word,
                        "type": item.get("type", "热词"),
                        "conf": float(item.get("conf") or 0.5),
                    }
                )
    return words


def extract_terms(texts, api_key, model=DEFAULT_MODEL, blocked_patterns=(), max_items=200, timeout=120):
    """把文本丢给 DeepSeek，返回 [{w, type, conf}]；本地再做一次格式与黑名单过滤。"""
    if not texts:
        return []
    lines = []
    for text in texts[:max_items]:
        text = text.strip()
        if text:
            lines.append(text[:160])
    user_prompt = "今天的文本如下：\n" + "\n".join(f"- {line}" for line in lines) + "\n\n请输出 JSON。"

    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
        "max_tokens": 2000,
        "response_format": {"type": "json_object"},
    }
    response = _post(api_key, payload, timeout=timeout)
    content = response["choices"][0]["message"]["content"]
    words = _parse_content(content)

    seen, result = set(), []
    for item in words:
        word = item["w"]
        if word in seen or not CJK_WORD.fullmatch(word):
            continue
        if any(pattern.search(word) for pattern in blocked_patterns):
            continue
        seen.add(word)
        result.append(item)
    return result


def main():
    """本地调试：把一段文本喂给接口，看看抽出来的词。"""
    import sys

    api_key = os.environ.get("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("请先设置 DEEPSEEK_API_KEY")
    texts = [line.strip() for line in sys.stdin if line.strip()]
    for item in extract_terms(texts, api_key):
        print(f"{item['conf']:.2f}\t{item['type']}\t{item['w']}")


if __name__ == "__main__":
    main()
