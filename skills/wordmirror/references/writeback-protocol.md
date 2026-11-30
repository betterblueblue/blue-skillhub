# 记账与写回协议 · 承诺账本与显式事实记录

> 触发场景：用户**明确要求**记住要做的事、更新承诺状态、或记下/更正一条已确认的事实。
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
python <skill目录>/scripts/wm.py wb list
```

- 只写用户亲口确认的事实，绝不写 Agent 的推断或用户随口情绪。
- `user_writebacks.jsonl` 是 append-only；若旧事实被新结论取代，通过 `--supersedes <旧id>` 顶替而不删历史行。

## 写完之后

1. 当场简洁回复“记下了：XXX”或“划掉了：XXX”，方便用户确认；
2. 账本文件若被检测出损坏 JSON 行，立刻停手报错，不静默吞行；
3. 如果刚在项目目录创建了 `.wordmirror/promises.jsonl`，提醒用户在项目 `.gitignore` 加一行 `.wordmirror/`。
