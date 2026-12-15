# 照见协议（mirror-protocol）· 说破事实反差，不说破人的性质

> 一句话：**「知自己」靠把你散落在时间、项目与不同 AI 里的原话连起来让你自己面对，不靠 AI 替你下结论。**
> 本协议只服务于报告 **04 节（你没看见的）** 与跨期反差账 `data/profile/insights.jsonl`，不用于日常打扰。

## 数据流与分工

```text
scripts/distill_insights.py（5 类机器候选） + data/materials_digest.md（全局矿脉）
        ↓
Stage 1 核查原话与上下文 → 写进 evidence_brief.md 并过 check_quotes --strict
        ↓
04 节分层呈现（严禁上下半重复）：
  - 上半 data/profile/noticed.md     → 本期新读出来的深度发现（结构性模式/注意力落差/跨期反差）
  - 下半 data/profile/insights.jsonl → 需要跨更新周期跟踪状态的硬落差账本
```

## 允许照见的六类事实（每条必带 ≥2 条跨时间真实原话或原话+统计对比）

1. `say_do`（说了没做）：明确说过要做，隔了很久未见推进记录；
2. `recur`（反复提没下文）：跨周/跨月多次重提同一件事，每次都停在起念；
3. `flip`（前后反差）：前期坚持 A，后期改选 B 或推翻标准，两版原话并排摆出；
4. `attention_gap`（注意力落差）：嘴上强调最在意 X，但对话重心压在 Y，或曾高投入主题突然断崖冷却；
5. `pattern`（跨项目重复模式）：不同时间、不同项目里一再重演的同类决策习惯、卡壳点或收尾方式；
6. `word_drift` / `agent_contrast`（表达与换工具迁移）：个人高频词密度或换工具后的说话方式显著变化。

> **永久禁区**：任何性格标签、心理诊断、情绪定性、动机猜测（“你在逃避”“你完美主义”“你焦虑”“是不是被 X 压住了”）一律禁止。只摆事实、日期、原话与关系，用开放问句把判断权交还用户。

## `insights.jsonl` 每行格式

```json
{"id":"gap-20261130-1","type":"say_do","fact":"…带原话与日期的事实…开放问句？","evidence":[{"date":"YYYY-MM-DD","msg":"真实原话","src":"corpus"}],"status":"active","user_reply":""}
```

- `type`：`say_do` / `recur` / `flip` / `word_drift` / `attention_gap` / `agent_contrast` / `pattern`
- `status`：
  - `active`：当前仍然成立、挂在 04 节下半待用户看；
  - `confirmed`：用户看过并认可；
  - `dismissed`：用户否认或纠正，记录 `user_reply`，**之后永不再提**；
  - `archived`：更新报告复核时发现已不再成立（如后来其实做完了），在 `user_reply` 写明复核日期与依据。
- 上例只说明字段，不手改 JSONL，不删历史行。先用 `python scripts/wm.py insight list --all` 查 ID。用户确认认可后用 `python scripts/wm.py insight set <id> confirmed --reply "用户回应"`。否决和归档也只走下列命令。

## 每次更新时的旧账复核

每次跑更新报告时，逐条重验 `insights.jsonl` 中所有 `status=active` 的条目：
- 还成立 → 留在 04 节下半，**不要在 `noticed.md` 再原样写一遍**；
- 已经不成立 → 用 `python scripts/wm.py insight set <id> archived --reply "复核日期与依据"` 归档。过时的落差比留空更伤信任。

## 停止与尊重规则

- 用户在交付纠错时说某条“不对 / 别提了” → 先更正答复。经用户确认后，从 `noticed.md` 删掉对应内容；有反差账条目时用 `python scripts/wm.py insight set <id> dismissed --reply "用户回应"`。更新报告时重跑 `render.py all`。
- 这期确实没挖出经得起推敲的发现 → 诚实写“这期没有”，宁缺毋滥，绝不拿显而易见的废话凑数。
