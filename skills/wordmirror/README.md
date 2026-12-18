# WordMirror（言镜）2.0

言镜把散落在多个 AI 编程和对话工具里的历史原话，按事项和日期整理成一张本地可交互的克莱因蓝网页：用「行动」查进展，用「复盘」追踪长期变化，再把自己选定的合作习惯做成跨平台 AI 记忆卡。

[快速开始](#快速开始) · [支持的本机存档](#支持的本机存档) · [常用命令](#常用命令) · [隐私与安全](#隐私与安全) · [产品指南](references/PRODUCT_GUIDE.md)

- **本地优先**：无需注册言镜账号，不收集遥测，个人档案默认保存在自己的电脑上。
- **核心脚本只用 Python 标准库**：常规存档提取、去重、字面搜索和网页生成无需安装第三方包。
- **一页两种模式，零外联**：本机交互版只连接本机服务，离线只读版双击即开。
- **手动增量同步**：只重算已导入记录中有变化的事项，不在后台扫描客户端。
- **公开名片物理隔离**：公开文字单独保存，不从私人记忆、原话或信箱自动生成。

## 为什么做 WordMirror

- **记得说过，忘了在哪个工具里。** 在对话里让 AI 查全库。知道消息或会话编号和日期时，用 `wm.py ctx` 查看前后文，分清自己的决定和助手的建议。
- **每天都在忙，周末却说不清做完了什么。** 把反复讨论的准备工作和有完成记录的事项分开看。
- **更换助手，总要重新交代偏好。** 按这次任务挑几条已经验证过的习惯，不必搬走整段聊天记录。
- **想让 AI 了解自己，又不想把全部历史交给云端。** 在本机整理和检索，另行决定哪些材料可以交给模型分析。

## 2.0 核心功能

### 行动：从准备工作看到实际结果

本机版可自由选择起止日期，首尾两天都算，应用后实时重算。也可以直接选「近 7 天」「本月」「近 90 天」「今年」或「全部」。描图纸列出反复出现的准备短语和次数，点开就能核对原话、日期和工具。

![行动模式：日期区间、准备短语及出现次数、底部四个工具](assets/shots/desk-before.png)

点「去掉准备，看真结果」揭开描图纸，分栏查看「已完成」和「进行中」。点「选两件对比」，并排核对两件事各有多少次准备和完成记录。揭纸前数的是发言条数，揭纸后数的是已完成事项，同一件事只算一次，不能把两个数字相除当成完成率。

![揭纸后的行动模式：已完成和进行中的事项，以及选两件对比入口](assets/shots/desk-after.png)

点任意事项查看关联原话。归错了，可以改总结或移出结果；同一件事分散在多个项目里，可以到「来龙去脉」合并或拆分。更正单独保存在 `data/desk_overrides.json`，不会改写原话。除非主动撤销，增量同步和全量重算都会保留更正。

页面底部有四个常用工具：

- **当前计划**：写下第一步、完成标准、暂停条件和复查日，到期记录结果，决定继续、调整还是放下。
- **暂缓清单**：把暂时不做的事留到指定日期再看，届时可以恢复或放下。
- **新想法评估**：用 3 分钟核对相似原话、已有承诺、当前计划和暂缓事项，看看新安排会挤掉什么，再决定是否开始。
- **AI 记忆卡**：整理合作习惯，按场景挑选要带到下一个助手的内容。

### 复盘：沿着原话回看变化

「行动」的日期只限定当期进展。「复盘」保留事项的完整时间线，方便追溯更早的决定。

![复盘模式：六个标签页，来龙去脉按时间排列来自不同工具的原话](assets/shots/desk-review.png)

*以上三张界面截图基于虚构示例数据渲染。*

| 标签页 | 可以查什么、做什么 |
| --- | --- |
| 来龙去脉 | 按日期串起同一事项在不同工具里的记录，展开上下文，核对每次决定的出处。 |
| 观点变化 | 并排看早期说法和后来的转折，回查两次发言之间发生了什么。 |
| 有效做法 | 对照做成的事和反例，回到具体步骤，确认某条做法有效或标记不准。 |
| 搁置想法 | 找出反复讨论后长期没有进展记录的想法。核实近况后，可转入当前计划或放下。这里与主动设置的暂缓清单分开。 |
| AI 视角 | 比较不同工具里的提问方式和表达习惯。有对谈内容时，可在浏览器离线生成分享图，先看打码预览，确认后再保存 PNG。 |
| 阶段来信 | 只显示你主动收藏到私人信箱的信。可核对引文、写下反驳、移出或恢复，来信绝不进入公开名片。 |

### AI 记忆卡与公开名片

私人卡片分为「通用习惯」「编程偏好」「写作风格」。本机版支持新增、改错、勾选、划掉和恢复。复制或下载时，只取当前场景中已勾选且未划掉的条目，先预览脱敏文本，再确认导出。言镜不会替你把卡片发送给其他平台。

「公开名片」只读你自行填写的 `data/layers/public.md`。本机页面单独请求 `GET /api/memory?scene=public`，导出时单独请求 `GET /api/memory/export?scene=public`。两次请求都不读取私人笔记、记忆卡、信箱、原话或私有脱敏清单。名片为空就留空；通过记忆卡接口尝试修改公开名片会返回 `403`。

### 本机交互版与离线只读版

| 功能 | 本机交互版 · `wm.py open` | 离线只读版 · `products/html/desk.html` |
| --- | --- | --- |
| 打开方式 | 启动本机服务，浏览器实时读写 | 双击单个 HTML 文件，查看生成时的内容 |
| 行动与复盘 | 自选起止日或切换预设，实时重算 | 可切换预设、揭纸、对比事项和查看六个标签页 |
| 看原话 | 点开证据卡片，展开前后文 | 阅读卡片附带的原话 |
| 保存和更新 | 保存计划、更正和卡片，手动同步 | 不写回；要看到最新内容，需重新导出 |

**离线文件仍是私人档案。** 即使只导出某段日期，文件也可能包含其他时期的复盘内容、记忆卡和收藏的信。对外介绍请用公开名片。

## 支持的本机存档

适用于 Windows、macOS 和 Linux。建议使用 Python 3.11 和现代浏览器。自动整理报告还需要能读取 [SKILL.md](SKILL.md)、运行本机脚本的 AI 助手。能导入某个工具的存档，不代表该工具能安装技能。

内置探测覆盖以下 14 种来源。支持级别见[存档登记表](scripts/_registry.py)，实际读取方式见[提取脚本](scripts/extract_all.py)。探测到文件不等于其中一定有可用正文。

| 支持级别 | 客户端 | 读取范围 |
| --- | --- | --- |
| 稳定 | Codex、Claude Code、Qwen、WorkBuddy、Pi | 本机 JSONL 会话；另支持 Codex 压缩存档和 Claude Code 主历史 |
| 稳定 | Antigravity、ZCode | Antigravity IDE 与 CLI 的会话记录；ZCode CLI 的 SQLite 会话库 |
| 有限 | AtomCode、CatPaw、Grok | 分别读取对话日志、纯文本记录、Shell 输入。CatPaw 日期取文件修改时间，Grok 不采集 AI 回复 |
| 实验性 | Cursor、Devin CLI、Devin GUI | Cursor 的 `cursorDiskKV` 消息、Devin 的 CLI 会话库和 GUI 单会话数据库 |
| 实验性 | DeepSeek Harness（`dsh`） | 压缩的 `session.jsonl.zstd` 会话 |

也会探测 T3 Code 托管的 Codex、Claude Code、Pi 和 Antigravity 存档。言镜不登录云端账号，也不能恢复本机没有保存的对话。

- **压缩存档**：读取 Codex 的 `.jsonl.zst` 或 DeepSeek Harness 的 `.jsonl.zstd` 需要 `zstandard`，可用 `python -m pip install zstandard` 安装。
- **语义检索**：按意思搜索需另装 `chromadb`、`sentence-transformers`，并准备本机嵌入模型 `paraphrase-multilingual-MiniLM-L12-v2`。首次建索引可能下载模型，按原词搜索不需要这些依赖。

## 快速开始

### 1. 安装技能

将仓库中的 `skills/wordmirror/` 整个复制到助手的技能目录，保留 `wordmirror/` 这一层。也可以在**仓库根目录**用 Bash 批量安装：

```bash
bash skills/wordmirror/scripts/sync.sh
```

[安装脚本](scripts/sync.sh)只处理已存在的 `~/.agents/skills`、`~/.claude/skills`、`~/.cursor/skills-cursor` 和 `~/.workbuddy/skills`。它会**替换目标目录下整个 `wordmirror/`**，按白名单复制 `SKILL.md`、`README.md`、`LICENSE`、`references/`、`scripts/` 和 `assets/`。如有本地修改，请先备份。安装脚本不负责同步对话。

### 2. 先探测，再确认导入范围

对安装了技能的助手说：

> 初始化言镜。先用 `python scripts/detect_agents.py` 列出本机找到的存档和文件数量，不读取正文。等我确认范围后再导入、去重、核对引文并生成报告和网页。

探测只统计文件。默认提取脚本会遍历所有支持的来源；若只授权部分存档，请先让助手确认能隔离其余来源，再执行提取。页面的来源排除设置不能代替导入前的限制。

脚本分开整理用户原话和 AI 回复。助手依据原话写报告，把判断和出处记入 `data/report_evidence.json`，再由脚本核验引文、同步事项并生成网页。详见[导入与更新流程](references/ingest-protocol.md)。

### 3. 打开工作台或导出离线单页

以下命令都在 `wordmirror/` 技能目录运行。要在页面上修改计划、核对原话或纠错，运行：

```bash
python scripts/wm.py open
```

保持终端运行，用完按 `Ctrl+C` 停止服务。只想离线阅读，运行下面的命令，再双击数据目录中的 `products/html/desk.html`：

```bash
python scripts/render.py all
```

## 常用命令

有新对话时，先让助手按授权范围合并存档；有新的报告需求时，另请助手更新报告。`sync` 只重算已导入的事项，`render.py all` 只根据已有材料生成页面，不会代替导入或写作。

下表中的 `[]` 表示可选参数，`<>` 表示要替换的值，运行时不输入括号。

| 命令 | 用途 |
| --- | --- |
| `python scripts/wm.py open` | 启动本机工作台。加 `--no-browser` 只打印地址。 |
| `python scripts/wm.py sync [--full]` | 手动增量同步；加 `--full` 重算全部事项。 |
| `python scripts/render.py all` | 重新生成离线单页。 |
| `python scripts/wm.py ctx <消息或会话编号> [日期]` | 查消息上下文，或按会话编号和 `YYYY-MM-DD` 日期定位对话。 |
| `python scripts/wm.py story list` | 列出事项；用 `show` 查看，`merge`、`split`、`edit`、`exclude` 更正，`undo` 撤销。 |
| `python scripts/wm.py shelved list` | 查搁置想法；用 `promote` 转入计划，`drop` 放下。 |
| `python scripts/wm.py memory list --scene coding` | 查编程偏好。场景可换为 `general`、`writing` 或只读的 `public`。 |
| `python scripts/wm.py letter list` | 查私人信箱；用 `save` 收藏、`rebut` 反驳、`remove` 移出、`restore` 恢复。 |
| `python scripts/wm.py bet list` | 查看当前计划；用 `add` 新建，`settle` 记录结果。 |
| `python scripts/wm.py freeze list` | 查看暂缓清单及复查安排。 |
| `python scripts/wm.py gate "新想法"` | 只读核对相关历史、承诺和计划，不自动新增事项。 |
| `python scripts/self_check.py --strict` | 生成报告后严格核验引文、隐私和页面；检查技能包本身时改用 `--mode dev`。 |

完整参数和写入示例见[命令与记录管理](references/writeback-protocol.md)。

## 隐私与安全

- **数据与程序分开**：默认数据目录为 `~/.wordmirror/`，可通过 `WORD_MIRROR_HOME` 指定。`data/` 存原话、报告依据和私人记录，`products/` 存生成文件。项目承诺另存于项目的 `.wordmirror/`，请将它加入 `.gitignore`。
- **没有后台采集**：只有主动运行提取流程才读取客户端对话。打开工作台或点击「手动更新」不会导入新聊天。
- **网页不请求外部资源**：本机服务只监听 `127.0.0.1`，写入时校验请求来源和本次启动的随机令牌。离线页不含写入令牌，内容安全策略禁止网络连接。
- **脱敏失败就停止**：已有的 `data/layers/redact_list.json` 或 `data/privacy/redact.txt` 损坏、无法读取时，依赖清单的操作会报错，不会改为输出未打码原文。
- **公开名片只认独立文件**：拒绝用符号链接或硬链接指向其他文件，不从私档补全。分享前仍需逐次核对文字或图片。
- **本地保存与模型推理分开**：若授权云端助手分析，交给它的内容会进入该模型的上下文。要求全程不出本机，请提前备好依赖和本机模型，断网运行。

## 项目结构与文档

```text
wordmirror/
├── SKILL.md                 助手入口与任务分工
├── README.md
├── LICENSE
├── assets/
│   ├── desk/                六个页面模块与视觉规范
│   │   ├── shell.html       页面结构
│   │   ├── styles.css       样式与布局
│   │   ├── app.js           模式切换、查看原话和更新
│   │   ├── work.js          行动与记忆卡
│   │   ├── review.js        六个复盘标签页
│   │   ├── art.js           插画与分享图
│   │   └── VISUAL_DESIGN.md
│   ├── layers/              公开名片和脱敏清单的空模板
│   ├── logos/               工具图标
│   └── shots/               界面截图
├── scripts/                 存档探测、提取、检索、本机服务、渲染与自检
├── references/              八份核心文档
└── tests/                   命令行、数据处理、网页和隐私测试
```

- **使用与设计**：[产品指南](references/PRODUCT_GUIDE.md) · [设计原则](references/DESIGN.md) · [视觉与交互规范](assets/desk/VISUAL_DESIGN.md)
- **数据与隐私**：[数据目录和文件清单](references/data-locations.md) · [隐私与分享规则](references/privacy-rules.md)
- **导入与报告**：[初始化和更新](references/ingest-protocol.md) · [报告写作与引文核验](references/distill-report-protocol.md)
- **复盘与记录**：[深度复盘、阶段来信和新想法评估](references/review-session-protocol.md) · [检索、纠错与记录管理](references/writeback-protocol.md)
