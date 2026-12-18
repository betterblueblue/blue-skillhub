"""用六条主线、十三种工具的模拟原话，核对每个时间窗和纠错后的页面。"""
import datetime as dt

import pytest

from .test_v3_reliability import box, dump, jsonl, load, rows, run, write
from .test_v5_desk import desk_constants, http_request, json_body, post_json, running_server


LINES = ('青鸟报名', '星轨手册', '山川图册', '月光剪辑', '木作展台', '花园设计')
TOOLS = ('codex', 'pi', 'cursor', 'claude-code', 'qwen', 'workbuddy', 'atomcode',
         'antigravity', 'zcode', 'grok', 'catpaw', 'dsh', 'devin-cli')


def day(n):
    return (dt.date.today() - dt.timedelta(days=n)).isoformat()


def golden(box):
    messages, milestones, sections = [], [], []
    for i, (title, age, kind, result) in enumerate(zip(
            LINES, (1, 5, 14, 25, 54, 130), ('done', 'progress', 'prep', 'done', 'progress', 'done'),
            ('报名表已递交', '封面已排好', '在整理资料', '正片已发出', '展台在上色', '花园已竣工'))):
        mid = f'u_gold{i}'
        messages.append(dict(msg_id=mid, date=day(age), agent=TOOLS[i], sid=f'g{i}', msg=title + result))
        messages.append(dict(msg_id=f'u_older{i}', date=day(age + 2), agent=TOOLS[i+6], sid=f'b{i}',
                             msg=title + '换了配色方案'))
        milestones.append(dict(id=f'm-{i}', date=day(age), line=title, title=result, kind=kind,
                               msg_ids=[mid], tool=TOOLS[i]))
        status = '没了下文' if i == 5 else '还在走'
        sections.append(f'## {title} · {status}\n- {day(160 + i)} 选好第{i+1}版图纸')
    messages.append(dict(msg_id='u_last', date=day(0), agent=TOOLS[-1], sid='new', msg='木作展台更换了底座'))
    jsonl(box.data / 'corpus_dedup.jsonl', messages)
    report = dict(version=2, updated_at=day(0), claims=[], milestones=milestones,
                  sections=dict(lines='\n'.join(sections), ai_eyes='## 在这里，你是什么样\n### Codex：旧称呼\n旧简介',
                                noticed=f'**改变了想法**\n- {day(3)} 「青鸟报名换了配色方案」\n- {day(1)} 「青鸟报名报名表已递交」'),
                  ai_perspectives=dict(tool_profiles=[], dialogues=[]))
    dump(box.data / 'report_evidence.json', report)
    return report


def cards(view):
    return {o['title']: o for key in ('shipped_objects', 'unshipped_objects', 'overflow_objects') for o in view[key]}


def measure(home):
    import _desk
    for window in ('7d', '30d', '90d', 'all'):
        view = _desk.build_desk_data(home, window)
        assert window != 'all' or view['meta']['agent_count'] == 13
        headline = view['headline']
        yield window, headline['shipped_count'], headline['in_progress_count'], len(cards(view).keys() & set(LINES))


def test_golden(box):
    golden(box)
    result = list(measure(box.data.parent))
    for row in result:
        print(*row)
    assert result == [('7d', 1, 2, 3), ('30d', 2, 3, 5), ('90d', 2, 3, 5), ('all', 3, 3, 6)]


def test_window_counts_and_sources(box):
    import _desk
    golden(box)
    home = box.data.parent
    all_data = _desk.build_desk_data(home, 'all', include_offline_snapshots=True)
    assert all(item['progress_count'] for item in cards(all_data).values())
    assert cards(all_data)[LINES[0]]['shipped_count'] == 1
    assert cards(all_data)[LINES[2]]['prep_count'] == 1
    assert cards(all_data)[LINES[4]]['last_date'] == day(0)
    for window, view in all_data['offline_snapshots'].items():
        if view:
            custom = _desk.build_desk_data(home, date_from=view['span']['from'], date_to=view['span']['to'])
            assert custom['headline']['result_count'] == view['headline']['shipped_count']
            assert cards(custom) == cards(view)
    one = _desk.build_desk_data(home, date_from=day(1), date_to=day(1))
    assert set(cards(one)) == {LINES[0]}
    item = cards(one)[LINES[0]]
    assert item['progress_count'] == item['prep_count'] == 0 and item['shipped_count'] == 1
    assert item['sources'][0]['msg_id'] == 'u_gold0'
    assert not cards(_desk.build_desk_data(home, date_from=day(8), date_to=day(8)))


def test_strict_milestones(box):
    import _memory
    import check_quotes
    report = golden(box)
    path = box.data / 'report_evidence.json'
    event = report['milestones'][0]
    event['msg_ids'] = ['u_old']
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_gold0'})
    dump(path, report)
    assert not check_quotes.verify_report_evidence(box.data.parent)
    run('check_quotes', '--strict')
    for bad, reason in [(['u_old', 'u_fake'], '找不到原话'), (['u_old', 'u_gold1'], '日期不符')]:
        event['msg_ids'] = bad
        dump(path, report)
        assert reason in run('check_quotes', '--strict', code=2)
        with pytest.raises(ValueError):
            _memory.save_report_evidence(box.data.parent, report)
    event['msg_ids'] = ['u_old']
    dump(path, report)
    dump(box.data / 'privacy/exclude.json', dict(agents=['codex']))
    assert '来源已排除' in run('check_quotes', '--strict', code=2)
    import _desk
    assert LINES[0] not in cards(_desk.build_desk_data(box.data.parent, date_from=day(1), date_to=day(1)))


@pytest.mark.parametrize('bad', [dict(kind='other'), dict(id=''), dict(date='2025-02-29'), dict(line=' '),
                                 dict(tool=2), dict(extra=True), dict(title=None), dict(msg_ids=[]), dict(msg_ids=[3])])
def test_bad_format(box, bad):
    import _memory
    report = golden(box)
    event = report['milestones'][0]
    for value in (None, {}, [event, event], [dict(event, **bad)]):
        with pytest.raises(ValueError, match='milestones'):
            _memory.validate_report_evidence(dict(report, milestones=value))
    del report['milestones']
    assert _memory.validate_report_evidence(report) == report


def get(srv, path):
    response = http_request(srv.port, 'GET', '/api/' + path, headers={'X-WM-Token': srv.token})
    assert response.status == 200, response.text
    return json_body(response)


def post(srv, path, op_id, expected_http=200, **fields):
    response = post_json(srv.port, '/api/' + path, dict(fields, op_id=op_id), token=srv.token, origin=srv.origin)
    assert response.status == expected_http, response.text
    return json_body(response)


def test_full_report_cycle(box):
    golden(box)
    dump(box.data / 'stats_agents.json', {tool: {'msgs': 1} for tool in TOOLS})
    with running_server(box) as srv:
        base = get(srv, 'report')
        assert base == get(srv, 'desk')['report'] == get(srv, 'chronicle')['report']
        target = base['noticed'][0]['target_id']
        edits = [('tool', dict(tool='Codex', nickname='配色搭档', summary='陪你试配色', save_rule=True)),
                 ('line', dict(title=LINES[1], status='已完成')),
                 ('line', dict(line=LINES[2], date=day(0), title='寄出手册样稿', kind='done')),
                 ('noticed', dict(target_id=target, title='改变了想法', action='dismiss', save_rule=True))]
        for n, (api, fields) in enumerate(edits):
            path, op = 'report/' + api, f'op-{n}'
            assert post(srv, path, op, **fields) == post(srv, path, op, **fields)
        assert len(rows(box.profile / 'corrections.jsonl')) == 2
        run('wm', 'sync')
        run('render', 'all')
        assert '✓ desk_overrides.json' in run('self_check')
        offline, runtime = desk_constants((box.html / 'desk.html').read_text(encoding='utf-8'))
        assert runtime == {'mode': 'static'}
        report = get(srv, 'report')
        assert report == offline['report'] == get(srv, 'desk')['report'] == get(srv, 'chronicle')['report']
        assert not report['noticed'] and report['ai_eyes']['cards'][0]['nickname'] == '配色搭档'
        assert report['lines'][1]['status'] == '已完成'
        assert report['lines'][2]['nodes'][-1]['text'] == '寄出手册样稿'
        for view in (get(srv, 'chronicle'), offline['chronicle']):
            assert not view['viewpoint_shifts']
            stories = {s['title']: s for s in view['stories']}
            assert stories[LINES[1]]['status'] == '已完成'
            assert stories[LINES[2]]['nodes'][-1]['summary'] == '寄出手册样稿'
        for view in (get(srv, 'desk?range=90d'), offline):
            assert view['headline']['shipped_count'] == 4
            assert cards(view)[LINES[2]]['shipped_count'] == 1
        for view in (get(srv, 'perspectives'), offline['perspectives']):
            profile = next(p for p in view['tool_profiles'] if p['tool'] == 'codex')
            assert profile['nickname'] == '配色搭档' and profile['summary'] == '陪你试配色'
        for n in range(len(edits)):
            post(srv, 'report/undo', f'undo-{n}', target_op_id=f'op-{n}')
        assert get(srv, 'report') == base
        assert get(srv, 'chronicle')['viewpoint_shifts']
        assert get(srv, 'desk')['headline']['shipped_count'] == 2
        assert rows(box.profile / 'corrections.jsonl') == []


def test_reply_and_undo(box):
    golden(box)
    path = box.profile / 'insights.jsonl'
    original = dict(id='i-one', status='active', fact='改变了想法', msg_ids=['u_older0', 'u_gold0'])
    jsonl(path, [original])
    with running_server(box) as srv:
        item = get(srv, 'report')['noticed'][0]
        assert item['target_id'] == 'i-one'
        for action, expected in [('confirm', 'confirmed'), ('note', 'confirmed'), ('dismiss', 'dismissed')]:
            post(srv, 'report/noticed', action, target_id='i-one', title=item['title'], action=action, note='有新背景')
            assert rows(path)[0]['status'] == expected
            if action == 'dismiss':
                assert not get(srv, 'report')['noticed'] and not get(srv, 'chronicle')['viewpoint_shifts']
            else:
                assert get(srv, 'report')['noticed'][0]['reply'] == '有新背景'
                assert get(srv, 'chronicle')['viewpoint_shifts'][0]['action'] == action
        post(srv, 'report/undo', 'u-confirm', target_op_id='confirm')
        assert rows(path)[0]['status'] == 'dismissed'
        post(srv, 'report/undo', 'u-dismiss', target_op_id='dismiss')
        assert get(srv, 'report')['noticed'][0]['action'] == 'note'
        post(srv, 'report/undo', 'u-note', target_op_id='note')
        assert rows(path) == [original]


def test_post_guards(box):
    golden(box)
    with running_server(box) as srv:
        for path in ['report/tool', 'report/line', 'report/noticed', 'report/undo', 'public/save']:
            assert post_json(srv.port, '/api/' + path, {}, origin=srv.origin).status == 403
            assert post_json(srv.port, '/api/' + path, {}, origin='https://outside.invalid', token=srv.token).status == 403
        assert http_request(srv.port, 'GET', '/api/public/draft').status == 403
        assert '12' in post(srv, 'report/tool', 'x', 400, tool='Pi', nickname='长'*13, summary='简介')['error']
        post(srv, 'report/line', 'x', 400, title='主线', status='未知')
        post(srv, 'report/line', 'x', 400, title='主线', line='测试', date=day(-1), kind='done')
        post(srv, 'report/noticed', 'x', 400, title='主线', target_id='x', action='note', note='')
        post(srv, 'report/undo', 'x', 400, target_op_id='absent')
        assert not (box.data / 'desk_overrides.json').exists()


def test_public_isolated_save(box):
    from pathlib import Path
    import _memory
    path = box.data / 'layers/public.md'
    template = (Path(__file__).resolve().parents[1] / 'assets/layers/public.md').read_text(encoding='utf-8')
    write(path, template)
    write(box.data / 'layers/redact_list.json', '坏文件，不能去读它')
    with running_server(box) as srv:
        preview = get(srv, 'public/draft')['public_draft']
        assert 3 <= len(preview.splitlines()) <= 5 and path.read_text(encoding='utf-8') == template
        post(srv, 'public/save', 'p', 400, text=preview)
        for secret in ('13900001234', '１３９ ００００ １２３４', 'test@example.invalid', '12345620000101123X',
                       r'C:\Users\demo', '/var/lib/private', '阶段来信', '私人账本', '「原话」', '月薪', '某某公司'):
            post(srv, 'public/save', 'p', 400, text=preview + secret, confirmed=True)
        post(srv, 'public/save', 'p', text=preview, confirmed=True)
        post(srv, 'public/save', 'p', text=preview, confirmed=True)
        post(srv, 'public/save', 'p', 400, text='换个写法', confirmed=True)
        assert not get(srv, 'public/draft')['public_draft']
        assert path.read_text(encoding='utf-8').strip() == preview
        assert not (box.data / 'desk_operations.json').exists()
        for action in ('add', 'toggle', 'edit', 'dismiss'):
            post(srv, 'memory', 'private', 403, scene='public', action=action)
        private = box.data / 'private.md'
        write(private, '私密')
        path.unlink()
        path.hardlink_to(private)
        post(srv, 'public/save', 'p', 400, text=preview, confirmed=True)
        assert private.read_text(encoding='utf-8') == '私密'
        with pytest.raises(ValueError):
            _memory.public_draft(box.data.parent)


def test_suggestions(box):
    import _antiloop as actions
    import _desk
    golden(box)
    jsonl(box.data / 'promises.jsonl', [dict(text='试印新版', status='open', date=day(65)),
                                        dict(text='寄出旧版', status='closed', date=day(90))])
    actions.add_bet(box.data, LINES[0], day(-1), '收到反馈', '没有反馈', '先试做')
    actions.add_freeze(box.data, LINES[-1], 'pause', day(-1))
    view = _desk.build_desk_data(box.data.parent)['suggestions']
    assert {c['title'] for c in view['plan_candidates']} == {*LINES[1:-1], '试印新版'}
    assert [c['title'] for c in view['hold_candidates']] == ['试印新版']
    assert view['public_draft'] and not (box.data / 'layers/public.md').exists()


@pytest.mark.parametrize('bad', ['table', 'field', 'type', 'saved_rule', 'original'])
def test_override_schema(box, bad):
    import _chronicle
    last = dict(action='tool_edit', op_id='one', tool='Pi', nickname='小助手', summary='整理笔记')
    _chronicle.apply_correction(box.data.parent, last)
    path = box.data / _chronicle.OVERRIDES
    rules = load(path)
    if bad == 'table':
        rules['unknown'] = {}
    elif bad == 'field':
        rules['tool_edits']['pi']['extra'] = '字段'
    elif bad == 'type':
        rules['tool_edits']['pi']['summary'] = 123
    else:
        rules['ops'][0][bad] = '不是合法值'
    dump(path, rules)
    assert '✗ desk_overrides.json' in run('self_check', code=1)


def test_timeline_sources(box):
    import render
    md = '### 新阶段（2025-11）\n「第一次」（2025-11-09，codex）\n(2025-11-09, codex)\n「第二次」\n（2025-11-09，codex）'
    stage = render._timeline(md)['stages'][0]['text']
    assert stage == '「第一次」（2025-11-09，codex）\n「第二次」（2025-11-09，codex）'
