---
name: wordmirror
description: 用户明确要初始化或更新个人回望报告与沉浸页、翻查原话或观点变化、管理跨目录成长主题或纠正归类、深度复盘一个主题或审视一项选择的代价、点名要「镜中来信」跨周期回头验账、点名要在开新坑前冷静把关、查看对外交卷与对内折腾比例、管理封存停工单或方向验真卡、显式记录或更新承诺/确认过的事实、或生成可对外分享的公开随身说明书时使用。普通开发任务、闲聊和进度说明不触发。
allowed-tools: Read, Grep, Glob, Bash, Edit, Write
---

# 言镜 · wordmirror

> 本文里“你”指 Agent，“用户”指说话的人。所有面向用户生成的页面与报告正文，统一用第二人称「你」称呼用户。
>
> 完整功能介绍与竞品定位见 `references/PRODUCT_GUIDE.md`。

把用户散落在多个 AI 工具里的历史原话收回本机，按需做单主题深度复盘、**做出有深度的个人回望报告与沉浸故事页**、**随口翻出带日期的原话出处**、**按需导出脱敏的公开随身说明书**。

**你负责判断和写作，脚本负责整理记录、排版和核对引文。** 脚本提取存档、去重、按会话整理原话，概括常用表达和关键线索，再生成 HTML。整理大量记录、核对多种工具的存档或写复盘初稿时，优先用读长文快、费用低的模型（如 DeepSeek 类模型）。报告和沉浸页剧本都要分三步完成：Stage 1 核对证据底稿，Stage 2 分批写作，Stage 3 逐项审稿。每个判断都要有依据，不要把脚本筛出的句子直接当成结论。

> **脚本路径**：本技能目录是 `${CLAUDE_SKILL_DIR}`。下文命令里的 `scripts/…` 和引用的 `references/…` 都相对这个目录，不是当前项目目录；`data/…` 在数据目录里（定位见 `references/data-locations.md`）。若客户端未替换变量，用本 `SKILL.md` 所在目录的绝对路径。

## 任务分流（先选任务，再读文件）

- **公开分享**：直接走 `references/privacy-rules.md`。个人资料**只从 `data/layers/public.md` 取**；绝不读 `portrait.md`、原话、承诺或私有脱敏清单，也不触发初始化。公开层缺失或不够时，请用户当次提供可公开文字。
- **本机回顾 / 查旧话 / 记账 / 写报告**：按下表只加载本次需要的协议，不额外查无关文件。
- **普通任务**：「我要做一个设置页」「这个 bug 修完了」不是言镜任务。直接做原任务，不读写任何言镜数据，不提醒更新报告。

## 用户说什么 → 读哪份协议

| 用户说 | 你做什么 | 协议 |
|---|---|---|
| "帮我初始化言镜" | 提取存档、整理线索 → Stage 1 建证据底稿并严格核真 → Stage 2 分两批写报告与沉浸页剧本 `eyes_script.json` → Stage 3 逐项审稿 → `render.py all` + `self_check.py --strict` → 念要点给用户纠错 | `references/init-protocol.md` |
| "更新数据 / 更新我的报告 / 情况过期了" | 按 `ingest-protocol.md` 更新聊天记录和关键线索，再按三步写作流程增量更新报告、沉浸页剧本并复核旧账，最后渲染 + 严格自检 | `references/ingest-protocol.md` → `references/distill-report-protocol.md` |
| 单独重写某一节或沉浸页剧本 | 先核对 `evidence_brief.md`，按提示词总表对应节执行，改完重跑 `render.py all` + `self_check.py --strict` | `references/distill-prompts.md` |
| "看看报告页面" | 跑 `python scripts/render.py all`，默认生成三张本地网页（没有聊天记录时不生成 `ai-eyes.html`）：`products/html/desk.html`（克莱因双色行动复盘主页面，只重做它可跑 `python scripts/render.py desk`）、`products/html/index.html`（完整文字版）、`products/html/ai-eyes.html`（AI 眼里的你沉浸页）；告诉用户路径、双击可看，缺源文件的节显示诚实空态 | `references/distill-report-protocol.md` |
| "打开页面看看最近做了什么 / 想直接改计划" | 跑 `python scripts/wm.py open [--port 0] [--no-browser]` 打开本地零外联实时复盘页面，仅监听 `127.0.0.1`；可在页面里直接去掉准备只看结果、挑两件事对比、管理当前计划、想开新坑先查旧账、管理先放一放清单、在「镜中来信」里读本期来信 `profile/note.md` 和待看判断、划掉说错的话和补记线下事实、搜索全部聊天原话，并可一键导出离线单页 HTML | `wm.py open` 与 `references/writeback-protocol.md` |
| "我之前说过什么 / 上次怎么想 / 哪些没下文 / 前后说法变了吗" | 先在 `data/corpus_dedup.jsonl` 和 `data/sessions.jsonl` 里多同义词字面检索；搜不到再用 `vecsearch.py status/query` 按意思搜（没建索引先问）。结论先行，原话必带日期与工具；前后对比只并排摆，不判对错 | `references/query-protocol.md` |
| “深度复盘我的学习计划 / 帮我照一照这项取舍” | 只在明确点名时，核对两段时间的过程和反例，单独用纯文本谈选择的代价 | `references/review-session-protocol.md` |
| “把这几件事归到 X 主题 / 这条别归进 Y / 暂不归类” | 用 `wm.py theme` 管理成长主题、跨目录归类或纠错 | `references/writeback-protocol.md` |
| “言镜，帮我照照最近的状态和选择代价 / 写封镜中来信 / 回头验一下上次定下的账” | 只在明确点名时单独用「镜中来信」跨周期回头验账，纯文本回复，不写入常规报告与网页 | `references/mirror-letter-protocol.md` |
| “我想新开 X，帮我照一下 / 帮我看看现在适不适合开这个新方向” | 只在明确点名时只读查底并直问三件事，给出先封存或立方向验真卡的建议，纯文本回复，确认后才写入 | `references/new-idea-gate-protocol.md` |
| “帮我算算最近是真交卷多还是瞎折腾多 / 把 X 封存到考后 / 给 Y 立一张方向验真卡” | 对外交卷与对内折腾比例用只读 `wm.py audit`；封存停工单走 `wm.py freeze`，方向验真卡走 `wm.py bet`，用户确认后才写入 | `wm.py audit / freeze / bet` 与 `references/writeback-protocol.md` |
| "帮我记住我要做 X / 标成完成 / 不做了 / 更正数字" | 承诺走 `wm.py promise add/done/drop/revise`，确认事实走 `wm.py wb add`。不手写 jsonl，拿不准先问 | `references/writeback-protocol.md` |
| "把我的情况告诉别的 AI / 出一页能贴走的" | 只读 `data/layers/public.md`，绝不碰私档；通读去隐私并列出清单给用户确认后再发 | `references/privacy-rules.md` |

六节互不重叠的分工：**01 你是谁**（人：脾气、红线与合作方式）/ **02 那几条线**（事：4–6 条核心主线起拐停与当前问题）/ **03 说话算数**（诺：亲口说要做的承诺账本）/ **04 你没看见的**（镜：有跨时间原话撑着的事实反差、注意力落差与重复模式）/ **05 AI 眼里的你**（棱镜：各工具独立称呼卡 + 换工具反差 + AI 观察与看错纠错铁证）/ **06 这几个月**（变：最近对账 + 时间阶段回放与跨月对照）+ **沉浸故事页**（`eyes_script.json` 驱动定制 AI 群聊、聊天窗精选气泡、分区起雾镜与线索墙）。

## 数据在哪

- **全局层**：`WORD_MIRROR_HOME` → `~/.wordmirror/bind.json` → `~/.wordmirror/`（详见 `references/data-locations.md`）。数据在 `data/`，渲染网页在 `products/html/`。
- **项目层**（当前项目承诺）：`<当前目录>/.wordmirror/promises.jsonl`（提醒用户在项目 `.gitignore` 加 `.wordmirror/`）。
- 只写数据目录与项目层 `.wordmirror/`；skill 包内绝不写入任何个人数据。

## 硬规则

1. **原话零编造**：引用原话必须从实际搜出的语料复制，附精确 `YYYY-MM-DD` 日期；涉及具体项目/人名/公司时先用 `python scripts/wm.py ctx <sid> <日期>` 核对上下文。写完报告必须过 `python scripts/self_check.py --strict`。
2. **本机保存，言镜不做云端托管**：云端 Agent 推理会接收授权范围内提供的语料，脚本不另传，HTML 零外联。只有本机离线模型全程离线才能保证数据不出本机。对外内容先脱敏、列清单，等用户确认（`references/privacy-rules.md`）。
3. **账本走命令**：承诺、事实与决定、主题归类、反差账状态、封存停工单、方向验真卡分别走 `wm.py promise / wb / theme / insight / freeze / bet`，不手写 JSONL；本地页面 `wm.py open` 里的改动也写入同一批记录。
4. **冷事实与独立导师分开**：报告和查旧账只摆事实，不评判，分清「对话有记录 / 用户补充确认 / 目前不知道」。仅点名复盘或审视取舍时，核实过程、独立审查反例后才评选择代价。始终不评人、不猜动机、不诊断情绪。
5. **说人话、禁凑数**：全页统一用第二人称「你」；禁用内部术语和翻译腔；一句总结如果换个程序员名字也成立，就是废话，审稿阶段必须删掉或重写。
6. **三阶段不跳步**：生成或更新报告时，必须走完 Stage 1（建 `evidence_brief.md` 并过 `check_quotes.py --strict`）→ Stage 2（分批精写报告与沉浸页剧本）→ Stage 3（逐项审稿、生成网页并过 `self_check.py --strict`），再把自检实情告诉用户。
