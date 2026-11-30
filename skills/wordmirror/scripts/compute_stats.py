# -*- coding: utf-8 -*-
"""数字底座与个人语言指纹计算器。
输出：
  data/stats_wordfreq.json     通用动作/领域词频（兼容旧口径）
  data/stats_agents.json       分工具基础统计
  data/stalled_topics.json     搁置主题（距今未动天数）
  data/stats_fingerprint.json  个人表达指纹 + 月度热力/工具迁移 + 注意力分布 + 工具画像差异
"""
import collections
import datetime
import json
import os
import statistics
import sys

import _common as common

DATA = common.DATA
TODAY = datetime.date.today().isoformat()

rows, skipped = common.read_jsonl(os.path.join(DATA, 'corpus_dedup.jsonl'))
if skipped:
    print('警告：语料中有 %d 行坏行已跳过。' % skipped)
rows = [r for r in rows if r.get('msg')]
rows.sort(key=lambda r: r.get('date', ''))

if not rows:
    print('语料为空：corpus_dedup.jsonl 里一条话都没有。')
    print('先按 references/ingest-protocol.md 提取存档，再跑统计。')
    sys.exit(1)

print('=' * 60)
print('数字底座 · 生成于 %s · 语料 %d 条' % (TODAY, len(rows)))
print('=' * 60)

# 1. 通用参考词频（向后兼容）
freq = {w: sum(m['msg'].count(w) for m in rows) for w in common.WORDS}
with open(os.path.join(DATA, 'stats_wordfreq.json'), 'w', encoding='utf-8') as f:
    json.dump(freq, f, ensure_ascii=False, indent=1)

# 2. 个人高频表达指纹（从用户本人语料动态挖掘，不依赖写死词表）
personal_phrases = common.extract_personal_phrases(rows, top_n=30)
print('\n[1] 个人表达指纹（top 10，跨天复现）')
for p in personal_phrases[:10]:
    print('  %4d次 (%2d天/%2d会话)  %s' % (p['count'], p['days'], p['sessions'], p['phrase']))

# 3. 消息长度分布
lens = [len(m['msg']) for m in rows]
print('\n[2] 消息长度分布')
print('  中位数 %d · 平均 %d · 最长 %d' % (statistics.median(lens), statistics.mean(lens), max(lens)))
print('  <=20字: %d (%.0f%%) · 21-150字: %d (%.0f%%) · >150字: %d (%.0f%%)' % (
    sum(1 for l in lens if l <= 20), 100 * sum(1 for l in lens if l <= 20) / len(lens),
    sum(1 for l in lens if 20 < l <= 150), 100 * sum(1 for l in lens if 20 < l <= 150) / len(lens),
    sum(1 for l in lens if l > 150), 100 * sum(1 for l in lens if l > 150) / len(lens)))

# 4. 分 agent 特征（含时间跨度、风格指标、工具专属高频短语）
print('\n[3] 分 agent 特征')
by_agent = collections.defaultdict(list)
for r in rows:
    by_agent[r['agent']].append(r)

agent_stats = {}
agent_profiles = {}
for a, ms in sorted(by_agent.items(), key=lambda x: -len(x[1])):
    alens = [len(m['msg']) for m in ms]
    dates = sorted(m['date'] for m in ms if m.get('date'))
    top_proj = [(t, n) for t, n in collections.Counter(common.topic(m) for m in ms).most_common(5) if t != '(none)'][:3]
    if not top_proj:
        top_proj = collections.Counter(common.topic(m) for m in ms).most_common(3)
    s = {
        'msgs': len(ms),
        'median_len': statistics.median(alens),
        'long_per_100': round(100 * sum(1 for l in alens if l > 200) / len(ms), 1),
        'short_per_100': round(100 * sum(1 for l in alens if l <= 20) / len(ms), 1),
        'thanks_per_100': round(100 * sum(m['msg'].count('谢谢') for m in ms) / len(ms), 1),
        'question_pct': round(100 * sum(('？' in m['msg'] or '?' in m['msg']) for m in ms) / len(ms), 1),
        'top_projects': top_proj,
    }
    agent_stats[a] = s
    ap = dict(s)
    ap['first_date'] = dates[0] if dates else ''
    ap['last_date'] = dates[-1] if dates else ''
    ap['active_days'] = len(set(dates))
    ap['top_phrases'] = [p['phrase'] for p in common.extract_personal_phrases(ms, top_n=6, min_count=2, min_days=1)]
    agent_profiles[a] = ap
    print('  %-13s %5d条 (%s~%s) 中位%3d字 短%.0f%% 问%.0f%%' % (
        a, s['msgs'], ap['first_date'], ap['last_date'], s['median_len'], s['short_per_100'], s['question_pct']))

with open(os.path.join(DATA, 'stats_agents.json'), 'w', encoding='utf-8') as f:
    json.dump(agent_stats, f, ensure_ascii=False, indent=1)

# 5. 月度活跃度与工具迁移矩阵
months_rows = collections.defaultdict(list)
for r in rows:
    if r.get('date') and len(r['date']) >= 7:
        months_rows[r['date'][:7]].append(r)

monthly_activity = {}
print('\n[4] 月度活跃度与主力工具')
for m in sorted(months_rows):
    rs = months_rows[m]
    days = {r['date'] for r in rs if r.get('date')}
    ag_top = collections.Counter(r['agent'] for r in rs).most_common(3)
    tp_top = [(t, n) for t, n in collections.Counter(common.topic(r) for r in rs).most_common(5) if t != '(none)'][:3]
    mlens = [len(r['msg']) for r in rs]
    monthly_activity[m] = {
        'msgs': len(rs),
        'active_days': len(days),
        'median_len': statistics.median(mlens),
        'short_pct': round(100 * sum(1 for l in mlens if l <= 20) / len(rs), 1),
        'long_pct': round(100 * sum(1 for l in mlens if l > 150) / len(rs), 1),
        'top_agents': ag_top,
        'top_topics': tp_top,
    }
    print('  %s | %4d 条 (%2d天) | 主力: %s | 主题: %s' % (
        m, len(rs), len(days),
        ', '.join('%s(%d)' % kv for kv in ag_top[:2]),
        ', '.join('%s(%d)' % kv for kv in tp_top[:3]) or '(无目录名)'))

# 6. 注意力分布（按主题统计占比、活跃跨度与冷热趋势）
topic_rows = collections.defaultdict(list)
for r in rows:
    t = common.topic(r)
    if t != '(none)':
        topic_rows[t].append(r)

total_n = len(rows)
sorted_months = sorted(months_rows)
last_month = sorted_months[-1] if sorted_months else ''
prev_month = sorted_months[-2] if len(sorted_months) >= 2 else ''
attention_distribution = []
for t, rs in sorted(topic_rows.items(), key=lambda x: -len(x[1]))[:20]:
    dates = sorted(r['date'] for r in rs if r.get('date'))
    m_counts = collections.Counter(d[:7] for d in dates)
    cur_n = m_counts.get(last_month, 0)
    prv_n = m_counts.get(prev_month, 0)
    attention_distribution.append({
        'topic': t,
        'msgs': len(rs),
        'share_pct': round(100 * len(rs) / total_n, 1),
        'first': dates[0] if dates else '',
        'last': dates[-1] if dates else '',
        'active_months': len(m_counts),
        'last_month_msgs': cur_n,
        'prev_month_msgs': prv_n,
        'monthly': dict(sorted(m_counts.items())),
    })

# 7. 搁置主题（以语料最新日期或今天两者较晚者为基准，避免历史回放误判）
valid_dates = [r['date'] for r in rows if common.valid_date(r.get('date', ''))]
ref_date_str = max(valid_dates) if valid_dates else TODAY
ref_date = datetime.date.fromisoformat(ref_date_str)
recent_cutoff = (ref_date - datetime.timedelta(days=180)).isoformat()
last = {}
for r in rows:
    d = r.get('date', '')
    if not common.valid_date(d) or d < recent_cutoff:
        continue
    c = common.topic(r)
    if c == '(none)':
        continue
    if c not in last or d > last[c]:
        last[c] = d

stalled = []
for c, d in last.items():
    gap = max(0, (ref_date - datetime.date.fromisoformat(d)).days)
    stalled.append({'gap': gap, 'topic': c, 'last': d})
stalled.sort(key=lambda x: -x['gap'])
with open(os.path.join(DATA, 'stalled_topics.json'), 'w', encoding='utf-8') as f:
    json.dump(stalled, f, ensure_ascii=False, indent=1)

fingerprint = {
    'generated_at': TODAY,
    'total_msgs': total_n,
    'span': [valid_dates[0], valid_dates[-1]] if valid_dates else ['', ''],
    'personal_phrases': personal_phrases,
    'monthly_activity': monthly_activity,
    'attention_distribution': attention_distribution,
    'agent_profiles': agent_profiles,
}
with open(os.path.join(DATA, 'stats_fingerprint.json'), 'w', encoding='utf-8') as f:
    json.dump(fingerprint, f, ensure_ascii=False, indent=1)

print('\n输出: stats_wordfreq.json / stats_agents.json / stalled_topics.json / stats_fingerprint.json → data/')
