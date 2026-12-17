# 初始化与数据更新协议 · ingest

> 触发场景：用户说「初始化言镜 / 第一次设置 / 新机器」，或明确要求「更新数据 / 更新我的报告 / 情况过期了」。
> 原则：**skill 包出厂零用户数据**——所有原话、矿脉、报告与网页全部生成在用户本机数据目录（定位见 `references/data-locations.md`）。**按顺序逐步执行脚本**（去重必须在会话卡、统计与矿脉之前，避免重复计数）。

## 断点追踪

开始前先跑 `python scripts/wm.py progress`：
- 有未完成的一轮 → 询问用户是否接着上一步继续；
- 没有 → `python scripts/wm.py progress start` 开启新一轮。

每步完成后立刻记进度：`python scripts/wm.py progress done <步骤> --note "条数说明"`。
完整步骤顺序：`detect` → `extract_user` → `extract_ai` → `dedup` → `sessions` → `stats` → `materials` → `brief` → `distill` → `promises` → `insights` → `critic` → `render` → `self_check`。

---

## 第 1 步 · 探测与提取矿脉（脚本负责，无 LLM）

| 步 | 命令 | 做什么 | 核心产物（`data/`） |
|---|---|---|---|
| 1 | `python scripts/detect_agents.py` | 探测本机各 AI 存档 | 探测报告（找到哪些、跳过哪些） |
| 2 | `python scripts/extract_all.py [--merge]` | 提取用户原话 + 新鲜度对账（清理过旧工具缓存时加 `--merge` 保留旧库历史） | `corpus_all.jsonl` / `user_messages.jsonl` |
| 3 | `python scripts/extract_ai.py [--merge]` | 提取 AI 回复正文（同上，支持 `--merge` 无损合并历史） | `ai_messages.jsonl` |
| 4 | `python scripts/dedup.py` | 同工具同会话同日同文去重（保留跨日日期） | `corpus_dedup.jsonl` |
| 5 | `python scripts/build_session_cards.py` | 聚合成高信噪比会话卡 | `sessions.jsonl` |
| 6 | `python scripts/compute_stats.py` | 算个人表达指纹、月度热力与工具画像 | `stats_fingerprint.json` / `stats_agents.json` / `stats_wordfreq.json` / `stalled_topics.json` |
| 7 | `python scripts/distill_materials.py` 与 `python scripts/distill_insights.py` | 提炼高信噪比矿脉总览、AI 侧观察/纠错与事实反差候选 | `materials_digest.md` / `materials_monthly.json` / `materials_projects.json` / `materials_decisions.json` / `materials_ai_mirror.json` / `materials_insights.json` |

- 源文件和源数据库只读；脚本只读取本机存档，不修改原客户端数据。
- **依赖先静默探测再问**：DeepSeek Harness（`dsh`）与新版 Codex `.jsonl.zst` 压缩存档依赖 `zstandard`，先静默跑 `python -c "import zstandard"`，真没装才提示用户一次 `pip install zstandard`；语义索引先跑 `python scripts/vecsearch.py status`（或 `python scripts/wm.py vec status`），真没建才问。
- 如果本机一个 AI 存档都探测不到，诚实告诉用户"目前找不到本地 AI 对话存档，正常用一段时间 AI 再来"，直接结束。
- 首次成功提取会自动按 `assets/layers/` 补全 `data/layers/public.md` 和 `data/layers/redact_list.json` 空白模板（已有文件不覆盖）。
- 涉及大批量采集排查、存档格式核对与多工具语料翻查时，优先用高性价比长上下文模型（如 DeepSeek 类模型）执行，不必调用高成本旗舰模型。

### 采集体检与覆盖保护

- 默认全量提取时，用户发言与 AI 回复分开体检：某一侧旧库至少有 20 条、本次总数骤降超过 30%，就停止覆盖这一侧；某个工具的源目录还在、以前有记录却突然读到 0 条，或采集报错，也会保留旧文件。检查结果写在 `data/ingest_health.json`，脚本退出并保留旧语料。
- 先看输出里的异常原因；确认接受本次结果后才加 `--force` 重跑。

### 2.0 `--merge`：稳定指纹 + 别名防断链

清理过客户端缓存、或换电脑只想把新记录合进旧库时，用 `extract_all.py --merge` / `extract_ai.py --merge`：

1. **稳定指纹去重**：用户原话带稳定指纹 `msg_fp`（由来源工具、会话 sid、时间戳 ts 与归一化正文生成）。合并时按（工具、日期、会话、正文）并由 `msg_fp` 对齐去重；同一条目用新记录更新项目、日期和会话内顺序号，旧库独有的历史仍保留。
2. **主编号稳定**：同一条原话沿用首次保存的 `msg_id`；被合并、替换掉的旧编号写入 `data/msg_id_aliases.json`（旧号 → 主编号，多级别名沿链解析，最多 16 跳）。
3. **别名解析防断链**：`wm.py ctx`、`check_quotes.py`、`self_check.py`、阶段来信锚点、记忆卡来源、主题归类、反差账与纠错记录都经别名解析，旧编号不会失效；新采集的临时编号也不会占用另一条原话的历史别名。
4. **先存别名再写语料**：别名先于语料写入磁盘；即使写语料时中断，旧库仍可用原编号直接查询。
5. 合并时若某工具旧库有记录但本次归零或暴跌超过 30%，不报错退出，而是保留旧记录并在 `ingest_health.json` 写入合并提示。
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

## 第 2~6 步 · 首次初始化的完整交付（与更新共用）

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
   - 收尾用一句话交代后续入口："以后随时可以让我翻旧话、更新报告并手动同步、记一条承诺或纠错来龙去脉、管理阶段来信与 AI 记忆卡，或者从公开层出一份能贴给别的 AI 的随身说明书。"
