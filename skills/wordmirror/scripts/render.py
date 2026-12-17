"""组装行动与复盘单页。实时页面只带本期数据，离线文件只带脱敏的展示内容。"""
import argparse
import json
import re
from pathlib import Path

import _chronicle as chronicle
import _common as common
import _desk as desk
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

def _eyes_lines(data_dir=None, *, md=None):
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


def write_lines_index():
    path = Path(common.DATA) / 'profile/lines.jsonl'
    common.assert_not_in_skill_dir(path)
    lines = _eyes_lines()
    if lines:
        common.atomic_write_jsonl(path, [{k: v for k, v in line.items() if k != 'facts'} for line in lines])
    elif path.exists():
        path.unlink()


def _offline(home):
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
                letters=memory.list_letters(home))


def _display(value, live):
    if isinstance(value, list):
        return [_display(v, live) for v in value]
    if not isinstance(value, dict):
        return value
    result = {}
    for key, item in value.items():
        if not live and key == 'id' and 'msg_id' in value:
            continue
        if key in ('sid', 'proj', 'msg_fp', 'op_id', 'correction_sig', 'content_hash', 'last_msg_id'):
            continue
        if key in ('msg_id', 'resolved_msg_id', 'msg_ids'):
            if not live:
                continue
            key = 'ref' if key == 'msg_id' else 'refs' if key == 'msg_ids' else 'resolved_ref'
        result[key] = _display(item, live)
    return result


def page_data(data_dir, payload, live):
    desk.Privacy(data_dir)
    home = Path(data_dir).parent
    data = {k: v for k, v in payload.items() if k not in ('offline_snapshots', 'ai_eyes', 'letter', 'promises')}
    data['agents'] = [a['id'] for a in payload['ai_eyes']['agents']]
    if live:
        data.pop('search_samples', None)
        data['synced_at'] = chronicle._cache(Path(data_dir)).get('watermark', {}).get('synced_at')
    else:
        data['periods'] = payload['offline_snapshots']
        data.update(_offline(home))
        data['synced_at'] = data['chronicle']['watermark']['synced_at']
    return _display(data, live)


def _json(value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return raw.replace('<', r'\u003c').replace('>', r'\u003e').replace('&', r'\u0026')


def build_desk_page(data_dir=None, range_id='90d', project_dir=None, *, live=False, token='', standalone=False,
                    payload=None, date_from=None, date_to=None):
    data_dir = Path(data_dir or common.DATA)
    if payload is None:
        payload = desk.build_desk_data(data_dir.parent, range_id, project_dir, include_offline_snapshots=not live,
                                       date_from=date_from, date_to=date_to)
    runtime = (dict(mode='live', headers={'X-WM-Token': token}, exportUrl='/api/export',
                    fields={'msg_id': 'ref', 'resolved_msg_id': 'resolved_ref', 'msg_ids': 'refs'})
               if live else dict(mode='static'))
    shell, styles, *scripts = [(ASSETS / name).read_text(encoding='utf-8') for name in MODULES]
    parts = dict(CSP=CSP if live else CSP.replace("'self'", "'none'"), STYLE=styles,
                 RUNTIME=_json(runtime), DATA=_json(page_data(data_dir, payload, live)), SCRIPT='\n'.join(scripts))
    # 只替换骨架中的占位符，原话中的同名字段不能触发第二轮替换。
    return 'html/desk.html', re.sub(r'{{(CSP|STYLE|DATA|RUNTIME|SCRIPT)}}', lambda m: parts[m[1]], shell)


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
