# -*- coding: utf-8 -*-
"""高信噪比矿脉提取器：把几万条原始对话浓缩成给 Agent 深度蒸馏用的结构化矿脉与总览。

输出：
  data/materials_monthly.json     按月高信噪比原话与转向信号（不再只给首尾 80 字）
  data/materials_projects.json    Top 主题早/中/晚三段演进线索
  data/materials_decisions.json   降噪后的三类线索：decisions（方向拍板）/ commitments（个人承诺）/ principles（给 AI 立的规矩）
  data/materials_ai_mirror.json   AI 侧预筛：AI 评价用户的段落 + 用户反驳/纠正 AI 的对话回合
  data/materials_capability.json  兼容输出（保留结构，供旧链路不报错）
  data/materials_digest.md        一页式矿脉地图（供 Agent 在 Stage 1 先看清全貌，再按需回查原话）
"""
import collections
import json
import os
import re

import _common as common

DATA = common.DATA

rows, skipped = common.read_jsonl(os.path.join(DATA, 'corpus_dedup.jsonl'))
if skipped:
    print('警告：用户语料中有 %d 行坏行已跳过。' % skipped)
rows = [r for r in rows if r.get('msg') and r.get('date')]
rows.sort(key=lambda r: r['date'])

ai_rows, ai_skipped = common.read_jsonl(os.path.join(DATA, 'ai_messages.jsonl'))
if ai_skipped:
    print('警告：AI 语料中有 %d 行坏行已跳过。' % ai_skipped)

NOISE = re.compile(r'^\[|^PS |^http|^Use |^Base dir|^#\d|^\{|```')

# 代码微指令排除词：过滤掉"我先改个按钮/就用这个函数"这类开发操作噪声
MICRO_CODE_RE = re.compile(
    r'(?:按钮|样式|颜色|字号|边距|像素|报错|日志|变量|函数|接口|字段|参数|导入|依赖|'
    r'测试跑|提交|推送|git|commit|push|css|div|json|sql|bug|lint|build|npm|pip)',
    re.I
)

# 高信息密度思考/判断/转向/原则信号词（用于打分，优先把最有血肉的话推到前排）
HIGH_SIGNAL_RE = re.compile(
    r'(我觉得|我发现|我决定|我打算|我准备|其实我|说白了|本质上|核心问题|真正想要|'
    r'别再|不要给我|说人话|别附和|直接说|太啰嗦|重新想|想明白|想不通|纠结|卡住|'
    r'放弃|不做了|收尾|转型|换方向|先暂停|重来|优先级|最重要|受不了|烦死了|还是得|'
    r'以后一律|以后都|定下来|拍板|说实话|回头看|反思|复盘|教训|踩坑|'
    r'内测|公测|发版|上线|发布了|试用了|反馈|里程碑|第一个版本|跑出来了)'
)

MILESTONE_RE = re.compile(r'(内测|公测|上线|发版|发布了|试用了|反馈|里程碑|回头看|收线|彻底砍掉|跑出来了)')

DECISION_RE = re.compile(
    r'(我决定|拍板|就这么定了|定了用|决定走|决定换|还是算了|彻底放弃|不做了|不再做|'
    r'不迁了|先收线|转向|改走|换成|以后都|以后一律|从今天起|彻底砍掉|优先级调)'
)

COMMIT_RE = re.compile(
    r'(我要在.{1,12}(?:前|之前|内)|我要开始|我准备开始|我打算|我准备做|我要做|'
    r'下周去|下周.{0,4}(?:修完|发|开始|做|重)|这个月要|月底前|每天.{1,8}|每周.{1,8}|'
    r'一定要把|计划把|准备把|打算把|回头我要|抽空把|尽快把|重启)'
)

PRINCIPLE_RE = re.compile(
    r'(说人话|别附和|不要附和|别拍马屁|别给我|别乱改|别自作主张|先说结论|结论先行|'
    r'不要解释|别啰嗦|少废话|别扯|直接给|给我证据|别编|别猜|不许|禁止|规矩|以后.{0,6}不要|'
    r'别老是|每次都|你能不能别|别动不动)'
)

USER_CORRECT_RE = re.compile(
    r'(不对|不是这个意思|你理解错了|你搞错了|看错了|说错了|答非所问|跑偏了|'
    r'别瞎猜|你没看懂|我没让你|不要自己改|别自作主张|别附和|你又|胡说|编的吧|'
    r'不是要你|方向错了|理解反了)'
)
# 排除普通润色/翻译/起标题请求误进"AI 看错了"纠错池
NON_CORRECTION_RE = re.compile(r'(润色|顺一顺|翻译|起.{0,4}标题|更新日志|草稿)')

AI_OBSERVE_RE = re.compile(
    r'(你的(?:风格|习惯|特点|倾向|模式|优势|盲区|表达|节奏|工作方式)|'
    r'从你的(?:提问|原话|历史|对话|表述)|你(?:一直|往往|倾向于|习惯于|特别在意|很看重|其实更)|'
    r'看得出来你|观察到你|你在这方面|你对.{1,10}的要求很高|你给人的感觉)'
)


def _clean_text(msg):
    return common.strip_invisible(msg).replace('\n', ' ')


def signal_score(r):
    """给用户消息做信息密度打分：越高越像真实想法、决定、转向、原则或鲜明表达。"""
    raw = r.get('msg', '')
    if common.is_filler(raw) or common.is_paste_or_code(raw):
        return -10.0
    m = _clean_text(raw)
    if NOISE.match(m):
        return -10.0
    L = len(m)
    if L < 8 or L > 320:
        return -5.0
    score = 0.0
    # 黄金长度区：16-140 字最容易是完整有张力的人话
    if 16 <= L <= 140:
        score += 3.0
    elif 8 <= L < 16:
        score += 1.0
    else:
        score += 1.5
    if '我' in m:
        score += 1.5
    hits = len(HIGH_SIGNAL_RE.findall(m))
    score += hits * 3.2
    if PRINCIPLE_RE.search(m):
        score += 3.0
    if DECISION_RE.search(m):
        score += 2.8
    if MILESTONE_RE.search(m):
        score += 4.2
    if '？' in m or '?' in m:
        score += 0.6
    # 轻微降权纯工程细碎操作句（不直接删除，只是把更有思考密度的放前面）
    if MICRO_CODE_RE.search(m) and hits == 0:
        score -= 2.0
    if re.search(r'[\\/{}<>`=]|https?:', m):
        score -= 2.5
    return score


def pack_row(r, limit=180):
    return {
        'date': r.get('date', ''),
        'agent': r.get('agent', ''),
        'proj': common.topic(r),
        'sid': (r.get('sid') or '')[:16],
        'msg': _clean_text(r.get('msg', ''))[:limit],
    }


def pick_diverse(rs, k=10, limit=180):
    """从一组消息中按信息密度选 top-k，强制分散在不同日期和内容前缀，防止同一天刷屏。"""
    scored = []
    for r in rs:
        sc = signal_score(r)
        if sc > -4.0:
            scored.append((sc, r))
    scored.sort(key=lambda x: (-x[0], x[1].get('date', '')))
    picked, seen_prefix, day_cnt = [], set(), collections.Counter()
    for sc, r in scored:
        txt = _clean_text(r.get('msg', ''))
        pfx = txt[:24]
        d = r.get('date', '')
        if pfx in seen_prefix:
            continue
        if day_cnt[d] >= 2 and len(scored) > k * 2:
            continue
        seen_prefix.add(pfx)
        day_cnt[d] += 1
        picked.append(pack_row(r, limit=limit))
        if len(picked) >= k:
            break
    picked.sort(key=lambda x: x['date'])
    return picked


def sents(msg):
    return [s.strip() for s in re.split(r'[。！？\n]', msg) if 6 <= len(s.strip()) <= 160]


# ---- 1. 降噪后的三类关键句：decisions / commitments / principles ----
decisions, commitments, principles = [], [], []
d_seen, c_seen, p_seen = set(), set(), set()

for r in rows:
    raw = r.get('msg', '')
    if common.is_paste_or_code(raw) or common.is_filler(raw):
        continue
    for s in sents(raw):
        if NOISE.match(s):
            continue
        key = s[:25]
        is_micro = bool(MICRO_CODE_RE.search(s)) and len(s) < 30
        if DECISION_RE.search(s) and not is_micro and key not in d_seen:
            d_seen.add(key)
            decisions.append({
                'date': r['date'], 'agent': r['agent'],
                'proj': common.topic(r), 'sid': (r.get('sid') or '')[:16], 'text': s
            })
        if COMMIT_RE.search(s) and not is_micro and '要不要' not in s and '如果' not in s and key not in c_seen:
            c_seen.add(key)
            commitments.append({
                'date': r['date'], 'agent': r['agent'],
                'proj': common.topic(r), 'sid': (r.get('sid') or '')[:16], 'text': s
            })
        if PRINCIPLE_RE.search(s) and key not in p_seen:
            p_seen.add(key)
            principles.append({
                'date': r['date'], 'agent': r['agent'],
                'proj': common.topic(r), 'sid': (r.get('sid') or '')[:16], 'text': s
            })

# 输出结构兼容：同时保留扁平列表读取习惯与结构化分组（以 dict 存储三类 + total，或检查旧测试）
# 注意：tests/test_pipeline.py 只验证 JSON 可解析，其余代码按 dict/list 读取
dec_payload = {
    'decisions': decisions[:120],
    'commitments': commitments[:80],
    'principles': principles[:100],
}
with open(os.path.join(DATA, 'materials_decisions.json'), 'w', encoding='utf-8') as f:
    json.dump(dec_payload, f, ensure_ascii=False, indent=1)
print('降噪线索 -> 拍板决定: %d · 个人承诺候选: %d · 给 AI 立规矩: %d' % (
    len(decisions), len(commitments), len(principles)))

# ---- 2. 兼容文件 materials_capability.json（最小保留，防止旧引用报错）----
with open(os.path.join(DATA, 'materials_capability.json'), 'w', encoding='utf-8') as f:
    json.dump({'stuck': [], 'confident': [], 'note': '已由 materials_digest.md 与 materials_ai_mirror.json 替代'}, f, ensure_ascii=False, indent=1)

# ---- 3. 月度高信噪比矿脉 ----
months = collections.defaultdict(list)
for r in rows:
    if len(r['date']) >= 7:
        months[r['date'][:7]].append(r)

monthly = {}
for m, rs in sorted(months.items()):
    top_topics = [(t, n) for t, n in collections.Counter(common.topic(r) for r in rs).most_common(5) if t != '(none)'][:4]
    top_agents = collections.Counter(r['agent'] for r in rs).most_common(4)
    high_sig = pick_diverse(rs, k=10, limit=180)
    turns = [pack_row(r, limit=160) for r in rs if not common.is_paste_or_code(r.get('msg', '')) and DECISION_RE.search(r.get('msg', ''))][:5]
    monthly[m] = {
        'n': len(rs),
        'active_days': len({r['date'] for r in rs}),
        'top_topics': top_topics,
        'top_agents': top_agents,
        'high_signal_msgs': high_sig,
        'turning_signals': turns,
    }
with open(os.path.join(DATA, 'materials_monthly.json'), 'w', encoding='utf-8') as f:
    json.dump(monthly, f, ensure_ascii=False, indent=1)
print('月度矿脉:', len(monthly), '个月')

# ---- 4. 主题早/中/晚三段演进线索 ----
proj_cards = collections.defaultdict(list)
for r in rows:
    t = common.topic(r)
    if t != '(none)':
        proj_cards[t].append(r)

genes = {}
for t, rs in sorted(proj_cards.items(), key=lambda x: -len(x[1]))[:15]:
    rs.sort(key=lambda r: r['date'])
    L = len(rs)
    if L <= 6:
        early, mid, late = pick_diverse(rs, k=3), [], []
    else:
        c1, c2 = max(1, L // 3), max(2, 2 * L // 3)
        early = pick_diverse(rs[:c1], k=3)
        mid = pick_diverse(rs[c1:c2], k=3)
        late = pick_diverse(rs[c2:], k=3)
        # 近况保底：确保该主题最晚的 1 条实质非口水/非粘贴原话不会因高分日常请求被挤掉
        latest_real = next((r for r in reversed(rs[c2:]) if signal_score(r) >= 2.0), None)
        if latest_real:
            lp = pack_row(latest_real)
            if all(x['msg'] != lp['msg'] for x in late):
                late = (late[:2] + [lp]) if len(late) >= 3 else (late + [lp])
                late.sort(key=lambda x: x['date'])
    m_dist = collections.Counter(r['date'][:7] for r in rs if len(r['date']) >= 7)
    genes[t] = {
        'n': L,
        'span': '%s ~ %s' % (rs[0]['date'], rs[-1]['date']),
        'active_months': dict(sorted(m_dist.items())),
        'agents': dict(collections.Counter(r['agent'] for r in rs).most_common(4)),
        'early': early,
        'mid': mid,
        'late': late,
    }
with open(os.path.join(DATA, 'materials_projects.json'), 'w', encoding='utf-8') as f:
    json.dump(genes, f, ensure_ascii=False, indent=1)
print('主题三段线索:', len(genes), '个主题')

# ---- 5. AI 侧预筛：AI 对用户的观察 + 用户纠正/反驳 AI 回合 ----
ai_observations = []
ai_obs_seen = set()
for r in ai_rows:
    msg = _clean_text(r.get('msg', ''))
    if not msg or len(msg) < 20:
        continue
    m = AI_OBSERVE_RE.search(msg)
    if not m:
        continue
    # 截取命中词前后 140 字作为干净上下文
    st = max(0, m.start() - 40)
    ed = min(len(msg), m.end() + 140)
    snippet = msg[st:ed].strip()
    key = snippet[:28]
    if key in ai_obs_seen:
        continue
    ai_obs_seen.add(key)
    ai_observations.append({
        'date': r.get('date', ''),
        'agent': r.get('agent', ''),
        'proj': common.topic(r),
        'sid': (r.get('sid') or '')[:16],
        'snippet': snippet,
    })
ai_observations.sort(key=lambda x: x['date'], reverse=True)

# 用户反驳/纠正 AI 回合：按 (agent, sid) 关联最近的 AI 回复（带上下文），方便验证"AI 看错过你"
ai_by_sess = collections.defaultdict(list)
for r in ai_rows:
    ai_by_sess[(r.get('agent', ''), r.get('sid') or '')].append(r)

ai_corrections = []
corr_seen = set()
for r in rows:
    raw = r.get('msg', '')
    if common.is_paste_or_code(raw) or len(raw) > 220:
        continue
    txt = _clean_text(raw)
    if not USER_CORRECT_RE.search(txt) or NON_CORRECTION_RE.search(txt):
        continue
    key = (r.get('agent', ''), txt[:24])
    if key in corr_seen:
        continue
    corr_seen.add(key)
    # 只关联同会话、日期相同或早 1 天的 AI 回复作线索；找不到就不硬塞无关首条
    sess_ais = ai_by_sess.get((r.get('agent', ''), r.get('sid') or ''), [])
    ai_ctx = ''
    r_dt = r.get('date', '')
    for ar in reversed(sess_ais):
        a_dt = ar.get('date', '')
        if a_dt and r_dt and a_dt == r_dt:
            ai_ctx = _clean_text(ar.get('msg', ''))[:200]
            break
    ai_corrections.append({
        'date': r_dt,
        'agent': r.get('agent', ''),
        'proj': common.topic(r),
        'sid': (r.get('sid') or '')[:16],
        'user_msg': txt[:180],
        'same_session_ai_clue': ai_ctx,
        'ai_context': ai_ctx,  # 兼容字段，仅同会话线索，写报告前须用 wm.py ctx 核对轮次
    })

# 优先保留确实配到同日同会话 AI 线索的高纯度纠错回合，单边无对照项靠后排
ai_corrections.sort(key=lambda x: (0 if x['same_session_ai_clue'] else 1, x['date']), reverse=False)
paired_corr = [x for x in ai_corrections if x['same_session_ai_clue']]
unpaired_corr = [x for x in ai_corrections if not x['same_session_ai_clue']]
ai_corrections = paired_corr[:45] + unpaired_corr[:15]

ai_mirror = {
    'ai_observations': ai_observations[:50],
    'ai_corrections': ai_corrections[:60],
}
with open(os.path.join(DATA, 'materials_ai_mirror.json'), 'w', encoding='utf-8') as f:
    json.dump(ai_mirror, f, ensure_ascii=False, indent=1)
print('AI 侧预筛 -> AI 评价观察: %d · 用户纠错/反驳回合: %d' % (
    len(ai_observations), len(ai_corrections)))

# ---- 6. 一页式矿脉总览 materials_digest.md（供 Agent 在 Stage 1 全局鸟瞰）----
fp_p = os.path.join(DATA, 'stats_fingerprint.json')
fp = {}
if os.path.exists(fp_p):
    try:
        fp = json.load(open(fp_p, encoding='utf-8'))
    except Exception:
        fp = {}

md = ['# 言镜矿脉总览（自动浓缩索引，写作前请按需用 wm.py ctx 回查上下文）', '']
if rows:
    md.append('> 总原话：%d 条 · 时间跨度：%s ~ %s · 覆盖 %d 个 AI 工具' % (
        len(rows), rows[0]['date'], rows[-1]['date'], len({r['agent'] for r in rows})))
    md.append('')

# 工具分布与反差
ap = fp.get('agent_profiles') or {}
if ap:
    md.append('## 1. 各 AI 工具反差速览')
    for a, v in ap.items():
        md.append('- **%s**：%d 条（%s ~ %s，活跃 %d 天）· 中位 %d 字 · 短指令 %.0f%% · 提问 %.0f%% · 常干：%s · 高频词：%s' % (
            a, v.get('msgs', 0), v.get('first_date', ''), v.get('last_date', ''), v.get('active_days', 0),
            v.get('median_len', 0), v.get('short_per_100', 0), v.get('question_pct', 0),
            '/'.join(t for t, _ in v.get('top_projects', [])) or '杂项',
            '、'.join(v.get('top_phrases', [])[:5]) or '无'))
    md.append('')

# 个人高频表达指纹
phrases = fp.get('personal_phrases') or []
if phrases:
    md.append('## 2. 个人高频表达指纹（非固定词表，按跨天/跨会话挖掘）')
    for p in phrases[:15]:
        ex = p['examples'][0] if p.get('examples') else None
        ex_str = ' ｜ 例：%s「%s」' % (ex['date'], ex['msg'][:50]) if ex else ''
        md.append('- **%s**：%d 次（跨 %d 天 / %d 会话，%s ~ %s）%s' % (
            p['phrase'], p['count'], p['days'], p['sessions'], p['first'], p['last'], ex_str))
    md.append('')

# 注意力分布与主题演进
if genes:
    md.append('## 3. 主要线索与早/中/晚演进（Top 10）')
    for t, g in list(genes.items())[:10]:
        md.append('### %s（%d 条 · %s）' % (t, g['n'], g['span']))
        for label, key in (('起点', 'early'), ('中段', 'mid'), ('近况', 'late')):
            for item in g.get(key, [])[:2]:
                md.append('- [%s] %s (%s, sid:%s) 「%s」' % (
                    label, item['date'], item['agent'], item['sid'], item['msg'][:100]))
    md.append('')

# 月度高信噪比脉络
if monthly:
    md.append('## 4. 按月高信噪比原话精选')
    for m, v in monthly.items():
        tops = ', '.join('%s(%d)' % kv for kv in v['top_topics'][:3]) or '无目录主题'
        ags = ', '.join('%s(%d)' % kv for kv in v['top_agents'][:2])
        md.append('### %s（%d 条 · %d 天 · 主力 %s · 热点 %s）' % (m, v['n'], v['active_days'], ags, tops))
        for item in v['high_signal_msgs'][:5]:
            md.append('- %s (%s, %s, sid:%s) 「%s」' % (
                item['date'], item['agent'], item['proj'], item['sid'], item['msg'][:110]))
    md.append('')

# 给 AI 立过的规矩
if principles:
    md.append('## 5. 给 AI 立过的规矩 / 脾气原话（精选）')
    for item in principles[:20]:
        md.append('- %s (%s, sid:%s) 「%s」' % (item['date'], item['agent'], item['sid'], item['text'][:110]))
    md.append('')

# 拍板决定 & 个人承诺候选
if decisions or commitments:
    md.append('## 6. 拍板决定与个人承诺线索（需核实上下文）')
    for item in decisions[:15]:
        md.append('- [决定] %s (%s, %s, sid:%s) 「%s」' % (item['date'], item['agent'], item['proj'], item['sid'], item['text'][:100]))
    for item in commitments[:15]:
        md.append('- [承诺候选] %s (%s, %s, sid:%s) 「%s」' % (item['date'], item['agent'], item['proj'], item['sid'], item['text'][:100]))
    md.append('')

# AI 眼里的你：观察 + 纠错
if ai_observations or ai_corrections:
    md.append('## 7. AI 侧观察与被你纠正的瞬间')
    for item in ai_observations[:12]:
        md.append('- [AI 观察] %s (%s, sid:%s) 「%s」' % (item['date'], item['agent'], item['sid'], item['snippet'][:120]))
    for item in ai_corrections[:12]:
        ai_part = (' ｜ 同会话AI线索：「%s」' % item['ai_context'][:80]) if item['ai_context'] else ' ｜ （无同日AI线索，请按需查上下文）'
        md.append('- [纠错线索] %s (%s, sid:%s) 你说「%s」%s' % (
            item['date'], item['agent'], item['sid'], item['user_msg'][:90], ai_part))
    md.append('')

with open(os.path.join(DATA, 'materials_digest.md'), 'w', encoding='utf-8') as f:
    f.write('\n'.join(md))

print('\n输出矿脉文件与总览 → data/materials_*.json & data/materials_digest.md')
print('提示：以上均为高信噪比线索索引；写报告前先建 evidence_brief.md 并按需用 wm.py ctx 核实上下文。')
