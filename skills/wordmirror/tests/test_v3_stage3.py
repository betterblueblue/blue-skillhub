"""言镜第三期：复用第二期逐例隔离的 box 和虚构星图报告 ready。"""
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import Mock

import pytest

from .test_v3_reliability import SCRIPTS, box, ready, dump, jsonl, load, rows, run


FIRST, NEXT, LAST = '2025-01-01', '2025-02-01', '2025-03-01'


def wm(*args, **kwargs):
    return run('wm', *args, **kwargs)


def report(*args):
    return json.loads(wm(*args, '--json'))


def view(key='wood', *args):
    return report('theme', 'view', key, *args)


def add_wood():
    wm('theme', 'add', 'wood', '--name', '木工练习', '--keywords', '木工，榫头,木盒',
       '--dirs', 'Shop,SHOP，Bench', '--boundary', '只看练习')


def event(mid, sid, text, day=FIRST, proj='demo/Shop', agent='codex'):
    return dict(msg_id=mid, sid=sid, msg=text, date=day, proj=proj, agent=agent)


def ids(records, field='id'):
    return [r[field] for r in records]


def check_messages(result, confirmed, candidates):
    assert ids(result['confirmed_msgs'], 'msg_id') == confirmed
    assert ids(result['candidate_msgs'], 'msg_id') == candidates


def test_theme_update_and_archive(box):
    add_wood()
    path = box.data / 'themes.json'
    first, = load(path)['themes']
    assert first['dirs'] == ['shop', 'bench']
    assert first['keywords'] == ['木工', '榫头', '木盒']
    wm('theme', 'add', 'wood', '--name', '木盒练习', '--boundary', '只做盒盖',
       '--keywords', '盒盖', '--dirs', 'Lid')
    updated, = load(path)['themes']
    assert updated == dict(first, name='木盒练习', boundary='只做盒盖', keywords=['盒盖'],
                           dirs=['lid'], updated_at=updated['updated_at'])
    assert 'wood 木盒练习 只做盒盖' in wm('theme', 'list')
    wm('theme', 'archive', 'wood')
    assert 'wood' not in wm('theme', 'list')
    assert 'wood 木盒练习 只做盒盖 已归档' in wm('theme', 'list', '--all')


@pytest.mark.parametrize('key', ['', 'a b', 'a，b', 'a/b'])
def test_invalid_theme_id(box, key):
    assert '主题编号不能为空' in wm('theme', 'add', key, '--name', '速写', code=1)
    assert not (box.data / 'themes.json').exists()


@pytest.mark.parametrize('action', ['archive', 'view'])
def test_missing_theme(action):
    assert '找不到主题「missing」' in wm('theme', action, 'missing', code=1)


def test_no_theme_inside_skill(tmp_path, monkeypatch):
    copy = tmp_path / 'wordmirror'
    scripts = shutil.copytree(SCRIPTS, copy / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(SCRIPTS.parent / 'SKILL.md', copy)
    monkeypatch.setenv('WORD_MIRROR_HOME', str(copy))
    before = snapshot(copy)
    for args in [('theme', 'add', 'wood', '--name', '木工练习'), ('wb', 'add', '私事'),
                 ('promise', 'add', '--global', '私事'), ('corr', 'add', '私事', '--rule', '不写'),
                 ('insight', 'set', 'i1', 'dismissed')]:
        assert '不能把个人记录写进技能目录' in wm(*args, scripts=scripts, code=1)
        assert snapshot(copy) == before
    jsonl(copy / 'data/promises.jsonl', [dict(status='open', text='私事')])
    before = snapshot(copy)
    for args in [('revise', '私事', '--date', NEXT), ('done', '私事'), ('drop', '私事')]:
        assert '技能目录' in wm('promise', *args, scripts=scripts, code=1)
        assert snapshot(copy) == before


@pytest.fixture
def shared(box):
    add_wood()
    wm('theme', 'add', 'paint', '--name', '水彩速写', '--keywords', '木盒')
    jsonl(box.data / 'corpus_dedup.jsonl', [
        event('m1', 's1', '画出轮廓', proj='demo/paper'),
        event('m2', 's2', '木盒练习'), event('m3', 's2', '木盒上色', NEXT),
    ])
    return box


def test_multiple_themes_and_message_override(shared):
    wm('theme', 'link', '--theme', 'wood,paint', '--sid', 's1')
    for key in ('wood', 'paint'):
        check_messages(view(key), ['m1'], ['m2', 'm3'])
    wm('theme', 'exclude', '--theme', 'wood', '--sid', 's2')
    check_messages(view(), ['m1'], [])
    wm('theme', 'link', '--theme', 'wood', '--msg', 'm3')
    check_messages(view(), ['m1', 'm3'], [])
    check_messages(view('paint'), ['m1'], ['m2', 'm3'])
    wm('theme', 'link', '--theme', 'wood', '--sid', 's2')
    check_messages(view(), ['m1', 'm2', 'm3'], [])


@pytest.mark.parametrize('flag,target,linked,remaining', [
    ('--sid', 's2', ['m2', 'm3'], []), ('--msg', 'm2', ['m2'], ['m3']),
])
def test_skip_then_link_only_one_theme(shared, flag, target, linked, remaining):
    wm('theme', 'skip', flag, target)
    for key in ('wood', 'paint'):
        check_messages(view(key), [], remaining)
    wm('theme', 'link', '--theme', 'paint', flag, target)
    check_messages(view('paint'), linked, remaining)
    check_messages(view(), [], remaining)


def test_bad_link_preserves_bytes(box):
    add_wood()
    wm('theme', 'link', '--theme', 'wood', '--sid', 's1')
    path = box.data / 'theme_links.jsonl'
    before = path.read_bytes() + b'{broken\r\n'
    path.write_bytes(before)
    assert 'theme_links.jsonl 第2行有误' in wm('theme', 'skip', '--sid', 's1', code=1)
    assert path.read_bytes() == before


def decision(box, topic, text, day, *options):
    wm('wb', 'add', text, '--topic', topic, '--kind', 'decision', '--date', day, *options)
    return rows(box.data / 'user_writebacks.jsonl')[-1]


@pytest.fixture
def periods(box):
    add_wood()
    corpus = box.data / 'corpus_dedup.jsonl'
    first = event('old', 's1', '木盒还没拼好')
    jsonl(corpus, [first])
    wm('theme', 'link', '--theme', 'wood', '--sid', 's1')
    old = decision(box, 'wood', '先拼整盒', FIRST, '--revisit', '拼好后检查缝隙', '--status', 'confirmed')
    assert old['revisit_when'] == '拼好后检查缝隙'
    jsonl(box.data / 'promises.jsonl', [
        dict(id='p1', topic='wood', text='量盒盖', status='open', date=FIRST),
        dict(id='p2', topic='wood', text='备料', status='closed', date=FIRST, closed_date=NEXT),
        dict(id='p3', topic='run', text='慢跑', status='open', date=FIRST),
    ])
    jsonl(box.profile / 'insights.jsonl', [dict(id='i1', status='active', fact='只做大盒',
          evidence=[dict(date=FIRST, msg='木盒还没拼好', src='corpus')])])
    jsonl(corpus, [first, event('new', 's2', '先试小样', NEXT, 'demo/sample', 'cursor'),
                   event('word', 's3', '木工图纸', LAST, 'demo/paper'),
                   event('dir', 's4', '画尺寸', LAST, r'demo\BENCH\notes'),
                   event('other', 's5', '跑步训练', LAST, 'demo/track')])
    wm('theme', 'link', '--theme', 'wood', '--msg', 'new')
    new = decision(box, 'wood', '先做小样', NEXT, '--supersedes', old['id'])
    wm('insight', 'set', 'i1', 'dismissed', '--reply', '小盒也做')
    return old, new


def check_history(result, old):
    history = result['blocked_history']
    assert history['superseded_writebacks'] == [dict(id=old['id'], msg=old['msg'])]
    assert ids(history['dismissed_insights']) == ['i1']
    insight, = history['dismissed_insights']
    assert insight['user_reply'] == '小盒也做' and 'reply' not in insight
    assert insight['evidence'] == [dict(date=FIRST, msg='木盒还没拼好', src='corpus')]


def test_view_across_tools_and_dates(periods):
    old, new = periods
    result = view()
    check_messages(result, ['old', 'new'], ['word', 'dir'])
    assert [(r['agent'], r['proj']) for r in result['confirmed_msgs']] == [
        ('codex', 'demo/Shop'), ('cursor', 'demo/sample')]
    assert result['writebacks'] == [new]
    assert ids(result['open_promises']) == ['p1']
    assert ids(result['closed_promises']) == ['p2']
    check_history(result, old)
    check_messages(view('wood', '--from', NEXT, '--to', NEXT), ['new'], [])
    for flag in ('--from', '--to'):
        assert '有效日期' in wm('theme', 'view', 'wood', flag, '2025-02-29', code=1)


def test_compare_themes(box, periods):
    wm('theme', 'add', 'run', '--name', '跑步训练')
    wm('theme', 'link', '--theme', 'run', '--sid', 's5')
    result = report('theme', 'compare', 'run', '--with', 'wood')
    assert result['mode'] == 'themes' and result['has_reference'] is True
    focus, ref = result['focus'], result['reference']
    assert (focus['theme_id'], ref['theme_id']) == ('run', 'wood')
    assert not focus['closed_promises'] and not focus['writebacks']
    check_messages(focus, ['other'], [])
    assert ids(ref['closed_promises']) == ['p2']
    assert ref['writebacks'] == [periods[1]]
    assert [(r['msg_id'], r['msg']) for r in ref['confirmed_msgs']] == [
        ('old', '木盒还没拼好'), ('new', '先试小样')]


def test_compare_split_includes_boundary_in_later_period(periods):
    result = report('theme', 'compare', 'wood', '--split', NEXT)
    assert result['mode'] == 'periods' and result['has_reference'] is True
    early, late = result['reference'], result['focus']
    check_messages(early, ['old'], [])
    check_messages(late, ['new'], ['word', 'dir'])
    assert not early['closed_promises'] and not early['writebacks']
    assert ids(late['closed_promises']) == ['p2'] and late['writebacks'] == [periods[1]]


def test_compare_without_success(shared):
    wm('theme', 'add', 'run', '--name', '跑步训练')
    for key, hint in [('run', '没有记录'), ('paint', '没有已完成的承诺')]:
        result = report('theme', 'compare', 'wood', '--with', key)
        assert result['has_reference'] is False and hint in result['hint']
        assert result['reference']['closed_promises'] == []


def test_insight_list_update_and_render(box):
    path = box.profile / 'insights.jsonl'
    original = [dict(id='i1', status='active', fact='木盒总是蓝色', reply='旧回应',
                     evidence=[dict(date=FIRST, msg='木盒刷蓝漆', src='corpus')]),
                dict(id='i2', status='confirmed', fact='水彩先调色'),
                dict(id='i3', status='dismissed', fact='只画树叶'),
                dict(id='i4', status='archived', fact='只画风景')]
    jsonl(path, original)
    for args, expected in [((), original[:2]), (('--all',), original)]:
        assert [line.split()[0] for line in wm('insight', 'list', *args).splitlines()] == ids(expected)
    index = box.html / 'desk.html'
    run('render', 'all')
    assert '木盒总是蓝色' in index.read_text(encoding='utf-8')
    assert '旧回应' in wm('insight', 'list')
    wm('insight', 'set', 'i1', 'dismissed', '--reply', '也有黄色')
    expected = dict(original[0], status='dismissed', user_reply='也有黄色')
    del expected['reply']
    assert rows(path) == [expected, *original[1:]]
    assert '也有黄色' in wm('insight', 'list', '--all')
    run('render', 'all')
    html = index.read_text(encoding='utf-8')
    assert '木盒总是蓝色' not in html and '水彩先调色' in html


@pytest.mark.parametrize('key,tail,error', [('missing', b'', '找不到这条发现'), ('i1', b'{', '第2行有误')])
def test_insight_failures_preserve_bytes(box, key, tail, error):
    path = box.profile / 'insights.jsonl'
    jsonl(path, [dict(id='i1', status='active', fact='练习水彩')])
    before = path.read_bytes() + tail
    path.write_bytes(before)
    assert error in wm('insight', 'set', key, 'dismissed', code=1)
    assert path.read_bytes() == before


def snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in root.rglob('*')}


def test_review_after_goal_change_is_read_only(box, periods):
    old, new = periods
    decision(box, 'run', '改练慢跑', NEXT)
    wm('wb', 'add', '木料是松木', '--topic', 'wood', '--kind', 'fact')
    listed = wm('wb', 'list', '--topic', 'wood', '--kind', 'decision')
    assert [line.split('|')[0].strip() for line in listed.splitlines()] == [new['id']]
    run('render', 'all')
    assert (box.html / 'desk.html').is_file()
    before = snapshot(box.data.parent)
    args = ('review', 'pack', '--theme', 'wood', '--since')
    result = report(*args, FIRST)
    assert snapshot(box.data.parent) == before
    assert result['decisions_and_checks'] == [new]
    assert ids(result['open_promises']) == ['p1']
    check_history(result, old)
    assert result['has_new_records'] is True and result['corpus_latest_date'] == LAST
    assert ids(result['new_records'], 'msg_id') == ['new']
    assert ids(result['new_candidates'], 'msg_id') == ['word', 'dir']
    empty = report(*args, '2025-04-01')
    assert snapshot(box.data.parent) == before
    assert empty['has_new_records'] is False and '目前不知道' in empty['hint']
    assert empty['new_records'] == empty['new_candidates'] == []
    check_history(empty, old)


def test_dev_check():
    assert '0 失败' in run('self_check', '--mode', 'dev')


def test_strict_theme_checks(ready):
    wm('theme', 'add', 'sky', '--name', '星图练习')
    wm('theme', 'link', '--theme', 'sky', '--sid', 'stars')
    assert '严格模式通过' in run('self_check', '--strict')
    themes = ready.data / 'themes.json'
    links = ready.data / 'theme_links.jsonl'
    valid = load(themes)
    dump(themes, dict(valid, themes=valid['themes'] * 2))
    assert '主题编号重复：sky' in run('self_check', '--strict', code=1)
    dump(themes, valid)
    link, = rows(links)
    jsonl(links, [dict(link, themes=['missing'])])
    assert '找不到主题「missing」' in run('self_check', '--strict', code=1)
    jsonl(links, [link])
    links.write_bytes(links.read_bytes() + b'{broken')
    assert 'theme_links.jsonl 第2行有误' in run('self_check', '--strict', code=1)


def test_private_history_stays_in_its_theme(box, periods):
    wm('theme', 'add', 'run', '--name', '跑步')
    wm('wb', 'add', '木盒用松木', '--topic', 'wood')
    wm('wb', 'add', '跑步私事', '--topic', 'run')
    path = box.profile / 'insights.jsonl'
    jsonl(path, rows(path) + [dict(id='i2', status='dismissed', topic='run', fact='跑步隐私'),
                              dict(id='i3', status='dismissed', fact='其他隐私', user_reply='木工')])
    result = report('review', 'pack', '--theme', 'wood')
    assert [r['msg'] for r in result['facts']] == ['木盒用松木']
    assert result['blocked_history']['other_dismissed_count'] == 2
    assert all(secret not in str(result) for secret in ['跑步私事', '跑步隐私', '其他隐私'])
    assert ids(report('review', 'pack')['blocked_history']['dismissed_insights']) == ['i1', 'i2', 'i3']


def test_append_without_final_newline(box):
    for path, args, field in [
        (box.data / 'user_writebacks.jsonl', ('wb', 'add', '新记录'), 'msg'),
        (box.data / 'promises.jsonl', ('promise', 'add', '新记录', '--global'), 'text'),
        (box.profile / 'corrections.jsonl', ('corr', 'add', '新记录', '--rule', '检查'), 'correction'),
    ]:
        dump(path, {field: '旧记录'})
        wm(*args)
        assert [r[field] for r in rows(path)] == ['旧记录', '新记录']
        broken = path.read_bytes() + b'{"bad":"\xff"}\n'
        path.write_bytes(broken)
        assert '第3行' in wm(*args, code=1)
        assert path.read_bytes() == broken
        assert not path.with_name(path.name + '.lock').exists()


def test_lock_and_interrupted_replace(box, monkeypatch):
    import _common as common
    path = box.data / 'ledger.jsonl'
    lock = box.data / 'ledger.jsonl.lock'
    with common.file_lock(path):
        with pytest.raises(TimeoutError):
            with common.file_lock(path, timeout=0):
                pytest.fail('不应重复取得锁')
        assert lock.exists()
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: common.append_jsonl_atomic(path, dict(id=n)), range(12)))
    assert sorted(ids(rows(path))) == list(range(12))
    before = path.read_bytes()
    monkeypatch.setattr(common.os, 'replace', Mock(side_effect=OSError('模拟写入中断')))
    with pytest.raises(OSError, match='中断'):
        common.append_jsonl_atomic(path, dict(id=13))
    assert path.read_bytes() == before and list(box.data.iterdir()) == [path]


def test_promise_changes_preserve_other_entries(box):
    wm('promise', 'add', '制图')
    wm('promise', 'add', '制图说明', '--global')
    assert '命中 2 条' in wm('promise', 'done', '制图', code=1)
    wm('promise', 'revise', '说明', '--date', FIRST)
    wm('promise', 'drop', '说明', '--date', NEXT)
    wm('promise', 'done', '制图', '--date', LAST)
    global_row, = rows(box.data / 'promises.jsonl')
    assert (global_row['status'], global_row['date'], global_row['closed_date']) == ('dropped', FIRST, NEXT)
    project_row, = rows(box.project / '.wordmirror/promises.jsonl')
    assert (project_row['status'], project_row['closed_date']) == ('closed', LAST)


@pytest.mark.parametrize('file', ['user_writebacks.jsonl', 'profile/insights.jsonl', 'promises.jsonl',
                                  'theme_links.jsonl', 'themes.json', 'project'])
def test_bad_ledger_blocks_history(box, file):
    add_wood()
    jsonl(box.data / 'user_writebacks.jsonl', [dict(id='old', topic='wood', msg='不得重现的旧事实')])
    path = box.project / '.wordmirror/promises.jsonl' if file == 'project' else box.data / file
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('ab') as stream:
        stream.write(b'{"supersedes":"old"\n{\n')
    for args in [('theme', 'view', 'wood'), ('theme', 'compare', 'wood'),
                 ('review', 'pack', '--theme', 'wood'), ('review', 'pack')]:
        output = wm(*args, '--json', code=1)
        assert str(path) in output and '账本不完整，无法保证排除旧事实，请先修复' in output
        assert ('坏行数：1' if file == 'themes.json' else '坏行数：2') in output
        assert '不得重现的旧事实' not in output


def test_vec_query_checks_live_writebacks(box, monkeypatch, capsys):
    import vecsearch as vec
    path = box.data / 'user_writebacks.jsonl'
    old = dict(id='a', msg='旧事实', topic='wood', date=FIRST)
    current = dict(old, id='b', msg='新事实', supersedes=['a'])
    jsonl(path, [old, current])
    docs = [dict(r, _src=path.name) for r in [old, dict(old, id='deleted'), current]]
    docs.append(dict(msg='原话', _src='corpus_dedup.jsonl'))
    col = Mock()
    col.count.return_value = len(docs)
    col.query.return_value = dict(ids=[[vec._row_id(r) for r in docs]], documents=[[r['msg'] for r in docs]],
                                  metadatas=[[vec._norm(r) for r in docs]], distances=[[0.1] * len(docs)])
    model = Mock()
    model.encode.return_value = [Mock()]
    monkeypatch.setattr(vec.wm, 'DATA', str(box.data))
    monkeypatch.setattr(vec, 'INDEX_DIR', str(box.data))
    monkeypatch.setattr(vec, '_open_collection', lambda: col)
    monkeypatch.setattr(vec, '_deps_ok', lambda: True)
    monkeypatch.setattr(vec, '_load_model', lambda: model)
    assert [r['msg'] for r in vec.query('事实', top=1)] == ['新事实']
    assert col.query.call_args.kwargs['n_results'] >= 3
    path.write_bytes(path.read_bytes() + b'{')
    assert [r['msg'] for r in vec.query('事实')] == ['原话']
    assert '已跳过全部写回结果' in capsys.readouterr().err


def test_sid_requires_unambiguous_tool(box):
    add_wood()
    jsonl(box.data / 'corpus_dedup.jsonl', [event('a', 'same', '甲'), event('b', 'same', '乙', agent='cursor'),
                                           event('c', 'only', '丙', agent='Codex')])
    args = ('theme', 'link', '--theme', 'wood', '--sid')
    out = wm(*args, 'same', code=1)
    assert all(word in out for word in ['--agent', 'codex', 'cursor'])
    wm(*args, 'same', '--agent', 'cursor')
    wm(*args, 'only')
    wm(*args, 'missing')
    assert ids(rows(box.data / 'theme_links.jsonl'), 'agent') == ['cursor', 'codex', '']
    check_messages(view(), ['b', 'c'], ['a'])


def test_review_includes_only_related_skips(shared):
    wm('theme', 'link', '--theme', 'wood', '--sid', 's1', '--note', '亲自确认')
    wm('theme', 'skip', '--sid', 's1', '--reason', '稍后再看')
    wm('theme', 'skip', '--msg', 'm2', '--reason', '有待核实')
    wm('theme', 'skip', '--sid', 'other', '--reason', '无关理由')
    wm('theme', 'exclude', '--theme', 'wood', '--msg', 'm3', '--reason', '不做上色')
    args = ('review', 'pack', '--theme', 'wood')
    assert ids(report(*args)['theme_links'], 'action') == ['link', 'skip', 'skip', 'exclude']
    text = wm(*args)
    assert all(s in text for s in ['归类', '暂不归类', '排除', '亲自确认', '稍后再看', '有待核实', '不做上色'])
    assert '无关理由' not in text


def test_archive_requires_explicit_reactivation(shared):
    wm('theme', 'archive', 'wood')
    add_wood()
    assert view()['theme']['status'] == 'archived'
    assert '已归档' in wm('theme', 'view', 'wood')
    args = ('theme', 'link', '--theme', 'wood', '--msg', 'm1')
    assert '已归档' in wm(*args, code=1)
    wm('theme', 'add', 'wood', '--name', '木工', '--reactivate')
    wm(*args)
    assert view()['theme']['status'] == 'active'


def test_ascii_boundaries_and_candidates_only(box):
    wm('theme', 'add', 'draw', '--name', '绘画', '--keywords', 'art')
    jsonl(box.data / 'corpus_dedup.jsonl', [event('a', 's', 'carton'), event('b', 't', '看 ART!')])
    jsonl(box.data / 'promises.jsonl', [dict(text=t, date=FIRST, status='closed') for t in ('carton', 'art2', 'art_1', 'Art')])
    result = view('draw')
    check_messages(result, [], ['b'])
    assert ids(result['closed_promises'], 'text') == ['Art']
    pack = report('review', 'pack', '--theme', 'draw')
    assert pack['has_new_records'] is False and pack['new_records'] == []
    assert ids(pack['new_candidates'], 'msg_id') == ['b']
    assert '仅有待确认线索，暂无已确认的新对话记录，请先向用户核实线下情况与归类' in pack['hint']


def test_view_range_applies_to_all_records(periods):
    wm('wb', 'add', '其他日期', '--topic', 'wood', '--date', LAST)
    result = view('wood', '--from', NEXT, '--to', NEXT)
    assert result['date_range'] == dict(earliest=NEXT, latest=NEXT, count=1)
    assert result['writebacks'] == [periods[1]] and not result['open_promises']
    assert ids(result['closed_promises']) == ['p2']
    early = view('wood', '--to', FIRST)
    assert not early['closed_promises'] and ids(early['open_promises']) == ['p1']
    assert view('wood', '--from', '2025-04-01')['date_range'] == dict(earliest='', latest='', count=0)


@pytest.mark.parametrize('option', ['topic', 'ref', 'agent', 'kind', 'reason', 'revisit', 'status', 'date', 'supersedes', 'other'])
def test_wb_options_never_become_content(box, option):
    flag = '--' + option
    for tail in [(), ('--topic', 'wood')]:
        assert flag in wm('wb', 'add', '正文', flag, *tail, code=1)
    assert not (box.data / 'user_writebacks.jsonl').exists()


def test_wb_all_and_multiple_supersedes(box):
    path = box.data / 'user_writebacks.jsonl'
    text = '木盒' * 45 + '正文结束'
    jsonl(path, [dict(id=str(i), msg=text if i == 0 else f'记录{i}') for i in range(23)])
    wm('wb', 'add', '替换', '--supersedes', '1', '--supersedes', '2')
    assert rows(path)[-1]['supersedes'] == ['1', '2']
    assert '正文结束' not in wm('wb', 'list')
    output = wm('wb', 'list', '--all')
    assert len(output.splitlines()) == 22 and text in output
    assert '不存在' in wm('wb', 'add', '不写入', '--supersedes', '3', '--supersedes', 'bad', code=1)
    assert len(rows(path)) == 24


def test_strict_ledger_details(ready):
    add_wood()
    wm('theme', 'skip', '--sid', 'test')
    themes, links, insights = ready.data / 'themes.json', ready.data / 'theme_links.jsonl', ready.profile / 'insights.jsonl'
    original = load(themes)
    skip, = rows(links)
    assert skip['themes'] == []
    legacy = dict(status='active', fact='旧发现')
    jsonl(insights, [legacy])
    assert '严格模式通过' in run('self_check', '--strict')
    for invalid, message in [([skip, skip], '归类记录编号重复'), ([dict(skip, action='other')], '归类记录格式不对')]:
        jsonl(links, invalid)
        assert message in run('self_check', '--strict', code=1)
    jsonl(links, [skip])
    themes.write_bytes(b'{')
    assert 'themes.json' in run('self_check', '--strict', code=1)
    for key in ['created_at', 'updated_at']:
        broken = original['themes'][0].copy()
        broken.pop(key)
        dump(themes, dict(original, themes=[broken]))
        assert '主题资料不完整' in run('self_check', '--strict', code=1)
    dump(themes, original)
    for invalid, message in [([dict(legacy, id='i')] * 2, '发现编号重复'), ([dict(legacy, status='wrong')], 'status'),
                             ([dict(legacy, fact='  ')], 'fact')]:
        jsonl(insights, invalid)
        assert message in run('self_check', '--strict', code=1)


def test_agent_dispatch_filter_and_shell_unwrap():
    import _common as common
    import extract_all
    blocked = [
        '[T3 Code: the agent in T3 thread "thread-abc" sent this message, not the user.]\n\n'
        'Act as the implementation sub-agent for this task.',
        'Delegated task node:delegated-task:cmd (测试委托) in child thread t [completed]:\n回报正文',
        '<t3_code_instructions>\n## T3 Code interaction mode: Default\n</t3_code_instructions>',
        'This session is being continued from a previous conversation that ran out of context.\nSummary:',
        '<subagent_notification>{"status": "done"}</subagent_notification>',
    ]
    allowed = [
        '帮我看看这个报错',
        '今天的星图要不要改成蓝色？',
        '我在文档里看到 Delegated task node: 但不确定什么意思',
        '<t3_code_instructions>rules</t3_code_instructions><user_request>真正用户说的话</user_request>',
        '这是很长的一段正常提问：' + '星图' * 80,
    ]
    for text in blocked:
        assert common.is_agent_dispatch(text) is True, text
    for text in allowed:
        assert common.is_agent_dispatch(text) is False, text
    assert extract_all.clean(allowed[3]) == '真正用户说的话'
    assert extract_all.clean(blocked[2]) is None
    assert extract_all.clean(blocked[0]) is None
    truncated = ('<USER_REQUEST>\n<t3_code_instructions>\n' + '规则' * 50 +
                 '\n<truncated 8902 bytes>\n真正的问题还在后面\n</user_request>'
                 '<runtime_info>内部说明</runtime_info></USER_REQUEST>')
    assert extract_all.clean(truncated) == '真正的问题还在后面'


def test_t3_hosted_provider_wildcards_extracted(box):
    import _common as common
    ant = (box.home / '.t3/userdata/providers/antigravity' / ('a' * 64) / 'antigravity-acp/brain/sess-t3-1'
           / '.system_generated/logs/transcript.jsonl')
    events = [
        dict(type='USER_INPUT', created_at='2025-03-01T10:00:00+08:00', content=(
            '<USER_REQUEST>\n<t3_code_instructions>\n## T3 Code rules\n</t3_code_instructions>\n'
            '<user_request>\n帮我检查下 T3 里的星图\n</user_request>\n</USER_REQUEST>\n'
            '<ADDITIONAL_METADATA>...</ADDITIONAL_METADATA>')),
        dict(type='USER_INPUT', created_at='2025-03-01T10:01:00+08:00',
             content='<USER_REQUEST>\nDelegated task node:abc [completed]: 子代理回报\n</USER_REQUEST>'),
        dict(type='USER_INPUT', created_at='2025-03-01T10:02:00+08:00', content=(
            '<USER_REQUEST>\n[T3 Code: the agent in T3 thread "x" sent this message, not the user.]\n'
            '自动派单内容\n</USER_REQUEST>')),
        dict(type='USER_INPUT', created_at='2025-03-02T09:00:00+08:00',
             content='<USER_REQUEST>\n普通问题：星图颜色怎么定？\n</USER_REQUEST>'),
    ]
    ant.parent.mkdir(parents=True)
    jsonl(ant, events)
    default_ant = (box.home / '.gemini/antigravity/brain/default-1/.system_generated/logs/transcript.jsonl')
    default_ant.parent.mkdir(parents=True)
    jsonl(default_ant, [dict(type='USER_INPUT', created_at='2025-03-03T09:00:00+08:00',
                             content='<USER_REQUEST>默认路径里的问题</USER_REQUEST>')])

    claude = box.home / '.t3/userdata/providers/claudeAgent' / ('b' * 64) / 'projects/projA/sessC.jsonl'
    claude.parent.mkdir(parents=True)
    jsonl(claude, [dict(type='user', timestamp='2025-03-04T10:00:00Z',
                        message=dict(content='T3 托管 Claude 提问'))])
    pi = box.home / '.t3/userdata/providers/pi' / ('c' * 64) / 'sessions/projD/sessP.jsonl'
    pi.parent.mkdir(parents=True)
    jsonl(pi, [dict(type='message', id='pm1', timestamp='2025-03-05T10:00:00Z',
                    message=dict(role='user', content=[dict(type='text', text='T3 托管 Pi 提问')]))])

    import zstandard
    codex = box.home / '.t3/userdata/providers/codex' / ('d' * 64) / 'sessions/2025/03/06/rollout-1.jsonl.zst'
    codex.parent.mkdir(parents=True)
    payload = ('{"type":"session_meta","payload":{"id":"t3-codex-sid","cwd":"sky"}}\n'
               '{"type":"event_msg","timestamp":"2025-03-06T10:00:00Z",'
               '"payload":{"type":"user_message","message":"T3 托管 Codex 提问"}}\n')
    with codex.open('wb') as raw, zstandard.ZstdCompressor().stream_writer(raw) as writer:
        writer.write(payload.encode('utf-8'))

    run('extract_all')
    extracted = rows(box.data / 'corpus_all.jsonl')
    by_agent = {(r['agent'], r['msg']) for r in extracted}
    assert ('antigravity', '帮我检查下 T3 里的星图') in by_agent
    assert ('antigravity', '普通问题：星图颜色怎么定？') in by_agent
    assert ('antigravity', '默认路径里的问题') in by_agent
    assert ('claude-code', 'T3 托管 Claude 提问') in by_agent
    assert ('pi', 'T3 托管 Pi 提问') in by_agent
    assert ('codex', 'T3 托管 Codex 提问') in by_agent
    ant_msgs = [r for r in extracted if r['agent'] == 'antigravity']
    assert all('Delegated task node:' not in r['msg'] and 'sent this message, not the user' not in r['msg']
               for r in ant_msgs)
    assert any(r['sid'] == 'sess-t3-1' and r['date'] == '2025-03-01' for r in ant_msgs)
    health = load(box.data / 'ingest_health.json')['user']
    assert health['antigravity']['files_scanned'] == 2

    # 同一文件被重复通配规则命中（默认路径与 T3 profile 指向同一文件）时只采一次
    import _registry
    dup_home = box.home
    monkey = _registry.AGENT_PATTERNS['antigravity']['patterns']
    extra = monkey + ('.t3/userdata/providers/*/*/antigravity-acp/brain/*/.system_generated/logs/transcript.jsonl',)
    _registry.AGENT_PATTERNS['antigravity']['patterns'] = extra
    try:
        files = _registry.source_files('antigravity', dup_home)
        assert len(files) == len({str(p.resolve()).lower() for p in files}) == 2
    finally:
        _registry.AGENT_PATTERNS['antigravity']['patterns'] = monkey


def test_zcode_filters_synthetic_and_reads_content_blocks(box):
    import sqlite3
    from contextlib import closing
    path = box.home / '.zcode/cli/db/db.sqlite'
    path.parent.mkdir(parents=True)
    ts = 1754000000 * 1000
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
            CREATE TABLE session (id text primary key, directory text);
            CREATE TABLE message (id text primary key, time_created integer, data text);
            CREATE TABLE part (id text primary key, message_id text, session_id text,
                               time_created integer, data text);
            INSERT INTO session VALUES ('s1', 'demo/proj');
        ''')
        db.executemany('INSERT INTO message VALUES (?, ?, ?)', [
            ('m1', ts, json.dumps(dict(role='user'), ensure_ascii=False)),
            ('m2', ts + 1, json.dumps(dict(role='user', synthetic=True, semantics=dict(
                origin='agent_runtime', kind='system_reminder')), ensure_ascii=False)),
            ('m3', ts + 2, json.dumps(dict(role='user', semantics=dict(
                origin='agent_runtime', kind='background_notification')), ensure_ascii=False)),
            ('m4', ts + 3, json.dumps(dict(role='user', metadata=dict(visibility='model-only')), ensure_ascii=False)),
            ('m5', ts + 4, json.dumps(dict(role='user', semantics=dict(
                origin='real_user', kind='user_prompt')), ensure_ascii=False)),
        ])
        db.executemany('INSERT INTO part VALUES (?, ?, ?, ?, ?)', [
            ('p1', 'm1', 's1', ts, json.dumps(dict(type='text', text='真实原话一'), ensure_ascii=False)),
            ('p2', 'm2', 's1', ts + 1, json.dumps(dict(type='text', synthetic=True,
                                                       text='# Environment update 系统注入'), ensure_ascii=False)),
            ('p3', 'm3', 's1', ts + 2, json.dumps(dict(type='text', text='后台任务通知'), ensure_ascii=False)),
            ('p4', 'm4', 's1', ts + 3, json.dumps(dict(type='text', text='模型内部提醒'), ensure_ascii=False)),
            ('p5', 'm5', 's1', ts + 4, json.dumps(dict(
                type='text', content=[dict(type='text', text='真实原话二')]), ensure_ascii=False)),
            ('p6', 'm5', 's1', ts + 5, json.dumps(dict(type='text', synthetic=True, text='合成片段'),
                                                 ensure_ascii=False)),
        ])
    import extract_all
    expected_day = extract_all.d2s(ts)
    run('extract_all')
    actual = [r for r in rows(box.data / 'corpus_all.jsonl') if r['agent'] == 'zcode']
    assert [r['msg'] for r in actual] == ['真实原话一', '真实原话二']
    assert all(r['date'] == expected_day and r['sid'] == 's1' and r['proj'] == 'demo/proj' for r in actual)


def test_zcode_freshness_ignores_file_touch_without_new_messages(box):
    from .test_v3_reliability import message
    import sqlite3
    from contextlib import closing
    path = box.home / '.zcode/cli/db/db.sqlite'
    path.parent.mkdir(parents=True)
    ts = 1740800000000  # 2025-03-01 本地日期附近
    import extract_all, datetime
    day = datetime.datetime(2025, 3, 1, 12, 0).timestamp()
    ts = int(day * 1000)
    day_str = extract_all.d2s(ts)
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript('''
            CREATE TABLE session (id text primary key, directory text);
            CREATE TABLE message (id text primary key, time_created integer, data text);
            CREATE TABLE part (id text primary key, message_id text, session_id text,
                               time_created integer, data text);
            INSERT INTO session VALUES ('s1', 'demo/proj');
        ''')
        db.execute('INSERT INTO message VALUES (?, ?, ?)',
                   ('m1', ts, json.dumps(dict(role='user'), ensure_ascii=False)))
        db.execute('INSERT INTO part VALUES (?, ?, ?, ?, ?)',
                   ('p1', 'm1', 's1', ts, json.dumps(dict(type='text', text='历史里的问题'), ensure_ascii=False)))
    jsonl(box.data / 'corpus_all.jsonl', [message('历史里的问题', date=day_str, agent='zcode', sid='s1')])
    output = run('extract_all')
    assert day_str in output or '新鲜度对账' in output
    assert 'zcode 存档更新到' not in output
    assert '最新原话停在' not in output


def test_merge_preserves_history_overrides_and_marks_health(box):
    from .test_v3_reliability import message, DAY, archive
    corpus = box.data / 'corpus_all.jsonl'
    old = [message(f'旧星图第{i}页', date=DAY, sid='old') for i in range(49)]
    old.append(dict(msg='新版星图第0页', date=DAY, agent='codex', sid='stars', proj='旧项目', msg_id='u_stale'))
    jsonl(corpus, old)
    archive(box, [(DAY, f'新版星图第{i}页', None) for i in range(5)])
    output = run('extract_all', '--merge')
    assert '已按 --merge 合并' in output
    merged = rows(corpus)
    assert len(merged) == 54
    assert all(r.get('msg_id') and r['msg_fp'].startswith('fp_') for r in merged)
    kept = [r for r in merged if r['msg'].startswith('旧星图')]
    assert len(kept) == 49 and all(r['msg_id'].startswith('u_') for r in kept)
    override = [r for r in merged if r['msg'] == '新版星图第0页']
    assert len(override) == 1 and override[0]['proj'] == 'sky' and override[0]['msg_id'] == 'u_stale'
    report = load(box.data / 'ingest_health.json')
    summary = report['user_summary']
    assert summary['merged'] is True and summary['forced'] is False
    check = report['user']['codex']
    assert check['previous_rows'] == 50 and check['rows'] == 5
    assert '旧库有记录但本次暴跌' in check['merge_hint']
    assert summary['merge_hints']['codex'] == check['merge_hint']
    before = corpus.read_bytes()
    run('extract_all', '--merge')
    assert corpus.read_bytes() == before
    archive(box, [(FIRST, '更早的观察记录', None), (DAY, '新版星图第0页', None)])
    run('extract_all', '--merge')
    updated = rows(corpus)
    assert len(updated) == 55 and updated[0]['msg'] == '更早的观察记录'
    assert [r['msg'] for r in updated if r['msg_id'] == 'u_stale'] == ['新版星图第0页']
    run('dedup')
    assert 'msg_id=u_stale ' + DAY + ' | 新版星图第0页' in wm('ctx', 'u_stale', '--around', '0')


def test_merge_zero_drop_hint_and_ai_merge(box):
    from .test_v3_reliability import message, DAY, archive, REPLY
    jsonl(box.data / 'corpus_all.jsonl', [message(f'清掉缓存的旧记录{i}', sid='gone', agent='pi') for i in range(5)])
    archive(box, [(DAY, '新的星图问题', None)])
    run('extract_all', '--merge')
    report = load(box.data / 'ingest_health.json')
    assert '旧库有记录但本次归零' in report['user']['pi']['merge_hint']
    assert report['user']['pi']['merge_kept'] == 5
    assert len(rows(box.data / 'corpus_all.jsonl')) == 6

    ai_path = box.data / 'ai_messages.jsonl'
    jsonl(ai_path, [message(f'旧版星图回复第{i}轮说明文字足够长', sid='gone') for i in range(3)])
    archive(box, [(DAY, '新提问内容', REPLY)])
    run('extract_ai', '--merge')
    actual = rows(ai_path)
    assert len(actual) == 4
    assert all(r.get('msg_id') for r in actual)
    assert all(r['msg_id'].startswith('a_') for r in actual if r['sid'] == 'gone')
    assert len([r for r in actual if r['sid'] == 'stars']) == 1
    ai_report = load(box.data / 'ingest_health.json')
    assert ai_report['ai_summary']['merged'] is True
    assert ai_report['ai']['codex']['previous_rows'] == 3


def test_theme_view_skips_agent_dispatch(box):
    add_wood()
    jsonl(box.data / 'corpus_dedup.jsonl', [
        event('u1', 's1', '今天做木盒吗'),
        event('d1', 's2', '[T3 Code: the agent in T3 thread "t" sent this message, not the user.]\n\n木工木盒自动回报'),
        event('d2', 's3', 'Delegated task node:x [completed]: 木盒'),
    ])
    result = view('wood')
    assert ids(result['candidate_msgs'], 'msg_id') == ['u1']
