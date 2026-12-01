# 热词 → 五笔码表流水线

每天从几个公开接口抓新闻/热榜，交给 DeepSeek 整理成「热词 / 流行词」，去掉码表里已有的词，
每周生成一个勾选 Issue 给人审；你只负责**剔词**，勾完机器人自动生成 PR，批准后合并进
`wubi86_hot.dict.yaml`，release 时随配置一起打包。

```
每天 06:17   collect workflow ──► hotwords/data 分支（corpus.tsv + candidates.tsv）
每周一 09:07 review  workflow ──► 开 Issue「热词候选 · 2026-W49」（勾选清单）
你改勾选   ──► 自动写 accepted.tsv / rejected.json ──► 开 PR bot/hotwords
打 hotwords:approved 标签 ──► PR 自动 squash 合并
release     ──► build_dict.py --check 校验 ──► 打包 zip
```

## 文件

| 文件 | 谁写 | 说明 |
| --- | --- | --- |
| `sources.toml` | 人 | 采集源配置，加源只改这里 |
| `blocklist.txt` | 人 | 正则黑名单，命中直接丢弃 |
| `corpus.tsv` | 机器人 | 语料（近 21 天），`日期 来源 热度 文本` |
| `candidates.tsv` | 机器人 | 候选词，`词 来源 热度 首发 最近 天数 分数 标记 状态` |
| `accepted.tsv` | 机器人 | 已通过人工审查的词，**码表的唯一数据源** |
| `rejected.json` | 机器人 | 被剔除的词 + 原因，下次不再进候选 |

## 一次性配置

1. 仓库 Settings → Secrets and variables → Actions 添加 `DEEPSEEK_API_KEY`
   （[申请地址](https://platform.deepseek.com/)）。没配也能跑，会自动退回 n-gram 抽词，质量差一些。
2. Settings → Actions → General → Workflow permissions：
   - 勾选 **Read and write permissions**
   - 勾选 **Allow GitHub Actions to create and approve pull requests**
   （或者不用 GITHUB_TOKEN，配置一个 `HOTWORDS_PAT` secret，PAT 能绕过这两个限制，
   而且机器人开的 PR 也会正常触发 CI）
3. 标签 `hotwords`、`hotwords:approved` 由 workflow 自动创建，不用手动建。

## 日常只有三个动作

1. **每周一收到 Issue 「热词候选 · 2026-W49」**，正文是一串勾选框。
2. **改勾选**：勾 = 收进词库，不勾 = 丢弃。
   - 无 ⚠️ 标记的默认已勾选，觉得不该收就取消；
   - 带 ⚠️（单一来源 / 偏长 / 缺全码）的默认没勾，确认能用再勾上；
   - 改完直接保存 Issue 正文，什么都不用评论。
3. **打 `hotwords:approved` 标签** → PR 自动合并。

不想合并就改回勾选再保存，PR 会跟着更新（同一个分支 `bot/hotwords`）。

## 本地调试

```bash
# 抓当天（有 DEEPSEEK_API_KEY 就走大模型）
DEEPSEEK_API_KEY=sk-xxx python3 scripts/hotwords/fetch.py

# 回填最近 14 天语料（用静态日档，只能补 kind=daily 的源）
python3 scripts/hotwords/fetch.py --days 14

# 只看看抽出什么词，不落盘
python3 scripts/hotwords/fetch.py --preview 30

# 手动跑一遍审查结果 → 生成码表
python3 scripts/hotwords/review.py render --week 2026-W49 --out /tmp/issue.md
python3 scripts/hotwords/review.py apply  --body /tmp/issue.md --week 2026-W49
python3 scripts/hotwords/build_dict.py
```

## 加一个采集源

在 `sources.toml` 里加一段就行，不动代码：

```toml
[[sources]]
name = "某热榜"
kind = "list"            # list = 短标题，daily = 每天一份的长句新闻
url = "https://example.com/api/hot"
items = "data.list"      # JSON 里的数组路径
title = ["title", "name"]
hot = ["hot_value"]
```

某个源挂了只会被跳过，不会让任务失败（`error code: 1015` 就是被 Cloudflare 限流，换个源即可）。

## 已知的坑

- `GITHUB_TOKEN` 创建的 PR **不会触发其他 workflow**（CI 不跑）。要 CI 就跑，用 `HOTWORDS_PAT`。
- `cron` 是 UTC，且高峰期可能延迟几十分钟；公开仓库连续 60 天没有活动会被自动停用 schedule。
- 抓取源都是第三方公开接口，随时可能限流/失效；`fetch.py` 会降级跳过，不会写坏数据。
- 大模型只抽词、不做最终决定：所有词都要在当天原文里出现过（防幻觉），并且必须过人工勾选。
- `wubi86_hot.dict.yaml` 是生成文件，手改会被 `build_dict.py --check` 拦下来。
  要改词就改 `accepted.tsv` 或走 Issue 流程。
