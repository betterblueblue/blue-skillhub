"""从已导出的原话整理来龙去脉。只有手动同步才保存计算结果。"""
import datetime as dt
import hashlib
import json
import re
import time
import sys
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path

import _antiloop as actions
import _common as common
import _desk as desk
import _themes as themes
from _privacy import Privacy
from _registry import norm_agent


OVERRIDES = 'desk_overrides.json'
STATE = 'chronicle_state.json'
_TABLES = ('excluded_results', 'summary_edits', 'split_nodes', 'merged_stories',
           'recipe_feedback', 'shelved_actions', 'tool_edits', 'line_statuses', 'added_milestones', 'insight_replies')


def _sig(value):
    raw = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def _now():
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec='microseconds')


def load_overrides(data):
    path = Path(data) / OVERRIDES
    rules = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
    if not isinstance(rules, dict) or not isinstance(rules.setdefault('ops', []), list):
        raise ValueError('纠错记录格式不对，请检查后再试。')
    for key in _TABLES:
        if not isinstance(rules.setdefault(key, {}), dict):
            raise ValueError('纠错内容格式不对，请检查后再试。')
    return rules


def _root(merges, key):
    seen = set()
    while key in merges:
        if key in seen:
            raise ValueError('不能把两件事互相合并。')
        seen.add(key)
        key = merges[key]
    return key


def _field(payload, name, label, optional=False):
    text = payload.get(name, '')
    if not isinstance(text, str) or (not optional and not text.strip()):
        raise ValueError(f'请填写{label}。')
    return text.strip()


def _promote(data, idea, payload, signature):
    # 验真卡和纠错记录分开保存。若上次只写完卡片，重试时直接认回原卡。
    step = _field(payload, 'step', '第一步')
    due = actions._day(_field(payload, 'due', '截止日'), '截止日')
    proof = _field(payload, 'proof', '验收依据', True) or step
    op_id = payload['op_id']
    for old in actions.read_records(data, actions.BETS):
        if old.get('op_id') == op_id:
            if old.get('correction_sig') != signature:
                raise ValueError('这个操作编号已用于其他内容。')
            return old['id']
    # 沿用验真卡的校验、编号和写锁，把来源与卡片一次写入。
    row = dict(created_at=actions._day(None), title=idea['title'], deadline=due,
               first_ship=step, win_criteria=proof, stop_criteria='到期没有拿出成果就先停下复盘。',
               theme='', status='active', settled_at='', result='', idea_id=idea['idea_id'],
               story_id=idea['story_id'], op_id=op_id, correction_sig=signature)
    return actions._append(data, actions.BETS, row)['id']


def _require_stories(home, *ids):
    stories = get_chronicle_view(home, limit=None)['stories']
    if not set(ids) <= {s['story_id'] for s in stories}:
        raise ValueError('没有找到这件事，请刷新后再试。')
    return stories


def edit_tools(cards, rules, policy):
    for card in cards:
        tool = norm_agent(card.get('tool') or card.get('id'))
        edit = rules['tool_edits'].get(tool)
        if edit and tool not in policy.agents:
            card.update(policy.clean(edit))
            if 'brief' in card:
                card['brief'] = card['summary']
            if 'role' in card:
                card['role'] = card['summary']


def _report_change(home, p):
    action = p['action']
    if action == 'tool_edit':
        tool = norm_agent(_field(p, 'tool', '工具名'))
        nickname = _field(p, 'nickname', '工具称呼')
        if len(nickname) > 12:
            raise ValueError('工具称呼不能超过 12 个字。')
        return 'tool_edits', tool, dict(nickname=nickname, summary=_field(p, 'summary', '一句话简介'))
    title = _field(p, 'title', '标题')
    if action == 'line_status':
        status = _field(p, 'status', '主线状态')
        if status not in ('进行中', '已完成', '已搁置'):
            raise ValueError('主线状态只能选进行中、已完成或已搁置。')
        return 'line_statuses', title, dict(status=status, date=desk._day().isoformat())
    if action == 'milestone_add':
        kind = _field(p, 'kind', '记录类型')
        day = _field(p, 'date', '记录日期')
        if kind not in ('done', 'progress'):
            raise ValueError('补记只能选成果或进展。')
        if not common.valid_date(day) or day > desk._day().isoformat():
            raise ValueError('请填写不晚于今天的有效日期。')
        return 'added_milestones', p['op_id'], dict(line=_field(p, 'line', '主线'), date=day, kind=kind, title=title)
    key = _field(p, 'target_id', '观点编号')
    reply = _field(p, 'reply', '回应方式')
    if reply not in ('confirm', 'dismiss', 'note'):
        raise ValueError('请选择认同、划掉或补充背景。')
    note = _field(p, 'note', '背景说明', reply != 'note')
    return 'insight_replies', key, dict(title=title, action=reply, note=note)


def _save_changes(path, rules, op, payload):
    # 同时改动反差账或纠正规则时，先检查相关文件，写失败就恢复本次改动。
    target = next((x for x in rules['ops'] if x.get('undone_by') == op['op_id']), op)
    undo = target is not op
    profile = path.parent / 'profile'
    changes = []
    with ExitStack() as locks:
        def ledger(name):
            file = profile / name
            locks.enter_context(common.file_lock(file))
            rows = common.read_ledger(file, fail_fast=True)
            changes.append((file, rows if file.exists() else None, [dict(r) for r in rows]))
            return changes[-1][2]

        if target['action'] == 'insight_reply':
            key = target['key']
            items = [r for r in ledger('insights.jsonl') if r.get('id') == key]
            if len(items) > 1:
                raise ValueError('观点编号重复，请先核对反差账。')
            if items:
                row = items[0]
                fields = ('status', 'reply', 'user_reply')
                entries = [x for x in rules['ops'] if x.get('table') == 'insight_replies' and x['key'] == key]
                original = next((x['original'] for x in entries if 'original' in x), None)
                if original is None:
                    original = {k: row[k] for k in fields if k in row}
                if not undo:
                    op['original'] = original
                for k in fields:
                    row.pop(k, None)
                row.update(original)
                for entry in entries:
                    if entry.get('undone_by'):
                        continue
                    value = entry['value']
                    if value['action'] != 'note':
                        row['status'] = 'confirmed' if value['action'] == 'confirm' else 'dismissed'
                    row['reply'] = row['user_reply'] = value['note']
        if not undo and payload.get('save_rule'):
            value = op['value']
            if op['action'] == 'tool_edit':
                text = f"{op['key']}：{value['nickname']}。{value['summary']}"
            else:
                label = {'confirm': '认同', 'dismiss': '不要再这样判断', 'note': '补充背景'}[value['action']]
                text = f"{label}：{value['title']}。{value['note']}"
            op['saved_rule'] = True
            ledger('corrections.jsonl').append(dict(date=desk._day().isoformat(), agent='desk', rule=text,
                                                    correction=text, op_id=op['op_id']))
        if undo and target.get('saved_rule'):
            rows = ledger('corrections.jsonl')
            rows[:] = [r for r in rows if r.get('op_id') != target['op_id'] or r.get('agent') != 'desk']
        written = []
        try:
            for file, old, new in changes:
                if new != (old or []):
                    common.atomic_write_jsonl(file, new)
                    written.append((file, old))
            common.atomic_write_json(path, rules)
        except Exception:
            for file, old in reversed(written):
                if old is None:
                    file.unlink(missing_ok=True)
                else:
                    common.atomic_write_jsonl(file, old)
            raise


def _change(home, rules, p, signature):
    action = p['action']
    if action in ('tool_edit', 'line_status', 'milestone_add', 'insight_reply'):
        return _report_change(home, p)
    if action in ('exclude_result', 'edit_summary'):
        item = _field(p, 'item_id', '事项编号', True) or _field(p, 'story_id', '事项编号', True)
        if item:
            _require_stories(home, item)
        if action == 'exclude_result':
            msg = _field(p, 'msg_id', '原话编号', True)
            if not (msg or item):
                raise ValueError('请填写事项或原话编号。')
            return 'excluded_results', msg or item, dict(msg_id=msg, item_id=item, reason=_field(p, 'reason', '理由', True))
        if not item:
            raise ValueError('请填写事项编号。')
        edit = {k: _field(p, k, label) for k, label in [('title', '标题'), ('summary', '总结')] if k in p}
        if not edit:
            raise ValueError('请填写标题或总结。')
        return 'summary_edits', item, edit
    if action == 'split_node':
        story = _field(p, 'story_id', '事项编号')
        msg = _field(p, 'msg_id', '原话编号')
        msg = common.resolve_msg_id(home, msg)
        stories = _require_stories(home, story)
        if not any(n['msg_id'] == msg for s in stories if s['story_id'] == story for n in s['nodes']):
            raise ValueError('这件事里没有找到这条原话。')
        return 'split_nodes', msg, dict(story_id=story, target_story_id='split-' + desk._key(msg))
    if action == 'merge_story':
        source = _field(p, 'source_story_id', '要合并的事项编号')
        target = _field(p, 'target_story_id', '要保留的事项编号')
        _root({**rules['merged_stories'], source: target}, source)
        _require_stories(home, source, target)
        return 'merged_stories', source, target
    if action == 'recipe_feedback':
        key = _field(p, 'recipe_id', '做法编号')
        status = _field(p, 'status', '反馈')
        if status not in ('confirmed', 'dismissed'):
            raise ValueError('请确认或划掉这条做法。')
        return 'recipe_feedback', key, dict(status=status, note=_field(p, 'note', '备注', True))
    if action in ('shelved_drop', 'shelved_promote'):
        key = _field(p, 'idea_id', '想法编号')
        if rules['shelved_actions'].get(key, {}).get('status') == 'promoted':
            raise ValueError('这条想法已经转入当前计划。')
        if action == 'shelved_drop':
            return 'shelved_actions', key, dict(status='dismissed')
        view = get_chronicle_view(home, as_of=p.get('as_of'), limit=None)
        idea = next((i for i in view['shelved_ideas'] if i['idea_id'] == key), None)
        if not idea:
            raise ValueError('没有找到这条搁置想法。')
        bet = _promote(home / 'data', idea, p, signature)
        return 'shelved_actions', key, dict(status='promoted', bet_id=bet)
    raise ValueError('没有这个纠错操作。')


def _restore(data, rules, target, undo_id):
    ops = rules['ops']
    old = next((op for op in ops if op['op_id'] == target), None)
    if not old or old['action'] == 'undo' or old.get('undone_by'):
        raise ValueError('没有找到可撤销的操作。')
    table, key = old['table'], old['key']
    old['undone_by'] = undo_id
    # 同一项可改多次。只重放这一项仍生效的修改，不用旧快照覆盖后来的纠正。
    entries = [op for op in ops if op.get('table') == table and op['key'] == key]
    value = entries[0]['previous']
    for op in entries:
        if not op.get('undone_by'):
            value = {**(value or {}), **op['value']} if table == 'summary_edits' else op['value']
    if value is None:
        rules[table].pop(key, None)
    else:
        rules[table][key] = value
    if table == 'merged_stories':
        _root(rules[table], key)
    if old['action'] == 'shelved_promote':
        bet = old['value']['bet_id']
        row = next((r for r in actions.read_records(data, actions.BETS) if r['id'] == bet), None)
        if not row or row.get('op_id') != target:
            raise ValueError('验真卡与这条操作不匹配。')
        if row['status'] == 'active':
            actions.settle_bet(data, bet, 'drop', '已撤销转入计划。')
        elif row['result'] != '已撤销转入计划。':
            raise ValueError('这张验真卡已经结算，不能撤销。')


def apply_correction(home, payload):
    home = Path(home)
    data = home / 'data'
    path = data / OVERRIDES
    op_id = _field(payload, 'op_id', '操作编号')
    action = _field(payload, 'action', '操作名称')
    if 'save_rule' in payload and (type(payload['save_rule']) is not bool or action not in ('tool_edit', 'insight_reply')):
        raise ValueError('只有修改工具或回应观点时可以选择记住规则。')
    signature = _sig(payload)
    with common.file_lock(path):
        rules = load_overrides(data)
        for op in rules['ops']:
            if op['op_id'] == op_id:
                if op['signature'] != signature:
                    raise ValueError('这个操作编号已用于其他内容。')
                return op['result']
        result = dict(op_id=op_id, action=action)
        op = dict(result, signature=signature, at=_now(), result=result)
        if action == 'undo':
            target = _field(payload, 'target_op_id', '要撤销的操作编号')
            _restore(data, rules, target, op_id)
            result['target_op_id'] = target
        else:
            table, key, value = _change(home, rules, dict(payload, action=action, op_id=op_id), signature)
            previous = rules[table].get(key)
            op.update(table=table, key=key, previous=previous, value=value)
            rules[table][key] = {**(previous or {}), **value} if table == 'summary_edits' else value
            if action == 'shelved_promote':
                result.update(idea_id=key, bet_id=value['bet_id'])
        rules['ops'].append(op)
        _save_changes(path, rules, op, payload)
        return result


def undo_correction(home, op_id):
    return apply_correction(home, dict(action='undo', target_op_id=op_id, op_id='undo-' + _sig(op_id)[:24]))


_TURN = re.compile(r'改用|改为|改成|转向|转而|换成|换了方向|换个思路|不再|决定换|推翻|放弃原|改变主意|重新决定')
_PAUSE = re.compile(r'卡住|卡在|停滞|停下|停工|暂停|搁置|放一放|先放|放着|没进展|没推进|做不下去|先不做|遇到瓶颈')
_FINISH = re.compile(r'已(?:经)?(?:全部)?(?:完成|做完|交付|收尾|搞定)|(?:完成|做完|交付|搞定|收尾|发布|上线)了|正式(?:发布|上线)|验收通过|(?:全部|终于|顺利)(?:完成|交付|做完)')
_PROGRESS = re.compile(r'推进了|已推进|正在|开始(?:了|做|写|实现|开发|试)|做出|做了|写了|写完|做好|跑通|实现了|已实现|接入了|搭好|试了|完成了?第|通过了测试|修好了')
_NEGATIVE = re.compile(r'没|未|不|并无|请|能否|可否|哪天|几时|何时|考虑|我想|想做|就能|快完成|据.*说|[他她]|对方|转述|转发|有人|听到|表示|宣称|提到|说过|声称|说[：:]')


def _stage(text):
    if desk._EXERCISE.search(text) or desk._CODE_RESULT.search(text) or desk._NOT_OWN_RESULT.search(text):
        return '起念'
    masked = common.mask_action_transitions(text)
    if common.third_party_result(masked):
        # 主语是家人/同事/他人等第三方时，不再靠单独的完成词判回“已完成”。
        return '起念'
    if _TURN.search(text):
        return '转折'
    if _PAUSE.search(text):
        return '停滞'
    if common.is_shipped_action(text):
        return '完成'
    if common.action_not_result(masked) or _NEGATIVE.search(masked):
        return '起念'
    if re.search(r'完成了?(?:第|一部分|一半|初稿|原型|样稿|首版|部分|[0-9]+%)', masked):
        return '推进'
    if re.search(r'考试|考了|模考', masked) and not re.search(
            r'考完|交卷|成绩出来|考试结束|考试通过|通过了考试', masked):
        return '推进' if _PROGRESS.search(masked) else '起念'
    if _FINISH.search(masked):
        return '完成'
    return '推进' if _PROGRESS.search(masked) else '起念'


_PREFIX = re.compile(r'^(?:今天|昨天|最近|我们|我|想做|想要|准备|打算|计划|开始|已经|要做|先做|决定|继续|关于|这个|把|给|做个|做一个|一个|做|了|\s)+')
_BOUNDARY = re.compile(r'[，,。！？；;：:\n、]|已经|正式|终于|还是|今天|目前|现在|这次|上线|发布|完成|推进|准备|计划|的(?:项目|方案|功能|第一)|已|'
                       + _TURN.pattern + '|' + _PAUSE.pattern + '|' + _PROGRESS.pattern)


def supplement(title, rows):
    # 只有能叫出名字、反复做过且有实际进展的事项才补在主线后面。
    if len(rows) < 2 or desk.bad_title(title) or not any(r['kind'] in ('progress', 'ship') for r in rows):
        return False
    if len({r['msg'] for r in rows}) < 2:
        return False
    named = any(desk._project_name(r['proj']) == title for r in rows)
    if named and re.search(r'[\u4e00-\u9fff]{3}|[a-zA-Z][_-][a-zA-Z]', title):
        return True
    return len(title) >= 3 and sum(title.casefold() in r['msg'].casefold() for r in rows) >= 2


def _phrase(text):
    quoted = re.search(r'[《「【“]([^》」】”]{2,24})[》」】”]', text)
    if quoted and not desk.bad_title(quoted[1]):
        return quoted[1]
    if desk._DIALOGUE.match(text) and not re.match(r'^(?:我|我们)(?:想做|打算|准备|计划|决定|已经|要做|做个|做一个)', text):
        return ''
    first = _BOUNDARY.split(_PREFIX.sub('', text), 1)[0].strip()
    first = re.sub(r'(?:项目|的|这件事)$', '', first).strip()
    return first if 2 <= len(first) <= 24 and '[已脱敏]' not in first and not desk.bad_title(first) else ''


def _origin(row, assigned, policy):
    matches = assigned.get(row['msg_id'])
    if matches:
        theme = matches[0]
        return 'theme:' + theme['id'], policy.clean(theme['name'])
    title = desk._project_name(policy.clean(row['proj']))
    text = policy.clean(row['msg'])
    if not title:
        title = _phrase(text)
    if title:
        return 'topic:' + re.sub(r'\s+', '', title.casefold()), title
    # 没有可靠的项目名或短语时，不按工具或笼统的类别硬凑成一件事。
    return 'message:' + row['msg_id'], text[:24]


def story_key(key):
    return 'obj-' + desk._key(key)


def origins(rows, assigned, policy):
    # 同名项目优先。若同一明确短语在不同工具、不同目录里反复出现，沿用最早的项目编号。
    origins_by_id, phrases = {}, defaultdict(list)
    for row in rows:
        mid = row['msg_id']
        key, title = _origin(row, assigned, policy)
        origins_by_id[mid] = key, title
        if key.startswith('topic:'):
            phrase = _phrase(policy.clean(row['msg'])).casefold()
            if (len(phrase) >= 3 and not re.search(r'^(?:我|你|怎么|能不能|帮我|这个|那个|再来|还有|现在|继续|然后|先把)', phrase)
                    and phrase not in ('新项目', '试试看', '整理资料', '优化流程', '研究一下', '新方向', '下一步')):
                phrases[phrase].append(row)
    for matches in phrases.values():
        if len({norm_agent(r['agent']) for r in matches}) < 2:
            continue
        # 多个独立项目都重复过同一句时，不拿套话合并项目。
        if len({r['msg'] for r in matches}) < len(matches):
            continue
        first = origins_by_id[matches[0]['msg_id']]
        for row in matches[1:]:
            origins_by_id[row['msg_id']] = first
    return origins_by_id


def _report_topics(report, source, rules, excluded, splits):
    # 同一个项目有多条主线时，只分配有明确出处的节点，不按目录整批搬过去。
    if not report.lines:
        return
    linked, projects, topics = {}, defaultdict(set), {}
    protected = set(rules['summary_edits']) | set(rules['merged_stories']) | set(rules['merged_stories'].values())
    for line in report.lines:
        name = line['name']
        if not name or desk.bad_title(name):
            continue
        topic = 'topic:' + re.sub(r'\s+', '', name.casefold())
        sid = story_key(topic)
        topics[topic] = line
        events = line.get('events', [])
        refs = [mid for e in events for mid in e['refs']] + report.sources('lines', name)
        facts = list(events)
        if line.get('status_date'):
            facts.append(dict(d=line['status_date'], q=line['status'], kind='status', refs=[], tool=''))
        exact = []
        for fact in line['facts']:
            date, quote = fact['d'], fact['q']
            if not common.valid_date(date) or date > report.day:
                continue
            row = report.match(date, quote)
            if row:
                exact.append(row['msg_id'])
            elif not fact['quoted'] and not any(e['d'] == date and e['q'] == quote for e in events):
                facts.append(fact)
        refs = list(dict.fromkeys(exact + refs))
        usable = []
        for mid in refs:
            if mid not in source or mid in splits or mid in excluded or mid in linked:
                continue
            old = source[mid][0]
            if old.startswith('theme:') or (old != topic and story_key(old) in protected | excluded):
                continue
            linked[mid] = topic
            if old.startswith('topic:') and desk._project_name(report.by_id[mid]['proj']):
                projects[old].add(topic)
            usable.append(mid)
        if sid not in excluded and (usable or facts):
            report.stories[sid] = dict(line, refs=usable, extra=facts)
    # 没写进节点的事项判断也必须有可见原话。一个编号只归一件事，不用画像或写作偏好凑成果。
    for section in report.action_sections:
        for title, refs in report.claims[section]:
            title = title.strip(' 。')
            if desk.bad_title(title) or any(mid in linked for mid in refs):
                continue
            topic = 'topic:' + re.sub(r'\s+', '', title.casefold())
            for mid in refs:
                if mid not in source or mid in splits or mid in excluded or source[mid][0].startswith('theme:'):
                    continue
                if story_key(source[mid][0]) in protected | excluded:
                    continue
                linked[mid] = topic
                report.action_claims[story_key(topic)] = title
    # 标题或分隔开的关键词须唯一命中。会话按工具分开，多条线共用会话时不猜归属。
    keywords = defaultdict(set)
    sessions = defaultdict(set)
    for topic, line in topics.items():
        for word in [line['name'], *re.split(r'[ ·：:、（），,()]+', line['name'])]:
            if len(word) >= 2 and not desk.bad_title(word) and word not in ('开发', '学习', '复习', '设计', '计划'):
                keywords[word.casefold()].add(topic)
    for mid, (old, _) in source.items():
        if old.startswith('theme:') or mid in splits or mid in excluded or story_key(old) in protected | excluded:
            continue
        row = report.by_id[mid]
        if mid not in linked:
            text = row['msg'].casefold()
            hits = {topic for word, options in keywords.items() if word in text for topic in options}
            if len(hits) == 1:
                linked[mid] = hits.pop()
        if row['sid'] and mid in linked:
            sessions[norm_agent(row['agent']), row['sid']].add(linked[mid])
    for mid, (old, title) in source.items():
        if old.startswith('theme:') or mid in splits or mid in excluded or story_key(old) in protected | excluded:
            continue
        row = report.by_id[mid]
        options = sessions.get((norm_agent(row['agent']), row['sid'])) or projects.get(old, ())
        target = linked.get(mid) or (next(iter(options)) if len(options) == 1 else old)
        if target in topics and story_key(target) not in excluded:
            report.stories.setdefault(story_key(target), dict(topics[target], refs=[], extra=[]))
        key = story_key(target)
        line = report.stories.get(key)
        if target != old or line:
            source[mid] = target, line['name'] if line else report.action_claims.get(key, title)


def _groups(rows, assigned, policy, rules, aliases, report):
    groups, names = defaultdict(list), {}
    splits = {common.resolve_msg_id(None, k, aliases=aliases): v for k, v in rules['split_nodes'].items()}
    excluded = {common.resolve_msg_id(None, k, aliases=aliases) for k in rules['excluded_results']}
    source = origins(rows, assigned, policy)
    _report_topics(report, source, rules, excluded, splits)
    for row in rows:
        key, title = source[row['msg_id']]
        original = story_key(key)
        mid = row['msg_id']
        if mid in splits:
            original = splits[mid]['target_story_id']
            title = policy.clean(row['msg'])[:24]
        sid = _root(rules['merged_stories'], original)
        if mid in excluded or sid in excluded or original in excluded:
            continue
        if sid not in names or sid == original:
            names[sid] = title
        if (desk.bad_title(title) and not key.startswith('theme:') and mid not in splits
                and sid not in rules['summary_edits'] and original == sid):
            continue
        if sid in report.stories:
            line = report.stories[sid]
            row['line_session'] = (norm_agent(row['agent']), row['sid'] or mid,
                                   common.effective_local_date(row) or row['date'])
            if any(mid in e['refs'] for e in line.get('events', [])):
                row['kind'] = 'other'  # 成果按里程碑算一次，不再按所引原话重复计数。
        groups[sid].append((original, row))
    for key, line in report.stories.items():
        sid = _root(rules['merged_stories'], key)
        if sid not in excluded and key == sid and line['extra']:
            groups.setdefault(sid, [])
            names.setdefault(sid, line['name'])
    return groups, names


def _sources(data, policy):
    return list(desk._corpus(data, policy, context=True))


def eligible(text, *, cited=False):
    return not (desk.noise(text) or common.is_paste_or_code(text) or desk._EXERCISE.search(text)
                or re.search(r'^[A-Za-z]:[\\/]', text) or (not cited and re.search(r'[?？]\s*$', text))
                or (desk._CODE_RESULT.search(text) and not actions._PREP.search(text)))


def order(row):
    return (common.effective_local_date(row) or row.get('date') or '',
            common.sortable_timestamp(row),
            int(row['seq']) if str(row.get('seq')).isdecimal() else 0)


def _evidence(data, policy, aliases, groups):
    # 只使用能明确关联到可见事项的记录，不把自由填写的备注当成原话。
    by_msg = {r['msg_id']: sid for sid, members in groups.items() for _, r in members}
    linked = defaultdict(list)
    for name in (actions.BETS, actions.FREEZES, 'freezes.jsonl', 'promises.jsonl', 'insights.jsonl', 'profile/insights.jsonl'):
        for row in common.read_ledger(data / name, strict=False):
            if not policy.allowed(row):
                continue
            mid = common.resolve_msg_id(None, str(row.get('msg_id', '')), aliases=aliases)
            topic = row.get('theme') or row.get('theme_id')
            sid = by_msg.get(mid) if mid else row.get('story_id') or (story_key('theme:' + str(topic)) if topic else '')
            if isinstance(sid, str) and sid in groups:
                linked[sid].append((name, row.get('status'), _sig(row)))
    return linked


def _build_story(sid, members, title, edit, evidence, idle, signature, now, policy, line=None):
    nodes, tools = [], {}
    refs = set(line['refs']) if line else set()
    event_refs = {mid for event in line.get('events', []) for mid in event['refs']} if line else set()
    for origin, row in members:
        if row['msg_id'] in event_refs or (refs and origin == sid and row['msg_id'] not in refs):
            continue
        msg = row['msg']
        stage = _stage(msg)
        text = policy.clean(msg).strip()
        tool = policy.clean(row['agent'])
        tools.setdefault(norm_agent(row['agent']), tool)
        nodes.append(dict(node_id='node-' + desk._key(row['msg_id']),
                          date=common.effective_local_date(row) or row['date'], stage=stage,
                          tool=tool, msg_id=row['msg_id'], msg_fp=common.message_fingerprint(row),
                          excerpt=text[:180], summary=text[:72]))
    # 后续又提出目标、卡住或继续推进，就不能凭以前完成的一步判定整件事结束。
    done = bool(nodes and nodes[-1]['stage'] == '完成')
    paused = any(name in (actions.FREEZES, 'freezes.jsonl') and status in ('paused', 'dropped')
                 for name, status, _ in evidence)
    active = any(name == actions.BETS and status == 'active' for name, status, _ in evidence)
    status = '已完成' if done else '已搁置' if (idle or paused) and not active else '进行中'
    extra = {}
    if line:
        status = {'closed': '已完成', 'stalled': '已搁置', 'open': '进行中'}[line['kind']]
        question = '现在的问题是：' + line['question'] if line['question'] else ''
        extra = dict(source='report', question=question, msg_ids=line['refs'])
        for fact in line['extra']:
            # 报告的叙述不冒充用户原话，也不给它生成假的原话编号。
            stage = {'done': '完成', 'progress': '推进', 'prep': '准备', 'status': status}.get(fact.get('kind'))
            tool = fact.get('tool', '')
            if tool:
                tools.setdefault(norm_agent(tool), tool)
            nodes.append(dict(node_id='fact-' + desk._key(sid + fact['d'] + fact['q']), date=fact['d'],
                              stage=stage or _stage(fact['q']), tool=tool, msg_id=next(iter(fact.get('refs', [])), ''),
                              excerpt='', summary=fact['q']))
        nodes.sort(key=lambda n: n['date'])
    return dict(story_id=sid, title=policy.clean(edit.get('title', title)),
                summary=policy.clean(edit.get('summary', nodes[-1]['summary'])), status=status,
                tools=list(tools.values()), first_date=nodes[0]['date'], last_date=nodes[-1]['date'],
                message_count=len(nodes), content_hash=signature, updated_at=now, nodes=nodes, **extra)


def _report_shifts(report, rules):
    view = report.view
    items = view['noticed'] + view['timeline']['before_after'] + view['timeline']['linked']
    items += [x for x in view['insights'] if x['status'] == 'active' or x.get('action')]
    seen = set()
    for item in items:
        nodes = []
        for q in sorted(item['quotes'], key=lambda q: q['date']):
            row = report.match(q['date'], q['text'])
            if not row or row['msg_id'] in rules['excluded_results']:
                continue
            nodes.append(dict(date=q['date'], excerpt=q['text'], msg_id=row['msg_id'], tool=report.clean(row['agent'])))
        if len(nodes) < 2 or nodes[0]['date'] == nodes[-1]['date']:
            continue
        before, after = nodes[0], nodes[-1]
        key = 'shift-' + desk._key(before['msg_id'] + ':' + after['msg_id'])
        if key in seen or before['excerpt'] == after['excerpt']:
            continue
        seen.add(key)
        topic = item.get('title') or item.get('fact') or item.get('commentary') or before['excerpt']
        summary = item.get('commentary') or item.get('fact') or topic
        yield dict(shift_id=key, topic=topic, story_id='', before=before, after=after, turn_date=after['date'],
                   turn_reason=summary, summary=summary, question=item['question'], source='report',
                   target_id=item['target_id'], reply=item.get('reply', ''), action=item.get('action', ''))


def _report_recipes(report, rules, stories):
    import render
    story_ids = {n['msg_id']: s['story_id'] for s in stories for n in s['nodes'] if n['msg_id']}
    seen = set()
    entries = list(report.corrections)
    for section, field in [('habits', 'rules'), ('habits', 'rhythm'), ('portrait', 'best_way')]:
        for line in report.view[section][field]:
            quotes, rule = render._extract_quotes(line)
            date, quote, _ = quotes[0] if quotes else ('', '', '')
            entries.append((rule.strip(' ：:—-。'), quote, date, report.sources(section, line)))
    for rule, quote, date, ids in entries:
        if not rule or rule in seen:
            continue
        seen.add(rule)
        if ids and not quote:
            row = report.by_id[ids[0]]
            date, quote = common.effective_local_date(row) or row['date'], report.clean(row['msg'])
        title = re.split(r'——|：|。', rule, 1)[0]
        key = 'recipe-' + desk._key(rule)
        feedback = rules['recipe_feedback'].get(key, {})
        yield dict(recipe_id=key, title=title, summary=rule, quote=quote, date=date, source='report',
                   detail=rule + (f'「{quote}」' if quote else ''), counterexample='',
                   supporting_story_ids=list(dict.fromkeys(story_ids[mid] for mid in ids if mid in story_ids)),
                   feedback_status=feedback.get('status', 'pending'), note=report.clean(feedback.get('note')))


def _other_ideas(report, day):
    for promise in report.overdue:
        yield promise['text'], promise['ref'] or promise['text'], promise['days_open'], 1, '未结承诺'
    for item in report.view['insights']:
        if item['status'] != 'active':
            continue
        last = max((q['date'] for q in item['quotes']), default='')
        idle = (day - desk._day(last)).days if last else 0
        yield re.split('[，。？]', item['fact'])[0], item['fact'], idle, len(item['quotes']), '待核对'


def _comparisons(stories, rules, day, policy, report):
    shifts, ideas, recipes = [], [], []
    completed, pending = [], []
    for story in stories:
        sid, nodes = story['story_id'], story['nodes']
        if sid not in rules['excluded_results']:
            (completed if story['status'] == '已完成' else pending).append(story)
        before = nodes[0]
        for node in nodes[1:]:
            if report.view['has_report'] or node['stage'] != '转折' or node['date'] == before['date']:
                continue
            shifts.append(dict(shift_id='shift-' + desk._key(sid + node['node_id']), topic=story['title'],
                               story_id=sid, before=before, after=node, turn_date=node['date'], turn_reason=node['summary']))
            before = node
        last = nodes[-1]
        idle = (day - desk._day(last['date'])).days
        if (story.get('source') == 'report' and story['status'] == '已搁置') or (
                len(nodes) >= 3 and idle >= 60 and story['status'] != '已完成' and not desk.bad_title(story['title'])):
            key = 'idea-' + desk._key(sid)
            action = rules['shelved_actions'].get(key, {})
            if action or story['status'] == '已搁置':
                ideas.append(dict(idea_id=key, story_id=sid, title=story['title'], chat_count=len(nodes),
                                  idle_days=idle, last_stage=last['stage'], last_msg_id=last['msg_id'],
                                  last_excerpt=last['excerpt'] or last['summary'], status=action.get('status', 'active'),
                                  bet_id=action.get('bet_id', '')))
    if report.view['has_report'] or any(x['status'] == 'active' or x.get('action') for x in report.view['insights']):
        shifts = list(_report_shifts(report, rules))
    else:
        for shift in shifts:
            shift['target_id'] = shift['shift_id']
            change = rules['insight_replies'].get(shift['shift_id'])
            if change:
                shift.update(action=change['action'], reply=policy.clean(change['note']))
        shifts = [s for s in shifts if s.get('action') != 'dismiss']
    if report.view['has_report'] or report.corrections:
        recipes = list(_report_recipes(report, rules, stories))
    elif completed and pending:
        for stage, title in [('转折', '卡住时换一种做法'), ('推进', '先做出能试的一版'), ('完成', '给第一步定一个能核对的结果')]:
            support = [s for s in completed if any(n['stage'] == stage for n in s['nodes'])]
            other = next((s for s in pending if all(n['stage'] != stage for n in s['nodes'])), None)
            if not support or not other:
                continue
            example = next(n for n in support[0]['nodes'] if n['stage'] == stage)
            key = 'recipe-' + desk._key(stage)
            feedback = rules['recipe_feedback'].get(key, {})
            detail = f'「{support[0]["title"]}」有这一步：{example["summary"]}。对照「{other["title"]}」，还没看到这一步。'
            recipes.append(dict(recipe_id=key, title=policy.clean(title), detail=policy.clean(detail),
                                supporting_story_ids=[s['story_id'] for s in support], counterexample=other['story_id'],
                                feedback_status=feedback.get('status', 'pending'), note=policy.clean(feedback.get('note', ''))))
    report_ids = set(report.stories)
    first = [i for i in ideas if i['story_id'] in report_ids]
    seen = {i['title'] for i in first}
    for title, summary, idle, count, stage in _other_ideas(report, day):
        if desk.bad_title(title) or title in seen:
            continue
        seen.add(title)
        sid = story_key(stage + ':' + title)
        key = 'idea-' + desk._key(sid)
        action = rules['shelved_actions'].get(key, {})
        first.append(dict(idea_id=key, title=title, story_id=sid, chat_count=count, idle_days=idle,
                          last_stage=stage, last_msg_id='', last_excerpt=summary, status=action.get('status', 'active'),
                          bet_id=action.get('bet_id', '')))
    first.extend(i for i in ideas if i['title'] not in seen)
    for item in first:
        item.update(count=item['chat_count'], days_stalled=item['idle_days'], summary=item['last_excerpt'])
    return dict(viewpoint_shifts=shifts, recipes=recipes, shelved_ideas=first)


def _cache(data):
    try:
        state = json.loads((data / STATE).read_text(encoding='utf-8'))
        checksum = state.pop('checksum', None)
        if state.get('version') == 1 and checksum == _sig(state):
            return state
    except (FileNotFoundError, ValueError, TypeError, AttributeError, KeyError, RecursionError):
        pass
    return {}


def _privacy_sig(policy):
    return _sig([sorted(policy.agents), sorted(policy.dirs), policy.words])


INPUTS = ('user_messages.jsonl', 'corpus_all.jsonl', 'corpus_dedup.jsonl', 'msg_id_aliases.json',
          'themes.json', 'theme_links.jsonl', OVERRIDES, 'privacy/exclude.json', 'privacy/redact.txt',
          'layers/redact_list.json', actions.BETS, actions.FREEZES, 'freezes.jsonl', 'promises.jsonl',
          'insights.jsonl', 'profile/insights.jsonl', 'profile/corrections.jsonl', 'report_evidence.json',
          'profile/lines.md', 'profile/portrait.md', 'profile/habits.md', 'profile/noticed.md', 'profile/timeline.md')


def _stamp(path):
    try:
        st = path.stat()
        return [st.st_mtime_ns, st.st_size, st.st_ino]
    except FileNotFoundError:
        return None


def _input_sig(data, day, policy):
    return _sig(['主线里程碑-v3', day.isoformat(), _privacy_sig(policy), [_stamp(data / name) for name in INPUTS]])


def _compute(data, day, previous, policy, rules, mode, input_sig, preloaded=None):
    now = _now()
    aliases = common.load_msg_id_aliases(data.parent)
    # 离线、服务和手动同步必须用同一批原话、同一套清洗与分组规则。
    if not preloaded or preloaded.get('cutoff') != day.isoformat():
        preloaded = desk._prepare(data, policy, day.isoformat(), True)
    groups, titles = preloaded['groups'], preloaded['titles']
    catalog, links = preloaded['catalog'], preloaded['links']
    policy.blocked_sessions.update(preloaded['blocked'])
    report = preloaded['report']
    evidence = _evidence(data, policy, aliases, groups)
    old = {s['story_id']: s for s in previous.get('stories', [])} if mode != 'full' else {}
    changed, unchanged, stories = [], [], []
    privacy_sig = _privacy_sig(policy)
    fingerprints = []
    manual = set(rules['summary_edits']) | set(rules['merged_stories'].values())
    manual.update(x['target_story_id'] for x in rules['split_nodes'].values())
    themed = {story_key('theme:' + t['id']) for t in catalog}
    for sid, members in groups.items():
        line = report.stories.get(sid)
        if not line and sid not in manual | themed and sid not in report.action_claims:
            if report.stories and not supplement(titles[sid], [r for _, r in members]):
                continue
            if len(members) == 1:
                row = members[0][1]
                if _stage(row['msg']) == '起念' and (not desk._project_name(policy.clean(row['proj'])) or len(groups) > 100):
                    continue
        edit = rules['summary_edits'].get(sid, {})
        idle = False
        if len(members) >= 3:
            last_day = common.effective_local_date(members[-1][1]) or members[-1][1]['date']
            idle = (day - desk._day(last_day)).days >= 60
        inputs = [(origin, r['msg_id'], common.message_fingerprint(r), r['date'], r['agent'], _sig(r['msg']))
                  for origin, r in members]
        fingerprints.extend(inputs)
        signature = _sig([inputs, titles[sid], edit, rules['excluded_results'].get(sid), evidence[sid], idle, privacy_sig, line])
        if sid in old and old[sid]['content_hash'] == signature:
            unchanged.append(sid)
            stories.append(old[sid])
        else:
            changed.append(sid)
            stories.append(_build_story(sid, members, titles[sid], edit, evidence[sid], idle, signature, now, policy, line))

    def priority(story):
        key = story['story_id']
        sustained = len(story['tools']) > 1 or story['first_date'] != story['last_date']
        rank = (5 if key in manual else 4 if key in themed else 3 if sustained else
                2 if len(story['nodes']) >= 2 else 1 if story['status'] == '已完成' else 0)
        return rank, story['last_date'], story['message_count'], key

    stories.sort(key=priority, reverse=True)
    ordered = {key: i for i, key in enumerate(report.stories)}
    stories.sort(key=lambda s: ordered.get(s['story_id'], len(ordered)))
    if len(stories) > 100:
        required = manual | themed | ordered.keys()
        stories = [s for i, s in enumerate(stories) if i < 100 or s['story_id'] in required]
        kept = {s['story_id'] for s in stories}
        changed = [k for k in changed if k in kept]
        unchanged = [k for k in unchanged if k in kept]
    watermark = dict(synced_at=now, message_count=len(fingerprints), messages_sig=_sig(fingerprints),
                     overrides_sig=_sig(rules), themes_sig=_sig([catalog, links]), last_mode=mode,
                     aliases_sig=_sig(aliases), privacy_sig=privacy_sig, inputs_sig=input_sig,
                     last_recomputed_count=len(changed), last_unchanged_count=len(unchanged))
    state = dict(version=1, watermark=watermark, as_of=day.isoformat(), privacy_sig=privacy_sig,
                 stories=stories, **_comparisons(stories, rules, day, policy, report))
    state['checksum'] = _sig(state)
    return state, changed, unchanged


def sync_chronicle(home, *, full=False, as_of=None):
    start = time.perf_counter()
    data = Path(home) / 'data'
    mode = 'full' if full else 'incremental'
    day = desk._day(as_of)
    with common.file_lock(data / STATE, timeout=30):
        policy = Privacy(data)
        sig = _input_sig(data, day, policy)
        # 小索引最后写入。状态文件丢失、损坏或被替换时，不能依据旧索引快返。
        marker = data / 'chronicle_sync.json'
        if not full:
            try:
                meta = json.loads(marker.read_text(encoding='utf-8'))
                if (meta.pop('checksum') == _sig(meta) and meta['inputs_sig'] == sig
                        and meta['state'] == _stamp(data / STATE)):
                    ids = meta['ids']
                    return dict(mode=mode, synced_at=meta['synced_at'], total_stories=len(ids),
                                recomputed_stories=[], unchanged_stories=ids,
                                elapsed_ms=round((time.perf_counter() - start) * 1000))
            except (FileNotFoundError, ValueError, KeyError, AttributeError, TypeError, RecursionError):
                pass
        state, changed, unchanged = _compute(data, day, {} if full else _cache(data), policy, load_overrides(data), mode, sig)
        if sig != _input_sig(data, day, Privacy(data)):
            raise OSError('同步期间原话或规则发生变化，请重试。')
        common.atomic_write_json(data / STATE, state)
        meta = dict(inputs_sig=sig, state=_stamp(data / STATE), ids=[s['story_id'] for s in state['stories']],
                    synced_at=state['watermark']['synced_at'])
        common.atomic_write_json(marker, dict(meta, checksum=_sig(meta)))
    return dict(mode=mode, synced_at=state['watermark']['synced_at'], total_stories=len(state['stories']),
                recomputed_stories=changed, unchanged_stories=unchanged, elapsed_ms=round((time.perf_counter() - start) * 1000))


def get_chronicle_view(home, *, as_of=None, limit=40, preloaded=None):
    data = Path(home) / 'data'
    previous = _cache(data)
    policy, rules = Privacy(data), load_overrides(data)
    day = desk._day(as_of)
    watermark = previous.get('watermark', {})
    # 读取时不改同步时间。隐私规则收紧后，旧内容和旧引文也不能直接返回。
    sig = _input_sig(data, day, policy)
    state = previous
    if (watermark.get('inputs_sig') != sig or watermark.get('overrides_sig') != _sig(rules)
            or watermark.get('privacy_sig') != _privacy_sig(policy)
            or watermark.get('aliases_sig') != _sig(common.load_msg_id_aliases(data.parent))):
        state, _, _ = _compute(data, day, previous, policy, rules, 'incremental', sig, preloaded)
        if watermark:
            watermark = dict(state['watermark'], synced_at=watermark.get('synced_at'))
    # 兼容旧版 wm.py 未传分页参数的 list/show 调用。
    if Path(sys.argv[0]).name == 'wm.py' and sys.argv[1:3] in (['story', 'list'], ['story', 'show'], ['shelved', 'list']):
        limit = None
    stories = state['stories']
    view = dict(watermark=watermark, total_stories=len(stories), stories=stories[:limit],
                **{k: state[k] for k in ('viewpoint_shifts', 'recipes', 'shelved_ideas')})
    if limit is not None:
        view['stories'] = [dict(s, nodes=s['nodes'][:1] + s['nodes'][-39:]) if len(s['nodes']) > 40 else s
                           for s in view['stories']]
        for key in ('viewpoint_shifts', 'shelved_ideas'):
            view[key] = view[key][:100]
    return view
