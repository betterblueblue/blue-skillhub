"""只用临时目录里的虚构原话和来信。"""
import pytest

from .test_v3_reliability import DAY, box, dump, jsonl, message, rows


FIRST = dict(quote='先画  两片叶子。', msg_id='u_old')
SECOND = dict(quote='再涂色\n最后晾干', msg_id='u_paint')
BODY = '第一段写道「先画  两片叶子。」\n\n第二段写道「再涂色\n最后晾干」，又提到「先画  两片叶子。」'


@pytest.fixture
def home(box):
    jsonl(box.data / 'user_messages.jsonl', [
        message('今天先画  两片叶子。', msg_id='u_leaf', agent='leaf'),
        message('再涂色\r\n最后晾干', msg_id='u_paint', agent='paint'),
        message('画一只蜗牛', msg_id='u_snail', agent='snail'),
        message('自动生成的图案', msg_id='u_reply', role='assistant'),
    ])
    jsonl(box.data / 'ai_messages.jsonl', [message('自动生成的图案', msg_id='a_reply')])
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_leaf'})
    dump(box.data / 'privacy/exclude.json', {'agents': ['snail']})
    return box.data.parent


def annual(body=BODY, anchors=None):
    return dict(title='纸上花园', date=DAY, body=body, kind='annual',
                anchors=[SECOND, FIRST, SECOND] if anchors is None else anchors)


def test_annual_quotes_covered_by_text_not_position(home):
    import _memory as m
    path = home / 'data' / m.LETTERS
    result = m.verify_letter(home, **annual())
    assert result['ok'] and result['errors'] == [] and result['kind'] == 'annual'
    assert result['quote_count'] == 3 and not path.exists()
    assert [a['resolved_msg_id'] for a in result['resolved_anchors']] == ['u_paint', 'u_leaf', 'u_paint']
    saved = m.save_letter(home, **annual(), op_id='annual')
    assert saved == m.save_letter(home, **annual(), op_id='annual')
    assert saved['anchors'] == result['resolved_anchors']
    record, = rows(path)
    assert record['kind'] == 'annual' and record['anchors'] == [SECOND, FIRST, SECOND]
    assert m.verify_saved_letters(home) == [dict(result, letter_id=saved['letter_id'])]
    assert m.verify_letter(home, **annual('「 先画  两片叶子。 」', [FIRST]))['ok']


@pytest.mark.parametrize('body, anchors, reason', [
    (BODY + '「编造原话」', [FIRST, SECOND], '第4处引文'),
    ('「先画  两片叶子。」', [FIRST, SECOND], '没有出现在正文'),
    ('「先画  三片叶子。」', [dict(FIRST, quote='先画  三片叶子。')], '不逐字匹配'),
    ('「先画两片叶子。」', [dict(FIRST, quote='先画两片叶子。')], '不逐字匹配'),
    ('「先画两片叶子。」', [FIRST], '第1处引文'),
    ('「先画  两片叶子！」', [dict(FIRST, quote='先画  两片叶子！')], '不逐字匹配'),
    ('「先画  两片叶子。」', [dict(FIRST, msg_id='u_paint')], '不逐字匹配'),
    ('「自动生成的图案」', [dict(quote='自动生成的图案', msg_id='u_reply')], '没有用户原话'),
    ('「自动生成的图案」', [dict(quote='自动生成的图案', msg_id='a_reply')], '找不到原话'),
    ('「画一只蜗牛」', [dict(quote='画一只蜗牛', msg_id='u_snail')], '来源已排除'),
    ('「先画  两片叶子。」', [], '第1处引文'),
    ('只有叙述', [], '至少需要一处'),
    (BODY + '「」', [FIRST, SECOND], '第4处引文'),
    (BODY + '「漏掉右引号', [FIRST, SECOND], '成对使用'),
    (BODY + '「外层「先画  两片叶子。」」', [FIRST, SECOND], '不能嵌套'),
])
def test_invalid_annual_never_saved(home, body, anchors, reason):
    import _memory as m
    fields = annual(body, anchors)
    result = m.verify_letter(home, **fields)
    assert not result['ok'] and reason in ' '.join(result['errors'])
    with pytest.raises(ValueError, match=reason):
        m.save_letter(home, **fields)
    assert not (home / 'data' / m.LETTERS).exists()


def test_collects_all_failures_and_rejects_bad_fields(home):
    import _memory as m
    fields = annual('「夹带的句子」', [dict(FIRST, quote='错字'), SECOND, dict(quote='缺编号'),
                                      dict(quote='画一只蜗牛', msg_id='u_snail')])
    result = m.verify_letter(home, **fields)
    assert not result['ok']
    for reason in ('第1处引文', '不逐字匹配', '第2条原话出处', '第3条原话出处', '来源已排除'):
        assert reason in ' '.join(result['errors'])
    bad = dict(title=' ', date='2026-02-29', body=None, anchors={}, kind='year')
    result = m.verify_letter(home, **bad)
    assert not result['ok'] and len(result['errors']) == 5
    for field, value in bad.items():
        with pytest.raises(ValueError):
            m.save_letter(home, **dict(annual(), **{field: value}))
    with pytest.raises(ValueError, match='来信类型'):
        m.apply_letter_action(home, dict(annual(), action='save', op_id='bad', kind=None))
    assert not (home / 'data' / m.LETTERS).exists()


def test_old_stage_operations_and_signatures(box):
    import _memory as m
    home = box.data.parent
    assert m.count_visible_letters(home) == 0 and m.verify_saved_letters(home) == []
    assert not box.data.exists()
    fields = dict(title='小花园', date=DAY, body='先画一片草地。', op_id='save')
    saved = m.save_letter(home, **fields)
    path = box.data / m.LETTERS
    old, = rows(path)
    old.pop('kind')
    old['ops']['save'] = m._signature(dict(fields, action='save', anchors=[]))
    jsonl(path, [old])
    before = path.read_bytes()
    assert m.list_letters(home) == [saved] and saved['kind'] == 'stage'
    assert m.save_letter(home, **fields, kind='stage') == saved
    assert path.read_bytes() == before
    key = saved['letter_id']
    for _ in range(2):
        updated = m.add_letter_rebuttal(home, key, '先画', '先选颜色', op_id='reply')
        assert len(updated['rebuttals']) == 1
    m.set_letter_archived(home, key, True, op_id='remove')
    assert m.count_visible_letters(home) == 0 and m.verify_saved_letters(home) == []
    m.set_letter_archived(home, key, False, op_id='restore')
    assert not m.set_letter_archived(home, key, True, op_id='remove')['archived']
    assert m.count_visible_letters(home) == 1 and m.verify_saved_letters(home)[0]['ok']
    jsonl(path, [dict(old, kind='bad')])
    with pytest.raises(ValueError, match='来信类型'):
        m.list_letters(home)


def test_saved_letters_checked_again_after_privacy_or_source_changes(home, monkeypatch):
    import _memory as m
    data = home / 'data'
    m.save_letter(home, **annual())
    stage = dict(title='旧信', date=DAY, body='只有概述', anchors=[dict(FIRST, quote='先画两片叶子。')])
    assert m.verify_letter(home, **stage)['ok']
    m.save_letter(home, **stage)
    m.save_letter(home, '未标出处', DAY, '「先画  两片叶子。」')
    m.save_letter(home, '空白纸', DAY, '还有一页。')
    assert m.count_visible_letters(home) == 4
    dump(data / 'privacy/exclude.json', {'agents': ['leaf']})
    assert m.count_visible_letters(home) == len(m.list_letters(home)) == 1
    assert [r['ok'] for r in m.verify_saved_letters(home)] == [False, False, False, True]
    dump(data / 'privacy/exclude.json', {})
    jsonl(data / 'user_messages.jsonl', [message('改成另一句话', msg_id='u_leaf')])
    results = m.verify_saved_letters(home)
    assert [r['ok'] for r in results] == [False, False, True, True]
    assert '引文与原话不匹配' in ' '.join(results[1]['errors'])
    monkeypatch.setattr(m, 'Sources', lambda *args: pytest.fail('没有排除规则时计数不应读取原话'))
    assert m.count_visible_letters(home) == 4
