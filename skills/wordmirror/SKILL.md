---
name: wordmirror
description: 用户明确要初始化或更新个人回望报告与沉浸页、翻查自己以前说过的原话或观点变化、显式记录或更新承诺/确认过的事实、或生成可对外分享的公开随身说明书时使用。普通开发任务、闲聊和进度说明不触发。
allowed-tools: Read, Grep, Glob, Bash, Edit, Write
---

# 言镜 · wordmirror

> 本文里“你”指 Agent，“用户”指说话的人。所有面向用户生成的页面与报告正文，统一用第二人称「你」称呼用户。

把用户散落在多个 AI 工具里的历史原话收回本机，专注做好三件事：**做出有深度的个人回望报告与沉浸故事页**、**随口翻出带日期的原话出处**、**按需导出脱敏的公开随身说明书**。

**核心分工：判断与写作归你，脚本只做矿脉管道与排版。** 脚本负责提取存档、去重、会话聚合、计算个人表达指纹与高信噪比矿脉总览、渲染 HTML 与严格校验引文。报告与沉浸页剧本里的每一个判断都必须经过**三阶段蒸馏（「Stage 1 证据底稿核真 → Stage 2 分批精写 → Stage 3 五刀毒舌审稿」）**，绝不允许一遍草率填表，也绝不拿正则候选凑数。

> **脚本路径**：本技能目录是 `${CLAUDE_SKILL_DIR}`。下文命令里的 `scripts/…` 和引用的 `references/…` 都相对这个目录，不是当前项目目录；`data/…` 在数据目录里（定位见 `references/data-locations.md`）。若客户端未替换变量，用本 `SKILL.md` 所在目录的绝对路径。

## 任务分流（先选任务，再读文件）

- **公开分享**：直接走 `references/privacy-rules.md`。个人资料**只从 `data/layers/public.md` 取**；绝不读 `portrait.md`、原话、承诺或私有脱敏清单，也不触发初始化。公开层缺失或不够时，请用户当次提供可公开文字。
- **本机回顾 / 查旧话 / 记账 / 写报告**：按下表只加载本次需要的协议，不额外查无关文件。
- **普通任务**：「我要做一个设置页」「这个 bug 修完了」不是言镜任务。直接做原任务，不读写任何言镜数据，不提醒更新报告。

## 用户说什么 → 读哪份协议

| 用户说 | 你做什么 | 协议 |
|---|---|---|
| "帮我初始化言镜" | 跑提取与矿脉管道 → Stage 1 建证据底稿并严格核真 → Stage 2 分两批写报告与沉浸页剧本 `eyes_script.json` → Stage 3 毒舌审稿 → `render.py all` + `self_check.py --strict` → 念要点给用户纠错 | `references/init-protocol.md` |
| "更新数据 / 更新我的报告 / 情况过期了" | 按 `ingest-protocol.md` 刷新语料与矿脉，再按三阶段蒸馏协议增量更新报告、沉浸页剧本并复核旧账，最后渲染 + 严格自检 | `references/ingest-protocol.md` → `references/distill-report-protocol.md` |
| 单独重写某一节或沉浸页剧本 | 先核对 `evidence_brief.md`，按提示词总表对应节执行，改完重跑 `render.py all` + `self_check.py --strict` | `references/distill-prompts.md` |
| "看看报告页面" | 跑 `python scripts/render.py all`，告诉用户 `index.html` 与 `ai-eyes.html` 路径、双击可看；缺源文件的节显示诚实空态 | `references/distill-report-protocol.md` |
| "我之前说过什么 / 上次怎么想 / 哪些没下文 / 前后说法变了吗" | 先在 `data/corpus_dedup.jsonl` 和 `data/sessions.jsonl` 里多同义词字面检索；搜不到再用 `vecsearch.py status/query` 按意思搜（没建索引先问）。结论先行，原话必带日期与工具；前后对比只并排摆，不判对错 | `references/query-protocol.md` |
| "帮我记住我要做 X / 标成完成 / 不做了 / 更正数字" | 承诺走 `wm.py promise add/done/drop/revise`，确认事实走 `wm.py wb add`。不手写 jsonl，拿不准先问 | `references/writeback-protocol.md` |
| "把我的情况告诉别的 AI / 出一页能贴走的" | 只读 `data/layers/public.md`，绝不碰私档；通读去隐私并列出清单给用户确认后再发 | `references/privacy-rules.md` |

六节互不重叠的分工：**01 你是谁**（人：脾气、红线与合作方式）/ **02 那几条线**（事：4–6 条核心主线起拐停与当前问题）/ **03 说话算数**（诺：亲口说要做的承诺账本）/ **04 你没看见的**（镜：有跨时间原话撑着的事实反差、注意力落差与重复模式）/ **05 AI 眼里的你**（棱镜：各工具独立称呼卡 + 换工具反差 + AI 观察与看错纠错铁证）/ **06 这几个月**（变：最近对账 + 时间阶段回放与跨月对照）+ **沉浸故事页**（`eyes_script.json` 驱动定制 AI 群聊、聊天窗精选气泡、分区起雾镜与线索墙）。

## 数据在哪

- **全局层**：`WORD_MIRROR_HOME` → `~/.wordmirror/bind.json` → `~/.wordmirror/`（详见 `references/data-locations.md`）。数据在 `data/`，渲染网页在 `products/html/`。
- **项目层**（当前项目承诺）：`<当前目录>/.wordmirror/promises.jsonl`（提醒用户在项目 `.gitignore` 加 `.wordmirror/`）。
- 只写数据目录与项目层 `.wordmirror/`；skill 包内绝不写入任何个人数据。

## 硬规则

1. **原话零编造**：引用原话必须从实际搜出的语料复制，附精确 `YYYY-MM-DD` 日期；涉及具体项目/人名/公司时先用 `python scripts/wm.py ctx <sid> <日期>` 核对上下文。写完必须过 `python scripts/self_check.py --strict`。
2. **数据不出本机**：用户原话与私档不进任何外部请求，除非用户当次明确确认对外内容（`references/privacy-rules.md`）。
3. **账本走命令**：承诺与事实写回只走 `wm.py promise / wb`，不手写 jsonl。
4. **不贴标签、不诊断、不评判**：不贴性格标签，不推断动机，不诊断情绪；发现反差与模式时摆事实 + 日期原话，问句收尾把结论权交还用户。
5. **说人话、禁凑数**：全页统一用第二人称「你」；禁用内部术语和翻译腔；一句总结如果换个程序员名字也成立，就是废话，审稿阶段必须删掉或重写。
6. **三阶段不跳步**：生成或更新报告时，必须走完 Stage 1（建 `evidence_brief.md` 并过 `check_quotes.py --strict`）→ Stage 2（分批精写报告与沉浸页剧本）→ Stage 3（五刀毒舌审稿、渲染并过 `self_check.py --strict`），再把自检实情告诉用户。
