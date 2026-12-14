# Blue SkillHub

[![Eval Checks](https://github.com/betterblueblue/blue-skillhub/actions/workflows/eval-checks.yml/badge.svg)](https://github.com/betterblueblue/blue-skillhub/actions/workflows/eval-checks.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)

面向「强模型当大脑 + 性价比模型当施工队」的轻量 AI 编码工作流：强模型负责想清楚、拆任务和验收，性价比模型负责并行写代码；只有一个模型时会自动切回按顺序做。

![Blue SkillHub V2 多代理协作与机械校验全景](docs/assets/v2-workflow-overview.png)

## 先搞懂两个角色：大脑 Agent 和施工 Agent

这不是要你额外装什么神秘软件，而是把平时让同一个 AI 又想、又写、又自己验收的活，拆成两个角色分工做。

| 角色 | 具体是谁 | 管什么 | 不管什么 |
| --- | --- | --- | --- |
| **大脑 Agent（主代理）** | 直接和你对话、帮你拿主意和把关的 AI，一般用推理最强的模型，比如 Gemini 4 Neon / Claude Opus | 理需求、定技术与界面规范、分批派活、看真实 `git diff`、合并代码、亲手跑全量验收 | 不大包大揽写大段业务代码，不轻信口头“已通过” |
| **施工 Agent（执行子代理）** | 在后台领任务书干活的 AI：走 `Pi` 通道的高端主力与红队（如 `GPT-6.3 Astra`），以及走 Claude Code / Codex 通道的常规高性价比施工队（如 `DeepSeek V4.1 Flash`、`HY4 Flash`） | 按任务书和独占目录写代码、写单测、写文档、跑局部自检 | 不越界改别人目录，不私自加砍掉的功能，不能自己宣布验收通过 |

这样分工，贵模型的额度就能花在理需求、定设计和验收上；互不冲突的模块可以同时开工；每个施工 Agent 只拿自己的任务书和文件清单，不容易改串。写完后由大脑 Agent 看真实改动、亲手跑构建和测试，不听口头汇报。如果你手头只有一个模型或客户端，系统会自动切回同一个 AI 按批顺序执行，拍板确认和真跑验收一步都不会少。

## 不同工具怎么玩这套协作（优先推荐作者自用方案）

**优先推荐搭配（作者日常自用）：**

- **编排工具**：`T3 Code`
- **大脑（主代理）**：`Antigravity`（反重力），主力模型用 `Gemini 4 Neon`——负责理清需求、定架构、拆任务、写任务书以及最后亲手把关验收，少自己翻大仓库、少做多轮体力活，把强脑额度花在关键决策上。
- **高端主力与红队（执行子代理）**：通过 `T3 Code` 走 `Pi` 通道派给 `GPT-6.3 Astra`（日常 `medium` 思考档，攻坚或红队深审开 `high` 档）——负责高难编程、核心重构、精细视觉和前端、原生多模态理解，以及独立红队评审和代码审计。
- **日常跑腿与常规编码（执行子代理）**：通过 `T3 Code` 派给 `Claude Code`（`Codex` 作备选），搭配 `DeepSeek V4.1 Flash`、`HY4 Flash` 等高性价比模型——负责仓库摸底、常规业务代码、单测、文档整理与 Git 提交。

这套搭配的详细写法可以参考 [Antigravity + T3 Code 适配示例](docs/adapters/antigravity-t3.md)。如果你没有用 `T3 Code`，下面列了其他常见工具的区别和玩法：

| 你手头的工具 | 协作方式与区别 |
| --- | --- |
| **T3 Code（优先推荐）** | **最灵活**：主代理（如 Antigravity + Gemini 4 Neon）和子代理自由混搭，施工通道可选 `Pi` / `Claude Code` / `Codex`，每次派活按任务难易挑子代理的 Agent、模型（高端用 `GPT-6.3 Astra`，日常用 `DeepSeek V4.1 Flash` / `HY4 Flash`）和思考强度。 |
| **Claude Code** | **原生自带子代理**：用内置 `Agent` 工具派活，一般按子代理配置选用对应模型（例如主会话用 Opus，子代理配 Sonnet 或 Haiku），在同一套 Claude 体系里完成分工。 |
| **Codex** | **原生支持子代理，模型相对固定**：支持拆任务给子代理并行施工，但子代理通常只配置一种模型，没法像 T3 Code 那样按任务随意跨模型混搭。 |
| **单模型编辑器 / 其他客户端** | **自动切回单模型按顺序做**：不支持派子代理也没关系，由同一个模型按计划分批顺序执行；拍板确认、看 UI 样张、高危拦截和真跑真验这些保护一条都不会少。 |

不管你用哪一种，装的都是同一套技能。用下面的装配提示词时，AI 会先探测你电脑上的客户端和目录，看不到的模型会顺手问你，确认后再装技能并生成对应规则；碰到软件设置项或写入限制，会直接给出可复制的命令和规则正文。

## 这套工作流解决什么问题

**大小项目分层，不写多余的文书。** 中小项目只要一份 `SPEC.md` 就能开工。复杂的大项目才按需补一份 7 节 `DESIGN.md`，把模块划分、数据库表、状态流转、数据权限、接口约定、并发处理和操作日志提前说清楚。

**界面和交互有规矩可循。** 有界面的项目用 `/ui-design`。没有设计稿也能先出一份浏览器里可点开的单页 HTML 样张，你挑好方向后再把配色、字号、页面状态写进公共组件，后面的页面照着用。

![活动优惠券管理后台：裸跑自由发挥 vs 走完 /spec-brief + /ui-design 对比](docs/assets/v2-ui-before-after.png)

**并行写代码靠脚本拦，不靠自觉。** 派活前会检查两个子代理有没有改同一个文件或文件夹，也会检查说好不做的功能有没有混进计划。改老系统碰到改表、改权限、删接口时，先填一页说明让你拍板。

**独立真实验收，不听口头汇报。** 交付前用 `/verify-adversarial`。它会亲手跑测试，检查越权、并发、页面和真实数据库；没有自动化工具时，就给人机点检清单，不拿「单测全绿」冒充界面通过。修完后针对缺陷亲自复跑，复验没输出就不算修好。

![Blue SkillHub V2 三幕实测演示：防撞车防跑偏、Hook 拦截高危更新、10 并发抢券复验](docs/assets/v2-guard-demo.gif)

以上三张演示图均由仓库内 [docs/assets/](docs/assets/) 的 HTML 源码确定性渲染生成，随时可改字重截。

## 快速开始

### 方式一：让你的 AI 引导装配（最推荐，零基础也能配好）

复制 [prompt/setup-blue-skillhub.md](prompt/setup-blue-skillhub.md) 里的提示词，发给你手头最强的 Agent。它会先只读探测环境，把完整变更草稿摆出来等你确认，确认后才安装技能，把「大脑规则」追加到你原有的配置里，最后自动检查装没装全。只有一个模型时会自动改成顺序执行。

### 方式二：Claude Code 插件安装

```bash
claude plugin marketplace add betterblueblue/blue-skillhub
claude plugin install blue-skillhub@blue-skillhub
```

### 方式三：手动复制安装（Codex / Antigravity / Cursor 等客户端）

<details><summary>展开手动复制命令（Windows PowerShell / macOS & Linux）</summary>

Windows PowerShell：

```powershell
$skillDir = "$HOME/.claude/skills"  # Codex 改成 "$HOME/.codex/skills"；其他客户端替换成各自技能目录，或直接用方式一自动探测
New-Item -ItemType Directory -Force $skillDir | Out-Null
foreach ($name in @('ask-blue','spec-brief','ui-design','wave-dispatch','verify-adversarial','impact-guard','evolve-skills','prompt-refiner','wish-100x')) {
  Remove-Item -Recurse -Force "$skillDir/$name" -ErrorAction SilentlyContinue
  Copy-Item -Recurse -Force "skills/$name" "$skillDir/$name"
}
```

macOS / Linux：

```bash
skill_dir="$HOME/.claude/skills"  # Codex 改成 "$HOME/.codex/skills"；其他客户端替换成各自技能目录，或直接用方式一自动探测
mkdir -p "$skill_dir"
for name in ask-blue spec-brief ui-design wave-dispatch verify-adversarial impact-guard evolve-skills prompt-refiner wish-100x; do
  rm -rf "$skill_dir/$name"
  cp -R "skills/$name" "$skill_dir/$name"
done
```

复制前会先删掉同名旧目录，方便以后拉新代码直接重跑升级，不会出现套娃嵌套。每个技能目录都自带规则和脚本，不再依赖额外的共享辅助目录；用 Magpie、`npx skills`、Claude 插件或单独拷走某个技能都能直接用。

安装完记得做一件事：把 [shared/brain-rules.md](shared/brain-rules.md)（或已安装的 `ask-blue/references/brain-rules.md`）按你本机的模型名填好，增量追加到主代理的全局规则文件（`CLAUDE.md` / `AGENTS.md` / `GEMINI.md`）里，不覆盖原有习惯；不配这一步，主代理平时容易偷懒不分批、不亲手复跑验证。

</details>

## 怎么用

常见的一共有 4 条路线（老项目普通小改直接干，不用套流程）：

```text
1. 从零做新项目：
   /spec-brief（对齐目标，大项目可选技术设计）→ [有界面可选 /ui-design 看样张] → /wave-dispatch（分批派活 + 防撞车检查）→ /verify-adversarial（真跑真验）

2. 老项目高危改动（改表、改权限、删对外接口、不可逆操作）：
   /impact-guard（查清影响 + 一页变更单拍板）→ 按清单修改 → 定向实测验证

3. 已有页面改版 / 单独定视觉与交互风格：
   /ui-design（没设计稿先出 HTML 样张挑方向 + 定规范）→ 按规范改页面 → /verify-adversarial（电脑和手机实测）

4. 代码已经写完，上线前独立验收：
   直接 /verify-adversarial（不依赖前面任何文档，真跑构建、越权、并发、页面和数据库）
```

装配和选技能可以看快速开始；不知道从哪进就用 `/ask-blue`。老项目普通小改直接做，按现有命令验证即可。

## 核心技能与配套资产

七个核心技能（6 个日常开发技能 + 1 个按需手动用的自进化复盘技能），装好后用 `/技能名` 调用。上面四条路线里的技能各管一段：

| 技能 | 作用 | 配套文件 |
| --- | --- | --- |
| [ask-blue](skills/ask-blue/SKILL.md) | 按处境指路，不知道用哪个技能时从它开始 | — |
| [spec-brief](skills/spec-brief/SKILL.md) | 开工前对齐目标、范围和验收路径，写 `SPEC.md` | [SPEC.md](skills/spec-brief/templates/SPEC.md)、大项目可选 [DESIGN.md](skills/spec-brief/templates/DESIGN.md) |
| [ui-design](skills/ui-design/SKILL.md) | 定视觉和交互规范，没稿子先出样张挑方向 | [UI-DESIGN.md](skills/ui-design/templates/UI-DESIGN.md)、可双击试玩的 [ui-preview.html](skills/ui-design/templates/ui-preview.html) |
| [wave-dispatch](skills/wave-dispatch/SKILL.md) | 按依赖分批，派给子代理并行施工 | [WAVES.md](skills/wave-dispatch/templates/WAVES.md)、[TASK-BRIEF.md](skills/wave-dispatch/templates/TASK-BRIEF.md) |
| [verify-adversarial](skills/verify-adversarial/SKILL.md) | 独立跑构建、权限、并发、界面和真实数据库核查 | [VERIFY.md](skills/verify-adversarial/templates/VERIFY.md) |
| [impact-guard](skills/impact-guard/SKILL.md) | 老系统高危变更先出一页变更单拍板 | [CHANGE-BRIEF.md](skills/impact-guard/templates/CHANGE-BRIEF.md)、[high-risk-guard.py](skills/impact-guard/hooks/high-risk-guard.py) |
| [evolve-skills](skills/evolve-skills/SKILL.md) | 按需手动用：攒够 3～5 条踩坑记录后出修改单升级脚本或技能，平时不打扰 | [EVOLVE-PLAN.md](skills/evolve-skills/templates/EVOLVE-PLAN.md)、[log_lesson.py](skills/evolve-skills/scripts/log_lesson.py) |

每个技能目录内已自带自己需要的 `references/` 和 `scripts/`（100% 自包含），拿走单个技能就能直接用。仓库顶层 [shared/](shared/) 保留跨技能共用文件的唯一维护源头，改完跑 `python scripts/sync_shared_assets.py` 一键同步，并由 `scripts/check_v2_meta.py` 自动核对一致性和篇幅上限。

这些规则和脚本是整套工作流起约束作用的地方：

- [brain-rules.md](shared/brain-rules.md)：大脑规则模板，写清谁拍板、谁施工、什么时候必须亲手复验；已装好的技能里对应 `ask-blue/references/brain-rules.md`。
- [worker-rules.md](shared/worker-rules.md)：子代理的施工铁律，派任务书时要整段贴进去，不能只写一句「请遵守规则」；已装好的技能里对应 `wave-dispatch/references/worker-rules.md`。
- [rules.md](shared/rules.md)：所有技能共用的底线，开工前先读一遍。
- 校验脚本按用途放在各技能的 `scripts/` 里：`wave-dispatch/scripts/check_wave_isolation.py` 检查子代理有没有改同一文件，`wave-dispatch/scripts/check_scope_drift.py` 检查说好不做的功能有没有混进计划，`verify-adversarial/scripts/check_terms.py` 检查界面有没有露出内部叫法，`ui-design/scripts/check_ui_tokens.py` 检查前端业务页面有没有散落硬编码彩色色值或默认紫蓝渐变，`evolve-skills/scripts/log_lesson.py` 把实战返工或误拦记进本机错题本供 `/evolve-skills` 复盘使用。仓库开发用的 `scripts/check_v2_meta.py` 检查技能文件有没有缺漏或违禁词，也卡死核心技能和共享规则的篇幅上限防止越改越胖。校验不通过就别派工、别交付。

另外还有几个能单独用的工具和提示词：[prompt-refiner](skills/prompt-refiner/)（随默认安装一并带上）帮你把零散的需求整理成能直接发给别的 Agent 的指令；[wish-100x](skills/wish-100x/)（同样随默认安装带上）专门帮说不清“到底优化哪一点 100 倍”的用户从代码或痛点里挖出高杠杆切入点并生成带实测对账标准的改造指令；[wordmirror](skills/wordmirror/)、[whydump](skills/whydump/) 是单场景工具（不包含在默认插件安装和上面的复制命令里，需要用时按各自目录单独复制安装）；[prompt/](prompt/) 里是即贴即用的单场景提示词和引导装配提示词。

## 装上以后，AI 会替你守住这 5 条底线

这些规矩已经写进技能里，不用你背，你只需要在 AI 问你拍板和给草稿时把关：

- **不拿代码里能查到的事烦你**：AI 先自己翻代码找答案，只把代码里找不到结论的业务取舍摆出来给你选。
- **不零散追问、不替你擅自拍板**：先给你看完整草稿让你一次确认，你说「都行」「你看着办」不算过关，必须明确同意才动手。
- **并行写码不互相踩脚**：同一批同时干活的子代理不会碰同一个文件或文件夹；大家都要改的公共文件（入口文件、数据库表定义、总路由表、公共配置），等这一批干完后统一修改，避免互相覆盖。
- **不轻信子代理口头报喜**：子代理说「改好了、通过了」只当线索，主代理大脑必须亲手把关键命令再跑一遍。
- **达标就停，不乱加戏**：达到验收标准就收手，不自作主张追加你没要的功能。

## 和 Antigravity Orchestrator、MiniMax Code Bunny 有什么不同？

拿「做一个领券功能」来说，三者都能分工，区别在于谁来派活、谁来把关。

| 方案 | 怎么分工 | 靠什么把关 | 适合谁 |
| --- | --- | --- | --- |
| [Google Antigravity Orchestrator](https://antigravity.google/docs/models.md) | 同一会话里，规划和执行两个模型自动接力 | 验证连续失败 2 次，自动交回规划模型重做计划 | 想在 Antigravity 里做完一件事，不想手动切模型 |
| [MiniMax Code Bunny](https://github.com/MiniMax-AI/minimax-code) | 开源 AI 总管把事项和具体任务分开管，异步调度多条工作线 | 用 SQLite 记状态，交付物和过程证据分开存。大脑查资料最多 2 轮，验收最多 3 轮 | 同时跟进多件事，需要随时查进度 |
| **Blue SkillHub** | 在 Claude Code、Codex、Antigravity、T3 Code 等客户端按需加载技能 | Python 脚本检查并行任务有没有抢同一文件、计划有没有超出范围，Hook 在高危写入前拦截 | 想沿用手头的工具，换客户端也能用同一套规则 |

### 哪些做法我们也用上了？

**派活时，讲清楚要做成什么。**
任务书只写目标、接口约定、独占的文件范围、不能动的地方和自检命令。
比如约好「同一个人只能领一次」，不用替施工 Agent 写死每一步怎么实现。

**同一个错别反复试。**
同一缺陷因为同一原因连败 2 次，施工 Agent 马上停手，把报错交回大脑重新判断。
不能硬改第 3 次，也不能擅自重写底层。同一缺陷最多返工 2 轮。

**等超时了，先查原任务。**
遇到 429 限流可以静默重试 1 次。等不到回复却不代表对方停工了，
直接重派可能让两个 Agent 同时写一个文件。先查原任务状态，不能直接重派或擅自换模型。

**交活时，分两栏说清楚。** 以「并发领券不能重复领」为例：

| 交付物 | 验收证据 |
| --- | --- |
| 领券接口和并发测试 | 用同一账号同时发 10 次请求，贴出实跑命令、成功次数和数据库里的领券记录数 |

只看测试文件在不在，或只测旁边的查券接口，都不能证明并发领券没问题。
没实测的项要明确列出来，不能当成低风险放行。

**大脑也别一直自己查。**
在 Blue SkillHub 里，摸底 2 轮、验收 3 轮只是提醒。
超过了优先派人补证据，关键检查仍要大脑亲自跑。

### 哪些做法没照搬？

- **不让几千行提示词常驻。** 能用脚本直接检查的就先写脚本，`check_v2_meta.py` 负责限制规则和技能的篇幅。
- **不另开一份约定文件。** 你确认改需求后，直接改 `SPEC.md` 原条目，免得 `check_scope_drift.py` 还按旧范围检查。
- **不再造一套调度器。** 派活和隔离工作目录，直接用客户端已有的子代理和 Git 工作树。

### 近期更新

- README、本机适配文档和配置示例已同步最新的三层分工：Antigravity 当大脑，`Pi` 通道的 `GPT-6.3 Astra` 当高端主力与红队，`Claude Code` 通道的 Flash 模型当日常跑腿。
- `check_wave_isolation.py` 整理路径时不再误删 `.env`、`.github/…` 开头的点。
  也补了冲突测试，确保同一路径换个写法仍能查出撞车。
- 第 0 批并行任务先不动共享表结构。等这批做完，再由一个集成任务按顺序建好核心表，回归测试通过后才开下一批并行任务。
- 共享模板、一键装配提示词和适配示例已同步更新，写清连败停手、两栏回报、不能拿别的检查顶替验收、超时不能直接重派。
  一键装配也补上了 `~/.agents/skills` 目录探测。这批更新通过了全部 425 项自动化测试。

## 适配、样板与归档

- 客户端适配：[Claude Code 适配指南](docs/adapters/claude-code.md)、[Antigravity + T3 Code 适配示例](docs/adapters/antigravity-t3.md)。
- 实战样板：[完整填写示范](examples/mini-coupon/)（以“活动领券与使用”小功能为例，展示填好的 SPEC.md、WAVES.md、VERIFY.md 到底有多轻）；[大脑规则配置示例](examples/brain-config-sample.md)（已去掉私人信息）告诉你规则文件可以长什么样。
- V1 历史归档：[archive/v1/](archive/v1/) 收着最早的单模型全流程版和当年的评测，详见 [archive/v1/README.md](archive/v1/README.md)。

## 自己修改本仓库后的自检命令

只直接安装使用的话不用管这一节。如果你自己改了这个仓库里的技能、规则或检查脚本，提交前跑这四条命令确认没改坏（和仓库 CI 一致）：

```bash
python scripts/sync_shared_assets.py --check
python scripts/check_v2_meta.py
python -m pytest -q tests
python -m pytest -q skills/wordmirror/tests
```
