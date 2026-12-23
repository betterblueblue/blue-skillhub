# WordMirror（言镜）2.0 · 以言为镜，用你说过的话照见自己

**言镜（WordMirror），意思是「以言为镜」**：平时你对着不同 AI 说过的每一句真话——卡壳时的焦躁、突然拍板的决定、反复推翻的想法、工作缝隙里的日常——单看一段只是碎片，聚到一起就是一面只属于你的镜子。言镜把这些散落在各处的历史原话留在你自己电脑上，用你亲口说过的话照见真实的自己：**只摆出可核对的事实反差与长期模式，不给你贴性格标签，结论权永远归你；每一处判断都能点回当时的原话和上下文。**

**最快打开这面镜子的方式，是先收一封有出处的年度朋友长信。** “年底了，像朋友一样给我写封信”传得很广，可你在 Claude Code 里改了半年的 bug，在 Codex 里推翻了春天的决定，直到秋天才在 Pi 或 ChatGPT 里说起后来怎么样了。只看一个平台，助手可能记得你修过什么，却不知道你为什么改了主意；缺的那几个月，最容易被一句“这一年你辛苦了”带过，甚至被编成一段没发生过的故事。

WordMirror 能探测 Claude Code、Codex、Cursor、Antigravity、Pi 等 [14 种本机存档](#支持的本机存档)，也能用 `--sources` 只勾选你点头的几个；还可选接入 ChatGPT / Claude 网页官方导出和任意网页助手的补充记述。你确认范围后，脚本在自己电脑上整理对话，助手回看几个月前后的原话、查清反例再写信——**零鸡汤、零编造**，每处直接引文都要逐字对上可见的用户消息，缺了记录就留白，你否决过的判断也不会换个说法再写一遍。

想继续往深处照，再打开克莱因蓝「行动 ⇄ 复盘」双态工作台（分清反复准备和真正做成的事，沿着原话回看观点变化与来龙去脉），或挑几条合作习惯做成跨平台 AI 记忆卡。每人自己跑自己的，无需注册、不设服务器、不收遥测。使用云端助手时，仅你授权交给它的材料会进入模型上下文。

![WordMirror 精装年度长信与右侧跨工具时光眉批](assets/shots/desk-letter.png)

*精装年度长信与右侧的「时光眉批」：每句蓝色下划线引文都能对上具体月份和工具。*

[快速开始](#快速开始) · [支持的本机存档](#支持的本机存档) · [常用命令](#常用命令) · [隐私与安全](#隐私与安全) · [产品指南](references/PRODUCT_GUIDE.md)

## 快速开始

### 安装技能

建议用 Python 3.11 和能读取 [SKILL.md](SKILL.md)、执行本机脚本的 AI 助手。把仓库中的 `skills/wordmirror/` 整个复制到助手的技能目录，保留 `wordmirror/` 这一层。也可在仓库根目录用 Bash 批量安装。

```bash
bash skills/wordmirror/scripts/sync.sh
```

[安装脚本](scripts/sync.sh)只处理已存在的 `~/.agents/skills`、`~/.claude/skills`、`~/.cursor/skills-cursor` 和 `~/.workbuddy/skills`。它会**替换目标目录下整个 `wordmirror/`**，有本地修改请先备份。安装时不会导入对话。

### 先收一封年度朋友长信

复制这句话给助手就能开始。

> 用言镜给我写一封年度长信。先探测本机有哪些 AI 聊天存档，只列工具、文件数和大小，等我确认范围后再导入。把我今年和各家 AI 的聊天翻一遍，像朋友一样写封信。逐句核对引用，先在这里给我读，等我说收藏再保存。

**3 分钟快车道**省掉的是等待完整报告的步骤。首次全量提取和模型阅读要多久，取决于本机存档大小和模型速度。已有可用记录就能直接写。常规提取、去重和排版只用 Python 标准库，压缩存档需要额外依赖。

提取脚本默认遍历所有支持的本机来源。只同意导入其中几个时，用 `--sources` 按来源自主勾选：运行 `python scripts/extract_all.py --sources codex,claude-code`，AI 回复在 `extract_ai.py` 后加同样的 `--sources`。脚本只扫你点头的工具，绝不越界，也不会清空其余工具已有的旧记录（详见[按来源勾选](#按来源勾选)）。写信时选“今年”只限定取材时间，不限制首次导入。能读到哪些话，以本机实际保存且可解析的记录为准；工作之外的生活那一面，可以按需用[可选网页记忆双通道](#可选网页记忆双通道)补齐。

喜欢这封信，就在读完后说“收藏这封信”。再打开工作台，点首屏顶部的来信细条，就能在精装信纸上重读。只想在对话里读，到这里就结束了。想留在纸上，读信页点「打印 / 存为 PDF」，浏览器只在本机调用 `window.print()`，按全幅暖纸底 A4 典藏信笺版式印出当前信件，不发任何网络请求。

### 再按需补完整报告

> 用已经导入的记录补齐言镜的 7 篇报告和行动复盘页，核对引文，生成离线页并做完整自检。

[完整流程](references/ingest-protocol.md)复用已有原话和会话卡。助手把报告正文和出处写进 `data/report_evidence.json`，脚本核验引文、同步事项并生成网页。

### 打开工作台或导出离线单页

后续命令都在 `wordmirror/` 技能目录运行。收藏信后就能打开本机交互版，无需先写报告。

```bash
python scripts/wm.py open
```

保持终端运行，用完按 `Ctrl+C` 停止服务。想离线读，运行下面的命令，再双击数据目录中的 `products/html/desk.html`。

```bash
python scripts/render.py desk
```

## 2.0 核心功能

### 行动：从准备工作看到实际结果

本机版可自由选择起止日期，首尾两天都算，应用后实时重算。也可以直接选「近 7 天」「近 30 天」「本月」「近 90 天」「今年」或「全部」。描图纸列出反复出现的准备短语和次数，点开就能核对原话、日期和工具。

![行动模式：日期区间、准备短语及出现次数、顶部年度来信细条与底部四个工具](assets/shots/desk-before.png)

点「去掉准备，看真结果」揭开描图纸，分栏查看「已完成」和「进行中」。点「选两件对比」，并排核对两件事各有多少次准备和完成记录。揭纸前数的是发言条数，揭纸后数的是已完成事项，同一件事只算一次，不能把两个数字相除当成完成率。

![揭纸后的行动模式：六件事项的蓝金网点插画，以及顶部保留的克莱因蓝来信细条](assets/shots/desk-after.png)

点任意事项查看关联原话。归错了，可以改总结或移出结果；同一件事分散在多个项目里，可以到「来龙去脉」合并或拆分。更正单独保存在 `data/desk_overrides.json`，不会改写原话。除非主动撤销，增量同步和全量重算都会保留更正。

页面底部有四个常用工具：

- **当前计划**：写下第一步、完成标准、暂停条件和复查日，到期记录结果，决定继续、调整还是放下。
- **暂缓清单**：把暂时不做的事留到指定日期再看，届时可以恢复或放下。
- **新想法评估**：用 3 分钟核对相似原话、已有承诺、当前计划和暂缓事项，看看新安排会挤掉什么，再决定是否开始。
- **AI 记忆卡**：整理合作习惯，按场景挑选要带到下一个助手的内容。

### 复盘：沿着原话回看变化

「行动」的日期只限定当期进展。「复盘」保留事项的完整时间线，方便追溯更早的决定。

![复盘模式：六个标签页，来龙去脉按时间排列来自不同工具的原话](assets/shots/desk-review.png)

*以上三张工作台截图与首屏长信图、下文 A4 典藏信笺图，均基于同一套虚构示例数据渲染，不含任何真实个人记录。*

| 标签页 | 可以查什么、做什么 |
| --- | --- |
| 来龙去脉 | 按日期串起同一事项在不同工具里的记录，展开上下文，核对每次决定的出处。 |
| 观点变化 | 并排看早期说法和后来的转折，回查两次发言之间发生了什么。 |
| 有效做法 | 对照做成的事和反例，回到具体步骤，确认某条做法有效或标记不准。 |
| 搁置想法 | 找出反复讨论后长期没有进展记录的想法。核实近况后，可转入当前计划或放下。这里与主动设置的暂缓清单分开。 |
| AI 视角 | 比较不同工具里的提问方式和表达习惯。有对谈内容时，可在浏览器离线生成分享图，先看打码预览，确认后再保存 PNG。 |
| 阶段来信 | 年度朋友长信和阶段来信共用的私人信箱。点蓝色下划线查引文出处，本机版还能写下反驳或移出信件。 |

**两种信，读法不同。** 想回望自己这一年怎么过，写年度朋友长信。想知道上次约定的事后来怎样，写阶段来信。只有信箱里有可见收藏，行动首屏才显示年度来信细条。点进去就能看到蓝金双线、右侧带时光眉批的精装信纸。离线版可读引文及附带的日期和工具，本机版还能展开前后文。信纸右侧的「时光眉批」按月份和工具列出跨段引文；屏幕够宽时随段落并排，悬停或点按任一处都能回到原话。读信页点「打印 / 存为 PDF」，浏览器只在本机调用 `window.print()`，按全幅暖纸底 A4 典藏信笺只印当前信件，零外发。

信箱只收你当次读完点头收藏的信。移出后可以恢复。私人来信绝不写入公开名片，也不做外发分享图；打印 / 存为 PDF 同样只在本机完成，不会生成任何外发链接。

![A4 典藏打印版：蓝金双线信笺天头、左文右眉批、我的看法批注与私人珍藏页脚](assets/shots/desk-print.png)

*A4 典藏打印版：左文右眉批，蓝金双线天头下排深蓝标题与楷体正文，信尾附「我的看法」批注和「私人珍藏 · 本机生成」藏书页脚。*

### AI 记忆卡与公开名片

私人卡片分为「通用习惯」「编程偏好」「写作风格」。本机版支持新增、改错、勾选、划掉和恢复。复制或下载时，只取当前场景中已勾选且未划掉的条目，先预览脱敏文本，再确认导出。言镜不会替你把卡片发送给其他平台。

「公开名片」只读你自行填写的 `data/layers/public.md`。本机页面单独请求 `GET /api/memory?scene=public`，导出时单独请求 `GET /api/memory/export?scene=public`。两次请求都不读取私人笔记、记忆卡、信箱、原话或私有脱敏清单。名片空白时，本机版可以生成一份只用通用写法的草稿，由你审阅修改并确认后才创建；已有名片只读，不会被草稿自动覆盖，也绝不从私人信箱或私人记忆卡取值。通过记忆卡接口尝试修改公开名片会返回 `403`。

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

### 按来源勾选

不确定要导入哪些工具时，先跑 `python scripts/detect_agents.py` 看探测结果。用户只同意其中几个，就在 `extract_all.py` 和 `extract_ai.py` 后加 `--sources`：

```bash
python scripts/extract_all.py --sources codex,claude-code,chatgpt-export
python scripts/extract_ai.py --sources codex,claude-code,chatgpt-export
```

`--sources` 用逗号分隔，大小写和别名会自动归一，传入未知来源会直接报中文错误并非零退出。脚本只扫描你勾选的来源，绝不越界；未选中来源的旧记录原样保留，数量骤降保护也只按选中来源计算。不传 `--sources` 时保持原来的全量探测。

### 可选网页记忆双通道

本机存档之外，`<数据根>/imports/` 还支持按两种**证据等级完全不同**的通道接入网页版助手的记忆。目录不存在或为空时静默跳过，不影响本机流程；完整说明见[网页版助手记忆接入](references/web-memory-import.md)。

- **通道 A · 官方原始导出（一等真实原话）**：把 ChatGPT 或 Claude 网页版官方导出的 ZIP 或 `conversations.json` 放进 `<数据根>/imports/exports/`（也可以直接放在 `imports/` 根目录），对应 `chatgpt-export` / `claude-export` 来源。它写入原话库，和本机原话同级，照常接受逐字核验。
- **通道 B · 网页助手结构化补充文档（第三方转述，补齐生活那一面）**：运行 `python scripts/wm.py web-prompt` 复制现成提示词，发给豆包、DeepSeek、Gemini、Kimi 等任意网页助手；把它生成的结构化文档放进 `<数据根>/imports/web-notes/`（支持 `.md` / `.json` / `.txt`）。它只进入写给用户的底料里的「网页助手补充记述」独立板块，明确标注证据等级，绝不写入本地原话，也不能用「」冒充直采原话。

## 常用命令

有新对话时，先让助手按授权范围合并存档；有新的报告需求时，另请助手更新报告。`sync` 只重算已导入的事项，`render.py all` 只根据已有材料生成页面，不会代替导入或写作。

下表中的 `[]` 表示可选参数，`<>` 表示要替换的值，运行时不输入括号。

| 命令 | 用途 |
| --- | --- |
| `python scripts/detect_agents.py` | 探测本机 AI 存档与可选网页导入来源，只列工具、文件数和大小，不读正文。 |
| `python scripts/extract_all.py [--sources a,b] [--merge]` | 提取用户原话。只同意部分来源时用 `--sources` 勾选，只扫选中来源并保留其余工具旧记录。 |
| `python scripts/extract_ai.py [--sources a,b] [--merge]` | 提取 AI 回复正文，`--sources` 口径同上。 |
| `python scripts/wm.py web-prompt [--save 文件]` | 输出可直接复制给豆包、DeepSeek、Gemini、Kimi 等网页助手的补充记忆提示词；把生成文档放进 `<数据根>/imports/web-notes/`。 |
| `python scripts/wm.py letter pack --year YYYY` | 只读整理该年材料。可换成 `--from YYYY-MM-DD --to YYYY-MM-DD`，不指定日期则取全部可见记录。 |
| `python scripts/wm.py letter verify --kind annual --title "信题" --date YYYY-MM-DD --body-file <文件> --anchor "原话\|msg_id"` | 只读核验年度信。至少引用一句 `「原话」`，多处原话重复传 `--anchor`。 |
| `python scripts/wm.py letter save --kind annual --title "信题" --date YYYY-MM-DD --body-file <文件> --anchor "原话\|msg_id"` | 当次读完同意收藏后，用同一正文和全部出处再验并保存。 |
| `python scripts/self_check.py --strict --scope letter` | 收藏后检查隐私规则、可见语料、所有未移出的来信和已有离线页。空信箱会失败，无需报告。 |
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

长信推荐用 `--body-file` 读取 UTF-8 文件，传 `-` 就从标准输入读取，避免 Windows 等终端截断多段正文。年度信要显式写 `--kind annual`，省略时按阶段来信处理。详见[写信和核验规则](references/review-session-protocol.md)与[完整命令](references/writeback-protocol.md)。

## 隐私与安全

- **数据与程序分开**：默认数据目录为 `~/.wordmirror/`，可通过 `WORD_MIRROR_HOME` 指定。`data/` 存原话、报告依据和私人记录，`products/` 存生成文件。项目承诺另存于项目的 `.wordmirror/`，请将它加入 `.gitignore`。
- **没有后台采集**：只有主动运行提取流程才读取客户端对话。打开工作台或点击「手动更新」不会导入新聊天。
- **网页不请求外部资源**：本机服务只监听 `127.0.0.1`，写入时校验请求来源和本次启动的随机令牌。离线页不含写入令牌，内容安全策略禁止网络连接。读信页的「打印 / 存为 PDF」同样只由浏览器在本机调用 `window.print()`，零外发。
- **网页导入只读当前数据根**：`imports/` 只在当前确定的数据根下查找，不会回退扫描用户主目录；网页助手补充文档不会被写进原话，也不能冒充逐字引文。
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
│   └── shots/               五张界面截图（行动、复盘、年度长信、A4 典藏信笺）
├── scripts/                 存档探测、提取、检索、本机服务、渲染与自检
├── references/              九份核心文档
└── tests/                   命令行、数据处理、网页和隐私测试
```

- **使用与设计**：[产品指南](references/PRODUCT_GUIDE.md) · [设计原则](references/DESIGN.md) · [视觉与交互规范](assets/desk/VISUAL_DESIGN.md)
- **数据与隐私**：[数据目录和文件清单](references/data-locations.md) · [隐私与分享规则](references/privacy-rules.md)
- **导入与报告**：[初始化和更新](references/ingest-protocol.md) · [网页版助手记忆接入（可选双通道）](references/web-memory-import.md) · [报告写作与引文核验](references/distill-report-protocol.md)
- **复盘与记录**：[年度朋友长信、深度复盘、阶段来信和新想法评估](references/review-session-protocol.md) · [检索、纠错与记录管理](references/writeback-protocol.md)
