"""AI 记忆卡、阶段来信和报告证据。公开名片不经过私人资料的读取流程。"""
import datetime as dt
import hashlib
import json
import re
import stat
import uuid
from collections import defaultdict
from pathlib import Path

import _common as common
from _privacy import Privacy, RedactionError, redact_text, scan_privacy
from _registry import norm_agent


SCENES = {'general': '通用习惯', 'coding': '编程偏好', 'writing': '写作风格', 'public': '公开名片'}
PRIVATE = tuple(k for k in SCENES if k != 'public')
MEMORY = 'memory_cards.json'
LETTERS = 'letters_inbox.jsonl'
REPORT = 'report_evidence.json'
_EXTRA = re.compile(
    r'(?<!\d)(?:\d{17}[\dXx]|\d{15})(?!\d)'
    r'|(?<!\d)(?:\+?86[- ]?)?1[3-9]\d[- ]?\d{4}[- ]?\d{4}(?!\d)'
    r'|(?:[a-zA-Z]:[\\/](?!/)|\\\\|(?<![\w:/])/(?!/)|(?<=[:：，。])/(?!/)|/(?=(?:home|Users|tmp|var|etc|opt)/))'
    r'[^\r\n<>"，。；,;）)]+')


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat()


def _signature(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode()).hexdigest()


def _clean(text, words=()):
    # 一起替换重叠的敏感词，避免只遮住长词的一部分。
    return redact_text(text, [*words, *_EXTRA.findall(text)])


def _entries(text):
    scene = 'general'
    for line in re.sub(r'<!--.*?(?:-->|\Z)', '', text, flags=re.S).splitlines():
        line = line.strip()
        if line.startswith('#'):
            scene = 'coding' if re.search('编程|代码|开发', line) else 'writing' if re.search('写作|文风', line) else 'general'
        elif line and not line.startswith(('>', '```', '---')):
            item = re.sub(r'^(?:[-+•]|\*(?!\*)|\d+[.、)])\s*(?:\[[ xX]\]\s*)?', '', line).strip()
            if item:
                yield scene, item


def read_public_text(home):
    path = Path(home) / 'data/layers/public.md'
    # 链接可能把公开文件指向私人账本。只接收独立的普通文件。
    try:
        for part in (path.parent.parent, path.parent, path):
            info = part.lstat()
            if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise ValueError('公开名片不能使用文件或目录链接。')
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError('请用独立的普通文件保存公开名片。')
        return path.read_text(encoding='utf-8-sig')
    except FileNotFoundError:
        return ''


def public_leaks(text):
    return scan_privacy(text) + _EXTRA.findall(text)


def load_public_card_isolated(home):
    cards = []
    for _, item in _entries(read_public_text(home)):
        text = _clean(item)
        cards.append(dict(card_id='public-' + _signature([len(cards), text])[:16], scene='public',
                          text=text, readonly=True, enabled=True, dismissed=False))
    return dict(cards=cards, note='' if cards else '还没有公开名片，请在 data/layers/public.md 填写愿意公开的内容。')


def _require(ok, message):
    if not ok:
        raise ValueError(message)


def _text(value, label):
    _require(isinstance(value, str) and value.strip(), f'{label}必须是非空文字。')
    return value.strip()


def _fields(obj, names, label, optional=''):
    required = set(names.split())
    _require(isinstance(obj, dict) and required <= obj.keys() <= required.union(optional.split()), f'{label}的字段不完整或有多余字段。')


def _strings(values, label):
    _require(isinstance(values, list), f'{label}必须是列表。')
    for value in values:
        _text(value, label)
    return values


def _stamp(value):
    try:
        dt.datetime.fromisoformat(_text(value, '时间'))
    except ValueError:
        raise ValueError('请检查记录时间。') from None


def _json(path):
    value = json.loads(path.read_text(encoding='utf-8-sig'))
    json.dumps(value, allow_nan=False, ensure_ascii=False).encode()
    return value


_policy = Privacy


def _compact(text):
    return ''.join(text.split())


class Sources:
    """一次读取同一份原话及别名。整场会话的排除规则在建索引前生效。"""
    def __init__(self, home, policy=None, *, legacy=False, replies=False, preloaded=None):
        self.home = Path(home)
        data = self.home / 'data'
        self.policy = policy or _policy(data)
        path = data / 'ai_messages.jsonl' if replies else common.corpus_path(data)
        rows = common.read_source_ledger(path) if preloaded is None else preloaded
        if not replies and preloaded is None:
            self.policy.index_sessions(rows)
        self.aliases = common.load_msg_id_aliases(home)
        self.errors, self.by_id, self.visible, self.excluded = {}, {}, [], set()
        if preloaded is not None:
            # 服务已按同一份清单排除不可见会话，复用筛选后的原话。
            self.visible = rows
            self.by_id = {r['msg_id']: r for r in rows}
            return
        for row in rows:
            mid = row.get('msg_id')
            if mid is not None:
                _text(mid, '原话编号')
            if mid and mid in self.by_id:
                self.errors[mid] = '消息编号重复'
                continue
            if mid:
                self.by_id[mid] = row
            if not self.policy.allowed(row):
                self.errors[mid] = '来源已排除'
                if row.get('msg'):
                    self.excluded.add(_compact(row['msg']))
            elif replies:
                if not row.get('msg', '').strip() or row.get('role', 'assistant') not in ('assistant', 'ai', 'a'):
                    self.errors[mid] = '没有 AI 回复'
            elif row.get('role', 'user') not in ('user', 'human', 'u') or not row.get('msg', '').strip():
                self.errors[mid] = '没有用户原话'
            elif common.is_agent_dispatch(row['msg']):
                self.errors[mid] = '不是用户原话'
            else:
                self.visible.append(row)
        if not replies and path.name != 'corpus_dedup.jsonl':
            self.visible = list(common.unique_messages(self.visible, self.aliases))

    def check_anchor(self, anchor):
        mid = anchor['msg_id']
        self.check(mid)
        msg = self.by_id[self.resolve(mid)]['msg']
        _require(_compact(anchor['quote']) in _compact(msg), f'msg_id={mid}：引文与原话不匹配。')

    def resolve(self, mid):
        return common.resolve_msg_id(self.home, mid, aliases=self.aliases)

    def error(self, mid):
        key = self.resolve(mid)
        return self.errors.get(mid) or self.errors.get(key, '' if key in self.by_id else '找不到原话')

    def check(self, mid):
        reason = self.error(mid)
        _require(not reason, f'msg_id={mid}：{reason}。')


def _suggestions(home, policy):
    data = Path(home) / 'data'
    cards = {}

    def suggest(scene, text, sources):
        text = _clean(text, policy.words)
        key = 'suggest-' + _signature([scene, text])[:20]
        cards.setdefault(key, dict(card_id=key, scene=scene, text=text, enabled=False, dismissed=False,
                                   sources=sources, updated_at=_now()))

    # 无来源的旧画像无法逐条核对排除规则。
    if not policy.restricted:
        for name in ('layers/private.md', 'portrait.md', 'profile/portrait.md'):
            path = data / name
            if path.is_file():
                for scene, text in _entries(path.read_text(encoding='utf-8-sig')):
                    suggest(scene, text, dict(tools=[], msg_ids=[]))
    index = None
    for name in ('insights.jsonl', 'profile/insights.jsonl'):
        for row in common.read_ledger(data / name, strict=False):
            text = row.get('fact') or row.get('text')
            if (not isinstance(text, str) or not text.strip() or row.get('status', 'active') not in ('active', 'confirmed')
                    or not policy.allowed(row) or row.get('scene', 'general') not in PRIVATE):
                continue
            evidence = row.get('evidence', [])
            evidence = evidence if isinstance(evidence, list) else [evidence]
            refs = [row] + [e for e in evidence if isinstance(e, dict)]
            if any(not policy.allowed(r) for r in refs):
                continue
            ids = list(dict.fromkeys(mid for _, mid in iter_references(row)))
            if policy.restricted and (not ids or any(not isinstance(e, dict) or not e.get('msg_id') for e in evidence)):
                continue
            if ids:
                index = index or Sources(home, policy)
                if any(index.error(mid) for mid in ids):
                    continue
            tools = [r.get('agent') or r.get('tool') for r in refs]
            tools = [t for t in tools if isinstance(t, str) and t.strip()]
            if not any(norm_agent(t) in policy.agents for t in tools):
                suggest(row.get('scene', 'general'), text, dict(tools=tools, msg_ids=ids))
    return list(cards.values())


def _check_ops(ops):
    _require(isinstance(ops, dict), '操作记录必须按编号保存。')
    for key, sig in ops.items():
        _text(key, '操作编号')
        _require(isinstance(sig, str) and re.fullmatch('[0-9a-f]{64}', sig), '操作内容校验值有误。')


def _sources(value):
    _fields(value, 'tools msg_ids', '记忆来源')
    for name in ('tools', 'msg_ids'):
        _strings(value[name], name)
    return value


def _read_memory(home, policy):
    path = Path(home) / 'data' / MEMORY
    if not path.exists():
        return dict(version=2, cards=_suggestions(home, policy), ops={})
    ledger = _json(path)
    _fields(ledger, 'version cards ops', MEMORY)
    _require(type(ledger['version']) is int and ledger['version'] == 2 and isinstance(ledger['cards'], list),
             '请检查 AI 记忆卡版本和条目。')
    ids = set()
    for card in ledger['cards']:
        _fields(card, 'card_id scene text enabled dismissed sources updated_at', 'AI 记忆卡')
        key = _text(card['card_id'], '卡片编号')
        _require(key not in ids and not key.startswith('public-') and card['scene'] in PRIVATE, '卡片编号重复或场景有误。')
        ids.add(key)
        _text(card['text'], '卡片内容')
        _require(all(type(card[k]) is bool for k in ('enabled', 'dismissed')), '卡片状态必须是布尔值。')
        _sources(card['sources'])
        _stamp(card['updated_at'])
    _require(isinstance(ledger['ops'], dict), '请检查操作记录。')
    for op, entry in ledger['ops'].items():
        _fields(entry, 'card_id signature', '卡片操作')
        _check_ops({op: entry['signature']})
        _require(entry['card_id'] in ids, '操作记录找不到对应的 AI 记忆卡。')
    return ledger


def _visible_cards(home, cards, policy):
    index = None
    for card in cards:
        sources = card['sources']
        if any(norm_agent(t) in policy.agents for t in sources['tools']):
            continue
        if sources['msg_ids']:
            index = index or Sources(home, policy)
            if any(index.error(mid) for mid in sources['msg_ids']):
                continue
        elif policy.restricted and card['card_id'].startswith('suggest-'):
            continue
        yield dict(card, text=_clean(card['text'], policy.words), sources=policy.clean(sources))


def _private_view(home, policy, scene):
    cards = _read_memory(home, policy)['cards']
    selected = (c for c in cards if scene is None or c['scene'] == scene)
    return _visible_cards(home, selected, policy)


def get_memory_view(home, scene=None):
    _require(scene is None or scene in SCENES, '请选择有效的记忆场景。')
    scenes = {key: [] for key in SCENES if scene is None or key == scene}
    notes = []
    if 'public' in scenes:
        public = load_public_card_isolated(home)
        scenes['public'] = public['cards']
        if public['note']:
            notes.append(public['note'])
    if scene != 'public':
        try:
            policy = _policy(Path(home) / 'data')
            for card in _private_view(home, policy, scene):
                scenes[card['scene']].append(card)
        except RedactionError:
            raise
        except (ValueError, OSError):
            if scene is not None:
                raise
            notes.append('无法读取私人记忆卡，请检查本地记录和隐私清单。')
    return dict(scenes=scenes, note=' '.join(notes))


def export_memory_markdown(home, scene):
    if scene == 'public':
        cards = load_public_card_isolated(home)['cards']
        title = SCENES[scene]
    else:
        _require(scene in PRIVATE, '请选择有效的记忆场景。')
        policy = _policy(Path(home) / 'data')
        cards = _private_view(home, policy, scene)
        title = _clean(SCENES[scene], policy.words)
    lines = ['# ' + title, '']
    lines.extend('- ' + '\n  '.join(c['text'].splitlines()) for c in cards if c['enabled'] and not c['dismissed'])
    return '\n'.join(lines) + '\n'


class PublicReadOnly(PermissionError):
    pass


def apply_memory_action(home, fields):
    scene, key = fields.get('scene'), fields.get('card_id', '')
    if str(scene).strip().lower() == 'public' or str(key).strip().startswith('public-'):
        raise PublicReadOnly('公开名片只读，请在 public.md 中修改。')
    action = _text(fields.get('action'), '操作')
    op = _text(fields.get('op_id'), '操作编号')
    _require(scene is None or scene in PRIVATE, '请选择私人记忆场景。')
    _require(action in ('add', 'toggle', 'edit', 'dismiss', 'restore'), '没有这个记忆卡操作。')
    sig = _signature(fields)
    path = Path(home) / 'data' / MEMORY
    with common.file_lock(path):
        policy = _policy(path.parent)
        ledger = _read_memory(home, policy)
        cards, ops = ledger['cards'], ledger['ops']
        if op in ops:
            _require(ops[op]['signature'] == sig, '这个操作编号已用于其他内容。')
            key = ops[op]['card_id']
        elif action == 'add':
            _require(scene in PRIVATE, '请指定私人记忆场景。')
            key = 'card-' + uuid.uuid4().hex
            cards.append(dict(card_id=key, scene=scene, enabled=True, dismissed=False,
                              text=_text(fields.get('text'), '卡片内容'), updated_at=_now(),
                              sources=_sources(fields.get('sources', dict(tools=[], msg_ids=[])))))
        card = next((c for c in cards if c['card_id'] == key), None)
        _require(card and (scene is None or card['scene'] == scene), '没有找到这张 AI 记忆卡。')
        if op not in ops:
            if action == 'edit':
                card['text'] = _text(fields.get('text'), '卡片内容')
            elif action == 'toggle' or action == 'add' and 'enabled' in fields:
                _require(type(fields.get('enabled')) is bool, '请用 true 或 false 表示是否勾选。')
                card['enabled'] = fields['enabled']
            elif action in ('dismiss', 'restore'):
                card['dismissed'] = action == 'dismiss'
            card['updated_at'] = _now()
        view = next(_visible_cards(home, [card], policy), None)
        _require(view, '卡片来源已排除或找不到原话。')
        if op not in ops:
            ops[op] = dict(signature=sig, card_id=key)
            common.atomic_write_json(path, ledger)
        return dict(view, op_id=op)


def _anchors(items):
    _require(isinstance(items, list), '原话出处必须是列表。')
    for anchor in items:
        _fields(anchor, 'quote msg_id', '原话出处')
        _text(anchor['quote'], '原话')
        _text(anchor['msg_id'], '原话编号')
    return items


def _read_letters(home):
    seen, ops = set(), set()

    def validate(row):
        _fields(row, 'letter_id title date body anchors rebuttals archived saved_at op_id ops', '阶段来信')
        for k in ('letter_id', 'title', 'body', 'op_id'):
            _text(row[k], k)
        _require(common.valid_date(row['date']) and type(row['archived']) is bool, '来信日期或移出状态有误。')
        _stamp(row['saved_at'])
        _anchors(row['anchors'])
        _check_ops(row['ops'])
        _require(row['op_id'] in row['ops'] and not ops.intersection(row['ops']), '来信操作编号缺失或重复。')
        ops.update(row['ops'])
        _require(row['letter_id'] not in seen, '来信编号重复。')
        seen.add(row['letter_id'])
        _require(isinstance(row['rebuttals'], list), '反驳记录必须是列表。')
        for item in row['rebuttals']:
            _fields(item, 'rebuttal_id quote note created_at', '反驳记录')
            for k in ('rebuttal_id', 'quote', 'note'):
                _text(item[k], k)
            _stamp(item['created_at'])
            _require(item['rebuttal_id'] not in seen, '反驳编号重复。')
            seen.add(item['rebuttal_id'])

    return common.read_ledger(Path(home) / 'data' / LETTERS, validate=validate)


def _letter_view(row, policy, index):
    result = {k: v for k, v in row.items() if k not in ('ops', 'anchors')}
    result['anchors'] = []
    for anchor in row['anchors']:
        mid = anchor['msg_id']
        found = not index.error(mid)
        result['anchors'].append(dict(anchor, resolved=found, resolved_msg_id=index.resolve(mid) if found else '',
                                      quote=anchor['quote'] if found else '暂时无法定位这条原话。'))
    return policy.clean(result)


def _hidden_letter(row, index):
    if not index or not index.policy.restricted:
        return False
    if any(index.error(a['msg_id']) for a in row['anchors']):
        return True
    text = _compact('\n'.join([row['title'], row['body'], *(r['quote'] + r['note'] for r in row['rebuttals'])]))
    quotes = re.findall(r'[「“"]([^」”"]+)[」”"]', text)
    return any(msg and (msg in text or any(q in msg for q in quotes)) for msg in index.excluded)


def list_letters(home, include_archived=False):
    policy = _policy(Path(home) / 'data')
    rows = [r for r in _read_letters(home) if include_archived or not r['archived']]
    if not rows:
        return []
    index = Sources(home, policy) if policy.restricted or any(r['anchors'] for r in rows) else None
    return [_letter_view(row, policy, index) for row in reversed(rows) if not _hidden_letter(row, index)]


def apply_letter_action(home, fields):
    op = _text(fields.get('op_id'), '操作编号')
    action = _text(fields.get('action'), '操作')
    _require(action in ('save', 'remove', 'restore', 'rebut'), '没有这个来信操作。')
    path = Path(home) / 'data' / LETTERS
    sig = _signature(fields)
    with common.file_lock(path):
        rows = _read_letters(home)
        policy = _policy(path.parent)
        row = next((r for r in rows if op in r['ops']), None)
        replay = row is not None
        if replay:
            _require(row['ops'][op] == sig, '这个操作编号已用于其他内容。')
        elif action == 'save':
            _require(common.valid_date(fields.get('date')), '来信日期请用 YYYY-MM-DD。')
            row = dict(letter_id='letter-' + uuid.uuid4().hex, title=_text(fields.get('title'), '来信标题'),
                       date=fields['date'], body=_text(fields.get('body'), '来信正文'),
                       anchors=_anchors(fields.get('anchors', [])), rebuttals=[], archived=False,
                       saved_at=_now(), op_id=op, ops={})
            rows.append(row)
        else:
            key = _text(fields.get('letter_id'), '来信编号')
            row = next((r for r in rows if r['letter_id'] == key), None)
            _require(row, '没有找到这封阶段来信。')
            if action == 'rebut':
                row['rebuttals'].append(dict(rebuttal_id='reply-' + uuid.uuid4().hex,
                                             quote=_text(fields.get('quote'), '要反驳的话'),
                                             note=_text(fields.get('note'), '你的看法'), created_at=_now()))
            else:
                row['archived'] = action == 'remove'
        index = Sources(home, policy) if policy.restricted or row['anchors'] else None
        _require(not _hidden_letter(row, index), '来信来源已排除或无法核实，已暂隐。')
        if not replay:
            if action == 'save':
                for anchor in row['anchors']:
                    index.check_anchor(anchor)
            row['ops'][op] = sig
            common.atomic_write_jsonl(path, rows)
        return _letter_view(row, policy, index)


def save_letter(home, title, date, body, anchors=None, *, op_id=None):
    return apply_letter_action(home, dict(action='save', title=title, date=date, body=body,
                                          anchors=[] if anchors is None else anchors,
                                          op_id=uuid.uuid4().hex if op_id is None else op_id))


def set_letter_archived(home, letter_id, archived, *, op_id=None):
    _require(type(archived) is bool, '移出状态必须是布尔值。')
    return apply_letter_action(home, dict(action='remove' if archived else 'restore', letter_id=letter_id,
                                          op_id=uuid.uuid4().hex if op_id is None else op_id))


def add_letter_rebuttal(home, letter_id, quote, note, *, op_id=None):
    return apply_letter_action(home, dict(action='rebut', letter_id=letter_id, quote=quote, note=note,
                                          op_id=uuid.uuid4().hex if op_id is None else op_id))


def iter_references(obj, loc='$'):
    if isinstance(obj, list):
        for n, val in enumerate(obj):
            yield from iter_references(val, f'{loc}[{n}]')
    elif isinstance(obj, dict):
        for key, val in obj.items():
            name = f'{loc}.{key}'
            if key == 'msg_id':
                yield name, _text(val, name)
            elif key == 'msg_ids':
                for n, mid in enumerate(_strings(val, name)):
                    yield f'{name}[{n}]', mid
            else:
                yield from iter_references(val, name)


def validate_report_evidence(report):
    _fields(report, 'version updated_at sections claims ai_perspectives', REPORT)
    _require(type(report['version']) is int and report['version'] == 2 and isinstance(report['claims'], list),
             '报告版本应为 2，判断应为列表。')
    _stamp(report['updated_at'])
    sections = report['sections']
    _require(isinstance(sections, (dict, list)), '请按篇保存报告正文。')
    for item in sections.values() if isinstance(sections, dict) else sections:
        _require(isinstance(item, (dict, str)), '请检查分篇正文。')
    seen = set()
    for n, claim in enumerate(report['claims']):
        name = f'claims[{n}]'
        _fields(claim, 'claim_id section text msg_ids tool date', name)
        for k in ('claim_id', 'section', 'text', 'tool'):
            _text(claim[k], f'{name}.{k}')
        _require(common.valid_date(claim['date']), name + ' 日期有误。')
        _require(claim['claim_id'] not in seen, name + ' 判断编号重复。')
        seen.add(claim['claim_id'])
        _require(_strings(claim['msg_ids'], name + '.msg_ids'), name + ' 缺少原话编号。')
    view = report['ai_perspectives']
    _fields(view, 'tool_profiles dialogues', 'AI 视角')
    for key in ('tool_profiles', 'dialogues'):
        _require(isinstance(view[key], list) and all(isinstance(r, dict) for r in view[key]), f'{key} 必须是对象列表。')
    for n, row in enumerate(view['dialogues']):
        name = f'dialogues[{n}]'
        _fields(row, 'speaker text msg_ids safe_share_text', name)
        for key in ('speaker', 'text', 'safe_share_text'):
            _text(row[key], name + '.' + key)
        _strings(row['msg_ids'], name + '.msg_ids')
    list(iter_references(report))
    return report


def load_report_evidence(home):
    path = Path(home) / 'data' / REPORT
    return validate_report_evidence(_json(path)) if path.exists() else None


def report_errors(home, report, index=None):
    index = index or Sources(home)
    replies = None
    for loc, mid in iter_references(report):
        target = index
        if loc.startswith('$.ai_perspectives.dialogues[') and index.resolve(mid).startswith('a_'):
            if replies is None:
                replies = Sources(home, index.policy, replies=True)
            target = replies
        yield loc, mid, target.error(mid)


def save_report_evidence(home, report):
    path = Path(home) / 'data' / REPORT
    validate_report_evidence(report)
    for loc, mid, reason in report_errors(home, report):
        _require(not reason, f'{loc} msg_id={mid}：{reason}。')
    with common.file_lock(path):
        common.atomic_write_json(path, report)


def _dialogues(data):
    report = load_report_evidence(data.parent)
    if report and report['ai_perspectives']['dialogues']:
        return report['ai_perspectives']['dialogues'], REPORT
    for name in ('eyes_script.json', 'profile/eyes_script.json'):
        if (data / name).is_file():
            old = _json(data / name)
            return old.get('group_chat', old.get('dialogues', [])) if isinstance(old, dict) else old, name
    return [], ''


def get_ai_perspectives_view(home, *, preloaded=None):
    data = Path(home) / 'data'
    policy = _policy(data)
    if preloaded:
        policy.blocked_sessions.update(preloaded['blocked'])
    index = Sources(home, policy, legacy=True, preloaded=preloaded.get('rows') if preloaded else None)
    groups = defaultdict(list)
    for row in index.visible:
        tool = norm_agent(str(row.get('agent') or row.get('source') or ''))
        if tool and (not row.get('msg_id') or not index.error(row['msg_id'])):
            groups[tool].append(row)
    profiles = []
    for tool, records in sorted(groups.items()):
        sessions = {str(r.get('sid') or r.get('session_id')) for r in records if r.get('sid') or r.get('session_id')}
        questions = sum(bool(re.search(r'[?？]|怎么|如何|为什么', r['msg'])) for r in records)
        average = round(sum(len(r['msg']) for r in records) / len(records), 1)
        sample = next((r for r in sorted(records, key=lambda r: abs(len(r['msg']) - average))
                       if common.is_clean_utterance(r['msg'])), {})
        profiles.append(dict(tool=_clean(tool, policy.words), session_count=len(sessions), message_count=len(records),
                             style=f'平均每条 {average} 字，其中 {questions} 条有明显问句。',
                             quote=_clean(sample.get('msg', ''), policy.words)[:160], msg_id=sample.get('msg_id', '')))
    comparison = '；'.join(f"{p['tool']}：{p['message_count']} 条消息，{p['style']}" for p in profiles) if len(profiles) > 1 else ''
    items, source = _dialogues(data)
    dialogues = []
    replies = None
    for row in items if isinstance(items, list) else []:
        if not isinstance(row, dict) or not policy.allowed(row):
            continue
        speaker = row.get('speaker') or row.get('agent') or {'me': '我', 'sys': '旁白'}.get(row.get('kind'), '')
        text = row.get('text')
        if not all(isinstance(s, str) and s.strip() for s in (speaker, text)) or norm_agent(speaker) in policy.agents:
            continue
        try:
            ids = [mid for _, mid in iter_references(row)]
        except ValueError:
            continue
        if replies is None and any(index.resolve(mid).startswith('a_') for mid in ids):
            replies = Sources(home, policy, replies=True)
        if (policy.restricted and (source != REPORT or not ids)) or any(
                (replies if index.resolve(mid).startswith('a_') else index).error(mid) for mid in ids):
            continue
        share = row.get('safe_share_text') or text
        if isinstance(share, str):
            dialogues.append(dict(speaker=_clean(speaker, policy.words), text=_clean(text, policy.words),
                                  msg_ids=ids, safe_share_text=_clean(share, policy.words)))
    return dict(tool_profiles=profiles, comparison=comparison, dialogues=dialogues, source=source,
                note='' if dialogues else '还没有可展示的 AI 对谈。')
