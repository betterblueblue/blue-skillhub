"""只在用户点名时记录停工单、验真卡，或回看开工和交卷线索。"""
import calendar
import datetime as dt
import re
from contextlib import nullcontext
from pathlib import Path

import _common as common
from _privacy import Privacy
import _themes as themes


FREEZES = 'freeze_list.jsonl'
BETS = 'bets.jsonl'
NOTE = '以下为矿脉线索，最终判断须结合上下文核实。'


def _day(value, label='日期'):
    if value is None:
        return dt.date.today().isoformat()
    if isinstance(value, dt.date):
        value = value.isoformat()
    if not common.valid_date(value):
        raise ValueError(f'{label}应为有效日期，格式为 YYYY-MM-DD。')
    return value


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'{label}不能为空。')
    return value.strip()


def _require_date(row, field):
    if not common.valid_date(row.get(field)):
        raise ValueError(f'{field} 应为有效日期，格式为 YYYY-MM-DD。')


def _validate(name, row, seen):
    if not isinstance(row, dict):
        raise ValueError('不是 JSON 对象')
    key = _text(row.get('id'), '编号 id')
    if key in seen:
        raise ValueError('编号重复：' + key)
    _text(row.get('title'), '名称 title')
    _require_date(row, 'created_at')
    status = row.get('status')
    if name == FREEZES:
        _require_date(row, 'updated_at')
        if row.get('mode') not in ('pause', 'drop'):
            raise ValueError('停工方式 mode 只能是 pause 或 drop。')
        if row['mode'] == 'pause' and not common.valid_date(row.get('until')):
            raise ValueError('暂停时请填写有效的解封日期 --until YYYY-MM-DD。')
        if row['mode'] == 'drop':
            if row.get('until') != '':
                raise ValueError('放弃时请留空解封日期 until。')
            if status == 'paused':
                raise ValueError('mode 为 drop 时 status 不能是 paused。')
        if not isinstance(row.get('early_wake'), bool):
            raise ValueError('early_wake 必须是布尔值。')
        if status == 'woken' or row.get('wake_date') != '':
            _require_date(row, 'wake_date')
        if status == 'paused' and (row['wake_date'] or row['early_wake']):
            raise ValueError('暂停中 wake_date 应为空串，early_wake 应为 false。')
        statuses = ('paused', 'dropped', 'woken')
    elif name == BETS:
        if not common.valid_date(row.get('deadline')):
            raise ValueError('请填写有效的截止日期 --deadline YYYY-MM-DD。')
        _text(row.get('win_criteria'), '过线条件 win_criteria')
        _text(row.get('stop_criteria'), '撤退条件 stop_criteria')
        statuses = ('active', 'continue', 'pivot', 'dropped')
        if status == 'active':
            if row.get('settled_at') != '' or row.get('result') != '':
                raise ValueError('待结算时 settled_at 和 result 必须为空串。')
        elif status in statuses:
            _require_date(row, 'settled_at')
            _text(row.get('result'), '结算结果 result')
    else:
        raise ValueError('未知账本。')
    if status not in statuses:
        raise ValueError('状态 status 只能是：' + '、'.join(statuses))
    seen.add(key)


def read_records(data_dir, name, strict=True, *, fail_fast=False, warnings=None):
    seen = set()
    return common.read_ledger(Path(data_dir) / name, strict=strict, fail_fast=fail_fast,
                              validate=lambda row: _validate(name, row, seen), warnings=warnings)


def _validate_rows(path, rows):
    seen = set()
    for n, row in enumerate(rows, 1):
        try:
            _validate(path.name, row, seen)
        except ValueError as exc:
            raise common.ledger_error(path, 1, f'第{n}条记录有误：{exc}') from exc
    return seen


def _append(data_dir, name, row):
    path = Path(data_dir) / name
    common.assert_not_in_skill_dir(path)

    def check(rows, new):
        # 在追加锁内检查旧记录并分配编号，避免两个进程同时取到同一编号。
        seen = _validate_rows(path, rows)
        prefix = 'frz-' if name == FREEZES else 'bet-'
        base = prefix + dt.datetime.now().strftime('%Y%m%d%H%M%S%f')
        new['id'] = base
        seq = 0
        while new['id'] in seen:
            seq += 1
            new['id'] = f'{base}-{seq}'
        _validate(name, new, seen)

    # 关联主题时与归档操作共用锁，避免检查后、写入前主题被归档。
    key = row['theme']
    with common.file_lock(path.with_name('themes.json')) if key else nullcontext():
        if key:
            theme = themes._find(themes.load_themes(data_dir, strict=True), key)
            if theme['status'] != 'active':
                raise ValueError(f'主题已归档：{key}。')
        common.append_jsonl_atomic(path, row, validate=check)
    return row


def _update(data_dir, name, item_id, apply):
    path = Path(data_dir) / name
    common.assert_not_in_skill_dir(path)
    with common.file_lock(path):
        rows = read_records(data_dir, name, fail_fast=True)
        row = next((r for r in rows if r['id'] == item_id), None)
        if row is None:
            raise ValueError(f'找不到编号为 {item_id} 的记录。')
        apply(row)
        _validate_rows(path, rows)
        common.atomic_write_jsonl(path, rows)
    return row


def add_freeze(data_dir, title, mode, until='', reason='', theme='', note='', today=None):
    day = _day(today)
    if mode == 'drop' and until != '':
        raise ValueError('放弃时不能指定 --until。')
    return _append(data_dir, FREEZES, dict(
        created_at=day, title=_text(title, '名称'), mode=mode,
        status='paused' if mode == 'pause' else 'dropped', until=until,
        theme=theme, reason=reason, note=note, updated_at=day, wake_date='', wake_reason='', early_wake=False))


def list_freezes(data_dir, include_all=False, due_on=None, strict=False, *, warnings=None):
    day = dt.date.fromisoformat(_day(due_on))
    rows = read_records(data_dir, FREEZES, strict, warnings=warnings)
    for row in rows:
        left = (dt.date.fromisoformat(row['until']) - day).days if row.get('until') else None
        row.update(days_left=left, due=row['status'] == 'paused' and left is not None and left <= 0)
    return [r for r in rows if include_all or r['status'] == 'paused']


def update_freeze_status(data_dir, item_id, target_status, reason='', today=None):
    if target_status not in ('woken', 'dropped'):
        raise ValueError('只能解封或放弃。')
    day = _day(today)

    def apply(row):
        if row['status'] == 'dropped':
            raise ValueError('这项已经放弃，不能再解封或重复放弃。')
        if row['status'] != 'paused':
            raise ValueError('这项已经解封。')
        row.update(status=target_status, updated_at=day, wake_reason=reason)
        if target_status == 'woken':
            row.update(wake_date=day, early_wake=bool(row.get('until') and day < row['until']))

    return _update(data_dir, FREEZES, item_id, apply)


def add_bet(data_dir, title, deadline, win_criteria, stop_criteria, first_ship='', theme='', today=None):
    return _append(data_dir, BETS, dict(
        created_at=_day(today), title=_text(title, '方向名'), deadline=deadline,
        win_criteria=_text(win_criteria, '过线条件'), stop_criteria=_text(stop_criteria, '撤退条件'),
        first_ship=first_ship, theme=theme, status='active', settled_at='', result=''))


def list_bets(data_dir, include_all=False, today=None, strict=False, *, warnings=None):
    day = dt.date.fromisoformat(_day(today))
    rows = read_records(data_dir, BETS, strict, warnings=warnings)
    for row in rows:
        left = (dt.date.fromisoformat(row['deadline']) - day).days
        row.update(days_left=left, overdue=row['status'] == 'active' and left < 0)
    return [r for r in rows if include_all or r['status'] == 'active']


def settle_bet(data_dir, bet_id, outcome, result, settled_at=None, today=None):
    if outcome not in ('continue', 'pivot', 'drop'):
        raise ValueError('结算只能选 continue、pivot 或 drop。')
    result = _text(result, '真实成绩单')
    current = _day(today)
    day = current if settled_at is None else _day(settled_at, '结算日')
    if day > current:
        raise ValueError('结算日不能晚于今天。')

    def apply(row):
        if row['status'] != 'active':
            raise ValueError('这张验真卡已经结算。')
        row.update(status='dropped' if outcome == 'drop' else outcome, result=result, settled_at=day)

    return _update(data_dir, BETS, bet_id, apply)


_SHIP = re.compile(r'考试|考完|模考|交卷|成绩|分数|投递|投了|简历|面试|笔试|(?<![a-z])offer(?![a-z])|'
                   r'上线|发版|发布|内测|公测|开播|用户反馈|成交|付费|变现|投稿', re.I)
_START = re.compile(r'新想法|新方向|新赛道|新项目|新计划|重做计划|重定计划|重新[制定做]+计划|换(?:个|一个)?(?:方向|赛道)|'
                    r'想做|打算[做开]|准备开|开新坑')
_PREP = re.compile(r'建系统|搭系统|重构|架构|路线图|整理资料|方法论|研究一下|改工具|优化流程|换工具|选工具|准备参加|' + _START.pattern)
_FIELDS = ('msg_id', 'date', 'agent', 'sid', 'proj', 'msg')
_NOT_RESULT = re.compile(r'[?？]|怎么|如何|能不能|是不是|行不行|帮我整理|请问|准备|打算|计划|下周|明天|整理资料|想做|'
                         r'还没|尚未|没有|没|未|别|不要|不想|不能|不打算|不发|不投|不交|不做|算了|先不|吗\s*$|'
                         r'不(?:再|去|过|做|进行|正式|直接|马上|准备|开始)*\s*(?:' + _SHIP.pattern + ')', re.I)
_CODE = re.compile(r'\s*(?:return\b.*|[a-zA-Z_]\w*(?:\.\w+)*\s*\(.*\)\s*;?)\s*')


def _shipped(msg):
    # “没投稿，但已经上线”只算后半句。普通逗号不能把计划或否定和后面的宾语分开。
    return any(_SHIP.search(part) and not _NOT_RESULT.search(part)
               for part in re.split(r'[。；;！!\n]|(?:但(?:是)?|不过|然而)(?=已经|已|今天|我)', msg))


def _messages(data_dir, start, end, policy):
    rows = common.read_source_ledger(Path(data_dir) / 'corpus_dedup.jsonl', message_prefix='line')
    policy.index_sessions(rows)
    clean, seen = [], set()
    for row in rows:
        if row['msg_id'] in seen or not policy.allowed(row):
            continue
        day, msg = row.get('date'), row.get('msg')
        if not common.valid_date(day) or not (start or '') <= day <= (end or '9999-12-31'):
            continue
        if row.get('role', 'user') not in ('user', 'u', 'human') or not isinstance(msg, str) or not msg.strip():
            continue
        if not _CODE.fullmatch(msg) and not common.is_paste_or_code(msg):
            seen.add(row['msg_id'])
            clean.append({k: str(row.get(k) or '') for k in _FIELDS})
    return sorted(clean, key=lambda r: r['date'])


def build_audit_view(data_dir, date_from=None, date_to=None, theme_id=None, project_dir=None, today=None):
    if date_from is not None:
        date_from = _day(date_from, '开始日期')
    if date_to is not None:
        date_to = _day(date_to, '结束日期')
    if date_from and date_to and date_from > date_to:
        raise ValueError('开始日期不能晚于结束日期。')
    day = date_to or _day(today)
    common.read_source_ledger(Path(data_dir) / 'user_writebacks.jsonl')
    common.read_all_promises(data_dir, project_dir, include_closed=True, strict=True)

    def in_scope(row):
        return (not date_to or row['created_at'] <= day) and (theme_id is None or row.get('theme') == theme_id)

    bets = [r for r in list_bets(data_dir, today=day, strict=True) if in_scope(r)]
    freezes = [r for r in list_freezes(data_dir, due_on=day, strict=True) if in_scope(r)]
    policy = Privacy(data_dir)
    rows = _messages(data_dir, date_from, date_to, policy)
    catalog = themes.load_themes(data_dir, True)
    targets = ([themes._find(catalog, theme_id)] if theme_id is not None
               else [t for t in catalog if t['status'] == 'active'])
    links = themes.load_theme_links(data_dir, True, known={t['id'] for t in catalog})
    attention = {}
    selected = rows
    for theme in targets:
        hits = [row for action, row, _ in themes.classify_messages(theme, links, rows)
                if action in ('link', 'candidate')]
        attention[theme['id']] = len(hits)
        if theme_id is not None:
            selected = hits
    external, internal, starts = [], [], {}
    for row in selected:
        msg = row['msg']
        if _shipped(msg):
            external.append(row)
        elif _PREP.search(msg):
            internal.append(row)
        if _START.search(msg):
            group = starts.setdefault(row['date'][:7], [])
            if len(group) < 3:
                group.append(row)
    result = dict(as_of=day, date_range={'from': date_from, 'to': date_to}, total_messages=len(selected),
                external_ship_count=len(external), internal_prep_count=len(internal),
                external_samples=external[-15:], internal_samples=internal[-15:],
                theme_attention=attention, new_starts_by_month=starts,
                overdue_bets=[r for r in bets if r['overdue']], active_bets=bets,
                due_freezes=[r for r in freezes if r['due']], paused_freezes=freezes, note=NOTE)
    return policy.clean(result)


def build_gate_pack(data_dir, idea, keywords=None, months=12, project_dir=None, today=None, *, include_dropped=False):
    idea = _text(idea, '新方向')
    if type(months) is not int or months < 1:
        raise ValueError('回看月数必须为正整数。')
    day = _day(today)
    end = dt.date.fromisoformat(day)
    year, month = divmod(end.year * 12 + end.month - 1 - months, 12)
    if year < 1:
        raise ValueError('回看月数太大。')
    start = dt.date(year, month + 1, min(end.day, calendar.monthrange(year, month + 1)[1]))
    bets = list_bets(data_dir, today=day, strict=True)
    freezes = list_freezes(data_dir, True, day, strict=True)
    common.read_source_ledger(Path(data_dir) / 'user_writebacks.jsonl')
    promises = common.read_all_promises(data_dir, project_dir, include_closed=True, strict=True)
    policy = Privacy(data_dir)
    rows = _messages(data_dir, start.isoformat(), day, policy)
    if isinstance(keywords, str):
        keywords = re.split('[,，]', keywords)
    words = {idea, *(w.strip() for w in keywords or [] if w.strip())}
    # 只按明确词界拆分，避免任意截取两个字就带回私人原话。
    words.update(w for w in re.split(r'[\s,，、/]+', idea) if len(w) >= 2
                 and w not in common.FUNC_WORDS and not _START.fullmatch(w))

    def related(text):
        return any(themes._contains(text, word) for word in words)

    hits, other_starts = [], 0
    for row in rows:
        if related(row['msg']):
            hits.append(row)
        elif _START.search(row['msg']):
            other_starts += 1
    related_promises, other_open = [], 0
    for row in promises:
        if not policy.allowed(row) or (row['status'] != 'open' and not (include_dropped and row['status'] == 'dropped')):
            continue
        if related(row.get('text', '')) or related(row.get('proj', '')):
            related_promises.append({k: v for k, v in row.items() if k != 'ref'})
        elif row['status'] == 'open':
            other_open += 1
    # 不把未经转义的用户文字拼进可执行命令。
    template = ('python scripts/wm.py bet add "方向名" --deadline YYYY-MM-DD '
                '--win "过线硬结果" --stop "撤退硬结果" --first-ship "第一次交卷要做什么"')
    result = dict(idea=idea, active_bets=bets, paused_freezes=[r for r in freezes if r['status'] == 'paused'],
                dropped_freezes=[r for r in freezes if r['status'] == 'dropped'], history_samples=hits[-12:],
                promises=related_promises, other_starts_count=other_starts, other_open_promises_count=other_open,
                bet_command_template=template, note=NOTE)
    return policy.clean(result)
