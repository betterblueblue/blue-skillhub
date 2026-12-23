# -*- coding: utf-8 -*-
"""年度朋友长信底料包回归测试：全部使用临时目录里的虚构数据，不碰真实数据目录。"""
import datetime as dt
import json
import time
from pathlib import Path
from types import SimpleNamespace

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'


@pytest.fixture
def store(tmp_path, monkeypatch):
    home = tmp_path / 'store'
    data = home / 'data'
    data.mkdir(parents=True)
    # 把数据目录指向临时目录，防止导入 _common 时去探测真实 ~/.wordmirror。
    monkeypatch.setenv('WORD_MIRROR_HOME', str(home))
    monkeypatch.setenv('PYTHONDONTWRITEBYTECODE', '1')
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import _letter_pack as lp
    return SimpleNamespace(home=home, data=data, lp=lp, root=tmp_path)


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')


def msg(text, date, agent='codex', sid='s1', msg_id='u_1', proj='proj-a', **fields):
    row = dict(msg=text, date=date, agent=agent, sid=sid, proj=proj, msg_id=msg_id)
    row.update(fields)
    return row


def dump_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def snapshot(home):
    return {str(p.relative_to(home)): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in Path(home).rglob('*') if p.is_file()}


# ===== 参数与日期范围 =====

def test_range_validation_and_modes(store):
    lp = store.lp
    write_jsonl(store.data / 'user_messages.jsonl', [
        msg('今天天气不错，出去走走。', '2024-12-31', msg_id='u_old'),
        msg('今天把计划理了一遍，感觉还行。', '2025-03-01', msg_id='u_a'),
        msg('明天继续整理资料，慢慢来。', '2025-04-01', msg_id='u_b'),
    ])
    bad_cases = [
        dict(year=2025, date_from='2025-01-01'),
        dict(year='2025', date_to='2025-12-31'),
        dict(year=2025, date_from='2025-01-01', date_to='2025-01-02'),
        dict(year=25), dict(year='25'), dict(year='abcd'), dict(year=True), dict(year=[2025]),
        dict(date_from='2025-02-30'), dict(date_from='2025/01/01'), dict(date_to='20250101'),
        dict(date_from='2025-05-02', date_to='2025-05-01'), dict(as_of='不是日期'),
    ]
    for kwargs in bad_cases:
        with pytest.raises(ValueError):
            lp.build_letter_pack(store.home, **kwargs)

    expected = {'mode': 'year', 'year': 2025, 'from': '2025-01-01', 'to': '2025-12-31'}
    year_pack = lp.build_letter_pack(store.home, year=2025)
    assert year_pack['range'] == expected
    assert lp.build_letter_pack(store.home, year='2025')['range'] == expected
    assert year_pack['coverage']['total_messages'] == 2
    assert lp.build_letter_pack(store.home, year=2024)['coverage']['total_messages'] == 1
    assert lp.build_letter_pack(store.home)['range'] == {
        'mode': 'all', 'year': None, 'from': None, 'to': None}
    assert lp.build_letter_pack(store.home)['coverage']['total_messages'] == 3
    custom = lp.build_letter_pack(store.home, date_from='2025-03-01', date_to='2025-03-31')
    assert custom['range'] == {'mode': 'custom', 'year': None, 'from': '2025-03-01', 'to': '2025-03-31'}
    assert custom['coverage']['total_messages'] == 1
    from_only = lp.build_letter_pack(store.home, date_from='2025-04-01')
    assert from_only['coverage']['total_messages'] == 1
    assert from_only['range'] == {'mode': 'custom', 'year': None, 'from': '2025-04-01', 'to': None}
    to_only = lp.build_letter_pack(store.home, date_to='2025-03-31')
    assert to_only['coverage']['total_messages'] == 2
    assert lp.build_letter_pack(store.home, as_of='2025-03-15')['coverage']['total_messages'] == 2
    assert lp.build_letter_pack(store.home, date_from='2025-01-01',
                                as_of='2025-03-15')['coverage']['total_messages'] == 1
    assert lp.build_letter_pack(store.home, as_of=dt.date(2025, 3, 15))['as_of'] == '2025-03-15'
    # 空目录也能生成完整结构
    empty = store.root / 'empty-store'
    (empty / 'data').mkdir(parents=True)
    pack = lp.build_letter_pack(empty)
    assert pack['coverage']['total_messages'] == 0 and pack['coverage']['start'] is None
    assert pack['moments'] == {k: [] for k in lp.MOMENTS_GROUPS}
    assert isinstance(lp.format_letter_pack_text(pack), str)


# ===== 覆盖、安静间隔、缺失月份 =====

def test_coverage_gaps_and_missing_months(store):
    lp = store.lp
    rows = [
        msg('今天开始整理方案，先列个大纲。', '2025-01-10', sid='s1', msg_id='u_1',
            ts='2025-01-10T09:00:00+08:00', date_confidence='exact', seq=1),
        msg('大纲第二部分再补一点。', '2025-01-10', sid='s1', msg_id='u_2',
            ts='2025-01-10T10:00:00+08:00', date_confidence='exact', seq=2),
        msg('今天换个工具试试看效果。', '2025-01-14', agent='claude-code', sid='s2', msg_id='u_3'),
        msg('方案又改了一版，先记录第一条。', '2025-02-05', sid='s1', msg_id='u_4',
            ts='2025-02-05T08:00:00+08:00', date_confidence='exact', seq=3),
        msg('第二条把细节补充完整。', '2025-02-05', sid='s1', msg_id='u_5',
            ts='2025-02-05T21:00:00+08:00', date_confidence='exact', seq=4),
        msg('换个工具继续看这份方案。', '2025-02-20', agent='claude-code', sid='s2', msg_id='u_6'),
        msg('最后一条收个尾，等下次再聊。', '2025-03-01', sid='s1', msg_id='u_7'),
        msg('四月这条不该出现在三月截止的统计里。', '2025-04-02', sid='s1', msg_id='u_8'),
    ]
    write_jsonl(store.data / 'user_messages.jsonl', rows)
    pack = lp.build_letter_pack(store.home, year=2025, as_of='2025-03-31')
    cov = pack['coverage']
    assert (cov['start'], cov['end']) == ('2025-01-10', '2025-03-01')
    assert cov['span_days'] == 51
    assert cov['active_days'] == 5
    assert cov['total_messages'] == 7
    assert cov['total_sessions'] == 2
    assert cov['tools'] == [
        {'tool': 'codex', 'messages': 5, 'active_days': 3, 'share_pct': 71.4},
        {'tool': 'claude-code', 'messages': 2, 'active_days': 2, 'share_pct': 28.6},
    ]
    # as_of 在 3 月底，缺失月份只算到 3 月：1、2、3 月都有消息
    assert cov['missing_months'] == []
    gaps = cov['quiet_gaps']
    assert [(g['start'], g['end'], g['days']) for g in gaps] == [
        ('2025-01-15', '2025-02-04', 21),
        ('2025-02-06', '2025-02-19', 14),
        ('2025-02-21', '2025-02-28', 8),
    ]
    assert gaps[0]['before_date'] == '2025-01-14' and gaps[0]['after_date'] == '2025-02-05'
    assert gaps[0]['before_hint'] == '今天换个工具试试看效果。'
    assert gaps[0]['after_hint'] == '方案又改了一版，先记录第一条。'
    assert gaps[1]['before_hint'] == '第二条把细节补充完整。'
    assert gaps[1]['after_hint'] == '换个工具继续看这份方案。'
    assert gaps[2]['after_hint'] == '最后一条收个尾，等下次再聊。'
    assert set(gaps[0]) == {'start', 'end', 'days', 'before_date', 'after_date', 'before_hint', 'after_hint'}
    assert '休息' not in json.dumps(cov, ensure_ascii=False) and '低谷' not in json.dumps(cov, ensure_ascii=False)

    # 不加 as_of 时四月有消息；用 6 月底截止时 4-6 月都空
    full = lp.build_letter_pack(store.home, year=2025)
    assert full['coverage']['missing_months'] == [f'2025-{m:02d}' for m in range(5, 13)]
    mid = lp.build_letter_pack(store.home, year=2025, as_of='2025-06-30')
    assert mid['coverage']['missing_months'] == ['2025-05', '2025-06']
    assert mid['coverage']['total_messages'] == 8


def test_monthly_top_three_tools(store):
    lp = store.lp
    rows = []
    for i in range(4):
        rows.append(msg(f'这个月第一条记录{i}，慢慢理清楚。', '2025-05-01', agent='codex', sid='a', msg_id=f'u_a{i}'))
    for i in range(3):
        rows.append(msg(f'换个工具记录一下想法{i}，先写下来。', '2025-05-02', agent='claude-code', sid='b', msg_id=f'u_b{i}'))
    for i in range(2):
        rows.append(msg(f'第三个工具也留下一条{i}，方便回头翻。', '2025-05-03', agent='cursor', sid='c', msg_id=f'u_c{i}'))
    rows.append(msg('第四个工具只出现一次，看看排名。', '2025-05-04', agent='pi', sid='d', msg_id='u_d0'))
    write_jsonl(store.data / 'user_messages.jsonl', rows)
    monthly = lp.build_letter_pack(store.home, year=2025)['rhythm']['monthly_tools']
    assert len(monthly) == 1
    entry = monthly[0]
    assert entry['month'] == '2025-05' and entry['messages'] == 10
    assert entry['top_tools'] == [
        {'tool': 'codex', 'messages': 4},
        {'tool': 'claude-code', 'messages': 3},
        {'tool': 'cursor', 'messages': 2},
    ]


# ===== 作息节奏与时间戳 =====

def test_rhythm_timestamps_weekend_and_night(store, monkeypatch):
    lp = store.lp
    tz = dt.timezone(dt.timedelta(hours=8))
    monkeypatch.setattr(lp, 'LOCAL_TZ', tz)
    early_sec = int(dt.datetime(2025, 3, 4, 2, 15, tzinfo=tz).timestamp())
    early_ms = int(dt.datetime(2025, 3, 8, 5, 30, tzinfo=tz).timestamp() * 1000)
    rows = [
        # 周六 23:30 本地：深夜
        msg('周六晚上还在这里改方案，越改越精神。', '2025-03-01', msg_id='u_1',
            ts='2025-03-01T23:30:00+08:00', date_confidence='exact', seq=1),
        # UTC 16:30 = 东八区次日 00:30：算到 3 月 2 日的深夜
        msg('凌晨零点还在核对细节，终于记住这一段。', '2025-03-02', msg_id='u_2',
            ts='2025-03-01T16:30:00Z', date_confidence='exact', seq=2),
        # 秒级时间戳：3 月 4 日 02:15 凌晨
        msg('凌晨两点多突然想到一个漏洞，赶紧记下来。', '2025-03-04', msg_id='u_3',
            ts=early_sec, date_confidence='exact', seq=3),
        # 毫秒时间戳：3 月 8 日 05:30 凌晨
        msg('天快亮了还在看资料，眼睛有点酸。', '2025-03-08', msg_id='u_4',
            ts=early_ms, date_confidence='exact', seq=4),
        # 不带时区的本地时间：中午，不算深夜或凌晨
        msg('中午回来继续看方案，顺便整理一下。', '2025-03-08', msg_id='u_5',
            ts='2025-03-08T12:00:00', date_confidence='exact', seq=5),
        # 3 月 9 日 05:30 凌晨
        msg('周日一大早醒来就想起还有一件事没做。', '2025-03-09', msg_id='u_6',
            ts='2025-03-09T05:30:00+08:00', date_confidence='exact', seq=6),
        # 3 月 8 日 03:00，给 3 月 8 日凌晨再加一条
        msg('凌晨三点睡不着，干脆起来写两句。', '2025-03-08', msg_id='u_7',
            ts='2025-03-08T03:00:00+08:00', date_confidence='exact', seq=7),
        # 推断日期/无 ts/只有日期的记录不参与小时统计
        msg('这条日期是推断的，不算进小时作息。', '2025-03-09', msg_id='u_8',
            ts='2025-03-09T23:50:00+08:00', date_confidence='inferred', seq=8),
        msg('这条没有时间戳，也不该算进作息。', '2025-03-09', msg_id='u_9', seq=9),
        msg('这条时间戳只有日期，没有具体时刻。', '2025-03-09', msg_id='u_10',
            ts='2025-03-09', date_confidence='exact', seq=10),
    ]
    write_jsonl(store.data / 'user_messages.jsonl', rows)
    rhythm = lp.build_letter_pack(store.home, year=2025)['rhythm']
    assert rhythm['timezone'] == 'UTC+08:00'
    assert rhythm['total_messages'] == 10
    assert rhythm['timestamped_messages'] == 7
    assert rhythm['coverage_pct'] == 70.0
    assert rhythm['night']['late_night'] == {'hours': '23:00-01:59', 'messages': 2, 'days': 2}
    early = rhythm['night']['early_morning']
    assert early['days'] == 3 and early['messages'] == 4
    assert early['top_dates'] == [
        {'date': '2025-03-08', 'messages': 2},
        {'date': '2025-03-04', 'messages': 1},
        {'date': '2025-03-09', 'messages': 1},
    ]
    # 覆盖 3 月 1 日到 3 月 9 日：两个周末（3/1、3/2 与 3/8、3/9），四天都是周末
    assert rhythm['weekend'] == {
        'active_weekend_days': 4,
        'total_weekend_days': 4,
        'active_weekends': 2,
        'total_weekends': 2,
        'weekend_messages': 9,
    }
    # 不注入时区时跟随系统本地时区，也能正常跑完
    monkeypatch.setattr(lp, 'LOCAL_TZ', None)
    assert lp.build_letter_pack(store.home, year=2025)['rhythm']['timezone'] == '系统本地时区'


# ===== 体感化表达参考 =====

def test_phrasing_ratios_disclaimer_and_sparse_guard(store):
    lp = store.lp
    assert lp._ratio_phrase(2, 3, '个周末', '翻到你的消息') == '差不多每三个周末，就有两个能翻到你的消息'
    assert lp._ratio_phrase(4, 4, '个周末', '翻到你的消息') == '每个周末都能翻到你的消息'
    assert '100%' not in lp._ratio_phrase(99, 100, '天', '看到你的消息')

    tz = dt.timezone(dt.timedelta(hours=8))
    rows = []
    # 2025 年 1 月 1 日（周三）到 1 月 31 日（周五）共 31 天；
    # 周末 1/4、1/5、1/11、1/12、1/18、1/19、1/25、1/26，共 4 个周末 8 天。
    # 在 3 个周末的 6 天里放消息 -> active_weekends=3, active_weekend_days=6。
    active_days = ['2025-01-06', '2025-01-07', '2025-01-08', '2025-01-09', '2025-01-10',
                   '2025-01-13', '2025-01-14', '2025-01-15', '2025-01-16', '2025-01-17',
                   '2025-01-20', '2025-01-21', '2025-01-22', '2025-01-23', '2025-01-24',
                   '2025-01-27', '2025-01-28', '2025-01-29', '2025-01-30', '2025-01-31',
                   '2025-01-04', '2025-01-05', '2025-01-11', '2025-01-12', '2025-01-18', '2025-01-19']
    counter = 0
    for day in active_days:
        for j in range(2):
            counter += 1
            rows.append(msg(f'把当天的事情记下来，方便以后回头看，第{counter}条。', day, sid='s1',
                            msg_id=f'u_{counter}', ts=f'{day}T10:00:00+08:00', date_confidence='exact', seq=counter))
    # 两条深夜（各占一天）和两条凌晨（各占一天）
    counter += 1
    rows.append(msg('夜里还在想白天那件事，干脆起来记下。', '2025-01-20', sid='s1', msg_id=f'u_{counter}',
                    ts='2025-01-20T23:40:00+08:00', date_confidence='exact', seq=counter))
    counter += 1
    rows.append(msg('凌晨突然醒来，脑子里都是没做完的事。', '2025-01-21', sid='s1', msg_id=f'u_{counter}',
                    ts='2025-01-21T03:10:00+08:00', date_confidence='exact', seq=counter))
    counter += 1
    rows.append(msg('又一晚熬到后半夜，把没想明白的事记下来。', '2025-01-22', sid='s1', msg_id=f'u_{counter}',
                    ts='2025-01-22T23:20:00+08:00', date_confidence='exact', seq=counter))
    counter += 1
    rows.append(msg('又一次凌晨醒来，索性把想法写清楚。', '2025-01-23', sid='s1', msg_id=f'u_{counter}',
                    ts='2025-01-23T02:40:00+08:00', date_confidence='exact', seq=counter))
    write_jsonl(store.data / 'user_messages.jsonl', rows)
    pack = lp.build_letter_pack(store.home, year=2025)
    by_key = {s['key']: s for s in pack['phrasing']['suggestions']}
    weekend = by_key['weekend']
    assert (weekend['numerator'], weekend['denominator']) == (3, 4)
    assert weekend['text'] == '差不多每四个周末，就有三个能翻到你的消息'
    late = by_key['late_night']
    assert late['text'] == '熬到后半夜的日子掰着指头数得过来'
    assert (late['numerator'], late['denominator']) == (2, pack['coverage']['span_days'])
    early = by_key['early_morning']
    assert early['text'] == '凌晨还在聊的日子掰着指头数得过来'
    per_day = by_key['per_active_day']
    assert per_day['denominator'] == pack['coverage']['active_days']
    assert per_day['numerator'] == pack['coverage']['total_messages']
    disclaimer = ' '.join(pack['phrasing']['disclaimer'])
    assert '工作时长' in disclaimer and '参考' in disclaimer
    text = lp.format_letter_pack_text(pack)
    assert '工作时长' in text and weekend['text'] in text
    for word in ('落盘', '收口', '闭环', '打穿'):
        assert word not in text

    sparse_home = store.root / 'sparse-store'
    (sparse_home / 'data').mkdir(parents=True)
    write_jsonl(sparse_home / 'data/user_messages.jsonl', [
        msg('今天刚来，先打个招呼。', '2025-01-01', msg_id='u_s1'),
    ])
    sparse = lp.build_letter_pack(sparse_home, year=2025)
    assert sparse['phrasing']['suggestions'] == []
    assert sparse['phrasing']['disclaimer']
    assert '不换算比例' in lp.format_letter_pack_text(sparse)


# ===== 片段候选：质量、过滤、分散与上下文 =====

def _rich_moments_rows():
    """覆盖 1–6 月、三个工具、多个会话的虚构语料，四组都有足量候选。"""
    rows = []
    seq = 1000

    def add(text, date, agent, sid, proj, **kw):
        nonlocal seq
        seq += 1
        rows.append(msg(text, date, agent=agent, sid=sid, msg_id=f'u_{seq}', proj=proj,
                        ts=f'{date}T10:00:00+08:00', date_confidence='exact', seq=seq, **kw))

    # 反差、较真与立规矩
    add('不是这样，你先把证据拿出来，别瞎编。', '2025-01-03', 'codex', 's1', 'proj-a')
    add('以后都先核对原话再下结论，这是规矩。', '2025-01-20', 'claude-code', 's2', 'proj-b')
    add('你确定吗？这个数据的来源和依据在哪里？', '2025-02-07', 'cursor', 's3', 'proj-c')
    add('不对，这里说错了，得确认一下原文再改。', '2025-03-11', 'codex', 's4', 'proj-a')
    add('其实不是缺功能，而是流程没理顺。', '2025-04-05', 'claude-code', 's5', 'proj-b')
    add('先说好，下次不要瞎猜，必须写清楚出处。', '2025-05-14', 'codex', 's1', 'proj-a')
    add('这个说法没有依据，别糊弄过去。', '2025-06-02', 'cursor', 's6', 'proj-c')
    add('我较真一下，这条结论必须能查到来源。', '2025-06-18', 'claude-code', 's2', 'proj-b')
    # 认错、求教与开心
    add('我错了，是我没看清原文，抱歉。', '2025-01-05', 'codex', 's1', 'proj-a')
    add('请教一下，这个入门该怎么学？', '2025-01-22', 'claude-code', 's2', 'proj-b')
    add('我实在不太懂，能教教我吗？', '2025-02-09', 'cursor', 's3', 'proj-c')
    add('太好了，终于跑通了，太开心了！', '2025-03-15', 'codex', 's4', 'proj-a')
    add('你说得对，确实是我疏忽了，受教了。', '2025-04-12', 'claude-code', 's5', 'proj-b')
    add('原来如此，想通了，真有成就感。', '2025-05-03', 'codex', 's1', 'proj-a')
    add('哈哈太棒了，这个结果好耶！', '2025-06-09', 'cursor', 's6', 'proj-c')
    add('想问问有没有推荐的学习路线，我是新手。', '2025-06-25', 'claude-code', 's2', 'proj-b')
    # 生活里的烟火气
    add('今天陪妈妈去医院复查，回来的路上买了点水果。', '2025-01-08', 'codex', 's1', 'proj-a')
    add('晚上吃了火锅，散步回家，天气很舒服。', '2025-01-25', 'claude-code', 's2', 'proj-b')
    add('周末去爬山，顺便拍了几张照片。', '2025-02-14', 'cursor', 's3', 'proj-c')
    add('最近有点焦虑，晚上总是睡不着。', '2025-03-02', 'codex', 's4', 'proj-a')
    add('早上做了早饭，然后去公园跑步。', '2025-03-28', 'claude-code', 's5', 'proj-b')
    add('家里的猫又把花盆打翻了，收拾了半天。', '2025-04-19', 'cursor', 's6', 'proj-c')
    add('休假去海边旅行，风很大但心情很好。', '2025-05-08', 'codex', 's1', 'proj-a')
    add('感冒发烧在家休息，妈妈给我煮了粥。', '2025-06-12', 'claude-code', 's2', 'proj-b')
    # 反复提起与前后拉扯：跨月短语 + 前后相反说法
    add('又想开新坑做木工了，心里有点手痒。', '2025-01-10', 'codex', 's1', 'proj-a')
    add('算了，木工先不折腾了，想专注手头的事。', '2025-02-12', 'claude-code', 's2', 'proj-b')
    add('还是放不下木工，又想捡起来试试。', '2025-04-06', 'codex', 's3', 'proj-a')
    add('还是决定专注木工了，只做这一件事。', '2025-06-01', 'cursor', 's4', 'proj-b')
    add('打算继续学摄影，周末想出去拍照。', '2025-01-18', 'claude-code', 's2', 'proj-b')
    add('摄影太费钱，先停一停，放一放。', '2025-03-09', 'codex', 's1', 'proj-a')
    add('还是放不下摄影，准备重新开始拍照。', '2025-05-20', 'cursor', 's6', 'proj-c')
    add('想坚持每天跑步，打算早起去跑。', '2025-02-03', 'codex', 's4', 'proj-a')
    add('跑步又停了，算了不练了。', '2025-04-22', 'claude-code', 's2', 'proj-b')
    add('重新捡起跑步，还是想每天运动一下。', '2025-06-15', 'cursor', 's3', 'proj-c')
    add('计划这个月多读书，把书单列好。', '2025-01-27', 'codex', 's1', 'proj-a')
    add('不折腾了，读书也先放一放。', '2025-03-21', 'claude-code', 's5', 'proj-b')
    add('又想读书了，纠结要不要重新开始。', '2025-05-05', 'cursor', 's6', 'proj-c')
    return rows


def test_moments_four_groups_fields_context_and_diversity(store):
    lp = store.lp
    rows = _rich_moments_rows()
    write_jsonl(store.data / 'user_messages.jsonl', rows)
    pack = lp.build_letter_pack(store.home, year=2025)
    moments = pack['moments']
    assert set(moments) == {'contrast_and_rigor', 'honesty_and_joy', 'life_glimpses', 'recurring_pulls'}
    origin = {r['msg_id']: r for r in rows}
    for group, items in moments.items():
        assert 6 <= len(items) <= 12, (group, len(items))
        assert len({i['msg_id'] for i in items}) == len(items)
        assert len({i['quote'] for i in items}) == len(items)
        assert len({i['month'] if 'month' in i else i['date'][:7] for i in items}) >= 3, group
        assert len({i['tool'] for i in items}) >= 2, group
        for item in items:
            assert {'msg_id', 'date', 'tool', 'sid', 'proj', 'quote', 'context'} <= set(item)
            source = origin[item['msg_id']]
            assert item['quote'] in source['msg'], (group, item['quote'])
            assert item['date'] == source['date'] and item['tool'] == source['agent']
            assert item['sid'] == source['sid'] and item['proj'] == source['proj']
            ctx = item['context']
            assert isinstance(ctx, list) and len(ctx) <= 4
            before = [c for c in ctx if c['side'] == 'before']
            after = [c for c in ctx if c['side'] == 'after']
            assert len(before) <= 2 and len(after) <= 2
            for entry in ctx:
                other = origin[entry['msg_id']]
                assert (other['agent'], other['sid']) == (source['agent'], source['sid'])
                assert entry['quote'] in other['msg']
    # recurring_pulls 带反例线索和跨月相关条目，且不贴心理/拖延标签
    pulls = moments['recurring_pulls']
    assert any(item['counterexample'] for item in pulls)
    assert any(item['related'] for item in pulls)
    dumped = json.dumps(moments, ensure_ascii=False)
    for label in ('心结', '拖延'):
        assert label not in dumped
    # format 文本包含四组标题与片段
    text = lp.format_letter_pack_text(pack)
    for name in ('反差、较真与立规矩', '认错、求教与开心', '生活里的烟火气', '反复提起与前后拉扯'):
        assert name in text


def test_moments_filtering_unwrap_and_no_ai_summary(store):
    lp = store.lp
    rows = [
        msg('今天陪爷爷去公园散步，他很开心。', '2025-03-01', sid='s1', msg_id='u_ok',
            ts='2025-03-01T10:00:00+08:00', date_confidence='exact'),
        msg('<USER_REQUEST>\n今天陪奶奶去菜市场买菜，顺便聊了很久。\n</USER_REQUEST>', '2025-03-02',
            sid='s1', msg_id='u_wrap', ts='2025-03-02T10:00:00+08:00', date_confidence='exact'),
        # 系统派单与代理转派：不是用户原话，连统计都不该进
        msg('[T3 Code: the agent in T3 thread "t" sent this message, not the user.]\n\n'
            '不是这样，你先把证据拿出来，别瞎编。', '2025-03-03', sid='s1', msg_id='u_dispatch',
            ts='2025-03-03T10:00:00+08:00', date_confidence='exact'),
        msg('Delegated task node:abc [completed]: 你确定吗？依据在哪里？', '2025-03-04',
            sid='s1', msg_id='u_delegated', ts='2025-03-04T10:00:00+08:00', date_confidence='exact'),
        # 代码块、报错栈、日志、纯口水：算可见消息，但不能进片段候选
        msg('```python\nprint("不是这样，别瞎编")\n```', '2025-03-05', sid='s1', msg_id='u_code',
            ts='2025-03-05T10:00:00+08:00', date_confidence='exact'),
        msg('Traceback (most recent call last):\n  File "app.py", line 3, in <module>\n'
            '    raise ValueError("不对，说错了")\nValueError: 不对', '2025-03-06', sid='s1', msg_id='u_tb',
            ts='2025-03-06T10:00:00+08:00', date_confidence='exact'),
        msg('2025-03-07 12:00:00 ERROR module loader failed with code 42 and unexpected state',
            '2025-03-07', sid='s1', msg_id='u_log', ts='2025-03-07T10:00:00+08:00', date_confidence='exact'),
        msg('好的', '2025-03-08', sid='s1', msg_id='u_filler',
            ts='2025-03-08T10:00:00+08:00', date_confidence='exact'),
    ]
    write_jsonl(store.data / 'user_messages.jsonl', rows)
    # AI 回复与会话卡里的摘要绝不能混进片段候选
    write_jsonl(store.data / 'ai_messages.jsonl', [
        dict(msg='AI 总结：我错了，是我没看清原文，太好了终于成功了。', date='2025-03-01',
             agent='codex', sid='s1', msg_id='a_1')])
    write_jsonl(store.data / 'sessions.jsonl', [
        dict(agent='codex', sid='s1', date='2025-03-01', end_date='2025-03-08', proj='proj-a',
             n_user=8, n_ai=1, user_summary='我错了，是我没看清原文。',
             ai_conclusion='AI 编的总结：太好了成功了')])
    pack = lp.build_letter_pack(store.home, year=2025)
    cov = pack['coverage']
    # 派单/转派 2 条被 Sources 排除；代码、报错、日志、口水仍算可见消息
    assert cov['total_messages'] == 6
    dumped = json.dumps(pack['moments'], ensure_ascii=False)
    for noise_id in ('u_dispatch', 'u_delegated', 'u_code', 'u_tb', 'u_log', 'u_filler', 'a_1'):
        for items in pack['moments'].values():
            assert noise_id not in {i['msg_id'] for i in items}
    for noise in ('AI 总结', 'AI 编的总结', '不是这样，你先把证据拿出来', 'Traceback', '```', 'ValueError'):
        assert noise not in dumped
    life = {item['msg_id']: item for item in pack['moments']['life_glimpses']}
    assert 'u_ok' in life and 'u_wrap' in life
    assert life['u_wrap']['quote'] == '今天陪奶奶去菜市场买菜，顺便聊了很久。'
    assert '<USER_REQUEST>' not in dumped


def test_session_card_sid_prefix_unique_and_collision(store):
    lp = store.lp
    long_sid = 'abcdefghijklmnop-qrstuvwxyz'
    write_jsonl(store.data / 'user_messages.jsonl', [
        msg('不是这样，你先把证据拿出来，别瞎编。', '2025-03-01', sid=long_sid, proj='', msg_id='u_1'),
        msg('你确定吗？这个结论的依据和来源在哪里？', '2025-03-02', sid='0123456789abcdef-second', proj='',
            msg_id='u_2'),
    ])
    cards = [
        dict(agent='codex', sid='abcdefghijklmnop', date='2025-03-01', end_date='2025-03-01',
             proj='card-topic', n_user=1, n_ai=0, user_summary='会话摘要不是原话。', ai_conclusion='AI 编的结论'),
    ]
    write_jsonl(store.data / 'sessions.jsonl', cards)
    pack = lp.build_letter_pack(store.home, year=2025)
    by_id = {item['msg_id']: item for item in pack['moments']['contrast_and_rigor']}
    assert by_id['u_1']['proj'] == 'card-topic'
    # 第二场会话没有卡片，保持 (none)，不会误配到第一张卡
    assert by_id['u_2']['proj'] == '(none)'
    dumped = json.dumps(pack['moments'], ensure_ascii=False)
    assert '会话摘要不是原话' not in dumped and 'AI 编的结论' not in dumped
    # 同一 (agent, sid 前缀) 出现两张卡：前缀碰撞，放弃关联
    cards.append(dict(agent='codex', sid='abcdefghijklmnop', date='2025-03-01', end_date='2025-03-01',
                      proj='another-topic', n_user=1, n_ai=0, user_summary='', ai_conclusion=''))
    write_jsonl(store.data / 'sessions.jsonl', cards)
    collided = lp.build_letter_pack(store.home, year=2025)
    by_id = {item['msg_id']: item for item in collided['moments']['contrast_and_rigor']}
    assert by_id['u_1']['proj'] == '(none)'


# ===== 数据源优先级、旧目录兼容、隐私排除顺序 =====

def test_user_messages_preferred_and_legacy_corpus_dedup(store):
    lp = store.lp
    write_jsonl(store.data / 'corpus_dedup.jsonl', [
        msg('旧去重文件里的话，不该出现了。', '2025-02-01', msg_id='u_old', proj='old-proj')])
    write_jsonl(store.data / 'user_messages.jsonl', [
        msg('不是这样，新文件里的话才是当前可见原话，别瞎编。', '2025-03-01', msg_id='u_new', proj='new-proj')])
    pack = lp.build_letter_pack(store.home, year=2025)
    assert pack['coverage']['total_messages'] == 1
    assert pack['coverage']['tools'][0]['messages'] == 1
    dumped = json.dumps(pack, ensure_ascii=False)
    assert '旧去重文件里的话' not in dumped and 'old-proj' not in dumped
    assert '不是这样，新文件里的话才是当前可见原话，别瞎编。' in dumped

    # 只有 corpus_dedup.jsonl 的旧目录也能读，而且没有 ts/date_confidence 时不算进小时作息
    legacy = store.root / 'legacy-store'
    (legacy / 'data').mkdir(parents=True)
    write_jsonl(legacy / 'data/corpus_dedup.jsonl', [
        dict(msg='旧目录里今天把方案写完了，感觉还不错。', date='2025-04-02', agent='codex', sid='s9',
             proj='proj-old', msg_id='u_legacy')])
    lead = lp.build_letter_pack(legacy, year=2025)
    assert lead['coverage']['total_messages'] == 1
    assert lead['rhythm']['timestamped_messages'] == 0


def test_privacy_session_exclusion_before_date_filter_and_redaction(store):
    lp = store.lp
    # 排除工具、排除目录与脱敏词
    dump_json(store.data / 'privacy/exclude.json', {'agents': ['secret-tool'], 'dirs': ['vault']})
    (store.data / 'privacy/redact.txt').parent.mkdir(parents=True, exist_ok=True)
    (store.data / 'privacy/redact.txt').write_text('星砂\n', encoding='utf-8')
    rows = [
        msg('今天在星砂旁边把计划理了一遍，心情不错。', '2025-03-01', agent='codex', sid='keep',
            proj='work/sky', msg_id='u_keep', ts='2025-03-01T10:00:00+08:00', date_confidence='exact'),
        # 同一个会话里，一条在范围外的排除目录记录 + 一条范围内的公开记录：整场会话都要屏蔽
        msg('这条在去年，但属于保险库会话。', '2024-12-31', agent='codex', sid='cross',
            proj='notes/vault', msg_id='u_cross_out', ts='2024-12-31T10:00:00+08:00', date_confidence='exact'),
        msg('这条日期在 2025 年，但会话已被整体屏蔽。', '2025-03-05', agent='codex', sid='cross',
            proj='work/public', msg_id='u_cross_in', ts='2025-03-05T10:00:00+08:00', date_confidence='exact'),
        # 被排除工具
        msg('秘密工具里的一条原话，不该出现。', '2025-03-02', agent='secret-tool', sid='x1',
            proj='work/sky', msg_id='u_secret', ts='2025-03-02T10:00:00+08:00', date_confidence='exact'),
        # 同会话内另一条不带目录字段的回复也应被屏蔽
        msg('同会话里不带项目名的另一条。', '2025-03-06', agent='codex', sid='vault-sess',
            proj='notes/vault', msg_id='u_vault1', ts='2025-03-06T10:00:00+08:00', date_confidence='exact'),
        msg('保险库会话的第二条，没有写项目名。', '2025-03-07', agent='codex', sid='vault-sess',
            proj='', msg_id='u_vault2', ts='2025-03-07T10:00:00+08:00', date_confidence='exact'),
    ]
    write_jsonl(store.data / 'user_messages.jsonl', rows)
    pack = lp.build_letter_pack(store.home, year=2025)
    cov = pack['coverage']
    assert cov['total_messages'] == 1
    assert cov['active_days'] == 1 and cov['total_sessions'] == 1
    assert cov['tools'] == [{'tool': 'codex', 'messages': 1, 'active_days': 1, 'share_pct': 100.0}]
    assert [g['days'] for g in cov['quiet_gaps']] == []
    dumped = json.dumps(pack, ensure_ascii=False)
    for secret in ('星砂', '保险库', '秘密工具', 'u_cross', 'u_secret', 'u_vault'):
        assert secret not in dumped
    assert '[已脱敏]' in dumped


# ===== 防踩雷底账 =====

def test_guardrails_full_ledgers_and_rebuttal_caveat(store):
    lp = store.lp
    write_jsonl(store.data / 'user_messages.jsonl', [
        msg('今天把方案定了，先做小样。', '2025-03-01', agent='codex', sid='s1', proj='sky', msg_id='u_a'),
        msg('先做小样没问题。', '2025-03-02', agent='codex', sid='s2', proj='sky', msg_id='u_b'),
        msg('我错了，是我没看清。', '2025-03-03', agent='claude-code', sid='s3', proj='moon', msg_id='u_c'),
    ])
    write_jsonl(store.data / 'user_writebacks.jsonl', [
        dict(id='wb-1', date='2025-02-01', topic='sky', msg='先拼整盒', kind='decision',
             reason='省料', revisit_when='拼好后检查', source='cli'),
        dict(id='wb-2', date='2025-02-15', topic='sky', msg='先做小样', kind='decision', supersedes='wb-1'),
    ])
    write_jsonl(store.data / 'promises.jsonl', [
        dict(id='p1', date='2025-02-01', text='量盒盖', status='open', deadline='2025-04-01'),
        dict(id='p2', date='2025-02-02', text='备料', status='closed', closed_date='2025-02-20'),
        dict(id='p3', date='2025-02-03', text='慢跑', status='dropped', closed_date='2025-02-10'),
    ])
    write_jsonl(store.data / 'profile/insights.jsonl', [
        dict(id='i1', date='2025-02-05', status='active', fact='只做大盒',
             evidence=[{'date': '2025-03-01', 'msg': '今天把方案定了，先做小样。'}]),
        dict(id='i2', status='confirmed', fact='水彩先调色'),
        dict(id='i3', status='dismissed', fact='只画树叶', reply='也画花', user_reply='也画花'),
    ])
    write_jsonl(store.data / 'profile/corrections.jsonl', [
        dict(date='2025-02-10', agent='cli', correction='把提示当结论', rule='先回查原话', ref='u_a'),
    ])
    dump_json(store.data / 'desk_overrides.json', {
        'tool_edits': {'codex': {'nickname': '搭档', 'summary': '主要用来写方案'}},
        'summary_edits': {'obj-123': {'title': '改过的标题', 'summary': '改过的摘要'}},
        'insight_replies': {'i1': {'title': '只做大盒', 'action': 'note', 'note': '其实也做小盒'}},
        'recipe_feedback': {'recipe-1': {'status': 'dismissed', 'note': '这次不合适'}},
        'line_statuses': {'主线A': {'status': '已搁置', 'date': '2025-03-05'}},
        'excluded_results': {'u_a': {'msg_id': 'u_a', 'item_id': '', 'reason': '还不算成果'}},
        'split_nodes': {'u_b': {'story_id': 'obj-1', 'target_story_id': 'split-2'}},
        'merged_stories': {'obj-1': 'obj-2'},
        'shelved_actions': {'idea-1': {'status': 'dismissed'}},
        'added_milestones': {'op-1': {'line': '主线A', 'date': '2025-03-06', 'kind': 'done', 'title': '补记'}},
    })
    write_jsonl(store.data / 'letters_inbox.jsonl', [
        dict(letter_id='letter-1', title='观星', date='2025-03-01', body='你总是先画图。',
             anchors=[{'quote': '我错了', 'msg_id': 'u_c'}], archived=False,
             saved_at='2025-03-01T00:00:00+00:00', op_id='save', ops={},
             rebuttals=[dict(rebuttal_id='reply-1', quote='总是先画图', note='偶尔也先列清单',
                             created_at='2025-03-02T00:00:00+00:00')]),
        dict(letter_id='letter-2', title='移出的信', date='2025-02-01', body='已经移出。',
             anchors=[], archived=True, saved_at='2025-02-01T00:00:00+00:00', op_id='save2', ops={},
             rebuttals=[dict(rebuttal_id='reply-2', quote='移出', note='不该出现',
                             created_at='2025-02-02T00:00:00+00:00')]),
    ])
    # 故意加一行坏记录：容错跳过并给出提醒，不影响其他账本
    with (store.data / 'user_writebacks.jsonl').open('a', encoding='utf-8') as f:
        f.write('{坏行\n')

    before = snapshot(store.home)
    pack = lp.build_letter_pack(store.home, year=2025)
    guard = pack['guardrails']
    active = guard['writebacks']['active']
    assert [r['id'] for r in active] == ['wb-2']
    assert active[0]['msg'] == '先做小样' and active[0]['kind'] == 'decision'
    old = guard['writebacks']['superseded']
    assert [r['id'] for r in old] == ['wb-1'] and old[0]['superseded_by'] == ['wb-2']
    assert old[0]['msg'] == '先拼整盒' and old[0]['reason'] == '省料' and old[0]['revisit_when'] == '拼好后检查'
    assert [p['id'] for p in guard['promises']['open']] == ['p1']
    assert guard['promises']['open'][0]['deadline'] == '2025-04-01'
    assert [p['id'] for p in guard['promises']['closed']] == ['p2']
    assert guard['promises']['closed'][0]['closed_date'] == '2025-02-20'
    assert [p['id'] for p in guard['promises']['dropped']] == ['p3']
    assert [i['id'] for i in guard['insights']['active']] == ['i1', 'i2']
    dismissed = guard['insights']['dismissed']
    assert [i['id'] for i in dismissed] == ['i3']
    assert dismissed[0]['fact'] == '只画树叶' and dismissed[0]['reply'] == '也画花'
    assert [c['rule'] for c in guard['corrections']] == ['先回查原话']
    assert guard['corrections'][0]['ref'] == 'u_a'
    ov = guard['desk_overrides']
    assert ov['tool_edits'] == [{'tool': 'codex', 'nickname': '搭档', 'summary': '主要用来写方案'}]
    assert ov['summary_edits'][0]['title'] == '改过的标题'
    assert ov['insight_replies'] == [
        {'target_id': 'i1', 'title': '只做大盒', 'action': 'note', 'note': '其实也做小盒'}]
    assert ov['recipe_feedback'][0]['status'] == 'dismissed'
    assert ov['line_statuses'][0]['status'] == '已搁置'
    assert ov['excluded_results'][0]['msg_id'] == 'u_a' and ov['excluded_results'][0]['reason'] == '还不算成果'
    assert ov['split_nodes'][0]['msg_id'] == 'u_b'
    assert ov['merged_stories'] == [{'from': 'obj-1', 'to': 'obj-2'}]
    assert ov['shelved_actions'][0]['status'] == 'dismissed'
    assert ov['added_milestones'][0]['title'] == '补记'
    rebuttals = guard['letter_rebuttals']
    assert len(rebuttals) == 1
    assert rebuttals[0]['letter_id'] == 'letter-1'
    assert rebuttals[0]['quote'] == '总是先画图' and rebuttals[0]['note'] == '偶尔也先列清单'
    assert '仅作待核对意见' in rebuttals[0]['caveat']
    assert any('仅作待核对意见' in n for n in guard['notes'])
    assert any('user_writebacks.jsonl' in w for w in guard['warnings'])
    assert '不该出现' not in json.dumps(pack, ensure_ascii=False)
    assert snapshot(store.home) == before
    text = lp.format_letter_pack_text(pack)
    assert '先做小样' in text and '只画树叶' in text and '偶尔也先列清单' in text and '仅作待核对意见' in text


def test_guardrails_restricted_only_outputs_proven_entries(store):
    lp = store.lp
    dump_json(store.data / 'privacy/exclude.json', {'agents': ['secret-tool'], 'dirs': ['vault']})
    write_jsonl(store.data / 'user_messages.jsonl', [
        msg('今天把方案定了，先做小样。', '2025-03-01', agent='codex', sid='s1', proj='work/sky',
            msg_id='u_v1', ts='2025-03-01T10:00:00+08:00', date_confidence='exact'),
        msg('我错了，是我没看清原文。', '2025-03-02', agent='claude-code', sid='s2', proj='work/moon',
            msg_id='u_v2', ts='2025-03-02T10:00:00+08:00', date_confidence='exact'),
        msg('保险库里的秘密原话。', '2025-03-02', agent='codex', sid='sx', proj='notes/vault', msg_id='u_e2'),
        msg('秘密工具里的原话。', '2025-03-01', agent='secret-tool', sid='se', proj='work/sky', msg_id='u_e1'),
    ])
    write_jsonl(store.data / 'user_writebacks.jsonl', [
        dict(id='w1', date='2025-03-01', topic='sky', msg='可见事实一', ref='u_v1'),
        dict(id='w2', date='2025-03-02', topic='sky', msg='可见事实二', ref='是我没看清原文', supersedes=['w5', 'w6']),
        dict(id='w3', date='2025-03-01', topic='sky', msg='没有出处的事实'),
        dict(id='w4', date='2025-03-01', topic='sky', msg='引用了被排除会话', ref='u_e2'),
        dict(id='w5', date='2025-02-01', topic='sky', msg='被顶替但可见的旧说法', ref='u_v1'),
        dict(id='w6', date='2025-02-02', topic='sky', msg='被顶替又没出处的旧说法'),
    ])
    write_jsonl(store.data / 'promises.jsonl', [
        dict(id='p1', date='2025-03-01', text='可见承诺', status='open', ref='u_v1'),
        dict(id='p2', date='2025-03-02', text='可见已收线', status='closed', ref='是我没看清原文'),
        dict(id='p3', date='2025-03-01', text='没出处的承诺', status='open'),
        dict(id='p4', date='2025-03-01', text='引用被排除会话', status='open', ref='u_e2'),
    ])
    write_jsonl(store.data / 'profile/insights.jsonl', [
        dict(id='i_vis_a', status='active', fact='只做大盒',
             evidence=[{'date': '2025-03-01', 'msg': '今天把方案定了，先做小样。'}]),
        dict(id='i_vis_b', status='confirmed', fact='先看原文',
             evidence=[{'msg_id': 'u_v1'}]),
        dict(id='i_dismissed', status='dismissed', fact='只画树叶', reply='别这么说',
             evidence=[{'date': '2025-03-02', 'msg': '我错了，是我没看清原文。'}]),
        dict(id='i_excluded_text', status='dismissed', fact='被排除的判断',
             evidence=[{'date': '2025-03-02', 'msg': '保险库里的秘密原话。'}]),
        dict(id='i_excluded_id', status='active', fact='引用了排除原话',
             evidence=[{'msg_id': 'u_e2'}]),
        dict(id='i_unproven', status='active', fact='没有证据的判断'),
    ])
    write_jsonl(store.data / 'profile/corrections.jsonl', [
        dict(date='2025-03-01', agent='cli', rule='有出处的纠错', ref='u_v1'),
        dict(date='2025-03-02', agent='cli', rule='文字能对上的纠错', ref='是我没看清原文'),
        dict(date='2025-03-01', agent='cli', rule='没出处的纠错'),
        dict(date='2025-03-01', agent='cli', rule='引用排除会话的纠错', ref='u_e2'),
    ])
    dump_json(store.data / 'desk_overrides.json', {
        'tool_edits': {'codex': {'nickname': '搭档', 'summary': '写方案'},
                       'secret-tool': {'nickname': '秘密', 'summary': '不该出现'}},
        'summary_edits': {'obj-1': {'title': '受限时不该出现', 'summary': '无法证明来源'}},
        'insight_replies': {'i_vis_a': {'title': '只做大盒', 'action': 'dismiss', 'note': '不是这样'},
                            'i_excluded_id': {'title': '被排除的判断', 'action': 'note', 'note': '不该出现'}},
        'recipe_feedback': {'recipe-1': {'status': 'dismissed', 'note': '受限时不该出现'}},
        'line_statuses': {'主线A': {'status': '已搁置', 'date': '2025-03-05'}},
        'excluded_results': {'u_v1': {'msg_id': 'u_v1', 'reason': '不算成果'},
                             'u_e2': {'msg_id': 'u_e2', 'reason': '不该出现'}},
        'split_nodes': {'u_v1': {'story_id': 'obj-1', 'target_story_id': 'split-1'},
                        'u_e2': {'story_id': 'obj-2', 'target_story_id': 'split-2'}},
        'merged_stories': {'obj-1': 'obj-2'},
        'shelved_actions': {'idea-1': {'status': 'dismissed'}},
        'added_milestones': {'op-1': {'line': '主线A', 'date': '2025-03-06', 'kind': 'done', 'title': '受限时不该出现'}},
    })
    write_jsonl(store.data / 'letters_inbox.jsonl', [
        dict(letter_id='l_vis', title='观星', date='2025-03-01', body='你偶尔也会先列清单。',
             anchors=[{'quote': '我错了', 'msg_id': 'u_v2'}], archived=False,
             saved_at='2025-03-01T00:00:00+00:00', op_id='s1', ops={},
             rebuttals=[dict(rebuttal_id='r1', quote='总是先画图', note='也会先列清单',
                             created_at='2025-03-02T00:00:00+00:00')]),
        dict(letter_id='l_bad_anchor', title='排除锚点', date='2025-03-01', body='不该出现',
             anchors=[{'quote': '保险库里的秘密原话', 'msg_id': 'u_e2'}], archived=False,
             saved_at='2025-03-01T00:00:00+00:00', op_id='s2', ops={},
             rebuttals=[dict(rebuttal_id='r2', quote='排除', note='不该出现',
                             created_at='2025-03-02T00:00:00+00:00')]),
        dict(letter_id='l_bad_body', title='排除正文', date='2025-03-01',
             body='你今天说「保险库里的秘密原话」。', anchors=[{'quote': '今天把方案定了', 'msg_id': 'u_v1'}],
             archived=False, saved_at='2025-03-01T00:00:00+00:00', op_id='s3', ops={},
             rebuttals=[dict(rebuttal_id='r3', quote='保险库里的秘密原话', note='不该出现',
                             created_at='2025-03-02T00:00:00+00:00')]),
    ])
    pack = lp.build_letter_pack(store.home, year=2025)
    guard = pack['guardrails']
    assert [r['id'] for r in guard['writebacks']['active']] == ['w1', 'w2']
    assert [r['id'] for r in guard['writebacks']['superseded']] == ['w5']
    assert [p['id'] for p in guard['promises']['open']] == ['p1']
    assert [p['id'] for p in guard['promises']['closed']] == ['p2']
    assert [i['id'] for i in guard['insights']['active']] == ['i_vis_a', 'i_vis_b']
    assert [i['id'] for i in guard['insights']['dismissed']] == ['i_dismissed']
    assert [c['rule'] for c in guard['corrections']] == ['有出处的纠错', '文字能对上的纠错']
    ov = guard['desk_overrides']
    assert [t['tool'] for t in ov['tool_edits']] == ['codex']
    assert ov['summary_edits'] == [] and ov['recipe_feedback'] == [] and ov['line_statuses'] == []
    assert [r['target_id'] for r in ov['insight_replies']] == ['i_vis_a']
    assert [r['msg_id'] for r in ov['excluded_results']] == ['u_v1']
    assert [r['msg_id'] for r in ov['split_nodes']] == ['u_v1']
    assert ov['merged_stories'] == [] and ov['shelved_actions'] == [] and ov['added_milestones'] == []
    assert [r['letter_id'] for r in guard['letter_rebuttals']] == ['l_vis']
    dumped = json.dumps(pack, ensure_ascii=False)
    for secret in ('保险库', '秘密工具', '秘密原话', 'secret-tool', 'vault', '不该出现', 'u_e1', 'u_e2'):
        assert secret not in dumped
    assert any('已开启隐私排除' in n for n in guard['notes'])
    assert snapshot(store.home)  # 只读检查：文件都还在原处


def test_guardrails_tolerates_broken_overrides_and_bad_ledger_lines(store):
    lp = store.lp
    write_jsonl(store.data / 'user_messages.jsonl', [msg('今天把方案定了。', '2025-03-01', msg_id='u_1')])
    write_jsonl(store.data / 'promises.jsonl', [
        dict(id='p1', date='2025-03-01', text='正常承诺', status='open')])
    with (store.data / 'promises.jsonl').open('a', encoding='utf-8') as f:
        f.write('不是 JSON\n')
    (store.data / 'desk_overrides.json').write_text('{坏文件', encoding='utf-8')
    pack = lp.build_letter_pack(store.home, year=2025)
    guard = pack['guardrails']
    assert [p['id'] for p in guard['promises']['open']] == ['p1']
    assert any('promises.jsonl' in w for w in guard['warnings'])
    assert any('desk_overrides.json' in w for w in guard['warnings'])
    assert guard['desk_overrides']['tool_edits'] == []


# ===== 性能回归：20,000 条虚构语料 =====

def test_performance_20000_synthetic_messages(store, capsys):
    lp = store.lp
    topics = ['木工', '水彩', '跑步', '读书', '摄影', '吉他', '烘焙', '手账']
    templates = [
        '今天又把{0}的计划整理了一遍，感觉还不错。', '想重新开始{0}，但是又有点犹豫。',
        '还是放不下{0}，打算再试一次{0}。', '不折腾了，想专注{0}这件事。',
        '不是这样，你先把证据拿出来，别瞎编。', '我错了，是我没看清原文。',
        '太好了，终于把{0}这一页完成了！', '今天陪妈妈去医院复查，回来的路上买了点水果。',
        '晚上吃了火锅，散步回家，天气很舒服。', '周末去爬山，顺便拍了几张照片。',
        '最近有点焦虑，晚上总是睡不着，脑子里一直在想{0}。', '请教一下这个该怎么入门？',
        '你确定吗？这个结论的依据是什么？', '其实我不是想要这个结果，而是想弄清楚原因。',
    ]
    rows = []
    for i in range(20000):
        month = i % 12 + 1
        day = (i // 12) % 27 + 1
        date = f'2025-{month:02d}-{day:02d}'
        text = templates[i % len(templates)].format(topics[i % len(topics)]) + \
            f'第{i}次记录这个想法，顺便补充一点细节{i * 3 % 97}。'
        rows.append(dict(
            msg=text, date=date, agent=['codex', 'claude-code', 'cursor'][i % 3],
            sid=f'sess-{i % 400}', proj=f'proj-{i % 9}', msg_id=f'u_{i}',
            ts=f'{date}T{(i * 7) % 24:02d}:{(i * 13) % 60:02d}:00+08:00',
            date_confidence='exact' if i % 5 else 'inferred', seq=i))
    write_jsonl(store.data / 'user_messages.jsonl', rows)

    start = time.perf_counter()
    pack = lp.build_letter_pack(store.home, year=2025)
    elapsed = time.perf_counter() - start
    with capsys.disabled():
        print(f'\n20,000 条虚构语料端到端耗时：{elapsed * 1000:.1f} ms')
    assert pack['coverage']['total_messages'] == 20000
    assert all(6 <= len(items) <= 12 for items in pack['moments'].values())
    assert elapsed < 8.0, f'2 万条语料耗时 {elapsed:.2f}s，超过 8s 上限'


# ===== 纯文本摘要与只读 =====

def test_read_only_and_text_summary(store):
    lp = store.lp
    write_jsonl(store.data / 'user_messages.jsonl', [
        msg('不是这样，你先把证据拿出来，别瞎编。', '2025-03-01', msg_id='u_1',
            ts='2025-03-01T10:00:00+08:00', date_confidence='exact'),
        msg('今天陪妈妈去医院复查，回来的路上买了点水果。', '2025-03-08', msg_id='u_2'),
    ])
    write_jsonl(store.data / 'user_writebacks.jsonl', [
        dict(id='wb-1', date='2025-03-01', topic='sky', msg='先做小样')])
    before = snapshot(store.home)
    pack = lp.build_letter_pack(store.home, year=2025)
    text = lp.format_letter_pack_text(pack)
    assert isinstance(text, str) and text.strip()
    assert '年度朋友长信底料包（2025 年）' in text
    assert '【覆盖】' in text and '【消息节奏】' in text and '【片段候选】' in text and '【防踩雷底账】' in text
    assert '不是这样，你先把证据拿出来，别瞎编。' in text
    assert '先做小样' in text
    assert snapshot(store.home) == before  # 不新增文件、不改内容、不改修改时间
    assert not list(store.home.rglob('*.lock'))
