# 热词 → 五笔码表流水线

每天从几个公开接口抓新闻/热榜，交给 DeepSeek 整理成「热词 / 流行词」，去掉码表里已有的词，
每周生成一个勾选 Issue 给人审；你只负责**剔词**，勾完关闭 Issue 就把词表存进仓库。
热词不单独建表：**release 时**把词表并进现有的扩展词库
（`wubi86_extra.dict.yaml` 五笔、`pinyin_simp_extra.dict.yaml` 拼音），随扩展包分发。
这两个词库本来就被主码表 import，所以不用改任何 `import_tables`。

```
每天 23:00   collect workflow ──► hotwords/data 分支（corpus.tsv + candidates.tsv）
每天 23:20   review  workflow ──► 开/覆盖 Issue「热词候选 · 2026-12-02」（勾选清单）
你勾完并关闭 Issue ──► 写 accepted.tsv / rejected.json ──► 直接提交 main（只有词，没有码）
release     ──► merge_extra.py 把热词并进 wubi86_extra / pinyin_simp_extra ──► 打包 zip
            ──► release_notes.py 对比上一个 Release，把新增词条写进 Release 说明
```

## 文件

| 文件 | 谁写 | 说明 |
| --- | --- | --- |
| `sources.toml` | 人 | 采集源配置，加源只改这里 |
| `blocklist.txt` | 人 | 正则黑名单，命中直接丢弃 |
| `corpus.tsv` | 机器人 | 语料（近 21 天），`日期 来源 热度 文本` |
| `candidates.tsv` | 机器人 | 候选词，`词 来源 热度 首发 最近 天数 分数 标记 状态` |
| `accepted.tsv` | 机器人 | 已通过人工审查的词，**码表的唯一数据源**（只有词 + 权重，不含编码） |
| `rejected.json` | 机器人 | 被剔除的词 + 原因，下次不再进候选 |

## 一次性配置

1. 仓库 Settings → Secrets and variables → Actions 添加 `DEEPSEEK_API_KEY`
   （[申请地址](https://platform.deepseek.com/)）。没配也能跑，会自动退回 n-gram 抽词，质量差一些。
2. Settings → Actions → General → Workflow permissions 选 **Read and write permissions**。
   关闭 Issue 后机器人要直接 push 到 main，所以 main 不要设成"只能通过 PR 合并"；
   如果必须保护 main，就配一个 `HOTWORDS_PAT` secret（Contents: RW）并允许它 bypass。
3. 标签 `hotwords` 由 workflow 自动创建，不用手动建。

## 日常只有两个动作

1. **每天 23:20 收到 Issue 「热词候选 · 2026-12-02」**，正文是最多 30 条待审候选。
   上一份没处理的话会被当天的候选**直接覆盖**（勾选重置），不会越积越多。
2. **勾完直接关闭 Issue**（关闭 = 审核完成）：
   - 勾 = 收进词库，不勾 = 丢弃；
   - 无 ⚠️ 标记的默认已勾选，觉得不该收就取消；
   - 带 ⚠️（单一来源 / 偏长 / 缺全码）的默认没勾，确认能用再勾上；
   - 关闭后机器人把勾选结果写进 `hotwords/accepted.tsv` 并提交到 main，**只存词，不算编码**；
   - 没关就一直挂着，第二天 23:20 被新的候选覆盖。

一个词都不勾就关闭 → 什么都不做（防止误关把整批丢光）。
想反悔：重开 Issue → 改勾选 → 再关闭，已收录的词不会重复加。
想现在就看看效果：本地跑 `python3 scripts/hotwords/merge_extra.py`，
`git diff wubi86_extra.dict.yaml` 就能看到多出来的「## 热词」分组。

只有带 `hotwords` 标签、且由人关闭的 Issue 才会触发，机器人合并且自动关闭的 Issue 不会重复跑。

## Release 说明里列了哪些词

Release 发布后，`release` workflow 会把「本次新增词条」补进 Release 说明：拿它和上一个
Release 的 tag 做 diff，列出这段时间新收的热词（带五笔 / 拼音编码、收录日期），以及手工
加进 `wubi86_extra` / `pinyin_simp_extra` 的词条。自己写的正文会保留，重复跑也不会叠加
（`<!-- added-words:start -->` 到 `<!-- added-words:end -->` 之间的内容会被整段替换）。

首版发布、或者想先看看效果，本地直接跑：

```bash
python3 scripts/hotwords/release_notes.py --tag 2.2.3 --previous-tag 2.2.2
```

这段内容是从 git 里两个 tag 的差异算的，不读工作区，所以打 zip 时合并进码表的热词不会重复列出。

## 定时任务没跑怎么办

GitHub 自己的 `schedule` 不保证准时，遇到故障时可能延迟甚至丢弃（2026-12-02 就发生过一次
Actions 大面积故障）。两个 workflow 都留了 `repository_dispatch` 后门，可以用任意免费 cron
服务（如 cron-job.org）在每天 23:07 / 23:20 打一下补跑：

```bash
curl -X POST \
  -H "Authorization: Bearer <你的 PAT>" \
  -H "Accept: application/vnd.github+json" \
  https://api.github.com/repos/kingzcheung/rime-wubi/dispatches \
  -d '{"event_type":"hotwords-collect"}'   # 或 hotwords-review
```

PAT 需要 `Contents: write`（fine-grained）。没有外部服务时，直接在 Actions 页面点
**Run workflow** 也是等效的。

## 本地调试

```bash
# 抓当天（有 DEEPSEEK_API_KEY 就走大模型）
DEEPSEEK_API_KEY=sk-xxx python3 scripts/hotwords/fetch.py

# 回填最近 14 天语料（用静态日档，只能补 kind=daily 的源）
python3 scripts/hotwords/fetch.py --days 14

# 只看看抽出什么词，不落盘
python3 scripts/hotwords/fetch.py --preview 30

# 手动跑一遍审查结果（只落词表）
python3 scripts/hotwords/review.py render --week 2026-W49 --out /tmp/issue.md
python3 scripts/hotwords/review.py apply  --body /tmp/issue.md --week 2026-W49
python3 scripts/hotwords/merge_extra.py --validate

# 本地把热词并进扩展词库（release 里做的就是这一步，改动可用 git diff 看到）
python3 scripts/hotwords/merge_extra.py

# 预览 Release 说明里的新增词条（并进已有正文，改动可用 diff 看到）
python3 scripts/hotwords/release_notes.py --tag 2.2.3 --previous-tag 2.2.2 \
  --merge-old /tmp/body.md --out /tmp/body.new.md
```

## 当前采集源

配置都在 `sources.toml`，加源/停源只改那个文件：

| 源 | 类型 | 接口 | 备注 |
| --- | --- | --- | --- |
| 60秒新闻 | daily | `60s.viki.moe/v2/60s` | 每日新闻长句，唯一支持静态日档回填的源 |
| IT之家 | daily | `60s.viki.moe/v2/it-news` | 科技新闻，标题+长摘要；偶尔 429 |
| 微博热搜 | list | `60s.viki.moe/v2/weibo` | |
| 知乎热榜 | list | `60s.viki.moe/v2/zhihu` | 问题式长标题，交叉验证用 |
| 百度热搜 | list | `60s.viki.moe/v2/baidu/hot` | 路径必须带 `/hot`，写 `/baidu` 会 404 |
| 抖音热搜 | list | `60s.viki.moe/v2/douyin` | |
| 小红书热点 | list | `60s.viki.moe/v2/rednote` | 偏生活/消费/流行语 |
| 今日头条 | list | `toutiao.com/hot-event/hot-board` | 官方直连，免登录免签名 |
| B站热搜 | list | `api.bilibili.com/.../search/square` | 官方直连；60s 的 `/v2/bili` 上游常 500 |
| AI热榜 | list | `aihot.news/api/v1/items` | 要求特定 User-Agent |

一个词同时出现在多个源里分数更高（`score_of` 的来源数加成），审查 Issue 里
不再带「单一来源」⚠️ 标记，收录把握更大。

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
- **数据分支上的 `sources.toml` / 脚本以 main 为准**：collect 每次跑之前会从 main
  整体覆盖一遍。在 main 上改了采集配置不用合分支，下次采集自动生效；反过来，
  手动改数据分支上的这些文件会被下次采集冲掉（2026-12-20 踩过坑：main 加了
  新源，数据分支还是建分支时的老配置，采出来全是老源的词）。
- 大模型只抽词、不做最终决定：所有词都要在当天原文里出现过（防幻觉），并且必须过人工勾选。
- 关闭 Issue 就触发，所以别把 Issue 当草稿箱关掉；只会读关闭那一刻的正文。
- 合并是 squash 到 main 的单提交，出问题 `git revert` 一个 commit 就能回退整批。
- 热词只进 Release 的扩展包，仓库里的 `wubi86_extra.dict.yaml` / `pinyin_simp_extra.dict.yaml`
  保持不含热词；直接用 git clone 的用户要自己跑一次 `merge_extra.py`。
- 基本包不是"扩展包减去热词"，而是整个扩展词库都不要：`make_base.py` 会删掉
  `wubi86_extra` / `pinyin_simp_extra` 两个文件，并把主码表 `import_tables` 里的引用摘掉。
- 基本包和扩展包解压后都是同名目录 `rime-wubi-<tag>/`，换包直接覆盖。
- 拼音取的是每个字**权重最高**的读音，多音字（如「重」取 zhong）在热词里偶尔会读错，
  遇到就手工改 `accepted.tsv` 之外没别的办法——先这样，量不大。
