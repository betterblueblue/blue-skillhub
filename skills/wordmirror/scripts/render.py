# -*- coding: utf-8 -*-
"""言镜生成网页：把 data 里的内容变成离线网页。
样式在 ../assets/templates/，数据在数据目录。

用法：
    python render.py all             # 工作台、文字档案和沉浸故事页
    python render.py desk            # 仅生成工作台（html/desk.html）
    python render.py tracker         # 已并入统一页 03 节，只打印提示
    python render.py monthly         # 已并入统一页 06 节，只打印提示
"""
import base64
import collections
import datetime
import html as H
import json
import os
import random
import re
import sys
import urllib.parse
from contextvars import ContextVar
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _common as common
import _privacy
import _registry
import wm  # 复用数据定位：wm.DATA / wm.PRODUCTS

valid_date = common.valid_date

# 请求可以来自不同的数据目录，不能临时改动 wm.DATA 或共用上一位读者的语料。
_data = ContextVar('render_data')
_project = ContextVar('render_project')
_eye_cache = ContextVar('render_eye_cache', default=None)
_privacy_filter = ContextVar('render_privacy_filter', default=None)


def _data_dir():
    return _data.get(wm.DATA)


def build_archive_page(data_dir, project_dir=None, eyes=False, policy=None):
    filters = _privacy_filter.set(policy)
    root = _data.set(data_dir)
    project = _project.set(project_dir)
    cache = _eye_cache.set(None)
    try:
        return build_ai_eyes_page() if eyes else build_unified()
    finally:
        _privacy_filter.reset(filters)
        _eye_cache.reset(cache)
        _project.reset(project)
        _data.reset(root)


TPL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'assets', 'templates')
ASSETS = os.path.dirname(TPL)
OUT = os.path.join(wm.PRODUCTS, 'html')
SHELL = open(os.path.join(TPL, 'read_shell.html'), encoding='utf-8').read()


def load_json(p):
    with open(p, encoding='utf-8') as f:
        return json.load(f)


def load_jsonl(name):
    return load_jsonl_path(os.path.join(_data_dir(), name))


def load_jsonl_path(p):
    rows, _ = common.read_jsonl(p)
    policy = _privacy_filter.get()
    return [row for row in rows if isinstance(row, dict) and policy.allowed(row)] if policy else rows


def _load_eyes_script():
    """读取 Agent 产出的沉浸页定制剧本 profile/eyes_script.json，缺失或损坏时静默回退为空字典。"""
    p = os.path.join(_data_dir(), 'profile', 'eyes_script.json')
    if not os.path.isfile(p):
        return {}
    try:
        obj = load_json(p)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def render_unified(title, hero, body, rail, footnote=''):
    """v7 组装：单页壳。占位符 __HERO__ / __BODY__ / __RAIL__ / __FOOTNOTE__。"""
    return (SHELL.replace('<a class="nav-cta"', '<a href="desk.html">行动复盘</a><a class="nav-cta"', 1)
                 .replace('__TITLE__', H.escape(title))
                 .replace('__HERO__', hero)
                 .replace('__BODY__', body)
                 .replace('__RAIL__', rail)
                 .replace('__FOOTNOTE__', H.escape(footnote)))


# 六节的锚点/眉标/标题/副题（全文统一第二人称「你」）
SECTIONS = [
    ('sec-portrait',  '01 · 你是谁',    '你是谁，怎么跟你共事', '不是简历，也不是标签：只把你说过的话里显出来的脾气、红线和合作方式摆上台面。'),
    ('sec-lines',     '02 · 那几条线',  '那几条线，各自走到了哪', '把真正占你精力的主线一条条摊开：怎么起的、哪里拐的、现在停在哪。状态写在标题里。'),
    ('sec-promises',  '03 · 说话算数',  '说过要做的事，后来都去了哪里', '这里不替你打分，只把你亲口说过要做的事放回来，看它们后来停在哪里。'),
    ('sec-insights',  '04 · 你没看见的', '这几件，你可能没看见', '只摆有原话撑着的事实反差、注意力变化和重复模式，结论留给你自己下。'),
    ('sec-ai-eyes',   '05 · AI 眼里的你', 'AI 眼里的你', '你在不同工具里的样子，和这些 AI 对你说过的话、看错过你的地方，都摆在这节。'),
    ('sec-wrapped',   '06 · 这几个月',  '走过的这几个月，你是怎么过的', '页首是最近一段的对账，往回一路走到开始的地方，只把转向、坚持和停下来的时刻重新摆出来。'),
]


def section(sid, eyebrow, title, sub, content):
    """v7 节：眉标 + 节标题 + 一句副题 + 内容。奇偶节灰/白大色块交替。"""
    idx = next(i for i, s in enumerate(SECTIONS) if s[0] == sid)
    tone = 'tone-gray' if idx % 2 == 0 else 'tone-white'
    head = ['<section id="%s" class="sec %s reveal">' % (sid, tone),
            '<div class="sec-eyebrow">%s</div>' % H.escape(eyebrow),
            '<h2>%s</h2>' % inline(title)]
    if sub:
        head.append('<p class="section-lead">%s</p>' % inline(sub))
    head.append(content)
    head.append('</section>')
    return '\n'.join(head)


def inline(s):
    """支持 **加粗**、`行内代码`、*斜体*，并做 HTML 转义。"""
    s = H.escape(s)
    s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
    s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
    s = re.sub(r'(?<!\*)\*([^*\n]+?)\*(?!\*)', r'<em>\1</em>', s)
    return s


# 带日期原话的合法写法（与 check_quotes.py 统一口径）
_QUOTE_PATTERNS = [
    (re.compile(r'「([^」]+)」[（(]\s*(\d{4}-\d{2}-\d{2})(?:\s*[，,]\s*([^」）)]+))?\s*[）)]'),
     lambda m: (m.group(2), m.group(1), (m.group(3) or '').strip())),
    (re.compile(r'[（(]\s*「([^」]+)」\s*[，,]\s*(\d{4}-\d{2}-\d{2})\s*[）)]'),
     lambda m: (m.group(2), m.group(1), '')),
    (re.compile(r'(\d{4}-\d{2}-\d{2})(?:\s*(?:你说|\([^)\n]{1,30}\)|（[^）\n]{1,30}）))?\s*「([^」]+)」'),
     lambda m: (m.group(1), m.group(2), '')),
]


def _extract_quotes(line):
    """一行里抽出带日期的原话，返回 ([(日期, 原话, 来源)...], 剩下的话)。"""
    quotes = []
    for pat, grab in _QUOTE_PATTERNS:
        line = pat.sub(lambda m: (quotes.append(grab(m)), '')[1], line)
    return quotes, line.strip()


# 整行证据引文：如 `- 2026-07-28 你说「原话」` / `- 2026-07-28 「原话」` / `「原话」（2026-07-28）`
_LINE_QUOTE_PREFIX_RE = re.compile(r'^-?\s*(\d{4}-\d{2}-\d{2})\s*(?:你说\s*)?「([^」]+)」(.*)$')
_LINE_QUOTE_SUFFIX_RE = re.compile(r'^-?\s*「([^」]+)」[（(]\s*(\d{4}-\d{2}-\d{2})(?:\s*[，,]\s*([^）)]+))?\s*[）)](.*)$')


def _try_quote_card(ln):
    """将整行带日期的原话证据渲染成清爽的引文块，避免在 noticed.md / note.md 里干瘪挤成普通列表项。"""
    s = ln.strip()
    m1 = _LINE_QUOTE_PREFIX_RE.match(s)
    if m1:
        dt, q, tail = m1.group(1), m1.group(2), m1.group(3).strip(' 。；;—-')
        extra = (' · ' + H.escape(tail)) if tail else ''
        return ('<div class="quote"><span class="q-eyebrow">%s · 你当时这样说%s</span>'
                '<span class="q-text">「%s」</span></div>' % (H.escape(dt), extra, H.escape(q)))
    m2 = _LINE_QUOTE_SUFFIX_RE.match(s)
    if m2:
        q, dt, src, tail = m2.group(1), m2.group(2), (m2.group(3) or '').strip(), m2.group(4).strip(' 。；;—-')
        tag = src or '你当时这样说'
        extra = (' · ' + H.escape(tail)) if tail else ''
        return ('<div class="quote"><span class="q-eyebrow">%s · %s%s</span>'
                '<span class="q-text">「%s」</span></div>' % (H.escape(dt), H.escape(tag), extra, H.escape(q)))
    return None


def render_markdown(md):
    """通用 Markdown 子集渲染：##/###/表格/有序无序列表/引文块/段落。"""
    lines = md.splitlines()
    out, i = [], 0
    while i < len(lines):
        ln = lines[i]
        st = ln.strip()
        if not st or st.startswith('<!--') or st == '---':
            i += 1
            continue
        if ln.startswith('# ') and not ln.startswith('## '):
            i += 1
            continue
        if ln.startswith('## '):
            out.append('<h3>%s</h3>' % inline(ln[3:]))
        elif ln.startswith('### '):
            out.append('<h4>%s</h4>' % inline(ln[4:]))
        elif ln.startswith('> ') and not (ln.startswith('> 数据源') or ln.startswith('> 这些结论来自') or ln.startswith('> 更新于')):
            out.append('<p><strong>%s</strong></p>' % inline(ln[2:]))
        elif ln.startswith('|') and i + 1 < len(lines) and re.match(r'^\|[\s\-:|]+\|$', lines[i + 1]):
            rows = []
            j = i
            while j < len(lines) and lines[j].startswith('|'):
                rows.append([c.strip() for c in lines[j].strip('|').split('|')])
                j += 1
            head, body_rows = rows[0], rows[2:]
            out.append('<table><tr>%s</tr>' % ''.join('<th>%s</th>' % inline(c) for c in head))
            for r in body_rows:
                cells = []
                for k, c in enumerate(r):
                    if k == 0 and re.match(r'\d{4}-\d{2}', c):
                        cells.append('<td class="mono">%s</td>' % H.escape(c))
                    else:
                        cells.append('<td>%s</td>' % inline(c))
                out.append('<tr>%s</tr>' % ''.join(cells))
            out.append('</table>')
            i = j - 1
        elif re.match(r'^\d+\. ', ln):
            out.append('<ol>')
            while i < len(lines) and re.match(r'^\d+\. ', lines[i]):
                out.append('<li>%s</li>' % inline(re.sub(r'^\d+\. ', '', lines[i])))
                i += 1
            out.append('</ol>')
            continue
        elif _try_quote_card(ln):
            out.append(_try_quote_card(ln))
        elif ln.startswith('- '):
            out.append('<ul>')
            while i < len(lines) and lines[i].startswith('- ') and not _try_quote_card(lines[i]):
                out.append('<li>%s</li>' % inline(lines[i][2:]))
                i += 1
            out.append('</ul>')
            continue
        else:
            out.append('<p>%s</p>' % inline(st))
        i += 1
    return '\n'.join(out)


def load_insights():
    """读照见定稿 insights.jsonl，容忍缺失/坏行。"""
    p = os.path.join(_data_dir(), 'profile', 'insights.jsonl')
    rows, _ = common.read_jsonl(p)
    return rows


def load_visible_insights():
    """只取值得展示的发现：active 与 confirmed；用户否认的 dismissed 和 archived 不进网页。"""
    rows = common.read_active_insights(_data_dir())
    policy = _privacy_filter.get()
    return policy.clean(rows) if policy else rows


INSIGHT_TYPE = {
    'say_do': '说了没做',
    'recur': '反复提没下文',
    'flip': '前后反差',
    'word_drift': '表达变化',
    'attention_gap': '注意力落差',
    'agent_contrast': '换工具换说法',
    'pattern': '重复模式',
}
INSIGHT_STATUS = {'active': '挂着待看', 'confirmed': '你认了', 'dismissed': '你否了', 'archived': '已归档'}


def insight_card(o):
    """照见卡：证据原话是主角，类型和状态退为辅助。"""
    t = INSIGHT_TYPE.get(o.get('type', ''), o.get('type', '发现'))
    st = INSIGHT_STATUS.get(o.get('status', 'active'), o.get('status', '挂着待看'))
    quotes = []
    for e in (o.get('evidence') or [])[:3]:
        if isinstance(e, dict) and e.get('msg'):
            quotes.append('<div class="insight-quote"><div class="date">%s</div><div class="txt">「%s」</div></div>'
                          % (H.escape(str(e.get('date', ''))), H.escape(str(e.get('msg', '')))))
    main = ('<div class="insight-quote-main">%s</div>' % quotes[0]) if quotes else ''
    return ('<article class="insight-card"><div class="insight-type">%s · %s</div>%s'
            '<p class="insight-fact">%s</p>%s</article>'
            % (H.escape(t), H.escape(st), main, inline(o.get('fact', '')), ''.join(quotes[1:])))


# ---------- 统一单页六节 ----------

def _portrait_src():
    """画像头部数据来源条实时从 stats + 语料算，不抄散文里的手写旧数字。"""
    ag_p = os.path.join(_data_dir(), 'stats_agents.json')
    if not os.path.exists(ag_p):
        return None
    try:
        ag = load_json(ag_p)
    except Exception:
        return None
    if not ag:
        return None
    total = sum(v.get('msgs', 0) for v in ag.values())
    d0 = d1 = ''
    for o in load_jsonl('corpus_dedup.jsonl'):
        d = o.get('date', '')
        if not d:
            continue
        if not d0 or d < d0:
            d0 = d
        if not d1 or d > d1:
            d1 = d
    tops = sorted(ag.items(), key=lambda kv: -kv[1].get('msgs', 0))[:5]
    parts = ' / '.join('%s %s' % (AGENT_NAMES.get(k, k), v.get('msgs', 0)) for k, v in tops)
    return ('这些内容来自：%s ~ %s，你在 %d 个 AI 工具里说的 %s 条原话（重复的只算一次，%s）'
            % (d0, d1, len(ag), format(total, ','), parts))


def build_portrait():
    """01 你是谁 → 统一页 sec-portrait 节。"""
    sid, eyebrow, title, sub = SECTIONS[0]
    p = os.path.join(_data_dir(), 'profile', 'portrait.md')
    if not os.path.exists(p):
        print('01 节：你的情况还没整理出来，先生成诚实空态')
        content = '<div class="band"><p>还没初始化——说一句「初始化 wordmirror」，AI 会先探测、提取、再整理出你的回望报告。</p></div>'
        return section(sid, eyebrow, title, sub, content)
    md = open(p, encoding='utf-8', errors='replace').read()
    ver = re.search(r'# (?:你|我)是谁[（(](v\d+) · (\d{4}-\d{2}-\d{2})[）)]', md)
    tag, date = (ver.group(1), ver.group(2)) if ver else ('v1', '')
    src = _portrait_src()
    content = ('<div class="band"><p>%s</p></div>' % inline(src)) if src else ''
    idx = md.find('## 一句话')
    content += render_markdown(md[idx:] if idx != -1 else md)
    return section(sid, '%s · %s · %s' % (eyebrow, tag, date) if date else '%s · %s' % (eyebrow, tag),
                   title, sub, content)


# 兼容 `线名 · 状态`、`线名 - 状态`、`线名（状态）`、`线名 · 一直停在“准备做”` 等多种标题写法
_LINE_STATUS_RE = re.compile(
    r'^(.*?)\s*(?:[·•\-—]+|\s+)?\s*(?:[（(]\s*)?'
    r'(还在走|已经收线|没了下文|一直停在[“"「]?准备做[”"」]?|停在准备做)'
    r'(?:\s*[（(]([^）)]*)[）)])?\s*(?:[）)])?$'
)


def _status_badge(title):
    """从线标题里抽状态拆成徽章；兼容圆点/短横线/括号分隔。"""
    m = _LINE_STATUS_RE.match(title.strip())
    if not m:
        return title, ''
    raw_st = m.group(2)
    norm_st = '没了下文' if '准备做' in raw_st else raw_st
    cls = {'还在走': 'badge-live', '已经收线': 'badge-done', '没了下文': 'badge-drop'}[norm_st]
    note = '<small>%s</small>' % H.escape(m.group(3)) if m.group(3) else ''
    return m.group(1).strip(' ·•-—'), '<span class="badge %s">%s%s</span>' % (cls, H.escape(raw_st), note)


def _residue(got, line):
    """引文被抽成卡片后，若原句只剩极短壳子，则不再单独成段。"""
    return bool(got) and len(re.sub(r'[：:；;，,。、．.！!？?\s\-—（）()]', '', line)) <= 10


def _quote_markup(date, quote):
    return ('<div class="quote timeline-quote"><span class="q-eyebrow">%s · 你当时这样说</span>'
            '<span class="q-text">「%s」</span></div>' % (H.escape(date), H.escape(quote)))


def _timeline_section(sec_text):
    lines = sec_text.splitlines()
    if not lines:
        return ''
    title = lines[0].strip()[4:] if lines[0].startswith('### ') else (lines[0].strip()[3:] if lines[0].startswith('## ') else '')
    title, badge = _status_badge(title)
    text, quotes, hook = [], [], ''
    for line in lines[1:]:
        line = line.strip()
        if not line or line.startswith('<!--'):
            continue
        got, line = _extract_quotes(line)
        quotes.extend((q, d) for d, q, _ in got)
        if '现在的问题是' in line:
            hook = line.strip(' -—')
            continue
        line = line.strip(' -—')
        if line and not _residue(got, line):
            text.append(line[2:] if line.startswith('- ') else line)
    out = ['<article class="timeline-chapter">',
           '<div class="timeline-chapter-head"><span class="timeline-kicker"></span><h2>%s %s</h2></div>' % (inline(title), badge)]
    if quotes:
        quote, date = quotes[0]
        out.append(_quote_markup(date, quote))
    if text:
        out.append('<div class="timeline-note">%s</div>' % ''.join('<p>%s</p>' % inline(t) for t in text))
    for quote, date in quotes[1:]:
        out.append('<div class="timeline-echo"><span class="mono">%s</span><span>「%s」</span></div>' % (H.escape(date), H.escape(quote)))
    if hook:
        out.append('<div class="line-hook">%s</div>' % inline(hook))
    out.append('</article>')
    return '\n'.join(out)


def _timeline_special(sec_text, title, kind):
    lines = sec_text.splitlines()[1:]
    quotes, events, prose, hook = [], [], [], ''
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith('<!--'):
            continue
        got, line = _extract_quotes(line)
        quotes.extend((d, q) for d, q, _ in got)
        if '现在的问题是' in line:
            hook = line.strip(' -—')
            continue
        em = re.match(r'^-\s+(\d{4}-\d{2}-\d{2})\s+(.+)$', line)
        if em:
            events.append(em.groups())
            continue
        line = line.strip(' -—')
        if line and not _residue(got, line):
            prose.append(line[2:] if line.startswith('- ') else line)
    title, badge = _status_badge(title)
    out = ['<article class="timeline-chapter timeline-%s">' % kind,
           '<div class="timeline-chapter-head"><span class="timeline-kicker"></span><h2>%s %s</h2></div>' % (inline(title), badge)]
    if kind == 'facing' and len(quotes) >= 2:
        if '以前的我' in title or '以前的你' in title:
            labels = ('以前的你', '后来的你')
        elif '以前的想法' in title:
            labels = ('以前的想法', '后来的选择')
        else:
            labels = ('第一句话', '第二句话')
        out.append('<div class="facing-row"><div class="facing-col"><div class="facing-label">%s</div>%s</div>'
                   '<div class="facing-col"><div class="facing-label">%s</div>%s</div></div>'
                   % (labels[0], _quote_markup(*quotes[0]), labels[1], _quote_markup(*quotes[1])))
    elif quotes:
        out.append(_quote_markup(*quotes[0]))
        if kind == 'persistent':
            out.extend('<div class="timeline-echo"><span class="mono">%s</span><span>「%s」</span></div>' % (H.escape(d), H.escape(q)) for d, q in quotes[1:])
        else:
            out.extend(_quote_markup(d, q) for d, q in quotes[1:])
    if events:
        out.append('<div class="follow">%s</div>' % ''.join(
            '<div class="follow-node"><span class="mono">%s</span><span>%s</span></div>' % (H.escape(d), inline(t)) for d, t in events))
    if prose:
        out.append('<div class="timeline-note">%s</div>' % ''.join('<p>%s</p>' % inline(t) for t in prose))
    if hook:
        out.append('<div class="line-hook">%s</div>' % inline(hook))
    out.append('</article>')
    return '\n'.join(out)


_HEAD = re.compile(r'^(#{2,3}) (.+)$')


def _split_heads(md):
    out = []
    for sec in re.split(r'(?=^#{2,3} )', md, flags=re.MULTILINE):
        if not sec.strip():
            continue
        m = _HEAD.match(sec.splitlines()[0])
        out.append((len(m.group(1)), m.group(2).strip(), sec) if m else (0, '', sec))
    return out


def render_timeline(md):
    out = []
    for level, title, sec_text in _split_heads(md):
        kind = None
        if '以前的我' in title or '以前的你' in title or '原来这两句话有关' in title:
            kind = 'facing'
        elif '这句话后来去了哪里' in title:
            kind = 'turning'
        elif '隔了几个月' in title:
            kind = 'persistent'
        elif '这件事后来怎么样了' in title:
            kind = 'setaside'
        elif re.search(r'现在的?[我你]', title):
            kind = 'now'
        body = '\n'.join(l for l in sec_text.splitlines()[1 if level else 0:] if l.strip())
        if kind:
            out.append(_timeline_special(sec_text, title, kind))
        elif level == 3:
            out.append(_timeline_section(sec_text))
        elif level == 2 and not body:
            out.append('<h3 class="timeline-part">%s</h3>' % inline(title))
        elif level == 2:
            out.append('<div class="recap"><div class="recap-head">%s</div>%s</div>' % (inline(title), render_markdown(body)))
        elif body:
            out.append('<p class="timeline-note">%s</p>' % inline(body))
    return '\n'.join(out)


def build_wrapped():
    sid, eyebrow, title, sub = SECTIONS[5]
    p = os.path.join(_data_dir(), 'profile', 'timeline.md')
    if not os.path.exists(p):
        print('06 节：这几个月怎么过的还没整理出来，先生成诚实空态')
        content = '<div class="band"><p>这节的内容还没整理出来——说一句「更新报告」，AI 会按 distill-report-protocol 写好。</p></div>'
        return section(sid, eyebrow, title, sub, content)
    md = open(p, encoding='utf-8', errors='replace').read()
    return section(sid, eyebrow, title, sub, render_timeline(md))


def _report_text(p):
    policy = _privacy_filter.get()
    if policy and policy.restricted:
        return policy.report(Path(p), {r['msg'] for r in _eyes_rows()})
    return Path(p).read_text(encoding='utf-8', errors='replace') if os.path.isfile(p) else ''


def _note_card():
    p = os.path.join(_data_dir(), 'profile', 'note.md')
    inner = ''
    if os.path.exists(p):
        md = _report_text(p).strip()
        if md:
            inner = render_markdown(md)
    if not inner:
        inner = '<p>这期还没想说的——等你再多聊几句，AI 会把值得停下来看的那一件事放在这里。</p>'
    return ['<div class="note-card"><div class="note-head">给现在的你</div>' + inner + '</div>']


def _unified_stats():
    ag_p = os.path.join(_data_dir(), 'stats_agents.json')
    ag = {}
    if os.path.exists(ag_p):
        try:
            ag = load_json(ag_p)
        except Exception:
            ag = {}
    total = sum(a.get('msgs', 0) for a in ag.values()) if isinstance(ag, dict) else 0
    n_agents = len(ag) if isinstance(ag, dict) else 0

    promises = _promises_all_layers()
    n_open = sum(1 for o in promises if o.get('status') == 'open')
    n_done = sum(1 for o in promises if o.get('status') == 'closed')

    ins = load_visible_insights()
    # 04 页总发现数：兼顾 noticed.md 的点题条数和 insights.jsonl 里仍有效的条数
    n_noticed = 0
    np_ = os.path.join(_data_dir(), 'profile', 'noticed.md')
    if os.path.exists(np_):
        n_noticed = len(re.findall(r'^\*\*[^*\n]+', open(np_, encoding='utf-8', errors='replace').read(), re.M))
    n_ins = n_noticed + len(ins)

    months_p = os.path.join(_data_dir(), 'materials_monthly.json')
    span = ''
    if os.path.exists(months_p):
        try:
            mm = load_json(months_p)
            if mm:
                span = '%s 起' % sorted(mm)[0]
        except Exception:
            pass

    cells = [
        (format(total, ','), '句', '你说过的原话'),
        (str(n_agents), '个', 'AI 工具听过'),
        ('%d/%d' % (n_done, n_done + n_open) if (n_done + n_open) else '—', '', '承诺已落地'),
        (str(n_ins), '条', '这期镜子照出的'),
    ]
    band = ['<div class="stat-band">']
    for v, unit, k in cells:
        band.append('<div class="cell"><div class="v tnum">%s<small>%s</small></div><div class="k">%s</div></div>'
                    % (v, unit, k))
    band.append('</div>')
    return ''.join(band), promises, ins, n_ins, span


_DAY_SIGNAL_RE = re.compile(
    r'(我觉得|我发现|我决定|我打算|我准备|其实|说人话|别附和|放弃|算了|纠结|搞定|想明白|最重要|复盘|以后)'
)
_DAY_BORING_RE = re.compile(r'^(帮我|帮忙|请|先|把|看下|看看|改下|改一下|提交|推送|跑一下|运行)')


def _day_quote(msgs):
    """回放里"这天说的一句"：过滤纯口水与代码粘贴，优先选带观点/转折/个人判断的自然句，避开流水动作指令。"""
    pool = []
    for raw in msgs:
        m = common.strip_invisible(raw)
        if (6 <= len(m) <= 46 and '\n' not in m and not m.startswith(('/', '<', '['))
                and common.is_clean_utterance(m)):
            sc = 0
            if _DAY_SIGNAL_RE.search(m):
                sc += 6
            if '我' in m:
                sc += 2
            if _DAY_BORING_RE.match(m):
                sc -= 3
            sc -= abs(len(m) - 22) * 0.08
            pool.append((sc, m))
    pool.sort(key=lambda x: (-x[0], x[1]))
    return pool[0][1] if pool else ''


def _story_chapters():
    """timeline.md 里「### 阶段名（YYYY-MM ~ YYYY-MM）」切首页回放大字。"""
    p = os.path.join(_data_dir(), 'profile', 'timeline.md')
    if not os.path.exists(p):
        return []
    out = []
    for name, a, b in re.findall(r'^#{2,3} (.+?)[（(](\d{4}-\d{2})(?:\s*[~～至-]\s*(\d{4}-\d{2}))?[）)]\s*$',
                                 open(p, encoding='utf-8', errors='replace').read(), re.M):
        if not name.startswith('本期对账'):
            out.append({'name': name.strip(), 'from': a, 'to': b or a})
    return out


def _story_data():
    """首页回放：优先采用 eyes_script.json 的 day_highlights，其余日期用升级后的信号筛选。"""
    rows = _eyes_rows()
    if not rows:
        return None
    script = _load_eyes_script()
    highlights = script.get('day_highlights') if isinstance(script.get('day_highlights'), dict) else {}
    by = collections.defaultdict(list)
    for o in rows:
        by[o['date']].append(o['msg'])
    d, end, days = datetime.date.fromisoformat(min(by)), datetime.date.fromisoformat(max(by)), []
    while d <= end:
        ds = d.isoformat()
        ms = by.get(ds, [])
        q = highlights.get(ds) or _day_quote(ms)
        days.append([len(ms), q])
        d += datetime.timedelta(days=1)
    data = {'start': min(by), 'days': days, 'chapters': _story_chapters()}
    if not highlights:
        data['day_sampling_note'] = '脚本抽样（未经人工精选）'
    elif any(not highlights.get(ds) for ds in by):
        data['day_sampling_note'] = '部分日期为脚本抽样（未经人工精选）'
    return data


def _story_hero(stat_band):
    """首页 hero：统一第二人称「你」。"""
    title = '<h1>回到你说过的话。</h1>'
    lede = ('<p class="hero-lede">这是你与 AI 对话的档案。它不是仪表盘，而是一册安静的自我镜鉴：'
            '你是谁，你在忙哪几条线，哪些话说了还没落地，AI 眼里的你，以及这几个月是怎样走到这里的。</p>')
    data = _story_data()
    if not data:
        return [title, lede, stat_band]
    js = json.dumps(data, ensure_ascii=False, separators=(',', ':')).replace('</', '<\\/')
    return ['<div class="story static" id="story">',
            '<div class="story-stage">',
            '<div class="story-open">%s%s</div>' % (title, lede),
            '<div class="story-play" aria-hidden="true">',
            '<div class="story-meta"><span id="sp-date"></span><span id="sp-day"></span></div>',
            '<div class="story-ch"><span id="sp-ch"></span></div>',
            '<p class="story-q" id="sp-q"></p>',
            '<div class="story-strip" id="sp-strip"><canvas></canvas><i class="story-head" id="sp-head"></i></div>',
            '<div class="story-bands" id="sp-bands"></div>',
            '<div class="story-count"><span><b class="tnum" id="sp-n">0</b> 句</span><span id="sp-today"></span></div>',
            '</div>',
            '<div class="story-cue" id="sp-cue"><i aria-hidden="true">↓</i><span>往下滚，从第一天开始回放</span></div>',
            '</div></div>',
            '<script type="application/json" id="story-data">%s</script>' % js,
            stat_band]


def build_unified():
    stat_band, promises, ins, n_ins, span = _unified_stats()
    n_open = sum(1 for o in promises if o.get('status') == 'open')

    hero = _story_hero(stat_band)
    main_col = []
    main_col.extend(_note_card())
    for builder in (build_portrait, build_lines, build_tracker, build_insights, build_ai_eyes, build_wrapped):
        main_col.append(builder())

    items = []
    if n_open:
        items.append(('<span class="mark" aria-hidden="true">○</span><div><div class="t">还没做完的事</div>'
                      '<div class="d">%d 件开着，见 03 节</div></div>' % n_open))
    if n_ins:
        items.append(('<span class="mark" aria-hidden="true">✓</span><div><div class="t">这期镜子照出的</div>'
                      '<div class="d">%d 条，见 04 节</div></div>' % n_ins))
    if span:
        items.append(('<span class="mark" aria-hidden="true">◷</span><div><div class="t">记录跨度</div>'
                      '<div class="d">%s</div></div>' % H.escape(span)))
    rail = ['<div class="panel"><div class="panel-head">档案概况<span class="live"><i aria-hidden="true"></i>本地离线</span></div>']
    if items:
        rail.extend('<div class="status-item">%s</div>' % it for it in items)
    else:
        rail.append('<div class="status-item"><span class="mark" aria-hidden="true">○</span><div><div class="t">还没有数据</div>'
                    '<div class="d">先跑一次提取，再回来回望</div></div></div>')
    rail.append('</div>')
    rail.append('<div class="panel"><div class="panel-head">本页章节</div><nav class="rail-nav" aria-label="档案章节">')
    for sid, eyebrow, title, _ in SECTIONS:
        num, _, label = eyebrow.partition(' · ')
        rail.append('<a href="#%s"><span class="no tnum">%s</span>%s</a>' % (sid, H.escape(num), H.escape(label)))
    rail.append('</nav></div>')
    rail.append('<p class="rail-note">言镜 · 私人对话镜鉴<br/>仅存本机 · 零外传</p>')

    footnote = '生成于 %s' % datetime.date.today().isoformat()
    return ('html/index.html',
            render_unified('言镜 WordMirror · 私人 AI 对话档案',
                           '\n'.join(hero), '\n'.join(main_col), '\n'.join(rail), footnote))


def build_insights():
    """04 你没看见的：上半深度发现（noticed.md）+ 下半跨期跟踪反差账（只展示 active/confirmed）。"""
    sid, eyebrow, title, sub = SECTIONS[3]
    ins = load_visible_insights()
    body = ['<h3>这期读出来的</h3>']
    np = os.path.join(_data_dir(), 'profile', 'noticed.md')
    if os.path.exists(np):
        body.append(render_markdown(open(np, encoding='utf-8', errors='replace').read()))
    else:
        body.append('<div class="band"><p>这期没有找到有原话撑得住的新发现，就先空着，不凑数。</p></div>')
    active = [o for o in ins if o.get('status') == 'active']
    if active:
        body.append('<h3>跨期挂着的反差账</h3>')
        body.append('<div class="insight-grid">' + ''.join(insight_card(o) for o in active) + '</div>')
    confirmed = [o for o in ins if o.get('status') == 'confirmed']
    if confirmed:
        body.append('<h3>你认了的</h3>')
        body.append('<div class="insight-grid">' + ''.join(insight_card(o) for o in confirmed) + '</div>')
    return section(sid, eyebrow, title, sub, '\n'.join(body))


AGENT_NAMES = {
    'codex': 'Codex',
    'claude-code': 'Claude Code',
    'qwen': 'Qwen',
    'workbuddy': 'WorkBuddy',
    'pi': 'Pi',
    'atomcode': 'AtomCode',
    'antigravity': 'Google Antigravity',
    'zcode': 'zcode',
    'grok': 'Grok',
    'cursor': 'Cursor',
    'catpaw': 'CatPaw',
    'dsh': 'DeepSeek Harness',
    'devin-cli': 'Devin CLI',
    'devin-gui': 'Devin GUI',
}
# 工具清单以 Wave 1 的 _registry 为准，显示名只补它没覆盖到的工具，避免两处维护漂移
for _aid in _registry.known_agents():
    AGENT_NAMES.setdefault(_aid, _aid)
# 仅保留显示名简称这类不在 _registry 别名表里的补充映射
_DISPLAY_ALIASES = {'claude': 'claude-code', 'deepseek': 'dsh', 'devin': 'devin-cli'}


def _resolve_agent_id(raw_name):
    """把工具卡标题里的工具名（无论是 dsh 还是 DeepSeek Harness）稳定还原成内部 agent id。"""
    s = (raw_name or '').strip().lower()
    if not s:
        return ''
    norm = _registry.norm_agent(s)
    if _registry.get_agent_meta(norm):
        return norm
    compact = re.sub(r'[\s\-_]+', '', s)
    if compact in _DISPLAY_ALIASES:
        return _DISPLAY_ALIASES[compact]
    for aid, disp in AGENT_NAMES.items():
        if compact == re.sub(r'[\s\-_]+', '', aid.lower()) or compact == re.sub(r'[\s\-_]+', '', disp.lower()):
            return aid
    return s

AGENT_LOGO_FILES = {
    'claude-code': 'claude-code.svg',
    'codex': 'codex.svg',
    'dsh': 'dsh.svg',
    'qwen': 'qwen.svg',
    'cursor': 'cursor.svg',
    'devin-cli': 'devin.svg',
    'devin-gui': 'devin.svg',
    'catpaw': 'catpaw.png',
    'antigravity': 'antigravity.png',
    'zcode': 'zcode.png',
    'atomcode': 'atomcode.png',
    'grok': 'grok.svg',
    'workbuddy': 'workbuddy.svg',
    'pi': 'pi.svg',
}
_LOGO_CACHE = {}


def _agent_logo(ag):
    if ag in _LOGO_CACHE:
        return _LOGO_CACHE[ag]
    uri = ''
    fn = AGENT_LOGO_FILES.get(ag)
    p = os.path.join(ASSETS, 'logos', fn) if fn else ''
    if p and os.path.exists(p):
        raw = open(p, 'rb').read()
        if fn.endswith('.svg'):
            svg = raw.decode('utf-8', 'replace')
            head = svg.split('>', 1)[0]
            if 'width=' not in head:
                svg = svg.replace('<svg', '<svg width="96" height="96"', 1)
            uri = 'data:image/svg+xml;utf8,' + urllib.parse.quote(svg)
        else:
            uri = 'data:image/png;base64,' + base64.b64encode(raw).decode()
    _LOGO_CACHE[ag] = uri
    return uri


def _agent_fields(prose):
    """兼容协议新旧字段写法：主要在干/主要干、怎么说话/怎么跟你说话、代表原话/原话。"""
    fields = []
    labels = {
        '主要在干': '主要用来',
        '主要干': '主要用来',
        '主要用来': '主要用来',
        '怎么说话': '在这里怎么说话',
        '怎么跟你说话': '在这里怎么说话',
        '代表原话': '代表原话',
        '原话': '代表原话',
    }
    key_pat = r'(?:主要在干|主要用来|主要干|怎么跟你说话|怎么说话|代表原话|原话)'
    for text in prose:
        parts = re.split(r'(?=%s[:：])' % key_pat, text)
        for part in parts:
            part = part.strip(' -—：:')
            if not part:
                continue
            m = re.match(r'^(%s)[:：]\s*(.*)$' % key_pat, part)
            if not m:
                fields.append(('', part))
                continue
            value = m.group(2).strip()
            if not value or value in ('。', '.'):
                continue
            fields.append((labels[m.group(1)], value))
    return fields


def _parse_agent_section(sec_text):
    lines = sec_text.splitlines()
    title = lines[0][3:].strip() if lines and lines[0].startswith('## ') else ''
    blocks = []

    def new_block():
        b = {'head': '', 'quotes': [], 'prose': []}
        blocks.append(b)
        return b

    cur = None
    for raw in lines[1:]:
        line = raw.strip()
        if not line or line.startswith('<!--'):
            continue
        if line.startswith('### '):
            if line[4:].strip() == '在这里，你是什么样':
                continue
            cur = new_block()
            cur['head'] = line[4:].strip()
            continue
        if line.startswith('**') and line.endswith('**') and line.count('**') >= 2:
            cur = new_block()
            cur['head'] = line[2:-2].strip()
            continue
        if cur is None:
            cur = new_block()
        got, line = _extract_quotes(line)
        cur['quotes'].extend(got)
        line = line.strip(' -—：:')
        if not line or re.fullmatch(r'(?:代表原话|原话|主要在干|主要干|主要用来|怎么说话|怎么跟你说话)[:：]?。?', line):
            continue
        cur['prose'].append(line[2:] if line.startswith('- ') else line)
    return title, blocks


def _agent_quote(date, quote, source=''):
    return ('<div class="quote agent-quote"><span class="q-eyebrow">%s%s</span>'
            '<span class="q-text">「%s」</span></div>'
            % (H.escape(date), (' · ' + H.escape(source)) if source else '', H.escape(quote)))


def _md_page(name, md_name, sec_index):
    sid, eyebrow, title, sub = SECTIONS[sec_index]
    p = os.path.join(_data_dir(), 'profile', md_name)
    if not os.path.exists(p):
        print('%s：还没整理出来，先生成诚实空态（见 references/distill-report-protocol.md）' % name)
        content = ('<div class="band"><p>这节的内容还没整理出来——要 AI 读完你的对话记录后写。'
                   '说一句「更新报告」，AI 就会按协议写好这节。</p></div>')
        return section(sid, eyebrow, title, sub, content)
    md = open(p, encoding='utf-8', errors='replace').read()
    return section(sid, eyebrow, title, sub, render_markdown(md))


def build_lines():
    sid, eyebrow, title, sub = SECTIONS[1]
    p = os.path.join(_data_dir(), 'profile', 'lines.md')
    if not os.path.exists(p):
        return _md_page('02 节', 'lines.md', 1)
    md = _report_text(p)
    return section(sid, eyebrow, title, sub, md if md == _privacy.HIDDEN_REPORT else render_lines(md))


def render_lines(md):
    out = []
    for level, title, sec_text in _split_heads(md):
        if level:
            has_events = re.search(r'^-\s+\d{4}-\d{2}-\d{2}\s+', sec_text, flags=re.MULTILINE)
            out.append(_timeline_special(sec_text, title, 'turning') if has_events else _timeline_section(sec_text))
        else:
            body = '\n'.join(l for l in sec_text.splitlines() if l.strip() and not l.startswith('# '))
            if body.strip():
                out.append('<p class="timeline-note">%s</p>' % inline(body))
    return '\n'.join(out)


def _tool_taglines(md):
    """从 ai-eyes.md 工具卡头提取 名称 -> 称呼，同时兼容 ### 工具名：称呼 与 **工具名：称呼**。"""
    out = {}
    for raw in md.splitlines():
        line = raw.strip()
        head = ''
        if line.startswith('### '):
            head = line[4:].strip()
        elif line.startswith('**') and line.endswith('**'):
            head = line[2:-2].strip()
        if not head:
            continue
        m = re.match(r'^([^：:]+)[：:]\s*(.+)$', head)
        if m:
            name, tag = m.group(1).strip(), m.group(2).strip()
            if name and tag:
                out[name.lower().replace('-', ' ')] = tag
    return out


def _tagline_for(taglines, names):
    for cand in names:
        cand = cand.lower().replace('-', ' ')
        if cand in taglines:
            return taglines[cand]
    for key, tag in taglines.items():
        for cand in names:
            cand = cand.lower().replace('-', ' ')
            if cand and (cand in key or key in cand):
                return tag
    return ''


def _tool_md_quotes(ai_eyes_md):
    """从 ai-eyes.md 的各工具卡里提取 Agent 挑选的代表原话，供沉浸页聊天窗兜底复用。"""
    out = collections.defaultdict(list)
    cur_ag = None
    for raw in ai_eyes_md.splitlines():
        line = raw.strip()
        m = re.match(r'^(?:### |\*\*)([\w\- /]+)[：:]', line)
        if m:
            cur_ag = _resolve_agent_id(m.group(1))
            continue
        if line.startswith('## '):
            cur_ag = None
            continue
        if cur_ag:
            got, _ = _extract_quotes(line)
            for d, q, _ in got:
                out[cur_ag].append({'d': d, 't': q})
    return out


def build_ai_eyes():
    sid, eyebrow, title, sub = SECTIONS[4]
    p = os.path.join(_data_dir(), 'profile', 'ai-eyes.md')
    if not os.path.exists(p):
        return _md_page('05 节', 'ai-eyes.md', 4)
    md = _report_text(p)
    if md == _privacy.HIDDEN_REPORT:
        return section(sid, eyebrow, title, sub, md)
    body = []
    if _eyes_rows():
        body.append('<div class="band"><p>这一节还有个能动起来的版本：起雾镜、AI 群聊、并排聊天窗和软木线索墙都在里面。'
                    '<a href="ai-eyes.html"><strong>打开沉浸版 →</strong></a></p></div>')

    ag_p = os.path.join(_data_dir(), 'stats_agents.json')
    if os.path.exists(ag_p):
        try:
            ag = load_json(ag_p)
        except Exception:
            ag = {}
        if isinstance(ag, dict) and ag:
            agents = sorted(ag.items(), key=lambda kv: -kv[1].get('msgs', 0))
            total_msgs = sum(v.get('msgs', 0) for v in ag.values())
            total = total_msgs or 1
            top_name = AGENT_NAMES.get(agents[0][0], agents[0][0])
            top_share = round(100 * agents[0][1].get('msgs', 0) / total)
            body.append(
                '<div class="stats build-agents-rank">'
                f'<div class="stat"><div class="n">{len(ag)}</div><div class="note">个 AI 工具，跟你有过来往</div></div>'
                f'<div class="stat"><div class="n">{format(total_msgs, ",")}</div><div class="note">条原话，分布在它们之间</div></div>'
                f'<div class="stat"><div class="n" style="font-size:24px;">{H.escape(top_name)}</div><div class="note">你用得最多的那个</div></div>'
                f'<div class="stat"><div class="n">{top_share}%</div><div class="note">第一名占了这么多</div></div>'
                '</div>')
            body.append('<h3>先从这里看</h3>')
            taglines = _tool_taglines(md)
            for name, v in agents:
                msgs = v.get('msgs', 0)
                pct = round(100 * msgs / total)
                disp = AGENT_NAMES.get(name, name)
                tag = _tagline_for(taglines, (name, disp))
                body.append('<div class="rank-item">')
                body.append(
                    f'<div class="rank-row">'
                    f'<div class="rank-name">{H.escape(disp)}</div>'
                    f'<div class="rank-track"><div class="rank-fill" style="width:{pct}%;"></div></div>'
                    f'<div class="rank-count">{format(msgs, ",")} 条 · {pct}%</div>'
                    f'</div>'
                )
                if tag:
                    body.append('<div class="rank-note">%s</div>' % inline(tag))
                body.append('</div>')

    body.append(render_ai_eyes(md))
    return section(sid, eyebrow, title, sub, '\n'.join(body))


def render_ai_eyes(md):
    md = re.sub(r'^### (?=(换了 AI|不同 AI 都看见|AI 这样看你|AI 也看错过|现在，AI 应该))', '## ', md, flags=re.MULTILINE)
    sections = re.split(r'(?=^## )', md, flags=re.MULTILINE)
    out = []
    for sec_text in sections:
        if not sec_text.strip():
            continue
        title = sec_text.splitlines()[0][3:].strip() if sec_text.startswith('## ') else ''
        if not title:
            continue
        if '\n### ' in sec_text:
            _, blocks = _parse_agent_section(sec_text)
            blocks = [b for b in blocks if b['head'] and (b['quotes'] or b['prose'])]
            out.append('<article class="agent-section agent-agents"><div class="timeline-chapter-head"><span class="timeline-kicker"></span><h2>%s</h2></div>' % inline(title))
            for b in blocks:
                head = b['head'] or title
                m = re.match(r'^([^：:]+)[：:]\s*(.*)$', head)
                name, tagline = (m.group(1).strip(), m.group(2).strip()) if m else (head, '')
                label = '<div class="agent-scene-label"><span class="agent-name">%s</span>' % inline(name)
                if tagline:
                    label += '<span class="agent-tagline">%s</span>' % inline(tagline)
                label += '</div>'
                fields = _agent_fields(b['prose'])
                if not fields and not b['quotes']:
                    continue
                out.append('<div class="agent-scene">%s' % label)
                for field, value in fields:
                    if field:
                        out.append('<div class="agent-field"><span class="agent-field-label">%s</span><span class="agent-field-value">%s</span></div>' % (inline(field), inline(value)))
                    else:
                        out.append('<div class="agent-field-value agent-field-plain">%s</div>' % inline(value))
                out.extend(_agent_quote(d, q, name) for d, q, _ in b['quotes'])
                out.append('</div>')
            out.append('</article>')
            continue
        if '换了 AI' in title:
            kind = 'switch'
        elif '不同 AI 都看见' in title:
            kind = 'common'
        elif '看错过' in title:
            kind = 'mistake'
        elif '现在' in title and '认识' in title:
            kind = 'now'
        else:
            kind = 'single'
        if kind == 'switch':
            _, quotes, prose = _parse_ai_section(sec_text)
            out.append('<article class="ai-view-section ai-common"><div class="timeline-chapter-head"><span class="timeline-kicker"></span><h2>%s</h2></div>' % inline(title))
            if len(quotes) >= 2:
                out.append('<div class="facing-row agent-facing"><div class="facing-col"><div class="facing-label">第一种说法</div>%s</div>'
                           '<div class="facing-col"><div class="facing-label">另一种说法</div>%s</div></div>'
                           % (_ai_quote(*quotes[0]), _ai_quote(*quotes[1])))
                quotes = quotes[2:]
            out.extend(_ai_quote(d, q, s) for d, q, s in quotes)
            if prose:
                out.append('<div class="timeline-note">%s</div>' % ''.join('<p>%s</p>' % inline(t) for t in prose))
            out.append('</article>')
            continue
        out.append(_render_ai_section(sec_text, kind))
    return '\n'.join(out)


def _parse_ai_section(sec_text):
    lines = sec_text.splitlines()
    title = lines[0][3:].strip() if lines and lines[0].startswith('## ') else ''
    quotes, prose = [], []
    for raw in lines[1:]:
        line = raw.strip()
        if not line or line.startswith('<!--'):
            continue
        got, line = _extract_quotes(line)
        quotes.extend(got)
        line = line.strip(' -—：:')
        if line:
            prose.append(line[2:] if line.startswith('- ') else line)
    return title, quotes, prose


def _ai_quote(date, quote, source=''):
    source = source or '原话'
    return ('<div class="quote ai-quote"><span class="q-eyebrow">%s · %s</span>'
            '<span class="q-text">「%s」</span></div>'
            % (H.escape(date), H.escape(source), H.escape(quote)))


def _render_ai_section(sec_text, kind='single'):
    title, quotes, prose = _parse_ai_section(sec_text)
    cls = 'ai-view-section ai-%s' % kind
    out = ['<article class="%s"><div class="timeline-chapter-head"><span class="timeline-kicker"></span><h2>%s</h2></div>' % (cls, inline(title))]
    if kind in ('common', 'mistake') and len(quotes) >= 2:
        labels = ('AI 这样说', '另一处也这样说') if kind == 'common' else ('AI 当时这样说', '你当场纠正')
        # 成对渲染全部对比组，不再丢弃第二组及之后的引文
        while len(quotes) >= 2:
            left, right = quotes[0], quotes[1]
            out.append('<div class="facing-row ai-facing"><div class="facing-col"><div class="facing-label">%s</div>%s</div>'
                       '<div class="facing-col"><div class="facing-label">%s</div>%s</div></div>'
                       % (labels[0], _ai_quote(*left), labels[1], _ai_quote(*right)))
            quotes = quotes[2:]
    out.extend(_ai_quote(d, q, s) for d, q, s in quotes)
    if prose:
        out.append('<div class="timeline-note">%s</div>' % ''.join('<p>%s</p>' % inline(t) for t in prose))
    out.append('</article>')
    return '\n'.join(out)


# ---------- 沉浸页（products/html/ai-eyes.html） ----------

def _eyes_rows():
    rows = _eye_cache.get()
    if rows is None:
        rows = []
        for o in load_jsonl('corpus_dedup.jsonl'):
            o['msg'] = (o.get('msg') or '').strip()
            if o['msg'] and valid_date(o.get('date')):
                rows.append(o)
        _eye_cache.set(rows)
    return rows


_ASK = re.compile(r'^(帮我|帮忙|先|跑|提交|推送|改|看看|看下|检查|修|写|加|删|部署|测|生成|整理|查|更新|优化|重构)')
_INTERNAL = re.compile(r'\bC[01]\d\b')


def _phrase_stats_for(candidates, rows):
    """按候选短语在语料里的真实出现情况统计次数、跨天数和跨会话数，供隐私门槛判定。"""
    wanted = [p['text'] for p in candidates if isinstance(p, dict) and isinstance(p.get('text'), str)]
    stats = {p: {'phrase': p, 'count': 0, 'days': set(), 'sessions': set()} for p in wanted}
    for o in rows:
        text = common.strip_invisible(o.get('msg', ''))
        if not text:
            continue
        for p in wanted:
            if p not in text:
                continue
            st = stats[p]
            st['count'] += text.count(p)
            if o.get('date'):
                st['days'].add(o['date'])
            st['sessions'].add((o.get('agent', ''), o.get('sid') or o.get('date', '')))
    return [dict(st, days={d for d in st['days'] if d}) for st in stats.values()]


def _safe_phrase_candidates(candidates, rows, redact_list):
    """只保留跨够次数/会话/天数且不命中脱敏词表的短语，避免单次私密短句进入页面数据。"""
    if not candidates:
        return []
    stats = _phrase_stats_for(candidates, rows)
    safe = set(_privacy.filter_safe_phrases(stats, redact_list, min_count=3, min_sessions=2, min_days=2))
    return [p for p in candidates if p.get('text') in safe
            and not _privacy.scan_privacy(p.get('text', ''), redact_list)]


def _unsafe_short_texts(rows, redact_list):
    """找出不满足跨天/跨会话门槛或命中脱敏词的短句，自动抽样展示时一律避开。"""
    stats = {}
    for o in rows:
        m = common.strip_invisible(o.get('msg', ''))
        if not (2 <= len(m) <= 12) or m.startswith(('/', '<', '[')) or _INTERNAL.search(m):
            continue
        st = stats.setdefault(m, {'phrase': m, 'count': 0, 'days': set(), 'sessions': set()})
        st['count'] += 1
        st['days'].add(o.get('date', ''))
        st['sessions'].add((o.get('agent', ''), o.get('sid') or o.get('date', '')))
    safe = set(_privacy.filter_safe_phrases(list(stats.values()), redact_list,
                                           min_count=3, min_sessions=2, min_days=2))
    return {p for p in stats if p not in safe}


def _is_sensitive_text(text, redact_list):
    return bool(_privacy.scan_privacy(text or '', redact_list))


def _sanitize_group_chat(group_chat, redact_list):
    """群聊会导出成长图：剧本台词命中脱敏词表的先替换成 [已脱敏] 再进页面。"""
    safe_rows = []
    for item in group_chat or []:
        if not isinstance(item, dict):
            continue
        row = dict(item)
        for key in ('text', 'fact'):
            if isinstance(row.get(key), str):
                row[key] = _privacy.redact_text(row[key], redact_list)
        safe_rows.append(row)
    return safe_rows


_REDACT_SKIP_KEYS = {'logo', 'today', 'span', 'id', 'agent', 'kind', 'status', 'zone', 'a', 'd', 'auto_sampled'}


def _redact_eyes_value(value, redact_list, key=None):
    """页面所有展示文字统一过一遍脱敏词表，图片 base64/日期/工具标识这些固定字段跳过。"""
    if isinstance(value, dict):
        return {k: _redact_eyes_value(v, redact_list, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact_eyes_value(v, redact_list, key) for v in value]
    if isinstance(value, str) and key not in _REDACT_SKIP_KEYS:
        return _privacy.redact_text(value, redact_list)
    return value


def _eyes_phrases(rows, n=12, keep_filler=False):
    """口头禅：keep_filler=False 时优先融合 stats_fingerprint.json 的个人高频表达（不再漏掉长句口头禅）。"""
    if not keep_filler:
        fp_p = os.path.join(_data_dir(), 'stats_fingerprint.json')
        if os.path.isfile(fp_p):
            try:
                fp = load_json(fp_p)
                pp = fp.get('personal_phrases') or []
                if pp:
                    return [{
                        'text': p['phrase'],
                        'n': p['count'],
                        'first': p.get('first', ''),
                        'last': p.get('last', ''),
                    } for p in pp[:n]]
            except Exception:
                pass
    by = collections.defaultdict(list)
    for o in rows:
        m = common.strip_invisible(o['msg'])
        if (2 <= len(m) <= 12 and not m.startswith(('/', '<', '['))
                and not _INTERNAL.search(m) and (keep_filler or not common.is_filler(m))):
            by[m].append(o['date'])
    top = sorted(by.items(), key=lambda kv: -len(kv[1]))[:n]
    return [{'text': k, 'n': len(v), 'first': min(v), 'last': max(v)} for k, v in top]


def _eyes_hands(rows, n=14, blocked=None, redact_list=None):
    blocked = blocked or set()
    c = collections.Counter(o['msg'] for o in rows
                            if o['msg'] not in blocked and 3 <= len(o['msg']) <= 18 and _ASK.match(o['msg'])
                            and common.is_clean_utterance(o['msg'])
                            and not _is_sensitive_text(o['msg'], redact_list))
    return [{'text': t, 'n': k} for t, k in c.most_common(n)]


def _eyes_typical(items, median, k=3, blocked=None, redact_list=None):
    """兜底聊天窗气泡：过滤纯口水与代码粘贴，优先选带个人语气/观点的自然原话而非盲按字符中位数。"""
    blocked = blocked or set()
    pool = []
    for o in items:
        m = common.strip_invisible(o['msg'])
        if m in blocked or _is_sensitive_text(m, redact_list):
            continue
        if 6 <= len(m) <= 72 and '\n' not in m and common.is_clean_utterance(m):
            sc = 0.0
            if _DAY_SIGNAL_RE.search(m):
                sc += 6.0
            if '我' in m:
                sc += 1.5
            if _DAY_BORING_RE.match(m):
                sc -= 2.5
            sc -= abs(len(m) - max(12, min(median, 36))) * 0.08
            pool.append((sc, o))
    pool.sort(key=lambda x: (-x[0], x[1]['date']))
    out, seen = [], set()
    for _, o in pool:
        m = _privacy.redact_text(common.strip_invisible(o['msg']), redact_list) if redact_list is not None else common.strip_invisible(o['msg'])
        if m not in seen:
            seen.add(m)
            out.append({'t': m, 'd': o['date']})
        if len(out) == k:
            break
    if not out:
        for o in items:
            m = common.strip_invisible(o['msg'])
            if m in blocked or _is_sensitive_text(m, redact_list):
                continue
            out.append({'t': m[:60], 'd': o['date']})
            if len(out) == k:
                break
    return sorted(out, key=lambda m: m['d'])


def _eyes_mirror(rows, n=900, blocked=None, redact_list=None):
    blocked = blocked or set()
    pool = [o for o in rows if o['msg'] not in blocked and not _is_sensitive_text(o['msg'], redact_list)
            and 4 <= len(o['msg']) <= 28 and common.is_clean_utterance(o['msg'])]
    if not pool:
        pool = [o for o in rows if o['msg'] not in blocked and not _is_sensitive_text(o['msg'], redact_list)]
    random.seed(7)
    pick = random.sample(pool, min(n, len(pool))) if pool else []
    return [{'t': _privacy.redact_text(o['msg'], redact_list).replace('\n', ' ')[:40] if redact_list is not None
             else o['msg'].replace('\n', ' ')[:40],
             'd': o['date'], 'a': AGENT_NAMES.get(o['agent'], o['agent'])} for o in pick]


def _eyes_curated_mirror(script, redact_list=None):
    """镜面精选：优先用 eyes_script.json 的 mirror_quotes（支持按 zone 分区），其次读 profile/mirror.md。"""
    zones = {'think': [], 'mouth': [], 'heart': [], 'hands': []}
    all_items = []
    mq = script.get('mirror_quotes') if isinstance(script.get('mirror_quotes'), list) else []
    for it in mq:
        if not isinstance(it, dict) or not it.get('t'):
            continue
        text = _privacy.redact_text(it['t'], redact_list) if redact_list else it['t']
        row = {'t': text, 'd': it.get('d', ''), 'a': AGENT_NAMES.get(it.get('a', ''), it.get('a', ''))}
        all_items.append(row)
        z = it.get('zone')
        if z in zones:
            zones[z].append(row)
    if all_items:
        return all_items, zones
    p = os.path.join(_data_dir(), 'profile', 'mirror.md')
    if os.path.exists(p):
        md = open(p, encoding='utf-8', errors='replace').read()
        items = [{'t': _privacy.redact_text(q, redact_list) if redact_list else q, 'd': d, 'a': AGENT_NAMES.get(a, a)}
                 for d, q, a in re.findall(r'-\s*(\d{4}-\d{2}-\d{2})\s*「([^」]+)」\s*([\w\-]*)', md)]
        if items:
            return items, zones
    return [], zones


def _eyes_agents(rows, ai_eyes_md, script, redact_list=None, blocked=None):
    """每个 AI 一个聊天窗：气泡优先级 eyes_script.agent_bubbles -> ai-eyes.md 工具卡原话 -> 高信噪比抽样。
    支持用完整展示名（如 DeepSeek Harness / Claude Code）或内部 id（dsh / claude-code）写工具卡头。"""
    blocked = blocked or set()
    titles = {}
    for key, t in re.findall(r'^(?:### |\*\*)([\w\- /]+)[：:](.+?)(?:\*\*)?\s*$', ai_eyes_md, re.M):
        raw_k = key.strip()
        parts = [p.strip() for p in raw_k.split('/')] if '/' in raw_k else [raw_k]
        for part in parts:
            aid = _resolve_agent_id(part)
            if aid:
                titles.setdefault(aid, t.strip())
    md_quotes = _tool_md_quotes(ai_eyes_md)
    script_bubbles = script.get('agent_bubbles') if isinstance(script.get('agent_bubbles'), dict) else {}

    stats = collections.defaultdict(list)
    for o in rows:
        stats[o['agent']].append(o)
    for t in list(titles):
        for ag in stats:
            if ag.lower().startswith(t + '-') and ag.lower() not in titles:
                titles[ag.lower()] = titles[t]

    ranked = sorted(stats.items(), key=lambda kv: -len(kv[1]))
    top = ranked[:6] + [(ag, items) for ag, items in ranked[6:] if _resolve_agent_id(ag) in titles]
    out = []
    for ag, items in top:
        lens = sorted(len(o['msg']) for o in items)
        med = lens[len(lens) // 2]
        disp = AGENT_NAMES.get(ag, ag)
        aid = _resolve_agent_id(ag)
        # 气泡三级供料
        chosen = []
        for cand_key, cand_val in script_bubbles.items():
            if _resolve_agent_id(cand_key) == aid and isinstance(cand_val, list):
                chosen = []
                for x in cand_val:
                    if isinstance(x, dict) and x.get('t'):
                        text = _privacy.redact_text(x['t'], redact_list) if redact_list is not None else x['t']
                        chosen.append({'t': text, 'd': x.get('d', '')})
                chosen = chosen[:3]
                break
        if not chosen:
            chosen = [q for q in md_quotes.get(aid, [])
                      if q.get('t') and q['t'] not in blocked and not _is_sensitive_text(q['t'], redact_list)][:3]
        if not chosen:
            chosen = _eyes_typical(items, med, blocked=blocked, redact_list=redact_list)
        pool = [o for o in items if o['msg'] not in blocked and not _is_sensitive_text(o['msg'], redact_list)
                and len(o['msg']) <= 60 and common.is_clean_utterance(o['msg'])]
        if pool:
            longest = max(pool, key=lambda o: len(o['msg']))
        else:
            rest = [o for o in items if o['msg'] not in blocked and not _is_sensitive_text(o['msg'], redact_list)]
            # 该工具没有可展示的原话时，不能拿刚被排除的第一条补位。
            longest = rest[0] if rest else {'msg': '暂无可展示的原话', 'date': ''}
        sample_text = _privacy.redact_text(longest['msg'], redact_list) if redact_list is not None else longest['msg']
        # 该工具专属表达指纹（优先动态挖掘，保证不空；同样过硬门槛与脱敏过滤）
        ag_candidates = [{'text': p['phrase'], 'n': p['count'], 'first': p['first'], 'last': p['last']}
                         for p in common.extract_personal_phrases(items, top_n=5, min_count=2, min_days=1)]
        if not ag_candidates:
            ag_candidates = _eyes_phrases(items, 5)
        ag_phrases = _safe_phrase_candidates(ag_candidates, items, redact_list)
        raw_phrases = _eyes_phrases(items, 5, keep_filler=True)
        out.append({
            'id': ag,
            'agent': disp,
            'n': len(items),
            'median': med,
            'title': titles.get(aid, ''),
            'logo': _agent_logo(ag),
            'phrases': ag_phrases,
            'phrases_raw': _safe_phrase_candidates(raw_phrases, items, redact_list),
            'typical': chosen,
            'sample': {'t': sample_text, 'd': longest['date']},
        })
    return out


def _eyes_lines(data_dir=None, *, md=None):
    """profile/lines.md → 线索墙：兼容 `·`、`-`、`—`、括号等所有状态标题写法。"""
    p = os.path.join(data_dir or _data_dir(), 'profile', 'lines.md')
    if md is None:
        md = _report_text(p)
    out = []
    for sec in re.split(r'\n(?=##+ )', md):
        first = sec.splitlines()[0].strip() if sec.strip() else ''
        hm = re.match(r'^##+\s*(.+)$', first)
        if not hm:
            continue
        head_text = hm.group(1).strip()
        sm_head = _LINE_STATUS_RE.match(head_text)
        if not sm_head:
            continue
        name = sm_head.group(1).strip(' ·•-—')
        st = sm_head.group(2).strip()
        facts, seen = [], set()
        for line in sec.splitlines()[1:]:
            fm = re.match(r'\s*-?\s*(\d{4}-\d{2}(?:-\d{2})?)\s+(.+)', line)
            sm = re.search(r'「([^」]+)」[（(]\s*(\d{4}-\d{2}-\d{2})\s*[）)]', line)
            if fm:
                d, rest = fm.group(1), fm.group(2)
            elif sm:
                d, rest = sm.group(2), '「%s」' % sm.group(1)
            else:
                continue
            q = re.search(r'「([^」]+)」', rest)
            f = {'d': d, 'q': q.group(1) if q else rest.strip('。 ')[:60]}
            if f['d'] + f['q'] not in seen and not _INTERNAL.search(f['q']):
                seen.add(f['d'] + f['q'])
                facts.append(f)
        qm = re.search(r'现在的问题是[：:]\s*(.+)', sec)
        kind = 'closed' if '收线' in st else ('stalled' if '准备' in st or '下文' in st else 'open')
        # 最新日期必须先按完整节点算，再截断展示前 6 个节点，避免丢掉第 7 个之后的进展
        last_date = max((x['d'] for x in facts), default='')
        out.append({'name': name, 'status': st, 'kind': kind, 'facts': facts[:6],
                    'last_date': last_date, 'question': qm.group(1).strip() if qm else ''})
    return out


def _eyes_promises():
    today = datetime.date.today()
    rows = [o for o in _promises_all_layers()
            if o.get('status') == 'open' and valid_date(o.get('date')) and not _INTERNAL.search(o.get('text', ''))]
    for o in rows:
        o['days'] = max(0, (today - datetime.date.fromisoformat(o['date'])).days)
    rows.sort(key=lambda o: -o['days'])
    return [{'text': o['text'], 'd': o['date'], 'days': o['days'], 'ref': o.get('ref', '')} for o in rows]


def build_ai_eyes_page():
    rows = _eyes_rows()
    tpl_p = os.path.join(TPL, 'ai_eyes.html')
    if not rows or not os.path.exists(tpl_p):
        return None
    redact_list = _privacy.load_redact_list(_data_dir())
    blocked = _unsafe_short_texts(rows, redact_list)
    ap = os.path.join(_data_dir(), 'profile', 'ai-eyes.md')
    ai_eyes_md = _report_text(ap)
    policy = _privacy_filter.get()
    script = {} if policy and policy.restricted else _load_eyes_script()
    curated, mirror_zones = _eyes_curated_mirror(script, redact_list)
    raw_group_chat = script.get('group_chat') if isinstance(script.get('group_chat'), list) else []
    group_chat = _sanitize_group_chat(raw_group_chat, redact_list)
    auto_sampled = not bool(script) or not bool(group_chat)
    data = {
        'today': datetime.date.today().isoformat(),
        'total': len(rows),
        'span': [min(o['date'] for o in rows), max(o['date'] for o in rows)],
        'phrases': _safe_phrase_candidates(_eyes_phrases(rows), rows, redact_list),
        'phrases_raw': _safe_phrase_candidates(_eyes_phrases(rows, keep_filler=True), rows, redact_list),
        'mirror': curated or _eyes_mirror(rows, blocked=blocked, redact_list=redact_list),
        'mirror_zones': mirror_zones,
        'group_chat': group_chat,
        'auto_sampled': auto_sampled,
        'sampling_note': '脚本抽样（未经人工精选）' if auto_sampled else '',
        'agents': _eyes_agents(rows, ai_eyes_md, script, redact_list=redact_list, blocked=blocked),
        'lines': _eyes_lines(),
        'promises': _eyes_promises(),
        'hands': _eyes_hands(rows, blocked=blocked, redact_list=redact_list),
    }
    data = _redact_eyes_value(data, redact_list)
    tpl = open(tpl_p, encoding='utf-8').read()
    html = tpl.replace('/*__DATA__*/null', json.dumps(data, ensure_ascii=False).replace('</', '<\\/'))
    return ('html/ai-eyes.html', html)


def write_lines_index():
    """把 lines.md 解析结果落成 data/profile/lines.jsonl，供 self_check 交接缝对账。"""
    p = os.path.join(wm.DATA, 'profile', 'lines.jsonl')
    lines = _eyes_lines()
    if not lines:
        if os.path.exists(p):
            os.remove(p)
        return
    rows = [{
        'name': l['name'], 'kind': l['kind'], 'status': l['status'],
        'last_date': l.get('last_date') or max((x['d'] for x in l['facts']), default=''),
        'question': l['question'],
    } for l in lines]
    common.atomic_write_jsonl(p, rows)


def _promises_all_layers():
    """全局层 + 项目层承诺账本；在 skill 安装包目录执行时不把技能目录当项目层。"""
    rows = []
    policy = _privacy_filter.get()
    for o in common.read_all_promises(_data_dir(), _project.get(os.getcwd()), include_closed=True):
        if policy and not policy.allowed(o):
            continue
        row = dict(o)
        row['_ledger'] = '项目账本' if row.get('_scope') == 'project' else '全局账本'
        rows.append(row)
    return rows


def _promise_card(o, status_label):
    date = o.get('date', '')
    end = o.get('closed_date', '') or date
    try:
        age = max(0, (datetime.date.today() - datetime.date.fromisoformat(date)).days)
    except (TypeError, ValueError):
        age = None
    age_text = '%d 天' % age if age is not None else '日期不明'
    badge_cls = {'open': 'badge-live', 'closed': 'badge-done', 'dropped': 'badge-drop'}.get(o.get('status'), '')
    return ('<article class="promise-card">'
            '<div class="promise-card-head"><span class="mono">%s</span><span class="promise-status badge %s">%s</span></div>'
            '<div class="promise-text">「%s」</div>'
            '<div class="promise-meta">%s · %s%s</div>'
            '</article>'
            % (H.escape(date), H.escape(badge_cls), H.escape(status_label), H.escape(o.get('text', '')),
               H.escape(age_text), H.escape(o.get('_ledger', '')),
               (' · 收线于 %s' % H.escape(end)) if o.get('closed_date') else ''))


def build_tracker():
    sid, eyebrow, title, sub = SECTIONS[2]
    rows = _promises_all_layers()
    open_rows = sorted((o for o in rows if o.get('status') == 'open'), key=lambda o: o.get('date', ''))
    done_rows = sorted((o for o in rows if o.get('status') == 'closed'), key=lambda o: o.get('closed_date', '') or o.get('date', ''), reverse=True)
    drop_rows = sorted((o for o in rows if o.get('status') == 'dropped'), key=lambda o: o.get('closed_date', '') or o.get('date', ''), reverse=True)

    body = []
    if open_rows:
        body.append('<h3>还没做完</h3>')
        body.append('<p class="section-lead">账本里还开着的事。它们是"还没做完"，不是自动判定的失败。</p>')
        body.append('<div class="promise-grid">%s</div>' % ''.join(_promise_card(o, '还没做完') for o in open_rows))
    if done_rows:
        body.append('<h3>办完了</h3>')
        body.append('<div class="promise-grid">%s</div>' % ''.join(_promise_card(o, '办完了') for o in done_rows))
    if drop_rows:
        body.append('<h3>已经收线</h3>')
        body.append('<p class="section-lead">只有账本明确记为不做了的，才放在这里。</p>')
        body.append('<div class="promise-grid">%s</div>' % ''.join(_promise_card(o, '已经收线') for o in drop_rows))
    if not rows:
        body.append('<div class="band"><p>还没记过要做的事。你明确说"帮我记住：我要做 X"时，AI 才会把它记下来。</p></div>')
    return section(sid, eyebrow, title, sub, '\n'.join(body))


def build_desk_page(data_dir=None, range_id='30d', project_dir=None, *, live=False, token='', standalone=False):
    import _desk
    template = Path(TPL) / 'press_desk.html'
    if not template.is_file():
        return None
    if data_dir is None:
        data_dir = wm.DATA
        project_dir = project_dir or os.getcwd()
    payload = _desk.build_desk_payload(data_dir, range_id, project_dir, include_offline_snapshots=not live)
    def sibling(name):
        return name if not standalone and (Path(data_dir).parent / 'products/html' / name).is_file() else ''

    runtime = dict(mode='live' if live else 'static', token=token if live else '',
                   archiveUrl='/archive' if live else sibling('index.html'), eyesUrl='/eyes' if live else sibling('ai-eyes.html'),
                   exportUrl='/api/export' if live else '')
    values = {'DATA': payload, 'RUNTIME': runtime}

    def inject(match):
        # 一次替换两个位置，原话里的占位符和结束标签都不会变成脚本。
        raw = json.dumps(values[match[1]], ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        return raw.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')

    page = re.sub(r'/\*__DESK_(DATA|RUNTIME)__\*/null', inject, template.read_text(encoding='utf-8'))
    return 'html/desk.html', page


def write_out(rel, content):
    p = os.path.join(wm.PRODUCTS, rel)
    common.assert_not_in_skill_dir(p)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    # 临时文件写完再原子替换，渲染中途异常不会破坏上次生成的完整网页
    with common._atomic_file(p) as f:
        f.write(content)
    print('生成 -> products/%s' % rel)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if cmd in ('tracker', 'monthly'):
        print('已并入统一单页（html/index.html）：%s 内容分别见 03 节 / 06 节。直接跑 python render.py all。' % cmd)
        return
    if cmd == 'desk':
        page = build_desk_page()
        if page:
            write_out(*page)
        return
    policy = _privacy.Privacy(wm.DATA)
    if policy.restricted:
        policy.index_sessions(common.read_ledger(Path(wm.DATA) / 'corpus_dedup.jsonl', strict=False))
        _privacy_filter.set(policy)
    for job in (build_unified, build_ai_eyes_page):
        page = job()
        if page:
            write_out(*page)
    if cmd == 'all':
        page = build_desk_page()
        if page:
            write_out(*page)
    write_lines_index()


if __name__ == '__main__':
    main()
