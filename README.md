<div align="center">

# 通用 AI 年度报告 Skill (`ai-yearbook`)

**把你和 AI 聊过的一年，装进一台复古电脑。**

基于 [JennieWei/jennie-dingding-yearbook](https://github.com/JennieWei/jennie-dingding-yearbook)（「珍妮的年度报告Skill」）改造的**跨 Agent、多平台通用版**。自动汇总 Codex、Claude Code、Antigravity、Gemini CLI、Cursor 的本地历史对话（也支持任意自定义 JSONL 导出），生成一份可离线翻阅的中文互动 HTML 年报。

[安装到你的 Agent](#安装到你的-agent) · [生成我的年报](#生成我的年报) · [支持的数据来源](#支持的数据来源) · [看看成品](#看看成品)

</div>

![年报首页，复古电脑的屏幕上显示六个可以进入的章节](docs/assets/readme/home.jpg)

*示例人物“小满”和她的对话记录均为虚构。页面截图来自原项目的年报模板。*

## 安装到你的 Agent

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

## 生成我的年报

安装后，在新对话里发送：

```text
使用 ai-yearbook，汇总我今年在各个 AI 工具里的已授权历史对话，直接生成我的个人年度报告。
```

也可以指定年份、称呼或只统计某个来源：

```text
用 ai-yearbook 回顾我的 2026 年，封面昵称用“小满”，吐槽栏标题用“年度观察”。只统计 Claude Code 和 Cursor 的记录，把做过的事情和只讨论过的计划分清楚。
```

**开始前需要什么？**

- 任意支持 Skills 或可运行本地脚本的 AI Agent。
- Python 3.9 或更高版本（Windows 可用 `python` 或 `py -3`）。两个脚本**仅使用 Python 标准库**，零第三方依赖。
- 所选年份里可归属于你的历史对话。已有记录足够时免填问卷、免采访。

## 支持的数据来源

所有本地 SQLite 数据库均以只读 URI（`?mode=ro`）打开，绝不修改原工具数据；`--list-sources` 只探测目录存在性，不读取聊天正文。

| 来源 | `--sources` 标识 | 默认目录 | 说明 |
| --- | --- | --- | --- |
| Codex | `codex` | `CODEX_HOME` 或 `~/.codex` | 只读 `state_*.sqlite`、`thread_history_*.sqlite` 与 `sessions/`、`archived_sessions/` JSONL |
| Claude Code | `claude-code` | `CLAUDE_CONFIG_DIR` 或 `~/.claude` | 读取 `projects/**/*.jsonl`，跳过 `subagents/`、`agent-*`、`isSidechain` 与纯工具输出 |
| Antigravity | `antigravity` | `ANTIGRAVITY_HOME` 或 `~/.gemini/antigravity` | 读取 `brain/*/.system_generated/logs/transcript.jsonl`，仅保留 `USER_EXPLICIT` 轮次 |
| Gemini CLI | `gemini-cli` | `GEMINI_HOME` 或 `~/.gemini` | 兼容 `tmp/` 与 `history/` 下的 `chats/*.jsonl` 与 `chats/*.json` |
| Cursor | `cursor` | Windows `%APPDATA%\Cursor\User`<br>macOS `~/Library/Application Support/Cursor/User`<br>Linux `~/.config/Cursor/User` | 读取 `globalStorage/state.vscdb`（`cursorDiskKV`）及旧版 `workspaceStorage/*/state.vscdb` |
| 任意其他平台 | `--input FILE` | 自定义 JSONL 文件 | `source` 支持任意合法标识（如 `chatgpt`、`claude`、`deepseek`、`opencode`、`custom`），可附带 `project` 和 `tokens` |

常用命令行示例：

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

## 看看成品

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

## 相比原版的主要改动

1. **跨 Agent 通用化**：目录从 `codex-yearbook` 改为 `ai-yearbook`，`SKILL.md` 与文档移除 Codex 专属假设，提供多工具安装与探测方式。
2. **多平台自动采集**：`scripts/history.py` 新增 Claude Code、Antigravity、Gemini CLI、Cursor 四类本地只读适配器，`--input` 取消 `source` 白名单限制并支持可选 `project` 与 `tokens` 字段。
3. **无偏合并与动态统计**：`scripts/build.py` 移除“有 Codex 就丢弃其他来源”的优先逻辑，按全部保留轮次统计日历/分组/词频，并自动生成 `scale`（多平台时显示各工具轮次分布）。加强 Windows 路径隐私检测。
4. **模板去硬编码**：`assets/yearbook.html` 移除 5 处 Codex/ChatGPT 硬编码文案，支持通过 `draft.json` 的 `assistantLabel`（吐槽栏标题）与 `signature`（信末落款）自定义。完整保留原版午夜卧室图片、点阵字体和交互体验。

## 仓库结构

```text
README.md                         使用说明
docs/assets/readme/               虚构示例的实际界面截图
tests/test_yearbook.py            多平台适配器与端到端回归测试（全合成数据）
ai-yearbook/                      安装时复制这个文件夹
├── SKILL.md                      入口和分析规则
├── agents/
│   └── openai.yaml               显示名称和调用指令（兼容 Codex）
├── references/
│   ├── evidence.md               五类本地来源、导出格式与证据判断
│   └── report.md                 各章内容与填写方式
├── scripts/
│   ├── history.py                多平台只读采集、去重与脱敏
│   └── build.py                  统计、核对引用并生成单文件年报
└── assets/
    └── yearbook.html             午夜卧室、字体、图表与页面交互
```

## 致谢

本项目基于 [JennieWei/jennie-dingding-yearbook](https://github.com/JennieWei/jennie-dingding-yearbook)（「珍妮的年度报告Skill」）改造，感谢原作者「珍妮丁丁说AI」的设计与开源。

模板使用 [Fusion Pixel 点阵字体](https://github.com/TakWolf/fusion-pixel-font)，字体许可说明随模板内嵌。
