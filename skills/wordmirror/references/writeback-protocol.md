# 检索、记录与写回协议（2.0 · 命令总表）

> 本文件汇总两件事：**日常翻查原话**（`wm.py ctx` / `wm.py vec` / 字面检索）与**全部本地记录的命令入口**（`wm.py` 所有真实子命令、参数、边界）。
> 触发场景：用户明确询问自己说过的话；明确要求记住要做的事、更新承诺状态、记下或更正事实/决定、更新反差账、管理成长主题、确认暂缓或立下/结算方向；或要求纠正来龙去脉、处理搁置想法、管理 AI 记忆卡、收藏阶段来信、手动同步、打开本机页面。
> 边界：普通开发中随口说"我要改个接口""这功能做完了"**不是记账请求**，不触发本协议。**所有 JSONL 账本一律走命令，禁止手写或手改 JSONL**；命令自动校验 JSON 完整性并拦截坏行。`data/report_evidence.json` 按 `references/distill-report-protocol.md` 写入并由 `check_quotes.py` 核验。

## `wm.py` 2.0 子命令总览

| 子命令 | 用途 |
|---|---|
| `ctx` | 核对某条原话或某场会话的前后文（支持 `msg_id` 别名） |
| `vec` | 本机按意思搜：`build [--update]` / `query` / `status` |
| `theme` | 成长主题定义、跨目录归类、排除、暂不归类、查阅、对照 |
| `promise` | 承诺账本（两层）：查看、新增、完成、放弃、修正来源 |
| `wb` | 显式事实 / 决定 / 数字更正记录 |
| `insight` | 跨期反差账状态更新 |
| `review` | 回头查账包：`review pack` |
| `audit` | 对外交卷 vs 对内准备线索、主题命中、到期事项（只读） |
| `freeze` | 封存停工单 / 暂缓清单 |
| `bet` | 方向验真卡 / 当前计划 |
| `gate` | 新想法评估前的只读查底（只读） |
| `sync` | 手动同步来龙去脉：`sync [--full]` |
| `story` | 来龙去脉事项的查看与永久纠错（含撤销） |
| `shelved` | 搁置想法：查看、放下、转入当前计划 |
| `memory` | 分场景 AI 记忆卡：查看、新增、勾选、修改、划掉/恢复、导出 |
| `letter` | 阶段来信私人信箱：查看、收藏、移出、恢复、记下反驳 |
| `open` | 打开仅本机 `127.0.0.1` 的「行动 ⇄ 复盘」实时页面 |
| 辅助 | `bind` 绑定数据根、`progress` 初始化/更新断点、`corr` 纠正记录 |

---

## 一、查你说过的话（日常检索）

> 硬规则：**每一句"你说过 X"必须带精确日期与出处**；原话只从实际检索结果复制，绝不凭印象默写；查不到就直说查不到。

### 数据在哪

按 `references/data-locations.md` 定位数据目录，主力检索文件：

| 想查什么 | 文件 / 命令 | 说明 |
|---|---|---|
| 你说过的原话（主力） | `data/corpus_dedup.jsonl`（2.0 提取同时写 `data/user_messages.jsonl`） | `{agent, date, proj, sid, msg, msg_id, seq}` |
| 按会话看前因后果 | `data/sessions.jsonl` | 会话起止日期、实质摘要、AI 收尾结论 |
| 确认过的事实/更正 | `data/user_writebacks.jsonl` | 显式写回记录（已被 `supersedes` 顶替的旧条不生效） |
| 某句话的完整上下文 | `python scripts/wm.py ctx <msg_id 或 sid> [YYYY-MM-DD] [--agent 工具] [--around 15 | --all]` | 默认展示目标前后各 15 轮；`--all` 展开整场会话；支持 `msg_id` 别名与指纹解析；旧记录缺顺序号会提示"无法确认实际对应关系"，不把并列两句硬配成一问一答 |
| AI 当时回复了什么 | `data/ai_messages.jsonl` | 按 `sid` 关联查 |
| 个人高频表达指纹 | `data/stats_fingerprint.json` | 真实动态挖掘的口头禅与跨天分布 |

翻旧话时，在对话里让 AI 查全库。知道消息或会话编号和日期时，可以直接用 `wm.py ctx` 核对前后文。

### 分层检索（从快到深）

1. **第一步：多同义词字面检索**
   - 用户记不清当时原词是常态——同时搜口语变体与近义词（例：问"我放弃那事了吗" → 搜 `放弃 / 不做了 / 算了 / 砍掉 / 暂停`）。
   - 需要限定月份或项目时，结合 `"date": "YYYY-MM"` 或 `proj` 过滤。
   - 查证时跳过被 `supersedes` 顶替的写回、`dismissed` 的反差账和明显非用户本人发言（多代理自动派单、系统转派、子代理回传通知、系统提示、工具回执）。
2. **第二步：核对上下文**
   - 命中的原话涉及具体公司、项目、人名或含糊代词（"这个""那个"）时，先跑 `python scripts/wm.py ctx <msg_id 或 sid> <日期>` 看清前因后果再引用；旧编号找不到时 `ctx` 会自动按 `data/msg_id_aliases.json` 解析到主编号。
3. **第三步（字面搜不到时）：本机按意思搜**
   ```bash
   python scripts/wm.py vec status
   python scripts/wm.py vec build            # 首次建索引（本机嵌入模型，约 117MB，只下载模型不上传语料）
   python scripts/wm.py vec query "用户的问题"
   python scripts/wm.py vec build --update   # 语料更新后补齐并清理失效内容
   ```
   - 等价入口：`python scripts/vecsearch.py status / build / query`。
   - 若尚未安装依赖或未建索引，先告知用户可一次性在本地建库（`vec build`）；建好前如实按字面结果回答，不编造。索引存在 `data/chroma_index/`，跟着数据走。

### 回答怎么写才好读、守边界

- **结论先行，原话兜底**：先给一句话直接回答，再列带 `YYYY-MM-DD` 与工具名的原话引文。
- **说出时间感（命中 ≥2 条时）**：别只甩冷清单——交代一共提过几次、从哪个月变到哪个月，最早和最近两条并排摆出来。
- **前后说法变了不判对错**：两版原话并排呈现，用一句白话问句把结论交还用户，不评价"后来更成熟"或"当时太冲动"。
- **孤证直说孤证，没搜到直说没搜到**：绝不为了回答完整而脑补。

---

## 二、跨期反差账 `insights.jsonl`（04 节下半）

本账本只服务于报告 04 节（你没看见的）与跨期跟踪，不用于日常打扰。

```text
scripts/distill_insights.py（事实反差候选） + data/materials_digest.md（全局矿脉）
        ↓
Stage 1 核查原话与上下文 → 写进 evidence_brief.md 并过 check_quotes --strict
        ↓
04 节分层呈现（严禁上下半重复）：
  - 上半 noticed 正文  → 本期新读出来的深度发现
  - 下半 data/profile/insights.jsonl → 需要跨更新周期跟踪状态的硬落差账本
```

### 允许照见的六类事实（每条必带 ≥2 条跨时间真实原话或原话+统计对比）

1. `say_do`（说了没做）：明确说过要做，隔了很久未见推进记录；
2. `recur`（反复提没下文）：跨周/跨月多次重提同一件事，每次都停在起念；
3. `flip`（前后反差）：前期坚持 A，后期改选 B 或推翻标准，两版原话并排摆出；
4. `attention_gap`（注意力落差）：嘴上强调最在意 X，但对话重心压在 Y，或曾高投入主题突然断崖冷却；
5. `pattern`（跨项目重复模式）：不同时间、不同项目里一再重演的同类决策习惯、卡壳点或收尾方式；
6. `word_drift` / `agent_contrast`（表达与换工具迁移）：个人高频词密度或换工具后的说话方式显著变化。

> **永久禁区**：任何性格标签、心理诊断、情绪定性、动机猜测（"你在逃避""你完美主义""你焦虑""是不是被 X 压住了"）一律禁止。只摆事实、日期、原话与关系，用开放问句把判断权交还用户。

### `insights.jsonl` 每行格式

```json
{"id":"gap-20261130-1","type":"say_do","fact":"…带原话与日期的事实…开放问句？","evidence":[{"date":"YYYY-MM-DD","msg":"真实原话","src":"corpus"}],"status":"active","user_reply":""}
```

- `type`：`say_do` / `recur` / `flip` / `word_drift` / `attention_gap` / `agent_contrast` / `pattern`
- `status`：
  - `active`：当前仍然成立、挂在 04 节下半待用户看；
  - `confirmed`：用户看过并认可；
  - `dismissed`：用户否认或纠正，记录 `user_reply`，**之后永不再提**；
  - `archived`：更新报告复核时发现已不再成立（如后来其实做完了），在 `user_reply` 写明复核日期与依据。
- 上例只说明字段，**不手改 JSONL，不删历史行**。命令：
  ```text
  python scripts/wm.py insight list [--all]
  python scripts/wm.py insight set <id> <confirmed|dismissed|archived> [--reply "用户回应或核查依据"]
  ```
  先加 `--all` 查清 ID 和历史状态。用户认可用 `confirmed`，否决用 `dismissed`，都用 `--reply` 记原回应；复核发现已不成立用 `archived`，附复核日期与依据。已否决的判断不再提，不能改写后重新登记。

### 每次更新时的旧账复核

每次跑更新报告时，逐条重验 `insights.jsonl` 中所有 `status=active` 的条目：
- 还成立 → 留在 04 节下半，**不要在 `noticed` 再原样写一遍**；
- 已经不成立 → 用 `wm.py insight set <id> archived --reply "复核日期与依据"` 归档。过时的落差比留空更伤信任。

### 停止与尊重规则

- 用户在交付纠错时说某条"不对 / 别提了" → 先更正答复。经用户确认后，从 `noticed` 删掉对应内容；有反差账条目时用 `wm.py insight set <id> dismissed --reply "用户回应"`。更新报告时重跑 `render.py all`。
- 这期确实没挖出经得起推敲的发现 → 诚实写"这期没有"，宁缺毋滥，绝不拿显而易见的废话凑数。

---

## 三、承诺账本 `promises.jsonl`（03 节「说话算数」）

两层自动分流：在数据根目录运行写全局 `data/promises.jsonl`；在具体项目目录运行写 `<当前目录>/.wordmirror/promises.jsonl`（渲染与页面汇总两层）。在技能目录内默认禁止写项目账本，确需写全局请显式加 `--global` 或切到数据根目录。

```bash
python <skill目录>/scripts/wm.py promise                                     # 查看两层未完承诺
python <skill目录>/scripts/wm.py promise add "要做的事" [--date YYYY-MM-DD] [--proj 项目] [--ref "原话"] [--agent 工具名] [--global]
python <skill目录>/scripts/wm.py promise done 关键词 [--date YYYY-MM-DD]     # 标记办完了（补录历史收尾可带原日期）
python <skill目录>/scripts/wm.py promise drop 关键词 [--date YYYY-MM-DD]     # 标记不做了（同上）
python <skill目录>/scripts/wm.py promise revise 关键词 [--date 原始日期] [--proj 项目] [--ref "原话"]
```

- **什么算承诺**：用户明确说"帮我记住：我要做 X / 下周去 Y"，或历史语料里清晰指向个人计划的"我打算 / 我准备做 X"。
- **什么不算承诺**：代码开发微指令（"把按钮调大""先写单测"）、探讨中的假设、"我在想要不要 X"、示例文本。拿不准先问一句再记。
- **补录历史承诺必带 `--date` 原始日期**（回查原话实际日期，不用登记当天冒充）。
- `done` / `drop` / `revise` 的关键词必须只命中一条记录，否则列出命中项并拒绝修改；`revise` 只修正来源元数据（日期/项目/原话），不改状态或历史；`done` 写入 `closed`、`drop` 写入 `dropped` 与 `closed_date`（缺省当天）。

---

## 四、显式事实 / 决定 / 数字更正 `user_writebacks.jsonl`

只在用户明确说"帮我记住这个事实 / 更正我之前的数字或结论"时调用（初始化不强制回扫）：

```bash
python <skill目录>/scripts/wm.py wb add "确认过的事实" --topic 主题 --ref "用户原话" [--date 原始日期] [--agent 工具名] [--supersedes 旧id]
python <skill目录>/scripts/wm.py wb add "新决定" --topic 主题 --ref "用户原话" --kind decision --reason "理由" --revisit "何时再考虑" [--supersedes 旧id]
python <skill目录>/scripts/wm.py wb list [--topic 主题] [--kind 类型] [--all]   # 默认只列生效记录，--all 显示全部正文
```

- 只写用户亲口确认的事实或决定，绝不写 Agent 的推断或用户随口情绪。
- `user_writebacks.jsonl` 是 append-only；若旧事实被新结论取代，通过 `--supersedes <旧id>` 顶替而不删历史行，`--supersedes` 指向不存在的 id 会拒绝写入。已被顶替的旧条在查询与页面里都不生效。

---

## 五、成长主题 `theme`

先查已有主题，再按用户说的范围定义主题。比如"练写作"可包括起草和改稿，不包括挑选编辑器。目录和关键词只提供线索，不替用户决定归属。

```text
python scripts/wm.py theme add <id> --name "名称" [--boundary "边界"] [--keywords "词1,词2"] [--dirs "目录1,目录2"] [--reactivate]
python scripts/wm.py theme list [--all]
python scripts/wm.py theme archive <id>
python scripts/wm.py theme link --theme <id1[,id2]> (--msg <msg_id> | --sid <sid>) [--agent 工具名] [--note "说明"]
python scripts/wm.py theme exclude --theme <id> (--msg <msg_id> | --sid <sid>) [--agent 工具名] [--reason "原因"]
python scripts/wm.py theme skip (--msg <msg_id> | --sid <sid>) [--agent 工具名] [--reason "暂不归类原因"]
python scripts/wm.py theme view <id> [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--limit N] [--json]
python scripts/wm.py theme compare <focus_id> [--with <ref_id> | --split YYYY-MM-DD] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--json]
```

- 单条原话用 `--msg`，整段会话用 `--sid`，二选一。不同工具的会话容易混淆时补 `--agent`；`--msg` 编号支持别名解析。
- `link` 可归到一个或多个主题。只排除某个主题用 `exclude`，暂不归到任何主题用 `skip`。整个主题停用才用 `archive`。归档后仍可查历史，重新启用时给 `theme add` 加 `--reactivate`。
- 用 `view` 跨目录核对归类。用 `compare --with` 对照两个主题，或用 `compare --split` 对照同一主题的前后两段（`--split` 指定日期当天算后段；参照主题没有已完成承诺时会提示不能据此判断成功做法）。用户确认过的归类/排除/暂不归类长期保存在 `themes.json` / `theme_links.jsonl`，不会因为下次又命中关键词被算回来。查阅不等于授权修改。

---

## 六、封存停工单 / 暂缓清单 `freeze`

适用于用户明确说"这件先放一放，等考完再说""把 X 封存到某天""这个不做了"，或确认了阶段来信、深度复盘、新想法评估里给出的暂停清单。把暂时不做的想法和方向存到本机，到期或想恢复时再翻出来，不靠记忆，也不做打卡软件。

```text
python scripts/wm.py freeze add "名称" --mode <pause|drop> [--until YYYY-MM-DD] [--reason "理由"] [--theme <主题id>] [--note "先存下来的想法"]
python scripts/wm.py freeze list [--all] [--due YYYY-MM-DD] [--json]
python scripts/wm.py freeze wake <id> [--reason "说明"]
python scripts/wm.py freeze drop <id> [--reason "原因"]
```

- `add`：新建一条封存记录。`--mode pause` 表示暂时放下，此时必须给出 `--until YYYY-MM-DD` 约定哪天再拿出来看，`--note` 保存先存下来的想法摘要，免得到期忘了当初想做什么；`--mode drop` 表示决定不做，不要传 `--until`。`--reason` 写清原因，`--theme` 可选关联成长主题，如填写必须是当前活跃主题。
- `list`：查已有封存记录。`--all` 连已唤醒、已放弃的历史一起看，`--due YYYY-MM-DD` 查截至该日已经到期、该回头看的条目，`--json` 方便程序或 Agent 读取；要改状态前先 `list` 查清 `<id>`。
- `wake <id>`：把之前暂停的一件事重新拿出来做，`--reason` 写一句为什么现在恢复。
- `drop <id>`：把已有的一条封存记录标记为彻底放弃，`--reason` 写原因。它关的是已经存在的那条记录；`add --mode drop` 是直接新建一条"决定不做"的记录。
- **状态限制**：只有封存中（`paused`）的事项才能 `wake` 或 `drop`，已解封的记录不能再次改弃；已放弃的记录也不能再 `wake` 或重复 `drop`。
- **边界**：只在用户明确确认后写入，绝不把 Agent 自己的建议当成用户的决定记下；不手写或手改 JSONL。到期不会自动弹窗或开工。

---

## 七、方向验真卡 / 当前计划 `bet`

适用于用户决定现在开始一个新方向（包括新想法评估里决定"现在就开"），或之前约定的截止日到了、需要按真实成绩单结算。核心是三行：押多久（`--deadline`）、拿到什么硬结果算方向对（`--win`）、什么结果说明方向不对该撤（`--stop`）；可选再写一件 48 小时～7 天内能被外部打分的最糙首次交卷动作（`--first-ship`）。

```text
python scripts/wm.py bet add "方向名" --deadline YYYY-MM-DD --win "过线硬结果" --stop "撤退硬结果" [--first-ship "最糙首次交卷"] [--theme <主题id>]
python scripts/wm.py bet list [--all] [--json]
python scripts/wm.py bet settle <id> <continue|pivot|drop> --result "真实成绩单" [--date YYYY-MM-DD]
```

- `add`：三项必填，`--deadline` 是押到哪天，`--win` 和 `--stop` 要写具体、能被外部验证的硬结果（如虚构例子："三个月内有 30 个陌生人付费使用"算走对，"到 5 月 1 日还没有第一笔付款"算该撤），不写"感觉有进步"这类含糊话；`--first-ship` 是最糙首次交卷的动作，应在 48 小时～7 天内能拿出来给外人看或打分；`--theme` 可选关联成长主题，如填写必须是当前活跃主题。
- `list`：查所有方向及编号，`--all` 连已结算的历史一起看，`--json` 方便程序或 Agent 读取；结算或提醒前先查清 `<id>` 和截止日。
- `settle <id> <continue|pivot|drop> --result "真实成绩单" [--date YYYY-MM-DD]`：截止日后按外部真实成绩单判断继续、转向还是停下。`--result` 记实际拿到什么结果（不是投入了多少、感觉如何），`--date` 记实际结算日期，不能填晚于今天的未来日期，省略时按当天。
- **边界**：只在用户明确确认后写入或结算，不凭 Agent 猜测编造结果；已过期没结算的卡，只在用户点名的阶段来信、深度复盘或新想法评估里提，平时不催办；只读检查 `wm.py audit` 能看出哪些卡超期未结算，但不会替你改状态。

---

## 八、对外交卷 / 对内准备线索 `audit`（只读）

```text
python scripts/wm.py audit [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--theme <id>] [--json]
```

对照投递、投稿、发版、反馈等外部结果线索，和换工具、重排计划、搭系统等准备线索；同时汇总各主题被提到多少次、每月有哪些新方向线索、超期未结算的方向验真卡、到期的封存事项。**数字只算命中关键词和主题的消息**（"还没投稿"也含"投稿"；一条消息还可能属于两个主题），不能拿次数算工时、精力分配或给自己打分，必须回看原句上下文并结合用户补充判断；只摆线索，不贴"瞎折腾""拖延"标签。

---

## 九、新想法评估 `gate`（只读）

```text
python scripts/wm.py gate "想新开的方向" [--keywords "词1,词2"] [--months 12] [--json]
python scripts/wm.py ctx <msg_id>
```

只读汇总眼下还没结算的方向（含已超期未结算）、封存事项、过去一年命中新方向/关键词的相关原话与相关承诺；不汇总整体交卷与准备线索、有效事实或已否决判断。只聊不改，写入前一律经用户确认；三连直问与写作口径见 `references/review-session-protocol.md`。

---

## 十、手动同步来龙去脉 `sync`

```text
python scripts/wm.py sync            # 增量：只重算有变动的事项，未变动沿用缓存
python scripts/wm.py sync --full     # 全量重算
```

- 从已导出的原话整理来龙去脉（事项故事、观点变化、有效做法、搁置想法），输出"重算 N 件，未变动 M 件，耗时 X 毫秒"。
- **纯手动**：只有显式运行本命令，或在本机实时页面点「立即同步变动」，才会保存计算结果（`data/chronicle_state.json`）；**绝不后台自动扫描、定时轮询或自动同步**。
- 增量模式按内容指纹与水位复用未变动事项；用户保存的纠正（`desk_overrides.json`）不会丢；读取到过期缓存时只在内存重算供展示，不改同步水位。
- 语料更新、合并（`--merge`）、纠错或隐私规则变化后，先 `sync` 再 `render.py all`。

---

## 十一、事项核对与永久纠错 `story` / `shelved`

### `story`：来龙去脉的查看与永久纠错

```text
python scripts/wm.py story list
python scripts/wm.py story show <story_id>
python scripts/wm.py story merge <source_story_id> <target_story_id>
python scripts/wm.py story split <story_id> <msg_id>
python scripts/wm.py story edit <story_id> --summary "改后的总结" [--title "改后的标题"]
python scripts/wm.py story exclude <item_id> [--msg-id <msg_id>] [--reason "理由"]
python scripts/wm.py story undo <target_op_id>
```

- 纠错写入 `data/desk_overrides.json`（含操作编号与历史），**永久生效**：刷新页面、重新 `sync` 或重新生成报告都不会丢；只有显式 `story undo` 才会撤销。
- `merge`：把源事项并入目标事项，不能互相合并成环；`split`：把某条原话从事项中拆成独立事项（原话编号支持别名解析，必须在这件事里）；`edit`：改事项标题或总结；`exclude`：把某条结果或事项移出结果栏（`item_id` 为事项编号，`--msg-id` 可精确到原话，`--reason` 记原因）；`undo <操作编号>`：撤销之前的纠错操作（撤销操作本身也会留痕）。
- 每次写入返回「已保存，操作编号：…」，常用纠错后页面会给出可撤销提示。只读查阅用 `story list / show`。

### `shelved`：搁置想法处理

```text
python scripts/wm.py shelved list [--as-of YYYY-MM-DD]
python scripts/wm.py shelved promote <idea_id> --step "第一步" --due YYYY-MM-DD [--proof "验收依据"]
python scripts/wm.py shelved drop <idea_id>
```

- `list`：列出待处理的搁置想法（反复聊过几次、超过两个月未推进、尚未完成的事项），显示编号、标题、聊过次数与停滞天数。
- `promote`：转入当前计划，生成关联该想法的方向验真卡（`--step` 记第一次交卷动作，`--due` 为截止日，`--proof` 为过线依据、省略时取 `--step`，撤退条件默认"到期没有拿出成果就先停下复盘。"）；命令返回验真卡编号。
- `drop`：彻底放下该搁置想法，不再出现在待处理列表。
- 两者都经 `desk_overrides.json` 记录、可用 `story undo` 撤销；只在用户明确确认后处理。

---

## 十二、本机实时页面 `open`

```text
python scripts/wm.py open [--port 0] [--no-browser]
```

- 只监听 `127.0.0.1`（`--port 0` 自动找空闲端口，`--no-browser` 只显示地址不弹浏览器），页面与脚本零外联；写入请求必须带页面当次随机令牌并校验来源。不提供目录浏览或任意文件下载。
- 页面分左右两态：**行动**（揭纸去掉准备只看真正交出去或有进展的结果、挑两件对比准备与交卷次数、按 7 天/本月/90 天/今年/全部或自选日期切换、管理当前计划、暂缓清单、新想法评估、AI 记忆卡）与**复盘**六章（来龙去脉、观点变化、有效做法、搁置想法、AI 视角、阶段来信）。
- 页面里可直接操作：新增/结算计划、新增/恢复/放下暂缓事项、新想法评估并入暂缓或立计划、新增/修改/勾选/划掉 AI 记忆卡、纠错来龙去脉（合并/拆分/改总结/移出结果/撤销）、处理搁置想法、对阶段来信记下反驳或移出/恢复、点开证据卡片看原话并展开前后文、手动同步变动、导出离线单页。
- 页面里的改动写入与命令行同一批本地记录。离线导出入口是日期选择弹窗里的「导出当前区间的离线版」或运行 `python scripts/render.py all`（本机页面也提供 `/api/export`），导出**只读离线单页**：静态模式、零令牌、零外联、不带内部编号；离线页里的修改只做预览，不写回记录。再次打开可能需重新点击「展开 AI 视角」等按需读取内容。

---

## 十三、分场景 AI 记忆卡 `memory`

四个场景：`general`（通用习惯）、`coding`（编程偏好）、`writing`（写作风格）为私人记忆卡；`public`（公开名片）是**独立只读层**，只读 `data/layers/public.md`，不存放在 `memory_cards.json`，与私人账本、阶段来信、原话物理隔离。

```text
python scripts/wm.py memory list [--scene <general|coding|writing|public>]
python scripts/wm.py memory add --scene <general|coding|writing> --text "一条习惯或偏好"
python scripts/wm.py memory toggle <card_id> --enabled true|false
python scripts/wm.py memory edit <card_id> --text "改后的内容"
python scripts/wm.py memory dismiss <card_id> [--restore]
python scripts/wm.py memory export --scene <general|coding|writing|public>
```

- 私人卡片存 `data/memory_cards.json`（不手改）；`add` 只接受三个私人场景；`toggle` 勾选/取消；`edit` 修改；`dismiss` 划掉、加 `--restore` 恢复。
- 公开名片只读：尝试新增/修改/勾选 `public` 场景会报「公开名片只读，请在 public.md 中修改」；要改只能由用户编辑 `data/layers/public.md`（普通独立文件，不接受链接）。
- `export` 输出 Markdown，仅包含该场景里**已勾选且未划掉**的条目；`--scene public` 只导出公开名片条目并做敏感信息打码。页面里可「下载打码文本」或「复制所选内容」。
- 卡片来源与排除规则：带来源的卡片若来源已排除或引用失效会自动隐藏；读取/导出时按脱敏清单替换敏感词；公开名片绝不读取私人卡片。

---

## 十四、阶段来信 `letter`

阶段来信默认在对话里纯文本回复；只有用户在当次明确点头收藏后，才存入本机私人信箱 `data/letters_inbox.jsonl`：

```text
python scripts/wm.py letter list [--all]
python scripts/wm.py letter save --title "来信标题" --date YYYY-MM-DD --body "信件正文" [--anchor "逐字原话|msg_id"]...
python scripts/wm.py letter remove <letter_id>
python scripts/wm.py letter restore <letter_id>
python scripts/wm.py letter rebut <letter_id> --quote "要反驳的话" --note "你的看法"
```

- `save`：标题、日期、正文必填；`--anchor` 可多次，格式 `逐字原话|msg_id`，原话必须真实可见、`msg_id` 必须可解析（支持别名），否则拒绝保存。保存后私信会出现在复盘页「阶段来信」章节，仅本机可见。
- `list [--all]`：默认只看在信箱里的信，`--all` 连已移出的历史一起看；会展示信件正文、锚点原话与反驳记录。
- `remove` 移出信箱（存档不删），`restore` 恢复；`rebut` 给某句判断记下用户的看法（只保存在这封信里）。
- **绝不写入公开名片、公开导出或任何对外内容**；公开名片场景永远不读 `letters_inbox.jsonl`。

---

## 十五、其余命令速查

```text
python scripts/wm.py ctx <msg_id 或 sid> [YYYY-MM-DD] [--agent 工具] [--around 15 | --all]
python scripts/wm.py vec build [--update] / vec query "问题" / vec status
python scripts/wm.py review pack [--theme <id>] [--since YYYY-MM-DD] [--json]
python scripts/wm.py corr add "纠正内容" --rule "以后怎么做" [--ref 依据] [--agent 工具名]
python scripts/wm.py corr list
python scripts/wm.py bind <仓库根> / bind --clear
python scripts/wm.py progress / progress start / progress done <步骤> [--note 说明]
```

- `review pack`：回头查账包，汇总有效事实、未完成承诺、决定与待核实事项、主题归类变化与新记录（阶段来信、深度复盘用）。
- `corr`：用户确认后记下"以后别再犯"的纠正规则，存 `data/profile/corrections.jsonl`。
- `bind`：数据在别处时把 `~/.wordmirror/bind.json` 指向完整仓库根目录（须含 `data/`），`--clear` 解绑。
- `progress`：初始化/更新断点；步骤只能是 `detect / extract_user / extract_ai / dedup / sessions / stats / materials / brief / distill / promises / insights / critic / render / self_check`。

---

## 写完之后

1. 当场简洁回复"记下了：XXX"或"划掉了：XXX"，方便用户确认；封存单写后告诉用户存了什么、哪天到期，方向验真卡写后告诉用户押到哪天、什么算走对、什么算该撤；阶段来信收藏后告诉用户已存入私人信箱，可随时移出或记下看法。
2. 账本文件若被检测出损坏 JSON 行，立刻停手报错，不静默吞行。
3. 如果刚在项目目录创建了 `.wordmirror/promises.jsonl`，提醒用户在项目 `.gitignore` 加一行 `.wordmirror/`。
4. 任何写入都只在用户明确确认后进行；未授权只在本轮更正，不改本机记录。
