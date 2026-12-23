# -*- coding: utf-8 -*-
"""数据准度、对话保序、写信底料去噪泛化与网页助手记忆接入的回归测试。

全部使用 tmp_path 隔离的 HOME / WORD_MIRROR_HOME / 项目目录，不碰真实数据目录。
"""
import datetime as dt
import json
import os
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')


def read_jsonl(path):
    path = Path(path)
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def dump_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


@pytest.fixture
def box(tmp_path, monkeypatch):
    home, store, project = tmp_path / 'home', tmp_path / 'store', tmp_path / 'project'
    roaming = home / 'AppData' / 'Roaming'
    for folder in (home, store / 'data', project, roaming):
        folder.mkdir(parents=True)
    env = dict(os.environ)
    env.update({
        'HOME': str(home), 'USERPROFILE': str(home), 'WORD_MIRROR_HOME': str(store),
        'APPDATA': str(roaming), 'LOCALAPPDATA': str(home / 'AppData/Local'),
        'XDG_CONFIG_HOME': str(home / '.config'), 'PYTHONIOENCODING': 'utf-8',
        'PYTHONDONTWRITEBYTECODE': '1', 'GIT_CEILING_DIRECTORIES': str(tmp_path),
    })
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'BASH_ENV'):
        env.pop(name, None)
    for name in ('HOME', 'USERPROFILE', 'WORD_MIRROR_HOME', 'APPDATA', 'LOCALAPPDATA',
                 'XDG_CONFIG_HOME', 'PYTHONIOENCODING', 'PYTHONDONTWRITEBYTECODE'):
        monkeypatch.setenv(name, env[name])
    monkeypatch.syspath_prepend(str(SCRIPTS))
    monkeypatch.chdir(project)
    return SimpleNamespace(root=tmp_path, home=home, store=store, project=project,
                           data=store / 'data', env=env, monkeypatch=monkeypatch)


def run_script(script, args, box, *, code=0):
    result = subprocess.run([sys.executable, str(SCRIPTS / script), *map(str, args)],
                            cwd=box.project, env=box.env, capture_output=True, text=True,
                            encoding='utf-8', errors='replace', timeout=60)
    output = (result.stdout or '') + (result.stderr or '')
    assert result.returncode == code, (script, args, result.returncode, output)
    return output


def codex_events(turns, *, sid='sess', cwd='sky'):
    events = [dict(type='session_meta', payload=dict(id=sid, cwd=cwd))]
    for ts, kind, text in turns:
        events.append(dict(type='event_msg', timestamp=ts, payload=dict(type=kind, message=text)))
    return events


def write_codex(home, events, name='rollout-a.jsonl'):
    path = home / '.codex/sessions/2026/01/01' / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(event, ensure_ascii=False) + '\n' for event in events),
                    encoding='utf-8')
    return path


# ===== 1. 本地时区与跨年归属 =====

def test_common_local_timezone_conversion_and_cross_year(box):
    import _common as common
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(common, 'LOCAL_TZ', tz)
    # ISO 带 Z / 带偏移 / 无时区 / 秒 / 毫秒
    assert common.local_date('2025-12-31T16:30:00Z') == '2026-01-01'
    assert common.local_date('2025-12-31T10:30:00Z') == '2025-12-31'
    assert common.local_date('2026-01-01T00:30:00+08:00') == '2026-01-01'
    assert common.local_date('2025-03-01T23:30:00') == '2025-03-01'
    assert common.local_date('2025-12-31') == '2025-12-31'
    sec = int(dt.datetime(2025, 12, 31, 16, 30, tzinfo=dt.timezone.utc).timestamp())
    assert common.local_date(sec) == '2026-01-01'
    assert common.local_date(sec * 1000) == '2026-01-01'
    parsed = common.parse_local_time('2025-12-31T16:30:00Z', tz)
    assert parsed.hour == 0 and parsed.day == 1 and parsed.month == 1

    import extract_all
    assert extract_all.d2s('2025-12-31T16:30:00Z') == '2026-01-01'
    assert extract_all.d2s(sec) == '2026-01-01'
    assert extract_all.d2s(sec * 1000) == '2026-01-01'


def test_extract_cross_year_keeps_raw_ts_and_letter_pack_uses_local_date(box):
    import _common as common
    import extract_all
    import _letter_pack as lp
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(common, 'LOCAL_TZ', tz)
    box.monkeypatch.setattr(lp, 'LOCAL_TZ', tz)
    box.monkeypatch.setattr(lp, 'TODAY', dt.date(2026, 12, 31))
    write_codex(box.home, codex_events([
        ('2025-12-31T16:30:00Z', 'user_message', '跨年这一刻还在想明年的事'),
    ]))
    reader = extract_all.SessionReader('codex', box.home)
    user_rows = list(reader.rows())
    assert len(user_rows) == 1
    row = user_rows[0]
    assert row['date'] == '2026-01-01'
    assert row['ts'] == '2025-12-31T16:30:00Z'
    assert row['turn_seq'] is not None

    # 写信底料按精确 ts 的本地日期归属年份与深夜时段
    write_jsonl(box.data / 'user_messages.jsonl', [row])
    pack_2026 = lp.build_letter_pack(box.store, year=2026)
    assert pack_2026['coverage']['total_messages'] == 1
    assert pack_2026['coverage']['start'] == '2026-01-01'
    assert pack_2026['rhythm']['night']['late_night']['days'] == 1
    pack_2025 = lp.build_letter_pack(box.store, year=2025)
    assert pack_2025['coverage']['total_messages'] == 0

    # 旧库里日期还是按 UTC 截出来的 2025-12-31，但带同样的精确 ts；--merge 后日期校正，编号与引文不断链
    old_row = dict(row, date='2025-12-31', msg_id='u_old_cross', msg_fp=None)
    old_row.pop('turn_seq', None)
    old_row['msg_fp'] = common.message_fingerprint(old_row)
    write_jsonl(box.data / 'user_messages.jsonl', [old_row])
    write_jsonl(box.data / 'corpus_all.jsonl', [old_row])
    import _memory as memory
    saved = memory.save_letter(
        box.store, '跨年信', '2026-01-02', '你写下「跨年这一刻还在想明年的事」。',
        [dict(quote='跨年这一刻还在想明年的事', msg_id='u_old_cross')], kind='annual')
    output = run_script('extract_all.py', ['--merge'], box)
    assert '已按 --merge 合并' in output
    merged = read_jsonl(box.data / 'user_messages.jsonl')
    assert len(merged) == 1
    assert merged[0]['date'] == '2026-01-01'
    # 旧编号仍可解析到这一条，新口径算出的编号通过别名也指向同一条
    new_id = common.make_msg_id('codex', 'user', '2026-01-01', 'sess', merged[0]['seq'], merged[0]['msg'])
    primary = common.resolve_msg_id(box.store, 'u_old_cross')
    assert common.resolve_msg_id(box.store, new_id) == primary
    assert merged[0]['msg_id'] in (primary, common.resolve_msg_id(box.store, merged[0]['msg_id']))
    assert common.msg_id_aliases_path(box.store).exists()
    assert [r['ok'] for r in memory.verify_saved_letters(box.store)] == [True]
    stay = memory.list_letters(box.store)
    assert stay and stay[0]['anchors'][0]['resolved_msg_id'] == merged[0]['msg_id']


# ===== 2. 保序对话与短回复保真 =====

def test_turn_seq_short_ai_replies_and_context_order(box):
    import _common as common
    import extract_all
    import extract_ai
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(common, 'LOCAL_TZ', tz)
    events = codex_events([
        ('2025-06-01T12:00:00Z', 'user_message', '第一问，先把计划列出来'),
        ('2025-06-01T12:00:01Z', 'agent_message', '可以'),
        ('2025-06-01T12:00:02Z', 'user_message', '那第二步呢，继续往下说'),
        ('2025-06-01T12:00:03Z', 'agent_message', '好的，下一步怎么走'),
        ('2025-06-01T12:00:04Z', 'user_message', '最后把结论定下来吧'),
        ('2025-06-01T12:00:05Z', 'agent_message', '同意'),
    ])
    write_codex(box.home, events)
    out_user = box.data / 'user_messages.jsonl'
    out_ai = box.data / 'ai_messages.jsonl'
    assert extract_all.ingest(out_user, str(box.home), None, []) == 0
    assert extract_ai.ingest(out_ai, str(box.home), extract_ai.clean_ai, []) == 0
    users = read_jsonl(out_user)
    replies = read_jsonl(out_ai)
    assert [r['msg'] for r in users] == ['第一问，先把计划列出来', '那第二步呢，继续往下说', '最后把结论定下来吧']
    assert [r['msg'] for r in replies] == ['可以', '好的，下一步怎么走', '同意']
    assert all(r.get('turn_seq') is not None for r in users + replies)
    reply_turns = {r['msg']: r['turn_seq'] for r in replies}
    assert reply_turns['可以'] > users[0]['turn_seq'] and reply_turns['可以'] < users[1]['turn_seq']

    import _desk
    context = _desk.fetch_context(str(box.data), sid='sess', around=10)
    assert [r['msg'] for r in context] == [
        '第一问，先把计划列出来', '可以', '那第二步呢，继续往下说',
        '好的，下一步怎么走', '最后把结论定下来吧', '同意']
    assert all(not r.get('order_uncertain') for r in context)


def test_ctx_old_database_marks_uncertain_and_cli_reminds(box):
    import _desk
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='旧问题一', date='2025-03-01', agent='codex', sid='s1', proj='p', msg_id='u_1', seq=1, role='user'),
        dict(msg='旧问题二', date='2025-03-01', agent='codex', sid='s1', proj='p', msg_id='u_2', seq=2, role='user'),
    ])
    write_jsonl(box.data / 'ai_messages.jsonl', [
        dict(msg='旧回答一', date='2025-03-01', agent='codex', sid='s1', proj='p', msg_id='a_1', seq=1, role='assistant'),
        dict(msg='旧回答二', date='2025-03-01', agent='codex', sid='s1', proj='p', msg_id='a_2', seq=2, role='assistant'),
    ])
    rows = _desk.fetch_context(str(box.data), msg_id='u_1', around=5)
    assert [r['msg'] for r in rows] == ['旧问题一', '旧回答一', '旧问题二', '旧回答二']
    assert all(r.get('order_uncertain') is True for r in rows)
    output = run_script('wm.py', ['ctx', 'u_1', '--around', '2'], box)
    assert '旧记录缺少精确时间顺序，相邻问答对应关系仅供参考' in output

    # 旧库有精确 ts 但没有 turn_seq：按 ts 排序，不再误报不确定
    rows = [
        dict(msg='问题甲', date='2025-03-01', agent='codex', sid='s2', proj='p', msg_id='u_a', seq=1, role='user',
             ts='2025-03-01T09:00:00+08:00'),
        dict(msg='回答甲', date='2025-03-01', agent='codex', sid='s2', proj='p', msg_id='a_a', seq=1, role='assistant',
             ts='2025-03-01T09:00:05+08:00'),
        dict(msg='问题乙', date='2025-03-01', agent='codex', sid='s2', proj='p', msg_id='u_b', seq=2, role='user',
             ts='2025-03-01T09:01:00+08:00'),
    ]
    write_jsonl(box.data / 'user_messages.jsonl', [rows[0], rows[2]])
    write_jsonl(box.data / 'ai_messages.jsonl', [rows[1]])
    ordered = _desk.fetch_context(str(box.data), msg_id='u_b', around=5)
    assert [r['msg'] for r in ordered] == ['问题甲', '回答甲', '问题乙']
    assert all(not r.get('order_uncertain') for r in ordered)


# ===== 3. 写信底料去噪、全人群泛化与诚实口径 =====

def test_letter_pack_denoise_life_mix_english_and_steady_samples(box):
    import _letter_pack as lp
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(lp, 'LOCAL_TZ', tz)
    box.monkeypatch.setattr(lp, 'TODAY', dt.date(2025, 12, 31))
    assert not lp._LIFE_STRONG_RE.search('demo')
    assert lp._LIFE_STRONG_RE.search('今天有点 emo')

    mixed = '今天和妈妈吃饭时，想起代码和接口的事。'
    assert lp._life_score(mixed) >= 2
    assert lp._usable_text({'msg': '你是子代理，必须核对来源，严禁修改无关文件。'}) == ''
    assert lp._usable_text({'msg': '以下是我转发的聊天记录，明天上午开会。'}) == ''
    assert lp._usable_text({'msg': '这是我转发的消息，下午再说。'}) == ''

    rows = [
        dict(msg=mixed, date='2025-01-10', agent='codex', sid='s1', proj='p1', msg_id='u_mix',
             ts='2025-01-10T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='你是子代理，必须核对来源，严禁修改无关文件。', date='2025-01-11', agent='codex', sid='s1',
             proj='p1', msg_id='u_brief', ts='2025-01-11T10:00:00+08:00', date_confidence='exact', seq=2),
        dict(msg='以下是我转发的聊天记录，明天上午开会。', date='2025-01-12', agent='codex', sid='s1',
             proj='p1', msg_id='u_forward', ts='2025-01-12T10:00:00+08:00', date_confidence='exact', seq=3),
        dict(msg='今天陪妈妈去医院复查，回来的路上买了点水果。', date='2025-02-10', agent='claude-code', sid='s2',
             proj='p2', msg_id='u_life', ts='2025-02-10T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='I was wrong, thank you for correcting me.', date='2025-03-10', agent='chatgpt-export', sid='s3',
             proj='p3', msg_id='u_en1', ts='2025-03-10T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='My mom and I went for a walk in the park on the weekend.', date='2025-04-10',
             agent='chatgpt-export', sid='s4', proj='p4', msg_id='u_en2', ts='2025-04-10T10:00:00+08:00',
             date_confidence='exact', seq=1),
    ]
    write_jsonl(box.data / 'user_messages.jsonl', rows)
    pack = lp.build_letter_pack(box.store, year=2025)
    assert set(pack['moments']) == set(lp.MOMENTS_GROUPS)
    life_ids = {i['msg_id'] for i in pack['moments']['life_glimpses']}
    assert 'u_mix' in life_ids and 'u_life' in life_ids and 'u_en2' in life_ids
    honesty_ids = {i['msg_id'] for i in pack['moments']['honesty_and_joy']}
    assert 'u_en1' in honesty_ids
    dumped = json.dumps(pack, ensure_ascii=False)
    assert '子代理' not in dumped and '以下是我转发' not in dumped
    steady = pack['steady_samples']
    assert steady and all(i['quote'] in {r['msg'] for r in rows} for i in steady)
    assert len({i['date'][:7] for i in steady}) >= 2
    text = lp.format_letter_pack_text(pack)
    assert '跨月自然抽样' in text and 'u_en2' in text


def test_letter_pack_rational_user_never_empty_steady_samples(box):
    import _letter_pack as lp
    box.monkeypatch.setattr(lp, 'TODAY', dt.date(2025, 12, 31))
    rows = [
        dict(msg='把数据库接口参数改成新版本，再跑一遍单测。', date='2025-01-03', agent='codex', sid='s1',
             proj='p1', msg_id='u_1', ts='2025-01-03T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='这个函数的返回值需要加上边界检查。', date='2025-02-04', agent='claude-code', sid='s2',
             proj='p2', msg_id='u_2', ts='2025-02-04T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='部署脚本里的依赖版本统一调整一下。', date='2025-03-05', agent='cursor', sid='s3',
             proj='p3', msg_id='u_3', ts='2025-03-05T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='参考 implementation details 把 json parser 改稳。', date='2025-04-06', agent='codex', sid='s4',
             proj='p4', msg_id='u_4', ts='2025-04-06T10:00:00+08:00', date_confidence='exact', seq=1),
    ]
    write_jsonl(box.data / 'user_messages.jsonl', rows)
    pack = lp.build_letter_pack(box.store, year=2025)
    assert set(pack['moments']) == set(lp.MOMENTS_GROUPS)
    assert len(pack['steady_samples']) >= 3
    assert len({i['tool'] for i in pack['steady_samples']}) >= 2
    assert '跨月自然抽样' in lp.format_letter_pack_text(pack)


def test_letter_pack_top_sections_current_year_cutoff_and_estimated_dates(box):
    import _letter_pack as lp
    box.monkeypatch.setattr(lp, 'TODAY', dt.date(2026, 6, 15))
    rows = [
        dict(msg='年初把计划写完了。', date='2026-01-05', agent='codex', sid='s1', proj='p1', msg_id='u_1',
             ts='2026-01-05T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='这条日期来自文件修改时间。', date='2026-02-05', agent='catpaw', sid='s2', proj='p2', msg_id='u_2',
             ts=None, date_confidence='file_mtime', seq=1),
        dict(msg='十二月还没发生的话不该出现。', date='2026-12-05', agent='codex', sid='s1', proj='p1',
             msg_id='u_dec', ts='2026-12-05T10:00:00+08:00', date_confidence='exact', seq=2),
    ]
    write_jsonl(box.data / 'user_messages.jsonl', rows)
    write_jsonl(box.data / 'user_writebacks.jsonl', [
        dict(id='wb-old', date='2025-12-01', topic='sky', msg='旧说法'),
        dict(id='wb-new', date='2026-01-02', topic='sky', msg='新说法', supersedes='wb-old', kind='decision'),
    ])
    pack = lp.build_letter_pack(box.store, year=2026)
    assert pack['requested_range'] == {'mode': 'year', 'year': 2026, 'from': '2026-01-01', 'to': '2026-12-31'}
    assert pack['effective_range'] == {'mode': 'year', 'year': 2026, 'from': '2026-01-01', 'to': '2026-06-15'}
    assert pack['range'] == pack['requested_range']
    assert pack['coverage']['total_messages'] == 2
    assert all(month <= '2026-06' for month in pack['coverage']['missing_months'])
    assert pack['coverage']['missing_months'] == ['2026-03', '2026-04', '2026-05', '2026-06']
    assert pack['coverage']['estimated_date_count'] == 1
    labels = [i['date_label'] for group in pack['moments'].values() for i in group] + \
             [i['date_label'] for i in pack['steady_samples']]
    assert '约 2026-02-05' in labels
    text = lp.format_letter_pack_text(pack)
    assert text.index('数据覆盖与透明说明') < text.index('必须先看的历史更正与禁提清单') < text.index('【消息节奏】')
    guard_at = text.index('已被顶替的旧事实')
    assert guard_at < text.index('【消息节奏】')
    assert '不可用估算日期断言某天转折' in text and '约 2026-02-05' in text
    assert '【覆盖】' in text and '【防踩雷底账】' in text
    # 过去年份默认覆盖到 12-31，显式 as_of 仍优先
    past = lp.build_letter_pack(box.store, year=2025)
    assert past['effective_range']['to'] == '2025-12-31'
    explicit = lp.build_letter_pack(box.store, year=2026, as_of='2026-03-31')
    assert explicit['effective_range']['to'] == '2026-03-31'
    assert explicit['coverage']['missing_months'] == ['2026-03']


# ===== 4. 网页助手记忆导入：双通道与证据等级 =====

def make_chatgpt_export(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conv = {
        'id': 'cg-1', 'title': '年度计划对话', 'create_time': 1748779200,
        'mapping': {
            'root': {'id': 'root', 'parent': None, 'message': None},
            'u1': {'id': 'u1', 'parent': 'root',
                   'message': {'author': {'role': 'user'}, 'create_time': 1748779200,
                               'content': {'content_type': 'text', 'parts': ['帮我规划今年的学习计划']}}},
            'old': {'id': 'old', 'parent': 'root',
                    'message': {'author': {'role': 'user'}, 'create_time': 1748779210,
                                'content': {'content_type': 'text', 'parts': ['废弃分支里的话']}}},
            'a1': {'id': 'a1', 'parent': 'u1',
                   'message': {'author': {'role': 'assistant'}, 'create_time': 1748779215,
                               'content': {'content_type': 'text', 'parts': ['好的，收到']}}},
            'a2': {'id': 'a2', 'parent': 'a1',
                   'message': {'author': {'role': 'assistant'}, 'create_time': 1748779220,
                               'content': {'content_type': 'text', 'parts': ['下一步先列一个书单']}}},
        },
        'current_node': 'a2',
    }
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('conversations.json', json.dumps([conv], ensure_ascii=False))
        zf.writestr('user.json', json.dumps({'id': 'cg-1'}, ensure_ascii=False))


def test_export_import_main_branch_security_idempotent_and_verify(box):
    imports = box.store / 'imports'
    (imports / 'exports').mkdir(parents=True)
    (box.store / 'imports/web-notes').mkdir(parents=True)
    make_chatgpt_export(imports / 'exports/chatgpt-2025.zip')
    # Claude 官方导出也是 ZIP，并放在 imports 根目录验证“根目录也自动扫描”
    with zipfile.ZipFile(imports / 'claude-export.zip', 'w') as zf:
        zf.writestr('conversations.json', json.dumps([{
            'uuid': 'cl-1', 'name': 'Claude 夜聊', 'created_at': '2025-06-01T12:00:00Z',
            'chat_messages': [
                {'uuid': 'm1', 'sender': 'human', 'created_at': '2025-06-01T12:00:00Z',
                 'text': '在 Claude 里说过的真话'},
                {'uuid': 'm2', 'sender': 'assistant', 'created_at': '2025-06-01T12:00:05Z',
                 'text': '同意'},
            ],
        }], ensure_ascii=False))
    # 路径穿越压缩包：整包拒绝，不解压任何文件
    evil = imports / 'exports/evil-path.zip'
    with zipfile.ZipFile(evil, 'w') as zf:
        zf.writestr('../outside-pwn.txt', 'should never be written')
        zf.writestr('conversations.json', '[]')
    # 压缩炸弹：单成员 >10MB 且压缩比异常
    bomb = imports / 'exports/bomb.zip'
    with zipfile.ZipFile(bomb, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr('conversations.json', '0' * (11 * 1024 * 1024))
    # 本地 codex 会话（用于验证 --sources 白名单不越界）
    write_codex(box.home, codex_events([
        ('2025-06-01T12:00:00Z', 'user_message', '本地 codex 不应该被扫到'),
    ]), name='local.jsonl')

    # 白名单只扫导出，不扫本地 codex
    run_script('extract_all.py', ['--sources', 'ChatGPT,claude-export'], box)
    users = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert [(r['agent'], r['msg']) for r in users] == [
        ('chatgpt-export', '帮我规划今年的学习计划'), ('claude-export', '在 Claude 里说过的真话')]
    assert all('废弃分支' not in r['msg'] and '本地 codex' not in r['msg'] for r in users)
    assert all(r['date'] == '2025-06-01' and r.get('title') for r in users)
    assert all('turn_seq' in r for r in users)
    run_script('extract_ai.py', ['--sources', 'chatgpt-export,claude-export'], box)
    replies = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert [r['msg'] for r in replies if r['agent'] == 'chatgpt-export'] == ['好的，收到', '下一步先列一个书单']
    assert [r['msg'] for r in replies if r['agent'] == 'claude-export'] == ['同意']

    health = json.loads((box.store / 'data/ingest_health.json').read_text(encoding='utf-8'))
    user_health = health['user']
    assert user_health['chatgpt-export']['rows'] == 1
    assert user_health['chatgpt-export']['files_found'] >= 1
    assert user_health['chatgpt-export']['skipped_files'] == 2
    reasons = user_health['chatgpt-export']['skip_reasons']
    assert any('不安全路径' in reason for reason in reasons)
    assert any('异常压缩' in reason for reason in reasons)
    assert user_health['chatgpt-export']['first_date'] == '2025-06-01'
    assert user_health['chatgpt-export']['last_date'] == '2025-06-01'
    assert 'codex' not in user_health and 'claude-code' not in user_health
    assert not (box.root / 'outside-pwn.txt').exists() and not (imports / 'outside-pwn.txt').exists()

    # 重复导入幂等：再跑一遍，同一份导出和复制副本都不翻倍
    before = (box.store / 'data/user_messages.jsonl').read_bytes()
    run_script('extract_all.py', ['--sources', 'chatgpt-export,claude-export'], box)
    assert (box.store / 'data/user_messages.jsonl').read_bytes() == before
    import shutil
    shutil.copyfile(imports / 'exports/chatgpt-2025.zip', imports / 'exports/chatgpt-copy.zip')
    run_script('extract_all.py', ['--sources', 'chatgpt-export'], box)
    users2 = read_jsonl(box.store / 'data/user_messages.jsonl')
    # --sources 只更新选中的 ChatGPT 导出，未选中的 Claude 历史必须保留，且副本不翻倍。
    assert sorted((r['agent'], r['msg']) for r in users2) == [
        ('chatgpt-export', '帮我规划今年的学习计划'), ('claude-export', '在 Claude 里说过的真话')]
    # 再把两个导出都扫回来，供后面的隐私排除与引文核验使用
    run_script('extract_all.py', ['--sources', 'chatgpt-export,claude-export'], box)

    # 隐私排除对导出原话同样生效
    dump_json(box.store / 'data/privacy/exclude.json', {'agents': ['claude-export']})
    import _letter_pack as lp
    pack = lp.build_letter_pack(box.store, year=2025)
    assert pack['coverage']['total_messages'] == 1
    assert all('Claude 里说过' not in json.dumps(item, ensure_ascii=False)
               for group in pack['moments'].values() for item in group)
    dump_json(box.store / 'data/privacy/exclude.json', {'agents': []})

    # 导出原话可以作为年度信逐字引文核验
    import _memory as memory
    anchor = dict(quote='帮我规划今年的学习计划', msg_id=users[0]['msg_id'])
    result = memory.verify_letter(
        box.store, title='年度信', date='2025-12-31',
        body='你说「帮我规划今年的学习计划」，后来真的列了书单。', anchors=[anchor], kind='annual')
    assert result['ok'] and result['errors'] == []

    # 未知来源 / 空来源清晰报错并退出非零
    out = run_script('extract_all.py', ['--sources', 'codex,nope'], box, code=2)
    assert '未知来源' in out and 'nope' in out and '可选来源' in out
    out = run_script('extract_ai.py', ['--sources', ''], box, code=2)
    assert '不能为空' in out
    # web-notes 不写入原话
    note_dir = box.store / 'imports/web-notes'
    (note_dir / 'note.md').write_text(
        '---\nwordmirror_web_note: 1\nplatform: 豆包\nperiod: 2025-01-01 至 2025-12-31\n---\n'
        '## 生活关注主题\n- 补充文档里的生活线索\n', encoding='utf-8')
    before_web = (box.store / 'data/user_messages.jsonl').read_bytes()
    run_script('extract_all.py', ['--sources', 'web-notes'], box)
    assert (box.store / 'data/user_messages.jsonl').read_bytes() == before_web
    health2 = json.loads((box.store / 'data/ingest_health.json').read_text(encoding='utf-8'))
    assert health2['user']['web-notes']['status'] == 'skipped'


def test_web_notes_parser_pack_section_evidence_level_and_redaction(box):
    import _letter_pack as lp
    notes = box.store / 'imports/web-notes'
    notes.mkdir(parents=True)
    (notes / 'doubao.md').write_text(
        '---\nwordmirror_web_note: 1\nplatform: 豆包\nperiod: 2025-01-01 至 2025-12-31\n---\n'
        '# 覆盖说明\n- 只覆盖年初到年中的部分聊天\n'
        '## 生活关注主题\n- 周末爬山，养猫\n- 联系人 13800001234\n'
        '## 工作关注主题\n- 写年度总结\n'
        '## 带日期的具体事件\n- 2025-03-02：去公园看花\n'
        '## 我曾说过的短句印象\n- “慢慢来”（转述，非原话）\n'
        '## 反复纠结的问题\n- 要不要换工作\n', encoding='utf-8')
    dump_json(notes / 'kimi.json', {
        'wordmirror_web_note': 1, 'platform': 'Kimi', 'period': '2025 下半年',
        'coverage': '只记得一部分', 'life_themes': ['做饭', '看海'],
        'work_themes': ['整理文档'],
        'events': [{'date': '2025-09-01', 'text': '去海边看日落'}],
        'quotes': ['我先试试看'], 'recurring': ['换个城市生活'],
    })
    (notes / 'bad.md').write_text('## 生活关注主题\n- 缺少标头的文档\n', encoding='utf-8')
    # 原话文件里放一条真正的用户原话，确认补充文档绝不混进原话统计或片段候选
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='今天把方案定了，先做小样。', date='2025-03-01', agent='codex', sid='s1', proj='p1',
             msg_id='u_1', ts='2025-03-01T10:00:00+08:00', date_confidence='exact', seq=1),
    ])
    docs, skipped = lp.load_web_notes(box.store)
    assert len(docs) == 2 and len(skipped) == 1 and '标头' in skipped[0]['reason']

    pack = lp.build_letter_pack(box.store, year=2025)
    web = pack['web_supplements']
    assert web['count'] == 2
    assert web['evidence_level'] == lp.WEB_EVIDENCE_LEVEL
    assert '不可用「」当直采原话' in web['evidence_level']
    assert set(web['platforms']) == {'豆包', 'Kimi'}
    assert '周末爬山，养猫' in web['life_summary'] and '做饭' in web['life_summary']
    assert '13800001234' not in json.dumps(pack, ensure_ascii=False)
    assert '[已脱敏]' in json.dumps(pack, ensure_ascii=False)
    cov = pack['coverage']
    assert cov['web_notes_count'] == 2 and set(cov['web_platforms']) == {'豆包', 'Kimi'}
    assert '周末爬山，养猫' in cov['web_life_summary']
    assert cov['total_messages'] == 1
    dumped_moments = json.dumps(pack['moments'], ensure_ascii=False) + json.dumps(pack['steady_samples'], ensure_ascii=False)
    assert '周末爬山' not in dumped_moments and '去公园看花' not in dumped_moments
    text = lp.format_letter_pack_text(pack)
    assert '网页助手补充记述' in text
    assert '网页助手补充记述（供拼齐生活那一面，引用时须注明来源平台，不可用「」当直采原话）' in text
    assert '未采用文档' in text and 'bad.md' in text
    assert '网页助手补充记述' in text and '周末爬山，养猫' in text

    # 网页 AI 提示词：开箱即用、标头齐全、严禁编造；粘贴给第三方的正文绝不带本机绝对路径
    prompt = lp.web_prompt_text(box.store)
    assert 'wordmirror_web_note: 1' in prompt and 'platform:' in prompt and 'period:' in prompt
    assert '严禁编造' in prompt and '生活关注主题' in prompt
    assert str(box.store) not in prompt and 'imports/web-notes/' not in prompt
    out = run_script('wm.py', ['web-prompt'], box)
    assert 'wordmirror_web_note: 1' in out and 'web-notes' in out
    target = box.project / '提示词.md'
    run_script('wm.py', ['web-prompt', '--save', str(target)], box)
    assert target.is_file()
    saved_prompt = target.read_text(encoding='utf-8')
    assert 'wordmirror_web_note: 1' in saved_prompt and str(box.store) not in saved_prompt


def test_ingest_health_reported_at_top_of_letter_pack_text(box):
    import _letter_pack as lp
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='今天把方案定了，先做小样。', date='2025-03-01', agent='codex', sid='s1', proj='p1',
             msg_id='u_1', ts='2025-03-01T10:00:00+08:00', date_confidence='exact', seq=1)])
    dump_json(box.data / 'ingest_health.json', {
        'user': {'codex': {'status': 'ok', 'files_found': 3, 'files_scanned': 3, 'rows': 12,
                           'bad_lines': 0, 'skipped_files': 1,
                           'skip_reasons': {'缺少 zstandard 依赖': 1},
                           'first_date': '2025-01-02', 'last_date': '2025-11-30'}},
        'ai': {},
    })
    pack = lp.build_letter_pack(box.store, year=2025)
    ingest = pack['coverage']['ingest']
    assert ingest['user']['files_found'] == 3 and ingest['user']['rows_read'] == 12
    assert ingest['user']['skipped_files'] == 1
    assert ingest['user']['skip_reasons'] == {'缺少 zstandard 依赖': 1}
    src = ingest['user']['sources'][0]
    assert src['first_date'] == '2025-01-02' and src['last_date'] == '2025-11-30'
    text = lp.format_letter_pack_text(pack)
    top = text[:text.index('【消息节奏】')]
    assert '发现文件 3 个' in top and '成功读取 12 条' in top and '跳过文件 1 个' in top
    assert '缺少 zstandard 依赖' in top and '2025-01-02 至 2025-11-30' in top


# ===== 5. 动作误判修复与证据等级区分 =====

def test_desk_shipped_third_party_and_zhuanzhe_false_positive(box):
    import _desk
    assert not _desk._shipped('妈妈发布了新书')
    assert not _desk._shipped('同事完成了上线发布')
    assert _desk._shipped('周末把散步地图发布了，没想到有人下载')
    assert _desk._shipped('今天把木盒样品投递出去，收到了付费反馈')
    assert not _desk._shipped('别人说已经上线了')
    today = dt.date.today()
    d = (today - dt.timedelta(days=1)).isoformat()
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_1', date=d, agent='codex', sid='s1', proj='demo/a',
             msg='周末把散步地图发布了，没想到有人下载', role='user'),
        dict(msg_id='u_2', date=d, agent='codex', sid='s2', proj='demo/b',
             msg='妈妈发布了新书', role='user'),
    ])
    view = _desk.build_desk_payload(str(box.data), '30d', today=today.isoformat())
    assert view['headline']['shipped_count'] == 1
    objects = view['shipped_objects'] + view['unshipped_objects'] + view['overflow_objects']
    assert all(o.get('evidence_level') in ('confirmed', 'clue') for o in objects)
    assert all(o.get('evidence_label') in ('已确认成果', '正则待核实线索') for o in objects)
    assert view['result_evidence']['confirmed_count'] + view['result_evidence']['clue_count'] == len(objects)
    assert '已确认成果' in view['result_evidence']['note'] and '正则待核实线索' in view['result_evidence']['note']
    shipped = [o for o in objects if o['kind'] == 'shipped']
    assert shipped and all(o['evidence_label'] == '正则待核实线索' for o in shipped)
    assert view['headline']['clue_result_count'] == view['headline']['result_count']
    assert view['headline']['confirmed_result_count'] == 0


# ===== 6. 年度长信核验加固、锚点信息与严格自检 =====

def seed_annual_corpus(box):
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='我还没决定要不要学木工，先看看。', date='2024-12-20', agent='codex', sid='s1', proj='p1',
             msg_id='u_neg', ts='2024-12-20T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='今年把木工房收拾出来了。', date='2025-03-01', agent='codex', sid='s1', proj='p1',
             msg_id='u_ok', ts='2025-03-01T10:00:00+08:00', date_confidence='file_mtime', seq=2),
        dict(msg='明年想学做一把椅子。', date='2025-09-10', agent='claude-code', sid='s2', proj='p2',
             msg_id='u_chair', ts='2025-09-10T10:00:00+08:00', date_confidence='exact', seq=1),
    ])
    write_jsonl(box.data / 'ai_messages.jsonl', [
        dict(msg='可以', date='2025-09-10', agent='claude-code', sid='s2', proj='p2',
             msg_id='a_short', ts='2025-09-10T10:00:01+08:00', role='assistant', seq=1),
    ])


def test_letter_verify_negation_warning_double_quotes_and_range(box):
    import _memory as m
    seed_annual_corpus(box)
    body = '你去年说「决定要不要学木工」，后来真的把木工房收拾出来了。'
    result = m.verify_letter(
        box.store, title='木工', date='2025-12-31', body=body,
        anchors=[dict(quote='决定要不要学木工', msg_id='u_neg')], kind='annual')
    assert result['ok'] is True
    assert any('否定' in w and '断章取义' in w for w in result['warnings'])
    # 信正文把否定语境带上了就不提醒
    safe_body = '你当时还没定，只说「决定要不要学木工」，后来才说「今年把木工房收拾出来了」。'
    safe = m.verify_letter(
        box.store, title='木工', date='2025-12-31', body=safe_body,
        anchors=[dict(quote='决定要不要学木工', msg_id='u_neg'),
                 dict(quote='今年把木工房收拾出来了', msg_id='u_ok')], kind='annual')
    assert safe['ok'] is True and not any('否定' in w for w in safe['warnings'])

    # 中文双引号疑似直接引语（>=6 字）提醒；短词不提醒
    quoted = m.verify_letter(
        box.store, title='木工', date='2025-12-31',
        body='你曾写下“这一段是很长的双引号直接引语内容”，后来又说「今年把木工房收拾出来了」。',
        anchors=[dict(quote='今年把木工房收拾出来了', msg_id='u_ok')], kind='annual')
    assert quoted['ok'] is True
    assert any('双引号' in w and '请核查' in w for w in quoted['warnings'])
    short = m.verify_letter(
        box.store, title='木工', date='2025-12-31', body='你说“好的”，又说「今年把木工房收拾出来了」。',
        anchors=[dict(quote='今年把木工房收拾出来了', msg_id='u_ok')], kind='annual')
    assert not any('双引号' in w for w in short['warnings'])

    # 范围核验：2024 年的原话放进 2025 年度信要报问题
    out_of_range = m.verify_letter(
        box.store, title='木工', date='2025-12-31', body=body,
        anchors=[dict(quote='决定要不要学木工', msg_id='u_neg')], kind='annual', year='2025')
    assert out_of_range['ok'] is False
    assert any('超出指定范围' in e and '2024-12-20' in e for e in out_of_range['errors'])
    inside = m.verify_letter(
        box.store, title='木工', date='2025-12-31', body='你写下「今年把木工房收拾出来了」。',
        anchors=[dict(quote='今年把木工房收拾出来了', msg_id='u_ok')], kind='annual',
        date_from='2025-01-01', date_to='2025-12-31')
    assert inside['ok'] is True
    with pytest.raises(ValueError, match='不能同时'):
        m.verify_letter(box.store, title='x', date='2025-12-31', body=body,
                        anchors=[], kind='annual', year='2025', date_from='2025-01-01')
    with pytest.raises(ValueError, match='年份'):
        m.verify_letter(box.store, title='x', date='2025-12-31', body=body,
                        anchors=[], kind='annual', year='25')

    # 保存时范围也生效，锚点补齐 tool/date/date_confidence
    with pytest.raises(ValueError, match='超出指定范围'):
        m.save_letter(box.store, title='木工', date='2025-12-31',
                      body='你当时说「决定要不要学木工」。',
                      anchors=[dict(quote='决定要不要学木工', msg_id='u_neg')],
                      kind='annual', year='2025')
    saved = m.save_letter(box.store, title='木工', date='2025-12-31',
                          body='你写下「今年把木工房收拾出来了」，还说要「明年想学做一把椅子」。',
                          anchors=[dict(quote='今年把木工房收拾出来了', msg_id='u_ok'),
                                   dict(quote='明年想学做一把椅子', msg_id='u_chair')],
                          kind='annual', year='2025')
    metas = [(a['tool'], a['date'], a['date_confidence']) for a in saved['anchors']]
    assert metas == [('Codex', '2025-03-01', 'file_mtime'), ('Claude Code', '2025-09-10', 'exact')]
    listed = m.list_letters(box.store)[0]
    assert {a['tool'] for a in listed['anchors']} == {'Codex', 'Claude Code'}
    assert all({'tool', 'date', 'date_confidence'} <= set(a) for a in listed['anchors'])

    # CLI verify/save 透传 --year/--from/--to 与省略 --kind 的提示
    out = run_script('wm.py', [
        'letter', 'verify', '--title', '木工', '--date', '2025-12-31',
        '--body', '你当时说「决定要不要学木工」。',
        '--anchor', '决定要不要学木工|u_neg', '--year', '2025'], box, code=1)
    assert '超出指定范围' in out
    out = run_script('wm.py', [
        'letter', 'verify', '--title', '阶段小札', '--date', '2025-12-31',
        '--body', '今年把木工房收拾出来了。', '--anchor', '今年把木工房收拾出来了|u_ok'], box)
    assert '--kind annual' in out and '核验通过' in out
    out = run_script('wm.py', [
        'letter', 'verify', '--kind', 'annual', '--title', '木工', '--date', '2025-12-31',
        '--body', body, '--anchor', '决定要不要学木工|u_neg', '--year', '2025'], box, code=1)
    assert '超出指定范围' in out
    out = run_script('wm.py', [
        'letter', 'save', '--title', '阶段小札', '--date', '2025-12-31',
        '--body', '今年把木工房收拾出来了。', '--anchor', '今年把木工房收拾出来了|u_ok'], box)
    assert '--kind annual' in out and '已保存阶段来信' in out


def test_self_check_scope_letter_annual_requirement_and_offline_consistency(box):
    import _memory as m
    seed_annual_corpus(box)
    # 只有阶段信：默认警告提示不阻断；加 --require-annual 判失败
    stage = m.save_letter(box.store, '阶段小札', '2025-12-31', '今年把木工房收拾出来了。',
                          [dict(quote='今年把木工房收拾出来了', msg_id='u_ok')], kind='stage')
    out = run_script('self_check.py', ['--strict', '--scope', 'letter'], box)
    assert '年度长信' in out and '没有年度长信' in out
    out = run_script('self_check.py', ['--strict', '--scope', 'letter', '--require-annual'], box, code=1)
    assert '没有年度长信' in out and '✗' in out
    annual = m.save_letter(box.store, '年度长信', '2025-12-31',
                           '你写下「今年把木工房收拾出来了」。',
                           [dict(quote='今年把木工房收拾出来了', msg_id='u_ok')], kind='annual')
    out = run_script('self_check.py', ['--strict', '--scope', 'letter', '--require-annual'], box)
    assert '年度长信 1 封，阶段来信 1 封' in out and '严格模式通过' in out

    # 离线页存在但信件封数与信箱不一致 → 失败；补上一致后 → 通过
    page_dir = box.store / 'products/html'
    page_dir.mkdir(parents=True)
    page = page_dir / 'desk.html'

    def page_with(letters):
        data = {'periods': {}, 'chronicle': {}, 'memory': {}, 'perspectives': {}, 'letters': letters}
        return ('<!doctype html><html><head><meta http-equiv="Content-Security-Policy" '
                'content="default-src \'none\'; connect-src \'none\'"></head><body>'
                '<script>\nconst DESK_RUNTIME = {"mode":"static"};\n'
                f'const DESK_DATA = {json.dumps(data, ensure_ascii=False)};\n'
                '</script></body></html>')

    page.write_text(page_with([]), encoding='utf-8')
    out = run_script('self_check.py', ['--strict', '--scope', 'letter'], box, code=1)
    assert '离线页' in out and 'render.py all' in out and '2 封' in out
    page.write_text(page_with([
        {'title': annual['title'], 'date': annual['date'], 'body': annual['body'],
         'archived': False, 'anchors': [], 'rebuttals': []},
        {'title': stage['title'], 'date': stage['date'], 'body': stage['body'],
         'archived': False, 'anchors': [], 'rebuttals': []},
    ]), encoding='utf-8')
    out = run_script('self_check.py', ['--strict', '--scope', 'letter'], box)
    assert '✓ 行动复盘离线页' in out and '与信箱一致' in out


# ===== 7. 红队回归：采集来源保护、合并身份、别名链、边界与日期口径 =====

def write_export_zip(path, conversations):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, 'w') as zf:
        zf.writestr('conversations.json', json.dumps(conversations, ensure_ascii=False))
    return path


def make_chatgpt_conv(cid='conv-1', title='对话', user_text='用户原话', assistant_text='助手回复',
                      created=1748779200, message_ts=True):
    def node(parent, role, text, ts):
        message = {'author': {'role': role}, 'content': {'content_type': 'text', 'parts': [text]}}
        if ts is not None:
            message['create_time'] = ts
        return {'parent': parent, 'message': message}

    mapping = {
        'root': {'id': 'root', 'parent': None, 'message': None},
        'u1': node('root', 'user', user_text, created if message_ts else None),
    }
    last = 'u1'
    if assistant_text:
        mapping['a1'] = node('u1', 'assistant', assistant_text, created + 1 if message_ts else None)
        last = 'a1'
    return {'id': cid, 'title': title, 'create_time': created, 'mapping': mapping, 'current_node': last}


def make_claude_conv(cid='claude-1', title='Claude 对话', messages=None, created='2025-06-01T12:00:00Z'):
    return {'uuid': cid, 'name': title, 'created_at': created, 'chat_messages': messages or []}


def test_p0_sources_preserves_unselected_history_for_user_and_ai(box):
    make_chatgpt_export(box.store / 'imports/exports/chatgpt.zip')
    write_codex(box.home, codex_events([
        ('2025-06-01T12:00:00Z', 'user_message', '本地 codex 原话'),
        ('2025-06-01T12:00:01Z', 'agent_message', '本地 codex 回复'),
    ]), name='local.jsonl')
    # 先只采网页导出，再只采 codex；后一次不能清掉未选中的网页导出历史。
    run_script('extract_all.py', ['--sources', 'chatgpt-export'], box)
    run_script('extract_all.py', ['--sources', 'codex'], box)
    users = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert sorted((r['agent'], r['msg']) for r in users) == [
        ('chatgpt-export', '帮我规划今年的学习计划'), ('codex', '本地 codex 原话')]
    assert read_jsonl(box.store / 'data/corpus_all.jsonl') == users
    # 再只采网页导出，同样保留 codex。
    run_script('extract_all.py', ['--sources', 'chatgpt-export'], box)
    users2 = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert sorted((r['agent'], r['msg']) for r in users2) == [
        ('chatgpt-export', '帮我规划今年的学习计划'), ('codex', '本地 codex 原话')]

    run_script('extract_ai.py', ['--sources', 'chatgpt-export'], box)
    run_script('extract_ai.py', ['--sources', 'codex'], box)
    replies = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert {(r['agent'], r['msg']) for r in replies} == {
        ('chatgpt-export', '好的，收到'), ('chatgpt-export', '下一步先列一个书单'),
        ('codex', '本地 codex 回复')}
    run_script('extract_ai.py', ['--sources', 'chatgpt-export'], box)
    replies2 = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert ('codex', '本地 codex 回复') in {(r['agent'], r['msg']) for r in replies2}
    assert len([r for r in replies2 if r['agent'] == 'chatgpt-export']) == 2


def test_p0_sources_shrink_guard_only_compares_selected_sources(box):
    make_chatgpt_export(box.store / 'imports/exports/chatgpt.zip')
    old_unselected = [
        dict(agent='codex', date='2025-05-01', proj='sky', sid=f'old-{i}', msg=f'未选中来源旧记录{i}',
             msg_id=f'u_keep_{i}', seq=i, role='user') for i in range(50)]
    old_selected = [dict(agent='chatgpt-export', date='2025-05-01', proj='旧导出', sid='old-export',
                         msg='旧导出记录', msg_id='u_export_old', seq=1, role='user')]
    write_jsonl(box.store / 'data/user_messages.jsonl', old_unselected + old_selected)
    write_jsonl(box.store / 'data/corpus_all.jsonl', old_unselected + old_selected)
    # 总旧库 51 条，但选中来源旧库只有 1 条；按选中来源比较不应触发总条数骤降保护。
    run_script('extract_all.py', ['--sources', 'chatgpt-export'], box)
    result = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert len([r for r in result if r['agent'] == 'codex']) == 50
    assert [r['msg'] for r in result if r['agent'] == 'chatgpt-export'] == ['帮我规划今年的学习计划']

    # 选中来源自身从 20 多条骤降到 1 条时必须拦住并保留旧文件。
    old_selected_many = [dict(agent='chatgpt-export', date='2025-05-01', proj='旧导出', sid=f's{i}',
                              msg=f'旧导出记录{i}', msg_id=f'u_old_export_{i}', seq=i, role='user')
                         for i in range(25)]
    for name in ('user_messages.jsonl', 'corpus_all.jsonl'):
        write_jsonl(box.store / 'data' / name, old_selected_many)
    before = (box.store / 'data/user_messages.jsonl').read_bytes()
    out = run_script('extract_all.py', ['--sources', 'chatgpt-export'], box, code=2)
    assert '所选来源总条数' in out and '下降超过 30%' in out
    assert (box.store / 'data/user_messages.jsonl').read_bytes() == before


def test_p0_merge_keeps_same_day_different_times_and_cross_year_short_replies(box):
    import _common as common
    import extract_all
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(common, 'LOCAL_TZ', tz)
    write_codex(box.home, codex_events([
        ('2025-12-31T15:30:00Z', 'user_message', '继续往下'),
        ('2025-12-31T16:30:00Z', 'user_message', '继续往下'),
        ('2026-06-01T10:00:00+08:00', 'user_message', '可以'),
        ('2026-06-01T10:00:05+08:00', 'user_message', '可以'),
    ]), name='same-session.jsonl')
    out = box.data / 'corpus_all.jsonl'
    assert extract_all.ingest(out, str(box.home), None, []) == 0
    rows = read_jsonl(out)
    assert len(rows) == 4
    assert sorted((r['date'], r['msg']) for r in rows) == [
        ('2025-12-31', '继续往下'), ('2026-01-01', '继续往下'),
        ('2026-06-01', '可以'), ('2026-06-01', '可以')]
    assert len({r['msg_id'] for r in rows}) == 4
    # 再跑 --merge 也不能把同日不同时刻或跨年同文的短答合成一条。
    assert extract_all.ingest(out, str(box.home), None, ['--merge']) == 0
    merged = read_jsonl(out)
    assert len(merged) == 4
    assert [r['msg'] for r in merged].count('继续往下') == 2
    assert [r['msg'] for r in merged].count('可以') == 2
    assert len({r['msg_id'] for r in merged}) == 4

    # 唯一去重：精确记录保留多轮；旧库缺时间重复副本合并；缺时间记录只在唯一精确匹配时并入。
    aliases = {}
    kept = list(common.unique_messages(merged, aliases))
    assert len(kept) == 4
    legacy = [
        dict(msg='可以', date='2026-06-01', agent='codex', sid='legacy', msg_id='u_legacy_a'),
        dict(msg='可以', date='2026-06-01', agent='codex', sid='legacy', msg_id='u_legacy_b'),
    ]
    aliases = {}
    assert len(list(common.unique_messages(legacy, aliases))) == 1
    assert aliases == {'u_legacy_b': 'u_legacy_a'}
    precise = [
        dict(msg='可以', date='2026-06-01', agent='codex', sid='s', msg_id='u_p1',
             ts='2026-06-01T10:00:00+08:00', date_confidence='exact'),
        dict(msg='可以', date='2026-06-01', agent='codex', sid='s', msg_id='u_p2',
             ts='2026-06-01T10:00:05+08:00', date_confidence='exact'),
    ]
    aliases = {}
    assert len(list(common.unique_messages(precise, aliases))) == 2 and aliases == {}
    one_match = [dict(msg='可以', date='2026-06-01', agent='codex', sid='s', msg_id='u_old_no_ts')] + precise[:1]
    aliases = {}
    kept_one = list(common.unique_messages(one_match, aliases))
    assert len(kept_one) == 1 and kept_one[0]['msg_id'] == 'u_p1'
    assert aliases == {'u_old_no_ts': 'u_p1'}
    ambiguous = [dict(msg='可以', date='2026-06-01', agent='codex', sid='s', msg_id='u_old_no_ts')] + precise
    aliases = {}
    assert len(list(common.unique_messages(ambiguous, aliases))) == 3


def test_p1_normal_ingest_after_merge_keeps_and_compresses_alias_chains(box):
    import _common as common
    write_codex(box.home, codex_events([
        ('2025-12-31T16:30:00Z', 'user_message', '跨年这句话'),
    ]), name='alias.jsonl')
    old = dict(agent='codex', date='2025-12-31', proj='sky', sid='sess', msg='跨年这句话',
               msg_id='u_custom', seq=1, ts='2025-12-31T16:30:00Z', date_confidence='exact')
    for name in ('corpus_all.jsonl', 'user_messages.jsonl'):
        write_jsonl(box.store / 'data' / name, [old])
    dump_json(box.store / 'data/msg_id_aliases.json', {
        'u_ancestor': 'u_mid', 'u_mid': 'u_custom', 'u_dangle': 'u_missing'})
    run_script('extract_all.py', ['--merge'], box)
    rows = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert len(rows) == 1 and rows[0]['msg_id'] == 'u_custom' and rows[0]['date'] == '2026-01-01'
    aliases = json.loads((box.store / 'data/msg_id_aliases.json').read_text(encoding='utf-8'))
    assert 'u_dangle' not in aliases
    assert aliases.get('u_ancestor') == aliases.get('u_mid') == 'u_custom'
    assert all(value == 'u_custom' for value in aliases.values())
    computed = common.make_msg_id('codex', 'user', '2026-01-01', 'sess', 1, '跨年这句话')
    assert common.resolve_msg_id(box.store, computed) == 'u_custom'

    # 普通全量采集（非 --merge）同样维护历史编号和别名链，且会清掉悬空别名。
    aliases['u_bad_dangling'] = 'u_not_here'
    common.save_msg_id_aliases(box.store, aliases)
    run_script('extract_all.py', [], box)
    rows2 = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert len(rows2) == 1 and rows2[0]['msg_id'] == 'u_custom'
    aliases2 = json.loads((box.store / 'data/msg_id_aliases.json').read_text(encoding='utf-8'))
    valid_ids = {r['msg_id'] for r in rows2}
    assert 'u_bad_dangling' not in aliases2 and rows2[0]['msg_id'] not in aliases2
    assert all(target in valid_ids for target in aliases2.values())
    assert common.resolve_msg_id(box.store, 'u_ancestor') == 'u_custom'
    # 再跑 --sources 部分采集也一样保持有效。
    aliases2['u_another'] = 'u_custom'
    common.save_msg_id_aliases(box.store, aliases2)
    run_script('extract_all.py', ['--sources', 'codex'], box)
    aliases3 = json.loads((box.store / 'data/msg_id_aliases.json').read_text(encoding='utf-8'))
    assert common.resolve_msg_id(box.store, 'u_another') == 'u_custom'
    assert all(v in valid_ids for v in aliases3.values())


def test_p1_sources_freshness_and_import_root_never_scan_unselected_outside(box, capsys):
    # 数据根外的 ~/imports 不应被网页导出或 web-notes 读取。
    write_export_zip(box.home / 'imports/exports/outside.zip', [
        make_chatgpt_conv(cid='outside-1', user_text='数据根之外的越界原话', assistant_text='')])
    write_export_zip(box.store / 'imports/exports/inside.zip', [
        make_chatgpt_conv(cid='inside-1', user_text='数据根之内的原话', assistant_text='数据根之内的回复')])
    (box.home / 'imports/web-notes').mkdir(parents=True)
    (box.home / 'imports/web-notes/outside.md').write_text(
        '---\nwordmirror_web_note: 1\nplatform: 外\nperiod: 2026\n---\n## 生活关注主题\n- 越界补充\n',
        encoding='utf-8')
    (box.store / 'imports/web-notes').mkdir(parents=True)
    (box.store / 'imports/web-notes/inside.txt').write_text(
        '---\nwordmirror_web_note: 1\nplatform: 内\nperiod: 2026\n---\n## 生活关注主题\n- 数据根内补充\n',
        encoding='utf-8')

    import _registry
    import _letter_pack as lp
    assert [Path(p).name for p in _registry.source_files('chatgpt-export', box.home)] == ['inside.zip']
    docs, _ = lp.load_web_notes(box.store)
    assert [d['file'] for d in docs] == ['inside.txt']
    docs_home, _ = lp.load_web_notes(box.home)
    assert [d['file'] for d in docs_home] == ['inside.txt']

    detect_out = run_script('detect_agents.py', [], box)
    assert 'outside.zip' not in detect_out
    assert '✓ chatgpt-export' in detect_out and '1 个文件' in detect_out

    run_script('extract_all.py', ['--sources', 'chatgpt-export'], box)
    users = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert [r['msg'] for r in users] == ['数据根之内的原话']

    # 新鲜度检查在 --sources 下只探测白名单来源，不能调用全量 detect_all_agents。
    import extract_all
    box.monkeypatch.setattr(extract_all, 'OUT', str(box.store / 'data/corpus_all.jsonl'))
    box.monkeypatch.setattr(extract_all, 'H', str(box.home))

    def _forbid_all(*args, **kwargs):
        raise AssertionError('--sources 新鲜度检查不应跑全量 detect_all_agents')

    box.monkeypatch.setattr(_registry, 'detect_all_agents', _forbid_all)
    extract_all.freshness_check()
    output = capsys.readouterr().out
    assert '新鲜度对账' in output and '不完整' not in output


def test_p1_web_notes_privacy_range_headers_txt_and_structured_skipped(box):
    import _letter_pack as lp
    notes = box.store / 'imports/web-notes'
    notes.mkdir(parents=True)
    (notes / 'good.md').write_text(
        '---\nwordmirror_web_note: 1\nplatform:\nperiod: 2025-01-01 至 2026-12-31\n---\n'
        '# 覆盖说明\n- 只覆盖部分对话\n'
        '## 生活关注主题\n- 和星砂去散步\n'
        '## 带日期的具体事件\n- 2026-03-02：今年去公园看花\n'
        '- 2027-01-05：未来事件不该进 2026 年包\n'
        '- 只记得发生过一件事但没写日期\n', encoding='utf-8')
    (notes / 'note.txt').write_text(
        '---\nwordmirror_web_note: 1\nplatform: 豆包\nperiod: 2026-01-01 至 2026-12-31\n---\n'
        '## 带日期的具体事件\n- 2026-01-02：新年第一天去爬山\n- 2025-12-31：去年的最后一天\n',
        encoding='utf-8')
    (notes / 'bad.md').write_text('## 生活关注主题\n- 缺少标头\n', encoding='utf-8')
    (box.data / 'privacy').mkdir(parents=True, exist_ok=True)
    (box.data / 'privacy/redact.txt').write_text('星砂\n', encoding='utf-8')

    docs, skipped = lp.load_web_notes(box.store)
    by_file = {d['file']: d for d in docs}
    assert set(by_file) == {'good.md', 'note.txt'}
    # 空 platform: 严格不跨行，不能把下一行 period: 吃进去。
    assert by_file['good.md']['platform'] == ''
    assert by_file['good.md']['period'] == '2025-01-01 至 2026-12-31'
    assert skipped and skipped[0]['file'] == 'bad.md' and '标头' in skipped[0]['reason']

    pack = lp.build_letter_pack(box.store, year=2026, as_of='2026-12-31')
    web = pack['web_supplements']
    assert web['count'] == 2
    dumped = json.dumps(pack, ensure_ascii=False)
    assert '星砂' not in dumped and '[已脱敏]' in dumped
    assert '今年去公园看花' in dumped and '新年第一天去爬山' in dumped
    # effective_range 之外的事件必须剔除，无法确定年份的条目单独标明。
    assert '未来事件不该进 2026 年包' not in dumped
    assert '去年的最后一天' not in dumped
    assert web['undated_count'] == 1
    assert web['undated_events'][0]['text'] == '只记得发生过一件事但没写日期'
    assert '无法确定年份' in web['undated_events'][0]['date_label']
    good_doc = next(d for d in web['documents'] if d['file'] == 'good.md')
    undated_event = [e for e in good_doc['events'] if e['date_confidence'] == 'unknown']
    assert len(undated_event) == 1 and '无法确定年份' in undated_event[0]['date_label']
    assert all(e['date'] in ('', '2026-03-02') for e in good_doc['events'])
    assert isinstance(web['skipped'], list) and isinstance(web['skipped'][0], dict)
    assert set(web['skipped'][0]) >= {'file', 'reason'}
    text = lp.format_letter_pack_text(pack)
    assert '未采用文档：bad.md' in text and '日期未注明（无法确定年份）' in text

    # 来源排除清单：整类 web-notes 或整个导入目录被排除时，不读也不输出内容。
    dump_json(box.data / 'privacy/exclude.json', {'agents': ['web-notes']})
    assert lp.load_web_notes(box.store) == ([], [])
    excluded = lp.build_letter_pack(box.store, year=2026, as_of='2026-12-31')
    assert excluded['web_supplements']['count'] == 0
    assert '今年去公园看花' not in json.dumps(excluded, ensure_ascii=False)
    dump_json(box.data / 'privacy/exclude.json', {'dirs': ['imports/web-notes']})
    assert lp.load_web_notes(box.store) == ([], [])
    assert lp.build_letter_pack(box.store, year=2026, as_of='2026-12-31')['web_supplements']['count'] == 0
    dump_json(box.data / 'privacy/exclude.json', {})


def test_p1_letter_verify_cleans_warnings_errors_and_resolved_quotes(box):
    import _memory as memory
    (box.data / 'privacy').mkdir(parents=True, exist_ok=True)
    (box.data / 'privacy/redact.txt').write_text('星砂\n', encoding='utf-8')
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='我还没决定要不要学星砂，先看看。', date='2025-03-01', agent='codex', sid='s1',
             proj='p1', msg_id='u_red', ts='2025-03-01T10:00:00+08:00', date_confidence='exact', seq=1),
    ])
    body = '你当时说「要不要学星砂」，后来改主意了。'
    anchor = dict(quote='要不要学星砂', msg_id='u_red')
    result = memory.verify_letter(box.store, title='信', date='2025-12-31', body=body,
                                  anchors=[anchor], kind='annual')
    assert result['ok'] is True
    assert any('否定' in w or '断章取义' in w for w in result['warnings'])
    dumped = json.dumps(result, ensure_ascii=False)
    assert '星砂' not in dumped and '[已脱敏]' in dumped
    assert '星砂' not in result['resolved_anchors'][0]['quote']
    # 保存后再复验，警告与展示引文同样脱敏。
    saved = memory.save_letter(box.store, '信', '2025-12-31', body, [anchor], kind='annual')
    verified = memory.verify_saved_letters(box.store)
    assert verified[0]['ok'] is True
    assert '星砂' not in json.dumps(verified, ensure_ascii=False)
    assert '星砂' not in json.dumps(memory.list_letters(box.store), ensure_ascii=False)
    # CLI 文本与 --json 输出都不能泄漏脱敏词。
    out = run_script('wm.py', [
        'letter', 'verify', '--kind', 'annual', '--title', '信', '--date', '2025-12-31',
        '--body', body, '--anchor', '要不要学星砂|u_red'], box)
    assert '星砂' not in out and '[已脱敏]' in out
    out_json = run_script('wm.py', [
        'letter', 'verify', '--kind', 'annual', '--title', '信', '--date', '2025-12-31',
        '--body', body, '--anchor', '要不要学星砂|u_red', '--json'], box)
    parsed = json.loads(out_json)
    assert parsed['ok'] is True and '星砂' not in out_json and '[已脱敏]' in out_json
    assert saved['letter_id'] == verified[0]['letter_id']


def test_p1_unified_effective_local_date_and_sortable_timestamp(box):
    import _common as common
    import _chronicle as chronicle
    import _desk
    import _memory as memory
    import _letter_pack as lp
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(common, 'LOCAL_TZ', tz)
    box.monkeypatch.setattr(lp, 'LOCAL_TZ', tz)

    cross = dict(ts='2025-12-31T16:30:00Z', date='2025-12-31', date_confidence='exact')
    assert common.effective_local_date(cross) == '2026-01-01'
    early = dict(ts='2026-01-01T10:00:00+08:00', date='2026-01-01', date_confidence='exact')
    late = dict(ts='2026-01-01T03:00:00Z', date='2026-01-01', date_confidence='exact')
    # 字符串排序会把 10:00+08:00 排在 03:00Z 前面，统一 UTC epoch 后顺序才正确。
    assert common.sortable_timestamp(early) < common.sortable_timestamp(late)
    assert chronicle.order(early) < chronicle.order(late)
    ordered, _mode, uncertain = _desk.order_session_rows([
        dict(late, msg='较晚', msg_id='u_late', seq=2, role='user'),
        dict(early, msg='较早', msg_id='u_early', seq=1, role='user'),
    ])
    assert [r['msg_id'] for r in ordered] == ['u_early', 'u_late'] and not uncertain

    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='跨年夜还在整理这一年的清单。', date='2025-12-31', ts='2025-12-31T16:30:00Z',
             agent='codex', sid='s1', proj='p1', msg_id='u_cross_night', date_confidence='exact', seq=1),
        dict(msg='元旦早上把新年计划写清楚。', date='2026-01-01', ts='2026-01-01T09:00:00+08:00',
             agent='codex', sid='s1', proj='p1', msg_id='u_new_day', date_confidence='exact', seq=2),
    ])
    pack = lp.build_letter_pack(box.store, year=2026, as_of='2026-12-31')
    assert pack['coverage']['total_messages'] == 2
    assert pack['coverage']['start'] == '2026-01-01'
    assert pack['rhythm']['night']['late_night']['messages'] == 1

    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='早上陪妈妈去医院复查，回来的路上买了点水果。', date='2026-01-01',
             ts='2026-01-01T10:00:00+08:00', agent='codex', sid='s1', proj='p1',
             msg_id='u_morning', date_confidence='exact', seq=1),
        dict(msg='下午和朋友去爬山，拍了很多照片，心情很好。', date='2026-01-01',
             ts='2026-01-01T03:00:00Z', agent='codex', sid='s1', proj='p1',
             msg_id='u_afternoon', date_confidence='exact', seq=2),
    ])
    pack2 = lp.build_letter_pack(box.store, year=2026, as_of='2026-12-31')
    items = pack2['moments']['life_glimpses'] + pack2['steady_samples']
    afternoon = next(item for item in items if item['msg_id'] == 'u_afternoon')
    assert any(ctx['side'] == 'before' and ctx['msg_id'] == 'u_morning' for ctx in afternoon['context'])

    # verify_letter 范围检查与 list_letters 锚点日期都用本地日期。
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='跨年夜还在整理这一年的清单。', date='2025-12-31', ts='2025-12-31T16:30:00Z',
             agent='codex', sid='s1', proj='p1', msg_id='u_cross_night', date_confidence='exact', seq=1),
    ])
    body = '你写下「跨年夜还在整理这一年的清单。」。'
    anchor = dict(quote='跨年夜还在整理这一年的清单。', msg_id='u_cross_night')
    wrong_year = memory.verify_letter(box.store, title='信', date='2026-01-01', body=body,
                                      anchors=[anchor], kind='annual', year='2025')
    assert wrong_year['ok'] is False and any('2026-01-01' in e and '超出指定范围' in e
                                             for e in wrong_year['errors'])
    right_year = memory.verify_letter(box.store, title='信', date='2026-01-01', body=body,
                                      anchors=[anchor], kind='annual', year='2026')
    assert right_year['ok'] is True
    saved = memory.save_letter(box.store, '信', '2026-01-01', body, [anchor], kind='annual', year='2026')
    listed = memory.list_letters(box.store)[0]
    assert listed['anchors'][0]['date'] == '2026-01-01'
    assert saved['scope'] == {'year': 2026}


def test_p1_cross_file_order_uses_timestamps_and_marks_uncertain(box):
    import _common as common
    import _desk
    import extract_all
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(common, 'LOCAL_TZ', tz)
    # 文件名顺序 aa、zz 与真实时间相反，且时间字符串带不同时区偏移。
    write_codex(box.home, codex_events([
        ('2025-06-01T03:00:00Z', 'user_message', '较晚的那句'),
    ]), name='aa.jsonl')
    write_codex(box.home, codex_events([
        ('2025-06-01T10:00:00+08:00', 'user_message', '较早的那句'),
    ]), name='zz.jsonl')
    reader = extract_all.SessionReader('codex', box.home)
    rows = list(reader.rows())
    assert len(rows) == 2 and len({r['source_file'] for r in rows}) == 2
    # turn_seq 只表示单文件内顺序，不能按文件枚举顺序加百万级偏移。
    assert all(r['turn_seq'] < 10_000_000 for r in rows)
    for row in rows:
        row['seq'] = 1
        row['role'] = 'user'
    ordered, mode, uncertain = _desk.order_session_rows(rows)
    assert [r['msg'] for r in ordered] == ['较早的那句', '较晚的那句']
    assert mode == 'ts' and not uncertain

    write_jsonl(box.data / 'user_messages.jsonl', rows)
    context = _desk.fetch_context(str(box.data), sid='sess', around=10)
    assert [r['msg'] for r in context] == ['较早的那句', '较晚的那句']
    assert all(not r.get('order_uncertain') for r in context)

    # 跨文件同一时刻无法确定先后，必须标记 order_uncertain 并在 wm.py ctx 提示。
    same_time = []
    for i, row in enumerate(rows):
        item = dict(row, msg_id=f'u_same_{i}', ts='2025-06-01T02:00:00Z', date='2025-06-01')
        same_time.append(item)
    write_jsonl(box.data / 'user_messages.jsonl', same_time)
    uncertain_rows = _desk.fetch_context(str(box.data), sid='sess', around=10)
    assert all(r.get('order_uncertain') is True for r in uncertain_rows)
    out = run_script('wm.py', ['ctx', 'sess', '--around', '10'], box)
    assert '无法唯一确定先后' in out
    # 跨文件缺时间同样不确定。
    missing_time = [dict(row, ts=None, msg_id=f'u_missing_{i}') for i, row in enumerate(rows)]
    write_jsonl(box.data / 'user_messages.jsonl', missing_time)
    missing_rows = _desk.fetch_context(str(box.data), sid='sess', around=10)
    assert all(r.get('order_uncertain') is True for r in missing_rows)


def test_p1_ai_reply_filtering_thinking_and_codex_duplicate_events(box):
    import extract_ai
    events = [
        dict(type='session_meta', payload=dict(id='sess', cwd='sky')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:00Z',
             payload=dict(type='user_message', message='第一问')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:01Z',
             payload=dict(type='agent_message', message='可以')),
        dict(type='response_item', timestamp='2025-06-01T12:00:01Z',
             payload=dict(type='message', role='assistant',
                          content=[dict(type='output_text', text='可以')])),
        dict(type='event_msg', timestamp='2025-06-01T12:00:02Z',
             payload=dict(type='user_message', message='第二问')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:03Z',
             payload=dict(type='agent_message', message='可以')),
        dict(type='response_item', timestamp='2025-06-01T12:00:03Z',
             payload=dict(type='message', role='assistant',
                          content=[dict(type='output_text', text='可以')])),
        dict(type='event_msg', timestamp='2025-06-01T12:00:04Z',
             payload=dict(type='agent_message', message='...')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:05Z',
             payload=dict(type='agent_message', message='——')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:06Z',
             payload=dict(type='agent_message', message='<tool_call>{"arguments":{}}</tool_call>')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:07Z',
             payload=dict(type='agent_message', message='{"arguments":{}}')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:08Z',
             payload=dict(type='agent_message', message='好的，下一步怎么走')),
    ]
    write_codex(box.home, events, name='ai.jsonl')
    run_script('extract_ai.py', ['--sources', 'codex'], box)
    replies = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert [r['msg'] for r in replies] == ['可以', '可以', '好的，下一步怎么走']
    assert all('tool_call' not in r['msg'] and 'arguments' not in r['msg'] for r in replies)

    # Claude 官方导出：content 中的 thinking 内部推理不能被拼进回复正文。
    write_export_zip(box.store / 'imports/exports/claude-thinking.zip', [
        make_claude_conv(cid='cl-think', title='Claude 思考', messages=[
            dict(uuid='m1', sender='human', created_at='2025-06-01T12:00:00Z',
                 text='在 Claude 里问一句'),
            dict(uuid='m2', sender='assistant', created_at='2025-06-01T12:00:05Z',
                 content=[dict(type='thinking', thinking='这是绝不能输出的内部推理'),
                          dict(type='text', text='这是真正面向用户的回复')]),
        ])])
    run_script('extract_ai.py', ['--sources', 'claude-export'], box)
    all_replies = read_jsonl(box.store / 'data/ai_messages.jsonl')
    claude_replies = [r['msg'] for r in all_replies if r['agent'] == 'claude-export']
    assert claude_replies == ['这是真正面向用户的回复']
    assert '内部推理' not in json.dumps(all_replies, ensure_ascii=False)
    # 直接调用清洗函数也拦住纯工具参数/标点残片，保留人话短答。
    assert extract_ai.clean_ai('...') is None
    assert extract_ai.clean_ai('<function_calls>{"name":"x","arguments":{}}</function_calls>') is None
    assert extract_ai.clean_ai('{"arguments":{}}') is None
    assert extract_ai.clean_ai('下一步怎么走') == '下一步怎么走'


def test_p1_export_chatgpt_missing_current_node_guard_mixed_time_and_file_errors(box, monkeypatch):
    import extract_all
    mapping = {
        'root': {'id': 'root', 'parent': None, 'message': None},
        'u1': {'id': 'u1', 'parent': 'root', 'message': {
            'author': {'role': 'user'}, 'create_time': 1748779200,
            'content': {'content_type': 'text', 'parts': ['唯一主线里的用户话']}}},
        'a1': {'id': 'a1', 'parent': 'u1', 'message': {
            'author': {'role': 'assistant'}, 'create_time': '2025-06-01T12:00:05Z',
            'content': {'content_type': 'text', 'parts': ['唯一主线里的回复']}}},
    }
    branch_mapping = {
        'root': {'id': 'root', 'parent': None, 'message': None},
        'u1': {'id': 'u1', 'parent': 'root', 'message': {
            'author': {'role': 'user'}, 'create_time': 1748779200,
            'content': {'content_type': 'text', 'parts': ['主线分支问题']}}},
        'a1': {'id': 'a1', 'parent': 'u1', 'message': {
            'author': {'role': 'assistant'}, 'create_time': 1748779205,
            'content': {'content_type': 'text', 'parts': ['主线分支回复']}}},
        'old': {'id': 'old', 'parent': 'root', 'message': {
            'author': {'role': 'user'}, 'create_time': 1748779210,
            'content': {'content_type': 'text', 'parts': ['废弃分支的话']}}},
    }
    exports = box.store / 'imports/exports'
    write_export_zip(exports / 'unique.zip', [dict(
        id='unique-1', title='唯一主线', create_time='2025-06-01T12:00:00Z',
        mapping=mapping)])  # 故意缺 current_node，且 create_time 混用 int/str
    write_export_zip(exports / 'branch.zip', [dict(
        id='branch-1', title='并列分支', create_time=1748779200,
        mapping=branch_mapping)])  # 缺 current_node 且有两条叶子分支 → 跳过该会话
    write_export_zip(exports / 'crash.zip', [make_chatgpt_conv(cid='crash-1', user_text='不该被采到')])
    (exports / 'broken.json').write_text('{"not_export": true}', encoding='utf-8')

    original = extract_all._export_conversations

    def flaky(path, platform, skips=None):
        if Path(path).name == 'crash.zip':
            raise RuntimeError('模拟单文件解析意外异常')
        return original(path, platform, skips=skips)

    monkeypatch.setattr(extract_all, '_export_conversations', flaky)
    reader = extract_all.SessionReader('chatgpt-export', box.home)
    rows = list(reader.rows())
    assert [r['msg'] for r in rows] == ['唯一主线里的用户话']
    assert '废弃分支的话' not in [r['msg'] for r in rows]
    assert reader.health['skipped_files'] >= 1
    assert any('格式损坏或无法读取' in k for k in reader.health['skip_reasons'])
    assert reader.health['skipped_conversations'] == 1
    assert any('current_node' in k and '并列分支' in k for k in reader.health['skip_reasons'])

    # CLI 端到端也验证：坏文件只记体检，不影响同目录正常文件；AI 侧同样拿到唯一主线回复。
    run_script('extract_all.py', ['--sources', 'chatgpt-export'], box)
    health = json.loads((box.store / 'data/ingest_health.json').read_text(encoding='utf-8'))
    check = health['user']['chatgpt-export']
    assert check['skipped_conversations'] >= 1 and check['skipped_files'] >= 1
    run_script('extract_ai.py', ['--sources', 'chatgpt-export'], box)
    replies = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert any(r['msg'] == '唯一主线里的回复' for r in replies)


def test_p1_export_missing_message_time_is_inferred_and_not_night_or_exact(box):
    import _common as common
    import _letter_pack as lp
    import extract_all
    tz = dt.timezone(dt.timedelta(hours=8))
    box.monkeypatch.setattr(common, 'LOCAL_TZ', tz)
    box.monkeypatch.setattr(lp, 'LOCAL_TZ', tz)
    conv_ts = dt.datetime(2025, 6, 1, 23, 50, tzinfo=tz).timestamp()
    exact_ts = dt.datetime(2025, 6, 1, 23, 55, tzinfo=tz).timestamp()
    chatgpt_conv = {
        'id': 'missing-ts', 'title': '缺消息时间', 'create_time': conv_ts, 'current_node': 'a1',
        'mapping': {
            'root': {'id': 'root', 'parent': None, 'message': None},
            'u1': {'id': 'u1', 'parent': 'root', 'message': {
                'author': {'role': 'user'},
                'content': {'content_type': 'text', 'parts': ['缺时间的用户原话']}}},
            'u2': {'id': 'u2', 'parent': 'u1', 'message': {
                'author': {'role': 'user'}, 'create_time': exact_ts,
                'content': {'content_type': 'text', 'parts': ['有精确时间的用户原话']}}},
            'a1': {'id': 'a1', 'parent': 'u2', 'message': {
                'author': {'role': 'assistant'}, 'create_time': exact_ts + 1,
                'content': {'content_type': 'text', 'parts': ['回复']}}},
        },
    }
    claude_conv = make_claude_conv(cid='cl-missing-ts', title='Claude 缺时间', messages=[
        dict(uuid='c1', sender='human', text='Claude 缺时间的用户原话'),
    ], created='2025-07-01T10:00:00Z')
    write_export_zip(box.store / 'imports/exports/mixed-times.zip', [chatgpt_conv])
    write_export_zip(box.store / 'imports/exports/claude-times.zip', [claude_conv])

    assert extract_all.ingest(box.data / 'corpus_all.jsonl', str(box.home), None,
                              ['--sources', 'chatgpt-export,claude-export']) == 0
    rows = read_jsonl(box.data / 'user_messages.jsonl')
    by_msg = {r['msg']: r for r in rows}
    missing = by_msg['缺时间的用户原话']
    assert missing['ts'] is None
    assert missing['date'] == extract_all.d2s(conv_ts) == '2025-06-01'
    assert missing['date_confidence'] == 'inferred'
    exact = by_msg['有精确时间的用户原话']
    assert exact['ts'] == exact_ts and exact['date_confidence'] == 'exact'
    claude_missing = by_msg['Claude 缺时间的用户原话']
    assert claude_missing['ts'] is None
    assert claude_missing['date'] == extract_all.d2s('2025-07-01T10:00:00Z') == '2025-07-01'
    assert claude_missing['date_confidence'] == 'inferred'
    # 缺时间记录不能参与深夜统计或充当精确排序时间。
    pack = lp.build_letter_pack(box.store, year=2025, as_of='2025-12-31')
    assert pack['coverage']['estimated_date_count'] == 2
    assert pack['rhythm']['timestamped_messages'] == 1
    assert pack['rhythm']['night']['late_night']['messages'] == 1
    assert common.precise_timestamp(missing) is None


def test_p1_export_platform_sniff_display_names_and_web_notes_health_preserved(box):
    import _registry
    assert _registry.display_name('chatgpt-export') == 'ChatGPT 官方导出'
    assert _registry.display_name('claude-export') == 'Claude 网页导出'
    assert _registry.display_name('web-notes') == '网页助手补充记录'

    # 只放一份 ChatGPT ZIP：内容嗅探后只归 ChatGPT，不把 Claude 也算成 1 个文件并误报不完整。
    write_export_zip(box.store / 'imports/exports/chatgpt-only.zip', [
        make_chatgpt_conv(cid='only-1', user_text='只有 ChatGPT 导出')])
    detect_out = run_script('detect_agents.py', [], box)
    assert '✓ chatgpt-export' in detect_out and '1 个文件' in detect_out
    assert '✓ claude-export' not in detect_out
    assert '✓ web-notes' not in detect_out

    run_script('extract_all.py', ['--sources', 'chatgpt-export'], box)
    health_path = box.store / 'data/ingest_health.json'
    before = json.loads(health_path.read_text(encoding='utf-8'))
    assert before['user_summary']['selected_sources'] == ['chatgpt-export']
    # 原话文件里故意塞一条坏行：仅跑 web-notes 时不能误报坏行，也不能覆盖原话来源体检。
    with (box.store / 'data/user_messages.jsonl').open('a', encoding='utf-8') as stream:
        stream.write('{坏行\n')
    note_dir = box.store / 'imports/web-notes'
    note_dir.mkdir(parents=True, exist_ok=True)
    (note_dir / 'note.md').write_text(
        '---\nwordmirror_web_note: 1\nplatform: 豆包\nperiod: 2026\n---\n'
        '## 生活关注主题\n- 一条补充\n', encoding='utf-8')
    out = run_script('extract_all.py', ['--sources', 'web-notes'], box)
    assert '坏行' not in out and '缺失日期' not in out
    after = json.loads(health_path.read_text(encoding='utf-8'))
    assert after['user']['chatgpt-export'] == before['user']['chatgpt-export']
    assert after['user_summary'] == before['user_summary']
    assert after['user']['web-notes']['status'] == 'skipped'
    assert after['last_run']['supplemental_only'] is True


def test_p1_unified_shipped_and_third_party_action_judgment(box):
    import _antiloop as actions
    import _chronicle as chronicle
    import _desk

    third_party = ['今天妈妈发布了新书', '昨天同事上线了', '同事完成了上线发布',
                   '别人说已经上线了', '妈妈做完了饭']
    for text in third_party:
        assert common_shipped(_desk, actions, text) is False, text
        assert chronicle._stage(text) != '完成', text
    # 转折短语不是否定完成；本人动作仍算完成。
    positive = ['周末把散步地图发布了，没想到有人下载',
                '今天跑步没白费，终于把项目上线了',
                '这次没白费项目终于上线了']
    for text in positive:
        assert _desk._shipped(text) is True, text
        assert actions._shipped(text) is True, text
        assert chronicle._stage(text) == '完成', text


def common_shipped(desk_mod, actions_mod, text):
    # 两处入口必须给出同一答案。
    desk_result = desk_mod._shipped(text)
    action_result = actions_mod._shipped(text)
    assert desk_result is action_result, (text, desk_result, action_result)
    return desk_result


def test_p1_annual_scope_missing_date_saved_scope_and_offline_strict_compare(box):
    import _memory as memory
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='今年把木工房收拾出来了。', date='2025-03-01', agent='codex', sid='s1', proj='p1',
             msg_id='u_ok', ts='2025-03-01T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='这一句没有任何日期。', agent='codex', sid='s2', proj='p2',
             msg_id='u_nodate', role='user', seq=1),
    ])
    # 锚点缺日期时，明确范围核验必须报无法确认，不能放行。
    missing_date = memory.verify_letter(
        box.store, title='信', date='2025-12-31', body='你写下「这一句没有任何日期。」。',
        anchors=[dict(quote='这一句没有任何日期。', msg_id='u_nodate')], kind='annual', year='2025')
    assert missing_date['ok'] is False
    assert any('无法确认' in e and '范围' in e for e in missing_date['errors'])

    saved = memory.save_letter(
        box.store, '年度长信', '2025-12-31', '你写下「今年把木工房收拾出来了。」。',
        [dict(quote='今年把木工房收拾出来了。', msg_id='u_ok')], kind='annual', year='2025')
    assert saved['scope'] == {'year': 2025}
    records = [json.loads(line) for line in (box.data / 'letters_inbox.jsonl').read_text(encoding='utf-8').splitlines() if line]
    assert records[0]['scope'] == {'year': 2025}
    assert memory.verify_saved_letters(box.store)[0]['ok'] is True

    # 改一条原话日期到范围外：verify_saved_letters 与 self_check --scope letter 自动沿用已保存 scope 复验。
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='今年把木工房收拾出来了。', date='2024-12-31', agent='codex', sid='s1', proj='p1',
             msg_id='u_ok', ts='2024-12-31T10:00:00+08:00', date_confidence='exact', seq=1),
        dict(msg='这一句没有任何日期。', agent='codex', sid='s2', proj='p2',
             msg_id='u_nodate', role='user', seq=1),
    ])
    reverified = memory.verify_saved_letters(box.store)
    assert reverified[0]['ok'] is False and any('超出指定范围' in e for e in reverified[0]['errors'])
    out = run_script('self_check.py', ['--strict', '--scope', 'letter'], box, code=1)
    assert '超出指定范围' in out

    # 恢复范围后，自定义 from/to 也写入 scope；旧信缺 scope 仍兼容。
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='今年把木工房收拾出来了。', date='2025-03-01', agent='codex', sid='s1', proj='p1',
             msg_id='u_ok', ts='2025-03-01T10:00:00+08:00', date_confidence='exact', seq=1),
    ])
    stage = memory.save_letter(
        box.store, '阶段小札', '2025-12-31', '今年把木工房收拾出来了。',
        [dict(quote='今年把木工房收拾出来了。', msg_id='u_ok')], kind='stage',
        date_from='2025-01-01', date_to='2025-12-31')
    assert stage['scope'] == {'from': '2025-01-01', 'to': '2025-12-31'}
    lines = [json.loads(line) for line in (box.data / 'letters_inbox.jsonl').read_text(encoding='utf-8').splitlines() if line]
    legacy = dict(lines[1])
    legacy.pop('scope', None)
    write_jsonl(box.data / 'letters_inbox.jsonl', [lines[0], legacy])
    assert all(row['ok'] for row in memory.verify_saved_letters(box.store))

    # 离线页严格校验：DESK_DATA 必须是 dict；信件必须逐封比对脱敏后的 title/date/body。
    page_dir = box.store / 'products/html'
    page_dir.mkdir(parents=True)
    page = page_dir / 'desk.html'

    def page_with(data, raw=None):
        payload = raw if raw is not None else json.dumps(data, ensure_ascii=False)
        return ('<!doctype html><html><head><meta http-equiv="Content-Security-Policy" '
                'content="default-src \'none\'; connect-src \'none\'"></head><body>'
                '<script>\nconst DESK_RUNTIME = {"mode":"static"};\n'
                f'const DESK_DATA = {payload};\n'
                '</script></body></html>')

    valid_letters = [{'title': item['title'], 'date': item['date'], 'body': item['body'],
                      'archived': False, 'anchors': [], 'rebuttals': []}
                     for item in memory.list_letters(box.store)]
    base = {'periods': {}, 'chronicle': {}, 'memory': {}, 'perspectives': {},
            'letters': valid_letters}
    page.write_text(page_with(base), encoding='utf-8')
    out = run_script('self_check.py', ['--strict', '--scope', 'letter'], box)
    assert '✓ 行动复盘离线页' in out and '与信箱一致' in out

    # 只有空对象占位：封数相同也会被逐封比对拦住。
    fake = dict(base, letters=[{} for _ in valid_letters])
    page.write_text(page_with(fake), encoding='utf-8')
    out = run_script('self_check.py', ['--strict', '--scope', 'letter'], box, code=1)
    assert '不一致' in out
    # 替换成旧信/错正文：同样拦住。
    stale = dict(base, letters=[dict(valid_letters[0], body='替换成旧信的占位正文')] + valid_letters[1:])
    page.write_text(page_with(stale), encoding='utf-8')
    out = run_script('self_check.py', ['--strict', '--scope', 'letter'], box, code=1)
    assert '不一致' in out
    # DESK_DATA 不是对象时给出明确失败，而不是 AttributeError 崩溃。
    page.write_text(page_with(None, raw='[]'), encoding='utf-8')
    res = subprocess.run([sys.executable, str(SCRIPTS / 'self_check.py'),
                          '--strict', '--scope', 'letter'], cwd=box.project, env=box.env,
                         capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
    combined = (res.stdout or '') + (res.stderr or '')
    assert res.returncode == 1 and '离线页' in combined and 'Traceback' not in combined


def test_alignment_web_prompt_stdout_has_no_local_path(box):
    import _letter_pack as lp
    prompt = lp.web_prompt_text(box.store)
    assert str(box.store) not in prompt and str(box.home) not in prompt
    target = box.project / 'only_prompt.md'
    res = subprocess.run([sys.executable, str(SCRIPTS / 'wm.py'), 'web-prompt', '--save', str(target)],
                         cwd=box.project, env=box.env, capture_output=True, text=True,
                         encoding='utf-8', errors='replace', timeout=60)
    assert res.returncode == 0
    assert 'wordmirror_web_note: 1' in res.stdout
    assert str(box.store) not in res.stdout and str(box.home) not in res.stdout
    assert 'imports/web-notes/' not in res.stdout
    assert 'imports' in res.stderr and 'web-notes' in res.stderr
    saved_text = target.read_text(encoding='utf-8')
    assert str(box.store) not in saved_text and 'wordmirror_web_note: 1' in saved_text


def test_alignment_raw_quote_whitespace_and_context_date_labels(box):
    import _desk
    import _letter_pack as lp
    import _memory as memory
    raw_quote = '今天先画  两片叶子。'
    write_jsonl(box.data / 'user_messages.jsonl', [
        dict(msg='前一天没有精确时间的一句提醒。', date='2025-02-28', agent='codex', sid='s1',
             proj='p1', msg_id='u_ctx_before', date_confidence='inferred', seq=0),
        dict(msg=raw_quote, date='2025-03-01', agent='codex', sid='s1', proj='p1',
             msg_id='u_raw_quote', ts='2025-03-01T10:00:00+08:00', date_confidence='exact', seq=1),
    ])
    pack = lp.build_letter_pack(box.store, year=2025, as_of='2025-12-31')
    candidates = [item for group in pack['moments'].values() for item in group] + pack['steady_samples']
    raw_items = [item for item in candidates if item.get('quote') == raw_quote]
    assert raw_items and raw_items[0].get('quote_raw') == raw_quote
    assert '  ' in raw_items[0]['quote']
    # 直接复制候选里的原始空白引文即可通过逐字核验。
    result = memory.verify_letter(
        box.store, title='信', date='2025-12-31', body=f'你写下「{raw_quote}」。',
        anchors=[dict(quote=raw_quote, msg_id='u_raw_quote')], kind='annual')
    assert result['ok'] is True, result['errors']
    # 前后文条目标出估算日期。
    contexts = raw_items[0].get('context') or []
    before = [ctx for ctx in contexts if ctx.get('msg_id') == 'u_ctx_before']
    assert before and before[0]['date_confidence'] == 'inferred'
    assert before[0]['date_label'] == '约 2025-02-28'
    # fetch_context 同样保留 date_confidence 与 date_label。
    fetched = _desk.fetch_context(str(box.data), sid='s1', around=10)
    inferred = next(row for row in fetched if row['msg_id'] == 'u_ctx_before')
    assert inferred['date_confidence'] == 'inferred' and inferred['date_label'] == '约 2025-02-28'
    exact = next(row for row in fetched if row['msg_id'] == 'u_raw_quote')
    assert exact['date_label'] == '2025-03-01'
def test_p0_single_file_user_messages_fallback_guard_and_preserve_unselected(box):
    old_rows = [
        dict(agent='codex', date='2025-05-01', proj='sky', sid='cx-old', msg='旧 codex 原话',
             msg_id='u_old_codex', seq=1, role='user'),
        dict(agent='pi', date='2025-05-02', proj='sky', sid='pi-old', msg='旧 pi 原话',
             msg_id='u_old_pi', seq=1, role='user'),
    ] + [
        dict(agent='claude-code', date='2025-05-03', proj='sky', sid=f'cl-old-{i}',
             msg=f'旧 claude 原话 {i}', msg_id=f'u_old_claude_{i}', seq=1, role='user')
        for i in range(25)
    ]
    # 旧库只有 user_messages.jsonl，没有 corpus_all.jsonl
    write_jsonl(box.store / 'data/user_messages.jsonl', old_rows)
    assert not (box.store / 'data/corpus_all.jsonl').exists()
    write_jsonl(box.home / '.claude/projects/sky/sess-new.jsonl', [
        dict(type='user', sessionId='sess-new', project='sky', timestamp='2025-06-01T12:00:00Z',
             message=dict(role='user', content=[dict(type='text', text='这次只采到一条新原话')])),
    ])
    before = (box.store / 'data/user_messages.jsonl').read_bytes()
    out = run_script('extract_all.py', ['--sources', 'claude-code'], box, code=2)
    assert '所选来源总条数从 25 降到 1' in out and '下降超过 30%' in out
    assert (box.store / 'data/user_messages.jsonl').read_bytes() == before
    health = json.loads((box.store / 'data/ingest_health.json').read_text(encoding='utf-8'))
    assert health['user_summary']['previous'] == 25
    # corpus_all.jsonl 存在但为空时，同样回退读取旧的 user_messages.jsonl
    (box.store / 'data/corpus_all.jsonl').write_text('', encoding='utf-8')
    out2 = run_script('extract_all.py', ['--sources', 'claude-code'], box, code=2)
    assert '所选来源总条数从 25 降到 1' in out2
    # --force 接受本次覆盖后，未选中的 codex/pi 历史仍保留，新采到的 claude 记录正常写入
    run_script('extract_all.py', ['--sources', 'claude-code', '--force'], box)
    rows = read_jsonl(box.store / 'data/user_messages.jsonl')
    assert sorted((r['agent'], r['msg']) for r in rows) == [
        ('claude-code', '这次只采到一条新原话'), ('codex', '旧 codex 原话'), ('pi', '旧 pi 原话')]
    assert read_jsonl(box.store / 'data/corpus_all.jsonl') == rows


def test_p0_same_timestamp_and_missing_time_real_turns_not_swallowed(box):
    import _common as common
    import extract_all
    import extract_ai
    # ① 同一 Claude 会话两问两答，两次 AI 回复「可以」时间戳完全相同（turn_seq 2000 / 4000）
    write_jsonl(box.home / '.claude/projects/sky/sess-same-ts.jsonl', [
        dict(type='user', sessionId='sess-same-ts', project='sky', timestamp='2025-06-01T12:00:00Z',
             message=dict(role='user', content=[dict(type='text', text='第一问先列计划')])),
        dict(type='assistant', sessionId='sess-same-ts', project='sky', timestamp='2025-06-01T12:00:05Z',
             message=dict(role='assistant', content=[dict(type='text', text='可以')])),
        dict(type='user', sessionId='sess-same-ts', project='sky', timestamp='2025-06-01T12:00:09Z',
             message=dict(role='user', content=[dict(type='text', text='第二问继续往下')])),
        dict(type='assistant', sessionId='sess-same-ts', project='sky', timestamp='2025-06-01T12:00:05Z',
             message=dict(role='assistant', content=[dict(type='text', text='可以')])),
    ])
    claude_rows = list(extract_all.SessionReader('claude-code', box.home, extract_ai.clean_ai).rows())
    assert [(r['msg'], r['turn_seq']) for r in claude_rows] == [('可以', 2000), ('可以', 4000)]
    assert len(set(common.batch_exact_identities(claude_rows))) == 2
    assert len(list(common.unique_messages(claude_rows, {}))) == 2
    # 旧记录只有 ts 没有 turn_seq 时，只并入其中一条带轮次序的记录，绝不把两轮真答合成一条
    legacy_claude = [dict(claude_rows[0], msg_id='u_legacy_ts', turn_seq=None)]
    legacy_claude[0].pop('turn_seq')
    assert len(list(common.unique_messages(legacy_claude + claude_rows, {}))) == 2

    # ② Codex 两轮都缺时间戳的「可以」
    write_jsonl(box.home / '.codex/sessions/2025/06/02/rollout-no-ts.jsonl', [
        dict(type='session_meta', payload=dict(id='sess-no-ts', cwd='sky')),
        dict(type='event_msg', payload=dict(type='user_message', message='第一轮提问')),
        dict(type='event_msg', payload=dict(type='agent_message', message='可以')),
        dict(type='event_msg', payload=dict(type='user_message', message='第二轮提问')),
        dict(type='event_msg', payload=dict(type='agent_message', message='可以')),
    ])
    codex_rows = list(extract_all.SessionReader('codex', box.home, extract_ai.clean_ai).rows())
    assert [r['msg'] for r in codex_rows] == ['可以', '可以']
    assert all(r['ts'] is None for r in codex_rows)
    assert len({r['turn_seq'] for r in codex_rows}) == 2
    assert len(list(common.unique_messages(codex_rows, {}))) == 2

    run_script('extract_ai.py', ['--sources', 'claude-code,codex'], box)
    replies = read_jsonl(box.store / 'data/ai_messages.jsonl')
    claude = [r for r in replies if r['agent'] == 'claude-code']
    codex = [r for r in replies if r['agent'] == 'codex']
    assert [r['msg'] for r in claude] == ['可以', '可以']
    assert [r['turn_seq'] for r in claude] == [2000, 4000]
    assert len({r['msg_id'] for r in claude}) == 2
    assert [r['msg'] for r in codex] == ['可以', '可以']
    assert len({r['msg_id'] for r in codex}) == 2
    # --merge 幂等重采：两轮真答既不吞也不翻倍
    run_script('extract_ai.py', ['--sources', 'claude-code,codex', '--merge'], box)
    again = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert len(again) == 4
    assert len([r for r in again if r['agent'] == 'claude-code' and r['msg'] == '可以']) == 2
    assert len([r for r in again if r['agent'] == 'codex' and r['msg'] == '可以']) == 2


def test_p1_codex_same_turn_event_msg_and_response_item_within_ms_deduped(box):
    events = [
        dict(type='session_meta', payload=dict(id='sess-ms', cwd='sky')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:00.000Z', payload=dict(type='task_started')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:00.500Z',
             payload=dict(type='user_message', message='第一轮提问')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:01.000Z',
             payload=dict(type='agent_message', message='可以')),
        dict(type='response_item', timestamp='2025-06-01T12:00:01.001Z',
             payload=dict(type='message', role='assistant',
                          content=[dict(type='output_text', text='可以')])),
        dict(type='event_msg', timestamp='2025-06-01T12:00:01.500Z', payload=dict(type='task_complete')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:02.000Z', payload=dict(type='task_started')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:02.500Z',
             payload=dict(type='user_message', message='第二轮提问')),
        dict(type='event_msg', timestamp='2025-06-01T12:00:03.000Z',
             payload=dict(type='agent_message', message='可以')),
        dict(type='response_item', timestamp='2025-06-01T12:00:03.001Z',
             payload=dict(type='message', role='assistant',
                          content=[dict(type='output_text', text='可以')])),
        dict(type='event_msg', timestamp='2025-06-01T12:00:03.500Z', payload=dict(type='task_complete')),
    ]
    write_codex(box.home, events, name='same-turn-ms.jsonl')
    run_script('extract_ai.py', ['--sources', 'codex'], box)
    replies = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert [r['msg'] for r in replies] == ['可以', '可以']
    assert [r['ts'] for r in replies] == ['2025-06-01T12:00:01.000Z', '2025-06-01T12:00:03.000Z']
    assert len({r['turn_seq'] for r in replies}) == 2
    run_script('extract_ai.py', ['--sources', 'codex', '--merge'], box)
    again = read_jsonl(box.store / 'data/ai_messages.jsonl')
    assert [r['msg'] for r in again] == ['可以', '可以']
    assert len({r['msg_id'] for r in again}) == 2


def test_p1_single_corrupt_zip_counted_once_in_health_and_letter_pack(box):
    imports = box.store / 'imports'
    imports.mkdir(parents=True, exist_ok=True)
    (imports / 'broken-export.zip').write_bytes(b'this is not a valid zip file')
    detect_out = run_script('detect_agents.py', [], box)
    assert '✓ chatgpt-export' in detect_out and '1 个文件' in detect_out
    assert '✓ claude-export' not in detect_out
    run_script('extract_all.py', [], box)
    health = json.loads((box.store / 'data/ingest_health.json').read_text(encoding='utf-8'))
    exported = [health['user'][name] for name in ('chatgpt-export', 'claude-export')]
    assert sum(c['files_found'] for c in exported) == 1
    assert sum(c['skipped_files'] for c in exported) == 1
    assert sum(c['rows'] for c in exported) == 0
    summary = health['user_summary']
    assert summary['files_found'] == 1 and summary['skipped_files'] == 1 and summary['rows'] == 0
    import _letter_pack as lp
    pack = lp.build_letter_pack(box.store)
    ingest = pack['coverage']['ingest']['user']
    assert ingest['files_found'] == 1 and ingest['rows_read'] == 0 and ingest['skipped_files'] == 1
    text = lp.format_letter_pack_text(pack)
    assert '发现文件 1 个，成功读取 0 条，跳过文件 1 个' in text
    assert '发现文件 2 个' not in text and '跳过文件 2 个' not in text
