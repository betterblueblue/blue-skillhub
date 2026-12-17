"""言镜第四期回归：反空转行动套件（封存停工单、方向验真卡、交卷照妖镜、开新坑冷静闸门）。

全部用例都在 pytest 的临时隔离目录（独立 HOME/USERPROFILE/WORD_MIRROR_HOME）中运行，
测试数据均为虚构的通用练习主题，不触碰真实个人数据。
"""
import datetime as dt
import json
import shlex
import shutil
import subprocess
import sys

import pytest

from .test_v3_reliability import SCRIPTS, box, ready, dump, jsonl, load, rows, run


NOTE = '以下为矿脉线索，最终判断须结合上下文核实。'
BET_TEMPLATE = ('python scripts/wm.py bet add "方向名" --deadline YYYY-MM-DD '
                '--win "过线硬结果" --stop "撤退硬结果" --first-ship "第一次交卷要做什么"')


def wm(*args, **kwargs):
    return run('wm', *args, **kwargs)


def report(*args, **kwargs):
    return json.loads(wm(*args, '--json', **kwargs))


def today():
    return dt.date.today()


def day(offset):
    return (dt.date.today() + dt.timedelta(days=offset)).isoformat()


def snapshot(root):
    return {p.relative_to(root): (p.stat().st_mtime_ns, p.read_bytes() if p.is_file() else None)
            for p in root.rglob('*')}


def freeze_file(box):
    return box.data / 'freeze_list.jsonl'


def bet_file(box):
    return box.data / 'bets.jsonl'


def add_theme(key, name, keywords=''):
    args = ['theme', 'add', key, '--name', name]
    if keywords:
        args += ['--keywords', keywords]
    return wm(*args)


def make_freeze(box, title, mode='pause', until='', reason='', theme='', note=''):
    args = ['freeze', 'add', title, '--mode', mode]
    if until:
        args += ['--until', until]
    if reason:
        args += ['--reason', reason]
    if theme:
        args += ['--theme', theme]
    if note:
        args += ['--note', note]
    wm(*args)
    return rows(freeze_file(box))[-1]['id']


def make_bet(box, title, deadline, win='过线硬结果', stop='撤退硬结果', first_ship='', theme=''):
    args = ['bet', 'add', title, '--deadline', deadline, '--win', win, '--stop', stop]
    if first_ship:
        args += ['--first-ship', first_ship]
    if theme:
        args += ['--theme', theme]
    wm(*args)
    return rows(bet_file(box))[-1]['id']


def event(mid, date, text, **fields):
    base = dict(msg_id=mid, date=date, agent='codex', sid='s-' + mid, proj='demo/wood',
                msg=text, role='user')
    base.update(fields)
    return base


# ===== 1. 封存停工单（wm.py freeze）=====

def test_freeze_add_pause_drop_and_theme_validation(box):
    add_theme('wood', '木工练习', '木工,木盒')
    wm('freeze', 'add', '水彩速写', '--mode', 'pause', '--until', '2025-06-01',
       '--reason', '先做完木盒', '--theme', 'wood', '--note', '想试试木盒量产')
    row = rows(freeze_file(box))[-1]
    assert row['id'].startswith('frz-')
    assert row['created_at'] == today().isoformat() == row['updated_at']
    assert row['title'] == '水彩速写' and row['mode'] == 'pause' and row['status'] == 'paused'
    assert row['until'] == '2025-06-01' and row['theme'] == 'wood'
    assert (row['reason'], row['note']) == ('先做完木盒', '想试试木盒量产')
    assert (row['wake_date'], row['wake_reason'], row['early_wake']) == ('', '', False)

    wm('freeze', 'add', '手账排版', '--mode', 'drop', '--reason', '时间不够', '--note', '先放着')
    dropped = rows(freeze_file(box))[-1]
    assert dropped['id'].startswith('frz-') and dropped['id'] != row['id']
    assert dropped['mode'] == 'drop' and dropped['status'] == 'dropped'
    assert dropped['until'] == '' and dropped['early_wake'] is False
    assert dropped['reason'] == '时间不够' and dropped['note'] == '先放着'
    output = wm('freeze', 'list', '--all')
    assert '已暂停' in output and '已放弃' in output

    before = freeze_file(box).read_bytes()
    output = wm('freeze', 'add', '不存在主题', '--mode', 'drop', '--theme', 'missing', code=1)
    assert '找不到主题「missing」' in output
    assert freeze_file(box).read_bytes() == before
    output = wm('freeze', 'add', '不存在主题', '--mode', 'pause', '--until', '2025-06-01',
                '--theme', 'missing', code=1)
    assert '找不到主题「missing」' in output
    assert freeze_file(box).read_bytes() == before
    assert not freeze_file(box).with_name('freeze_list.jsonl.lock').exists()


def test_only_active_theme_can_be_attached_but_no_theme_is_required(box):
    make_freeze(box, '独立练习', 'drop')
    make_bet(box, '独立试稿', day(5))
    assert rows(freeze_file(box))[0]['theme'] == rows(bet_file(box))[0]['theme'] == ''
    for message in ('找不到主题「ghost」', '主题已归档'):
        if message == '主题已归档':
            add_theme('ghost', '旧练习', '木工')
            wm('theme', 'archive', 'ghost')
        before = {p: p.read_bytes() for p in (freeze_file(box), bet_file(box))}
        for args in [('freeze', 'add', '木工练习', '--mode', 'drop'),
                     ('bet', 'add', '水彩速写', '--deadline', day(3), '--win', '试稿', '--stop', '没单')]:
            assert message in wm(*args, '--theme', 'ghost', code=1)
        assert all(p.read_bytes() == content for p, content in before.items())
        assert not list(box.data.glob('*.lock'))


@pytest.mark.parametrize('args,code,message', [
    (('freeze', 'add', '木工练习', '--mode', 'drop', '--until', '2025-06-01'), 1, '不能指定 --until'),
    (('freeze', 'add', '木工练习', '--mode', 'pause'), 1,
     '暂停时请填写有效的解封日期 --until YYYY-MM-DD。'),
    (('freeze', 'add', '木工练习', '--mode', 'pause', '--until', '2025-02-30'), 2,
     '日期不对，请填写有效日期，格式为 YYYY-MM-DD。'),
    (('freeze', 'add', '木工练习', '--mode', 'pause', '--until', 'not-a-date'), 2,
     '日期不对，请填写有效日期，格式为 YYYY-MM-DD。'),
    (('freeze', 'add', '', '--mode', 'drop'), 1, '名称不能为空。'),
    (('freeze', 'add', '   ', '--mode', 'drop'), 1, '名称不能为空。'),
    (('freeze', 'add', '木工练习'), 2, '参数不对'),
    (('freeze', 'add', '木工练习', '--mode', 'later'), 2, '参数不对'),
])
def test_freeze_add_rejects_invalid_inputs(box, args, code, message):
    assert message in wm(*args, code=code)
    assert not freeze_file(box).exists()
    assert not freeze_file(box).with_name('freeze_list.jsonl.lock').exists()


def test_freeze_list_default_due_days_left_and_all(box):
    import _antiloop as actions
    a = make_freeze(box, '水彩速写', 'pause', '2025-03-10')
    b = make_freeze(box, '吉他自学', 'pause', '2025-03-20')
    d = make_freeze(box, '手账排版', 'drop')
    w = make_freeze(box, '跑步拉伸', 'pause', '2025-03-25')
    wm('freeze', 'wake', w, '--reason', '恢复练习')

    listed = actions.list_freezes(str(box.data), due_on='2025-03-15')
    assert [r['id'] for r in listed] == [a, b]
    assert [r['days_left'] for r in listed] == [-5, 5]
    assert [r['due'] for r in listed] == [True, False]
    boundary = actions.list_freezes(str(box.data), due_on='2025-03-10')
    assert boundary[0]['days_left'] == 0 and boundary[0]['due'] is True
    everything = actions.list_freezes(str(box.data), True, '2025-03-15')
    assert [r['id'] for r in everything] == [a, b, d, w]
    by_id = {r['id']: r for r in everything}
    assert by_id[d]['days_left'] is None and by_id[d]['due'] is False
    assert (by_id[w]['days_left'], by_id[w]['due']) == (10, False)

    default = report('freeze', 'list')
    assert [r['id'] for r in default] == [a, b]
    assert all(r['status'] == 'paused' for r in default)
    every = report('freeze', 'list', '--all')
    assert [r['id'] for r in every] == [a, b, d, w]
    assert [r['status'] for r in every] == ['paused', 'paused', 'dropped', 'woken']
    due = report('freeze', 'list', '--due', '2025-03-15')
    assert [r['id'] for r in due] == [a]
    assert (due[0]['days_left'], due[0]['due']) == (-5, True)
    due_all = report('freeze', 'list', '--all', '--due', '2025-03-15')
    assert [r['id'] for r in due_all] == [a]
    text = wm('freeze', 'list', '--due', '2025-03-15')
    assert '已到解封日' in text and '水彩速写' in text and '吉他自学' not in text
    assert '日期不对，请填写有效日期，格式为 YYYY-MM-DD。' in wm(
        'freeze', 'list', '--due', 'bad', code=2)


def test_freeze_wake_early_due_rejects_repeat_and_keeps_history(box):
    until_early, until_today, until_past, until_later = day(10), day(0), day(-5), day(20)
    early = make_freeze(box, '水彩速写', 'pause', until_early)
    due_today = make_freeze(box, '吉他自学', 'pause', until_today)
    past = make_freeze(box, '跑步拉伸', 'pause', until_past)
    keep = make_freeze(box, '木工练习', 'pause', until_later)

    output = wm('freeze', 'wake', early, '--reason', '提前想做')
    assert '已解封' in output and '提前解封' in output and '变更原因：提前想做' in output
    wm('freeze', 'wake', due_today, '--reason', '到期了')
    wm('freeze', 'wake', past, '--reason', '补记恢复')

    data = {r['id']: r for r in rows(freeze_file(box))}
    assert list(data) == [early, due_today, past, keep]
    assert data[early]['status'] == 'woken' and data[early]['early_wake'] is True
    assert data[early]['wake_date'] == today().isoformat() == data[early]['updated_at']
    assert data[early]['wake_reason'] == '提前想做' and data[early]['until'] == until_early
    assert data[due_today]['status'] == 'woken' and data[due_today]['early_wake'] is False
    assert data[due_today]['wake_reason'] == '到期了'
    assert data[past]['status'] == 'woken' and data[past]['early_wake'] is False
    assert data[keep]['status'] == 'paused' and data[keep]['wake_date'] == ''

    default = report('freeze', 'list')
    assert [r['id'] for r in default] == [keep]
    every = report('freeze', 'list', '--all')
    flags = {r['id']: r['early_wake'] for r in every}
    assert flags == {early: True, due_today: False, past: False, keep: False}

    before = freeze_file(box).read_bytes()
    assert '这项已经解封。' in wm('freeze', 'wake', early, code=1)
    assert '这项已经解封。' in wm('freeze', 'drop', early, '--reason', '不得覆盖', code=1)
    assert freeze_file(box).read_bytes() == before
    dropped = make_freeze(box, '手账排版', 'drop')
    before_drop = freeze_file(box).read_bytes()
    assert '这项已经放弃，不能再解封或重复放弃。' in wm('freeze', 'wake', dropped, code=1)
    assert '找不到编号为 frz-missing 的记录。' in wm('freeze', 'wake', 'frz-missing', code=1)
    assert freeze_file(box).read_bytes() == before_drop
    assert not freeze_file(box).with_name('freeze_list.jsonl.lock').exists()


def test_freeze_drop_marks_existing_record_and_records_reason(box):
    fid = make_freeze(box, '水彩速写', 'pause', '2025-06-01')
    output = wm('freeze', 'drop', fid, '--reason', '时间不够彻底不做了')
    assert '已放弃' in output and '变更原因：时间不够彻底不做了' in output
    row, = rows(freeze_file(box))
    assert row['id'] == fid and row['status'] == 'dropped' and row['mode'] == 'pause'
    assert row['until'] == '2025-06-01'
    assert row['wake_reason'] == '时间不够彻底不做了'
    assert (row['wake_date'], row['early_wake']) == ('', False)

    assert report('freeze', 'list') == []
    every = report('freeze', 'list', '--all')
    assert [r['id'] for r in every] == [fid] and every[0]['status'] == 'dropped'
    before = freeze_file(box).read_bytes()
    assert '这项已经放弃，不能再解封或重复放弃。' in wm('freeze', 'drop', fid, code=1)
    assert '这项已经放弃，不能再解封或重复放弃。' in wm('freeze', 'wake', fid, code=1)
    assert '找不到编号为 frz-missing 的记录。' in wm('freeze', 'drop', 'frz-missing', code=1)
    assert freeze_file(box).read_bytes() == before


def test_freeze_bad_ledger_blocks_writes_and_preserves_bytes(box):
    fid = make_freeze(box, '水彩速写', 'pause', '2025-06-01')
    path = freeze_file(box)
    valid = rows(path)[0]
    before = path.read_bytes() + b'{broken\r\n'
    path.write_bytes(before)
    lock = path.with_name(path.name + '.lock')
    for args in [('freeze', 'add', '吉他自学', '--mode', 'drop'),
                 ('freeze', 'wake', fid),
                 ('freeze', 'drop', fid)]:
        output = wm(*args, code=1)
        assert str(path) in output and '第2行有误' in output and '坏行数：1' in output
        assert '账本不完整，无法保证排除旧事实，请先修复' in output
        assert path.read_bytes() == before
        assert not lock.exists()

    jsonl(path, [valid, dict(valid, id='frz-bad', title='坏记录', mode='pause',
                             status='paused', until='')])
    before2 = path.read_bytes()
    output = wm('freeze', 'add', '吉他自学', '--mode', 'drop', code=1)
    assert '第2条记录有误：暂停时请填写有效的解封日期 --until YYYY-MM-DD。' in output
    assert path.read_bytes() == before2 and not lock.exists()


def test_stage4_writes_refuse_skill_package_copy(box, tmp_path, monkeypatch):
    copy = tmp_path / 'wordmirror'
    scripts = shutil.copytree(SCRIPTS, copy / 'scripts', ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(SCRIPTS.parent / 'SKILL.md', copy)
    monkeypatch.setenv('WORD_MIRROR_HOME', str(copy))
    before = snapshot(copy)
    for args in [('freeze', 'add', '木工练习', '--mode', 'drop'),
                 ('bet', 'add', '水彩速写', '--deadline', '2025-06-01',
                  '--win', '过线', '--stop', '撤退')]:
        output = wm(*args, scripts=scripts, code=1)
        assert str(copy) in output and '不能把个人记录写进技能目录' in output
        assert snapshot(copy) == before
    jsonl(copy / 'data/freeze_list.jsonl', [dict(
        id='frz-1', created_at='2025-01-01', title='木工练习', mode='pause', status='paused',
        until='2025-06-01', theme='', reason='', note='', updated_at='2025-01-01',
        wake_date='', wake_reason='', early_wake=False)])
    jsonl(copy / 'data/bets.jsonl', [dict(
        id='bet-1', created_at='2025-01-01', title='水彩速写', deadline='2025-06-01',
        win_criteria='过线', stop_criteria='撤退', first_ship='', theme='', status='active',
        settled_at='', result='')])
    before = snapshot(copy)
    for args in [('freeze', 'wake', 'frz-1'), ('freeze', 'drop', 'frz-1'),
                 ('bet', 'settle', 'bet-1', 'continue', '--result', '已尝试')]:
        output = wm(*args, scripts=scripts, code=1)
        assert str(copy) in output and '不能把个人记录写进技能目录' in output
        assert snapshot(copy) == before


# ===== 2. 方向验真卡（wm.py bet）=====

def test_bet_add_fields_and_list_active_overdue(box):
    add_theme('wood', '木工练习', '木工')
    b1 = make_bet(box, '木工接单', day(10), win='拿到3笔付费', stop='30天0成交',
                  first_ship='上架木盒样品', theme='wood')
    b2 = make_bet(box, '水彩接单', day(-2), win='接到3张头像单', stop='30天0单')
    b3 = make_bet(box, '吉他弹唱', day(0))
    row = rows(bet_file(box))[0]
    assert row['id'] == b1 and row['id'].startswith('bet-')
    assert row['created_at'] == today().isoformat()
    assert row['title'] == '木工接单' and row['deadline'] == day(10)
    assert row['win_criteria'] == '拿到3笔付费' and row['stop_criteria'] == '30天0成交'
    assert row['first_ship'] == '上架木盒样品' and row['theme'] == 'wood'
    assert (row['status'], row['settled_at'], row['result']) == ('active', '', '')

    active = report('bet', 'list')
    assert [r['id'] for r in active] == [b1, b2, b3]
    assert [r['days_left'] for r in active] == [10, -2, 0]
    assert [r['overdue'] for r in active] == [False, True, False]
    text = wm('bet', 'list')
    assert '已超期' in text and '第一次交卷：上架木盒样品' in text

    before = bet_file(box).read_bytes()
    output = wm('bet', 'add', '无主题', '--deadline', '2025-06-01', '--win', '过线',
                '--stop', '撤退', '--theme', 'missing', code=1)
    assert '找不到主题「missing」' in output
    assert bet_file(box).read_bytes() == before


@pytest.mark.parametrize('args,code,message', [
    (('bet', 'add', '木工接单', '--win', '过线', '--stop', '撤退'), 2, '参数不对'),
    (('bet', 'add', '木工接单', '--deadline', '2025-06-01', '--stop', '撤退'), 2, '参数不对'),
    (('bet', 'add', '木工接单', '--deadline', '2025-06-01', '--win', '过线'), 2, '参数不对'),
    (('bet', 'add', '木工接单', '--deadline', '2025-02-30', '--win', '过线', '--stop', '撤退'), 2,
     '日期不对，请填写有效日期，格式为 YYYY-MM-DD。'),
    (('bet', 'add', '木工接单', '--deadline', 'abc', '--win', '过线', '--stop', '撤退'), 2,
     '日期不对，请填写有效日期，格式为 YYYY-MM-DD。'),
    (('bet', 'add', '', '--deadline', '2025-06-01', '--win', '过线', '--stop', '撤退'), 1,
     '方向名不能为空。'),
    (('bet', 'add', '   ', '--deadline', '2025-06-01', '--win', '过线', '--stop', '撤退'), 1,
     '方向名不能为空。'),
    (('bet', 'add', '木工接单', '--deadline', '2025-06-01', '--win', '   ', '--stop', '撤退'), 1,
     '过线条件不能为空。'),
    (('bet', 'add', '木工接单', '--deadline', '2025-06-01', '--win', '过线', '--stop', '  '), 1,
     '撤退条件不能为空。'),
])
def test_bet_add_rejects_invalid_inputs(box, args, code, message):
    assert message in wm(*args, code=code)
    assert not bet_file(box).exists()
    assert not bet_file(box).with_name('bets.jsonl.lock').exists()


def test_bet_settle_outcomes_history_and_rejections(box):
    b1 = make_bet(box, '木工接单', '2025-06-01')
    b2 = make_bet(box, '水彩接单', '2025-06-02')
    b3 = make_bet(box, '吉他弹唱', '2025-06-03')
    b4 = make_bet(box, '跑步训练', '2025-06-04')
    output = wm('bet', 'settle', b1, 'continue', '--result', '拿到3笔付费', '--date', '2025-06-01')
    assert '继续' in output and '实际结果：拿到3笔付费' in output
    wm('bet', 'settle', b2, 'pivot', '--result', '改做木盒维修')
    output3 = wm('bet', 'settle', b3, 'drop', '--result', '30天0成交', '--date', '2025-06-15')
    assert '已放弃' in output3 and '实际结果：30天0成交' in output3

    data = {r['id']: r for r in rows(bet_file(box))}
    assert data[b1]['status'] == 'continue' and data[b1]['result'] == '拿到3笔付费'
    assert data[b1]['settled_at'] == '2025-06-01'
    assert data[b2]['status'] == 'pivot' and data[b2]['settled_at'] == today().isoformat()
    assert data[b3]['status'] == 'dropped' and data[b3]['settled_at'] == '2025-06-15'

    default = report('bet', 'list')
    assert [r['id'] for r in default] == [b4]
    every = report('bet', 'list', '--all')
    assert [r['id'] for r in every] == [b1, b2, b3, b4]
    assert [r['status'] for r in every] == ['continue', 'pivot', 'dropped', 'active']
    assert all(r['overdue'] is False for r in every[:3])
    text = wm('bet', 'list', '--all')
    assert all(word in text for word in ['继续', '换方向', '已放弃', '待结算', '实际结果：改做木盒维修'])

    before = bet_file(box).read_bytes()
    assert '结算日不能晚于今天' in wm('bet', 'settle', b4, 'drop', '--result', '未发生', '--date', day(1), code=1)
    assert '这张验真卡已经结算。' in wm('bet', 'settle', b1, 'continue', '--result', '重复', code=1)
    assert '找不到编号为 bet-missing 的记录。' in wm(
        'bet', 'settle', 'bet-missing', 'continue', '--result', 'x', code=1)
    assert '真实成绩单不能为空。' in wm('bet', 'settle', b4, 'continue', '--result', '   ', code=1)
    assert bet_file(box).read_bytes() == before
    assert '参数不对' in wm('bet', 'settle', b4, 'later', '--result', 'x', code=2)
    assert '参数不对' in wm('bet', 'settle', b4, 'continue', code=2)
    assert '日期不对，请填写有效日期，格式为 YYYY-MM-DD。' in wm(
        'bet', 'settle', b4, 'continue', '--result', 'x', '--date', '2025-13-01', code=2)


def test_bet_bad_ledger_blocks_writes_and_preserves_bytes(box):
    bid = make_bet(box, '木工接单', '2025-06-01')
    path = bet_file(box)
    valid = rows(path)[0]
    before = path.read_bytes() + b'{broken\r\n'
    path.write_bytes(before)
    lock = path.with_name(path.name + '.lock')
    for args in [('bet', 'add', '水彩接单', '--deadline', '2025-06-01',
                  '--win', '过线', '--stop', '撤退'),
                 ('bet', 'settle', bid, 'continue', '--result', '已尝试')]:
        output = wm(*args, code=1)
        assert str(path) in output and '第2行有误' in output and '坏行数：1' in output
        assert '账本不完整，无法保证排除旧事实，请先修复' in output
        assert path.read_bytes() == before
        assert not lock.exists()

    jsonl(path, [valid, dict(valid, id='bet-bad', title='坏记录', win_criteria='')])
    before2 = path.read_bytes()
    output = wm('bet', 'add', '水彩接单', '--deadline', '2025-06-01', '--win', '过线',
                '--stop', '撤退', code=1)
    assert '第2条记录有误：过线条件 win_criteria不能为空。' in output
    assert path.read_bytes() == before2 and not lock.exists()


# ===== 3. 对外交卷 vs 对内折腾照妖镜（wm.py audit）=====

@pytest.fixture
def audit_scene(box):
    add_theme('wood', '木工练习', '木工,木盒')
    add_theme('run', '跑步训练', '跑步,慢跑')
    jsonl(box.data / 'corpus_dedup.jsonl', [
        event('e1', '2025-05-02', '考完木工模考了，成绩还行'),
        event('e2', '2025-05-03', '水彩速写投稿了，等用户反馈'),
        event('e3', '2025-05-04', '上线了，发布说明写好了'),
        event('i1', '2025-05-05', '重新制定计划，先建系统'),
        event('i2', '2025-05-06', '想选工具，研究一下搭系统'),
        event('both', '2025-05-07', '交卷后再研究一下建系统'),
        event('s2', '2025-05-08', '冒出个新想法，准备开摄影号'),
        event('s3', '2025-05-09', '想换个方向做播客'),
        event('s4', '2025-05-10', '打算开跑步训练计划'),
        event('s5', '2025-05-11', '又有新方向做木工'),
        event('w1', '2025-05-12', '今天做木工榫头'),
        event('r1', '2025-05-13', '慢跑五公里'),
        event('d1', '2025-05-14',
              '[T3 Code: the agent in T3 thread "t" sent this message, not the user.]\n\n'
              '考完木工模考，成绩交卷上线'),
        event('d2', '2025-05-14', 'Delegated task node:abc [completed]: 想开新坑做木工，模考上线'),
        event('p1', '2025-05-15', '```python\nprint("考完木工模考上线")\n```'),
        event('p2', '2025-05-15',
              'import os\nprint("木工")\ndef run():\n    return None\nconst x = 1;\nlet y = 2;'),
        event('s6', '2025-06-02', '又想开新坑做吉他自学'),
        event('asst', '2025-05-16', '考完木工模考，上线发布', role='assistant'),
        event('o1', '2025-07-01', '考完木工模考'),
    ])
    bet_a = make_bet(box, '木工接单', day(-3), theme='wood')
    bet_b = make_bet(box, '跑步陪练', day(5), theme='run')
    bet_c = make_bet(box, '水彩试稿', day(-1))
    bet_d = make_bet(box, '木工旧方向', day(-10), theme='wood')
    wm('bet', 'settle', bet_d, 'continue', '--result', '已拿到付费', '--date', '2025-05-20')
    frz_a = make_freeze(box, '水彩速写', 'pause', day(-1), theme='wood')
    frz_b = make_freeze(box, '跑步拉伸', 'pause', day(0), theme='run')
    frz_c = make_freeze(box, '吉他自学', 'pause', day(3), theme='wood')
    frz_d = make_freeze(box, '手账排版', 'drop', theme='wood')
    frz_e = make_freeze(box, '播客计划', 'pause', day(2), theme='run')
    wm('freeze', 'wake', frz_e, '--reason', '提前恢复')
    return box, dict(bet_a=bet_a, bet_b=bet_b, bet_c=bet_c, bet_d=bet_d,
                     frz_a=frz_a, frz_b=frz_b, frz_c=frz_c, frz_d=frz_d, frz_e=frz_e)


def test_audit_separates_ship_prep_and_filters_noise(audit_scene):
    box, _ = audit_scene
    result = report('audit')
    assert result['total_messages'] == 14
    assert result['external_ship_count'] == 5
    assert result['internal_prep_count'] == 7
    assert [r['msg_id'] for r in result['external_samples']] == ['e1', 'e2', 'e3', 'both', 'o1']
    assert [r['msg_id'] for r in result['internal_samples']] == [
        'i1', 'i2', 's2', 's3', 's4', 's5', 's6']
    assert 'both' not in [r['msg_id'] for r in result['internal_samples']]
    assert result['theme_attention'] == {'wood': 4, 'run': 2}
    starts = {m: [r['msg_id'] for r in items] for m, items in result['new_starts_by_month'].items()}
    assert starts == {'2025-05': ['i1', 's2', 's3'], '2025-06': ['s6']}
    assert result['note'] == NOTE
    assert result['date_range'] == {'from': None, 'to': None}
    dumped = json.dumps(result, ensure_ascii=False)
    for noise in ('d1', 'd2', 'p1', 'p2', 'asst'):
        assert noise not in dumped
    text = wm('audit')
    assert text.splitlines()[0] == NOTE
    assert '原话 14 条，交卷线索 5 条，准备线索 7 条。' in text
    assert '主题 wood 命中 4 条。' in text and '主题 run 命中 2 条。' in text
    assert '2025-05 新方向线索 i1' in text


def test_audit_filters_range_theme_and_reports_overdue_and_due(audit_scene):
    box, ids = audit_scene
    full = report('audit')
    assert [r['id'] for r in full['active_bets']] == [ids['bet_a'], ids['bet_b'], ids['bet_c']]
    assert [r['id'] for r in full['overdue_bets']] == [ids['bet_a'], ids['bet_c']]
    assert [(r['days_left'], r['overdue']) for r in full['active_bets']] == [
        (-3, True), (5, False), (-1, True)]
    assert [r['id'] for r in full['paused_freezes']] == [ids['frz_a'], ids['frz_b'], ids['frz_c']]
    assert [r['id'] for r in full['due_freezes']] == [ids['frz_a'], ids['frz_b']]
    by_id = {r['id']: r for r in full['paused_freezes']}
    assert (by_id[ids['frz_a']]['days_left'], by_id[ids['frz_a']]['due']) == (-1, True)
    assert (by_id[ids['frz_b']]['days_left'], by_id[ids['frz_b']]['due']) == (0, True)
    assert (by_id[ids['frz_c']]['days_left'], by_id[ids['frz_c']]['due']) == (3, False)
    assert ids['bet_d'] not in {r['id'] for r in full['active_bets']}
    assert ids['frz_d'] not in by_id and ids['frz_e'] not in by_id

    may = report('audit', '--from', '2025-05-01', '--to', '2025-05-31')
    assert may['date_range'] == {'from': '2025-05-01', 'to': '2025-05-31'}
    assert may['total_messages'] == 12
    assert may['external_ship_count'] == 4 and may['internal_prep_count'] == 6
    assert may['theme_attention'] == {'wood': 3, 'run': 2}
    assert [r['msg_id'] for r in may['internal_samples']] == [
        'i1', 'i2', 's2', 's3', 's4', 's5']
    narrow = report('audit', '--from', '2025-05-10', '--to', '2025-05-12')
    assert narrow['total_messages'] == 3
    assert narrow['external_ship_count'] == 0 and narrow['internal_prep_count'] == 2
    assert narrow['theme_attention'] == {'wood': 2, 'run': 1}
    assert narrow['external_samples'] == []
    assert {m: [r['msg_id'] for r in rs] for m, rs in narrow['new_starts_by_month'].items()} == {
        '2025-05': ['s4', 's5']}

    wood = report('audit', '--theme', 'wood')
    assert wood['total_messages'] == 4
    assert wood['external_ship_count'] == 2 and wood['internal_prep_count'] == 1
    assert [r['msg_id'] for r in wood['external_samples']] == ['e1', 'o1']
    assert [r['msg_id'] for r in wood['internal_samples']] == ['s5']
    assert wood['theme_attention'] == {'wood': 4}
    assert '主题 run' not in wm('audit', '--theme', 'wood')
    wm('theme', 'archive', 'wood')
    assert report('audit', '--theme', 'wood') == wood
    assert report('audit')['theme_attention'] == {'run': 2}
    assert {m: [r['msg_id'] for r in rs] for m, rs in wood['new_starts_by_month'].items()} == {
        '2025-05': ['s5']}
    assert [r['id'] for r in wood['active_bets']] == [ids['bet_a']]
    assert [r['id'] for r in wood['overdue_bets']] == [ids['bet_a']]
    assert [r['id'] for r in wood['paused_freezes']] == [ids['frz_a'], ids['frz_c']]
    assert [r['id'] for r in wood['due_freezes']] == [ids['frz_a']]

    assert '开始日期不能晚于结束日期。' in wm(
        'audit', '--from', '2025-06-01', '--to', '2025-05-01', code=1)
    assert '日期不对，请填写有效日期，格式为 YYYY-MM-DD。' in wm('audit', '--from', 'bad', code=2)
    assert '找不到主题「missing」' in wm('audit', '--theme', 'missing', code=1)


def test_audit_cutoff_excludes_later_records_and_uses_that_day(box):
    import _antiloop as actions
    for offset in (-1, 0, 1):
        created = day(-10 + max(0, offset))
        actions.add_bet(box.data, str(offset), day(-10 + offset), '收到试稿', '未收到', today=created)
        actions.add_freeze(box.data, str(offset), 'pause', day(-10 + offset), today=created)
    actions.add_bet(box.data, '未到期', day(-9), '试稿', '未收到', today=day(-11))
    actions.add_freeze(box.data, '未到期', 'pause', day(-9), today=day(-11))
    assert report('audit')['as_of'] == day(0)
    result = report('audit', '--to', day(-10))
    assert result['as_of'] == day(-10)
    for field in ('active_bets', 'paused_freezes'):
        assert [(r['title'], r['days_left']) for r in result[field]] == [('-1', -1), ('0', 0), ('未到期', 1)]
    assert [r['title'] for r in result['overdue_bets']] == ['-1']
    assert [r['title'] for r in result['due_freezes']] == ['-1', '0']


def test_audit_negation_and_short_code_are_not_shipments(box):
    messages = ['还没投稿，先搭系统', '尚未交卷', '没有发布', '未上线', '别开播', '不要投递', '不想面试',
                'print("已经发布")', 'console.log("已经上线");', 'return "投稿"', '没投稿，但已经上线']
    jsonl(box.data / 'corpus_dedup.jsonl', [event(str(n), day(0), text) for n, text in enumerate(messages)])
    result = report('audit')
    assert result['external_ship_count'] == result['internal_prep_count'] == 1
    assert [r['msg'] for r in result['external_samples']] == [messages[-1]]
    assert [r['msg'] for r in result['internal_samples']] == [messages[0]]


def test_audit_reuses_clean_corpus_and_only_matches_selected_theme(box):
    import _antiloop as actions
    import _common as common
    import _themes as themes
    from unittest.mock import patch
    add_theme('wood', '木工', '木盒')
    add_theme('art', '绘画', '画画')
    jsonl(box.data / 'corpus_dedup.jsonl', [event('a', day(0), '木盒'), event('b', day(0), '画画'),
                                         event('c', day(0), '木盒', role='assistant')])
    wm('theme', 'exclude', '--msg', 'a', '--theme', 'wood')
    wm('theme', 'link', '--msg', 'b', '--theme', 'wood')
    with patch.object(common, 'read_ledger', wraps=common.read_ledger) as read, \
            patch.object(themes, 'classify_messages', wraps=themes.classify_messages) as match:
        assert actions.build_audit_view(box.data)['theme_attention'] == {'wood': 1, 'art': 1}
        assert sum(call.args[0].name == 'corpus_dedup.jsonl' for call in read.call_args_list) == 1
        match.reset_mock()
        assert actions.build_audit_view(box.data, theme_id='wood')['theme_attention'] == {'wood': 1}
        assert [call.args[0]['id'] for call in match.call_args_list] == ['wood']


def test_audit_is_read_only(audit_scene):
    box, _ = audit_scene
    before_data = snapshot(box.data.parent)
    before_project = snapshot(box.project)
    report('audit')
    wm('audit')
    report('audit', '--theme', 'wood')
    wm('audit', '--from', '2025-05-01', '--to', '2025-05-31')
    assert snapshot(box.data.parent) == before_data
    assert snapshot(box.project) == before_project


@pytest.mark.parametrize('target', [
    'user_writebacks.jsonl', 'bets.jsonl', 'freeze_list.jsonl', 'corpus_dedup.jsonl'])
def test_audit_bad_ledger_exits_nonzero(box, target):
    if target == 'user_writebacks.jsonl':
        wm('wb', 'add', '水彩速写先练轮廓', '--topic', 'wood')
    elif target == 'bets.jsonl':
        make_bet(box, '木工接单', '2025-06-01')
    elif target == 'freeze_list.jsonl':
        make_freeze(box, '水彩速写', 'drop')
    else:
        jsonl(box.data / target, [event('m1', '2025-05-02', '今天做木工')])
    path = box.data / target
    before = path.read_bytes() + b'{broken\n'
    path.write_bytes(before)
    output = wm('audit', code=1)
    assert str(path) in output and '第2行有误' in output and '坏行数：1' in output
    assert '账本不完整，无法保证排除旧事实，请先修复' in output
    assert path.read_bytes() == before


# ===== 4. 开新坑前 3 分钟冷静闸门（wm.py gate）=====

def test_gate_pack_contents_and_read_only(box):
    add_theme('wood', '木工练习', '木工')
    bet_a = make_bet(box, '木工接单', day(10), win='3笔付费', stop='30天0成交',
                     first_ship='上架样品', theme='wood')
    bet_b = make_bet(box, '水彩接单', day(-2), win='3张头像单', stop='30天0单')
    bet_c = make_bet(box, '吉他弹唱', day(-8))
    wm('bet', 'settle', bet_c, 'drop', '--result', '没有成交')
    frz_p = make_freeze(box, '吉他自学', 'pause', day(5), theme='wood')
    frz_d = make_freeze(box, '手账排版', 'drop', reason='不做了')
    frz_w = make_freeze(box, '临时想法', 'pause', day(9))
    wm('freeze', 'wake', frz_w, '--reason', '提前试水')
    frz_pd = make_freeze(box, '旧计划', 'pause', day(6))
    wm('freeze', 'drop', frz_pd, '--reason', '彻底放弃')

    wm('promise', 'add', '整理木工图纸', '--global', '--date', '2025-05-01', '--ref', '宠物摄影之外的私事')
    wm('promise', 'add', '联系宠物摄影客户', '--global', '--ref', '私人联系方式')
    wm('promise', 'add', '租镜头', '--proj', 'demo/宠物摄影')
    wm('promise', 'drop', '租镜头')
    wm('promise', 'add', '宠物摄影已完成', '--global')
    wm('promise', 'done', '宠物摄影已完成')
    wm('promise', 'add', '买水彩颜料', '--global')
    wm('promise', 'drop', '买水彩颜料')
    wm('promise', 'add', '跑步打卡', '--global')
    wm('promise', 'done', '跑步打卡')
    wm('promise', 'add', '做木盒样品', '--date', '2025-05-02')
    wm('promise', 'add', '看教程')
    wm('promise', 'done', '看教程')
    wm('promise', 'add', '换工具')
    wm('promise', 'drop', '换工具')

    jsonl(box.data / 'corpus_dedup.jsonl', [
        event('private', day(-80), '想做个私人日记本'),
        event('hist1', day(-6), '想做个宠物摄影账号'),
        event('hist2', day(-4), '水彩速写先试一张'),
        event('noise1', day(-3),
              '[T3 Code: the agent in T3 thread "t" sent this message, not the user.]\n\n'
              '新想法做宠物摄影账号水彩'),
        event('noise2', day(-3), 'Delegated task node:abc [completed]: 宠物摄影新想法水彩'),
        event('paste1', day(-2), '```python\nprint("宠物摄影水彩")\n```'),
    ])
    before_data = snapshot(box.data.parent)
    before_project = snapshot(box.project)

    result = report('gate', '宠物摄影')
    assert result['idea'] == '宠物摄影'
    assert result['note'] == NOTE
    assert result['bet_command_template'] == BET_TEMPLATE
    assert [r['id'] for r in result['active_bets']] == [bet_a, bet_b]
    assert [(r['days_left'], r['overdue']) for r in result['active_bets']] == [
        (10, False), (-2, True)]
    assert bet_c not in [r['id'] for r in result['active_bets']]
    assert [r['id'] for r in result['paused_freezes']] == [frz_p]
    assert [r['id'] for r in result['dropped_freezes']] == [frz_d, frz_pd]
    visible_freezes = [r['id'] for r in result['paused_freezes'] + result['dropped_freezes']]
    assert frz_w not in visible_freezes
    assert [r['msg_id'] for r in result['history_samples']] == ['hist1']
    hist = result['history_samples'][0]
    assert hist['date'] == day(-6) and hist['msg'] == '想做个宠物摄影账号'
    assert hist['msg_id'] == 'hist1' and hist['agent'] == 'codex' and hist['sid'] == 's-hist1'
    assert [(p['_scope'], p['text'], p['status']) for p in result['promises']] == [
        ('global', '联系宠物摄影客户', 'open'), ('project', '租镜头', 'dropped')]
    assert result['other_starts_count'] == 1 and result['other_open_promises_count'] == 2
    private = ('私人日记本', '整理木工图纸', '买水彩颜料', '做木盒样品', '换工具',
               '宠物摄影之外的私事', '私人联系方式', '宠物摄影已完成', 's-private')
    assert not any(word in json.dumps(result, ensure_ascii=False) for word in private)

    keyword_result = report('gate', '宠物摄影', '--keywords', '水彩')
    assert [r['msg_id'] for r in keyword_result['history_samples']] == ['hist1', 'hist2']
    assert [r['text'] for r in keyword_result['promises']] == ['联系宠物摄影客户', '买水彩颜料', '租镜头']
    dumped = json.dumps(keyword_result, ensure_ascii=False)
    for noise in ('noise1', 'noise2', 'paste1'):
        assert noise not in dumped

    text = wm('gate', '宠物摄影')
    assert text.splitlines()[0] == NOTE
    assert '准备新开： 宠物摄影' in text
    assert '决定开工的话，先填好这张验真卡：' in text
    assert 'bet add "方向名" --deadline YYYY-MM-DD' in text
    assert '--first-ship "第一次交卷要做什么"' in text
    assert '待结算' in text and '已暂停' in text and '已放弃' in text and '已超期' in text
    assert '未完成 联系宠物摄影客户' in text and '已放弃 租镜头' in text
    assert not any(word in text for word in private)
    assert '旧话' in text and 'hist1' in text
    assert snapshot(box.data.parent) == before_data
    assert snapshot(box.project) == before_project


def test_gate_template_executes_with_placeholders_replaced(box):
    template = report('gate', '拍照')['bet_command_template']
    assert template == BET_TEMPLATE and not any(c in template for c in '\r\n\\')
    filled = (template.replace('方向名', '试拍 木盒').replace('YYYY-MM-DD', day(7))
              .replace('过线硬结果', '交付 3 张').replace('撤退硬结果', '没有订单')
              .replace('第一次交卷要做什么', '发出样片'))
    commands = [[sys.executable, *shlex.split(filled)[1:]]]
    for shell, flags in [('bash', ['-c']), ('pwsh', ['-NoProfile', '-Command'])]:
        executable = shutil.which(shell)
        # Windows 的 System32/bash.exe 是 WSL 启动器，不是 Git Bash。
        if executable and 'system32\\bash.exe' not in executable.lower() and shutil.which('python'):
            commands.append([executable, *flags, filled])
    for cmd in commands:
        subprocess.run(cmd, cwd=SCRIPTS.parent, check=True, timeout=30)
    actual = rows(bet_file(box))
    assert len(actual) == len(commands)
    assert all((r['title'], r['deadline'], r['win_criteria'], r['stop_criteria'], r['first_ship']) ==
               ('试拍 木盒', day(7), '交付 3 张', '没有订单', '发出样片') for r in actual)


def test_gate_matches_words_not_accidental_substrings(box):
    jsonl(box.data / 'corpus_dedup.jsonl', [event('a', day(-2), '想做 carton 包装'),
                                         event('b', day(-1), '想做 ART 插画')])
    jsonl(box.data / 'promises.jsonl', [dict(text='carton', status='open'), dict(text='交 ART 样稿', status='open')])
    result = report('gate', 'art')
    assert [r['msg_id'] for r in result['history_samples']] == ['b']
    assert [p['text'] for p in result['promises']] == ['交 ART 样稿']
    assert result['other_open_promises_count'] == result['other_starts_count'] == 1


def test_gate_keyword_and_month_filters(box):
    jsonl(box.data / 'corpus_dedup.jsonl', [
        event('kw1', day(-3), '想了解摄影器材租赁'),
        event('kw2', day(-4), '最近在练吉他把位'),
        event('old', day(-400), '继续做摄影号内容'),
        event('recent', day(-5), '更新摄影号头像'),
    ])
    before_data = snapshot(box.data.parent)
    before_project = snapshot(box.project)

    assert report('gate', '街头速写')['history_samples'] == []
    assert [r['msg_id'] for r in report(
        'gate', '街头速写', '--keywords', '器材')['history_samples']] == ['kw1']
    assert [r['msg_id'] for r in report(
        'gate', '街头速写', '--keywords', '器材，无关')['history_samples']] == ['kw1']
    assert report('gate', '街头速写', '--keywords', '无关')['history_samples'] == []

    default = report('gate', '摄影号')
    assert [r['msg_id'] for r in default['history_samples']] == ['recent']
    assert default['history_samples'][0]['date'] == day(-5)
    two_years = report('gate', '摄影号', '--months', '24')
    assert [r['msg_id'] for r in two_years['history_samples']] == ['old', 'recent']
    assert [r['date'] for r in two_years['history_samples']] == [day(-400), day(-5)]
    one_month = report('gate', '摄影号', '--months', '1')
    assert [r['msg_id'] for r in one_month['history_samples']] == ['recent']

    assert '回看月数必须为正整数。' in wm('gate', '摄影号', '--months', '0', code=1)
    assert '回看月数必须为正整数。' in wm('gate', '摄影号', '--months', '-2', code=1)
    assert '参数不对' in wm('gate', '摄影号', '--months', 'abc', code=2)
    assert '回看月数太大。' in wm('gate', '摄影号', '--months', '99999', code=1)
    assert '新方向不能为空。' in wm('gate', '', code=1)
    assert snapshot(box.data.parent) == before_data
    assert snapshot(box.project) == before_project


@pytest.mark.parametrize('target', [
    'bets.jsonl', 'freeze_list.jsonl', 'corpus_dedup.jsonl',
    'promises.jsonl', 'project-promises.jsonl'])
def test_gate_bad_ledger_exits_nonzero(box, target):
    if target == 'bets.jsonl':
        make_bet(box, '木工接单', '2025-06-01')
        path = box.data / 'bets.jsonl'
    elif target == 'freeze_list.jsonl':
        make_freeze(box, '水彩速写', 'drop')
        path = box.data / 'freeze_list.jsonl'
    elif target == 'corpus_dedup.jsonl':
        jsonl(box.data / 'corpus_dedup.jsonl', [event('m1', day(-2), '想开新坑做宠物摄影')])
        path = box.data / 'corpus_dedup.jsonl'
    elif target == 'promises.jsonl':
        path = box.data / 'promises.jsonl'
        jsonl(path, [dict(date='2025-05-01', text='整理图纸', status='open')])
    else:
        path = box.project / '.wordmirror/promises.jsonl'
        jsonl(path, [dict(date='2025-05-01', text='整理图纸', status='open')])
    before = path.read_bytes() + b'{broken\n'
    path.write_bytes(before)
    output = wm('gate', '宠物摄影', '--json', code=1)
    assert str(path) in output and '第2行有误' in output and '坏行数：1' in output
    assert '账本不完整，无法保证排除旧事实，请先修复' in output
    assert path.read_bytes() == before


# ===== 5. 自检门禁对第四期账本的校验（self_check.py）=====

def test_self_check_strict_accepts_stage4_ledgers(ready):
    wm('freeze', 'add', '水彩速写', '--mode', 'pause', '--until', '2026-06-01',
       '--reason', '先做木工', '--note', '先画三张样稿')
    frz2 = make_freeze(ready, '吉他自学', 'pause', '2026-06-02')
    wm('freeze', 'wake', frz2, '--reason', '到期了')
    make_freeze(ready, '手账排版', 'drop', reason='不做了')
    frz4 = make_freeze(ready, '旧计划', 'pause', '2026-06-03')
    wm('freeze', 'drop', frz4, '--reason', '彻底放弃')

    make_bet(ready, '木工接单', '2026-07-01', win='3笔付费', stop='30天0成交',
             first_ship='上架样品')
    for outcome in ('continue', 'pivot', 'drop'):
        bid = make_bet(ready, '方向-' + outcome, '2026-07-02')
        wm('bet', 'settle', bid, outcome, '--result', '真实成绩单-' + outcome, '--date', day(0))

    output = run('self_check', '--strict')
    assert '严格模式通过' in output
    ledger_line = next(line for line in output.splitlines() if '账本行合法' in line)
    assert ledger_line.strip().startswith('✓') and '全部合法' in ledger_line


def test_self_check_strict_rejects_invalid_stage4_ledgers(ready):
    wm('freeze', 'add', '水彩速写', '--mode', 'pause', '--until', '2026-06-01')
    make_bet(ready, '木工接单', '2026-07-01')
    freeze_path = ready.data / 'freeze_list.jsonl'
    bet_path = ready.data / 'bets.jsonl'
    frz, = rows(freeze_path)
    bet, = rows(bet_path)
    valid_f, valid_b = [frz], [bet]

    def check_bad(freeze_rows, bet_rows, message):
        jsonl(freeze_path, freeze_rows)
        jsonl(bet_path, bet_rows)
        output = run('self_check', '--strict', code=1)
        assert message in output

    check_bad([frz, dict(frz)], valid_b, '编号重复：' + frz['id'])
    check_bad(valid_f, [bet, dict(bet)], '编号重复：' + bet['id'])
    check_bad([dict(frz, until='')], valid_b, '暂停时请填写有效的解封日期 --until YYYY-MM-DD。')
    check_bad([dict(frz, until='2025-02-30')], valid_b,
              '暂停时请填写有效的解封日期 --until YYYY-MM-DD。')
    check_bad([dict(frz, mode='drop', status='dropped', until='2026-06-01')], valid_b,
              '放弃时请留空解封日期 until。')
    check_bad([dict(frz, mode='later')], valid_b, '停工方式 mode 只能是 pause 或 drop。')
    check_bad([dict(frz, status='active')], valid_b, '状态 status 只能是：paused、dropped、woken')
    check_bad(valid_f, [dict(bet, status='paused')],
              '状态 status 只能是：active、continue、pivot、dropped')
    check_bad(valid_f, [dict(bet, deadline='2025-13-01')],
              '请填写有效的截止日期 --deadline YYYY-MM-DD。')
    check_bad(valid_f, [dict(bet, win_criteria='')], '过线条件 win_criteria不能为空。')
    check_bad(valid_f, [dict(bet, stop_criteria='   ')], '撤退条件 stop_criteria不能为空。')
    missing_win = dict(bet)
    missing_win.pop('win_criteria')
    check_bad(valid_f, [missing_win], '过线条件 win_criteria不能为空。')
    missing_stop = dict(bet)
    missing_stop.pop('stop_criteria')
    check_bad(valid_f, [missing_stop], '撤退条件 stop_criteria不能为空。')

    jsonl(bet_path, valid_b)
    freeze_path.write_bytes(json.dumps(frz, ensure_ascii=False).encode('utf-8') + b'\n{broken\n')
    output = run('self_check', '--strict', code=1)
    assert 'freeze_list.jsonl 第2行有误' in output and '坏行数：1' in output
    jsonl(freeze_path, valid_f)
    bet_path.write_bytes(json.dumps(bet, ensure_ascii=False).encode('utf-8') + b'\n{broken\n')
    output = run('self_check', '--strict', code=1)
    assert 'bets.jsonl 第2行有误' in output and '坏行数：1' in output

    jsonl(freeze_path, valid_f)
    jsonl(bet_path, valid_b)
    assert '严格模式通过' in run('self_check', '--strict')


@pytest.mark.parametrize('ledger,patch,field', [
    ('freeze', None, 'JSON 对象'), ('bet', None, 'JSON 对象'),
    ('freeze', {'id': '  '}, 'id'), ('bet', {'id': []}, 'id'),
    ('freeze', {'title': '  '}, 'title'), ('bet', {'title': 42}, 'title'),
    ('freeze', {'created_at': '2025-02-29'}, 'created_at'), ('bet', {'created_at': None}, 'created_at'),
    ('freeze', {'updated_at': '20250501'}, 'updated_at'),
    ('freeze', {'early_wake': 'false'}, 'early_wake'), ('freeze', {'early_wake': 0}, 'early_wake'),
    ('freeze', {'early_wake': True}, 'early_wake'),
    ('freeze', {'wake_date': '2025-01-01'}, 'wake_date'),
    ('freeze', {'status': 'woken', 'wake_date': ''}, 'wake_date'),
    ('freeze', {'status': 'dropped', 'wake_date': '2025-02-30'}, 'wake_date'),
    ('freeze', {'mode': 'drop', 'until': '', 'status': 'paused'}, 'paused'),
    ('freeze', {'mode': 'drop', 'status': 'dropped'}, 'until'),
    ('freeze', {'status': 'dropped', 'until': ''}, 'until'),
    ('bet', {'settled_at': '2025-01-01'}, 'settled_at'), ('bet', {'result': '提前写了结果'}, 'result'),
    ('bet', {'status': 'continue', 'settled_at': '2025-02-30', 'result': '交卷'}, 'settled_at'),
    ('bet', {'status': 'pivot', 'settled_at': '', 'result': '改方向'}, 'settled_at'),
    ('bet', {'status': 'dropped', 'settled_at': '2025-01-01', 'result': '  '}, 'result'),
    ('bet', {'status': 'continue', 'settled_at': '2025-01-01', 'result': 1}, 'result'),
    ('bet', {'deadline': '2025-02-29'}, 'deadline'), ('bet', {'stop_criteria': []}, 'stop_criteria'),
    ('bet', {'win_criteria': '  '}, 'win_criteria'),
])
def test_bad_fields_block_self_check_append_and_update(box, ledger, patch, field):
    import _antiloop as actions
    if ledger == 'freeze':
        path = freeze_file(box)
        good = actions.add_freeze(box.data, '试做', 'pause', day(5))
        add = ('freeze', 'add', '新方向', '--mode', 'drop')
        update = ('freeze', 'wake', good['id'])
    else:
        path = bet_file(box)
        good = actions.add_bet(box.data, '试做', day(5), '交付', '未交付')
        add = ('bet', 'add', '新方向', '--deadline', day(1), '--win', '成功', '--stop', '失败')
        update = ('bet', 'settle', good['id'], 'continue', '--result', '交付')
    bad = [] if patch is None else {**good, 'id': 'bad', **patch}
    jsonl(path, [good, bad])
    before = path.read_bytes()
    output = run('self_check', '--strict', code=1)
    line = next(s for s in output.splitlines() if '账本行合法' in s)
    assert line.strip().startswith('✗') and path.name + ' 第2行有误' in line and field in line
    for args in [add, update]:
        error = wm(*args, code=1)
        assert path.name in error and field in error and 'Traceback' not in error
        assert path.read_bytes() == before and not list(box.data.glob('*.lock'))


def test_update_validates_changed_rows_before_replace(box):
    import _antiloop as actions
    bid = make_bet(box, '试做', day(3))
    before = bet_file(box).read_bytes()
    with pytest.raises(ValueError, match='settled_at'):
        actions._update(box.data, actions.BETS, bid, lambda row: row.update(status='continue'))
    assert bet_file(box).read_bytes() == before


@pytest.mark.parametrize('name,bad,field', [
    ('corpus_dedup.jsonl', {'msg': 123}, 'msg'), ('corpus_dedup.jsonl', [], 'JSON 对象'),
    ('user_writebacks.jsonl', {'id': []}, 'id'), ('user_writebacks.jsonl', {'msg': None}, 'msg'),
    ('promises.jsonl', {'status': 'oops'}, 'status'), ('promises.jsonl', {'status': []}, 'status'),
    ('promises.jsonl', {'text': '无状态承诺'}, 'status'), ('promises.jsonl', None, 'JSON 对象'),
])
def test_bad_sources_are_reported_with_physical_line(box, name, bad, field):
    add_theme('wood', '木工', '木工')
    path = box.data / name
    jsonl(path, [dict(msg='木工', status='open', date=day(0)), bad])
    before = b'\n' + path.read_bytes()
    path.write_bytes(before)
    for args in [('audit',), ('gate', '木工'), ('theme', 'view', 'wood')]:
        error = wm(*args, '--json', code=1)
        assert name + ' 第3行有误' in error and field in error and 'Traceback' not in error
    output = run('self_check', '--strict', code=1)
    assert 'Traceback' not in output
    line = next(s for s in output.splitlines() if '账本行合法' in s)
    assert line.strip().startswith('✗') and name + ' 第3行有误' in line and field in line
    assert path.read_bytes() == before


def test_self_check_reports_all_tracked_private_files(box):
    names = ['user_writebacks.jsonl', 'themes.json', 'theme_links.jsonl', 'freeze_list.jsonl', 'bets.jsonl']
    box.data.mkdir(parents=True)
    for name in names:
        (box.data / name).touch()
    dump(box.data / 'themes.json', {'version': 1, 'themes': []})
    subprocess.run(['git', 'init', '-q'], cwd=box.data, check=True)
    for group in [names[1:], names[:1]]:
        subprocess.run(['git', 'add', '-f', '--', *group], cwd=box.data, check=True)
        output = run('self_check', code=1)
        line = next(s for s in output.splitlines() if '写回文件未进 git' in s)
        assert line.strip().startswith('✗') and all(name in line for name in group)
        assert ('user_writebacks.jsonl' in line) == (group == names[:1])


def test_self_check_dev_mode_passes_and_is_clean(box):
    output = run('self_check', '--mode', 'dev')
    assert '0 失败' in output and '出厂静态检查通过' in output
    assert 'skill 包结构' in output and '标准结构完整' in output
    assert not box.data.exists()
    assert not any(box.project.iterdir())


# ===== 6. 端到端反空转完整生命周期 =====

def test_stage4_antiloop_end_to_end_lifecycle(box):
    t0 = today()
    home_before = snapshot(box.home)
    project_before = snapshot(box.project)

    add_theme('wood', '木工练习', '木工,木盒')
    add_theme('paint', '水彩速写', '水彩')
    add_theme('guitar', '吉他自学', '吉他')

    def scene_day(offset):
        return (t0 + dt.timedelta(days=offset)).isoformat()

    bet_id = make_bet(box, '木工接单', scene_day(-2), win='完成3个木盒并收到3笔付费',
                      stop='30天内没有成交', first_ship='本周上架3个木盒照片', theme='wood')
    frz1 = make_freeze(box, '水彩速写接单', 'pause', scene_day(-1), reason='先把木工接单跑通',
                       theme='paint', note='先画三张样稿')
    frz2 = make_freeze(box, '吉他弹唱视频', 'pause', scene_day(5), reason='等木工结算后再开',
                       theme='guitar', note='录一首完整弹唱')

    wm('promise', 'add', '整理木盒图纸', '--global', '--date', scene_day(-40))
    wm('promise', 'add', '买水彩颜料', '--global')
    wm('promise', 'drop', '买水彩颜料')

    jsonl(box.data / 'corpus_dedup.jsonl', [
        event('msg1', scene_day(-40), '考完木工模考了，成绩不错'),
        event('msg2', scene_day(-35), '木工接单页上线了，发布完成'),
        event('msg3', scene_day(-30), '重新制定计划，先建系统'),
        event('msg4', scene_day(-25), '研究一下选工具'),
        event('msg5', scene_day(-10), '冒出个新想法，想开新坑做吉他弹唱视频'),
        event('dispatch1', scene_day(-5),
              '[T3 Code: the agent in T3 thread "t" sent this message, not the user.]\n\n'
              '考完木工模考，新想法开新坑做吉他弹唱'),
    ])

    before_read = snapshot(box.data.parent)
    audit1 = report('audit')
    assert audit1['total_messages'] == 5
    assert audit1['external_ship_count'] == 2 and audit1['internal_prep_count'] == 3
    assert audit1['theme_attention'] == {'wood': 2, 'paint': 0, 'guitar': 1}
    assert [r['id'] for r in audit1['active_bets']] == [bet_id]
    assert [(r['days_left'], r['overdue']) for r in audit1['active_bets']] == [(-2, True)]
    assert [r['id'] for r in audit1['overdue_bets']] == [bet_id]
    assert [r['id'] for r in audit1['paused_freezes']] == [frz1, frz2]
    assert [r['id'] for r in audit1['due_freezes']] == [frz1]
    assert audit1['note'] == NOTE
    starts = [r['msg_id'] for items in audit1['new_starts_by_month'].values() for r in items]
    assert starts == ['msg3', 'msg5']
    for row in audit1['external_samples'] + audit1['internal_samples']:
        assert row['msg_id'] != 'dispatch1'

    gate1 = report('gate', '吉他弹唱视频')
    assert [r['id'] for r in gate1['active_bets']] == [bet_id]
    assert [r['id'] for r in gate1['paused_freezes']] == [frz1, frz2]
    assert gate1['dropped_freezes'] == []
    hist_ids = [r['msg_id'] for r in gate1['history_samples']]
    assert hist_ids == ['msg5']
    assert gate1['other_starts_count'] == 1
    msg5 = next(r for r in gate1['history_samples'] if r['msg_id'] == 'msg5')
    assert msg5['date'] == scene_day(-10)
    assert msg5['msg'] == '冒出个新想法，想开新坑做吉他弹唱视频'
    assert gate1['promises'] == [] and gate1['other_open_promises_count'] == 1
    assert gate1['bet_command_template'] == BET_TEMPLATE
    assert gate1['note'] == NOTE
    assert snapshot(box.data.parent) == before_read
    assert snapshot(box.project) == project_before

    wm('bet', 'settle', bet_id, 'continue', '--result', '完成3个木盒，收到3笔付费',
       '--date', t0.isoformat())
    wm('freeze', 'wake', frz1, '--reason', '木工接单已收到付费，腾出时间画水彩')
    output = wm('freeze', 'wake', frz2, '--reason', '提前想录一首')
    assert '提前解封' in output

    assert report('bet', 'list') == []
    settled = report('bet', 'list', '--all')
    assert len(settled) == 1 and settled[0]['id'] == bet_id
    assert (settled[0]['status'], settled[0]['result'], settled[0]['settled_at']) == (
        'continue', '完成3个木盒，收到3笔付费', t0.isoformat())
    assert report('freeze', 'list') == []
    woken = report('freeze', 'list', '--all')
    assert [r['id'] for r in woken] == [frz1, frz2]
    assert [r['status'] for r in woken] == ['woken', 'woken']
    assert [r['early_wake'] for r in woken] == [False, True]
    assert all(r['note'] for r in woken)
    assert len(rows(freeze_file(box))) == 2

    audit2 = report('audit')
    assert audit2['active_bets'] == [] and audit2['overdue_bets'] == []
    assert audit2['paused_freezes'] == [] and audit2['due_freezes'] == []
    assert audit2['total_messages'] == 5 and audit2['external_ship_count'] == 2
    assert audit2['internal_prep_count'] == 3
    assert audit2['theme_attention'] == {'wood': 2, 'paint': 0, 'guitar': 1}

    gate2 = report('gate', '吉他弹唱视频')
    assert gate2['active_bets'] == [] and gate2['paused_freezes'] == []
    assert gate2['dropped_freezes'] == []
    assert 'msg5' in [r['msg_id'] for r in gate2['history_samples']]

    assert snapshot(box.home) == home_before
    assert snapshot(box.project) == project_before
    assert sorted(p.name for p in box.data.iterdir()) == [
        'bets.jsonl', 'corpus_dedup.jsonl', 'freeze_list.jsonl', 'promises.jsonl', 'themes.json']
    assert len(rows(box.data / 'bets.jsonl')) == 1
    assert len(rows(box.data / 'freeze_list.jsonl')) == 2
    assert len(rows(box.data / 'promises.jsonl')) == 2
    assert len(rows(box.data / 'corpus_dedup.jsonl')) == 6
