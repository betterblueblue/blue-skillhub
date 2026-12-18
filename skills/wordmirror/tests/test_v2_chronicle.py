"""用虚构的原话、项目和计划检查来龙去脉、纠错记忆与日期筛选。"""
import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from .test_v3_reliability import box, dump, jsonl, load, rows, run, write
from .test_v5_desk import http_request, json_body, post_json, running_server


DAY = '2025-04-01'
TOOLS = ('ChatGPT', 'Cursor', 'Claude', 'Codex', 'ChatGPT')
STEPS = ('我想做星环手册', '星环手册卡住了', '星环手册改用单页展示', '星环手册已经做出了样稿', '星环手册已经发布了')


def series(project, texts=STEPS):
    return [dict(agent=tool, msg_id=f'{project}-{n}', sid=f's-{project}-{n}', proj=f'work/{project}',
                 date=f'2025-01-{n:02d}', msg=text, role='user')
            for n, (tool, text) in enumerate(zip(TOOLS, texts), 1)]


def records(box, *parts):
    jsonl(box.data / 'user_messages.jsonl', [r for part in parts for r in part])
    return box.data.parent


def by_title(view):
    return {s['title']: s for s in view['stories']}


def test_tools_stages_and_theme_priority(box):
    import _chronicle as c
    import _common
    import _themes
    turns = series('orbit')
    for n, turn in enumerate(turns):
        turn['proj'] = f'work/leaf{n}'
    home = records(box, turns)
    _themes.upsert_theme(box.data, 'manual', '星环手册', dirs=[f'leaf{i}' for i in range(5)])
    before = {p: p.read_bytes() for p in box.data.iterdir()}
    view = c.get_chronicle_view(home, as_of=DAY)
    assert not view['watermark'] and before == {p: p.read_bytes() for p in box.data.iterdir()}
    story, = view['stories']
    assert story['status'] == '已完成' and set(story['tools']) == set(TOOLS)
    assert [n['stage'] for n in story['nodes']] == ['起念', '停滞', '转折', '推进', '完成']
    assert [_common.resolve_msg_id(home, n['msg_id']) for n in story['nodes']] == [t['msg_id'] for t in turns]
    assert all(n['msg_fp'].startswith('fp_') for n in story['nodes'])
    shift, = view['viewpoint_shifts']
    assert (shift['before']['msg_id'], shift['after']['msg_id']) == ('orbit-1', 'orbit-3')
    assert shift['turn_date'] == '2025-01-03'
    _themes.upsert_theme(box.data, 'manual', '另一个标题')
    assert c.get_chronicle_view(home, as_of=DAY)['stories'][0]['story_id'] == story['story_id']


def test_phrases_and_noise(box):
    import _chronicle as c
    home = records(box, [dict(t, proj='') for t in series('orbit')])
    story, = c.get_chronicle_view(home, as_of=DAY)['stories']
    assert story['message_count'] == 5
    records(box, [dict(t, proj=f'work/branch{i}') for i, t in enumerate(series('orbit'))])
    assert len(c.get_chronicle_view(home, as_of=DAY)['stories']) == 1
    noise = ['选择题：A.已发布 B.正在推进', '如果已经完成了呢', '同事说已发布', '还没做完，没上线',
             '希望能上线了', '已经做出了样稿吗？', '他把样稿做出来了', '日志：已完成', '朋友已经写了样稿']
    assert all(c._stage(text) not in ('完成', '推进') for text in noise)


def test_report_first_and_ledger_actions(box):
    import _chronicle as c
    import _desk
    import render
    from .test_v5_desk import desk_constants
    home = records(box, series('orbit'), series('tree', ['打算做一套树木图册']))
    one, two = '2025-01-01', '2025-01-03'
    quotes = f'- {one} 你说「{STEPS[0]}」\n- {two} 「{STEPS[2]}」'
    sections = dict(lines=f'## 星环图册 · 还在走\n{quotes}\n现在的问题是：何时再版？\n'
                          f'## 识别树木 · 没了下文\n- {one} 「打算做一套树木图册」',
                    noticed='**从手册到单页**\n' + quotes + '\n换了形式。还要印吗？',
                    habits='## 怎么跟你说话\n1. **先画草图再写代码**——「' + STEPS[0] + '」（' + one + '）\n'
                           '## 你常说的词\n|你常说|次数|出现时的信号|\n|---|---|---|\n|草图|3次|要看轮廓|',
                    portrait='## 一句话\n你先看图。\n## 跟你合作最顺的方式\n- 先看局部再画全图',
                    note='# 你想印几本？\n' + quotes + '\n虚构港 c-001 u_private\n要印吗？',
                    ai_eyes=f'## 在这里，你是什么样\n### Codex：画图搭档\n主要在干：画图\n怎么说话：简短\n'
                            f'代表原话：「{STEPS[0]}」（{one}）\n## AI 也看错过你\n「你画书」（{one}，Codex）\n「不是书」（{one}）',
                    timeline='## 本期对账\n只画了一页\n### 星图（2025-01 ~ 2025-02）\n画图\n## 以前的你，后来的你\n' + quotes)
    report = dict(version=2, updated_at=DAY, sections=sections,
                  claims=[dict(claim_id='c-001', section='lines', text='星环图册', tool='Codex', date=one,
                               msg_ids=['orbit-1', 'orbit-3'])], ai_perspectives=dict(tool_profiles=[], dialogues=[]))
    dump(box.data / 'report_evidence.json', report)
    write(box.data / 'privacy/redact.txt', '虚构港')
    jsonl(box.data / 'promises.jsonl', [dict(status='open', date=one, text='寄出样书', proj='星港'),
                                         dict(status='closed', date=one, text='已结的事')])
    jsonl(box.profile / 'insights.jsonl', [dict(status='active', fact='检查样稿'), dict(status='dismissed', fact='过期事实')])
    c.sync_chronicle(home, as_of=DAY)
    view = c.get_chronicle_view(home, as_of=DAY)
    first, second = view['stories'][:2]
    assert first['source'] == 'report' and first['title'] == '星环图册' and first['status'] == '进行中'
    assert first['question'] == '现在的问题是：何时再版？' and first['msg_ids'] == ['orbit-1', 'orbit-3']
    assert second['status'] == '已搁置' and second['title'] == '识别树木'
    assert [i['title'] for i in view['shelved_ideas']] == ['识别树木', '寄出样书', '检查样稿']
    shift, = view['viewpoint_shifts']
    assert shift['topic'] == '从手册到单页' and shift['question'] == '还要印吗？' and shift['after']['msg_id'] == 'orbit-3'
    assert [r['title'] for r in view['recipes']] == ['先画草图再写代码', '先看局部再画全图']
    assert _desk.build_desk_data(home, 'all')['shipped_objects'][0]['title'] == '星环图册'
    data, runtime = desk_constants(render.build_desk_page(box.data)[1])
    payload = data['report']
    assert runtime == {'mode': 'static'} and payload['has_report'] and payload['updated_at'] == DAY
    assert not any(s in str(payload) for s in ('过期事实', '已结的事', '虚构港', 'u_private', 'c-001', 'orbit-1'))
    assert payload['note']['quotes'][0]['tool'] == 'ChatGPT' and payload['note']['question'] == '要印吗？'
    assert payload['portrait']['one_liner'] == '你先看图。' and payload['habits']['phrases'][0]['freq'] == '3次'
    assert payload['lines'][0]['nodes'][0]['text'] == STEPS[0] and payload['noticed'][0]['commentary'] == '换了形式。'
    assert payload['ai_eyes']['cards'][0]['doing'] == '画图' and payload['ai_eyes']['corrections'][0]['user_quote'] == '不是书'
    assert payload['timeline']['stages'][0]['name'] == '星图' and payload['timeline']['before_after'][0]['quotes']
    assert payload['promises'][0]['proj'] == '星港' and payload['insights'][0]['fact'] == '检查样稿'
    with running_server(box) as srv:
        for endpoint in ('desk', 'chronicle'):
            assert json_body(http_request(srv.port, 'GET', '/api/' + endpoint))['report'] == payload
        sections['lines'] = sections['lines'].replace('还在走', '已经收线')
        dump(box.data / 'report_evidence.json', report)
        assert json_body(http_request(srv.port, 'GET', '/api/chronicle'))['stories'][0]['status'] == '已完成'
    assert c.sync_chronicle(home, as_of=DAY)['recomputed_stories'] == [first['story_id']]
    c.apply_correction(home, dict(action='split_node', op_id='split', story_id=first['story_id'], msg_id='orbit-3'))
    assert 'orbit-3' not in c.get_chronicle_view(home)['stories'][0]['msg_ids']
    c.undo_correction(home, 'split')
    c.apply_correction(home, dict(action='edit_summary', op_id='edit', story_id=first['story_id'], summary='已印刷'))
    assert c.get_chronicle_view(home)['stories'][0]['summary'] == '已印刷'
    c.apply_correction(home, dict(action='exclude_result', op_id='hide', item_id=first['story_id']))
    assert '星环图册' not in by_title(c.get_chronicle_view(home))
    c.undo_correction(home, 'hide')
    assert '星环图册' in by_title(c.get_chronicle_view(home))
    c.apply_correction(home, dict(action='recipe_feedback', op_id='like', recipe_id=view['recipes'][0]['recipe_id'],
                                  status='confirmed'))
    c.apply_correction(home, dict(action='shelved_drop', op_id='drop', idea_id=view['shelved_ideas'][1]['idea_id']))
    assert '✓ desk_overrides.json' in run('self_check')


def test_later_progress_and_noise_do_not_close_exam(box):
    import _chronicle as c
    home = records(box, series('建筑制图备考', ['模拟考试考完了', '正在复习错题', '十二月还要参加考试']),
                   series('demo-proxy', ['谢谢', '提交推送吧', '可以']), series('day8', ['你好', '哈咯', '你安排吧']))
    view = c.get_chronicle_view(home, as_of='2025-01-04')
    story, = view['stories']
    assert story['status'] == '进行中' and story['title'] == '建筑制图备考'
    assert not view['shelved_ideas']


def test_incremental_only_changed_story_is_built(box, monkeypatch):
    import _chronicle as c
    projects = ['moon', 'pine', 'cloud', 'brook', 'wind']
    sample = [series(k, ('想做一个星盘', '星盘卡住了')) for k in projects]
    home = records(box, *sample)
    c.sync_chronicle(home, as_of=DAY)
    before = by_title(c.get_chronicle_view(home))
    assert len(before) == 5
    built = []
    original = c._build_story

    def track(sid, *args):
        built.append(sid)
        return original(sid, *args)

    monkeypatch.setattr(c, '_build_story', track)
    records(box, *sample, series('cloud')[2:4])
    report = c.sync_chronicle(home, as_of=DAY)
    assert report['mode'] == 'incremental'
    assert report['recomputed_stories'] == built == [before['cloud']['story_id']]
    after = by_title(c.get_chronicle_view(home))
    for key in projects:
        if key != 'cloud':
            assert before[key]['story_id'] in report['unchanged_stories']
            assert json.dumps(before[key]) == json.dumps(after[key])
    assert after['cloud']['message_count'] == 4
    assert not c.sync_chronicle(home, as_of=DAY)['recomputed_stories']
    c.apply_correction(home, dict(action='edit_summary', story_id=before['pine']['story_id'], summary='先画一版', op_id='p'))
    assert c.sync_chronicle(home, as_of=DAY)['recomputed_stories'] == [before['pine']['story_id']]
    write(box.data / c.STATE, '{')
    assert len(c.sync_chronicle(home, as_of=DAY)['recomputed_stories']) == 5


def test_persistent_corrections_replay_and_undo(box):
    import _chronicle as c
    import _desk
    home = records(box, series('orbit'), series('dust'), series('sun', STEPS[:3]), series('snow', STEPS[:3]),
                   series('mist', STEPS[:2]), series('stone', STEPS[:2]), series('river', STEPS[:2]))
    c.sync_chronicle(home, as_of=DAY)
    view = c.get_chronicle_view(home)
    ids = {title: s['story_id'] for title, s in by_title(view).items()}
    ideas = {i['title']: i['idea_id'] for i in view['shelved_ideas']}
    recipe = view['recipes'][0]['recipe_id']
    source = (box.data / 'user_messages.jsonl').read_bytes()

    def change(op_id, action, **fields):
        return c.apply_correction(home, dict(action=action, op_id=op_id, **fields))

    change('hide', 'exclude_result', item_id=ids['dust'])
    change('edit', 'edit_summary', story_id=ids['orbit'], summary='已经交稿', title='星环说明')
    change('split', 'split_node', story_id=ids['orbit'], msg_id='orbit-2')
    change('join', 'merge_story', source_story_id=ids['mist'], target_story_id=ids['stone'])
    change('join2', 'merge_story', source_story_id=ids['stone'], target_story_id=ids['river'])
    with pytest.raises(ValueError, match='互相合并'):
        change('loop', 'merge_story', source_story_id=ids['river'], target_story_id=ids['mist'])
    change('feedback', 'recipe_feedback', recipe_id=recipe, status='dismissed', note='这次不合适')
    change('drop', 'shelved_drop', idea_id=ideas['sun'])
    fields = dict(idea_id=ideas['snow'], step='先画一张图', due='2030-03-01', proof='能看见图例')
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: change('move', 'shelved_promote', **fields), range(4)))
    assert results == [results[0]] * 4
    with pytest.raises(ValueError, match='操作编号'):
        change('move', 'shelved_promote', **dict(fields, step='做两张'))
    card, = rows(box.data / 'bets.jsonl')
    assert card['idea_id'] == ideas['snow'] and card['id'] == results[0]['bet_id']
    assert card['first_ship'] == fields['step'] and card['win_criteria'] == fields['proof']
    assert card['story_id'] == ids['snow'] and card['deadline'] == fields['due']
    assert c.sync_chronicle(home, full=True, as_of=DAY)['mode'] == 'full'
    view = c.get_chronicle_view(home)
    stories = by_title(view)
    assert stories['星环说明']['summary'] == '已经交稿'
    assert 'orbit-2' not in [n['msg_id'] for n in stories['星环说明']['nodes']]
    assert stories['river']['message_count'] == 6 and 'stone' not in stories and 'mist' not in stories
    assert next(r for r in view['recipes'] if r['recipe_id'] == recipe)['feedback_status'] == 'dismissed'
    statuses = {i['title']: i['status'] for i in view['shelved_ideas']}
    assert statuses['sun'] == 'dismissed' and statuses['snow'] == 'promoted'
    assert (box.data / 'user_messages.jsonl').read_bytes() == source
    for kwargs in [dict(window='all'), dict(date_from='2025-01-02', date_to='2025-01-05')]:
        desk = _desk.build_desk_data(home, today=DAY, **kwargs)
        item, = desk['shipped_objects']
        assert item['summary'] == '已经交稿' and item['title'] == '星环说明'
        assert desk['headline']['shipped_action_count'] == 1
    change('later', 'edit_summary', story_id=ids['orbit'], summary='修正后的结论')
    assert c.undo_correction(home, 'edit') == c.undo_correction(home, 'edit')
    assert by_title(c.get_chronicle_view(home))['orbit']['summary'] == '修正后的结论'
    c.undo_correction(home, 'move')
    assert rows(box.data / 'bets.jsonl')[0]['status'] == 'dropped'
    assert next(i for i in c.get_chronicle_view(home)['shelved_ideas'] if i['idea_id'] == ideas['snow'])['status'] == 'active'
    c.undo_correction(home, 'hide')
    assert len(_desk.build_desk_data(home, window='all', today=DAY)['shipped_objects']) == 2
    assert len([op for op in load(box.data / c.OVERRIDES)['ops'] if op['op_id'] == 'move']) == 1


def test_closed_dates_and_api(box):
    import _desk
    import _chronicle as c
    home = records(box, series('orbit'), series('sun', STEPS[:3]))
    for key, start in [('7d', '2025-03-26'), ('30d', '2025-03-03'), ('month', DAY), ('90d', '2025-01-02'),
                       ('year', '2025-01-01'), ('all', '2025-01-01')]:
        assert _desk.build_desk_data(home, key, today=DAY)['span']['from'] == start
    with pytest.raises(ValueError, match='开始日期不能晚于结束日期'):
        _desk.build_desk_data(home, date_from=DAY, date_to='2024-01-01')
    with running_server(box) as srv:
        def get(path):
            return http_request(srv.port, 'GET', '/api/' + path)

        def post(name, body):
            return post_json(srv.port, '/api/' + name, body, token=srv.token)

        for name in ('sync', 'correction'):
            assert post_json(srv.port, '/api/' + name, {}).status == 403
        for query in ('from=2025-02-30&to=2025-03-01', 'from=&to=', 'from=2025-01-01', 'from=2025-03-02&to=2025-03-01'):
            bad = get('desk?' + query)
            assert bad.status == 400 and json_body(bad)['error']
        for key in _desk.WINDOWS:
            assert json_body(get('desk?window=' + key))['range'] == key
        path = 'desk?from=2025-01-04&to=2025-01-05'
        desk = json_body(get(path))
        assert desk['range_meta']['message_count'] == 2 and desk['headline']['result_count'] == 1
        progress = json_body(get('desk?from=2025-01-04&to=2025-01-04'))
        assert progress['headline']['prep_count'] == 0 and progress['headline']['in_progress_count'] == 1
        assert json_body(get('desk?from=2025-01-01&to=2025-01-01'))['headline']['prep_count'] == 2
        assert get('chronicle').status == 200 and not (box.data / c.STATE).exists()
        assert json_body(post('sync', {'full': True}))['mode'] == 'full'
        before = (box.data / c.STATE).read_bytes()
        view = json_body(get('chronicle'))
        assert view['watermark']['message_count'] == 8 and before == (box.data / c.STATE).read_bytes()
        edit = dict(action='exclude_result', item_id=desk['shipped_objects'][0]['id'], msg_id='orbit-5', op_id='hide')
        assert post('correction', edit).status == 200
        assert post('correction', dict(edit, reason='改理由')).status == 400
        assert not json_body(get(path))['shipped_objects']
        assert post('correction', dict(action='undo', target_op_id='hide', op_id='undo-hide')).status == 200
        assert json_body(get(path))['shipped_objects']
        move = dict(action='shelved_promote', idea_id=view['shelved_ideas'][0]['idea_id'], step='做一页样稿', due='2030-01-01', op_id='move')
        assert json_body(post('correction', move))['bet_id'] == rows(box.data / 'bets.jsonl')[0]['id']


def test_privacy_changes_after_sync(box):
    import _chronicle as c
    import _common
    home = records(box, series('orbit'), series('moon', STEPS[:3]), series('hidden', ['不能展示的原话']),
                   [dict(series('ban')[0], agent='Demo Client', msg='屏蔽来源的文字')])
    c.sync_chronicle(home, as_of=DAY)
    before = (box.data / c.STATE).read_bytes()
    write(box.data / 'privacy/redact.txt', '星环\nobj-\n完成\n2025\n')
    dump(box.data / 'layers/redact_list.json', {'words': ['手册', 'fp_', 'node-', '转折']})
    dump(box.data / 'privacy/exclude.json', {'dirs': ['hidden'], 'agents': ['Demo Client']})
    with running_server(box) as srv:
        api = json_body(http_request(srv.port, 'GET', '/api/chronicle'))
    assert before == (box.data / c.STATE).read_bytes()
    for view in (api, c.get_chronicle_view(home)):
        text = json.dumps(view, ensure_ascii=False)
        for word in ('不能展示', '屏蔽来源', 'Demo Client', 'hidden', '星环', '手册'):
            assert word not in text
        story = by_title(view)['orbit']
        assert story['story_id'].startswith('obj-') and story['status'] == '已完成'
        assert story['last_date'] == '2025-01-05' and story['nodes'][2]['stage'] == '转折'
        assert story['nodes'][0]['msg_fp'] == _common.message_fingerprint(series('orbit')[0])
        assert view['recipes'] and view['shelved_ideas'] and view['viewpoint_shifts']
    c.sync_chronicle(home, as_of=DAY)
    assert '不能展示' not in (box.data / c.STATE).read_text(encoding='utf-8')


def test_cli_shelved_threshold_and_story(box):
    import _chronicle as c
    home = records(box, series('orbit'), series('moon', STEPS[:3]))
    assert not c.get_chronicle_view(home, as_of='2025-03-03')['shelved_ideas']
    idea, = c.get_chronicle_view(home, as_of='2025-03-04')['shelved_ideas']
    assert idea['idle_days'] == 60
    assert '重算 2 件' in run('wm', 'sync', '--full')
    assert '未变动 2 件' in run('wm', 'sync')
    assert idea['idea_id'] in run('wm', 'shelved', 'list', '--as-of', DAY)
    sid = idea['story_id']
    assert sid in run('wm', 'story', 'list')
    op = run('wm', 'story', 'edit', sid, '--summary', '先试一版').split()[-1]
    assert '先试一版' in run('wm', 'story', 'show', sid)
    run('wm', 'story', 'undo', op)
    assert '先试一版' not in run('wm', 'story', 'show', sid)
    op = run('wm', 'shelved', 'drop', idea['idea_id']).split()[-1]
    assert idea['idea_id'] not in run('wm', 'shelved', 'list')
    run('wm', 'story', 'undo', op)
    run('wm', 'shelved', 'promote', idea['idea_id'], '--step', '画草图', '--due', '2030-01-01')
    assert rows(box.data / 'bets.jsonl')[0]['first_ship'] == '画草图'
