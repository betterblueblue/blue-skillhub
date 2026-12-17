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
user_messages.jsonl         # 2.0 用户原话主文件（extract_all.py 与 corpus_all.jsonl 同批写入）
corpus_all.jsonl            # 全量用户原话（未去重；兼容旧脚本）
corpus_dedup.jsonl          # 去重后用户原话（主力检索、引文核验与旧页面兼容）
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
materials_insights.json     # 事实反差候选（说了没做/转向/表达漂移/注意力落差/跨工具反差）
materials_digest.md         # 一页式矿脉总览（Stage 1 首读入口）
materials_capability.json   # 旧链路兼容输出（最小占位；实际矿脉见 materials_digest.md 等）
ingest_health.json          # 各工具采集体检报告（成功/失败/条数变化，供新鲜度对账）
progress.json               # 初始化/更新断点记录
msg_id_aliases.json         # 2.0 旧→新原话编号别名表（extract_all/extract_ai --merge 维护，绝不手删）
chronicle_state.json        # 2.0 来龙去脉同步缓存与水位（仅 wm.py sync 写入，含 stories/viewpoint_shifts/recipes/shelved_ideas）
chroma_index/               # 可选：本机向量索引

# 账本、纠错与私人记录（含原话与个人安排，属于私人记录，不进 Git 仓库）
promises.jsonl              # 全局承诺账本（走 wm.py promise）
user_writebacks.jsonl       # 显式确认的事实/决定/更正（走 wm.py wb）
themes.json                 # 成长主题定义（走 wm.py theme）
theme_links.jsonl           # 主题归类 / 排除 / 暂不归类记录（走 wm.py theme）
freeze_list.jsonl           # 封存停工单 / 暂缓清单（走 wm.py freeze）
bets.jsonl                  # 方向验真卡 / 当前计划（走 wm.py bet）
desk_overrides.json         # 2.0 永久纠错记录（走 wm.py story / shelved，含可撤销的操作日志）
memory_cards.json           # 2.0 分场景 AI 记忆卡（只存 general/coding/writing 私人场景）
letters_inbox.jsonl         # 2.0 阶段来信私人信箱（仅用户当次点头收藏）
report_evidence.json        # 2.0 报告分篇正文 + 证据索引（sections / claims / ai_perspectives）
profile/insights.jsonl      # 跨期反差账（走 wm.py insight）

# 公开层、记忆与脱敏
layers/public.md            # 独立只读公开名片（唯一对外取材来源；普通独立文件，不接受链接）
layers/redact_list.json     # 私有脱敏词清单（绝不外传）
privacy/exclude.json        # 可选：按工具或目录排除来源（agents / dirs）
privacy/redact.txt          # 可选：纯文本脱敏词，一行一个，# 开头为注释

# 旧版 Agent 蒸馏定稿（都在 data/profile/ 下；2.0 新报告正文以 report_evidence.json 为准，这些文件若存在仍会被引文核验与自检覆盖）
profile/evidence_brief.md   # Stage 1 核真后的全报告证据底稿
profile/portrait.md         # 01 你是谁
profile/habits.md           # 合作规矩与个人表达指纹
profile/lines.md            # 02 那几条线（render.py all 同步派生 lines.jsonl 供自检对账）
profile/noticed.md          # 04 你没看见的（深度发现）
profile/ai-eyes.md          # 05 AI 眼里的你
profile/timeline.md         # 06 这几个月
profile/note.md             # 首页「给现在的你」短笺
profile/mirror.md           # 历史兼容：旧版镜面精选；缺剧本时才读取
profile/eyes_script.json    # 旧版沉浸页剧本（仅当 report_evidence.json 没有 dialogues 时兼容读取）
```

**2.0 新增文件速查**

| 文件 | 谁写 | 用途 |
|---|---|---|
| `user_messages.jsonl` | `extract_all.py` | 2.0 原话读取主文件，与 `corpus_all.jsonl` 同批写入 |
| `msg_id_aliases.json` | `extract_all.py --merge` / `extract_ai.py --merge` | 旧编号指向主编号，保证引文、阶段来信锚点、记忆卡来源、纠错记录不断链 |
| `chronicle_state.json` | 仅 `wm.py sync [--full]` | 来龙去脉计算结果的缓存与同步水位，读取过期时只在内存重算、不改水位 |
| `desk_overrides.json` | `wm.py story` / `wm.py shelved` 或本机页面纠错 | 移出结果、改标题/总结、拆分/合并事项、做法反馈、搁置想法处理及撤销日志 |
| `memory_cards.json` | `wm.py memory` 或本机页面 | 分场景私人 AI 记忆卡；公开名片不在这里，只读 `layers/public.md` |
| `letters_inbox.jsonl` | `wm.py letter save/remove/restore/rebut` | 阶段来信私人信箱，含原话锚点与反驳记录，绝不进公开名片 |
| `report_evidence.json` | Agent 按 `references/distill-report-protocol.md` 写入 | 2.0 报告分篇自然语言正文 + 证据索引 `claims` + `ai_perspectives` |

首次成功提取时会自动按 `assets/layers/` 的空白模板补全 `data/layers/public.md` 和 `data/layers/redact_list.json`；已有文件不会被覆盖。上面的承诺、事实、主题、封存、方向、纠错、记忆卡、阶段来信、报告证据、反差账与脱敏清单都含私人记录，不进 Git 仓库，也不要提交到代码仓库。

## 产物目录

- `<数据根>/products/html/desk.html`：2.0 唯一统一单页（克莱因蓝双色「行动 ⇄ 复盘」双态），由 `python scripts/render.py all`（或 `render.py desk`）生成。

## 项目层承诺账本

- `<当前项目目录>/.wordmirror/promises.jsonl`：记录你在该项目里亲口说要做的事。
- 账本含原话，可能涉及隐私，提醒用户在项目 `.gitignore` 加入 `.wordmirror/`。

## 跨平台差异

- Windows / macOS / Linux 均由脚本自动解析 `~` 与路径分隔符；数据根永远在用户数据目录，skill 包内零个人数据。
