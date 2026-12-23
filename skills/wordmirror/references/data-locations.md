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
ingest_health.json          # 各工具采集体检报告（发现文件数/成功条数/跳过文件与跳过会话原因/各来源起止日期/条数变化，供新鲜度对账；--sources web-notes 只更新 web-notes 字段）
progress.json               # 初始化/更新断点记录
msg_id_aliases.json         # 2.0 旧→新原话编号别名表（extract_all/extract_ai 的普通采集和 --merge 共同维护并压缩有效链，绝不手删）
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
letters_inbox.jsonl         # 年度朋友长信与阶段来信共用的私人信箱（仅当次读完点头收藏）
report_evidence.json        # 2.0 报告分篇正文 + 证据索引（sections / claims / ai_perspectives）
profile/insights.jsonl      # 跨期反差账（走 wm.py insight）

# 可选扩展：网页版助手记忆（<数据根>/imports/，目录为空或不存在时静默跳过）
imports/exports/            # 通道 A：ChatGPT / Claude 官方导出的 ZIP 或 conversations.json（也可直接放 imports/ 根目录）
imports/web-notes/          # 通道 B：网页 AI 按 wm.py web-prompt 生成的结构化补充文档（.md / .json / .txt），只作第三方转述参考，绝不写入原话；imports 只读当前数据根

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
| `msg_id_aliases.json` | `extract_all.py` / `extract_ai.py`（普通采集与 `--merge` 都维护） | 旧编号指向实际存在的主编号并压缩别名链，保证引文、两类来信的锚点、记忆卡来源、纠错记录不断链 |
| `chronicle_state.json` | 仅 `wm.py sync [--full]` | 来龙去脉计算结果的缓存与同步水位，读取过期时只在内存重算、不改水位 |
| `desk_overrides.json` | `wm.py story` / `wm.py shelved` 或本机页面纠错 | 移出结果、改标题/总结、拆分/合并事项、做法反馈、搁置想法处理及撤销日志 |
| `memory_cards.json` | `wm.py memory` 或本机页面 | 分场景私人 AI 记忆卡；公开名片不在这里，只读 `layers/public.md` |
| `letters_inbox.jsonl` | `wm.py letter save/remove/restore/rebut`，本机页面也可反驳、移出及撤销移出 | 私人信箱，保留原话锚点和反驳。公开名片不读此文件 |
| `report_evidence.json` | Agent 按 `references/distill-report-protocol.md` 写入 | 2.0 报告分篇自然语言正文 + 证据索引 `claims` + `ai_perspectives` |
| `imports/exports/*` | 用户手动放入官方导出 | 可选：`chatgpt-export` / `claude-export` 来源读取，按一等真实原话进入 `user_messages.jsonl` / `ai_messages.jsonl` |
| `imports/web-notes/*.md|*.json|*.txt` | 用户把 `wm.py web-prompt` 提示词发给网页 AI 后保存回来 | 可选：`letter pack` 的 `web_supplements` 独立板块，证据等级为「网页助手补充记述」，绝不写入原话；提示词正文不含本机绝对路径，保存目录由 CLI 外围提示 |

首次成功提取时会自动按 `assets/layers/` 的空白模板补全 `data/layers/public.md` 和 `data/layers/redact_list.json`；已有文件不会被覆盖。上面的承诺、事实、主题、封存、方向、纠错、记忆卡、私人信箱、报告证据、反差账与脱敏清单都含私人记录，不进 Git 仓库。

## 信箱里保存什么

`data/letters_inbox.jsonl` 每行一封信。可选字段 `kind` 只接受 `annual`（年度朋友长信）和 `stage`（阶段来信）；旧记录缺少该字段时按 `stage` 读取，无需改文件。写信时传过范围（`--year` 或 `--from/--to`）会保存可选的 `scope`（如 `{"year": 2025}` 或 `{"from": ..., "to": ...}`），`verify_saved_letters()` 与 `self_check --scope letter` 会自动沿用该范围复验，旧信缺 `scope` 继续兼容。其余字段包括 `letter_id`、`title`、`date`、`body`、`anchors`、`rebuttals`、`archived`、`saved_at`、`op_id` 和 `ops`。`date` 是写信日，每个锚点用 `quote` 和 `msg_id` 定位原话；读取信箱时每个锚点会尽力补齐 `tool`、`date`、`date_confidence`（旧信缺字段时补空串，日期按统一本地日期口径），供本机版与离线版弹窗顶部显示来源工具与日期（估算日期显示为“约 YYYY-MM-DD”）。移出只改变 `archived` 状态并记下操作，原文仍保留。

`wm.py letter pack` 只读整理材料，`wm.py letter verify` 只核验，不会新增来信。用户当次读完明确同意收藏后才运行 `wm.py letter save`。年度信要显式传 `--kind annual`，多段正文用 `--body-file`，完整示例见[信箱命令](writeback-protocol.md)。收藏后用 `python scripts/self_check.py --strict --scope letter` 核验所有未移出的来信，无需报告文件。

## 产物目录

- `<数据根>/products/html/desk.html` 是克莱因蓝「行动 ⇄ 复盘」双态单页，由 `python scripts/render.py all` 或 `python scripts/render.py desk` 生成。有可见收藏就会带上信件，首屏「读收藏的信」直达精装信纸。离线页属于私人档案，移出或收藏信件后需重新生成，已另存的副本不会改变；`self_check.py --strict --scope letter` 在离线页存在时会先校验 `DESK_DATA` 是对象，再逐封比对离线页内嵌信件与当前信箱未移出可见信件脱敏后的 `(title, date, body)`，不只是比封数，改完信箱忘了重渲染或塞占位信都会直接报错。

## 项目层承诺账本

- `<当前项目目录>/.wordmirror/promises.jsonl`：记录你在该项目里亲口说要做的事。
- 账本含原话，可能涉及隐私，提醒用户在项目 `.gitignore` 加入 `.wordmirror/`。

## 跨平台差异

- Windows / macOS / Linux 均由脚本自动解析 `~` 与路径分隔符；数据根永远在用户数据目录，skill 包内零个人数据。
