# 可选扩展：网页版助手记忆接入（双通道）

> 这是**可选**扩展，不影响本地 5 步快车道。`<数据根>/imports/` 目录不存在或为空时，提取、写信和自检都会静默跳过，原流程照常。网页导入只读当前确定的数据根（优先 `WORD_MIRROR_HOME`），不会越界回退扫描用户主目录或 `~/.wordmirror/imports`。

网页版助手（ChatGPT / Claude / 豆包 / DeepSeek / Gemini / Kimi / 元宝 / Grok 等）的记忆分两条**证据等级完全不同**的通道，绝不能混用：

| 通道 | 放哪里 | 来源 | 证据等级 | 能不能写进 `user_messages.jsonl` | 能不能用「」当直采原话 |
|---|---|---|---|---|---|
| A. 官方原始导出 | `<数据根>/imports/exports/`（也自动扫描 `<数据根>/imports/` 根目录） | ChatGPT / Claude 官方导出的 ZIP 或 `conversations.json` | 一等真实原话（与本地工具原话同级） | 能 | 能，仍按原话逐字核验 |
| B. 网页助手结构化补充文档 | `<数据根>/imports/web-notes/`（`.md` / `.json` / `.txt`） | 网页 AI 按固定提示词生成的转述文档 | **网页助手补充记述**（第三方 AI 转述） | **绝不能** | **绝不能**，引用时须注明来源平台 |

---

## 通道 A：网页版官方原始导出导入

### 支持来源

- `chatgpt-export`：ChatGPT 官方导出（ZIP 或 `conversations.json`）。解析时沿 `current_node` 向上回溯 `mapping` 主分支，丢弃废弃分支；缺 `current_node` 时只有存在唯一线性叶子路径才采纳，出现多条并列分支会跳过该会话并把原因记入 `skip_reasons`（计入 `skipped_conversations`）。
- `claude-export`：Claude 网页版官方导出（ZIP 或 `conversations.json`），读取 `chat_messages` 里的 `human` / `assistant` 消息、会话名与时间戳；回复正文只提取 `type == "text"` 的文本块，绝不拼入 `thinking` 等内部推理。

### 放置位置

把官方导出文件（不用解压也可以）放到：

```text
<数据根>/imports/exports/          # 推荐位置，支持 ZIP 和 conversations.json
<数据根>/imports/                  # 也可以直接放在 imports 根目录，同样自动扫描
```

### 提取方式

```bash
python scripts/detect_agents.py
python scripts/extract_all.py --sources chatgpt-export,claude-export
python scripts/extract_ai.py --sources chatgpt-export,claude-export
```

- `--sources` 用逗号分隔，大小写和别名会自动规范化；传未知来源会直接报中文错误并非零退出。不传时保持原有全量探测行为。传 `--sources` 时只扫描白名单来源、只更新选中来源，旧语料里未选中来源的历史记录会保留；数量骤降保护也只按选中来源前后对比计算，新鲜度检查也只探测白名单来源。
- 解析出的用户原话写入 `user_messages.jsonl` / `corpus_all.jsonl`，AI 回复写入 `ai_messages.jsonl`，与本地来源同级：支持隐私排除（`privacy/exclude.json` 可写 `agents` 或匹配 `proj` 的 `dirs`）、去重、`--merge`、普通采集与 `--merge` 都维护历史编号别名表并压缩有效别名链、`wm.py ctx` 查询、以及年度长信的逐字引文核验。
- 同一会话在多个导出文件里重复出现时会幂等去重；同一份导出重复运行结果稳定，不会翻倍。同一会话里同日不同时刻或跨年同文的短答，靠精确时间戳/稳定事件身份区分，不会在 `--merge` 或去重时被误合成一条；旧记录缺精确时间时退回 `(agent, sid/proj, date, norm_text)`，且只在唯一匹配时合并。
- `detect_agents.py` 与 `source_files` 会按导出文件内容轻量辨认平台，只把 ChatGPT 导出算到 `chatgpt-export`、Claude 导出算到 `claude-export`，不再把一份导出同时算成两边各 1 个文件。无法辨认的损坏文件仍会在采集体检里如实记为跳过原因。
- 原始 `ts` 完整保留，`date` 统一按可信精确时间换算本地日期（例如 UTC+8 下 `2025-12-31T16:30:00Z` 归入 `2026-01-01`）。官方导出某条消息缺自身时间戳时，保留该消息 `ts` 为空，只借会话创建日期填 `date` 并标 `date_confidence = "inferred"`，不会标成 `exact`，也不计入深夜/凌晨统计或充当精确排序时间。
- 同一文件/对话内的 `turn_seq` 只表示单文件内事件顺序，不跨文件拼接；跨文件查看同一会话时优先按统一精确时间（UTC epoch）排序，同一文件内按 `turn_seq` 排。跨文件同一时刻、缺时间或新旧混合无法唯一确定先后时，会明确标记 `order_uncertain` 并在 `wm.py ctx` 提示。
- AI 短回复（如“可以”“同意”“好的，下一步怎么走”）会保留；同时过滤纯标点/省略号、`<tool_call>`/`<function_calls>` 工具标签和纯 JSON 工具参数，并对 Codex 同一轮同时出现在 `event_msg` 与 `response_item` 的双份回复做同轮去重（不同轮次的真实短答仍保留）。

### 安全读取

导出 ZIP **不会解压到磁盘**，只在内存里读取 `conversations.json`，并拒绝：

- 含 `..`、绝对路径、盘符、NUL 或其他路径穿越特征的压缩包（整包拒绝）；
- 符号链接成员、超大成员（> 200 MB）、异常文件数（> 5000）和压缩比异常（疑似压缩炸弹）的压缩包。

被拒绝或损坏的文件不计入原话，只在 `data/ingest_health.json` 里记录跳过文件数与原因（如「缺少 zstandard 依赖」「格式损坏或无法读取」「压缩包内含不安全路径，已拒绝读取」），并在 `letter pack` 开头报告。单个导入文件解析异常只记到该文件的 `skipped_files` / `skip_reasons`，不会中断同目录其他正常文件的提取；被跳过的会话也记入 `skipped_conversations` 与 `skip_reasons`。

---

## 通道 B：网页助手结构化补充文档（不想等官方导出时用）

适用豆包、DeepSeek 网页/App、Gemini、Kimi、元宝、Grok，或不想等官方导出邮件的 ChatGPT / Claude。让网页 AI 把记得的内容按固定结构写成一份文档，作为**生活那一面的补充记忆**。

### 1. 取提示词

```bash
python scripts/wm.py web-prompt                 # 直接输出可复制的提示词
python scripts/wm.py web-prompt --save 提示词.md  # 同时保存到文件
```

提示词里已经写好固定标头、平台名、时间窗口、覆盖说明与诚实留空原则，要求网页 AI 输出：生活关注主题、工作关注主题、带日期的具体事件、用户曾说过的短句印象、反复纠结的问题，并明确「严禁编造」。输出给第三方的提示词正文不含任何本机绝对保存路径；保存目录只由 CLI 在 stderr 外围提示和 `--help` 里说明，复制 stdout 的提示词正文即可，避免把本机用户名和路径粘给第三方网站。

### 2. 保存文档

把网页 AI 返回的内容保存到：

```text
<数据根>/imports/web-notes/任意名字.md     # 或 .json / .txt
```

Markdown 或纯文本 `.txt` 文档必须有 `wordmirror_web_note: 1` 标头（可在 `---` front matter 里），并带 `platform` 和 `period`。标头字段按单行严格匹配，空 `platform:` 不会跨行把下一行 `period:` 吃进来：

```markdown
---
wordmirror_web_note: 1
platform: 豆包
period: 2025-01-01 至 2025-12-31
---

# 覆盖说明
- 只覆盖年初到年中的部分对话

## 生活关注主题
- 周末爬山、养猫

## 工作关注主题
- 写年度总结、整理项目文档

## 带日期的具体事件
- 2025-03-02：去公园看花

## 我曾说过的短句印象
- 慢慢来（转述，非原话）

## 反复纠结的问题
- 要不要换工作
```

JSON 文档同理，必须是对象且含 `"wordmirror_web_note": 1`；字段支持 `platform`、`period`、`coverage`、`life_themes`、`work_themes`、`events`（对象列表含 `date` / `text`）、`quotes`、`recurring`。没有标头或损坏的文档会被跳过，并在 `letter pack` 的 `web_supplements.skipped` 里以 `[{"file": ..., "reason": ...}]` 结构记录，不会报错中断。

### 3. 在写信底料里的位置

`python scripts/wm.py letter pack` 读取后只做脱敏清洗，放进独立板块：

- JSON：`web_supplements`（`evidence_level`、`evidence_note`、`count`、`platforms`、`life_summary`、`documents`、`undated_events`、`undated_count`、`skipped`）；`skipped` 是结构化对象数组 `[{"file": ..., "reason": ...}]`
- 覆盖概览：`coverage.web_notes_count`、`coverage.web_platforms`、`coverage.web_life_summary`
- 纯文本开头之后的独立段落：`【网页助手补充记述】`
- 读取前先遵守 `privacy/exclude.json` 与脱敏清单：整类 `web-notes` 或整个导入目录被排除时不读正文也不输出；带明确日期的事件按当前 `effective_range`（`from..to`）过滤，超出区间的剔除；无法确定年份的条目单独放入 `undated_events` 并在事件里标 `date_label = 日期未注明（无法确定年份）` / `date_confidence = unknown`。
- 仅运行 `extract_all.py --sources web-notes` 时只更新 `ingest_health.json` 的 `web-notes` 字段（或补充记录），不覆盖原话来源体检，也不误报原话文件里的坏行。

**绝对红线**：

1. 网页助手生成的文档是第三方 AI 转述的**补充记忆**，**严禁写入 `user_messages.jsonl` / `ai_messages.jsonl`**，不能当成机器逐字验真的用户原话；`extract_all.py` / `extract_ai.py` 不会把 `web-notes` 当原话来源（`--sources web-notes` 会记为跳过并说明原因）。
2. 其证据等级固定为：**「网页助手补充记述（供拼齐生活那一面，引用时须注明来源平台，不可用「」当直采原话）」**。
3. 写信引用这类补充记忆时，必须写明「据你在豆包/DeepSeek 等平台的补充记述（转述）」，不能用「」冒充逐字原话，也不能作为年度长信 `「」` 引文去通过 `letter verify`。
4. 它只用于拼齐生活那一面、补足工作之外的主题线索，不能替代本地原话证据，也不能推翻 `guardrails` 里已确认的历史更正与禁提清单。

---

## 和主流程的关系

- 本地 5 步快车道（`detect_agents` → `extract_all` → `extract_ai` → `dedup` → `build_session_cards`）不依赖 `imports/`，不要求先导入网页数据。
- `detect_agents.py` 输出里会把 `chatgpt-export`、`claude-export`、`web-notes` 标成可选来源，并给出缺失可选依赖（如 `zstandard`）提示。
- `data/ingest_health.json` 与 `letter pack` 开头会报告：发现文件数、成功读取条数、因缺少可选依赖或格式损坏跳过的文件数与原因、被跳过会话数与原因、各来源最早与最晚日期。
