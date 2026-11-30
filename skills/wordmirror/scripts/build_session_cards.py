# -*- coding: utf-8 -*-
"""会话卡生成器：user 语料 + ai 语料 -> 每会话一张高信噪比卡 data/sessions.jsonl
卡结构: {sid, agent, date, end_date, proj, user_summary, ai_conclusion, n_user, n_ai}"""
import collections
import json
import os
import re

import _common as common

WORK = common.DATA
users, user_skipped = common.read_jsonl(os.path.join(WORK, 'corpus_dedup.jsonl'))
ais, ai_skipped = common.read_jsonl(os.path.join(WORK, 'ai_messages.jsonl'))
if user_skipped or ai_skipped:
    print('警告：语料坏行已跳过（用户 %d，AI %d）。' % (user_skipped, ai_skipped))

# 按 (agent, sid) 聚合，保留起止日期
sessions = {}
for r in users:
    k = (r['agent'], r.get('sid') or '')
    d = r.get('date', '')
    s = sessions.setdefault(k, {
        'users': [],
        'ais': [],
        'proj': r.get('proj', ''),
        'date': d,
        'end_date': d,
    })
    s['users'].append(r.get('msg', ''))
    if d:
        if not s['date'] or d < s['date']:
            s['date'] = d
        if not s['end_date'] or d > s['end_date']:
            s['end_date'] = d
    if not s['proj'] and r.get('proj'):
        s['proj'] = r.get('proj', '')

for r in ais:
    k = (r['agent'], r.get('sid') or '')
    if k in sessions:
        sessions[k]['ais'].append(r.get('msg', ''))


def summarize_user(msgs):
    """挑前 3 条有实质内容（非纯口水、非整段粘贴）的用户消息拼成会话摘要。"""
    good, fallback = [], []
    for raw in msgs:
        m = common.strip_invisible(raw).replace('\n', ' ')
        if len(m) < 4:
            continue
        if len(fallback) < 2:
            fallback.append(m[:120])
        if common.is_filler(m) or common.is_paste_or_code(m):
            continue
        good.append(m[:140])
        if len(good) >= 3:
            break
    chosen = good or fallback
    return ' / '.join(chosen)


def pick_ai(msgs):
    """优先取会话后半段最后一条非纯代码块的实质回复作为结论（通常是总结而非中间贴代码）。"""
    if not msgs:
        return ''
    for raw in reversed(msgs):
        m = re.sub(r'\s+', ' ', raw or '').strip()
        if len(m) >= 30 and not m.startswith('```'):
            return m[:360]
    best = max(msgs, key=len)
    return re.sub(r'\s+', ' ', best).strip()[:360]


cards = []
for (agent, sid), s in sessions.items():
    u_msgs = s['users']
    # 单条消息但足够实质（>=20 字且非纯粘贴）也保留，避免漏掉单轮深问
    if len(u_msgs) < 2 and not any(len(common.strip_invisible(m)) >= 20 and not common.is_paste_or_code(m) for m in u_msgs):
        continue
    ai_msgs = s.get('ais', [])
    cards.append({
        'agent': agent,
        'sid': sid[:16],
        'date': s['date'],
        'end_date': s['end_date'],
        'proj': common.topic({'proj': s['proj']}),
        'n_user': len(u_msgs),
        'n_ai': len(ai_msgs),
        'user_summary': summarize_user(u_msgs),
        'ai_conclusion': pick_ai(ai_msgs),
    })

cards.sort(key=lambda c: (c['date'] or '', -(c['n_user'] + c['n_ai'])))
os.makedirs(WORK, exist_ok=True)
with open(os.path.join(WORK, 'sessions.jsonl'), 'w', encoding='utf-8') as f:
    for c in cards:
        f.write(json.dumps(c, ensure_ascii=False) + '\n')

print('会话卡总数:', len(cards))
print('按 agent:', dict(collections.Counter(c['agent'] for c in cards)))
print('有 AI 结论的卡:', sum(1 for c in cards if c['ai_conclusion']))
