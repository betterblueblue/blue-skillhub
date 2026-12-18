"""只用临时目录中的虚构记录核对记忆卡、信箱和报告证据。"""
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from .test_v3_reliability import DAY, archive, box, dump, jsonl, load, message, ready, rows, run, write
from .test_v5_desk import http_request, json_body, post_json, running_server


SECRET = 'SECRET_PRIVATE_TOKEN_999'
PUBLIC = '# 公开名片\n- 直接说结论\n- 举个例子\n- 分段写\n'


def get(srv, name):
    response = http_request(srv.port, 'GET', '/api/' + name)
    assert response.status == 200, response.text
    return json_body(response)


def post(srv, name, status=200, **fields):
    response = post_json(srv.port, '/api/' + name, fields, token=srv.token)
    assert response.status == status, response.text
    return json_body(response)


def test_public_reads_only_its_own_file(box, monkeypatch):
    import _memory as m
    home = box.data.parent
    assert m.load_public_card_isolated(home)['note'] and not box.data.exists()
    public = box.data / 'layers/public.md'
    write(public, PUBLIC)
    for name in ('layers/private.md', 'user_messages.jsonl', m.LETTERS, m.MEMORY, 'privacy/redact.txt',
                 'layers/redact_list.json', 'privacy/exclude.json'):
        write(box.data / name, SECRET)
    before = {p: p.read_bytes() for p in box.data.rglob('*') if p.is_file()}
    original = Path.open
    opened = []

    def guard(path, *args, **kwargs):
        if path.is_relative_to(box.data):
            opened.append(path)
            assert path == public
        return original(path, *args, **kwargs)

    with running_server(box) as srv:
        with monkeypatch.context() as patch:
            patch.setattr(Path, 'open', guard)
            view = m.load_public_card_isolated(home)
            assert len(view['cards']) == 3 and all(c['readonly'] and c['scene'] == 'public' for c in view['cards'])
            assert get(srv, 'memory?scene=public')['scenes']['public'] == view['cards']
            result = get(srv, 'memory/export?scene=public')
            assert result['filename'].endswith('.md') and result['markdown'].splitlines()[2:] == PUBLIC.splitlines()[1:]
            post(srv, 'memory', 403, action='edit', scene='public', text='替换', op_id='x')
            post(srv, 'memory', 403, action='dismiss', card_id=view['cards'][0]['card_id'], op_id='y')
            assert opened == [public] * 3
        failed = http_request(srv.port, 'GET', '/api/memory')
        assert failed.status == 500 and '脱敏清单' in failed.text
        assert SECRET not in json.dumps([result, failed.text, view])
    assert run('wm', 'memory', 'export', '--scene', 'public') == result['markdown']
    assert SECRET not in run('wm', 'memory', 'list', '--scene', 'public')
    assert before == {p: p.read_bytes() for p in box.data.rglob('*') if p.is_file()}


def test_public_patterns_and_link_guard(box):
    import _memory as m
    home = box.data.parent
    path = box.data / 'layers/public.md'
    sensitive = ['13900001234', 'test@example.invalid', '12345620000101123X', str(box.project / '星图')]
    write(path, '\n'.join('- ' + item for item in sensitive))
    output = m.export_memory_markdown(home, 'public')
    assert not any(item in output for item in sensitive) and output.count('[已脱敏]') == 4
    assert '✗ 公开名片隔离检查' in run('self_check', code=1)
    private = box.data / 'layers/private.md'
    write(private, SECRET)
    path.unlink()
    path.hardlink_to(private)
    with pytest.raises(ValueError):
        m.load_public_card_isolated(home)


@pytest.mark.parametrize('scene', ['general', 'coding', 'writing'])
def test_card_actions_and_privacy(box, scene):
    import _memory as m
    home = box.data.parent
    write(box.data / 'privacy/redact.txt', '星砂\n')
    dump(box.data / 'layers/redact_list.json', {'地名': ['虚构港']})
    with running_server(box) as srv:
        fields = dict(action='add', scene=scene, text='先说明星砂', op_id='save')
        assert post_json(srv.port, '/api/memory', fields).status == 403
        post(srv, 'memory', 400, action='add', scene=scene, text='缺编号')
        card = post(srv, 'memory', **fields)
        assert card == post(srv, 'memory', **fields) and '星砂' not in card['text']
        post(srv, 'memory', 400, **dict(fields, text='换一个'))
        key = card['card_id']
        post(srv, 'memory', 400, action='toggle', card_id=key, enabled='false', op_id='bad')
        post(srv, 'memory', action='edit', card_id=key, text='看星砂，再到虚构港。', op_id='edit')
        expected = f'# {m.SCENES[scene]}\n\n- 看[已脱敏]，再到[已脱敏]。\n'
        assert get(srv, 'memory/export?scene=' + scene)['markdown'] == expected
        for action, enabled, visible in [('toggle', False, False), ('toggle', True, True),
                                         ('dismiss', None, False), ('restore', None, True)]:
            extra = {} if enabled is None else dict(enabled=enabled)
            post(srv, 'memory', action=action, card_id=key, op_id=action + str(enabled), **extra)
            assert (m.export_memory_markdown(home, scene) == expected) is visible
        assert len(get(srv, 'memory')['scenes'][scene]) == 1
    assert len(load(box.data / m.MEMORY)['cards']) == 1
    assert run('wm', 'memory', 'export', '--scene', scene) == expected


def test_suggestions_read_only_and_cli(box):
    import _memory as m
    write(box.data / 'layers/private.md', '## 编程偏好\n- 先写测试\n')
    write(box.data / 'portrait.md', '- 说短句\n')
    jsonl(box.data / 'insights.jsonl', [dict(fact='少用比喻', scene='writing')])
    with running_server(box) as srv:
        scenes = get(srv, 'memory')['scenes']
    assert all(len(scenes[k]) == 1 and not scenes[k][0]['enabled'] for k in m.PRIVATE)
    assert not (box.data / m.MEMORY).exists()
    key = scenes['coding'][0]['card_id']
    run('wm', 'memory', 'toggle', key, '--enabled', 'true')
    run('wm', 'memory', 'edit', key, '--text', '先写一个测试')
    run('wm', 'memory', 'dismiss', key)
    assert '先写一个测试' not in run('wm', 'memory', 'export', '--scene', 'coding')
    run('wm', 'memory', 'dismiss', key, '--restore')
    assert '先写一个测试' in run('wm', 'memory', 'export', '--scene', 'coding')
    run('wm', 'memory', 'add', '--scene', 'writing', '--text', '开头简短')
    assert '开头简短' in run('wm', 'memory', 'list', '--scene', 'writing')


def test_export_stops_on_broken_rules_and_rechecks_sources(box):
    import _memory as m
    home = box.data.parent
    sources(box)
    path = box.data / 'layers/redact_list.json'
    m.apply_memory_action(home, dict(action='add', op_id='a', scene='general', text='**看星砂**\n去虚构港',
                                     sources=dict(tools=['star'], msg_ids=['u_old'])))
    write(path, '{')
    with pytest.raises(ValueError):
        m.export_memory_markdown(home, 'general')
    dump(path, {'地点': ['虚构港']})
    assert '- **看[已脱敏]**\n  去[已脱敏]' in m.export_memory_markdown(home, 'general')
    dump(box.data / 'privacy/exclude.json', {'agents': ['star']})
    assert m.export_memory_markdown(home, 'general') == '# 通用习惯\n\n'
    assert '来源已排除' in run('self_check', code=1)


def test_parallel_writes(box):
    import _memory as m
    home = box.data.parent
    with ThreadPoolExecutor(max_workers=4) as pool:
        cards = list(pool.map(lambda i: m.apply_memory_action(home, dict(action='add', op_id=str(i % 3),
                                                                        scene='coding', text='写测试')), range(9)))
        letters = list(pool.map(lambda _: m.save_letter(home, '星辰', DAY, '多看看星空', op_id='save'), range(4)))
    assert len({c['card_id'] for c in cards}) == len(load(box.data / m.MEMORY)['cards']) == 3
    assert letters == [letters[0]] * 4 and len(rows(box.data / m.LETTERS)) == 1
    assert not list(box.data.glob('*.lock'))


def test_letter_lifecycle(box):
    import _memory as m
    home = box.data.parent
    assert m.list_letters(home) == [] and not box.data.exists()
    with running_server(box) as srv:
        assert get(srv, 'letters')['letters'] == []
        fields = dict(action='save', title='星图', date=DAY, body='你总是先画图。', op_id='save')
        assert post_json(srv.port, '/api/letters', fields, token='bad').status == 403
        assert not (box.data / m.LETTERS).exists()
        letter = post(srv, 'letters', **fields)
        assert letter == post(srv, 'letters', **fields)
        post(srv, 'letters', 400, **dict(fields, title='改名'))
        key = letter['letter_id']
        post(srv, 'letters', action='remove', op_id='remove', letter_id=key)
        assert get(srv, 'letters')['letters'] == [] and get(srv, 'letters?include_archived=1')['letters'][0]['archived']
        post(srv, 'letters', action='restore', op_id='restore', letter_id=key)
        rebut = dict(letter_id=key, quote='总是先画图', note='也会先列表', op_id='reply')
        post(srv, 'letters', action='rebut', **rebut)
        assert len(m.add_letter_rebuttal(home, **rebut)['rebuttals']) == 1
        assert m.set_letter_archived(home, key, True, op_id='remove')['archived'] is False
        post(srv, 'letters', 400, action='rebut', **dict(rebut, note='不同意见'))
    row, = m.list_letters(home)
    assert row['rebuttals'][0]['note'] == '也会先列表'
    assert not (box.data / m.MEMORY).exists()


def test_letter_anchors_after_earlier_merge(box):
    import _common as common
    import _memory as m
    home = box.data.parent
    quote = '先画出北方的星座'
    archive(box, [(DAY, quote, None)])
    run('extract_all')
    original, = rows(box.data / 'corpus_all.jsonl')
    jsonl(box.data / 'corpus_all.jsonl', [original, dict(original, msg_id='u_copy')])
    common.save_msg_id_aliases(home, {'u_old': original['msg_id']})
    run('wm', 'letter', 'save', '--title', '观星', '--date', DAY, '--body', '总是先看北方。', '--anchor', quote + '|u_old')
    common.save_msg_id_aliases(home, {'u_old': 'u_copy'})
    archive(box, [('2025-12-29', '先准备星图', None), (DAY, quote, None)])
    run('extract_all', '--merge')
    run('dedup')
    letter, = m.list_letters(home)
    anchor, = letter['anchors']
    assert anchor['resolved'] and anchor['msg_id'] == 'u_old' and anchor['resolved_msg_id'] == original['msg_id']
    assert quote in run('wm', 'ctx', anchor['resolved_msg_id'])
    key = letter['letter_id']
    run('wm', 'letter', 'remove', key)
    assert key not in run('wm', 'letter', 'list') and key in run('wm', 'letter', 'list', '--all')
    run('wm', 'letter', 'restore', key)
    run('wm', 'letter', 'rebut', key, '--quote', '总是', '--note', '偶尔看南方')
    assert '偶尔看南方' in run('wm', 'letter', 'list')


def evidence():
    return dict(version=2, updated_at=DAY, sections={'sky': '看星星'},
                claims=[dict(claim_id='c', section='sky', text='常提问', msg_ids=['u_old'], tool='star', date=DAY)],
                ai_perspectives=dict(tool_profiles=[dict(tool='star', examples=[dict(msg_id='u_a')])],
                                     dialogues=[dict(speaker='star', text='新对谈：星砂', msg_ids=['u_a'],
                                                     safe_share_text='分享星砂 test@example.invalid')]))


def sources(box):
    jsonl(box.data / 'user_messages.jsonl', [message('怎么画星砂？', agent='star', msg_id='u_a'),
                                            message('换一种配色', agent='star', msg_id='u_b'),
                                            message('先画轮廓', agent='moon', msg_id='u_c'),
                                            message(SECRET, agent='sun', msg_id='u_d')])
    dump(box.data / 'msg_id_aliases.json', {'u_old': 'u_a'})
    dump(box.data / 'privacy/exclude.json', {'agents': ['sun']})
    write(box.data / 'privacy/redact.txt', '星砂')


def test_verify_evidence_and_strict_check(ready):
    import check_quotes
    import _memory as m
    home = ready.data.parent
    assert check_quotes.verify_report_evidence(home) == []
    sources(ready)
    report = evidence()
    m.save_report_evidence(home, report)
    assert check_quotes.verify_report_evidence(home) == [] and m.load_report_evidence(home) == report
    assert '严格模式通过' in run('self_check', '--strict')
    report['claims'][0]['msg_ids'] = ['u_fake']
    report['ai_perspectives']['tool_profiles'][0]['examples'][0]['msg_id'] = 'u_d'
    report['ai_perspectives']['dialogues'][0]['msg_ids'] = ['u_d']
    with pytest.raises(ValueError):
        m.save_report_evidence(home, report)
    dump(ready.data / m.REPORT, report)
    errors = check_quotes.verify_report_evidence(home)
    assert len(errors) == 3 and 'u_fake' in errors[0] and '来源已排除' in errors[1]
    for result in (run('check_quotes', '--strict', code=2), run('self_check', '--strict', code=1)):
        assert 'u_fake' in result and 'tool_profiles[0]' in result and 'dialogues[0]' in result and '来源已排除' in result


def test_perspectives_precedence_and_exclusion(box):
    import _memory as m
    sources(box)
    with running_server(box) as srv:
        view = get(srv, 'perspectives')
        assert not view['dialogues'] and view['note'] and view['comparison']
        profiles = {r['tool']: r for r in view['tool_profiles']}
        assert set(profiles) == {'star', 'moon'}
        assert profiles['star']['message_count'] == 2 and profiles['star']['session_count'] == 1
        dump(box.data / 'eyes_script.json', dict(group_chat=[dict(agent='moon', text='旧对谈：星砂')]))
        assert not get(srv, 'perspectives')['dialogues']
        dump(box.data / 'privacy/exclude.json', {})
        old, = get(srv, 'perspectives')['dialogues']
        assert old['safe_share_text'] == '旧对谈：[已脱敏]'
        dump(box.data / 'privacy/exclude.json', {'agents': ['sun']})
        report = evidence()
        report['ai_perspectives']['dialogues'].append(dict(speaker='moon', text=SECRET, msg_ids=['u_d'], safe_share_text=SECRET))
        dump(box.data / m.REPORT, report)
        view = get(srv, 'perspectives')
        assert view['source'] == m.REPORT and len(view['dialogues']) == 1
        assert view['dialogues'][0]['safe_share_text'] == '分享[已脱敏] [已脱敏]'
        assert all(word not in str(view) for word in ('旧对谈', SECRET, '星砂', '@'))
        dump(box.data / 'privacy/exclude.json', {'dirs': ['sky']})
        view = get(srv, 'perspectives')
        assert not view['dialogues'] and not view['tool_profiles'] and '分享' not in str(view)


def test_report_cards_and_private_sources(box):
    import _memory as m
    sources(box)
    dump(box.data / 'privacy/exclude.json', {})
    report = evidence()
    report['sections'] = dict(
        portrait='## 一句话素描\n你习惯先问清范围。\n## 基本情况\n- 曾在虚构港工作。\n## 你的脾气与红线\n- 隐私不进库\n'
                 '## 跟你合作最顺的方式\n- 先确认再动手。\n## 这版改了上一版什么（改错要认）\n曾经写错。',
        habits='## 怎么跟你说话\n1. **讨论架构别直接改代码**——「先画轮廓」（' + DAY + '）\n'
               '2. **说人话，禁黑话**\n## 跟你搭伙的节奏\n- 先给一个例子。')
    report['claims'][0].update(section='habits', text='讨论架构别直接改代码', msg_ids=['u_c'], tool='moon')
    dump(box.data / m.REPORT, report)
    jsonl(box.profile / 'corrections.jsonl', [dict(rule='写作按大纲，不添油加醋', date=DAY)])
    scenes = m.get_memory_view(box.data.parent)['scenes']
    assert all(scenes[k] for k in m.PRIVATE) and not scenes['public']
    assert all(t not in str(scenes) for t in ['虚构港', '曾经写错', '改错要认'])
    assert '隐私不进库' in str(scenes['coding']) and '按大纲' in str(scenes['writing'])
    assert '说人话' in str(scenes['writing']) and '先给一个例子' in str(scenes['general'])
    assert scenes['coding'][0]['sources'] == dict(tools=['moon'], msg_ids=['u_c'])
    home = box.data.parent
    key = scenes['coding'][0]['card_id']
    m.apply_memory_action(home, dict(action='toggle', op_id='keep', card_id=key, enabled=True))
    report['sections']['habits'] += '\n- 先写集成测试'
    dump(box.data / m.REPORT, report)
    fresh = m.get_memory_view(home, 'coding')['scenes']['coding']
    assert next(c for c in fresh if c['card_id'] == key)['enabled']
    new_key = next(c for c in fresh if c['text'] == '先写集成测试')['card_id']
    assert m.apply_memory_action(home, dict(action='dismiss', op_id='dismiss', card_id=new_key))['dismissed']
    dump(box.data / 'privacy/exclude.json', dict(agents=['moon']))
    assert all(not cards for cards in m.get_memory_view(box.data.parent)['scenes'].values())


def test_self_check_rejects_broken_records(box):
    import _memory as m
    import _chronicle as c
    home = box.data.parent
    sources(box)
    m.apply_memory_action(home, dict(action='add', scene='coding', text='先写测试', op_id='a',
                                     sources=dict(tools=['star'], msg_ids=['u_old'])))
    m.save_letter(home, '观星', DAY, '先画轮廓', [dict(quote='先画轮廓', msg_id='u_c')])
    c.apply_correction(home, dict(action='exclude_result', msg_id='u_a', op_id='hide'))
    assert '0 失败' in run('self_check')
    ledger = load(box.data / m.MEMORY)
    ledger['cards'][0]['enabled'] = 1
    dump(box.data / m.MEMORY, ledger)
    write(box.data / m.LETTERS, (box.data / m.LETTERS).read_text(encoding='utf-8') + '{')
    overrides = load(box.data / c.OVERRIDES)
    overrides['split_nodes'] = {'u_fake': {}}
    dump(box.data / c.OVERRIDES, overrides)
    dump(box.data / m.REPORT, dict(evidence(), version=1))
    output = run('self_check', code=1)
    for name in (m.MEMORY, m.LETTERS, m.REPORT, c.OVERRIDES):
        assert '✗ ' + name in output
    assert '第2行' in output and 'u_fake' in output
    with pytest.raises(ValueError):
        m.save_letter(home, '观星', DAY, '不覆盖损坏行')
    assert (box.data / m.LETTERS).read_text(encoding='utf-8').endswith('{')
