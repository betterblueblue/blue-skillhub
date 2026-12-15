# -*- coding: utf-8 -*-
"""照见候选提取器（只产高信噪比线索，由 Agent 核实原话后筛选定稿）。

五类候选（全部给出客观数据与带日期原话，结论权归用户）：
  say_do         说了没做：open 承诺 >30 天未再提，或语料中 30 天前的个人承诺候选无后续推进
  flip           前后转向：同一主题生命周期内出现前期投入/肯定 vs 后期否定/改向/搁置（跨越 >=14 天）
  word_drift     表达漂移：基于个人高频短语，按每百句频次归一化对比最近月 vs 此前基线月（排除话量膨胀假阳性）
  attention_gap  注意力落差：前期高投入主题突然冷却，或活跃度出现断崖切换
  agent_contrast 跨工具反差：同一人在不同主力 AI 上字数/提问/口吻差异显著

输出: data/materials_insights.json
"""
import collections
import datetime
import json
import os
import re
import sys

import _common as common

DATA = common.DATA
TODAY = datetime.date.today()
TODAY8 = TODAY.strftime('%Y%m%d')

_cdp = os.path.join(DATA, 'corpus_dedup.jsonl')
rows, skipped = common.read_jsonl(_cdp)
if not rows:
    print('照见候选跳过（语料不存在、为空或全是坏行），正常退出。')
    sys.exit(0)
if skipped:
    print('警告：语料中有 %d 行坏行已跳过。' % skipped)
rows = [r for r in rows if r.get('msg') and common.valid_date(r.get('date', ''))]
rows.sort(key=lambda r: r['date'])
if not rows:
    print('照见候选跳过（没有带有效日期的语料行）。')
    sys.exit(0)

# 以语料最新日期作为基准日，兼容历史数据与离线回放
REF_DATE = datetime.date.fromisoformat(rows[-1]['date'])
FUNC = set(common.FUNC_WORDS)


def kw(text):
    """抽实体关键词，避开功能字粘连。"""
    seps = ('的了吗呢吧把给跟和与及或但而并只才又最太真挺还有点一下你我这那是说有'
            '干弄整来去到在上下，。！？、；：\u201c\u201d\u2018\u2019"\'（）()…~·|/\\ ')
    parts = re.split(r'[' + re.escape(seps) + r']+', text)
    out = []
    for p in parts:
        p = p.strip()
        if len(p) >= 2 and p not in FUNC:
            out.append(p)
    if not out:
        flat = re.sub(r'\s+', '', text)
        out = [flat[:6]] if flat else []
    return list(dict.fromkeys(out))


# 已结束的事只用来排除旧候选，不能作为新证据。
project = os.getcwd()
promises = common.read_all_promises(DATA, project, include_closed=False)
closed = [p for p in common.read_all_promises(DATA, project, include_closed=True)
          if p.get('status') in ('closed', 'dropped')]
wbs, replaced, _ = common.read_active_writebacks(DATA)
old_wbs, _ = common.read_jsonl(os.path.join(DATA, 'user_writebacks.jsonl')) if replaced else ([], 0)
retired = closed + [w for w in old_wbs if isinstance(w, dict) and w.get('id') in replaced]
active = common.read_active_insights(DATA)
history, _ = common.read_jsonl(os.path.join(DATA, 'profile', 'insights.jsonl'))
dismissed = [h for h in history if isinstance(h, dict) and h.get('status') in ('dismissed', 'archived')]


def clean(text):
    return re.sub(r'[^\w]+', '', str(text or '')).casefold()


retired_text = {clean(r.get(k)) for r in retired for k in ('text', 'msg', 'ref')
                if r.get(k) and r[k] != '用户当次确认'} - {''}
retired_ids = {r[k] for r in retired for k in ('id', 'msg_id') if r.get(k)}


def retired_item(row):
    if any(row.get(k) in retired_ids for k in ('msg_id', 'id', 'promise_id', 'writeback_id')):
        return True
    for key in ('msg', 'text', 'ref'):
        text = clean(row.get(key))
        if text and any(text == old or (min(len(text), len(old)) >= 2 and (old in text or text in old))
                        for old in retired_text):
            return True
    return False


# 同一条发现的日期跨度、序号会变化，不能只依赖生成当天的编号。
known_facts = {clean(h.get('fact')) for h in active + dismissed if h.get('fact')}
dismissed_ids = {h.get('id') for h in dismissed if h.get('id')}
rejected_evidence = collections.defaultdict(set)
rejected_ids = collections.defaultdict(set)
for h in dismissed:
    for e in h.get('evidence') or []:
        if not isinstance(e, dict):
            continue
        if e.get('msg'):
            rejected_evidence[h.get('type')].add((e.get('date'), clean(e['msg'])))
        if e.get('msg_id'):
            rejected_ids[h.get('type')].add(e['msg_id'])


def evidence_row(row, limit, src='corpus'):
    item = {'date': row['date'], 'msg': (row.get('msg') or row.get('text'))[:limit], 'src': src}
    for key in ('msg_id', 'agent', 'sid'):
        if row.get(key):
            item[key] = row[key]
    return item

rows = [r for r in rows if not retired_item(r)]


cands = []
seq = 0


def emit(type_, fact, evidence, confidence):
    global seq
    seq += 1
    candidate_id = 'gap-%s-%d' % (TODAY8, seq)
    if clean(fact) in known_facts or candidate_id in dismissed_ids:
        return
    rejected = rejected_evidence.get(type_, set()) | rejected_evidence.get(None, set())
    ids = rejected_ids.get(type_, set()) | rejected_ids.get(None, set())
    for e in evidence:
        text = clean(e['msg'])
        if e.get('msg_id') in ids or any(day in (None, e['date']) and old and
                                        (text.startswith(old) or old.startswith(text)) for day, old in rejected):
            return
    cands.append({
        'id': candidate_id,
        'type': type_,
        'fact': fact,
        'evidence': evidence,
        'confidence': confidence,
    })


# ---- 1. say_do：账本欠账 + 语料内个人承诺候选（解决首次初始化 promises 为空导致 0 候选的鸡生蛋问题）----
seen_saydo = set()
for scope, tag in [('global', 'promise:全局'), ('project', 'promise:项目')]:
    for o in promises:
        if o['_scope'] != scope or retired_item(o):
            continue
        d = o.get('date', '')
        if not common.valid_date(d):
            continue
        age = (REF_DATE - datetime.date.fromisoformat(d)).days
        if age <= 30:
            continue
        text = o.get('text', '')
        if not text:
            continue
        kws = kw(text)
        later = any(r['date'] > d and any(k in r.get('msg', '') for k in kws) for r in rows) \
            or any(w.get('date', '') > d and any(k in w.get('msg', '') for k in kws) for w in wbs)
        if later:
            continue
        seen_saydo.add(text[:20])
        emit('say_do', '%s 说要做「%s」，之后 %d 天再没提过。' % (d, text[:40], age),
             [evidence_row(o, len(text), tag)], 'high')

# 补充：扫描 materials_decisions.json 的个人承诺候选（首次初始化时尤其有用）
dec_p = os.path.join(DATA, 'materials_decisions.json')
if os.path.exists(dec_p):
    try:
        dec_obj = json.load(open(dec_p, encoding='utf-8'))
        commits = dec_obj.get('commitments', []) if isinstance(dec_obj, dict) else []
    except Exception:
        commits = []
    for c in commits:
        d = c.get('date', '')
        txt = c.get('text', '')
        if not common.valid_date(d) or not txt or txt[:20] in seen_saydo or retired_item(c):
            continue
        age = (REF_DATE - datetime.date.fromisoformat(d)).days
        if age <= 30:
            continue
        kws = kw(txt)
        if not kws:
            continue
        # 若 30 天内仍有提及则说明还在推进，不报沉默落差
        cutoff_30 = (REF_DATE - datetime.timedelta(days=30)).isoformat()
        recent_hit = any(r['date'] >= cutoff_30 and any(k in r.get('msg', '') for k in kws) for r in rows)
        if recent_hit:
            continue
        seen_saydo.add(txt[:20])
        emit('say_do', '%s 曾说「%s」，最近 30 天未见继续推进的记录。' % (d, txt[:45]),
             [evidence_row(c, len(txt))], 'mid')
        if len([x for x in cands if x['type'] == 'say_do']) >= 8:
            break

# ---- 2. flip：跨全时段立场/方向转向（不再只盯首尾两条 + 排除日常连接词）----
POS_RE = re.compile(r'(决定|准备|打算|开始做|必须|一定|重点|优先|用.{1,10}做|值得|看好|继续推)')
NEG_RE = re.compile(r'(改主意|推翻|反悔|重新考虑|撤回|取消|彻底放弃|放弃了|算了不|不做了|不再做|'
                    r'砍掉|停掉|换回|改用|换成|走不通|没必要|不值得|还是别|先暂停|弃坑)')

by_topic = collections.defaultdict(list)
for r in rows:
    t = common.topic(r)
    if t != '(none)' and not common.is_paste_or_code(r.get('msg', '')):
        by_topic[t].append(r)

for t, rs in by_topic.items():
    if len(rs) < 3:
        continue
    pos_hits = [r for r in rs if POS_RE.search(r['msg']) and len(r['msg']) <= 180]
    neg_hits = [r for r in rs if NEG_RE.search(r['msg']) and len(r['msg']) <= 180]
    if not pos_hits or not neg_hits:
        continue
    # 找跨度 >=14 天的一组“前肯定/推进 → 后转向/放弃”，或“前放弃 → 后重拾”
    best_pair = None
    for p_r in pos_hits[:6]:
        for n_r in reversed(neg_hits[-6:]):
            d1 = datetime.date.fromisoformat(p_r['date'])
            d2 = datetime.date.fromisoformat(n_r['date'])
            gap = abs((d2 - d1).days)
            if gap >= 14:
                pair = (p_r, n_r) if p_r['date'] <= n_r['date'] else (n_r, p_r)
                best_pair = (gap, pair)
                break
        if best_pair:
            break
    if best_pair:
        _, (r1, r2) = best_pair
        emit('flip', '主题「%s」在 %s 与 %s 之间出现明显转向线索（请回查上下文核实）。' % (t, r1['date'], r2['date']),
             [evidence_row(r1, 140), evidence_row(r2, 140)], 'mid')

# ---- 3. word_drift：归一化表达漂移（按每百句频次对比，消除话量膨胀假阳性）----
month_totals = collections.Counter(r['date'][:7] for r in rows)
months = [m for m, n in sorted(month_totals.items()) if n >= 15]
if len(months) >= 2:
    cur_m, prev_m = months[-1], months[-2]
    cur_total, prev_total = month_totals[cur_m], month_totals[prev_m]
    # 词表来源：优先使用用户本人高频表达指纹，补充少量决策/情绪信号词
    fp_p = os.path.join(DATA, 'stats_fingerprint.json')
    target_phrases = []
    if os.path.exists(fp_p):
        try:
            fp = json.load(open(fp_p, encoding='utf-8'))
            target_phrases = [p['phrase'] for p in fp.get('personal_phrases', [])[:25]]
        except Exception:
            pass
    for extra in ('放弃', '算了', '决定', '重构', '复盘', '纠结', '测试', '上线', '说人话'):
        if extra not in target_phrases:
            target_phrases.append(extra)

    cur_rows = [r for r in rows if r['date'].startswith(cur_m) and not common.is_paste_or_code(r['msg'])]
    prev_rows = [r for r in rows if r['date'].startswith(prev_m) and not common.is_paste_or_code(r['msg'])]
    for w in target_phrases:
        cur_n = sum(1 for r in cur_rows if w in r['msg'])
        prev_n = sum(1 for r in prev_rows if w in r['msg'])
        cur_rate = 100.0 * cur_n / max(1, cur_total)
        prev_rate = 100.0 * prev_n / max(1, prev_total)
        # 显著升温：本月至少 5 句且每百句频次 >= 上月 2 倍（或上月为 0）
        if cur_n >= 5 and ((prev_rate > 0 and cur_rate / prev_rate >= 2.0) or (prev_n == 0 and cur_rate >= 3.0)):
            ev = [evidence_row(r, 110)
                  for r in cur_rows if w in r['msg']][:2]
            emit('word_drift',
                 '「%s」在 %s 出现密度升至 %.1f 次/百句（%d 次），上月 %s 为 %.1f 次/百句（%d 次）。' % (
                     w, cur_m, cur_rate, cur_n, prev_m, prev_rate, prev_n),
                 ev, 'mid')

# ---- 4. attention_gap：全历史峰谷冷却（任意曾高占比主题在近期断崖冷却或归零，不再只盯最后两月）----
if len(months) >= 2:
    cur_m = months[-1]
    topic_by_month = collections.defaultdict(collections.Counter)
    for r in rows:
        t = common.topic(r)
        if t != '(none)':
            topic_by_month[t][r['date'][:7]] += 1
    for t, mc in topic_by_month.items():
        # 找该主题在历史非最近月里的峰值月
        hist = [(m, n, 100.0 * n / max(1, month_totals[m])) for m, n in mc.items() if m < cur_m]
        if not hist:
            continue
        peak_m, peak_n, peak_share = max(hist, key=lambda x: (x[1], x[2]))
        cur_n = mc.get(cur_m, 0)
        if peak_n >= 10 and peak_share >= 15.0 and cur_n <= max(1, peak_n * 0.1):
            t_rows = [r for r in rows if common.topic(r) == t and not common.is_paste_or_code(r['msg'])]
            ev = [evidence_row(r, 120) for r in t_rows[-2:]]
            emit('attention_gap',
                 '「%s」在峰值月 %s 占了你 %.0f%% 的对话（%d 条），到 %s 降到了 %d 条。' % (
                     t, peak_m, peak_share, peak_n, cur_m, cur_n),
                 ev, 'mid')

# ---- 5. agent_contrast：不同主力工具上的显著说话反差 ----
ag_p = os.path.join(DATA, 'stats_agents.json')
if os.path.exists(ag_p):
    try:
        ag = json.load(open(ag_p, encoding='utf-8'))
        mains = [(k, v) for k, v in ag.items() if v.get('msgs', 0) >= 15]
        if len(mains) >= 2:
            mains.sort(key=lambda kv: kv[1].get('median_len', 0))
            short_a, long_a = mains[0], mains[-1]
            sm = max(1, short_a[1].get('median_len', 1))
            lm = long_a[1].get('median_len', 1)
            if lm / sm >= 2.2:
                s_ex = next((r for r in rows if r['agent'] == short_a[0] and common.is_clean_utterance(r['msg'])), None)
                l_ex = next((r for r in rows if r['agent'] == long_a[0] and common.is_clean_utterance(r['msg']) and len(r['msg']) >= lm * 0.7), None)
                ev = []
                if s_ex:
                    ev.append(evidence_row(s_ex, 120, short_a[0]))
                if l_ex:
                    ev.append(evidence_row(l_ex, 120, long_a[0]))
                emit('agent_contrast',
                     '你在 %s 中位每句 %.0f 字，到了 %s 拉长到 %.0f 字（约 %.1f 倍）。' % (
                         short_a[0], sm, long_a[0], lm, lm / sm),
                     ev, 'mid')
    except Exception:
        pass

with open(os.path.join(DATA, 'materials_insights.json'), 'w', encoding='utf-8') as f:
    json.dump(cands, f, ensure_ascii=False, indent=1)
print('照见候选:', len(cands), '条')
for c in cands[:10]:
    print('  [%s/%s] %s' % (c['type'], c['confidence'], c['fact']))
