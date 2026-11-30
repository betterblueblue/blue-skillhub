# 言镜 · Agent 三阶段蒸馏提示词总表

> 执行入口：整轮初始化/更新按「Stage 1 底稿 → Stage 2 分批写作 → Stage 3 毒舌审稿」执行；单改某节时先读 `evidence_brief.md` 再按对应卡片执行。
> 全程细则见 `references/distill-report-protocol.md`。

---

## 数据源 ↔ 用途速查

| 文件（`data/`） | 核心用途 |
|---|---|
| `materials_digest.md` | **Stage 1 首读总览**：全局鸟瞰工具反差、个人表达指纹、主题早中晚演进、月度高信噪比金句、规矩原话、AI 评价与纠错回合 |
| `stats_fingerprint.json` | 个人高频表达指纹（非写死词表）、月度热力与工具迁移、注意力分布、各工具画像 |
| `materials_ai_mirror.json` | AI 侧观察原文 + 用户反驳/纠正 AI 的配对回合 |
| `materials_insights.json` | 5 类照见候选（`say_do` / `flip` / `word_drift` / `attention_gap` / `agent_contrast`） |
| `sessions.jsonl` | 会话卡总览（起止日期、实质摘要、AI 收尾结论） |
| `corpus_dedup.jsonl` / `ai_messages.jsonl` | 原始全量存档；写稿前用 `grep` / `python scripts/wm.py ctx <sid> <日期>` 核实上下文与实体归属 |

---

## Stage 1 · 证据底稿（`data/profile/evidence_brief.md`）

- **目标**：先当侦探、不当作家——把全报告要用的事实骨架和 100% 核真过的原话池一次落盘，解耦查证与写作。
- **动作**：
  1. 通读 `materials_digest.md`、`stats_fingerprint.json`、`materials_ai_mirror.json`、`materials_insights.json`。
  2. 对任何拿不准的主线、实体名或反差，查 `sessions.jsonl` 并跑 `python scripts/wm.py ctx <sid> <日期>` 核实上下文；用最新一条原话确认每条线的当前状态。
  3. 写出 `data/profile/evidence_brief.md`，包含 6 个清单：
     - `## 主线清单`（4–6 条核心主线：起/拐/停 + 核实后的最新状态 + 每条 2–4 句带日期原话）
     - `## 时间阶段切分`（首尾相接的 `YYYY-MM ~ YYYY-MM` 阶段名 ≤12 字 + 各阶段转向原话）
     - `## 脾气、红线与表达指纹`（教 AI 干活最带劲的原话 + 个人高频词信号义）
     - `## 事实反差与重复模式`（从 6 类维度中挑出真正让人停下来想的发现，每条列齐 ≥2 条带日期原话，淘汰假阳性）
     - `## 各 AI 工具反差与纠错铁证`（每个常用工具的定位、代表原话 3 条、AI 评价句、用户纠正 AI 看错的配对原话）
     - `## 承诺与关键日高光`（明确个人承诺候选 + 5–12 个关键转折日的原话）
  4. **强制过门禁**：运行 `python scripts/check_quotes.py --strict data/profile/evidence_brief.md`。有任意一条引文或日期报错，立刻回查语料修正，**全绿后才能进 Stage 2**。

---

## Stage 2 · 批次 A（核心骨架：基于已核真的 `evidence_brief.md`）

### A1. `data/profile/portrait.md`（01 你是谁）
- **职责**：横向写“你是什么样的人、干活的脾气与合作红线”。不写和 02/06 重叠的长项目表。
- **结构**：见 `references/portrait-template.md`（`# 你是谁（v1 · YYYY-MM-DD）` → `## 一句话` → `## 基本情况` → `## 你干活的脾气` → `## 跟你合作最顺的方式` → `## 版本修正记录`）。
- **验收**：一句话必须是“换个人套不上”的精准素描；每条脾气配一条最带劲的带日期原话；全文第二人称「你」。

### A2. `data/profile/habits.md`（给 AI 的合作规矩）
- **职责**：给未来新会话快速了解“怎么跟你说话、别踩什么雷、你常说的词代表什么信号”。
- **结构**：见 `references/habits-template.md`。高频词次数必须来自 `stats_fingerprint.json`，写“信号意思”而非词典解释。

### A3. `data/profile/lines.md`（02 那几条线）
- **职责**：纵向摊开 4–6 条真正占精力的主线——怎么起的、哪里拐的、现在停在哪。
- **格式**：每条线 `## 线名 · 还在走` / `## 线名 · 已经收线` / `## 线名 · 没了下文`；起点原话带日期 + `- YYYY-MM-DD 事实` 演进节点 + 克制承接 + 末尾 `现在的问题是：…`（写不出留空）。
- **验收**：合并同一实体的别名，以最晚原话定状态；不把文件夹名当线，不把“没下文”说成“放弃”。

### A4. `data/profile/timeline.md`（06 这几个月）
- **职责**：讲清时间维度上的变化与转向。
- **结构**：页首 `## 本期对账`（5 行以内，只写最近周期变化）→ `### 阶段名（YYYY-MM ~ YYYY-MM）` 阶段叙事（≤12 字，首尾相接无空月）→ `## 以前的你，后来的你` → `## 原来这两句话有关`（有硬料才写）。
- **引文格式**：用户原话写 `「原话」（YYYY-MM-DD）` 或 `- YYYY-MM-DD 「原话」`。

---

## Stage 2 · 批次 B（镜面反差、多棱镜、账本与沉浸页剧本）

### B1. `data/profile/noticed.md`（04 上半 · 这期读出来的）
- **职责**：呈现 6 类有硬证据的事实照见（说了没做 / 反复提没下文 / 前后相反 / 注意力落差 / 跨项目重复模式 / 表达与提问迁移）。没有就诚实写“这期没有”。
- **格式**：每条发现 = 一行 `**加粗白话点题**` + 至少两行 `- YYYY-MM-DD 你说「原话」` + 克制承接 + 不猜原因的开放问句。
- **去重**：已在 `insights.jsonl` 挂着的条目不在 `noticed.md` 原样复读。

### B2. `data/profile/insights.jsonl`（04 下半 · 跨期反差账）
- **职责**：只登记需要跨周期跟踪状态（`active / confirmed / dismissed / archived`）的硬落差；每次更新复核旧账，不再成立的改 `archived` 并说明依据。
- **格式**：见 `references/mirror-protocol.md`。`fact` 必含真实原话与日期，问句收尾。

### B3. `promises.jsonl`（03 说话算数）
- **职责**：补录或更新语料中明确说“我要做 / 我准备做 / 我打算做”的个人承诺（严格排除代码微指令、讨论假设和“要不要”）。
- **写入**：必须走命令 `python scripts/wm.py promise add "事项" --date 原始日期 --proj 项目 --ref "原话" --agent 工具名`，严禁手写 jsonl。

### B4. `data/profile/ai-eyes.md`（05 AI 眼里的你）
- **职责**：展现换工具后的不同侧面 + AI 的观察与看错记录。
- **结构**：
  - `## 在这里，你是什么样`：一工具一卡不合并，`### 工具名：12 字内温情称呼`，卡内写 `主要在干：`、`怎么说话：`、`代表原话：「…」（YYYY-MM-DD）`。只聊过一两天或不足 15 句的尝鲜工具，写一行短卡实话交代即可，不要硬凑成冗长使用说明书。
  - `## 换了 AI，你也换了一种说法`（对比最反差的两个工具，放两句带日期原话）。
  - `## 不同 AI 都看见了这一点`（至少两条不同工具的 AI 观察原话，带 `（YYYY-MM-DD，工具名）`）。
  - `## AI 这样看你`（取材 `materials_ai_mirror.json` 的 AI 原话，注明这是观察不是定论）。
  - `## AI 也看错过你`（**必须成对给出**：AI 当时的原话 + 你当场纠正的原话，取材 `materials_ai_mirror.json` 的 `ai_corrections`）。
  - `## 现在，AI 应该这样认识你`（收束 3–5 行人话）。

### B5. `data/profile/note.md`（首页 · 给现在的你）
- **职责**：全报告顶部最醒目的一封短笺——**这期只说一件事**（40 字内点题 + 2–3 条带日期原话 + 克制承接与开放问句）。

### B6. `data/profile/eyes_script.json`（沉浸故事页 & 首页回放定制剧本）
- **职责**：让 `ai-eyes.html` 彻底摆脱机械模板，真正有你的个人印记。
- **四项必填**：
  1. `group_chat`（8–12 句）：以真实数据和说话习惯差异为梗，写“被 ta 使唤的 AI 们”群聊吐槽（每句附 `fact` 客观依据；**绝对不写隐私项目名/真实姓名/公司**，确保用户可直接存图分享）。
  2. `agent_bubbles`：为每个主力工具挑 3 条最能代表你在该工具里说话气质的真实原话（`{"d": "YYYY-MM-DD", "t": "原话"}`），绝不选“继续/改一下”这类无聊句。
  3. `mirror_quotes`（16–32 条）：按 `zone`（`think` / `mouth` / `heart` / `hands`）精选真实短句，让起雾圆镜四个部位每一句都耐看。
  4. `day_highlights`：为 5–12 个最关键的转折日指定当天最具代表性的一句真实原话（`{"YYYY-MM-DD": "原话"}`），点亮首页逐日回放。

---

## Stage 3 · 毒舌审稿（Critic Pass）与交付检查表

在跑最终渲染前，对照下面检查表逐项审稿并修订，全部打勾才算完成：

```text
□ evidence_brief.md 已通过 check_quotes.py --strict（零编造、零日期错）？
□ 杀废话：是否已删掉所有“换个程序员也成立”的空话？
□ 杀复读：同一句原话是否没在 3+ 个板块重复当主角？04 上下半是否不互相复读？
□ 杀机械：eyes_script.json 的 group_chat 是否有真实反差与梗（且无隐私泄露）？ai-eyes.md 称呼是否温情且 ≤12 字？
□ 格式与人称：全文是否统一第二人称「你」？lines.md 是否都带状态？timeline.md 阶段是否都带（YYYY-MM ~ YYYY-MM）且 ≤12 字？
□ 已运行 python scripts/render.py all 生成 index.html 和 ai-eyes.html？
□ 已运行 python scripts/self_check.py --strict 且结果全绿（0 失败）？
□ 已把网页路径、03/04 状态、核心发现要点念给用户并邀请当场纠错？
```
