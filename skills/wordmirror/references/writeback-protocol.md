# 记账与写回协议 · 承诺账本与显式事实记录

> 触发场景：用户**明确要求**记住要做的事、更新承诺状态、记下或更正事实和决定、更新反差账、管理成长主题，或确认要把某件事先封存起来、立下或结算方向验真卡。
> 边界：普通开发中随口说“我要改个接口”“这功能做完了”**不是记账请求**，不触发本协议。

## 一律走命令，禁止手写 JSONL

命令自动校验 JSON 完整性并拦截坏行，严禁直接编辑 `.jsonl` 文件：

### 1. 承诺账本（供 03 节「说话算数」）

两层自动分流：在数据根目录运行写全局 `data/promises.jsonl`；在具体项目目录运行写 `<当前目录>/.wordmirror/promises.jsonl`。渲染 03 节时两层都会汇总。

```bash
python <skill目录>/scripts/wm.py promise add "要做的事" [--date YYYY-MM-DD] [--proj 项目] [--ref "原话"] [--agent 工具名]
python <skill目录>/scripts/wm.py promise done 关键词 [--date YYYY-MM-DD]   # 标记办完了（补录历史收线可带原日期）
python <skill目录>/scripts/wm.py promise drop 关键词 [--date YYYY-MM-DD]   # 标记不做了（同上）
python <skill目录>/scripts/wm.py promise revise 关键词 [--date 原始日期] [--proj 项目] [--ref "原话"]
python <skill目录>/scripts/wm.py promise                      # 查看两层未完承诺
```

- **什么算承诺**：用户明确说“帮我记住：我要做 X / 下周去 Y”，或历史语料里清晰指向个人计划的“我打算 / 我准备做 X”。
- **什么不算承诺**：代码开发微指令（“把按钮调大”“先写单测”）、探讨中的假设、“我在想要不要 X”、示例文本。拿不准先问一句再记。
- **补录历史承诺必带 `--date` 原始日期**（回查原话实际日期，不用登记当天冒充）。

### 2. 显式事实 / 数字更正（`user_writebacks.jsonl`）

只在用户明确说“帮我记住这个事实 / 更正我之前的数字或结论”时调用（初始化不强制回扫）：

```bash
python <skill目录>/scripts/wm.py wb add "确认过的事实" --topic 主题 --ref "用户原话" [--date 原始日期] [--agent 工具名] [--supersedes 旧id]
python scripts/wm.py wb list [--topic 主题] [--kind 类型]
```

- 只写用户亲口确认的事实，绝不写 Agent 的推断或用户随口情绪。
- `user_writebacks.jsonl` 是 append-only；若旧事实被新结论取代，通过 `--supersedes <旧id>` 顶替而不删历史行。

### 3. 反差账状态更新（`wm.py insight list / set`）

```text
python scripts/wm.py insight list [--all]
python scripts/wm.py insight set <id> <confirmed|dismissed|archived> [--reply "用户回应或核查依据"]
```

先加 `--all` 查清 ID 和历史状态。用户认可用 `confirmed`，否决用 `dismissed`，都用 `--reply` 记原回应。复核发现已不成立用 `archived`，附复核日期与依据。已否决的判断不再提，不能改写后重新登记。

### 4. 成长主题定义、跨目录归类与纠错（`wm.py theme`）

先查已有主题，再按用户说的范围定义主题。比如“练写作”可包括起草和改稿，不包括挑选编辑器。目录和关键词只提供线索，不替用户决定归属。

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

- 单条原话用 `--msg`，整段会话用 `--sid`，二选一。不同工具的会话容易混淆时补 `--agent`。
- `link` 可归到一个或多个主题。只排除某个主题用 `exclude`，暂不归到任何主题用 `skip`。整个主题停用才用 `archive`。归档后仍可查历史，重新启用时给 `theme add` 加 `--reactivate`。
- 用 `view` 跨目录核对归类。用 `compare --with` 对照两个主题，或用 `compare --split` 对照同一主题的前后两段。查阅不等于授权修改。

### 5. 封存停工单（`wm.py freeze`）

适用于用户明确说“这件先放一放，等考完再说”“把 X 封存到某天”“这个不做了”，或确认了镜中来信、深度复盘、开新坑前冷静把关里给出的暂停清单。把暂时不做的想法和方向存到本机，到期或想恢复时再翻出来，不靠记忆，也不做打卡软件。

```text
python scripts/wm.py freeze add "名称" --mode <pause|drop> [--until YYYY-MM-DD] [--reason "理由"] [--theme <主题id>] [--note "先存下来的想法"]
python scripts/wm.py freeze list [--all] [--due YYYY-MM-DD] [--json]
python scripts/wm.py freeze wake <id> [--reason "说明"]
python scripts/wm.py freeze drop <id> [--reason "原因"]
```

- `add`：新建一条封存记录。`--mode pause` 表示暂时放下，此时必须给出 `--until YYYY-MM-DD` 约定哪天再拿出来看，`--note` 保存先存下来的想法摘要，免得到期忘了当初想做什么；`--mode drop` 表示决定不做，不要传 `--until`。`--reason` 写清原因，`--theme` 可选关联成长主题，如填写必须是当前活跃主题。
- `list`：查已有封存记录。`--all` 连已唤醒、已放弃的历史一起看，`--due YYYY-MM-DD` 查截至该日已经到期、该回头看的条目，`--json` 方便程序或 Agent 读取；要改状态前先 `list` 查清 `<id>`。
- `wake <id>`：把之前暂停的一件事重新拿出来做，`--reason` 写一句为什么现在恢复。
- `drop <id>`：把已有的一条封存记录标记为彻底放弃，`--reason` 写原因。它关的是已经存在的那条记录；`add --mode drop` 是直接新建一条“决定不做”的记录。
- **状态限制**：只有封存中（`paused`）的事项才能 `wake` 或 `drop`，已解封的记录不能再次改弃；已放弃的记录也不能再 `wake` 或重复 `drop`。
- **边界**：只在用户明确确认后写入，绝不把 Agent 自己的建议当成用户的决定记下；不手写或手改 JSONL。

### 6. 方向验真卡（`wm.py bet`）

适用于用户决定现在开始一个新方向（包括开新坑前冷静把关里决定“现在就开”），或之前约定的截止日到了、需要按真实成绩单结算。核心是三行：押多久（`--deadline`）、拿到什么硬结果算方向对（`--win`）、什么结果说明方向不对该撤（`--stop`）；可选再写一件 48 小时～7 天内能被外部打分的最糙首次交卷动作（`--first-ship`）。

```text
python scripts/wm.py bet add "方向名" --deadline YYYY-MM-DD --win "过线硬结果" --stop "撤退硬结果" [--first-ship "最糙首次交卷"] [--theme <主题id>]
python scripts/wm.py bet list [--all] [--json]
python scripts/wm.py bet settle <id> <continue|pivot|drop> --result "真实成绩单" [--date YYYY-MM-DD]
```

- `add`：三项必填，`--deadline` 是押到哪天，`--win` 和 `--stop` 要写具体、能被外部验证的硬结果（如虚构例子：“三个月内有 30 个陌生人付费使用”算走对，“到 5 月 1 日还没有第一笔付款”算该撤），不写“感觉有进步”这类含糊话；`--first-ship` 是最糙首次交卷的动作，应在 48 小时～7 天内能拿出来给外人看或打分；`--theme` 可选关联成长主题，如填写必须是当前活跃主题。
- `list`：查所有方向及编号，`--all` 连已结算的历史一起看，`--json` 方便程序或 Agent 读取；结算或提醒前先查清 `<id>` 和截止日。
- `settle <id> <continue|pivot|drop> --result "真实成绩单" [--date YYYY-MM-DD]`：截止日后按外部真实成绩单判断继续、转向还是停下。`--result` 记实际拿到什么结果（不是投入了多少、感觉如何），`--date` 记实际结算日期，不能填晚于今天的未来日期，省略时按当天。
- **边界**：只在用户明确确认后写入或结算，不凭 Agent 猜测编造结果；已过期没结算的卡，只在用户点名的来信、复盘或开新坑把关里提，平时不催办；只读检查 `wm.py audit` 能看出哪些卡超期未结算，但不会替你改状态。

## 写完之后

1. 当场简洁回复“记下了：XXX”或“划掉了：XXX”，方便用户确认；封存单写后告诉用户存了什么、哪天到期，方向验真卡写后告诉用户押到哪天、什么算走对、什么算该撤；
2. 账本文件若被检测出损坏 JSON 行，立刻停手报错，不静默吞行；
3. 如果刚在项目目录创建了 `.wordmirror/promises.jsonl`，提醒用户在项目 `.gitignore` 加一行 `.wordmirror/`。
