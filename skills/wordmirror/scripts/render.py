"""组装行动与复盘单页。实时页面只带本期数据，离线文件只带脱敏的展示内容。"""
import argparse
import base64
from collections import defaultdict
import hashlib
import json
import re
from pathlib import Path

import _chronicle as chronicle
import _common as common
import _desk as desk
import _letter_pack as letter_pack
import _memory as memory
import _registry


ASSETS = Path(__file__).resolve().parents[1] / 'assets/desk'
MODULES = ('shell.html', 'styles.css', 'art.js', 'work.js', 'review.js', 'app.js')
CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
       "img-src data: blob:; connect-src 'self'; base-uri 'none'; form-action 'none'; script-src-attr 'none'")

# _desk 仍读取已有的工具卡和事项索引。这些适配器只返回字段，不生成页面。
INSIGHT_TYPE = {
    'say_do': '说了没做',
    'recur': '反复提没下文',
    'flip': '前后反差',
    'word_drift': '表达变化',
    'attention_gap': '注意力落差',
    'agent_contrast': '换工具换说法',
    'pattern': '重复模式',
}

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

_resolve_agent_id = _registry.norm_agent

_REFERENCE = re.compile(r'(?<![A-Za-z0-9_.-])(?:[ua]_[A-Za-z0-9_-]+|c-\d+|C[01]\d)(?![A-Za-z0-9_-])')


def _without_ids(text):
    # 只清理编号所在的括号，不改原话里的标点。
    def clean_source(m):
        inner = m[2]
        if not _REFERENCE.search(inner):
            return m[0]
        inner = _REFERENCE.sub('', inner).strip(' \t，,、')
        return m[1] + inner + m[3] if inner else ''

    text = re.sub(r'([（(])([^（）()\r\n]*)([）)])', clean_source, text)
    text = re.sub(r'[，,、][ \t]*(?=' + _REFERENCE.pattern + r'[ \t]*$)', '', text, flags=re.M)
    return _REFERENCE.sub('', text)


_QUOTE_PATTERNS = [
    (re.compile(r'「([^」]+)」[（(]\s*(\d{4}-\d{2}-\d{2})(?:\s*[，,]\s*([^」）)]+))?\s*[）)]'),
     lambda m: (m.group(2), m.group(1), (m.group(3) or '').strip())),
    (re.compile(r'[（(]\s*「([^」]+)」\s*[，,]\s*(\d{4}-\d{2}-\d{2})\s*[）)]'),
     lambda m: (m.group(2), m.group(1), '')),
    (re.compile(r'(\d{4}-\d{2}-\d{2})[ \t]*(?:你说[：:]?|[（(]([^）)\n]+)[）)])?[ \t]*「([^」\n]+)」'
                r'(?:[ \t]*[（(]([^（）()\r\n]{1,60})[）)])?'),
     lambda m: (m.group(1), m.group(3), m.group(4) or m.group(2) or '')),
]


def _extract_quotes(line):
    """一行里抽出带日期的原话，返回 ([(日期, 原话, 来源)...], 剩下的话)。"""
    quotes = []
    line = _without_ids(line)
    for pat, grab in _QUOTE_PATTERNS:
        line = pat.sub(lambda m: (quotes.append(grab(m)), '')[1], line)
    return [(d, q, t.strip(' \t，,、')) for d, q, t in quotes], line.strip()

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

_LINE_STATUS_RE = re.compile(
    r'^(.*?)\s*(?:[·•\-—]+|\s+)?\s*(?:[（(]\s*)?'
    r'(还在走|已经收线|没了下文|一直停在[“"「]?准备做[”"」]?|停在准备做)'
    r'(?:\s*[（(]([^）)]*)[）)])?\s*(?:[）)])?$'
)

_INTERNAL = re.compile(r'\bC[01]\d\b')

def _eyes_lines(data_dir=None, *, md=None, complete=False):
    """profile/lines.md → 线索墙：兼容 `·`、`-`、`—`、括号等所有状态标题写法。"""
    p = Path(data_dir or common.DATA) / 'profile/lines.md'
    if md is None:
        md = p.read_text(encoding='utf-8-sig') if p.is_file() else ''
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
            sm = _QUOTE_PATTERNS[0][0].search(line)
            if fm:
                d, rest = fm.group(1), fm.group(2)
            elif sm:
                d, rest = sm.group(2), '「%s」' % sm.group(1)
            else:
                continue
            q = re.search(r'「([^」]+)」', rest)
            f = {'d': d, 'q': q.group(1) if q else rest.strip() if complete else rest.strip('。 ')[:60]}
            if complete:
                f['quoted'] = bool(q)
            if f['d'] + f['q'] not in seen and not _INTERNAL.search(f['q']):
                seen.add(f['d'] + f['q'])
                facts.append(f)
        qm = re.search(r'现在的问题是[：:]\s*(.+)', sec)
        kind = 'closed' if '收线' in st else ('stalled' if '准备' in st or '下文' in st else 'open')
        # 最新日期必须先按完整节点算，再截断展示前 6 个节点，避免丢掉第 7 个之后的进展
        last_date = max((x['d'] for x in facts), default='')
        out.append({'name': name, 'status': st, 'kind': kind, 'facts': facts if complete else facts[:6],
                    'last_date': last_date, 'question': qm.group(1).strip() if qm else ''})
    return out


def _parts(md, level=2):
    parts = re.split(r'^' + '#' * level + r'[ \t]+(.+?)\s*$', md, flags=re.M)
    return list(zip(parts[1::2], parts[2::2]))


def _items(text):
    for line in text.splitlines():
        line = re.sub(r'^(?:[-+>•]|\d+[.、)])\s*', '', line.strip()).replace('**', '').strip()
        if line and not line.startswith(('#', '<!--', '更新于', '---')):
            yield line


def _table(body):
    for line in body.splitlines():
        if '|' in line and not re.fullmatch(r'[| :\t-]+', line):
            cells = [s.strip().replace('**', '') for s in line.strip().strip('|').split('|')]
            if len(cells) >= 3 and not re.search('次数|频率|用量|工具名|跨天', cells[1]):
                yield cells


def _portrait(md):
    result = dict(one_liner='', basics=[], rules=[], best_way=[], revisions=[], raw=md)
    for title, body in _parts(md):
        items = list(_items(body))
        if '一句话' in title:
            result['one_liner'] = ' '.join(items)
        elif '基本' in title:
            result['basics'] += items
        elif '改错' in title or '上一版' in title:
            result['revisions'] += items
        elif '红线' in title or '脾气' in title:
            result['rules'] += items
        elif '合作' in title:
            result['best_way'] += items
    return result


def _habits(md):
    result = dict(rules=[], phrases=[], tool_roles=[], rhythm=[], raw=md)
    for title, body in _parts(md):
        if '分工' in title:
            result['tool_roles'] += ['：'.join([c[0], '，'.join(c[2:])]) for c in _table(body)]
            result['tool_roles'] += [s for s in _items(body) if '|' not in s]
        elif '常说' in title or '指纹' in title:
            result['phrases'] += [dict(word=c[0], freq=c[1], signal=c[2]) for c in _table(body)]
        elif '节奏' in title or '搭伙' in title:
            result['rhythm'] += list(_items(body))
        elif re.search('说话|沟通|规矩|边界', title):
            result['rules'] += list(_items(body))
    return result


def _passage(title, body, note=False, *, narrative=False):
    quotes, prose = [], []
    question = ''
    for line in _items(body):
        found, rest = _extract_quotes(line)
        for date, text, tool in found:
            quotes.append(dict(date=date, text=text, **({'tool': tool} if note or tool else {})))
        rest = rest.strip(' -—：:')
        if not rest or (found and re.fullmatch('(?:你说|原话)?[。，；]*', rest)):
            continue
        if narrative and found:
            # 引文是句子的一部分时，保留原句；结构化引文仍供前后对照和查出处使用。
            prose.append(_without_ids(line))
        elif rest.endswith(('？', '?')) or rest.startswith('现在的问题是'):
            left, _, question = rest.rpartition('。')
            if left:
                prose.append(left + '。')
        else:
            prose.append(rest)
    return dict(title=title, quotes=quotes, commentary='\n'.join(prose), question=question)


def _discoveries(md, fallback=''):
    parts = re.split(r'^(?:\*\*(.+?)\*\*|###\s+(.+?))[ \t]*$', md, flags=re.M)
    groups = [(parts[i] or parts[i+1], parts[i+2]) for i in range(1, len(parts), 3)]
    if not groups and md.strip():
        groups = [(fallback, md)]
    result = []
    for title, body in groups:
        item = _passage(title, body, narrative=bool(fallback))
        if fallback:
            # 时间轴按原顺序阅读，避免把单独成行的引文和紧随其后的解释拆散。
            item['paragraphs'] = list(_items(_without_ids(body)))
        if item['quotes'] or title:
            result.append(item)
    return result


def _timeline(md):
    # 旧稿有时把出处又单独写在下一行。接回引文，已有出处时不再重复。
    source = r'[（(][ \t]*\d{4}-\d\d-\d\d[ \t]*[，,][ \t]*[^（）()\r\n]+[）)]'
    md = re.sub(r'(」[ \t]*(?:' + source + r')?[。.]?)(?:\s*\n[ \t]*(' + source + r')(?=[ \t]*$))+',
                lambda m: m[1] if re.search(source, m[1]) else '」' + m[2] + m[1][1:], md, flags=re.M)
    result = dict(reconcile=[], stages=[], before_after=[], linked=[], raw=md)
    for title, body in _parts(md):
        if '对账' in title:
            result['reconcile'] = list(_items(re.split(r'^### ', body, flags=re.M)[0]))
        elif '以前的你' in title:
            result['before_after'] = _discoveries(body, title)
        elif '两句话' in title:
            result['linked'] = _discoveries(body, title)
    for title, body in _parts(md, 3):
        m = re.match(r'(.+?)[（(](\d{4}-\d\d[^）)]*)[）)]', title)
        if m:
            result['stages'].append(dict(name=m[1].strip(), span=m[2], text=re.split(r'^## ', body, flags=re.M)[0].strip()))
    return result


def _eyes_report(md):
    result = dict(cards=[], contrasts=[], shared_obs=[], ai_views=[], corrections=[], closing='')
    for title, body in _parts(md):
        text = '## ' + title + '\n' + body.replace('**', '')
        if '看错' in title or '误读' in title:
            _, quotes, prose = _parse_ai_section(text)
            for i, (a, b) in enumerate(zip(quotes[::2], quotes[1::2])):
                result['corrections'].append(dict(ai_quote=a[1], ai_date=a[0], ai_tool=a[2],
                                                   user_quote=b[1], user_date=b[0], user_tool=b[2],
                                                   text=prose[i] if i < len(prose) else ''))
        elif '换了' in title:
            result['contrasts'] += list(_items(body))
        elif '都看' in title:
            result['shared_obs'] += list(_items(body))
        elif '这样看' in title:
            result['ai_views'] += list(_items(body))
        elif '认识你' in title:
            result['closing'] = body.strip()
        else:
            for block in _parse_agent_section(text)[1]:
                if not block['head']:
                    continue
                tool, _, nickname = block['head'].replace('：', ':').partition(':')
                fields = dict(_agent_fields(block['prose']))
                result['cards'].append(dict(tool=tool.strip(), nickname=nickname.strip(), doing=fields.get('主要用来', ''),
                    style=fields.get('在这里怎么说话', ''), brief=fields.get('', ''),
                    quotes=[dict(date=d, text=q, tool=t or tool) for d, q, t in block['quotes']]))
    return result


def _note(md):
    lines = md.strip().splitlines()
    heading = lines.pop(0)[2:].strip() if lines and lines[0].startswith('# ') else ''
    # 旧短笺直接用一级标题点题，新版另有固定栏名。
    title = '' if re.match(r'^(?:给现在的你|首页短笺|短笺)(?:$|[ ·（(])', heading) else heading
    for i, line in enumerate(lines):
        if match := re.fullmatch(r'\s*\*\*(.+?)\*\*\s*', line):
            title = match[1].strip()
            lines.pop(i)
            break
    if not title:
        for i, line in enumerate(lines):
            text = next(_items(line), '')
            if not text or _extract_quotes(text)[0]:
                continue
            title = re.split(r'(?<=[。！？!?])', text, maxsplit=1)[0]
            lines[i] = text[len(title):]
            break
    note = _passage(title, '\n'.join(lines), True)
    note['body'] = note.pop('commentary')
    return dict(note, raw=md)


def _sections(report, data):
    sections = report.get('sections', {})
    for name, part in (sections.items() if isinstance(sections, dict) else enumerate(sections)):
        if isinstance(part, dict):
            name = next((part[k] for k in ('section', 'key', 'id', 'name', 'title') if part.get(k)), name)
            part = next((part[k] for k in ('body', 'text', 'content', 'markdown', 'path', 'file') if part.get(k)), '')
        if not isinstance(part, str):
            continue
        if '\n' not in part and part.endswith('.md'):
            path = (data / part.removeprefix('data/')).resolve()
            if not path.is_relative_to(data.resolve()) or not path.is_file():
                continue
            part = path.read_text(encoding='utf-8-sig')
        yield str(name).replace('-', '_'), part


class Report:
    """页面只取 view。用于核对日期和出处的原话索引留在本机内存里。"""
    def __init__(self, data, policy, rows, day, rules=None):
        self.policy = policy
        rules = rules if rules is not None else chronicle.load_overrides(data)
        self.aliases = common.load_msg_id_aliases(data.parent)
        self.by_id, self.by_day = {}, defaultdict(list)
        for row in rows:
            self.by_id[row['msg_id']] = row
            self.by_day[row['date']].append(row)
        try:
            report = memory.load_report_evidence(data.parent) or {}
        except (ValueError, OSError):
            policy.warnings.append('报告格式不对，暂时只展示能核实的记录。')
            report = {}
        self.claims = defaultdict(list)
        blocked = set()
        for claim in report.get('claims', []):
            key = claim['section'].replace('-', '_')
            ids = [common.resolve_msg_id(None, mid, aliases=self.aliases) for mid in claim['msg_ids']]
            if _resolve_agent_id(claim['tool']) in policy.agents or any(mid not in self.by_id for mid in ids):
                blocked.add(key)
            else:
                self.claims[key].append((self.clean(claim['text']), ids))
        raw = defaultdict(str)
        for key, part in _sections(report, data):
            if key in blocked:
                continue
            # 只要有来源被排除，不展示无法核对的整篇旧文。
            if policy.restricted and (not self.claims[key] or any(
                    not self.match(date, quote) for date, quote, _ in _extract_quotes(part)[0])):
                continue
            raw[key] = self.clean(part)
        self.lines = _eyes_lines(data, md=raw['lines'], complete=True)
        self.stories = {}
        self.action_claims = {}
        self.action_sections = ('lines', 'timeline', 'promises', 'actions', 'projects')
        self.day = day.isoformat()
        self.corrections, self.overdue = [], []
        self._milestones(report.get('milestones', []), rules)
        self.view = dict(has_report=any(raw.values()), updated_at=report.get('updated_at', ''),
            note=_note(raw['note']), portrait=_portrait(raw['portrait']), habits=_habits(raw['habits']),
            lines=[dict(title=line['name'], status=line['status'], question=line['question'],
                        last_date=line['last_date'], nodes=self._nodes(line)) for line in self.lines],
            noticed=_discoveries(raw['noticed']), ai_eyes=_eyes_report(raw['ai_eyes']), timeline=_timeline(raw['timeline']),
            promises=[], insights=[])
        for q in self.view['note']['quotes']:
            q['tool'] = q['tool'] or self.clean(self.match(q['date'], q['text']).get('agent', ''))
        self._ledgers(data, day, rules['insight_replies'])
        self._replies(rules['insight_replies'])
        cards = self.view['ai_eyes']['cards']
        present = {_resolve_agent_id(c['tool']) for c in cards}
        visible = {_resolve_agent_id(r['agent']) for r in self.by_id.values()}
        for tool in sorted((visible & rules['tool_edits'].keys()) - present):
            cards.append(dict(tool=self.clean(tool), doing='', style='', quotes=[], brief=''))
        chronicle.edit_tools(cards, rules, policy)

    def _milestones(self, events, rules):
        lines = {line['name']: line for line in self.lines}
        excluded = {common.resolve_msg_id(None, mid, aliases=self.aliases) for mid in rules['excluded_results']}
        excluded.update(common.resolve_msg_id(None, mid, aliases=self.aliases) for mid in rules['split_nodes'])
        for event in [*events, *rules['added_milestones'].values()]:
            if event['date'] > self.day or _resolve_agent_id(event.get('tool')) in self.policy.agents:
                continue
            refs = [common.resolve_msg_id(None, mid, aliases=self.aliases) for mid in event.get('msg_ids', [])]
            if any(mid in excluded or self.by_id.get(mid, {}).get('date') != event['date'] for mid in refs):
                continue
            name = self.clean(event['line'])
            if name not in lines:
                if self.policy.restricted and not refs:
                    continue
                lines[name] = dict(name=name, status='还在走', kind='open', question='', facts=[], last_date='')
                self.lines.append(lines[name])
            line = lines[name]
            tool = event.get('tool') or (self.by_id[refs[0]]['agent'] if refs else '')
            line.setdefault('events', []).append(dict(d=event['date'], q=self.clean(event['title']), kind=event['kind'],
                                                      refs=refs, tool=self.clean(tool)))
            line['last_date'] = max(line['last_date'], event['date'])
        for name, line in lines.items():
            change = rules['line_statuses'].get(name)
            if change and change['date'] <= self.day:
                line.update(status=change['status'], status_date=change['date'],
                            kind={'进行中': 'open', '已完成': 'closed', '已搁置': 'stalled'}[change['status']])
                line['last_date'] = max(line['last_date'], change['date'])

    @staticmethod
    def _nodes(line):
        nodes = {(f['d'], f['q']): dict(date=f['d'], text=f['q']) for f in line['facts']}
        for e in line.get('events', []):
            nodes[e['d'], e['q']] = dict(date=e['d'], text=e['q'], kind=e['kind'], tool=e['tool'])
        return sorted(nodes.values(), key=lambda n: n['date'])

    def _replies(self, replies):
        timeline = self.view['timeline']
        groups = [self.view['insights'], self.view['noticed'], timeline['before_after'], timeline['linked']]
        # 同一对引文可能同时出现在时间轴和观点页。按这对引文找到同一条回应。
        pairs = {}
        for items in groups:
            for item in items:
                quotes = sorted(item['quotes'], key=lambda q: q['date'])
                title = item.get('fact') or item.get('title') or item.get('commentary')
                key = 'noticed-' + desk._key(title)
                if len(quotes) >= 2:
                    refs = [self.match(q['date'], q['text']).get('msg_id') for q in (quotes[0], quotes[-1])]
                    if all(refs):
                        key = 'shift-' + desk._key(':'.join(refs))
                item['target_id'] = pairs.setdefault(key, item.get('id') or key)
                reply = replies.get(item['target_id']) or replies.get(key)
                if reply:
                    item.update(action=reply['action'], reply=self.clean(reply['note']) or (
                        '认同' if reply['action'] == 'confirm' else ''))
            items[:] = [item for item in items if item.get('action') != 'dismiss']

    def clean(self, text):
        if not isinstance(text, str):
            return ''
        text = re.sub(r'<!--.*?(?:-->|\Z)', '', text, flags=re.S)
        return self.policy.clean(_without_ids(text)).strip()

    def match(self, date, quote):
        if not quote or not common.valid_date(date):
            return {}
        candidates = self.by_day.get(date, ())
        if '[已脱敏]' in quote:
            # 同日有几条遮盖后相同的原话时不猜出处。
            matches = [r for r in candidates if quote == self.clean(r['msg'])]
            return matches[0] if len(matches) == 1 else {}
        return next((r for r in candidates if quote in r['msg']), {})

    def sources(self, section, text):
        ids = []
        for claim, refs in self.claims[section]:
            if claim and text and (claim in text or text in claim):
                ids.extend(refs)
        for date, quote, _ in _extract_quotes(text)[0]:
            if row := self.match(date, quote):
                ids.append(row['msg_id'])
        return list(dict.fromkeys(ids))

    def _ledgers(self, data, day, replies):
        for name in ('promises.jsonl', 'profile/insights.jsonl', 'profile/corrections.jsonl'):
            for row in common.read_ledger(data / name, strict=False):
                evidence = row.get('evidence') or []
                if not isinstance(evidence, list):
                    evidence = [evidence]
                if not self.policy.allowed(row) or any(isinstance(e, dict) and not self.policy.allowed(e) for e in evidence):
                    continue
                try:
                    ids = [common.resolve_msg_id(None, mid, aliases=self.aliases) for _, mid in memory.iter_references(row)]
                except ValueError:
                    continue
                if any(mid not in self.by_id for mid in ids):
                    continue
                date = row.get('date', '')
                ref = self.clean(row.get('ref'))
                if ref and (source := self.match(date, ref)):
                    ids.append(source['msg_id'])
                quotes = []
                for e in evidence:
                    if not isinstance(e, dict):
                        continue
                    d, q = e.get('date') or e.get('d'), self.clean(e.get('msg') or e.get('quote') or e.get('text'))
                    if common.valid_date(d) and q and (source := self.match(d, q)):
                        quotes.append(dict(date=d, text=q))
                        ids.append(source['msg_id'])
                if self.policy.restricted and (not ids or len(quotes) < len(evidence) or
                        (ref and not self.match(date, ref))):
                    continue
                ids = list(dict.fromkeys(ids))
                if name == 'promises.jsonl':
                    text = self.clean(row.get('text'))
                    if not text or row.get('status') != 'open' or not common.valid_date(date):
                        continue
                    days = (day - desk._day(date)).days
                    if days < 0:
                        continue
                    proj = self.clean(row.get('proj'))
                    if re.search(r'[\\/]|^[a-zA-Z]-', proj):
                        proj = desk._project_name(proj)
                    promise = dict(date=date, text=text, proj=proj, days_open=days, ref=ref)
                    self.view['promises'].append(promise)
                    due = row.get('deadline') or row.get('due')
                    if (due < day.isoformat() if common.valid_date(due) else days >= 60):
                        self.overdue.append(promise)
                elif name.endswith('corrections.jsonl'):
                    rule = self.clean(row.get('rule') or row.get('correction'))
                    if rule:
                        self.corrections.append((rule, ref, date if common.valid_date(date) else '', ids))
                else:
                    fact = self.clean(row.get('fact') or row.get('text'))
                    if not fact or row.get('status') not in ('active', 'confirmed', 'dismissed'):
                        continue
                    # 被划掉的账目保留引文关联，供同一对原话的报告条目一起隐藏。
                    if row.get('status') == 'dismissed' and row.get('id') not in replies:
                        continue
                    if not quotes:
                        quotes = [dict(date=self.by_id[mid]['date'], text=self.clean(self.by_id[mid]['msg'])) for mid in ids]
                    self.view['insights'].append(dict(id=self.clean(row.get('id')), fact=fact, status=row['status'], type=self.clean(row.get('type')),
                        question=self.clean(row.get('question')), quotes=quotes, reply=self.clean(row.get('user_reply'))))


def write_lines_index():
    path = Path(common.DATA) / 'profile/lines.jsonl'
    common.assert_not_in_skill_dir(path)
    data = Path(common.DATA)
    if (data / memory.REPORT).is_file():
        policy = desk.Privacy(data)
        lines = Report(data, policy, desk._corpus(data, policy), desk._day()).lines
    else:
        lines = _eyes_lines()
    if lines:
        common.atomic_write_jsonl(path, [{k: v for k, v in line.items() if k != 'facts'} for line in lines])
    elif path.exists():
        path.unlink()


def letter_view(home, include_archived=False):
    """信箱和离线页共用同一份可见范围，不带出原话全文、会话名或文件名。"""
    letters = memory.list_letters(home, include_archived)
    coverage = {}
    if not letters:
        return dict(letters=[], letter_coverage=coverage)
    # 信件自身的出处由 list_letters 核验并脱敏。这里只统计当前可见记录的覆盖范围。
    sources = memory.Sources(home)
    names, months = set(), set()
    first = last = ''
    estimated = 0
    for row in sources.visible:
        day = common.effective_local_date(row) or row.get('date')
        if not common.valid_date(day):
            continue
        agent = row.get('agent') or row.get('source') or ''
        tool = AGENT_NAMES.get(_resolve_agent_id(agent), agent)
        if tool:
            names.add(tool)
        first = min(first or day, day)
        last = max(last, day)
        months.add(int(day[:4]) * 12 + int(day[5:7]))
        confidence = row.get('date_confidence') or ''
        estimated += bool(confidence) and confidence != 'exact'
    if names:
        coverage.update(source_count=len(names), sources=sources.policy.clean(sorted(names)))
    if months:
        coverage.update(start=first, end=last, estimated_dates=estimated,
                        missing_months=max(months) - min(months) + 1 - len(months))
    notes = Path(home) / 'imports/web-notes'
    if notes.is_dir() and not letter_pack._web_notes_excluded(sources.policy, folder=notes):
        coverage['documents'] = sum(1 for path in letter_pack._web_note_paths(notes)
                                    if not letter_pack._web_notes_excluded(sources.policy, path=path))
    return dict(letters=letters, letter_coverage=coverage)


def _offline(home, report=None):
    # 只留近期事项和有代表性的节点，不把整本原话或会话标识复制进网页。
    review = chronicle.get_chronicle_view(home)
    stories = review['stories']
    for story in stories:
        nodes = story['nodes']
        if len(nodes) > 20:
            story['nodes'] = nodes[:1] + nodes[-19:]
    review['stories'] = stories
    review['viewpoint_shifts'] = review['viewpoint_shifts'][:100]
    review['shelved_ideas'] = review['shelved_ideas'][:100]
    review['watermark'] = {'synced_at': review['watermark'].get('synced_at')}
    try:
        perspectives = memory.get_ai_perspectives_view(home)
    except memory.RedactionError:
        raise
    except (ValueError, OSError):
        perspectives = dict(tool_profiles=[], dialogues=[], note='无法读取 AI 视角，请检查本地记录。')
    for profile in perspectives['tool_profiles']:
        if profile['message_count'] < 3:
            profile['quote'] = ''
    return dict(chronicle=review, perspectives=perspectives, memory=memory.get_memory_view(home),
                report=report if report is not None else report_view(home), **letter_view(home))


def report_view(home):
    data = Path(home) / 'data'
    policy = desk.Privacy(data)
    return Report(data, policy, desk._corpus(data, policy), desk._day()).view


def _display(value, live):
    if isinstance(value, list):
        return [_display(v, live) for v in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if not live and (key in ('letter_id', 'rebuttal_id') or (key == 'id' and 'msg_id' in value)):
            continue
        if key in ('sid', 'proj', 'msg_fp', 'op_id', 'correction_sig', 'content_hash', 'last_msg_id'):
            continue
        if key in ('msg_id', 'resolved_msg_id', 'msg_ids'):
            if not live:
                continue
            key = 'ref' if key == 'msg_id' else 'refs' if key == 'msg_ids' else 'resolved_ref'
        result[key] = _display(item, live)
    return result


def page_data(data_dir, payload, live, prepared=None):
    policy = desk.Privacy(data_dir)
    home = Path(data_dir).parent
    data = {k: v for k, v in payload.items() if k not in ('offline_snapshots', 'ai_eyes', 'letter', 'promises')}
    data['agents'] = [a['id'] for a in payload['ai_eyes']['agents']]
    data.pop('search_samples', None)
    if live:
        if 'letter_count' not in data:
            data['letter_count'] = memory.count_visible_letters(home)
        data['synced_at'] = chronicle._cache(Path(data_dir)).get('watermark', {}).get('synced_at')
    else:
        data.update(_offline(home, data.get('report')))
        data['letter_count'] = len(data['letters'])
        data['periods'] = {k: dict(v) if v else v for k, v in payload['offline_snapshots'].items()}
        # 纸面短语已去掉图片标记；离线查原话时保留可见原文，不能把清理后的短语当作原话。
        windows = [data, *(v for v in data['periods'].values() if v)]
        refs = {p['msg_id'] for v in windows for p in v['prep_items']}
        if refs:
            originals = {}
            for row in prepared['rows'] if prepared else desk._corpus(data_dir, policy):
                mid = row['msg_id']
                if mid in refs and '<img' in row['msg'].lower() and len(row['msg']) <= 600:
                    originals[mid] = policy.clean(row['msg'])
            for v in windows:
                v['prep_items'] = [dict(p, full=originals.get(p['msg_id'], p['full'])) for p in v['prep_items']]
        data['synced_at'] = data['chronicle']['watermark']['synced_at']
    # 报告只包含展示字段，承诺里的项目名要保留，不能按会话路径删掉。
    report = data.pop('report', None)
    return dict(_display(data, live), report=report if report is not None else report_view(home))


def _json(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return raw.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')


def build_desk_page(data_dir=None, range_id='90d', project_dir=None, *, live=False, token='', standalone=False,
                    payload=None, date_from=None, date_to=None):
    data_dir = Path(data_dir or common.DATA)
    prepared = {}
    if payload is None:
        payload = desk.build_desk_data(data_dir.parent, range_id, project_dir, include_offline_snapshots=not live,
                                       date_from=date_from, date_to=date_to, preloaded=prepared)
    runtime = (dict(mode='live', headers={'X-WM-Token': token}, exportUrl='/api/export',
                    letterKey='letter_id', fields={'msg_id': 'ref', 'resolved_msg_id': 'resolved_ref', 'msg_ids': 'refs'})
               if live else dict(mode='static'))
    shell, styles, *scripts = [(ASSETS / name).read_text(encoding='utf-8') for name in MODULES]
    parts = dict(CSP=CSP if live else CSP.replace("'self'", "'none'"), STYLE=styles,
                 RUNTIME=_json(runtime), DATA=_json(page_data(data_dir, payload, live, prepared)), SCRIPT='\n'.join(scripts))
    # 只替换骨架中的占位符，原话中的同名字段不能触发第二轮替换。
    page = re.sub(r'{{(CSP|STYLE|DATA|RUNTIME|SCRIPT)}}', lambda m: parts[m[1]], shell)
    if not live:
        # 离线版只放行本页这一段脚本。浏览器计算摘要前会把换行统一成 LF。
        script = page.partition('<script>')[2].partition('</script>')[0].replace('\r\n', '\n')
        digest = base64.b64encode(hashlib.sha256(script.encode('utf-8')).digest()).decode('ascii')
        page = page.replace("script-src 'unsafe-inline'", f"script-src 'sha256-{digest}'", 1)
    return 'html/desk.html', page


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=('all', 'desk'), default='all', nargs='?')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--standalone', action='store_true', help='兼容旧命令，导出始终为独立单页')
    parser.add_argument('--window', '--range', choices=desk.WINDOWS, default='90d')
    args = parser.parse_args()
    path = args.output or Path(common.PRODUCTS) / 'html/desk.html'
    if path.is_dir():
        path /= 'desk.html'
    common.assert_not_in_skill_dir(path)
    _, content = build_desk_page(common.DATA, args.window, Path.cwd(), standalone=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with common._atomic_file(path) as stream:
        stream.write(content)
    print('生成 ->', path if args.output else 'products/html/desk.html')
    if args.command == 'all':
        write_lines_index()


if __name__ == '__main__':
    main()
