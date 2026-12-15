# 初始化协议 · 第一次使用 / 新机器

> 触发场景：用户明确说“初始化言镜 / 初始化 wordmirror / 第一次设置”。
> 原则：**skill 包出厂零用户数据**——所有原话、矿脉、报告与网页全部生成在用户本机数据目录（定位见 `references/data-locations.md`）。

## 断点追踪

开始前先跑 `python scripts/wm.py progress`：
- 若有未完成的一轮 → 询问用户是否接着上一步继续；
- 若没有 → `python scripts/wm.py progress start` 开启新一轮，每完成一步即 `wm.py progress done <步骤> --note "摘要"`。

---

## 完整六步（不要跳步，不要一遍草率填表）

### 第 1 步 · 探测与提取矿脉（脚本管道）

按 `references/ingest-protocol.md` 顺序跑完 8 个数据脚本（`detect` → `extract_all` → `extract_ai` → `dedup` → `build_session_cards` → `compute_stats` → `distill_materials` + `distill_insights`）。

- 依赖先静默探测再问：例如 `dsh` 先跑 `python -c "import zstandard"`，真没装才问用户一次要不要装；向量搜索引先跑 `python scripts/vecsearch.py status`，真没建才问。
- 如果本机一个 AI 存档都探测不到，诚实告诉用户“目前找不到本地 AI 对话存档，正常用一段时间 AI 再来”，直接结束。
- 首次成功提取会自动按 `assets/layers/` 补全 `data/layers/` 下的 `public.md` 和 `redact_list.json` 空白模板（已有文件不覆盖）。
- 采集若出现某工具报错、条数从有到 0 或总条数较上次暴跌超过 30%，提取脚本会报错退出并保护旧语料文件不覆盖；先看输出里的异常原因，确认接受本次结果后才加 `--force` 重跑。

### 第 2 步 · Stage 1：建《证据底稿》并严格核真

按 `references/distill-prompts.md` 的 Stage 1 执行：
- 通读 `data/materials_digest.md`、`data/stats_fingerprint.json`、`data/materials_ai_mirror.json`、`data/materials_insights.json`；
- 按需查 `sessions.jsonl` 并用 `python scripts/wm.py ctx <sid> <日期>` 核对实体归属；
- 写出 `data/profile/evidence_brief.md`；
- **运行 `python scripts/check_quotes.py --strict data/profile/evidence_brief.md`**，确保 0 条无法验证或日期不符，记录 `wm.py progress done brief`。

### 第 3 步 · Stage 2：分两批精写报告与沉浸页剧本

按 `references/distill-prompts.md` 的 Stage 2 执行（互不重叠分工见 `references/distill-report-protocol.md`）：

- **批次 A**：写 `portrait.md`、`habits.md`、`lines.md`、`timeline.md`；
- **批次 B**：写 `noticed.md`、`ai-eyes.md`、`note.md`、定制沉浸页剧本 `eyes_script.json`；
- **承诺与跨期照见**：
  - 从 `evidence_brief.md` 中筛选真正清晰的个人承诺（排除代码微指令和犹豫），用 `python scripts/wm.py promise add "..." --date 原始日期 --proj 项目 --ref "原话" --agent 工具名` 写入账本（没有就坦诚告知用户为空，不硬凑）；
  - 从照见候选筛选真正需要跨期跟踪的硬落差写入 `data/profile/insights.jsonl`（不与 `noticed.md` 重复；没有就说明为空）。
- 记录 `wm.py progress done distill`、`promises`、`insights`。

### 第 4 步 · Stage 3：毒舌审稿（Critic Pass）

停下来对照 `references/distill-report-protocol.md` 的「五刀毒舌审稿」逐一复查所有刚写好的文件：
- 删掉所有“换个程序员也成立”的通用废话；
- 消除跨节车轱辘话与原话过度重复；
- 检查 `eyes_script.json` 群聊剧本有没有真实反差梗且绝无隐私项目名泄露；
- 核对全篇统一第二人称「你」与渲染格式约定。
- 修改完毕后记录 `wm.py progress done critic`。

### 第 5 步 · 渲染与严格自检

```bash
python scripts/render.py all
python scripts/self_check.py --strict
```

- 如有任何失败项（引文不匹配、日期不符、线标题未解析、JSON 错误），必须修完并重跑直至 **0 失败**。
- 记录 `wm.py progress done render` 和 `self_check`。

### 第 6 步 · 交付与当场纠错

1. 告诉用户两张本地网页的路径：`products/html/index.html`（六节回望报告）与 `products/html/ai-eyes.html`（沉浸故事页），双击即可离线打开；
2. 同步交代 03（承诺）和 04（你没看见的）的实际状态（有几条，或为何留空）；
3. 把 `portrait.md` 一句话素描与 `noticed.md` 核心发现念给用户听，请他当场挑错——他说不对的当场修改并重新 `render.py all`；
4. 收尾用一句话告知用户后续玩法：“以后随时可以让我翻旧话、更新报告、记一条承诺，或者从公开层出一份能贴给别的 AI 的随身说明书。”
