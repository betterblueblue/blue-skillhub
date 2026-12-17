# 数据目录定位 · 不写死路径

> 本 skill 拷到任何机器都要能找到数据。脚本和 Agent 统一按下面顺序定位，找到第一个存在的就用。

## 定位顺序

1. **环境变量** `WORD_MIRROR_HOME`（显式指定，最优先）
2. **bind 指针** `~/.wordmirror/bind.json`（`python scripts/wm.py bind <数据根>` 写入）
3. `~/.wordmirror/`（默认数据根：`~/.wordmirror/data/`、`~/.wordmirror/products/`）
4. 仓库布局：从 skill 目录向上找祖先目录含 `data/corpus_dedup.jsonl` 或 `corpus_all.jsonl` 的目录
5. 都没有 → 默认 `~/.wordmirror/`，首次写入时自动创建

## 数据目录文件清单（都在 `<数据根>/data/` 下）

```text
# 管道产物（脚本生成）
corpus_all.jsonl            # 全量用户原话（未去重）
corpus_dedup.jsonl          # 去重后用户原话（主力）
ai_messages.jsonl           # AI 回复正文
sessions.jsonl              # 高信噪比会话卡（含起止日期与结论）
stats_wordfreq.json         # 通用动作参考词频
stats_agents.json           # 分工具基础统计
stats_fingerprint.json      # 个人表达指纹 + 月度活跃/工具迁移 + 注意力分布 + 工具画像
stalled_topics.json         # 搁置主题天数
materials_monthly.json      # 按月高信噪比原话与转向信号
materials_projects.json     # Top 主题早/中/晚三段演进线索
materials_decisions.json    # 降噪后的拍板决定 / 个人承诺候选 / 给 AI 立的规矩
materials_ai_mirror.json    # AI 评价用户的观察 + 用户纠正/反驳 AI 的回合
materials_insights.json     # 照见候选（说了没做/转向/归一化表达漂移/注意力落差/跨工具反差）
materials_digest.md         # 一页式矿脉总览地图（Stage 1 首读入口）
materials_capability.json   # 旧链路兼容输出（最小占位；实际矿脉见 materials_digest.md 等）
ingest_health.json          # 各工具采集体检报告（成功/失败/条数变化，供新鲜度对账）
progress.json               # 初始化/更新断点记录
chroma_index/               # 可选：本机向量索引

# 账本与私人记录（含原话与个人安排，属于私人记录，不进 Git 仓库）
promises.jsonl              # 全局承诺账本（走 wm.py promise）
user_writebacks.jsonl       # 显式确认过的事实/更正（走 wm.py wb）
themes.json                 # 成长主题定义（走 wm.py theme）
theme_links.jsonl           # 主题归类 / 排除 / 暂不归类记录（走 wm.py theme）
freeze_list.jsonl           # 封存停工单（走 wm.py freeze）
bets.jsonl                  # 方向验真卡（走 wm.py bet）

# 公开层与脱敏
layers/public.md            # 可对外分享的公开层（默认需用户维护）
layers/redact_list.json     # 私有脱敏词清单（绝不外传）

# Agent 蒸馏定稿（都在 data/profile/ 下）
profile/evidence_brief.md   # Stage 1 核真后的全报告证据底稿
profile/portrait.md         # 01 你是谁
profile/habits.md           # 合作规矩与个人表达指纹
profile/lines.md            # 02 那几条线（render.py 同步派生 lines.jsonl 供自检对账）
profile/noticed.md          # 04 你没看见的（深度发现）
profile/insights.jsonl      # 04 跨期挂着的反差账
profile/ai-eyes.md          # 05 AI 眼里的你
profile/timeline.md         # 06 这几个月
profile/note.md             # 首页「给现在的你」短笺
profile/mirror.md           # 历史兼容：旧版镜面精选；缺 eyes_script.json 的 mirror_quotes 时才读取
profile/eyes_script.json    # 沉浸页与首页回放的定制剧本（AI 群聊/聊天窗气泡/分区镜面/逐日高光）
```

首次成功提取时会自动按 `assets/layers/` 的空白模板补全 `data/layers/public.md` 和 `data/layers/redact_list.json`；已有文件不会被覆盖。上面的 `promises.jsonl`、`user_writebacks.jsonl`、`themes.json`、`theme_links.jsonl`、`freeze_list.jsonl`、`bets.jsonl` 都含私人记录，不进 Git 仓库，也不要提交到代码仓库。

## 项目层承诺账本

- `<当前项目目录>/.wordmirror/promises.jsonl`：记录你在该项目里亲口说要做的事。
- 账本含原话，可能涉及隐私，提醒用户在项目 `.gitignore` 加入 `.wordmirror/`。

## 跨平台差异

- Windows / macOS / Linux 均由脚本自动解析 `~` 与路径分隔符；数据根永远在用户数据目录，skill 包内零个人数据。
