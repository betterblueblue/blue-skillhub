# 数据提取与矿脉更新协议 · "更新数据 / 更新我的报告"

> 触发场景：首次初始化，或用户明确要求更新语料和报告。
> 原则：**按顺序逐步执行脚本**（去重必须在会话卡、统计与矿脉之前，避免重复计数）。

## 断点追踪

开始前先跑 `python scripts/wm.py progress`：
- 有未完成的一轮 → 询问用户是否接着做；
- 没有 → `python scripts/wm.py progress start`。

每步完成后立刻记进度：`python scripts/wm.py progress done <步骤> --note "条数说明"`。
完整步骤顺序：`detect` → `extract_user` → `extract_ai` → `dedup` → `sessions` → `stats` → `materials` → `brief` → `distill` → `promises` → `insights` → `critic` → `render` → `self_check`。

## 数据管道 7 步（脚本负责，无 LLM）

| 步 | 命令 | 做什么 | 核心产物（`data/`） |
|---|---|---|---|
| 1 | `python scripts/detect_agents.py` | 探测本机各 AI 存档 | 探测报告（找到哪些、跳过哪些） |
| 2 | `python scripts/extract_all.py [--merge]` | 提取用户原话 + 新鲜度对账（清理过旧工具缓存时加 `--merge` 保留旧库历史） | `corpus_all.jsonl` |
| 3 | `python scripts/extract_ai.py [--merge]` | 提取 AI 回复正文（同上，支持 `--merge` 无损合并历史） | `ai_messages.jsonl` |
| 4 | `python scripts/dedup.py` | 同日同文去重（保留跨日日期） | `corpus_dedup.jsonl` |
| 5 | `python scripts/build_session_cards.py` | 聚合成高信噪比会话卡 | `sessions.jsonl` |
| 6 | `python scripts/compute_stats.py` | 算个人表达指纹、月度热力与工具画像 | `stats_fingerprint.json` / `stats_agents.json` / `stats_wordfreq.json` / `stalled_topics.json` |
| 7 | `python scripts/distill_materials.py` 与 `python scripts/distill_insights.py` | 提炼高信噪比矿脉总览、AI 侧观察/纠错与 5 类照见候选 | `materials_digest.md` / `materials_monthly.json` / `materials_projects.json` / `materials_decisions.json` / `materials_ai_mirror.json` / `materials_insights.json` |

## 接着进入三阶段蒸馏与渲染

管道跑完后，**报告、画像和沉浸页剧本不会自动改写**。继续按 `references/distill-report-protocol.md` 执行：
1. **Stage 1（`brief`）**：读 `materials_digest.md` 等矿脉文件 + 按需核查上下文，更新 `data/profile/evidence_brief.md`，并过 `python scripts/check_quotes.py --strict data/profile/evidence_brief.md`；
2. **Stage 2（`distill` / `promises` / `insights`）**：分批刷新各节 MD 与 `eyes_script.json`，复核 `insights.jsonl` 旧账（已不再成立的改 `archived`）；
3. **Stage 3（`critic` / `render` / `self_check`）**：执行五刀毒舌审稿 → `python scripts/render.py all` → `python scripts/self_check.py --strict`。

## 注意事项

1. 每步观察输出条数与 `data/ingest_health.json`：若默认全量提取较上次暴跌超过 30%，脚本会自动停止覆盖并退出 2；若只是清理过旧工具本机缓存、希望保留历史，可改用 `--merge` 无损增量合并。
2. 涉及大批量采集排查、存档格式核对与多工具语料翻查时，优先使用高性价比长上下文模型（如 DeepSeek 类模型）执行，不必调用高成本旗舰模型。
3. DeepSeek Harness（`dsh`）与新版 Codex `.jsonl.zst` 压缩存档提取依赖 `zstandard`：先静默跑 `python -c "import zstandard"`，缺失时才提示用户一次 `pip install zstandard`。
4. 如用户建过本机语义索引（`data/chroma_index/` 存在），更新语料后可提醒跑 `python scripts/wm.py vec build --update` 补齐新话。
