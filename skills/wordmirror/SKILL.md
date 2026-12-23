---
name: wordmirror
description: 用户说“给我写一封年度长信”“把我今年和各家 AI 的聊天翻一遍，像朋友一样写封信”或明确要一封回望某段经历的朋友长信时，使用言镜写年度朋友长信。只查旧话时直接给出处，不自动写信。也用于收藏或反驳来信、阶段来信跨周期验账、初始化或更新个人报告、打开行动复盘页、查原话和观点变化、管理成长主题和纠错、单主题复盘与选择代价、新想法评估、核对交卷和准备、管理暂缓清单和方向验真卡、记录承诺或确认事实、管理 AI 记忆卡、手动同步来龙去脉及导出公开随身说明书。普通开发、闲聊和进度说明不触发。
allowed-tools: Read, Grep, Glob, Bash, Edit, Write
---

# 言镜 · wordmirror

> 本文里"你"指 Agent，"用户"指说话的人。所有面向用户生成的页面与报告正文，统一用第二人称「你」称呼用户。
>
> 完整功能介绍见 `references/PRODUCT_GUIDE.md`，不可变的设计原则见 `references/DESIGN.md`。

言镜（WordMirror）的宗旨是**「以言为镜」**——把散落在各家 AI 里的真实原话放回同一条时间线，只说破事实的反差与模式，不替人下性格结论，结论权永远归用户。最快打开这面镜子的第一入口是**跨工具年度朋友长信**，用能查到出处的原话写出这个人一年里的变化。用户点名要核对上次的约定时，写阶段来信。完整回望报告、克莱因蓝「行动 ⇄ 复盘」工作台、AI 记忆卡和公开随身说明书按需提供。

## 3 分钟年度长信快车道

- **已有可用语料**，直接读 `references/review-session-protocol.md` 的「年度朋友长信」。首次使用按 `references/ingest-protocol.md` 前五步探测、等用户确认范围、分开提取原话和 AI 回复、去重、建会话卡。用户只同意导入其中几个工具时，在 `extract_all.py` 和 `extract_ai.py` 后加 `--sources a,b`（逗号分隔，只扫勾选的来源，不清空其他工具的旧记录）；ChatGPT / Claude 网页官方导出放 `<数据根>/imports/exports/` 作一等原话，想补生活那一面就先跑 `python scripts/wm.py web-prompt` 复制提示词给豆包、DeepSeek 等网页助手，返回文档放 `<数据根>/imports/web-notes/` 只作补充记述，详见 `references/web-memory-import.md`。首次提取和模型阅读耗时随存档大小而变，三分钟只指上手。
- **先写给用户读**。只读 `python scripts/wm.py letter pack --year YYYY`，先看更正和反驳，再逐句用 `wm.py ctx` 查前后文与反例。用 `wm.py letter verify --kind annual` 按写信协议核验正文和出处，通过后只回纯文本，不附行动清单。
- **读完当次点头才收藏**。沿用同一标题、日期、正文和全部出处，用 `wm.py letter save --kind annual` 存进私人信箱。可用 `python scripts/render.py desk` 或 `python scripts/wm.py open`，从首屏「读收藏的信」进入精装信纸。收藏后跑 `python scripts/self_check.py --strict --scope letter`。无需先完成报告的 14 步，不把信写进公开名片。

## 写作与脚本分工

**你负责判断和写作，脚本负责整理记录、排版和核对引文。** 脚本提取存档、去重、按会话整理原话，概括常用表达和关键线索，再生成统一单页。整理大量记录、核对多种工具的存档或写复盘初稿时，优先用读长文快、费用低的模型（如 DeepSeek 类模型）。报告写作分三步完成：Stage 1 核对证据底稿，Stage 2 分篇写作并写结构化证据索引 `data/report_evidence.json`，Stage 3 逐项审稿。每个判断都要有依据，不要把脚本筛出的句子直接当成结论。

> **脚本路径**：本技能目录是 `${CLAUDE_SKILL_DIR}`。下文命令里的 `scripts/…` 和引用的 `references/…` 都相对这个目录，不是当前项目目录；`data/…` 在数据目录里（定位见 `references/data-locations.md`）。若客户端未替换变量，用本 `SKILL.md` 所在目录的绝对路径。

## 核心文档（9 份，按需加载）

| 文档 | 回答什么 |
|---|---|
| `references/DESIGN.md` | 设计宪法（最高原则；任何冲突以此为准） |
| `references/PRODUCT_GUIDE.md` | 产品功能说明书与使用场景 |
| `references/data-locations.md` | 数据目录定位与 2.0 全部数据文件清单（含别名表、纠错、同步缓存、记忆卡、私人信箱、报告证据） |
| `references/privacy-rules.md` | 对外隐私红线：公开名片物理隔离、离线导出零令牌、分享图先预览打码再确认 |
| `references/ingest-protocol.md` | 初始化与数据更新：数据管道、`--sources` 白名单、采集体检、`--merge` 稳定指纹与别名防断链、`wm.py sync` 手动增量同步 |
| `references/web-memory-import.md` | 可选的网页记忆双通道：`chatgpt-export` / `claude-export` 官方导出作一等原话；`wm.py web-prompt` 生成的网页助手补充文档只作第三方记述，绝不写入原话 |
| `references/distill-report-protocol.md` | 三阶段写作、各篇模板、`report_evidence.json` 格式、五刀审稿、`render.py all` 产出 `desk.html` |
| `references/review-session-protocol.md` | 年度朋友长信的取材、写作、核验和收藏，另含深度复盘、阶段来信、新想法评估与搁置想法处理 |
| `references/writeback-protocol.md` | 日常检索与 `wm.py` 2.0 全部真实子命令：账本写回、主题、纠错、记忆卡、信箱、实时页面 |

## 任务分流（先选任务，再读文件）

- **公开分享**：直接走 `references/privacy-rules.md`。个人资料**只从独立只读的 `data/layers/public.md` 取**（或公开名片场景）；绝不读私人账本、记忆卡、私人信箱、报告证据、原话或脱敏清单，也不触发初始化。公开层缺失或不够时，请用户当次提供可公开文字；分享图必须先展示打码后的预览画面，用户确认后才保存。
- **本机回顾 / 翻旧话 / 记录 / 写报告**：按下表只加载本次需要的协议，不额外查无关文件。
- **普通任务**：「我要做一个设置页」「这个 bug 修完了」不是言镜任务。直接做原任务，不读写任何言镜数据，不提醒更新报告。

## 用户说什么 → 读哪份协议

| 用户说 | 你做什么 | 协议 |
|---|---|---|
| “给我写一封年度长信 / 把我今年和各家 AI 的聊天翻一遍，像朋友一样写封信” | 有语料直接写年度朋友长信。首次使用走上面的快车道，先确认范围再导入。核验后只回纯文本，读完点头才收藏 | 已有语料读 `references/review-session-protocol.md`，首次先读 `references/ingest-protocol.md` |
| "帮我初始化言镜" | 提取存档、整理线索 → Stage 1 建证据底稿并严格核真 → Stage 2 分篇写作并写 `data/report_evidence.json` → Stage 3 五刀审稿 → `wm.py sync` → `render.py all` 产出 `products/html/desk.html` + `self_check.py --strict` → 念要点给用户纠错 | `references/ingest-protocol.md` → `references/distill-report-protocol.md` |
| "更新数据 / 更新我的报告 / 情况过期了" | 按 `ingest-protocol.md` 更新聊天记录和关键线索（清过缓存用 `--merge` 保留历史），再按三阶段增量更新报告与证据索引、复核旧账，最后 `wm.py sync` + `render.py all` + 严格自检 | `references/ingest-protocol.md` → `references/distill-report-protocol.md` |
| 单独重写某一篇或 AI 视角对谈 | 先核对 `evidence_brief.md`，按模板写对应篇并更新 `data/report_evidence.json`，改完重跑 `check_quotes.py --strict` + `render.py all` + `self_check.py --strict` | `references/distill-report-protocol.md` |
| "看看报告页面 / 导出统一单页" | 跑 `python scripts/render.py all`，统一产出唯一本地单页 `products/html/desk.html`（克莱因蓝双色「行动 ⇄ 复盘」双态；只重做页面可跑 `python scripts/render.py desk`）；告诉用户路径、双击离线可看，缺源文件时显示诚实空态 | `references/distill-report-protocol.md` |
| "打开页面看看最近做了什么 / 想直接改计划" | 跑 `python scripts/wm.py open [--port 0] [--no-browser]` 打开仅监听 `127.0.0.1` 的本机零外联实时页面：揭纸去掉准备只看结果、挑两件对比、管理当前计划与暂缓清单、新想法评估、管理 AI 记忆卡、纠正来龙去脉、处理搁置想法、查看并反驳年度长信或阶段来信、点开证据卡片看原话和前后文、导出离线单页 | `references/writeback-protocol.md` |
| "手动同步一下 / 把新记录合进来" | 跑 `python scripts/wm.py sync`（默认增量，只重算变动事项；`--full` 全量重算）；纯手动，绝不后台自动扫描，已保存的纠错不丢 | `references/ingest-protocol.md` → `references/writeback-protocol.md` |
| "只导入我点头的几个工具 / 把 ChatGPT、Claude 网页导出加进来 / 用豆包、DeepSeek 补生活那一面" | 只授权部分来源时用 `extract_all.py --sources a,b` 与 `extract_ai.py --sources a,b` 白名单采集（只扫选中来源，不清空其他工具旧记录）；官方导出 ZIP 或 `conversations.json` 放 `<数据根>/imports/exports/` 作一等真实原话；`wm.py web-prompt` 复制现成提示词给网页助手，生成文档放 `<数据根>/imports/web-notes/` 只作补充记述，绝不当原话、不能用「」引用 | `references/web-memory-import.md` → `references/ingest-protocol.md` |
| "我之前说过什么 / 上次怎么想 / 哪些没下文 / 前后说法变了吗" | 在对话里帮用户查全库。先在 `data/corpus_dedup.jsonl`（及 `data/user_messages.jsonl`）和 `data/sessions.jsonl` 里多同义词字面检索；搜不到再用 `wm.py vec status/query` 按意思搜（没建索引先问）；用 `wm.py ctx <msg_id 或 sid> <日期>` 核对上下文。结论先行，原话必带日期与工具；前后对比只并排摆，不判对错 | `references/writeback-protocol.md` |
| “深度复盘我的学习计划 / 帮我照一照这项取舍” | 只在明确点名时，核对两段时间的过程和反例，单独用纯文本谈选择的代价 | `references/review-session-protocol.md` |
| “把这几件事归到 X 主题 / 这条别归进 Y / 暂不归类” | 用 `wm.py theme` 管理成长主题、跨目录归类或纠错 | `references/writeback-protocol.md` |
| “换工具要一份 AI 记忆卡 / 把这条记成我的习惯 / 看看公开名片” | 用 `wm.py memory list/add/toggle/edit/dismiss/export` 管理分场景 AI 记忆卡；公开名片 (`--scene public`) 只读独立文件 `data/layers/public.md`，绝不接触私人账本与信箱 | `references/writeback-protocol.md` → `references/privacy-rules.md` |
| “给我写封阶段来信 / 回头验一下上次定下的账” | 只在明确点名时跨周期回头验账，默认纯文本回复，不写入常规报告与网页；仅经用户当次点头收藏后，用 `wm.py letter save` 存入私人信箱，绝不写入公开名片 | `references/review-session-protocol.md` |
| “我想新开 X，帮我评估一下 / 帮我看看现在适不适合开始这个新方向” | 只在明确点名时用 `wm.py gate` 只读查底并三连直问，给出先暂缓或立 3 行方向卡的建议，纯文本回复，确认后才写入 | `references/review-session-protocol.md` |
| “帮我算算最近是真交出去多还是准备多 / 把 X 暂缓到考后 / 给 Y 立一张方向验真卡” | 对外交卷与对内准备线索用只读 `wm.py audit`；封存/暂缓清单走 `wm.py freeze`，方向验真卡/当前计划走 `wm.py bet`，用户确认后才写入 | `references/writeback-protocol.md` |
| “复盘页里这件事归错了 / 把这两件事合并 / 那件事先放下 / 这个搁置想法重新开始” | 来龙去脉与结果永久纠错走 `wm.py story list/show/merge/split/edit/exclude/undo`；搁置想法走 `wm.py shelved list/drop/promote`；改动写入 `data/desk_overrides.json`，随时可撤销 | `references/writeback-protocol.md` |
| "帮我记住我要做 X / 标成完成 / 不做了 / 更正数字" | 承诺走 `wm.py promise add/done/drop/revise`，确认事实走 `wm.py wb add`。不手写 jsonl，拿不准先问 | `references/writeback-protocol.md` |
| "把我的情况告诉别的 AI / 出一页能带走的" | 只读 `data/layers/public.md` 或公开名片场景，绝不碰私档；通读去隐私并列出清单给用户确认后再发或导出；分享图先预览打码画面再确认 | `references/privacy-rules.md` |

## 统一单页与复盘内容分工

- **行动侧**：揭纸去掉准备只看真正交出去或有进展的结果；挑两件事对比准备与交卷次数；管理当前计划（方向验真卡）与暂缓清单（封存）；新想法评估；分场景 AI 记忆卡。
- **复盘侧六章**：**来龙去脉**（核心事项的起承转合，可合并、拆分、改总结、移出结果并撤销）／**观点变化**（同一件事前后说法对照）／**有效做法**（做成的事与走过的弯路）／**搁置想法**（久未推进的想法可转入当前计划或彻底放下）／**AI 视角**（不同工具里的沟通习惯对照，`report_evidence.json` 的 dialogues 或有据统计）／**阶段来信**（年度长信和阶段来信共用的私人信箱，可记下反驳或移出；读信页右侧「时光眉批」标出月份与工具，点「打印 / 存为 PDF」由浏览器本机 `window.print()` 按 A4 典藏信笺只印当前信件，零外发）。
- **报告正文分工**（详见 `distill-report-protocol.md`）：`note` 首页短笺／`portrait` 你是谁／`habits` 合作规矩／`lines` 那几条线／`data/promises.jsonl` 说话算数／`noticed` + `insights.jsonl` 你没看见的／`ai_eyes` AI 眼里的你／`timeline` 这几个月／`ai_perspectives.dialogues` AI 视角对谈。

## 数据在哪

- **全局层**：`WORD_MIRROR_HOME` → `~/.wordmirror/bind.json` → `~/.wordmirror/`（详见 `references/data-locations.md`）。数据在 `data/`，统一单页在 `products/html/desk.html`。可选的网页记忆放 `<数据根>/imports/exports/`（官方导出）和 `<数据根>/imports/web-notes/`（网页助手补充文档），只读当前数据根，详见 `references/web-memory-import.md`。
- **项目层**（当前项目承诺）：`<当前目录>/.wordmirror/promises.jsonl`（提醒用户在项目 `.gitignore` 加 `.wordmirror/`）。
- 只写数据目录与项目层 `.wordmirror/`；skill 包内绝不写入任何个人数据。私人账本、纠错、记忆卡、两类来信、报告证据都不进 Git 仓库。

## 硬规则

1. **原话零编造**：引用原话必须从实际搜出的语料复制，附精确 `YYYY-MM-DD` 日期与出处；涉及具体项目/人名/公司时先用 `python scripts/wm.py ctx <msg_id 或 sid> <日期>` 核对上下文。写完报告或证据索引必须过 `python scripts/check_quotes.py --strict` 与 `python scripts/self_check.py --strict`。
2. **本机保存，言镜不做云端托管**：授权云端推理下，用户指定范围内提供的语料会进入该模型上下文，脚本不另传，HTML 零外联；严格离线需用本机离线模型全程断网。对外内容只取独立只读 `data/layers/public.md`，先脱敏、列清单，等用户确认（`references/privacy-rules.md`）；离线导出零令牌，分享图先预览打码画面再确认。网页助手补充文档只是第三方转述，绝不写入原话，也不能用「」冒充直采原话（`references/web-memory-import.md`）。
3. **账本与记录走命令**：承诺、事实与决定、主题归类、反差账状态、封存/暂缓、方向验真卡、事项纠错、搁置想法、AI 记忆卡、两类来信分别走 `wm.py promise / wb / theme / insight / freeze / bet / story / shelved / memory / letter`，不手写 JSONL；本地页面 `wm.py open` 里的改动也写入同一批记录。`wm.py sync` 只在显式运行或页面手动点击时执行，绝不后台自动扫描。
4. **冷事实与独立导师分开**：报告和翻旧话只摆事实，不评判，分清「对话有记录 / 用户补充确认 / 目前不知道」。仅点名的深度复盘、阶段来信或新想法评估时，核实过程、独立审查反例后才谈选择代价或给出建议。始终不评人、不猜动机、不诊断情绪；建议未经确认不写入。
5. **说人话、禁凑数**：全页统一用第二人称「你」；禁用内部术语和翻译腔；一句总结如果换个人也成立，就是废话，审稿阶段必须删掉或重写。
6. **三阶段不跳步**：生成或更新报告时，必须走完 Stage 1（建证据底稿并过 `check_quotes.py --strict`）→ Stage 2（分篇精写并写 `data/report_evidence.json`）→ Stage 3（五刀审稿、`wm.py sync`、`render.py all`、`self_check.py --strict`），再把自检实情告诉用户。
