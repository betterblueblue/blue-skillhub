"""AI 记忆卡、阶段来信和报告证据。公开名片不经过私人资料的读取流程。"""
import datetime as dt
import hashlib
import json
import re
import stat
import unicodedata
import uuid
from collections import defaultdict
from pathlib import Path

import _common as common
from _privacy import Privacy, RedactionError, redact_text, scan_privacy
from _registry import display_name, norm_agent


SCENES = {'general': '通用习惯', 'coding': '编程偏好', 'writing': '写作风格', 'public': '公开名片'}
PRIVATE = tuple(k for k in SCENES if k != 'public')
MEMORY = 'memory_cards.json'
LETTERS = 'letters_inbox.jsonl'
LETTER_KINDS = ('annual', 'stage')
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
        for part in (Path(home), path.parent.parent, path.parent, path):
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


# 公开页不去私人记录里猜偏好。只给通用写法供本人挑选，确认前不保存。
_PUBLIC_DEFAULTS = ('先说结论，再给出依据。', '用日常用语，遇到术语请举例。', '信息不够时先问清楚，不要猜。')
_PUBLIC_PRIVATE = re.compile(
    r'[@/\\<>「」“”]|\[已脱敏\]|(?:^|\W)[ua]_[\w-]+|(?:msg_id|insights|promises|letters_inbox|memory_cards|corpus_)'
    r'|原话|反差账|私人|私密|阶段来信|账本|手机号|身份证|邮箱|公司|集团|薪资|工资|年薪|月薪|家庭住址|病历|账号|\d{7}'
    r'|[{}]|(?:用户|你)说[：:]|(?:承诺|来信|纠错|发现)[：:]|(?:user_writebacks|report_evidence|corrections|\.jsonl)', re.I)


def public_draft(home):
    return '' if any(_entries(read_public_text(home))) else '\n'.join('- ' + line for line in _PUBLIC_DEFAULTS)


def save_public_draft(home, text, *, confirmed, op_id):
    _require(confirmed is True, '请先确认这些文字都可以公开。')
    op_id = _text(op_id, '操作编号')
    text = _text(text, '公开名片').replace('\r\n', '\n')
    check = unicodedata.normalize('NFKC', text)
    compact = re.sub(r'[\s.()\-]', '', check)
    _require(len(text) <= 1000 and any(_entries(text)) and not any(
        unicodedata.category(c).startswith('C') for c in text if c != '\n'), '请用简短的普通文字填写公开偏好。')
    _require(not public_leaks(check) and not _PUBLIC_PRIVATE.search(compact) and _clean(text) == text,
             '名片里有隐私、引文或路径，请删去后再保存。')
    path = Path(home) / 'data/layers/public.md'
    read_public_text(home)  # 创建锁文件前也要排除目录链接。
    with common.file_lock(path):
        old = read_public_text(home)
        if old.strip() != text:
            _require(not any(_entries(old)), '已有公开名片，请刷新页面，不要用草稿覆盖。')
            with common._atomic_file(path) as stream:
                stream.write(text + '\n')
    return dict(op_id=op_id, saved=True)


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


_CODING = re.compile(r'代码|开发|架构|编程|仓库|提交|调度|模型|测试|调试|接口|隐私|进库|分支|脚本|程序|改文件|动手改|直接改|分工|git|codex|claude', re.I)
_WRITING = re.compile(r'写作|写稿|文风|文案|说人话|黑话|白话|表达|套路|大纲|真题|文档|措辞|添油加醋|啰嗦|语气|术语|套话|翻译腔|口语|修辞|润色|文章')
_BIO = re.compile(r'毕业|就读|任职|履历|工作经历|家庭情况|父母|出生|学历|薪资|改错要认|姓名|性别')


def _scene(text):
    if _WRITING.search(text):
        return 'writing'
    return 'coding' if _CODING.search(text) else 'general'


def _suggestions(home, policy):
    import render
    import _desk as desk
    data = Path(home) / 'data'
    cards = {}

    def suggest(scene, text, sources):
        text = _clean(render._without_ids(text), policy.words).strip()
        if re.fullmatch(r'[（(][^（）()]*?(?:详细版在|见\s*《|详见)[^（）()]*[）)]。?', text):
            return
        if not text or _BIO.search(text) or sum(c['scene'] == scene for c in cards.values()) >= 8:
            return
        key = 'suggest-' + _signature([scene, text])[:20]
        cards.setdefault(key, dict(card_id=key, scene=scene, text=text, enabled=False, dismissed=False,
                                   sources=sources, updated_at=_now()))

    report = render.Report(data, policy, desk._corpus(data, policy), desk._day())

    def rule(section, line, ids=None, *, general=True):
        if not line:
            return
        if ids is None:
            ids = report.sources(section, line)
        if policy.restricted and not ids:
            return
        tools = list(dict.fromkeys(report.by_id[mid]['agent'] for mid in ids if report.by_id[mid]['agent']))
        _, text = render._extract_quotes(line)
        text = text.lstrip(' —-:：')
        # 引文后的句号留在正文，去掉原本连接正文和引文的破折号。
        end = '。' if text.endswith('。') else ''
        text = text.rstrip('。—-:：，,、 ') + end
        if not 3 <= len(text) <= 160 or desk._SYSTEM.search(text) or _BIO.search(line):
            return
        scene = _scene(text)
        if scene == 'general' and not general:
            return
        if section == 'portrait' and line == portrait.get('one_liner') and not re.search('先|别|不要|喜欢|习惯|希望|偏好', text):
            return
        suggest(scene, text, dict(tools=tools, msg_ids=ids))

    portrait, habits = report.view['portrait'], report.view['habits']
    if not policy.restricted:
        path = data / 'layers/private.md'
        if path.is_file():
            for scene, text in _entries(path.read_text(encoding='utf-8-sig')):
                suggest(scene, text, dict(tools=[], msg_ids=[]))
        # 旧档案只取明确的合作段落，兼容早期没有小节标题的短清单。
        for key, parse in [('portrait', render._portrait), ('habits', render._habits)]:
            if report.view[key]['raw'] or (data / REPORT).exists():
                continue
            for folder in (data / 'profile', data):
                path = folder / (key + '.md')
                if not path.is_file():
                    continue
                raw = path.read_text(encoding='utf-8-sig')
                if key == 'portrait':
                    portrait = parse(raw)
                    if not render._parts(raw):
                        for scene, text in _entries(raw):
                            if len(text) <= 60 and re.search('先|别|不要|少用|说|只用|写|避免', text):
                                rule(key, text)
                else:
                    habits = parse(raw)
                break
    for text, _, _, ids in report.corrections:
        rule('corrections', text, ids)
    for text in habits['rules'] + habits['tool_roles']:
        rule('habits', text, general=False)
    for text in portrait['best_way'] + portrait['rules'] + [portrait['one_liner']]:
        rule('portrait', text)
    for text in habits['rhythm']:
        rule('habits', text)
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
            if row.get('scene') in PRIVATE and not any(norm_agent(t) in policy.agents for t in tools):
                suggest(row['scene'], text, dict(tools=tools, msg_ids=ids))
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
    ledger = _read_memory(home, policy)
    cards = ledger['cards']
    data = Path(home) / 'data'
    if (data / MEMORY).is_file() and ((data / REPORT).is_file() or (data / 'profile/corrections.jsonl').is_file()):
        # 旧版本保存过整批建议。用户动过的卡片原样保留，没动过的只在预览时换成新建议。
        touched = {entry['card_id'] for entry in ledger['ops'].values()}
        cards = [c for c in cards if (not c['card_id'].startswith('suggest-') or c['card_id'] in touched
                                     or c['enabled'] or c['dismissed'])]
        kept = {c['card_id'] for c in cards}
        cards.extend(c for c in _suggestions(home, policy) if c['card_id'] not in kept)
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
        if not card and isinstance(key, str) and key.startswith('suggest-'):
            card = next((c for c in _suggestions(home, policy) if c['card_id'] == key), None)
            if card:
                cards.append(card)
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
        _fields(row, 'letter_id title date body anchors rebuttals archived saved_at op_id ops', '来信', 'kind scope')
        _require(row.setdefault('kind', 'stage') in LETTER_KINDS, '来信类型只能是 annual 或 stage。')
        if 'scope' in row:
            _validate_scope(row['scope'])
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


def _anchor_meta(index, msg_id):
    """尽力补齐锚点对应的工具、日期和日期精度，旧信或无法定位时返回空串。"""
    blank = dict(tool='', date='', date_confidence='')
    if index is None or not isinstance(msg_id, str) or not msg_id:
        return blank
    try:
        if index.error(msg_id):
            return blank
        row = index.by_id.get(index.resolve(msg_id))
    except Exception:
        return blank
    if not isinstance(row, dict):
        return blank
    agent = row.get('agent') or row.get('source') or ''
    return dict(tool=display_name(agent) if agent else '',
                date=common.effective_local_date(row) or str(row.get('date') or ''),
                date_confidence=str(row.get('date_confidence') or ''))


def _letter_view(row, policy, index, resolved_anchors=None):
    result = {k: v for k, v in row.items() if k not in ('ops', 'anchors')}
    if resolved_anchors is not None:
        anchors = []
        for anchor in resolved_anchors:
            item = dict(anchor)
            meta = _anchor_meta(index, item.get('msg_id'))
            for key, value in meta.items():
                item.setdefault(key, value)
                if not item.get(key):
                    item[key] = value
            anchors.append(item)
        return policy.clean(dict(result, anchors=anchors))
    result['anchors'] = []
    for anchor in row['anchors']:
        mid = anchor['msg_id']
        found = not index.error(mid)
        meta = _anchor_meta(index, mid) if found else dict(tool='', date='', date_confidence='')
        result['anchors'].append(dict(anchor, resolved=found, resolved_msg_id=index.resolve(mid) if found else '',
                                      quote=anchor['quote'] if found else '暂时无法定位这条原话。', **meta))
    return policy.clean(result)


def _hidden_letter(row, index):
    if not index or not index.policy.restricted:
        return False
    if any(index.error(a['msg_id']) for a in row['anchors']):
        return True
    text = _compact('\n'.join([row['title'], row['body'], *(r['quote'] + r['note'] for r in row['rebuttals'])]))
    quotes = re.findall(r'[「“"]([^」”"]+)[」”"]', text)
    return any(msg and (msg in text or any(q in msg for q in quotes)) for msg in index.excluded)


def _letter_text(text):
    # 年度信只统一换行符和首尾空白，保留原话里的空格和标点。
    return text.replace('\r\n', '\n').strip()


_NEGATION_RE = re.compile(
    r'还没|尚未|没有|并未|未曾|从未|从没|不想|不愿|不要|不再|不打算|不准备|不能|不会|不敢|'
    r'(?<!差)不(?!错|少|久|断|同|管|如|仅|但|过|然|停|知|觉)|'
    r'没(?!想到|想|料到|准|错|关系|问题|多久)|放弃|拒绝|否认|并非|不是|算了|停止|取消|'
    r'(?<![特分区级类性告识])别(?!人)')


def _normalize_verify_range(year=None, date_from=None, date_to=None):
    """校验并返回 (from, to) 日期范围；未传范围时返回 (None, None)。"""
    if year is not None:
        if date_from is not None or date_to is not None:
            raise ValueError('年份（--year）与起止日期（--from/--to）不能同时填写。')
        if isinstance(year, bool):
            raise ValueError('年份请用四位数字，例如 2025。')
        if isinstance(year, int):
            value = year
        elif isinstance(year, str) and re.fullmatch(r'\d{4}', year.strip()):
            value = int(year.strip())
        else:
            raise ValueError('年份请用四位数字，例如 2025。')
        if not 1000 <= value <= 9999:
            raise ValueError('年份请用四位数字，例如 2025。')
        return f'{value:04d}-01-01', f'{value:04d}-12-31'
    if isinstance(date_from, dt.datetime):
        date_from = date_from.date()
    if isinstance(date_to, dt.datetime):
        date_to = date_to.date()
    if isinstance(date_from, dt.date):
        date_from = date_from.isoformat()
    if isinstance(date_to, dt.date):
        date_to = date_to.isoformat()
    for label, value in (('开始日期', date_from), ('结束日期', date_to)):
        if value is not None and (not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value)
                                  or not common.valid_date(value)):
            raise ValueError(f'{label}请用有效日期，格式为 YYYY-MM-DD。')
    if date_from and date_to and date_from > date_to:
        raise ValueError('开始日期不能晚于结束日期。')
    return date_from, date_to


def _validate_scope(scope):
    """校验来信保存的取材范围 scope，只允许 year 或 from/to 两种写法。"""
    _require(isinstance(scope, dict) and scope and set(scope) <= {'year', 'from', 'to'},
             '来信取材范围 scope 格式有误。')
    if 'year' in scope:
        _require('from' not in scope and 'to' not in scope, '来信取材范围 scope 格式有误。')
        _normalize_verify_range(year=scope['year'])
    else:
        _require(any(scope.get(key) is not None for key in ('from', 'to')),
                 '来信取材范围 scope 格式有误。')
        _normalize_verify_range(date_from=scope.get('from'), date_to=scope.get('to'))


def _scope_from_fields(fields):
    """从 year/from/to 生成可保存的规范 scope；没传范围返回 None。"""
    if not any(fields.get(key) is not None for key in ('year', 'date_from', 'date_to')):
        return None
    range_from, range_to = _normalize_verify_range(
        fields.get('year'), fields.get('date_from'), fields.get('date_to'))
    if fields.get('year') is not None:
        return {'year': int(range_from[:4])}
    scope = {}
    if fields.get('date_from') is not None:
        scope['from'] = range_from
    if fields.get('date_to') is not None:
        scope['to'] = range_to
    return scope


def _scope_kwargs(row):
    """读取旧/新来信保存的 scope，交给 _verify_letter 复验；旧信缺该字段返回空 kwargs。"""
    scope = row.get('scope')
    if not isinstance(scope, dict):
        return {}
    if 'year' in scope:
        return {'year': scope['year']}
    return {'date_from': scope.get('from'), 'date_to': scope.get('to')}


def _negation_warnings(body, valid_anchors, index):
    warnings = []
    seen = set()
    for n, (anchor, key) in enumerate(valid_anchors, 1):
        try:
            source = _letter_text(index.by_id[key]['msg'])
        except (KeyError, TypeError, AttributeError):
            continue
        quote = _letter_text(anchor['quote'])
        src_at = source.find(quote)
        if src_at < 0:
            continue
        source_before = source[max(0, src_at - 8):src_at]
        src_hit = _NEGATION_RE.search(source_before)
        if not src_hit:
            continue
        occurrences = []
        start = 0
        while True:
            at = body.find(quote, start)
            if at < 0:
                break
            occurrences.append(at)
            start = at + max(1, len(quote))
        if any(_NEGATION_RE.search(body[max(0, at - 8):at]) for at in occurrences):
            continue
        marker = (anchor['msg_id'], quote)
        if marker in seen:
            continue
        seen.add(marker)
        around = source[max(0, src_at - 12):min(len(source), src_at + len(quote) + 12)]
        warnings.append(
            f'第{n}条原话（msg_id={anchor["msg_id"]}）在原文里紧邻否定词“{src_hit.group(0)}”，'
            f'信里引用时前 8 字没有带上对应的否定语境，请复读整句确认没有断章取义：原文附近“{around}”。')
    return warnings


def _double_quote_warnings(body):
    warnings = []
    for match in re.finditer(r'“([^“”]{6,})”', body):
        snippet = match.group(1).strip()
        if len(snippet) >= 6:
            warnings.append(
                f'正文里出现中文双引号引语“{snippet[:40]}”，直接引文应统一用「」并登记原话出处，'
                '请核查是否漏标出处，或是否把转述写成了原话。')
    return warnings


def _verify_letter(row, index, *, year=None, date_from=None, date_to=None, policy=None):
    kind = row['kind']
    range_from, range_to = _normalize_verify_range(year, date_from, date_to)
    errors, warnings, resolved, valid = [], [], [], []
    valid_candidates = []
    if kind not in LETTER_KINDS:
        errors.append('来信类型只能是 annual 或 stage。')
    for key, label in (('title', '来信标题'), ('body', '来信正文')):
        if not isinstance(row[key], str) or not row[key].strip():
            errors.append(f'{label}必须是非空文字。')
    if not common.valid_date(row['date']):
        errors.append('来信日期请用有效的 YYYY-MM-DD。')
    title = row['title'] if isinstance(row['title'], str) else ''
    body = _letter_text(row['body']) if isinstance(row['body'], str) else ''
    quotes = [_letter_text(q) for q in re.findall(r'「([^「」]*)」', body)]
    if kind == 'annual':
        if len(quotes) != body.count('「') or len(quotes) != body.count('」'):
            errors.append('正文中的「」必须成对使用，不能嵌套。')
        if not any(quotes):
            errors.append('年度来信至少需要一处用「」标出的直接引文。')

    anchors = row['anchors']
    if not isinstance(anchors, list):
        errors.append('原话出处必须是列表。')
        anchors = []
    matched = set()
    for n, anchor in enumerate(anchors, 1):
        try:
            _anchors([anchor])
            valid.append(anchor)
            mid = anchor['msg_id']
            quote = _letter_text(anchor['quote'])
            if kind == 'annual':
                if quote not in body:
                    errors.append(f'第{n}条原话出处的引文没有出现在正文中。')
                index.check(mid)
                key = index.resolve(mid)
                _require(not key.startswith('a_'), '不能引用 AI 回复作为用户原话。')
                _require(quote in _letter_text(index.by_id[key]['msg']), '引文与用户原话不逐字匹配。')
            else:
                index.check_anchor(anchor)
                key = index.resolve(mid)
            matched.add(quote)
            source_row = index.by_id[key] if index is not None else None
            day = common.effective_local_date(source_row) if isinstance(source_row, dict) else ''
            if range_from or range_to:
                scope_label = f'{range_from or "最早"} 至 {range_to or "最新"}'
                if not common.valid_date(day):
                    errors.append(
                        f'第{n}条原话出处无法确认日期，不能确认是否在指定范围 {scope_label} 内。')
                elif (range_from and day < range_from) or (range_to and day > range_to):
                    errors.append(
                        f'第{n}条原话出处超出指定范围：原话日期 {day} 不在 {scope_label} 内。')
            valid_candidates.append((n, anchor, key))
            resolved.append(dict(anchor, resolved=True, resolved_msg_id=key, **_anchor_meta(index, mid)))
        except ValueError as exc:
            errors.append(f'第{n}条原话出处有误，{exc}')
    if kind == 'annual':
        # 一条有效出处可以覆盖多次相同的直接引文，顺序不影响核验。
        for n, quote in enumerate(quotes, 1):
            if quote not in matched:
                errors.append(f'正文第{n}处引文没有对应的有效原话出处。')
    if _hidden_letter(dict(row, title=title, body=body, anchors=valid), index):
        errors.append('来信来源已排除或无法核实，已暂隐。')
        resolved = []
    # 风险提醒不阻断合法引用：否定语境缺失和中文双引号引语都请写信人复读核查。
    if index is not None and valid_candidates:
        warnings.extend(_negation_warnings(body, [(anchor, key) for _, anchor, key in valid_candidates], index))
    warnings.extend(_double_quote_warnings(body))
    if policy is None and index is not None:
        policy = getattr(index, 'policy', None)
    if policy is not None:
        # 核验与否定语境判断仍基于原文；返回给用户的内容统一脱敏，避免泄漏敏感词。
        errors = policy.clean(errors)
        warnings = policy.clean(warnings)
        resolved = policy.clean(resolved)
    return dict(ok=not errors, kind=kind if isinstance(kind, str) else '', errors=errors, warnings=warnings,
                quote_count=len(quotes), resolved_anchors=resolved)


def verify_letter(home, *, title, date, body, anchors=None, kind='stage', year=None, date_from=None, date_to=None) -> dict:
    row = dict(title=title, date=date, body=body, anchors=[] if anchors is None else anchors,
               kind=kind, rebuttals=[])
    policy = _policy(Path(home) / 'data')
    index = Sources(home, policy) if policy.restricted or row['anchors'] else None
    return _verify_letter(row, index, year=year, date_from=date_from, date_to=date_to, policy=policy)


def verify_saved_letters(home) -> list[dict]:
    rows = [row for row in _read_letters(home) if not row['archived']]
    if not rows:
        return []
    policy = _policy(Path(home) / 'data')
    index = Sources(home, policy) if policy.restricted or any(r['anchors'] for r in rows) else None
    return [dict(_verify_letter(row, index, policy=policy, **_scope_kwargs(row)), letter_id=row['letter_id'])
            for row in rows]


def count_visible_letters(home) -> int:
    rows = [row for row in _read_letters(home) if not row['archived']]
    if not rows:
        return 0
    policy = _policy(Path(home) / 'data')
    if not policy.restricted:
        return len(rows)
    index = Sources(home, policy)
    return sum(not _hidden_letter(row, index) for row in rows)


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
    kind = fields.get('kind', 'stage')
    _require(kind in LETTER_KINDS, '来信类型只能是 annual 或 stage。')
    path = Path(home) / 'data' / LETTERS
    # 旧版阶段信的操作签名没有 kind，补写默认值后重试仍算同一次操作。
    sig = _signature({k: v for k, v in fields.items() if k != 'kind' or kind != 'stage'})
    with common.file_lock(path):
        rows = _read_letters(home)
        policy = _policy(path.parent)
        resolved = None
        has_range = any(fields.get(key) is not None for key in ('year', 'date_from', 'date_to'))
        scope = _scope_from_fields(fields) if has_range else None
        if action == 'save' and (kind == 'annual' or has_range):
            result = verify_letter(home, title=fields.get('title'), date=fields.get('date'),
                                   body=fields.get('body'), anchors=fields.get('anchors'), kind=kind,
                                   year=fields.get('year'), date_from=fields.get('date_from'),
                                   date_to=fields.get('date_to'))
            _require(result['ok'], ' '.join(result['errors']))
            resolved = result['resolved_anchors'] if kind == 'annual' else None
        row = next((r for r in rows if op in r['ops']), None)
        replay = row is not None
        if replay:
            _require(row['ops'][op] == sig, '这个操作编号已用于其他内容。')
        elif action == 'save':
            _require(common.valid_date(fields.get('date')), '来信日期请用 YYYY-MM-DD。')
            row = dict(letter_id='letter-' + uuid.uuid4().hex, title=_text(fields.get('title'), '来信标题'),
                       date=fields['date'], body=_text(fields.get('body'), '来信正文'), kind=kind,
                       anchors=_anchors(fields.get('anchors', [])), rebuttals=[], archived=False,
                       saved_at=_now(), op_id=op, ops={})
            if scope is not None:
                row['scope'] = scope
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
        index = None
        if resolved is None or replay:
            index = Sources(home, policy) if policy.restricted or row['anchors'] else None
            _require(not _hidden_letter(row, index), '来信来源已排除或无法核实，已暂隐。')
        if not replay:
            if action == 'save' and kind == 'stage':
                for anchor in row['anchors']:
                    index.check_anchor(anchor)
            row['ops'][op] = sig
            common.atomic_write_jsonl(path, rows)
        return _letter_view(row, policy, index, resolved)


def save_letter(home, title, date, body, anchors=None, *, kind='stage', op_id=None,
                year=None, date_from=None, date_to=None):
    fields = dict(action='save', title=title, date=date, body=body, kind=kind,
                  anchors=[] if anchors is None else anchors,
                  op_id=uuid.uuid4().hex if op_id is None else op_id)
    if year is not None:
        fields['year'] = year
    if date_from is not None:
        fields['date_from'] = date_from
    if date_to is not None:
        fields['date_to'] = date_to
    return apply_letter_action(home, fields)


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
    _fields(report, 'version updated_at sections claims ai_perspectives', REPORT, 'milestones')
    milestones = report.get('milestones', [])
    _require(isinstance(milestones, list), 'milestones 必须是列表。')
    ids = set()
    for n, row in enumerate(milestones):
        name = f'milestones[{n}]'
        _fields(row, 'id date line kind title msg_ids', name, 'tool')
        for field in ('id', 'line', 'title', 'tool'):
            if field in row:
                _text(row[field], name + '.' + field)
        key = row['id'].strip()
        _require(key not in ids, name + ' 里程碑编号重复。')
        ids.add(key)
        _require(common.valid_date(row['date']), name + ' 日期有误。')
        _require(row['kind'] in ('done', 'progress', 'prep'), name + ' 只能填 done、progress 或 prep。')
        _require(_strings(row['msg_ids'], name + '.msg_ids'), name + ' 缺少原话编号。')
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
    # 里程碑逐条核对同日的用户原话，不走对谈允许 AI 回复的分支。
    for n, event in enumerate(report.get('milestones', [])):
        for j, mid in enumerate(event['msg_ids']):
            reason = index.error(mid)
            if not reason and index.by_id[index.resolve(mid)].get('date') != event['date']:
                reason = '里程碑日期与原话日期不符'
            yield f'$.milestones[{n}].msg_ids[{j}]', mid, reason
    for loc, mid in iter_references({k: v for k, v in report.items() if k != 'milestones'}):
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
    import _chronicle as chronicle
    rules = preloaded['rules'] if preloaded else chronicle.load_overrides(data)
    chronicle.edit_tools(profiles, rules, policy)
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
