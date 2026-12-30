# AI Yearbook · 写给你的年度回顾

从你授权的对话和作品里，找出这一年真正发生的事。仓库提供两套可独立安装的 Agent Skills。

| 想做什么 | 安装哪个目录 | 成品 |
| --- | --- | --- |
| 从一个具体事件写起，先看选题或试读一章 | [`annual-review/`](annual-review/SKILL.md) | 第二人称翻页故事、年度信、可选的分享图 |
| 回看全年活动、月历和主题，翻一份复古电脑年报 | [`ai-yearbook/`](ai-yearbook/SKILL.md) | 带日历、图表和年度来信的单个 HTML |

两种版本都用 Python 3.9+ 标准库。把选中的整个文件夹放入当前助手支持的技能目录，保留文件夹名称和内部结构。没有技能管理器时，也可以让能操作本地文件的助手直接按对应的 `SKILL.md` 执行。无需指定模型或登录某个厂商的账号。

## 怎么选风格

想在两种风格间切换，把 `annual-review/` 和 `ai-yearbook/` 分别放到同一个技能目录。新建年报时说「帮我做一份年度回顾」，助手会先问「这次想看翻页故事，还是复古电脑年报？」指定了风格就直接使用。只安装其中一个也能独立运行，点名对应风格即可。

以后加风格时，新建一个能独立安装的技能目录，描述用 `AI Yearbook 风格「名称」` 开头，入口沿用一次选择、选定后直达的约定。让新风格出现在同一道题里，保留各自的写作方法和模板。

## 生成翻页故事

可以把下面的要求直接交给你的助手。

```text
从 https://github.com/a897003365-max/ai-yearbook 安装 annual-review 文件夹到当前助手的个人技能目录。
如果已经安装，先给我看差异。只检查 Python 版本和脚本帮助，不扫描历史。
```

安装后可以这样开始。

```text
请用 annual-review 的翻页故事回顾我学画的一年。只使用我指定的日记和本地导出。
先按作品整理我改过哪些地方、后来发生了什么，再做一章没有照片的样稿。
```

- **只用导出文件**。任何平台都可整理成[逐条或逐轮 JSONL](annual-review/references/reading.md)。也可直接使用复古版采集器在本地生成的单份 `events.jsonl`。
- **直接读会话**。用 `--agent 类型 根目录` 指定 Claude Code、Gemini CLI、Pi、WorkBuddy、Kimi Code、Cline 或 Codex。可同时指定多个来源，不自动搜索其他目录。
- **只用作品、日记或采访**。按[生成方法](annual-review/references/format.md)选择资料，跳过会话采集。统计和照片均可关闭。自动导出 JPG 需要本机支持的浏览器。
- **先盘点再读**。本地扫描会处理正文、估算阅读成本、生成私人批次。片段交给助手阅读时会进入模型上下文。批次和原稿放在公开仓库以外，网页默认仅供自己查看。

以下命令在仓库外的新项目中准备私人材料。用你实际选择的路径、年份和时区替换示例参数。

```sh
python3 -B annual-review/scripts/review.py init ../my-review --year 2025 --sources sessions
python3 -B annual-review/scripts/sessions.py scan --year 2025 --timezone UTC --input ../my-export.jsonl --out ../my-review/private/sessions
```

完成[阅读和写作](annual-review/references/writing.md)并填好 `review.json` 后再生成网页。

```sh
python3 -B annual-review/scripts/review.py build ../my-review/review.json --out ../my-review/edition-01
```

## 复古电脑年报

![年报首页，复古电脑的屏幕上显示六个可以进入的章节](docs/assets/readme/home.jpg)

*示例人物“小满”和她的对话记录均为虚构。页面截图来自原项目的年报模板。*

## 安装复古年报

将本仓库中的 `ai-yearbook` 文件夹完整复制到对应工具的个人 Skills 目录，保留内部目录结构（`SKILL.md`、`agents/`、`references/`、`scripts/`、`assets/`）。

| 工具 | 常见个人 Skills 目录 |
| --- | --- |
| Claude Code | `~/.claude/skills/ai-yearbook` |
| Antigravity | `~/.gemini/config/skills/ai-yearbook` 或 `~/.agents/skills/ai-yearbook` |
| Codex | `~/.codex/skills/ai-yearbook` |
| Cursor | `~/.cursor/skills/ai-yearbook` |
| Gemini CLI | `~/.gemini/skills/ai-yearbook` |
| OpenCode / 通用 | `~/.agents/skills/ai-yearbook`（或项目内 `.agents/skills/ai-yearbook`） |

也可以把下面这段话直接发给能操作本地文件的 AI 编程助手：

```text
请帮我安装「通用 AI 年度报告 Skill（ai-yearbook）」。
仓库地址 https://github.com/a897003365-max/ai-yearbook

请识别当前工具的个人 Skills 目录，下载仓库（或从本地目录），把其中的 ai-yearbook 文件夹完整安装到该目录，保留 SKILL.md、agents、references、scripts 和 assets 目录结构。
如果已存在同名 Skill，先比较差异并等我确认再覆盖。
安装后请确认 Python 版本 >= 3.9，并运行以下三条检查命令：
1. python3 -B "<安装路径>/scripts/history.py" --help
2. python3 -B "<安装路径>/scripts/build.py" --help
3. python3 -B "<安装路径>/scripts/history.py" --list-sources
这一步只做安装和探测，不要读取我的聊天记录。
```

## 生成复古年报

安装后，在新对话里发送：

```text
用 ai-yearbook 的复古电脑风格，汇总今年我已授权的历史对话，生成个人年度报告。
```

也可以指定年份、称呼或只统计某个来源：

```text
用 ai-yearbook 的复古电脑风格回顾我的 2026 年，封面昵称用“小满”，吐槽栏标题用“年度观察”。只统计 Claude Code 和 Cursor 的记录，把做过的事情和只讨论过的计划分清楚。
```

**开始前需要什么？**

- 任意支持 Skills 或可运行本地脚本的 AI Agent。
- Python 3.9 或更高版本（Windows 可用 `python` 或 `py -3`）。两个脚本**仅使用 Python 标准库**，零第三方依赖。
- 所选年份里可归属于你的历史对话。已有记录足够时免填问卷、免采访。

## 复古年报的数据来源

复古年报的本地 SQLite 数据库均以只读 URI（`?mode=ro`）打开，绝不修改原工具数据；`--list-sources` 只探测目录存在性，不读取聊天正文。

| 来源 | `--sources` 标识 | 默认目录 | 说明 |
| --- | --- | --- | --- |
| Codex | `codex` | `CODEX_HOME` 或 `~/.codex` | 只读 `state_*.sqlite`、`thread_history_*.sqlite` 与 `sessions/`、`archived_sessions/` JSONL |
| Claude Code | `claude-code` | `CLAUDE_CONFIG_DIR` 或 `~/.claude` | 读取 `projects/**/*.jsonl`，跳过 `subagents/`、`agent-*`、`isSidechain` 与纯工具输出 |
| Antigravity | `antigravity` | `ANTIGRAVITY_HOME` 或 `~/.gemini/antigravity` | 读取 `brain/*/.system_generated/logs/transcript.jsonl`，仅保留 `USER_EXPLICIT` 轮次 |
| Gemini CLI | `gemini-cli` | `GEMINI_HOME` 或 `~/.gemini` | 兼容 `tmp/` 与 `history/` 下的 `chats/*.jsonl` 与 `chats/*.json` |
| Cursor | `cursor` | Windows `%APPDATA%\Cursor\User`<br>macOS `~/Library/Application Support/Cursor/User`<br>Linux `~/.config/Cursor/User` | 读取 `globalStorage/state.vscdb`（`cursorDiskKV`）及旧版 `workspaceStorage/*/state.vscdb` |
| 任意其他平台 | `--input FILE` | 自定义 JSONL 文件 | `source` 支持任意合法标识（如 `chatgpt`、`claude`、`deepseek`、`opencode`、`custom`），可附带 `project` 和 `tokens` |

以下是复古年报的常用命令。只有全部来源都得到授权时才使用自动采集。

```bash
# 1. 仅探测本机存在哪些工具目录（不读聊天内容）
python3 -B ai-yearbook/scripts/history.py --list-sources

# 2. 自动采集并合并全部已检测到的工具记录
python3 -B ai-yearbook/scripts/history.py --year 2026 --out ./run_2026

# 3. 仅采集指定来源
python3 -B ai-yearbook/scripts/history.py --year 2026 --sources codex,claude-code,cursor --out ./run_2026

# 4. 仅使用外部导出的通用 JSONL
python3 -B ai-yearbook/scripts/history.py --year 2026 --input ./export.jsonl --input-only --out ./run_2026

# 5. 初始化草稿、重算统计与生成单文件 HTML
python3 -B ai-yearbook/scripts/build.py ./run_2026 --init
python3 -B ai-yearbook/scripts/build.py ./run_2026 --facts
python3 -B ai-yearbook/scripts/build.py ./run_2026 --out ./yearbook_2026.html
```

## 复古年报预览

| 年度数据档案 | 每月回顾 |
| --- | --- |
| [![对话活跃日历与可折叠的 AI 吐槽](docs/assets/readme/calendar.jpg)](docs/assets/readme/calendar.jpg) | [![选择月份，查看那个月的事情与全年对话量](docs/assets/readme/months.jpg)](docs/assets/readme/months.jpg) |

| 章节 | 你能看到什么 |
| --- | --- |
| 00 年度数据档案 | 活跃日历、交流规模（含多平台轮次拆解）、主业以外的好奇心、精力分布、反复思考的主题和年度趣事 |
| 01 你的这一年 | 一个月一件事，点选月份，回看当时具体在忙什么 |
| 02 事业与成长 | 工作或学业中的实践、方法变化、投入代价和待解决的问题 |
| 03 生活与家庭 | 从真实记录中选取日常生活、重要关系或兴趣探索 |
| 04 AI 眼中的你 | 对照不同项目里的选择，看看哪些做法反复出现，带来了什么结果 |
| 05 写给下一年的你 | 一封由 AI 写给你的信，把过去某一刻和后来发生的事联系起来 |

<details>
<summary><strong>翻到最后，看看写给小满的信</strong></summary>

![最后一章，给下一年小满的信](docs/assets/readme/letter.jpg)

</details>

## 开发与验证

两个技能分别包含自己的入口、说明、脚本和离线资源，可以独立复制。仓库根目录的测试只使用合成资料。

```sh
python3 -B -m unittest discover -s tests -v
```

## 来源与致谢

- 翻页故事版改编自丁丁的 [dingshuxin353/annual-review](https://github.com/dingshuxin353/annual-review/tree/b19fc9f17acb8c7d0d93f2ce365db07bbe6676c6/annual-review)，保留翻页、用量日历、照片遮挡和分享图功能。这里增加了跨助手输入、独立于宿主的分批阅读方法和按事件写作的指引。
- 复古电脑年报改编自 [JennieWei/jennie-dingding-yearbook](https://github.com/JennieWei/jennie-dingding-yearbook)，模板使用 [Fusion Pixel 点阵字体](https://github.com/TakWolf/fusion-pixel-font)，字体许可说明随模板内嵌。
