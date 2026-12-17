"""主题归类、对照和回头验账。候选原话不等于用户确认。"""
import datetime as dt
import json
import re
from contextlib import contextmanager
from pathlib import Path

import _common as common
from _registry import norm_agent


def _writable(data_dir, filename):
    path = Path(data_dir) / filename
    common.assert_not_in_skill_dir(path)
    return path


def _strings(values, lower=False):
    if isinstance(values, str):
        values = re.split('[,，]', values)
    if not isinstance(values, list) or not all(isinstance(v, str) for v in values):
        raise ValueError('请提供文字列表。')
    return list(dict.fromkeys(v.strip().lower() if lower else v.strip() for v in values if v.strip()))


def _validate(themes):
    if not isinstance(themes, list):
        raise ValueError('主题必须按列表保存。')
    seen = set()
    for row in themes:
        key = row.get('id') if isinstance(row, dict) else None
        if not isinstance(key, str) or not re.fullmatch(r'[^\s,，/\\]+', key):
            raise ValueError('主题编号不能为空，也不能包含空白、逗号或斜杠。')
        if key in seen:
            raise ValueError('主题编号重复：' + key)
        seen.add(key)
        if (row.get('status') not in ('active', 'archived') or
                not all(isinstance(row.get(k), str) for k in ('name', 'boundary', 'created_at', 'updated_at')) or
                not all(row[k].strip() for k in ('name', 'created_at', 'updated_at')) or
                row.get('keywords') != _strings(row.get('keywords')) or
                row.get('dirs') != _strings(row.get('dirs'), True)):
            raise ValueError('主题资料不完整或格式不对：' + key)
    return themes


def load_themes(data_dir, strict=False):
    path = Path(data_dir) / 'themes.json'
    if not path.exists():
        return []
    try:
        obj = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(obj, dict) or obj.get('version') != 1:
            raise ValueError('主题文件版本不对。')
        return _validate(obj.get('themes'))
    except ValueError as exc:
        if strict:
            raise common.ledger_error(path, 1, f'无法读取：{exc}') from exc
        return []


@contextmanager
def _edit_themes(data_dir):
    path = _writable(data_dir, 'themes.json')
    with common.file_lock(path):
        rows = load_themes(data_dir, True)
        yield rows
        common.atomic_write_json(path, {'version': 1, 'themes': _validate(rows)})


def save_themes(data_dir, themes):
    with _edit_themes(data_dir) as rows:
        rows[:] = _validate(themes)


def _find(rows, theme_id):
    for row in rows:
        if row['id'] == theme_id:
            return row
    raise ValueError(f'找不到主题「{theme_id}」。')


def upsert_theme(data_dir, theme_id, name, boundary=None, keywords=None, dirs=None, reactivate=False):
    with _edit_themes(data_dir) as rows:
        now = dt.datetime.now().isoformat()
        row = next((r for r in rows if r['id'] == theme_id), None)
        if row is None:
            row = dict(id=theme_id, created_at=now, boundary='', keywords=[], dirs=[], status='active')
            rows.append(row)
        row.update(name=name.strip(), updated_at=now)
        if reactivate:
            row['status'] = 'active'
        if boundary is not None:
            row['boundary'] = boundary.strip()
        if keywords is not None:
            row['keywords'] = _strings(keywords)
        if dirs is not None:
            row['dirs'] = _strings(dirs, True)
    return row


def archive_theme(data_dir, theme_id):
    with _edit_themes(data_dir) as rows:
        row = _find(rows, theme_id)
        row.update(status='archived', updated_at=dt.datetime.now().isoformat())
    return row


def _check_link(row, known):
    if (not isinstance(row, dict) or row.get('action') not in ('link', 'exclude', 'skip') or
            row.get('target_type') not in ('msg', 'sid') or not common.valid_date(row.get('date')) or
            not all(isinstance(row.get(k), str) for k in ('id', 'target_id', 'agent', 'note')) or
            not row['target_id'].strip() or not re.fullmatch(r'tl-\d{20}', row['id']) or
            not isinstance(row.get('themes'), list) or row['themes'] != _strings(row['themes']) or
            (row['action'] == 'skip') != (not row['themes'])):
        raise ValueError('归类记录格式不对，请检查操作、消息或会话编号和主题列表。')
    for key in row['themes']:
        if key not in known:
            raise ValueError(f'找不到主题「{key}」。')


def load_theme_links(data_dir, strict=False, *, known=None):
    path = Path(data_dir) / 'theme_links.jsonl'
    if known is None:
        known = {r['id'] for r in load_themes(data_dir, strict)}
    seen = set()

    def validate(row):
        _check_link(row, known)
        if row['id'] in seen:
            raise ValueError('归类记录编号重复：' + row['id'])
        seen.add(row['id'])

    return common.read_ledger(path, validate=validate, strict=strict)


def append_theme_link(data_dir, action, target_type, target_id, themes=None, agent='', note=''):
    path = _writable(data_dir, 'theme_links.jsonl')
    agent = norm_agent(agent)
    if target_type == 'sid' and not agent:
        corpus = common.read_source_ledger(Path(data_dir) / 'corpus_dedup.jsonl')
        agents = {norm_agent(str(r.get('agent') or '')) for r in corpus
                  if str(r.get('sid')) == target_id} - {''}
        if len(agents) > 1:
            raise ValueError('多个工具有同名会话，请补 --agent：' + '、'.join(sorted(agents)))
        agent = next(iter(agents), '')
    with common.file_lock(_writable(data_dir, 'themes.json')):
        known = {r['id']: r for r in load_themes(data_dir, True)}
        previous = load_theme_links(data_dir, True)
        now = dt.datetime.now()
        row = dict(id=now.strftime('tl-%Y%m%d%H%M%S%f'), date=now.date().isoformat(), action=action,
                   target_type=target_type, target_id=target_id, themes=_strings(themes or []),
                   agent=agent, note=note)
        _check_link(row, known)
        if any(link['id'] == row['id'] for link in previous):
            raise ValueError('归类记录编号重复，请重试。')
        for key in row['themes']:
            if action == 'link' and known[key]['status'] == 'archived':
                raise ValueError(f'主题已归档：{key}。请先用 theme add --reactivate 重新启用。')
        common.append_jsonl_atomic(path, row)
    return row


def _corpus(data_dir):
    path = Path(data_dir) / 'corpus_dedup.jsonl'
    if not path.exists():
        path = path.with_name('corpus_all.jsonl')
    rows = common.read_source_ledger(path)
    keys = ('msg_id', 'date', 'agent', 'sid', 'proj', 'msg')
    return sorted(({k: str(r.get(k) or '') for k in keys} for r in rows
                   if isinstance(r, dict) and common.valid_date(r.get('date'))
                   and not common.is_agent_dispatch(r.get('msg', ''))), key=lambda r: r['date'])


def _contains(text, term):
    if term.isascii():
        return re.search(r'(?<![A-Za-z0-9_])' + re.escape(term) + r'(?![A-Za-z0-9_])', text, re.I | re.ASCII)
    return term.casefold() in text.casefold()


def _terms(theme):
    return [theme['id'], theme['name']] + theme['dirs'] + theme['keywords']


def _matches(row, theme, promise=False):
    dirs = re.split(r'[/\\]', str(row.get('proj', '')).lower())
    if any(d in theme['dirs'] for d in dirs):
        return True
    words = theme['keywords']
    text = row.get('msg', '')
    if promise:
        text = ' '.join(str(row.get(k, '')) for k in ('topic', 'text', 'ref', 'proj', 'msg'))
        words = _terms(theme)
    return any(_contains(text, w) for w in words)


def _related_insight(row, theme):
    evidence = row.get('evidence') or []
    fields = [row.get('topic'), row.get('fact')]
    for item in evidence if isinstance(evidence, list) else [evidence]:
        fields.extend(item.values() if isinstance(item, dict) else [item])
    return any(_contains(text, term) for text in fields if isinstance(text, str) for term in _terms(theme))


def _history(data_dir, theme=None):
    old = common.read_source_ledger(Path(data_dir) / 'user_writebacks.jsonl')
    active, replaced = common.active_writebacks(old)
    insights = common.read_ledger(Path(data_dir) / 'profile/insights.jsonl')
    dismissed = [r for r in insights if r.get('status') == 'dismissed']
    def relevant(row):
        return not theme or row.get('topic') in (theme['id'], theme['name'])
    blocked = [dict(id=r['id'], msg=r.get('msg', '')[:160]) for r in old
               if r.get('id') in replaced and relevant(r)]
    history = dict(superseded_writebacks=blocked, dismissed_insights=dismissed)
    if theme:
        related = [r for r in dismissed if _related_insight(r, theme)]
        history.update(dismissed_insights=related, other_dismissed_count=len(dismissed) - len(related))
    return [r for r in active if relevant(r)], history


def _range(start, end):
    if any(v is not None and not common.valid_date(v) for v in (start, end)):
        raise ValueError('请填有效日期，格式为 YYYY-MM-DD。')
    if start and end and start > end:
        raise ValueError('开始日期不能晚于结束日期。')


def classify_messages(theme, links, corpus):
    """只匹配指定主题，沿用传入语料的顺序和筛选范围。"""
    theme_id = theme['id']
    # 每个主题单独合并。工具名限定适用范围，未指定工具时通用。
    states = {}
    for n, link in enumerate(links):
        key = (link['target_type'], link['target_id'], link['agent'])
        if link['action'] == 'skip':
            if key in states and states[key][1]['action'] == 'exclude':
                continue
        elif theme_id not in link['themes']:
            continue
        states[key] = (n, link)
    for row in corpus:
        agent = norm_agent(row['agent'])
        # 先看具体消息，再看整场会话；同一级取最后一次操作。
        for kind, key in (('msg', row['msg_id']), ('sid', row['sid'])):
            _, link = max((states.get((kind, key, a), (-1, None)) for a in ('', agent)), key=lambda p: p[0])
            if link:
                yield link['action'], row, link['note']
                break
        else:
            if _matches(row, theme):
                yield 'candidate', row, ''


def _view(data_dir, theme_id, date_from, date_to, project_dir, corpus):
    _range(date_from, date_to)
    catalog = load_themes(data_dir, True)
    theme = _find(catalog, theme_id)
    links = load_theme_links(data_dir, True, known={t['id'] for t in catalog})
    window = (r for r in corpus if (date_from or '') <= r['date'] <= (date_to or '9999-12-31'))
    confirmed, candidates = [], []
    excluded = skipped = 0
    for action, row, note in classify_messages(theme, links, window):
        if action == 'link':
            confirmed.append(dict(row, link_note=note))
        elif action == 'exclude':
            excluded += 1
        elif action == 'skip':
            skipped += 1
        else:
            candidates.append(row)
    wb, blocked = _history(data_dir, theme)
    def in_range(row):
        return not (date_from or date_to) or (common.valid_date(_event_date(row)) and
                (date_from or '') <= _event_date(row) <= (date_to or '9999-12-31'))

    wb = [r for r in wb if in_range(r)]
    promises = [r for r in common.read_all_promises(data_dir, project_dir, include_closed=True, strict=True)
                if in_range(r) and _matches(r, theme, True)]
    dates = [r['date'] for r in confirmed + candidates]
    return dict(theme=theme, confirmed_msgs=confirmed, candidate_msgs=candidates,
                excluded_count=excluded, skipped_count=skipped, writebacks=wb,
                open_promises=[r for r in promises if r.get('status') == 'open'],
                closed_promises=[r for r in promises if r.get('status') == 'closed'], blocked_history=blocked,
                date_range=dict(earliest=min(dates, default=''), latest=max(dates, default=''), count=len(dates)))


def collect_theme_view(data_dir, theme_id, date_from=None, date_to=None, project_dir=None):
    return _view(data_dir, theme_id, date_from, date_to, project_dir, _corpus(data_dir))


def _event_date(row):
    return row.get('closed_date') or row.get('date') or ''


def build_compare_view(data_dir, focus_theme_id, ref_theme_id=None, split_date=None,
                       date_from=None, date_to=None, project_dir=None):
    _range(split_date, None)
    corpus = _corpus(data_dir)
    def side(key):
        view = _view(data_dir, key, date_from, date_to, project_dir, corpus)
        return {field: view[field] for field in ('confirmed_msgs', 'candidate_msgs', 'closed_promises', 'writebacks')}
    focus = side(focus_theme_id)
    if ref_theme_id:
        if split_date or ref_theme_id == focus_theme_id:
            raise ValueError('请选另一个主题对照，或只指定分段日期。')
        reference = side(ref_theme_id)
        has = bool(reference['closed_promises'])
        hint = '参照主题没有已完成的承诺，不能据此判断哪些做法成功了。' if any(reference.values()) else '参照主题没有记录，暂无可对照的案例。'
        mode = 'themes'
    else:
        dates = sorted({_event_date(r) for rows in focus.values() for r in rows if common.valid_date(_event_date(r))})
        if not split_date and dates:
            split_date = dates[len(dates)//2]
        reference = {}
        for field, rows in focus.items():
            reference[field] = [r for r in rows if common.valid_date(_event_date(r)) and _event_date(r) < split_date]
            focus[field] = [r for r in rows if common.valid_date(_event_date(r)) and _event_date(r) >= split_date]
        has = any(reference[k] for k in reference if k != 'candidate_msgs')
        hint = '没有已确认的前期记录，暂时不能比较。'
        mode = 'periods'
    focus['theme_id'] = focus_theme_id
    reference['theme_id'] = ref_theme_id or focus_theme_id
    return dict(mode=mode, split_date=split_date, focus=focus, reference=reference,
                has_reference=has, hint='' if has else hint)


def _review_links(links, corpus, theme, since):
    # 先查此前的归类，再按日期显示操作，避免遗漏早已归类、最近才跳过的记录。
    targets = set()
    if theme:
        for row in corpus:
            if _matches(row, theme):
                for kind, key in [('msg', row['msg_id']), ('sid', row['sid'])]:
                    targets.add((kind, key, norm_agent(row['agent'])))
                    targets.add((kind, key, ''))
    changes = []
    for link in links:
        if theme:
            kind, key, agent = link['target_type'], link['target_id'], link['agent']
            if theme['id'] in link['themes']:
                targets.add((kind, key, agent))
                targets.add((kind, key, ''))
            elif link['action'] != 'skip' or (kind, key, agent) not in targets:
                continue
        if not since or link['date'] > since:
            changes.append(link)
    return changes


def build_review_pack(data_dir, theme_id=None, since=None, project_dir=None):
    _range(since, None)
    corpus = _corpus(data_dir)
    new = [r for r in corpus if not since or r['date'] > since]
    theme = None
    if theme_id is not None:
        view = _view(data_dir, theme_id, None, None, project_dir, corpus)
        theme = view['theme']
        wb, blocked, promises = view['writebacks'], view['blocked_history'], view['open_promises']
        new = [r for r in view['confirmed_msgs'] if not since or r['date'] > since]
        candidates = [r for r in view['candidate_msgs'] if not since or r['date'] > since]
    else:
        wb, blocked = _history(data_dir)
        promises = common.read_all_promises(data_dir, project_dir, strict=True)
        candidates = []
    checks = [r for r in wb if r.get('kind') in ('decision', 'review_check')]
    changes = _review_links(load_theme_links(data_dir, True), corpus, theme, since)
    hint = '无新对话记录，须标为目前不知道，先向用户核实线下情况与目标是否已变。'
    if candidates:
        hint = '仅有待确认线索，暂无已确认的新对话记录，请先向用户核实线下情况与归类。'
    return dict(theme_id=theme_id, since=since, decisions_and_checks=checks, theme_links=changes,
                facts=[r for r in wb if r.get('kind', 'fact') in ('fact', '')], open_promises=promises,
                new_records=new, new_candidates=candidates, candidate_msgs=candidates, blocked_history=blocked,
                corpus_latest_date=corpus[-1]['date'] if corpus else None, has_new_records=bool(new),
                hint='' if new else hint)
