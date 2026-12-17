"""只在临时目录用虚构档案检查隐私、增量合并、报告和服务缓存。"""
import json
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest

from .test_v3_reliability import DAY, SCRIPTS, box, dump, jsonl, load, message, rows, run, write
from .test_v5_desk import http_request, running_server
from .test_v2_memory_and_letters import evidence, get, post


def seed(box):
    jsonl(box.data / 'user_messages.jsonl', [message('星图已经发布了', msg_id='u_one'),
          dict(message('月球图册已经完成了', msg_id='u_two', agent='cursor'), proj='moon')])
    return box.data.parent


@pytest.mark.parametrize('name,broken', [('layers/redact_list.json', b'{'), ('layers/redact_list.json', b'[null]'),
                                        ('privacy/redact.txt', b'\xff')])
def test_corrupt_privacy_stops_private_reads_only(box, name, broken):
    import _chronicle as c
    import _desk
    import render
    home = seed(box)
    write(box.data / 'layers/public.md', '- 欢迎讨论星空')
    path = box.data / name
    write(path, '[]' if name.endswith('json') else '星图')
    with running_server(box) as srv:
        for url in ('desk', 'chronicle', 'perspectives'):
            get(srv, url)
        assert len(get(srv, 'memory')['scenes']) == 4
        path.write_bytes(broken)
        for url in ('desk', 'chronicle', 'perspectives', 'memory', 'letters', 'export', 'search', 'ctx?sid=stars'):
            res = http_request(srv.port, 'GET', '/api/' + url)
            assert res.status == 500 and '脱敏清单' in res.text and '星图' not in res.text
        assert list(get(srv, 'memory?scene=public')['scenes']) == ['public']
    for call in (lambda: c.sync_chronicle(home), lambda: _desk.build_desk_data(home),
                 lambda: c.get_chronicle_view(home), lambda: render.build_desk_page(box.data)):
        with pytest.raises(ValueError, match='脱敏清单'):
            call()


@pytest.mark.parametrize('name,invalid', [('corpus_all.jsonl', '{'), ('user_messages.jsonl', '[]'), ('ai_messages.jsonl', '1')])
def test_merge_rejects_bad_line_without_write(box, name, invalid):
    seed(box)
    path = box.data / name
    write(path, json.dumps(message('一条记录')) + '\n' + invalid + '\n')
    before = {p: p.read_bytes() for p in box.data.iterdir()}
    out = run('extract_ai' if name.startswith('ai_') else 'extract_all', '--merge', '--force', code=2)
    assert name in out and '第2行' in out
    assert all(p.read_bytes() == raw for p, raw in before.items())


def test_merge_detects_divergence(box):
    seed(box)
    jsonl(box.data / 'corpus_all.jsonl', [message('一条独有历史')])
    before = {p: p.read_bytes() for p in box.data.iterdir()}
    assert '分歧' in run('extract_all', '--merge', code=2)
    assert all(p.read_bytes() == raw for p, raw in before.items())


def test_concurrent_merges_keep_both_alias_tables(box):
    import _common as common
    for prefix, name in [('u', 'user_messages'), ('a', 'ai_messages')]:
        jsonl(box.data / (name + '.jsonl'), [message('同一条消息', msg_id=prefix + suffix) for suffix in ('_1', '_2')])
    with common.merge_lock(box.data):
        with pytest.raises(TimeoutError):
            with common.merge_lock(box.data, timeout=0):
                pytest.fail('锁被同时取得')
        processes = [subprocess.Popen([sys.executable, str(SCRIPTS / name), '--merge'], stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE) for name in ('extract_all.py', 'extract_ai.py')]
    for proc in processes:
        out, err = proc.communicate(timeout=30)
        assert proc.returncode == 0, (out, err)
    assert load(box.data / 'msg_id_aliases.json') == {'u_2': 'u_1', 'a_2': 'a_1'}


def test_letters_hidden_reversible_and_quote_checked(box):
    import _memory as m
    home = seed(box)
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_two'})
    anchor = dict(msg_id='u_old', quote='月球 图册已经')
    with pytest.raises(ValueError, match='不匹配'):
        m.save_letter(home, '观察', DAY, '不能伪造', [dict(anchor, quote='错引星图')])
    m.save_letter(home, '观察', DAY, '这封信引用了月面图', [anchor])
    m.save_letter(home, '无锚点', DAY, '你说「月球图册已经完成了」')
    path = box.data / m.LETTERS
    before = path.read_bytes()
    dump(box.data / 'privacy/exclude.json', dict(agents=['cursor']))
    with running_server(box) as srv:
        assert get(srv, 'letters?include_archived=1')['letters'] == []
        page = http_request(srv.port, 'GET', '/api/export')
        assert page.status == 200 and '这封信引用了月面图' not in page.text and '月球图册' not in page.text
    assert path.read_bytes() == before
    dump(box.data / 'privacy/exclude.json', {})
    assert len(m.list_letters(home)) == 2
    records = rows(path)
    records[0]['anchors'][0]['quote'] = '编造一段引文'
    jsonl(path, records)
    assert '不匹配' in run('self_check', code=1)


def test_merge_split_exclude_before_date_filter(box):
    import _chronicle as c
    import _desk
    home = seed(box)
    ids = {s['title']: s['story_id'] for s in c.get_chronicle_view(home)['stories']}

    def counts(n):
        desk = _desk.build_desk_data(home, date_from=DAY, date_to=DAY)
        view = c.get_chronicle_view(home)
        assert desk['headline']['shipped_count'] == n == sum(s['status'] == '已完成' for s in view['stories'])
        assert {s['story_id'] for s in view['stories']} == {o['id'] for o in desk['shipped_objects']}

    counts(2)
    c.apply_correction(home, dict(action='merge_story', source_story_id=ids['moon'], target_story_id=ids['sky'], op_id='m'))
    counts(1)
    c.apply_correction(home, dict(action='split_node', story_id=ids['sky'], msg_id='u_two', op_id='s'))
    counts(2)
    c.undo_correction(home, 's')
    c.apply_correction(home, dict(action='exclude_result', item_id=ids['sky'], op_id='e'))
    counts(0)


def test_read_only_changes_and_fast_sync(box, monkeypatch):
    import _chronicle as c
    import _themes
    home = seed(box)
    saved = c.sync_chronicle(home)
    before = (box.data / c.STATE).read_bytes()
    with monkeypatch.context() as patch:
        patch.setattr(c, '_compute', lambda *a: pytest.fail('重复解析原话'))
        patch.setattr(c, '_cache', lambda *a: pytest.fail('重复解析状态'))
        assert not c.sync_chronicle(home)['recomputed_stories']
    source = box.data / 'user_messages.jsonl'
    jsonl(source, [message('星图的样稿已经完成了', msg_id='u_one')])
    assert c.get_chronicle_view(home)['total_stories'] == 1
    _themes.upsert_theme(box.data, 'book', '制图', keywords=['星图'])
    view = c.get_chronicle_view(home)
    assert view['stories'][0]['title'] == '制图'
    c.apply_correction(home, dict(action='exclude_result', msg_id='u_old', op_id='hide'))
    assert c.get_chronicle_view(home)['stories']
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_one'})
    view = c.get_chronicle_view(home)
    assert not view['stories'] and view['watermark']['synced_at'] == saved['synced_at']
    assert before == (box.data / c.STATE).read_bytes()


def test_v2_strict_and_ai_evidence(box):
    import _memory as m
    import check_quotes
    home = seed(box)
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_one', 'u_a': 'u_one', 'a_old': 'a_one'})
    jsonl(box.data / 'ai_messages.jsonl', [message('试试这样配色', msg_id='a_one', role='assistant', agent='pi')])
    report = evidence()
    report['ai_perspectives']['dialogues'][0]['msg_ids'] = ['u_one', 'a_old']
    m.save_report_evidence(home, report)
    assert not check_quotes.verify_report_evidence(home) and m.get_ai_perspectives_view(home)['dialogues']
    run('render', 'all')
    assert '严格模式通过' in run('self_check', '--strict')
    report['claims'][0]['msg_ids'] = ['a_one']
    with pytest.raises(ValueError, match='a_one'):
        m.save_report_evidence(home, report)
    dump(box.data / 'privacy/exclude.json', {'agents': ['pi']})
    assert '来源已排除' in check_quotes.verify_report_evidence(home)[0]
    assert not m.get_ai_perspectives_view(home)['dialogues']


def test_aliases_in_all_quote_formats(box):
    import check_quotes
    seed(box)
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_one'})
    files = [box.profile / ('quote.' + suffix) for suffix in ('md', 'json', 'jsonl')]
    write(files[0], f'{DAY} [u_old] 「星图已经发布了」')
    for path in files[1:]:
        dump(path, dict(date=DAY, msg_id='u_old', quote='星图已经发布了'))
    stats = {}
    assert not check_quotes.check_quotes(box.data, target_files=files, stats=stats) and stats['verified'] == 3
    write(files[0], f'{DAY} [u_old] 「虚构的引文」')
    assert len(check_quotes.check_quotes(box.data, target_files=files)) == 1
    source = box.data / 'user_messages.jsonl'
    jsonl(source, rows(source) * 2)
    errors = check_quotes.check_quotes(box.data, target_files=files)
    assert len(errors) == 3 and all('重复' in r[-1] for r in errors)


def test_writes_replay_and_reject_reuse(box):
    import _memory as m
    home = seed(box)
    letter = m.save_letter(home, '观察', DAY, '看月亮')
    with running_server(box) as srv:
        for name, fields in [('bet/add', dict(title='练习绘图', deadline='2030-01-01', win='画好', stop='没画')),
                             ('freeze/add', dict(title='星球仪', until='2030-01-01')),
                             ('writeback/add', dict(msg='画好了星图')),
                             ('letters', dict(action='rebut', letter_id=letter['letter_id'], quote='月亮', note='也看星星')),
                             ('claim/refute', dict(claim_id='note-1', source_type='note', reason='不同意'))]:
            payload = dict(fields, op_id=name)
            with ThreadPoolExecutor(max_workers=4) as pool:
                replies = list(pool.map(lambda _: post(srv, name, **payload), range(4)))
            assert replies == replies[:1] * 4
            assert '操作编号' in post(srv, name, 400, **dict(payload, note='换个内容'))['error']
        post(srv, 'writeback/add', 400, op_id='bet/add', msg='换个接口')
    assert len(rows(box.data / 'bets.jsonl')) == len(rows(box.data / 'freeze_list.jsonl')) == 1
    assert len(rows(box.data / 'user_writebacks.jsonl')) == 2
    assert len(m.list_letters(home)[0]['rebuttals']) == 1


def test_dedup_consistency_and_context(box):
    import _desk, _chronicle, _memory
    home = box.data.parent
    records = [message('星图已经发布了', msg_id=mid) for mid in ('u_one', 'u_copy')]
    for name in ('corpus_all.jsonl', 'user_messages.jsonl'):
        jsonl(box.data / name, records)
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_copy'})
    run('dedup')
    assert load(box.data / 'msg_id_aliases.json')['u_copy'] == 'u_one'
    assert _desk.build_desk_data(home, 'all')['meta']['message_count'] == 1
    assert _memory.get_ai_perspectives_view(home)['tool_profiles'][0]['message_count'] == 1
    assert _chronicle.get_chronicle_view(home)['stories'][0]['message_count'] == 1
    assert _desk.fetch_context(box.data, msg_id='u_old')[0]['msg_id'] == 'u_one'


def test_story_bounds_and_cache(box, monkeypatch):
    import _chronicle as c
    import _desk, _memory
    home = box.data.parent
    turns = [dict(msg=f'研究一下第{i}种星图配色', date=DAY, msg_id=f'u_{i}', project=f'work/sky{i%50}', agent='pi')
             for i in range(500)]
    turns += [message(text, msg_id=f'cmd-{i}') for i, text in enumerate(['/help', '/clear', '/run now', '哇哇哇！！！', '加油！'])]
    jsonl(box.data / 'user_messages.jsonl', turns)
    view = c.get_chronicle_view(home)
    assert view['total_stories'] == 50 and len(view['stories']) == 40
    assert all(s['message_count'] == 10 for s in view['stories'])
    assert len(run('wm', 'story', 'list').splitlines()) == 50
    assert not _desk._short('哇哇哇想做啊')
    sid = c.get_chronicle_view(home, limit=None)['stories'][-1]['story_id']
    for action in ('edit_summary', 'exclude_result', 'merge_story', 'split_node'):
        with pytest.raises(ValueError, match='没有找到'):
            c.apply_correction(home, dict(action=action, story_id='none', summary='错误', source_story_id=sid,
                                          target_story_id='none', msg_id='u_1', op_id=action))
    assert not (box.data / c.OVERRIDES).exists()
    c.apply_correction(home, dict(action='edit_summary', story_id=sid, title='手工修改', op_id='valid'))
    with running_server(box) as srv:
        get(srv, 'desk?window=all')
        assert get(srv, 'chronicle')['stories'][0]['title'] == '手工修改'
        assert get(srv, 'perspectives')['tool_profiles']
        with monkeypatch.context() as patch:
            for module, name in [(_desk, '_corpus'), (_memory, 'get_ai_perspectives_view'), (c, 'get_chronicle_view')]:
                patch.setattr(module, name, lambda *a, **kw: pytest.fail('缓存未命中'))
            assert get(srv, f'desk?from={DAY}&to={DAY}')['meta']['message_count'] == len(turns)
            assert get(srv, 'chronicle')['total_stories'] == 50
            get(srv, 'perspectives')
        dump(box.data / 'privacy/exclude.json', dict(agents=['pi']))
        assert not get(srv, 'chronicle')['stories']
        assert all(r['tool'] != 'pi' for r in get(srv, 'perspectives')['tool_profiles'])
