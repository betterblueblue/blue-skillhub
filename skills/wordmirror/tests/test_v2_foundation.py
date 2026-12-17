"""用临时家目录里的虚构记录检查旧编号、成果识别和来源排除。"""
import json
import re

import pytest

from .test_v3_reliability import DAY, archive, box, dump, jsonl, message, rows, run, write


def test_no_false_results(box):
    import _desk
    samples = [
        '下列说法正确的是：已经上线。A.甲 B.乙',
        '多选题：下列关于项目的说法，正确的有：已发布、已内测。',
        '以下哪项符合题意：新版已上线。', 'Ａ．已上线 Ｂ．已发布 Ｃ．已成交 Ｄ．已交卷',
        '选B，因为已经发布了。', '我选 A，考试成绩出来了。',
        '难道昨天就已经上线了不成', '已经发布了吗。', '昨天已经上线了？',
        '如果上线了，记得通知我', '要是能跑通就已经上线了', '等到正式发布了再通知',
        '并非已经发布了', '还没有上线', '别人说已经上线了', '小伙伴的项目上线了',
        '据说已经发布了', '准备下周上线', '预计月底就能上线了', '希望明年上线了就有反馈',
        'print("已经上线了")', '记录：`项目已上线`', 'status = "已发布"',
        'INFO 版本已上线', '12:23:34 发布成功', '日志：已发布', '```\n已成交\n```',
    ]
    jsonl(box.data / 'corpus_dedup.jsonl', [message(text, msg_id=str(i)) for i, text in enumerate(samples)])
    view = _desk.build_desk_payload(box.data, 'all', today=DAY)
    assert view['meta']['message_count'] == len(samples)
    assert not view['shipped_objects'], view['shipped_objects']
    assert view['headline']['shipped_action_count'] == view['headline']['result_count'] == 0


def test_fingerprints_and_aliases(box):
    import _common as common
    home = box.data.parent
    fingerprint = common.make_msg_fingerprint('codex', 's', DAY, '一行\r\n  两行 ')
    assert re.fullmatch(r'fp_[0-9a-f]{16}', fingerprint)
    assert fingerprint == common.make_msg_fingerprint('codex', 's', DAY, '一行 两行')
    assert fingerprint != common.make_msg_fingerprint('codex', 'other', DAY, '一行 两行')
    assert common.load_msg_id_aliases(home) == {}
    write(common.msg_id_aliases_path(home), '{')
    assert common.load_msg_id_aliases(home) == {}
    common.save_msg_id_aliases(home, {'first': 'second', 'second': 'third', 'cycle': 'back', 'back': 'cycle'})
    assert common.resolve_msg_id(home, 'first') == 'third'
    assert common.resolve_msg_id(home, 'cycle') == 'cycle'
    assert common.resolve_msg_id(home, '0', aliases={str(i): str(i + 1) for i in range(30)}) == '16'


def check_context(box, target, current_id, text):
    import _desk
    context = _desk.fetch_context(box.data, msg_id=target, around=1)
    assert [(r['msg_id'], r['msg']) for r in context if r.get('highlight')] == [(current_id, text)]
    output = run('wm', 'ctx', target, '--around', '1')
    marked = [line for line in output.splitlines() if line.startswith('→')]
    assert len(marked) == 1 and f'msg_id={current_id} ' in marked[0] and marked[0].endswith(' | ' + text)
    return context


def test_two_earlier_merges_preserve_references(box):
    import _common as common
    home = box.data.parent
    corpus = box.data / 'corpus_all.jsonl'
    turns = [(DAY, '标出北边的星座', None), (DAY, '南边也加上标记', None)]
    archive(box, turns)
    run('extract_all')
    original = rows(corpus)
    assert rows(box.data / 'user_messages.jsonl') == original
    first = original[0]
    # 模拟旧库重复导入，以及指向即将被合并的副本的更早引用。
    jsonl(corpus, original + [dict(first, msg_id='u_copy')])
    common.save_msg_id_aliases(home, {'u_old': 'u_copy'})
    for day, earlier in [('2025-12-31', '先画星座底图'), ('2025-12-29', '先选一张星图')]:
        turns.insert(0, (day, earlier, None))
        archive(box, turns)
        run('extract_all', '--merge')
        run('dedup')
        merged = rows(box.data / 'corpus_dedup.jsonl')
        assert rows(box.data / 'user_messages.jsonl') == merged
        assert [(r['date'], r['msg']) for r in merged] == [(d, text) for d, text, _ in turns]
        assert len({r['msg_id'] for r in merged}) == len(turns)
        assert [r['msg_fp'] for r in merged[-2:]] == [r['msg_fp'] for r in original]
        for row in original:
            mid = row['msg_id']
            assert common.resolve_msg_id(home, mid) == mid
            context = check_context(box, mid, mid, row['msg'])
            if mid == first['msg_id']:
                assert context[0]['msg'] == '先画星座底图'
        aliases = common.load_msg_id_aliases(home)
        assert aliases['u_old'] == aliases['u_copy'] == first['msg_id']
        check_context(box, 'u_old', first['msg_id'], first['msg'])
        generated = common.make_msg_id('codex', 'user', DAY, 'stars', len(turns), original[-1]['msg'])
        assert common.resolve_msg_id(home, generated) == original[-1]['msg_id']


def test_partial_merge_preserves_order_and_reserves_aliases(box):
    import _common as common
    home = box.data.parent
    current = message('核对星座标记', msg_id='u_keep', seq=1)
    earlier = '先画星图'
    day = '2025-12-31'
    reserved = common.make_msg_id('codex', 'user', day, 'stars', 1, earlier)
    common.save_msg_id_aliases(home, {reserved: 'u_keep'})
    jsonl(box.data / 'user_messages.jsonl', [current])
    archive(box, [(day, earlier, None)])
    run('extract_all', '--merge')
    first, second = rows(box.data / 'user_messages.jsonl')
    assert first['msg_id'] not in (reserved, 'u_keep') and second['msg_id'] == 'u_keep'
    assert first['seq'] < second['seq']
    assert [r['msg'] for r in check_context(box, reserved, 'u_keep', current['msg'])] == [earlier, current['msg']]


def test_cross_tool_themes_and_rename(box):
    import _desk
    import _themes
    _themes.upsert_theme(box.data, 'map', '星图', keywords=['星图'])
    _themes.upsert_theme(box.data, 'colors', '配色', keywords=['配色'])
    _themes.upsert_theme(box.data, 'ui', '页面', keywords=['页面'])
    records = [message(text, agent=agent, msg_id=agent) for agent, text in [
        ('claude-code', '我把星图配色发布了'), ('cursor', '星图页面已经上线了'), ('codex', '星图已发布')]]
    jsonl(box.data / 'corpus_dedup.jsonl', records)
    before = _desk.build_desk_payload(box.data, 'all', today=DAY)
    item, = before['shipped_objects']
    assert item['theme_id'] == 'map' and item['related_themes'] == ['colors', 'ui']
    assert item['shipped_count'] == before['headline']['shipped_action_count'] == 3
    assert {r['agent'] for r in item['sources']} == {'claude-code', 'cursor', 'codex'}
    _themes.upsert_theme(box.data, 'map', '新版星图')
    after, = _desk.build_desk_payload(box.data, 'all', today=DAY)['shipped_objects']
    assert item['id'] == after['id'] and after['title'] == '新版星图'
    _themes.append_theme_link(box.data, 'link', 'msg', 'cursor', ['ui'])
    _themes.upsert_theme(box.data, 'ui', '新版星图')
    distinct = _desk.build_desk_payload(box.data, 'all', today=DAY)['shipped_objects']
    assert len({o['id'] for o in distinct}) == 2
    assert {o['theme_id']: o['related_themes'] for o in distinct} == {'map': ['colors'], 'ui': ['map']}


@pytest.mark.parametrize('filename', ['user_messages.jsonl', 'corpus_dedup.jsonl'])
def test_legacy_without_fingerprints(box, filename):
    import _common as common
    import _desk
    old = message('星图已经上线了', msg_id='u_legacy')
    jsonl(box.data / filename, [old])
    assert _desk.build_desk_payload(box.data, 'all', today=DAY)['headline']['result_count'] == 1
    check_context(box, 'u_legacy', 'u_legacy', old['msg'])
    fp = common.make_msg_fingerprint(old['agent'], old['sid'], DAY, old['msg'])
    check_context(box, fp, 'u_legacy', old['msg'])
    assert not common.msg_id_aliases_path(box.data.parent).exists() and rows(box.data / filename) == [old]


def test_merged_private_sessions_are_not_reachable(box):
    import _common as common
    import _desk
    secret = '藏起来的星图已经发布了'
    user = dict(message(secret, msg_id='u_hide', sid='hidden'), proj='work/private')
    other = message(secret, msg_id='u_tool', agent='cursor')
    jsonl(box.data / 'corpus_all.jsonl', [user, other, dict(user, msg_id='u_copy')])
    jsonl(box.data / 'ai_messages.jsonl', [dict(user, msg_id='a_hide', proj='', msg='保密回复')])
    dump(box.data / 'privacy/exclude.json', dict(agents=['cursor'], dirs=['private']))
    archive(box, [(DAY, '公开的星图已经上线了', None)])
    run('extract_all', '--merge')
    run('dedup')
    assert common.resolve_msg_id(box.data.parent, 'u_copy') == 'u_hide'
    assert len(_desk.search_corpus(box.data)) == 1
    assert secret not in json.dumps(_desk.build_desk_payload(box.data, 'all', today=DAY), ensure_ascii=False)
    for mid in ('u_copy', 'u_hide', 'a_hide', 'u_tool', common.message_fingerprint(user)):
        assert not _desk.fetch_context(box.data, msg_id=mid)
        output = run('wm', 'ctx', mid, code=1)
        assert secret not in output and '保密回复' not in output and '找不到' in output
    assert not _desk.fetch_context(box.data, sid='hidden')
    assert secret not in run('wm', 'ctx', 'stars', '--all')
