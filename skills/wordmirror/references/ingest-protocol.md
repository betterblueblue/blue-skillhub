# 年度长信快车道、完整初始化与数据更新

只为年度朋友长信导入，做完前五步即可写信。用户要求初始化完整言镜或更新报告时，再做完 14 步，交付 7 篇报告和「行动 ⇄ 复盘」双态页。所有个人数据保存在[本机数据目录](data-locations.md)，不写入技能包。

## 3 分钟年度长信快车道（五步采集）

三分钟指发起请求和选择范围。首次全量采集、模型阅读和核对原话的耗时随存档大小变化。已有授权范围内的可用语料，直接按[年度朋友长信协议](review-session-protocol.md)写，别重复采集。

1. **探测并确认**。只跑 `python scripts/detect_agents.py`，列出找到或跳过的工具、文件数、大小、可选来源和缺失依赖提示，不读正文。等用户确认导入范围及允许交给模型的材料。提取脚本默认遍历所有支持的来源；用户只授权部分来源时，用 `--sources a,b,c` 按来源白名单扫描（支持 14 类本地源 + `chatgpt-export` + `claude-export` + `web-notes`，逗号分隔，大小写和别名归一，未知来源直接报错退出）；白名单只扫描选中来源、保留未选来源的旧语料，新鲜度检查也只探测白名单来源，网页导出/web-notes 只读当前确定的数据根且不越界回退用户主目录。页面排除和写信时的日期筛选都不能代替这一步。
2. **提取用户原话**。运行 `python scripts/extract_all.py`（授权部分来源时加 `--sources 来源1,来源2`）。只把用户本人说过的话作为直接引文来源。
3. **提取 AI 回复**。运行 `python scripts/extract_ai.py`（同样支持 `--sources`），供回看当时的问答。两次提取都遵守下方的依赖与采集保护规则，补充旧库时按需两边都加 `--merge`。
4. **去重**。运行 `python scripts/dedup.py`，避免重复记录改变频次。
5. **建会话卡**。运行 `python scripts/build_session_cards.py`。确认 `data/sessions.jsonl` 和原话可用，再进入写信流程。

按指定年份跑 `python scripts/wm.py letter pack --year YYYY`，跨年改用 `--from YYYY-MM-DD --to YYYY-MM-DD`。先读 `guardrails`，用 `wm.py ctx` 逐条查证。按写信协议传入正文和出处，`wm.py letter verify --kind annual` 通过后只回纯文本。只有用户当次读完点头收藏才用 `wm.py letter save --kind annual`。可用 `python scripts/render.py desk` 或 `python scripts/wm.py open` 读精装信纸，收藏后跑 `python scripts/self_check.py --strict --scope letter`。只读不收藏就停在纯文本回复。

## 完整初始化与断点续做

快车道复用下表前五项即可。以后要补报告，确认导入范围未变、语料和会话卡仍可用，直接从第 6 项 `compute_stats.py` 继续。需要新聊天才重新采集并重做去重和会话卡，无需删除旧库或重存来信。

完整流程开始前先跑 `python scripts/wm.py progress`：
- 有未完成的一轮 → 询问用户是否接着上一步继续；
- 没有 → `python scripts/wm.py progress start` 开启新一轮。

每步完成后立刻记进度：`python scripts/wm.py progress done <步骤> --note "条数说明"`。从快车道续做时，逐项核对已有产物再补记实际完成的前五步。长信自检不能标作完整报告的 `self_check`。
完整步骤顺序：`detect` → `extract_user` → `extract_ai` → `dedup` → `sessions` → `stats` → `materials` → `brief` → `distill` → `promises` → `insights` → `critic` → `render` → `self_check`。

---

## 采集与整理命令表

两条流程都先探测、等用户确认范围后再提取，严格按表中顺序执行。完整流程里第 7 项的两条命令都完成才记 `materials`。

| 步 | 命令 | 做什么 | 核心产物（`data/`） |
|---|---|---|---|
| 1 | `python scripts/detect_agents.py` | 探测本机各 AI 存档与可选网页导入来源 | 探测报告（找到哪些、跳过哪些、缺什么可选依赖） |
| 2 | `python scripts/extract_all.py [--merge] [--sources a,b]` | 提取用户原话 + 新鲜度对账（清理过旧工具缓存时加 `--merge` 保留旧库历史；只授权部分来源时加 `--sources`，保留未选中来源旧记录并只按选中来源做骤降保护） | `corpus_all.jsonl` / `user_messages.jsonl` |
| 3 | `python scripts/extract_ai.py [--merge] [--sources a,b]` | 提取 AI 回复正文（同上，支持 `--merge` 无损合并历史与 `--sources` 白名单） | `ai_messages.jsonl` |
| 4 | `python scripts/dedup.py` | 同工具同会话同日同文去重（保留跨日日期） | `corpus_dedup.jsonl` |
| 5 | `python scripts/build_session_cards.py` | 按会话归拢原话 | `sessions.jsonl` |
| 6 | `python scripts/compute_stats.py` | 算个人表达指纹、月度热力与工具画像 | `stats_fingerprint.json` / `stats_agents.json` / `stats_wordfreq.json` / `stalled_topics.json` |
| 7 | `python scripts/distill_materials.py` 与 `python scripts/distill_insights.py` | 提炼高信噪比矿脉总览、AI 侧观察/纠错与事实反差候选 | `materials_digest.md` / `materials_monthly.json` / `materials_projects.json` / `materials_decisions.json` / `materials_ai_mirror.json` / `materials_insights.json` |

- 源文件和源数据库只读；脚本只读取本机存档，不修改原客户端数据。
- **依赖先静默探测再问**：DeepSeek Harness（`dsh`）与新版 Codex `.jsonl.zst` 压缩存档依赖 `zstandard`，先静默跑 `python -c "import zstandard"`，真没装才提示用户一次 `pip install zstandard`；缺依赖时这些压缩文件会被跳过并写进采集体检的原因，不影响其他来源。语义索引先跑 `python scripts/vecsearch.py status`（或 `python scripts/wm.py vec status`），真没建才问。
- **可选网页助手记忆**：`<数据根>/imports/` 存在时才启用，为空或不存在时静默跳过，不影响上面 5 步快车道。官方 ChatGPT / Claude 导出放 `imports/exports/`（或 `imports/` 根目录），由 `chatgpt-export` / `claude-export` 来源按一等真实原话解析；网页 AI 生成的结构化补充文档（支持 `.md` / `.json` / `.txt`）放 `imports/web-notes/`，只在写信时作为第三方转述参考；`--sources web-notes` 只更新体检里的 `web-notes` 字段，不覆盖原话来源体检。详见[网页版助手记忆接入](web-memory-import.md)。
- 如果本机一个 AI 存档都探测不到，诚实告诉用户"目前找不到本地 AI 对话存档，正常用一段时间 AI 再来"，直接结束。
- 首次成功提取会自动按 `assets/layers/` 补全 `data/layers/public.md` 和 `data/layers/redact_list.json` 空白模板（已有文件不覆盖）。
- 涉及大批量采集排查、存档格式核对与多工具语料翻查时，优先用高性价比长上下文模型（如 DeepSeek 类模型）执行，不必调用高成本旗舰模型。

### 采集体检与覆盖保护

- 默认全量提取时，用户发言与 AI 回复分开体检：对参与本次提取的来源，旧库至少有 20 条、本次总数骤降超过 30% 就停止覆盖；传 `--sources` 时只按选中来源的前后数量对比，不会把未选来源算进骤降，并保留未选中来源的旧记录；某个选中工具的源目录还在、以前有记录却突然读到 0 条，或采集报错，也会保留旧文件。检查结果写在 `data/ingest_health.json`，脚本退出并保留旧语料。
- `data/ingest_health.json` 与 `letter pack` 开头明确报告：每个来源发现文件数（`files_found`）、成功读取条数（`rows`）、因缺少可选依赖（如 `zstandard`）、格式损坏或单条会话并列分支跳过的文件/会话数与原因（`skipped_files` / `skipped_conversations` / `skip_reasons`）、各来源最早与最晚日期（`first_date` / `last_date`）。`--sources` 只扫描并探测白名单里的来源，并在摘要里记录 `selected_sources`，不会因未勾选来源没扫而误判暴跌；`--sources web-notes` 只更新体检中 `web-notes` 字段，不覆盖原话来源体检，也不误报原话坏行。
- 先看输出里的异常原因；确认接受本次结果后才加 `--force` 重跑。单个网页导出文件解析异常只记入该文件的 `skipped_files` / `skip_reasons`，不中断同目录其他正常文件；`chatgpt-export` / `claude-export` 文件按内容轻量识别平台归属，不把一份导出重复算到两个平台。
- **时间口径**：所有提取统一按可信精确 `ts` 换算本地日期与 UTC epoch 排序键（ISO 带 `Z`/`+08:00`、秒级与毫秒级时间戳都支持，原始 `ts` 完整保留），缺 `ts` 才退回 `date`，写信、来龙去脉、年度核验与 `ctx` 共用同一套 `_common.effective_local_date` / `sortable_timestamp` 函数。官方导出某条消息缺自身时间时保留 `ts` 为空，只借会话创建日期填 `date` 并标 `date_confidence = inferred`，不标 `exact`，也不计入深夜/凌晨统计或充当精确排序时间。
- **对话顺序与回复清洗**：`turn_seq` 只表示单文件/单次导出对话内的事件序号，不按文件枚举顺序拼全局偏移；跨文件查看同一会话时优先按统一精确时间排序，同一文件内按 `turn_seq` 排；跨文件同一时刻、缺时间或新旧混合无法唯一确定先后时会明确标记 `order_uncertain` 并在 `wm.py ctx` 提示。AI 短回复（如“可以”“同意”“好的，下一步怎么走”）不再被按字数一刀切丢弃，只过滤空文本、纯系统噪音、纯标点/省略号、`<tool_call>`/`<function_calls>` 工具标签和纯 JSON 工具参数；Claude 导出只读 `type == text` 的文本块、不拼入 `thinking`；Codex 同一轮同时出现在 `event_msg` 与 `response_item` 的双份回复会做同轮去重。

### 2.0 `--merge`：稳定指纹 + 别名防断链

清理过客户端缓存、或换电脑只想把新记录合进旧库时，用 `extract_all.py --merge` / `extract_ai.py --merge`：

1. **精确身份去重**：用户原话带稳定指纹 `msg_fp`（由来源工具、会话 sid、精确时间戳或稳定事件身份与归一化正文生成），AI 回复合并时也用同样口径认回同一句。有精确时间戳时指纹包含精确时间，同日不同时刻或跨年同文的重复短答不会被误合成一条；仅当旧记录缺精确时间时才退回 `(agent, sid/proj, date, norm_text)`，且只在唯一匹配时合并；`unique_messages()` 使用同一规则。同一条目用新记录更新项目、日期和会话内顺序号，旧库独有的历史仍保留。时区口径校正导致某条跨年记录日期变化时，旧 `msg_id` 仍作为主编号保留，新算出的编号写进别名表指向主编号。
2. **主编号稳定**：同一条原话沿用首次保存的 `msg_id`；被合并、替换掉的旧编号写入 `data/msg_id_aliases.json`（旧号 → 主编号，多级别名沿链解析，最多 16 跳）。普通全量/部分采集（不传 `--merge`）同样读取并维护既有别名表，并压缩所有别名链、校验每条保留旧号最终都指向本次实际存在的有效主编号，不留悬空或反指失效链；新采集的临时编号也不会占用另一条原话的历史别名。
3. **别名解析防断链**：`wm.py ctx`、`check_quotes.py`、`self_check.py`、两类来信的原话锚点、记忆卡来源、主题归类、反差账与纠错记录都经别名解析，旧编号不会失效；原话与 AI 回复共用一张别名表，校验有效目标时会同时看两侧当前记录。
4. **先存别名再写语料**：别名先于语料写入磁盘；即使写语料时中断，旧库仍可用原编号直接查询。
5. 合并时若某工具旧库有记录但本次归零或暴跌超过 30%，不报错退出，而是保留旧记录并在 `ingest_health.json` 写入合并提示。只跑补充文档来源（`--sources web-notes`）不会覆盖原话来源体检。
6. 换电脑时要带上自己的数据目录。**从没采到过、源文件又已删除的内容，无法凭空恢复。**

---

## 接着进入三阶段蒸馏与渲染

管道跑完后，**报告、画像和页面不会自动改写**。继续按 `references/distill-report-protocol.md` 执行：

1. **Stage 1（`brief`）**：读 `materials_digest.md`、`stats_fingerprint.json`、`materials_ai_mirror.json`、`materials_insights.json` 等矿脉文件，按需用 `python scripts/wm.py ctx <msg_id 或 sid> <日期>` 核查上下文，写出 `data/profile/evidence_brief.md`，并过 `python scripts/check_quotes.py --strict data/profile/evidence_brief.md`。
2. **Stage 2（`distill` / `promises` / `insights`）**：分篇写作并写入 `data/report_evidence.json`（`sections` 正文 + `claims` 证据索引 + `ai_perspectives`）；补录或更新承诺走 `wm.py promise`，跨期反差账走 `wm.py insight`，复核旧账（已不再成立的改 `archived`）。
3. **Stage 3（`critic` / `render` / `self_check`）**：执行五刀毒舌审稿 → `python scripts/wm.py sync` 手动同步来龙去脉 → `python scripts/render.py all` 统一产出 `products/html/desk.html` → `python scripts/self_check.py --strict`。

---

## 2.0 手动增量同步 `wm.py sync`

- 命令：`python scripts/wm.py sync`（默认增量）或 `python scripts/wm.py sync --full`（全量重算）。
- **纯手动**：`wm.py sync` 是唯一会保存来龙去脉计算结果的入口；默认增量只重算有变动的事项（未变动沿用缓存），`--full` 全部重算；结果与同步水位写入 `data/chronicle_state.json`，用户已保存的纠错（`desk_overrides.json`）不会丢失。输出会显示重算件数、未变动件数与耗时。
- **绝不后台自动扫描**：不做定时轮询、不常驻监听、不在普通任务时自动同步；只在本机页面（`wm.py open`）手动点「立即同步变动」或命令行显式运行才执行。读取旧缓存时若发现原话、隐私规则或纠错有变，只在内存重算供展示，不改同步水位。
- 建议顺序：数据管道（或 `--merge`）跑完后先 `wm.py sync`（语料变化大或首次用 `--full`），再写/更新报告并 `render.py all`。
- 如用户建过本机语义索引（`data/chroma_index/` 存在），更新语料后可提醒跑 `python scripts/wm.py vec build --update` 补齐新话。

---

## 完整报告与网页交付（与更新共用）

首次初始化按上面三步写作完成后，还要完成以下交付：

1. **渲染与严格自检**：
   ```bash
   python scripts/wm.py sync
   python scripts/render.py all
   python scripts/self_check.py --strict
   ```
   任何失败项（引文不匹配、日期不符、JSON 错误、记录格式错误、隐私检查失败）都必须修完并重跑直至 **0 失败**；记录 `progress done render` 和 `self_check`。
2. **交付与当场纠错**：
   - 告诉用户唯一本地网页路径：`products/html/desk.html`（克莱因蓝双色「行动 ⇄ 复盘」双态单页），双击即可离线打开；想直接在页面里改计划或看结果，可运行 `python scripts/wm.py open [--port 0] [--no-browser]`（仅监听 `127.0.0.1`，默认自动开浏览器，`--port 0` 自动找空闲端口，`--no-browser` 只显示地址）。
   - 同步交代 03（承诺）和 04（你没看见的）的实际状态（有几条，或为何留空）。
   - 把报告里的一句话素描与核心发现念给用户听，请他当场挑错——他说不对的当场修改并重跑 `render.py all` + `self_check.py --strict`。
   - 收尾用一句话交代后续入口："以后随时可以让我翻旧话、更新报告并手动同步、记一条承诺或纠错来龙去脉、管理私人信箱与 AI 记忆卡，或者从公开层出一份能贴给别的 AI 的随身说明书。"
