"""言镜第五期回归：行动复盘主页、本机实时页面、离线导出与文案护栏。

所有用例都在 tempfile.mkdtemp 建出的临时目录里运行：HOME、USERPROFILE、
WORD_MIRROR_HOME 都指向临时目录，测试数据全部是虚构内容，不会读写真实
的 ~/.wordmirror，也不会改动任何技能文件。
"""
import datetime as dt
import http.client
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from pathlib import Path
from types import SimpleNamespace

import pytest

SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / 'scripts'
TEMPLATE = SKILL / 'assets/templates/press_desk.html'
WEB_ENABLED = os.environ.get('WORDMIRROR_TEST_WEB') == '1'
requires_web = pytest.mark.skipif(not WEB_ENABLED, reason='只有设置 WORDMIRROR_TEST_WEB=1 时才运行真实浏览器测试')


# ===== 公共夹具与工具 =====

@pytest.fixture
def box():
    """为每个用例建一个完全隔离的临时数据目录与家目录。"""
    root = Path(tempfile.mkdtemp(prefix='wm-v5-'))
    home = root / 'home'
    store = root / 'store'
    project = root / 'work' / 'demo'
    (home / 'AppData' / 'Roaming').mkdir(parents=True)
    project.mkdir(parents=True)
    mp = pytest.MonkeyPatch()
    for name, value in {
        'HOME': home, 'USERPROFILE': home, 'WORD_MIRROR_HOME': store,
        'APPDATA': home / 'AppData' / 'Roaming', 'LOCALAPPDATA': home / 'AppData' / 'Local',
        'XDG_CONFIG_HOME': home / '.config', 'PYTHONIOENCODING': 'utf-8',
        'PYTHONDONTWRITEBYTECODE': '1', 'GIT_CEILING_DIRECTORIES': root,
    }.items():
        mp.setenv(name, str(value))
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'BASH_ENV'):
        mp.delenv(name, raising=False)
    mp.chdir(project)
    mp.syspath_prepend(str(SCRIPTS))
    data = store / 'data'
    env_box = SimpleNamespace(root=root, home=home, store=store, project=project,
                              data=data, profile=data / 'profile',
                              html=store / 'products' / 'html')
    try:
        yield env_box
    finally:
        mp.undo()
        shutil.rmtree(root, ignore_errors=True)


def write(path, text):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def dump(path, value):
    write(path, json.dumps(value, ensure_ascii=False))


def write_jsonl(path, items):
    write(path, ''.join(json.dumps(item, ensure_ascii=False) + '\n' for item in items))


def read_jsonl(path):
    path = Path(path)
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line.strip()]


def run_script(name, *args, code=0, timeout=60):
    """在隔离环境里跑技能目录里的脚本。"""
    cmd = [sys.executable, '-B', str(SCRIPTS / (name + '.py')), *map(str, args)]
    env = dict(os.environ, PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1')
    result = subprocess.run(cmd, cwd=os.getcwd(), capture_output=True, encoding='utf-8',
                            errors='replace', timeout=timeout, env=env)
    output = (result.stdout or '') + (result.stderr or '')
    print('python scripts/%s.py' % name, *args, '退出码', result.returncode)
    print(output, end='')
    assert result.returncode == code, output
    return output


def extract_const(text, name):
    """从注入后的页面脚本里取出 const 常量对应的 JSON 对象。"""
    marker = 'const %s = ' % name
    start = text.index(marker) + len(marker)
    value, _ = json.JSONDecoder().raw_decode(text[start:])
    return value


def desk_constants(html):
    return extract_const(html, 'DESK_DATA'), extract_const(html, 'DESK_RUNTIME')


def build_site(box):
    """写入一套完整的虚构语料、画像、发现、承诺和主题，供各测试复用。"""
    today = dt.date.today()
    d1, d2, d3, d4 = [(today - dt.timedelta(days=n)).isoformat() for n in (3, 12, 45, 120)]
    q1 = '今天把木盒样品投递出去，收到了第一条付费反馈'
    q2 = '我打算整理资料，把木盒项目重新搭系统'
    q3 = '这周先把文章架构想清楚，再考虑怎么改'
    q4 = '今天模考成绩出来了，行测考了 82 分'
    q5 = '英语口语录音练了半小时，想优化流程'
    q6 = '旧项目已经上线发布了'
    q7 = '你好，请把月影假社的木盒照片整理资料归档'
    q8 = '我打算整理资料 <img src=x onerror=window.__xss=1>'
    a1 = '从你的提问看，你更在意先把样品交出去，我先帮你列一份检查清单。'
    a2 = '82 分说明基础题稳住了，接下来重点补判断推理。'
    a3 = '你更在意先把口语练顺，再录一段给别人听。'
    site = dict(today=today, d1=d1, d2=d2, d3=d3, d4=d4,
                q1=q1, q2=q2, q3=q3, q4=q4, q5=q5, q6=q6, q7=q7, q8=q8,
                a1=a1, a2=a2, a3=a3)

    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_wood_1', date=d1, agent='codex', sid='s-wood-1', proj='demo/wood', msg=q1, role='user'),
        dict(msg_id='u_wood_2', date=d1, agent='claude-code', sid='s-wood-2', proj='demo/wood', msg=q2, role='user'),
        dict(msg_id='u_essay', date=d2, agent='cursor', sid='s-essay', proj='demo/essay', msg=q3, role='user'),
        dict(msg_id='u_exam', date=d2, agent='codex', sid='s-exam', proj='demo/exam', msg=q4, role='user'),
        dict(msg_id='u_audio', date=d3, agent='claude-code', sid='s-audio', proj='demo/audio', msg=q5, role='user'),
        dict(msg_id='u_old', date=d4, agent='codex', sid='s-old', proj='demo/old', msg=q6, role='user'),
        dict(msg_id='u_redact', date=d1, agent='claude-code', sid='s-redact', proj='demo/wood', msg=q7, role='user'),
        dict(msg_id='u_xss', date=d1, agent='codex', sid='s-xss', proj='demo/xss', msg=q8, role='user'),
    ])
    write_jsonl(box.data / 'ai_messages.jsonl', [
        dict(msg_id='a_wood_1', date=d1, agent='codex', sid='s-wood-1', proj='demo/wood', msg=a1, role='assistant'),
        dict(msg_id='a_exam', date=d2, agent='codex', sid='s-exam', proj='demo/exam', msg=a2, role='assistant'),
        dict(msg_id='a_audio', date=d3, agent='claude-code', sid='s-audio', proj='demo/audio', msg=a3, role='assistant'),
    ])
    dump(box.data / 'layers/redact_list.json', {'公司': ['月影假社']})
    dump(box.data / 'themes.json', {'version': 1, 'themes': [{
        'id': 'wood', 'name': '木盒练习', 'boundary': '只做样品',
        'keywords': ['木盒'], 'dirs': [], 'status': 'active',
        'created_at': d4, 'updated_at': d4,
    }]})
    write_jsonl(box.data / 'profile/insights.jsonl', [
        dict(id='ins-1', status='active', type='say_do',
             fact='你说要把木盒做完，但最近只看到整理资料',
             evidence=[dict(date=d1, agent='codex', msg=q1)], reply=''),
        dict(id='ins-2', status='confirmed', type='flip',
             fact='你从整理资料切到直接交样品',
             evidence=[dict(date=d2, agent='codex', msg=q4)], reply=''),
        dict(id='ins-xss', status='active', type='pattern',
             fact='<img src=x onerror=window.__xss=1> 这句话是测试注入', evidence=[], reply=''),
    ])
    write_jsonl(box.data / 'user_writebacks.jsonl', [
        dict(id='wb-old', date=d3, source='manual', topic='wood',
             msg='线下已经刻好第一批木盒', ref='口头补充'),
    ])
    write_jsonl(box.data / 'promises.jsonl', [
        dict(id='p-1', date=d2, status='open', text='把木盒样品寄给三位朋友试用', topic='wood'),
    ])
    for name, text in {
        'evidence_brief': '# 证据底稿\n- %s 「%s」\n- %s 「%s」\n' % (d1, q1, d2, q4),
        'portrait': '# 你是谁\n\n## 一句话\n喜欢把木盒先做出来再改。\n\n- %s 「%s」\n' % (d1, q1),
        'habits': '# 跟你干活的规矩\n\n## 怎么沟通\n先给结论再动手。\n\n- %s 「%s」\n' % (d2, q4),
        'lines': '# 我手上的线\n\n- %s 「%s」\n- %s 「%s」\n' % (d1, q1, d2, q3),
        'noticed': '# 留意到的事\n\n- %s 「%s」\n' % (d2, q3),
        'ai-eyes': (
            '# AI 眼里的你\n\n## 在这里，你是什么样\n\n'
            '### Codex：木盒搭档\n主要在干：把木盒样品做出来\n怎么说话：先给结论再改\n'
            '代表原话：「%s」（%s，codex）\n\n'
            '### Claude Code：整理资料的帮手\n主要在干：整理资料和搭系统\n怎么说话：先列清单再动手\n'
            '代表原话：「%s」（%s）\n\n'
            '## AI 也看错过你\n'
            '「%s」（%s，codex）\n「%s」（%s）\n「%s」（%s，codex）\n「%s」（%s）\n'
        ) % (a1, d1, q2, d1, a1, d1, q2, d1, a2, d2, q4, d2),
        'timeline': '# 这几个月\n\n- %s 「%s」\n- %s 「%s」\n' % (d1, q1, d2, q4),
        'note': '# 镜中来信 · %s\n\n这段时间你先把木盒样品交了出去，也还惦记着把资料整理清楚。\n\n接下来先做一件给别人看的粗版。\n' % d1,
    }.items():
        write(box.profile / (name + '.md'), text)
    dump(box.profile / 'eyes_script.json', {})
    stats = box.data / 'stats_agents.json'
    dump(stats, {'codex': {'msgs': 30}, 'claude-code': {'msgs': 20}, 'cursor': {'msgs': 5}})
    # 自检要求统计文件不早于语料文件。
    stamp = (box.data / 'corpus_dedup.jsonl').stat().st_mtime + 5
    os.utime(stats, (stamp, stamp))
    return site


# ===== 1. _desk.py 数据组装与脱敏 =====

def test_desk_empty_directory_returns_safe_payload(box):
    import _desk
    payload = _desk.build_desk_payload(str(box.data), '30d', include_offline_snapshots=True)
    assert payload['range'] == '30d'
    assert [r['id'] for r in payload['ranges']] == ['30d', '90d', 'all']
    assert payload['meta']['message_count'] == 0
    assert payload['meta']['total_corpus_count'] == 0
    assert payload['meta']['blank_days'] == 0
    assert payload['span']['note'] == '还没有可展示的原话。'
    assert payload['prep_items'] == [] and payload['shipped_objects'] == [] and payload['unshipped_objects'] == []
    assert payload['overflow_objects'] == [] and payload['search_samples'] == []
    assert payload['compare_default']['headline'] == '还没有两件事可以对照。'
    assert payload['letter']['paragraphs'] == ['还没有来信。聊天里没提到的进展，可以在下面补上。']
    assert payload['ai_eyes']['agents'] == [] and payload['ai_eyes']['misreads'] == []
    assert payload['headline']['total_actions'] == 0
    assert set(payload['offline_snapshots']) == {'30d', '90d', 'all'}


def test_desk_small_corpus_without_profile_still_works(box):
    import _desk
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=2)).isoformat()
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_1', date=d1, agent='codex', sid='s-1', proj='demo/wood', msg='我打算整理资料，先重整木盒记录', role='user'),
        dict(msg_id='u_2', date=d1, agent='codex', sid='s-1', proj='demo/wood', msg='今天把木盒样品投递出去了', role='user'),
    ])
    payload = _desk.build_desk_payload(str(box.data), '30d')
    assert payload['meta']['message_count'] == 2
    assert payload['meta']['agent_count'] == 1
    assert payload['headline']['prep_count'] == 1
    assert payload['headline']['shipped_count'] == 1
    assert payload['headline']['total_actions'] == 2
    assert payload['prep_items'] and payload['prep_items'][0]['short']
    assert payload['shipped_objects'] and payload['shipped_objects'][0]['shipped_count'] == 1
    assert payload['letter']['paragraphs'][0].startswith('还没有来信')
    assert payload['letter']['claims'] == [] and payload['letter']['writebacks'] == []
    # 没有 profile/ai-eyes.md 时仍能按语料统计出工具卡片。
    names = {a['id'] for a in payload['ai_eyes']['agents']}
    assert 'codex' in names


def test_desk_ranges_blank_days_and_invalid_range_fallback(box):
    import _desk
    today = dt.date(2026, 12, 17)
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_1', date='2026-06-01', agent='codex', sid='s1', proj='demo/old', msg='旧项目已经上线发布了', role='user'),
        dict(msg_id='u_2', date='2026-10-01', agent='codex', sid='s2', proj='demo/mid', msg='我打算整理资料，重新搭系统', role='user'),
        dict(msg_id='u_3', date='2026-10-02', agent='codex', sid='s2', proj='demo/mid', msg='今天模考成绩出来了，考了 90 分', role='user'),
        dict(msg_id='u_4', date='2026-12-12', agent='claude-code', sid='s3', proj='demo/wood', msg='我打算整理资料，先把木盒资料归好', role='user'),
        dict(msg_id='u_5', date='2026-12-13', agent='claude-code', sid='s3', proj='demo/wood', msg='准备重构木盒工具，先理清流程', role='user'),
        dict(msg_id='u_6', date='2026-12-14', agent='codex', sid='s4', proj='demo/wood', msg='今天把木盒样品投递出去，收到了付费反馈', role='user'),
        # 很晚才发生的未来记录不应该出现在任何时间窗里。
        dict(msg_id='u_7', date='2027-06-01', agent='codex', sid='s5', proj='demo/future', msg='未来才发生的一件事，已经上线发布了', role='user'),
    ])
    p30 = _desk.build_desk_payload(str(box.data), '30d', today=today)
    assert p30['range'] == '30d'
    assert p30['meta']['message_count'] == 3
    assert p30['meta']['total_corpus_count'] == 6
    assert p30['meta']['data_latest_date'] == '2026-12-14'
    assert p30['meta']['blank_days'] == 3
    assert p30['span'] == {
        'from': '2026-11-18', 'to': '2026-12-17',
        'note': '最后一条记录在 2026-12-14，距今 3 天。',
    }
    assert p30['headline']['prep_count'] == 2 and p30['headline']['shipped_count'] == 1
    assert p30['headline']['total_actions'] == 3
    assert p30['headline']['before_prefix'] == '最近 30 天，共记下'
    assert p30['headline']['peel_button'] == '去掉 2 次准备'

    p90 = _desk.build_desk_payload(str(box.data), '90d', today=today)
    assert p90['meta']['message_count'] == 5
    assert p90['headline']['prep_count'] == 3 and p90['headline']['shipped_count'] == 2
    assert p90['span']['from'] == '2026-09-19' and p90['span']['to'] == '2026-12-17'

    pall = _desk.build_desk_payload(str(box.data), 'all', today=today)
    assert pall['meta']['message_count'] == 6
    assert pall['span']['from'] == '2026-06-01' and pall['span']['to'] == '2026-12-17'
    assert pall['headline']['prep_count'] == 3 and pall['headline']['shipped_count'] == 3
    assert pall['headline']['total_actions'] == 6
    assert pall['headline']['before_prefix'] == '全部记录里，共记下'
    assert pall['headline']['after_prefix'] == '全部记录里，真正做出结果的有'

    offline = _desk.build_desk_payload(str(box.data), '90d', include_offline_snapshots=True, today=today)
    assert offline['range'] == '90d'
    assert set(offline['offline_snapshots']) == {'30d', '90d', 'all'}
    # 当前时间窗已经放在顶层，离线快照不再重复保存它的那一份。
    assert offline['offline_snapshots']['90d'] is None
    assert offline['meta']['message_count'] == 5
    assert {k: v['meta']['message_count'] for k, v in offline['offline_snapshots'].items() if v is not None} == {
        '30d': 3, 'all': 6}
    assert {k: v['range'] for k, v in offline['offline_snapshots'].items() if v is not None} == {
        '30d': '30d', 'all': 'all'}

    for bad in ('bad', '', '1d', None, 30, '7d'):
        fallback = _desk.build_desk_payload(str(box.data), bad, today=today)
        assert fallback['range'] == '30d'
        assert fallback['headline']['before_prefix'] == '最近 30 天，共记下'
        assert fallback['offline_snapshots'] == {}

    # 最新记录距今超过 30 天时，时间窗以最后一条记录为终点，并如实标注空白期。
    blank = _desk.build_desk_payload(str(box.data), '30d', today=dt.date(2027, 1, 20))
    assert blank['meta']['blank_days'] == 37
    assert blank['meta']['data_latest_date'] == '2026-12-14'
    assert blank['span']['to'] == '2026-12-14'
    assert blank['span']['from'] == '2026-11-15'
    assert blank['span']['note'] == '最后一条记录在 2026-12-14，距今 37 天。'


def test_desk_short_phrase_cleans_paths_code_greetings_and_matches_eight_icons(box):
    import _desk
    assert _desk._short('你好，帮我重构这个项目，文件在 C:\\Users\\u\\secret.txt') == '重构这个项目'
    assert _desk._short(
        '麻烦你，我打算整理资料，顺便看看 `ls -la` 和 https://example.com/a 还有 C:\\Users\\demo\\note.md'
    ) == '我打算整理资料'
    long_phrase = _desk._short(
        '你好，帮我把 C:\\Users\\虚构用户\\Desktop\\草稿.md 里贴的代码看看，先研究一下这个流程怎么走'
    )
    assert long_phrase == '先研究怎么做'
    for forbidden in ('你好', 'C:\\', '草稿.md', '代码', 'http'):
        assert forbidden not in long_phrase
    assert _desk._short('你好，谢谢') == ''
    assert _desk._short('我打算用代码写一个自动整理资料的小工具') == '整理手头的资料'

    # 八种通用插画都能被关键词自动匹配，未命中时落到 folder。
    matched = {
        'exam': _desk._icon('行测真题复习', True),
        'code': _desk._icon('代码脚本项目开发', False),
        'doc': _desk._icon('写博客文章简历', False),
        'audio': _desk._icon('英语口语录音听力', True),
        'headphone': _desk._icon('播客剪辑视频', False),
        'blueprint': _desk._icon('架构设计规划方案', False),
        'ticket': _desk._icon('习惯健康锻炼日程', False),
        'folder': _desk._icon('随便聊聊吧', False),
    }
    assert matched == {key: key for key in matched}
    template = TEMPLATE.read_text(encoding='utf-8')
    for icon in matched:
        assert 'id="art-%s"' % icon in template

    # 真实 payload 里的准备短语也要把路径、代码和寒暄清掉。
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_1', date=d1, agent='codex', sid='s1', proj='demo/wood',
             msg='你好，帮我重构这个项目，文件在 C:\\Users\\u\\secret.txt', role='user'),
        dict(msg_id='u_2', date=d1, agent='codex', sid='s1', proj='demo/note',
             msg='麻烦你，我打算整理资料，顺便看看 `ls -la` 和 https://example.com/a', role='user'),
    ])
    payload = _desk.build_desk_payload(str(box.data), '30d')
    shorts = [item['short'] for item in payload['prep_items']]
    assert '重构这个项目' in shorts and '我打算整理资料' in shorts
    for item in payload['prep_items']:
        assert not any(bad in item['short'] for bad in ('你好', 'C:\\', 'https://', '`'))
        assert 'C:\\Users' not in item['full']


def test_desk_unique_prep_counts_include_hidden_fragments(box):
    import _desk
    d = dt.date.today().isoformat()
    messages = ['重构订单模块'] * 4 + ['12都想做呀', '我想做', '这个先放着', '重构搜索页面']
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id=str(i), date=d, agent='codex', sid=str(i), proj='demo/wood', msg=msg)
        for i, msg in enumerate(messages)])
    view = _desk.build_desk_payload(box.data)
    assert view['headline']['prep_count'] == 7
    assert view['headline']['total_actions'] == 7
    assert [item['short'] for item in view['prep_items']] == ['重构搜索页面', '重构订单模块 ×4']
    assert not _desk._short('12都想做呀') and not _desk._short('这个先放着')


def test_desk_unique_titles_preserve_sources_and_count_actions(box):
    import _desk
    d = dt.date.today().isoformat()
    rows = [('a1b2c3d4', '今天模考考完了'), ('deab1234', '根据材料，模考成绩如何计算。A.成绩 B.分数'),
            ('e123abcd', '。这次考试成绩出来了'), ('ab012345', '我打算整理资料复习考试'),
            ('work/wordmirror', '尊敬的读者：我们已发布'), ('E--agent-wordmirror', '新版本已经发布了'),
            ('work/blue-skillhub', '下列说法正确的是：已经上线。A.甲 B.乙'),
            ('abc12345', '已经发布了样品'), ('def12345', '昨晚已经上线了')]
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id=str(i), date=d, agent='codex', sid=str(i), proj=proj, msg=msg)
        for i, (proj, msg) in enumerate(rows)])
    view = _desk.build_desk_payload(box.data)
    objects = view['shipped_objects'] + view['unshipped_objects'] + view['overflow_objects']
    by_name = {o['title']: o for o in objects}
    assert len(objects) == len(by_name) == 4
    assert set(by_name) == {'考试与练习', '其他记录', 'wordmirror', 'blue-skillhub'}
    assert all(o['badge_text'] == o['title'][:7] for o in objects)
    exam = by_name['考试与练习']
    assert (exam['shipped_count'], exam['prep_count'], len(exam['sources'])) == (3, 1, 4)
    assert exam['quote_note'] == rows[0][1]
    assert by_name['wordmirror']['shipped_count'] == 2
    assert not by_name['blue-skillhub']['quote_note'] and '推进 1 次' in by_name['blue-skillhub']['summary']
    h = view['headline']
    assert h['total_actions'] == h['prep_count'] + h['shipped_action_count'] == 9
    assert h['shipped_count'] == h['result_count'] == 4
    assert '剩下 8 次推进，落在 4 件事上' in h['peel_hint']


def test_desk_privacy_redaction_and_exclusion_everywhere(box):
    import _desk
    today = '2026-12-17'
    secrets = ['秘密原话甲', '秘密原话乙', '秘密原话丙', '秘密原话丁', '秘密原话戊',
               '月影假社', '虚构暗号', '被排除工具', '私密目录']
    q_redact = '我打算整理资料，联系人虚构暗号，合作方月影假社'
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_ok', date='2026-12-14', agent='codex', sid='s-ok', proj='demo/wood',
             msg='今天把木盒样品投递出去，收到反馈', role='user'),
        dict(msg_id='u_redact', date='2026-12-14', agent='claude-code', sid='s-redact', proj='demo/wood',
             msg=q_redact, role='user'),
        dict(msg_id='u_cursor', date='2026-12-14', agent='cursor', sid='s-cur', proj='demo/wood',
             msg='秘密原话甲来自被排除工具', role='user'),
        dict(msg_id='u_dir', date='2026-12-14', agent='codex', sid='s-dir', proj='demo/私密目录/子项目',
             msg='秘密原话乙来自被排除目录', role='user'),
        dict(msg_id='u_dash', date='2026-12-14', agent='codex', sid='s-dir2', proj='C--Users-fake-私密目录-demo',
             msg='秘密原话丙来自编码目录', role='user'),
        dict(msg_id='u_abs', date='2026-12-10', agent='claude-code', sid='s-dir3', proj='E:\\Secret\\Lab\\demo',
             msg='秘密原话戊来自绝对目录', role='user'),
        dict(msg_id='u_visible2', date='2026-12-10', agent='codex', sid='s-ok2', proj='demo/wood',
             msg='我打算重构木盒记录工具', role='user'),
    ])
    write_jsonl(box.data / 'ai_messages.jsonl', [
        dict(msg_id='a_ok', date='2026-12-14', agent='codex', sid='s-ok', proj='demo/wood',
             msg='正常回复：木盒样品先记下来', role='assistant'),
        dict(msg_id='a_blocked', date='2026-12-14', agent='codex', sid='s-dir', proj='demo',
             msg='秘密原话丁在 AI 回复里', role='assistant'),
        dict(msg_id='a_redact', date='2026-12-14', agent='claude-code', sid='s-redact', proj='',
             msg='回复里提到月影假社和虚构暗号', role='assistant'),
    ])
    dump(box.data / 'layers/redact_list.json', {'姓名': ['虚构暗号'], '公司': ['月影假社']})
    dump(box.data / 'privacy/exclude.json', {'agents': ['cursor'], 'dirs': ['私密目录', 'E:\\Secret\\Lab']})
    write_jsonl(box.data / 'user_writebacks.jsonl', [
        dict(id='wb-ok', date='2026-12-14', topic='wood', msg='正常线下记录', proj='demo/wood'),
        dict(id='wb-redact', date='2026-12-14', topic='wood', msg='来自月影假社的记录'),
        dict(id='wb-dir', date='2026-12-14', topic='wood', msg='私密目录里的记录', proj='demo/私密目录/sub'),
    ])
    write_jsonl(box.data / 'profile/insights.jsonl', [
        dict(id='ins-ok', status='active', type='pattern', fact='你最近在整理木盒资料',
             evidence=[dict(date='2026-12-14', agent='claude-code', msg=q_redact)]),
        dict(id='ins-dir', status='active', type='say_do', fact='这条发现来自私密目录',
             evidence=[dict(date='2026-12-14', agent='codex', msg='秘密原话乙来自被排除目录',
                            proj='demo/私密目录/子项目')]),
        dict(id='ins-agent', status='active', type='pattern', fact='来自被排除工具的发现',
             evidence=[dict(date='2026-12-14', agent='cursor', msg='秘密原话甲来自被排除工具')]),
    ])
    write_jsonl(box.data / 'promises.jsonl', [
        dict(id='p-ok', date='2026-12-14', status='open', text='把木盒寄给朋友', proj='demo/wood'),
        dict(id='p-dir', date='2026-12-14', status='open', text='私密目录里的承诺', proj='demo/私密目录/x'),
    ])

    # 搜索与上下文查询先过滤来源，再脱敏。
    everything = _desk.search_corpus(str(box.data), '', limit=200)
    assert {r['msg_id'] for r in everything} == {'u_ok', 'u_redact', 'u_visible2'}
    dumped = json.dumps(everything, ensure_ascii=False)
    for secret in secrets:
        assert secret not in dumped
    assert next(r for r in everything if r['msg_id'] == 'u_redact')['msg'] == '我打算整理资料，联系人[已脱敏]，合作方[已脱敏]'
    assert _desk.search_corpus(str(box.data), '秘密原话') == []
    assert _desk.search_corpus(str(box.data), '秘密原话', agent='cursor') == []
    redacted_hit = _desk.search_corpus(str(box.data), '月影假社')
    assert [r['msg_id'] for r in redacted_hit] == ['u_redact'] and '月影假社' not in str(redacted_hit)
    assert [r['msg_id'] for r in _desk.search_corpus(str(box.data), '重构', agent='codex')] == ['u_visible2']
    assert len(_desk.search_corpus(str(box.data), '木盒', limit=1)) == 1
    assert len(_desk.search_corpus(str(box.data), '', limit=500)) == 3

    ctx_blocked = _desk.fetch_context(str(box.data), 's-dir')
    assert ctx_blocked == []
    assert _desk.fetch_context(str(box.data), 's-cur') == []
    ctx_ok = _desk.fetch_context(str(box.data), 's-ok', '2026-12-14', 'codex', 2)
    assert {r['msg_id'] for r in ctx_ok} == {'u_ok', 'a_ok'}
    ctx_redacted = _desk.fetch_context(str(box.data), 's-redact')
    assert {r['msg_id'] for r in ctx_redacted} == {'u_redact', 'a_redact'}
    ctx_dump = json.dumps(ctx_redacted, ensure_ascii=False)
    for secret in secrets:
        assert secret not in ctx_dump
    assert '[已脱敏]' in ctx_dump
    assert _desk.fetch_context(str(box.data), '') == []
    with pytest.raises(ValueError):
        _desk.fetch_context(str(box.data), 's-ok', '2026-13-40')

    payload = _desk.build_desk_payload(str(box.data), 'all', include_offline_snapshots=True, today=today)
    serialized = json.dumps(payload, ensure_ascii=False)
    for secret in secrets:
        assert secret not in serialized, secret
    assert '[已脱敏]' in serialized
    assert all(item['full'].find('虚构暗号') == -1 for item in payload['prep_items'])
    assert any('[已脱敏]' in item['full'] for item in payload['prep_items'])
    object_sources = [src for obj in (payload['shipped_objects'] + payload['unshipped_objects'] + payload['overflow_objects'])
                      for src in obj['sources']]
    assert {src['msg_id'] for src in object_sources} <= {'u_ok', 'u_redact', 'u_visible2'}
    assert all(not any(secret in str(obj) for secret in secrets)
               for obj in payload['shipped_objects'] + payload['unshipped_objects'] + payload['overflow_objects'])
    assert {r['msg_id'] for r in payload['search_samples']} == {'u_ok', 'u_redact', 'u_visible2'}
    assert all(not any(secret in json.dumps(r, ensure_ascii=False) for secret in secrets)
               for r in payload['search_samples'])
    assert {r['id'] for r in payload['letter']['writebacks']} == {'wb-ok', 'wb-redact'}
    assert [c['id'] for c in payload['letter']['claims']] == ['ins-ok']
    assert '[已脱敏]' in json.dumps(payload['letter']['claims'], ensure_ascii=False)
    assert [p['id'] for p in payload['promises']] == ['p-ok']
    assert 'cursor' not in {a['id'] for a in payload['ai_eyes']['agents']}
    assert {'codex', 'claude-code'} <= {a['id'] for a in payload['ai_eyes']['agents']}


def test_desk_privacy_rule_file_validation(box):
    import _desk
    bad_values = [
        (['not', 'dict'], '请检查隐私排除清单'),
        ({'dirs': '私密目录'}, '隐私排除清单里每一项都要写成文字'),
        ({'agents': [1, 2]}, '隐私排除清单里每一项都要写成文字'),
    ]
    for value, message in bad_values:
        dump(box.data / 'privacy/exclude.json', value)
        with pytest.raises(ValueError, match=message):
            _desk.Privacy(str(box.data))


def test_desk_refute_claim_and_offline_writeback(box):
    import _common as common
    import _desk
    write_jsonl(box.profile / 'insights.jsonl', [
        dict(id='ins-a', status='active', type='say_do', fact='你说过要先整理资料',
             evidence=[dict(date='2026-12-01', agent='codex', msg='我打算整理资料')], reply=''),
        dict(id='ins-b', status='confirmed', type='flip', fact='你从整理切到交付'),
    ])
    before = read_jsonl(box.profile / 'insights.jsonl')

    result = _desk.refute_claim(str(box.data), 'ins-a', 'insight', '木盒练习', '这句说得不对。',
                                '线下已经寄出样品', today='2026-12-17')
    assert result['id'] == 'ins-a' and result['status'] == 'dismissed'
    expected_reply = '这句说得不对。；木盒练习；线下已经寄出样品'
    assert result['reply'] == expected_reply
    writeback = result['writeback']
    assert writeback['id'].startswith('wb-') and len(writeback['id']) > 8
    assert writeback['date'] == '2026-12-17'
    assert writeback['source'] == 'desk' and writeback['topic'] == '纠正'
    assert writeback['msg'] == '线下已经寄出样品'
    assert writeback['ref'] == '页面更正：ins-a 木盒练习'

    insights = read_jsonl(box.profile / 'insights.jsonl')
    assert insights[0]['status'] == 'dismissed'
    assert insights[0]['reply'] == insights[0]['user_reply'] == expected_reply
    assert insights[1] == before[1]
    writebacks = read_jsonl(box.data / 'user_writebacks.jsonl')
    assert writebacks == [writeback]
    # 字段类型与 self_check.py 的账本校验保持一致。
    assert common.read_source_ledger(box.data / 'user_writebacks.jsonl') == [writeback]
    active, replaced, bad = common.read_active_writebacks(str(box.data))
    assert len(active) == 1 and replaced == set() and bad == 0
    for row in read_jsonl(box.profile / 'insights.jsonl'):
        assert isinstance(row.get('id'), str) and row['id'].strip()
        assert row.get('status') in ('active', 'confirmed', 'dismissed', 'archived')
        assert isinstance(row.get('fact'), str) and row['fact'].strip()

    # 不填线下事实时只改发现，不新增写回。
    second = _desk.refute_claim(str(box.data), 'ins-b', 'insight', today='2026-12-17')
    assert second == {'id': 'ins-b', 'status': 'dismissed', 'reply': '这句说得不对。'}
    assert len(read_jsonl(box.data / 'user_writebacks.jsonl')) == 1
    assert read_jsonl(box.profile / 'insights.jsonl')[1]['status'] == 'dismissed'

    # 非 insight 来源不改洞察文件，只新增一条线下写回。
    insights_before = (box.profile / 'insights.jsonl').read_bytes()
    note_result = _desk.refute_claim(str(box.data), 'note-1', 'note', offline_fact='线下补记到备忘录',
                                     today='2026-12-18')
    assert note_result['reply'] == '线下补记到备忘录'
    assert note_result['writeback']['topic'] == '纠正'
    assert note_result['writeback']['ref'] == '页面更正：note-1'
    assert note_result['writeback']['msg'] == '线下补记到备忘录'
    assert (box.profile / 'insights.jsonl').read_bytes() == insights_before

    # 空白或找不到编号时要报错，且不留下半截记录。
    with pytest.raises(ValueError, match='请选择要划掉的那句话'):
        _desk.refute_claim(str(box.data), '   ', 'insight')
    with pytest.raises(ValueError, match='没找到这条发现'):
        _desk.refute_claim(str(box.data), 'ins-missing', 'insight')
    write_jsonl(box.profile / 'insights.jsonl', [
        dict(id='ins-dup', status='active', fact='重复一'),
        dict(id='ins-dup', status='active', fact='重复二'),
    ])
    with pytest.raises(ValueError, match='编号重复'):
        _desk.refute_claim(str(box.data), 'ins-dup', 'insight')
    assert len(read_jsonl(box.profile / 'insights.jsonl')) == 2

    # add_offline_writeback 的字段整理、默认值与日期校验。
    row = _desk.add_offline_writeback(str(box.data), '  手动补记线下事实  ', '  木盒  ', '2026-12-02', '  ')
    assert row['msg'] == '手动补记线下事实'
    assert row['topic'] == '木盒' and row['date'] == '2026-12-02'
    assert row['ref'] == '页面补充' and row['source'] == 'desk'
    row_default = _desk.add_offline_writeback(str(box.data), '默认主题', '')
    assert row_default['topic'] == 'general' and row_default['ref'] == '页面补充'
    assert row_default['date'] == dt.date.today().isoformat()
    assert read_jsonl(box.data / 'user_writebacks.jsonl')[-1] == row_default
    with pytest.raises(ValueError, match='请写下实际发生的事'):
        _desk.add_offline_writeback(str(box.data), '   ')
    with pytest.raises(ValueError):
        _desk.add_offline_writeback(str(box.data), '有效内容', date='2026-02-30')


def test_desk_writes_blocked_in_skill_dir_and_readonly_files(box):
    import _desk
    with pytest.raises(ValueError, match='不能把个人记录写进技能目录'):
        _desk.add_offline_writeback(str(SKILL), '不该写进技能目录')
    with pytest.raises(ValueError, match='不能把个人记录写进技能目录'):
        _desk.refute_claim(str(SKILL), 'ins-any', offline_fact='不该写进技能目录')
    with pytest.raises(ValueError, match='不能把个人记录写进技能目录'):
        _desk.refute_claim(str(SCRIPTS), 'ins-any')
    assert not (SKILL / 'user_writebacks.jsonl').exists()
    assert not (SKILL / 'profile/insights.jsonl').exists()

    # 现有账本只读时，底层写入必须触发 PermissionError，且原内容不变。
    ledger = box.data / 'user_writebacks.jsonl'
    original = [dict(id='wb-keep', date='2026-12-01', source='manual', topic='wood', msg='原有记录', ref='保留')]
    write_jsonl(ledger, original)
    before = ledger.read_bytes()
    if os.name == 'nt':
        os.chmod(ledger, stat.S_IREAD)
        try:
            with pytest.raises(PermissionError):
                _desk.add_offline_writeback(str(box.data), '只读时写不进去')
        finally:
            os.chmod(ledger, stat.S_IWRITE)
        assert ledger.read_bytes() == before
    else:
        os.chmod(box.data, 0o500)
        try:
            with pytest.raises(PermissionError):
                _desk.add_offline_writeback(str(box.data), '只读目录写不进去')
        finally:
            os.chmod(box.data, 0o700)
        assert ledger.read_bytes() == before

    insights = box.profile / 'insights.jsonl'
    write_jsonl(insights, [dict(id='ins-ro', status='active', type='say_do', fact='只读测试')])
    before_insights = insights.read_bytes()
    if os.name == 'nt':
        os.chmod(insights, stat.S_IREAD)
        try:
            with pytest.raises(PermissionError):
                _desk.refute_claim(str(box.data), 'ins-ro', 'insight')
        finally:
            os.chmod(insights, stat.S_IWRITE)
        assert insights.read_bytes() == before_insights
    # 未留下临时文件或锁文件。
    assert not list(box.data.glob('*.lock'))
    assert not list(box.profile.glob('*.tmp'))


# ===== 2. _server.py 安全边界与全路由闭环 =====

def http_request(port, method, path, *, body=None, headers=None, host=None, timeout=10):
    """发一条原始 HTTP 请求，方便伪造 Host、Origin、Referer 等请求头。"""
    conn = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        header_list = list(headers.items()) if isinstance(headers, dict) else list(headers or [])
        has_host = any(k.lower() == 'host' for k, _ in header_list)
        # 统一自己写 Host 头，方便构造伪造、重复或缺失的场景。
        conn.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
        if host:
            for value in (host if isinstance(host, (list, tuple)) else [host]):
                conn.putheader('Host', value)
        elif not has_host:
            conn.putheader('Host', '127.0.0.1:%d' % port)
        for key, value in header_list:
            conn.putheader(key, value)
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else body.encode('utf-8')
            if not any(k.lower() == 'content-length' for k, _ in header_list):
                conn.putheader('Content-Length', str(len(data)))
        conn.endheaders(data)
        resp = conn.getresponse()
        raw = resp.read()
        return SimpleNamespace(status=resp.status,
                               headers={k.lower(): v for k, v in resp.getheaders()},
                               data=raw, text=raw.decode('utf-8', 'replace'))
    finally:
        conn.close()


def json_body(response):
    assert 'application/json' in response.headers.get('content-type', '')
    return json.loads(response.text)


@contextmanager
def running_server(box, project_dir=None):
    import _server
    server = _server.create_server(str(box.data), port=0, project_dir=str(project_dir or box.project))
    thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
    thread.start()
    try:
        yield SimpleNamespace(server=server, port=server.server_port, token=server.token,
                              origin='http://127.0.0.1:%d' % server.server_port,
                              localhost_origin='http://localhost:%d' % server.server_port)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


def post_json(port, path, payload, *, token=None, origin=None, headers=None):
    all_headers = {'Content-Type': 'application/json'}
    if token is not None:
        all_headers['X-WM-Token'] = token
    if origin is not None:
        all_headers['Origin'] = origin
    if headers:
        all_headers.update(headers)
    body = payload if isinstance(payload, (str, bytes)) else json.dumps(payload, ensure_ascii=False)
    return http_request(port, 'POST', path, body=body, headers=all_headers)


def test_server_warms_all_ranges_once_and_invalidates_cache(box, monkeypatch):
    import _desk
    build_site(box)
    reads = []
    original = _desk._corpus

    def tracked(data, policy, replies=False):
        reads.append(replies)
        return original(data, policy, replies)

    monkeypatch.setattr(_desk, '_corpus', tracked)
    with running_server(box) as srv:
        def fetch(key):
            response = http_request(srv.port, 'GET', '/api/desk?range=' + key)
            assert response.status == 200
            view = json_body(response)
            assert view['range'] == key and not view['offline_snapshots']
            return view

        assert http_request(srv.port, 'GET', '/?range=90d').status == 200
        for key, count in [('all', 8), ('30d', 6), ('90d', 7)]:
            assert fetch(key)['meta']['message_count'] == count
        assert reads == [False, True]
        path = box.data / 'privacy/redact.txt'
        write(path, '木盒')
        assert '木盒' not in json.dumps(fetch('30d'), ensure_ascii=False)
        path.unlink()
        assert '木盒' in json.dumps(fetch('all'), ensure_ascii=False)
        assert reads == [False, True] * 3
        assert post_json(srv.port, '/api/writeback/add', {'msg': '样品已寄出'}, token=srv.token).status == 200
        assert srv.server.desk_cache is None
        assert fetch('90d')['letter']['writebacks'][-1]['msg'] == '样品已寄出'
        assert reads == [False, True] * 4


def test_server_security_boundary_and_headers(box):
    import _server
    build_site(box)
    with pytest.raises(ValueError):
        _server.create_server(str(box.data), port=70000)
    with pytest.raises(ValueError):
        _server.create_server(str(box.data), port='0')
    with pytest.raises(ValueError):
        _server.create_server(str(box.data), port=True)

    with running_server(box) as srv:
        # 伪造 Host、重复 Host、错误端口都应被拒绝。
        for host in ('evil.example', 'evil.example:%d' % srv.port, '127.0.0.1:1',
                     ['127.0.0.1:%d' % srv.port, 'localhost:%d' % srv.port]):
            resp = http_request(srv.port, 'GET', '/', host=host)
            assert resp.status == 403, host
            assert json_body(resp)['ok'] is False
        # 带协议和主机名的请求目标不允许。
        resp = http_request(srv.port, 'GET', 'http://evil.example/')
        assert resp.status == 403

        gate = {'idea': '木盒', 'keywords': ''}
        # 缺少或错误的令牌一律拒绝。
        resp = post_json(srv.port, '/api/gate/check', gate, origin=srv.origin)
        assert resp.status == 403
        resp = post_json(srv.port, '/api/gate/check', gate, token='0' * 64, origin=srv.origin)
        assert resp.status == 403
        resp = post_json(srv.port, '/api/gate/check', gate, token='', origin=srv.origin)
        assert resp.status == 403

        # 跨站 Origin 与 Referer 前缀绕过都要拒绝。
        for origin in ('http://evil.example', 'null',
                       'http://127.0.0.1:%d.evil.com' % srv.port,
                       'http://localhost:%d.evil.com' % srv.port):
            resp = post_json(srv.port, '/api/gate/check', gate, token=srv.token, origin=origin)
            assert resp.status == 403, origin
        for referer in ('http://evil.example/page',
                        'http://127.0.0.1:%d.evil.com/page' % srv.port,
                        'http://localhost:%d.evil.com/page' % srv.port):
            resp = post_json(srv.port, '/api/gate/check', gate, token=srv.token,
                             headers={'Referer': referer})
            assert resp.status == 403, referer

        # 合法令牌配合本机 Origin、本机 Referer 或按约定省略时允许提交。
        for headers in ({'Origin': srv.origin}, {'Referer': srv.origin + '/'},
                        {'Origin': srv.localhost_origin},
                        {'Origin': srv.origin, 'Referer': srv.origin + '/index.html'}, {}):
            resp = post_json(srv.port, '/api/gate/check', gate, token=srv.token, headers=headers)
            assert resp.status == 200, headers
            body = json_body(resp)
            assert body['ok'] is True and body['idea'] == '木盒'

        # 超大请求体返回 413。
        big = json.dumps({'idea': '长' * 40000}, ensure_ascii=False).encode('utf-8')
        assert len(big) > 64 * 1024
        resp = post_json(srv.port, '/api/gate/check', big, token=srv.token, origin=srv.origin)
        assert resp.status == 413
        assert '64 KB' in json_body(resp)['error']

        # 非法 JSON、非对象 JSON、非有限数字都返回 400。
        for raw in (b'{bad json', b'[]', b'"text"', b'{"idea": NaN}', b'\xff\xfe'):
            resp = post_json(srv.port, '/api/gate/check', raw, token=srv.token, origin=srv.origin)
            assert resp.status == 400, raw
            assert json_body(resp)['ok'] is False
        # Content-Length 不合法时返回 400。
        resp = post_json(srv.port, '/api/gate/check', gate, token=srv.token, origin=srv.origin,
                         headers={'Content-Length': 'abc'})
        assert resp.status == 400

        # 成功与失败响应都带安全响应头。
        for resp in (http_request(srv.port, 'GET', '/api/desk'),
                     http_request(srv.port, 'GET', '/', host='evil.example')):
            assert resp.headers.get('x-content-type-options') == 'nosniff'
            assert resp.headers.get('referrer-policy') == 'no-referrer'
            assert resp.headers.get('cache-control') == 'no-store'
            assert resp.headers.get('x-frame-options') == 'DENY'
            csp = resp.headers.get('content-security-policy', '')
            for part in ("default-src 'none'", "connect-src 'self'", "base-uri 'none'",
                         "form-action 'none'", "frame-ancestors 'none'"):
                assert part in csp
            assert 'unsafe-eval' not in csp
            for remote in ('http:', 'https:', '*'):
                assert remote not in csp
        # 未知路由返回 404，favicon 返回 204。
        assert http_request(srv.port, 'GET', '/no-such-page').status == 404
        favicon = http_request(srv.port, 'GET', '/favicon.ico')
        assert favicon.status == 204 and favicon.data == b''
        unknown_post = post_json(srv.port, '/api/unknown', {'x': 1}, token=srv.token, origin=srv.origin)
        assert unknown_post.status == 404


def test_server_full_routes_roundtrip_and_strict_self_check(box):
    site = build_site(box)
    today = site['today']
    later = (today + dt.timedelta(days=10)).isoformat()
    d_yesterday = (today - dt.timedelta(days=1)).isoformat()
    with running_server(box) as srv:
        # GET 页面与 API。
        home = http_request(srv.port, 'GET', '/')
        assert home.status == 200 and 'text/html' in home.headers['content-type']
        assert srv.token in home.text and '"mode":"live"' in home.text
        assert '言镜' in home.text and '/*__DESK_DATA__*/null' not in home.text

        desk_html = http_request(srv.port, 'GET', '/desk.html?range=90d')
        assert desk_html.status == 200 and 'text/html' in desk_html.headers['content-type']
        live_data, live_runtime = desk_constants(desk_html.text)
        assert live_runtime['mode'] == 'live' and live_runtime['token'] == srv.token
        assert live_runtime['archiveUrl'] == '/archive' and live_runtime['eyesUrl'] == '/eyes'
        assert live_runtime['exportUrl'] == '/api/export'
        assert live_data['range'] == '90d' and live_data['offline_snapshots'] == {}

        archive = http_request(srv.port, 'GET', '/archive')
        assert archive.status == 200 and 'text/html' in archive.headers['content-type']
        assert '<html' in archive.text.lower() and '言镜' in archive.text
        eyes = http_request(srv.port, 'GET', '/eyes')
        assert eyes.status == 200 and 'text/html' in eyes.headers['content-type']
        assert '<html' in eyes.text.lower()

        desk_resp = http_request(srv.port, 'GET', '/api/desk?range=90d')
        assert desk_resp.status == 200
        desk = json_body(desk_resp)
        assert desk['range'] == '90d'
        assert desk['meta']['message_count'] == 7
        assert desk['headline']['prep_count'] == 5 and desk['headline']['shipped_count'] == 2
        assert {a['id'] for a in desk['ai_eyes']['agents']} >= {'codex', 'claude-code'}
        assert desk['letter']['claims'] and desk['letter']['title'].startswith('镜中来信')
        assert http_request(srv.port, 'GET', '/api/desk?range=bogus').status == 200
        assert json.loads(http_request(srv.port, 'GET', '/api/desk?range=bogus').text)['range'] == '30d'

        search_resp = http_request(srv.port, 'GET', '/api/search?q=%E6%9C%A8%E7%9B%92')
        assert search_resp.status == 200
        search_body = json_body(search_resp)
        found_ids = {r['msg_id'] for r in search_body['results']}
        assert {'u_wood_1', 'u_wood_2', 'u_redact'} <= found_ids
        assert '月影假社' not in json.dumps(search_body, ensure_ascii=False)
        assert any('[已脱敏]' in r['msg'] for r in search_body['results'])
        only_cursor = json_body(http_request(srv.port, 'GET', '/api/search?q=%E6%9E%B6%E6%9E%84&agent=cursor'))
        assert [r['msg_id'] for r in only_cursor['results']] == ['u_essay']
        limited = json_body(http_request(srv.port, 'GET', '/api/search?q=%E6%9C%A8%E7%9B%92&limit=1'))
        assert len(limited['results']) == 1
        bad_limit = http_request(srv.port, 'GET', '/api/search?q=x&limit=abc')
        assert bad_limit.status == 400

        ctx_resp = http_request(
            srv.port, 'GET',
            '/api/ctx?sid=s-wood-1&date=%s&agent=codex&around=1' % site['d1'])
        assert ctx_resp.status == 200
        ctx_body = json_body(ctx_resp)
        assert {r['msg_id'] for r in ctx_body['messages']} == {'u_wood_1', 'a_wood_1'}
        assert json_body(http_request(srv.port, 'GET', '/api/ctx?sid='))['messages'] == []
        assert http_request(srv.port, 'GET', '/api/ctx?sid=s-wood-1&date=bad').status == 400

        # 导出单页必须是纯离线快照，不带实时令牌，且内嵌数据可独立解析。
        # 同目录即使已经有完整文字版和「AI 眼里的你」，独立导出也不能带出这两个旁页链接。
        write(box.html / 'index.html', '<!doctype html><title>完整文字版</title>')
        write(box.html / 'ai-eyes.html', '<!doctype html><title>AI 眼里的你</title>')
        export = http_request(srv.port, 'GET', '/api/export?range=90d')
        assert export.status == 200 and 'text/html' in export.headers['content-type']
        assert export.headers.get('content-disposition') == 'attachment; filename="desk.html"'
        assert srv.token not in export.text
        assert '/*__DESK_DATA__*/null' not in export.text
        export_data, export_runtime = desk_constants(export.text)
        assert export_runtime == {'mode': 'static', 'token': '', 'archiveUrl': '',
                                  'eyesUrl': '', 'exportUrl': ''}
        assert export_data['range'] == '90d'
        assert set(export_data['offline_snapshots']) == {'30d', '90d', 'all'}
        assert export_data['offline_snapshots']['90d'] is None
        assert export_data['offline_snapshots']['30d']['meta']['message_count'] == 6
        assert export_data['offline_snapshots']['all']['meta']['message_count'] == 8
        assert export_data['headline']['prep_count'] == 5
        for name in ('index.html', 'ai-eyes.html'):
            (box.html / name).unlink()

        # POST 路由：先运行看新坑，再依次管理计划、暂缓、划掉判断、补记线下事实。
        gate = post_json(srv.port, '/api/gate/check',
                         {'idea': '木盒', 'keywords': ['样品'], 'months': 12},
                         token=srv.token, origin=srv.origin)
        assert gate.status == 200
        gate_body = json_body(gate)
        assert gate_body['ok'] is True and gate_body['idea'] == '木盒'
        assert gate_body['active_bets'] == [] and gate_body['paused_freezes'] == []
        assert any('木盒' in row['msg'] for row in gate_body['history_samples'])
        assert '月影假社' not in json.dumps(gate_body, ensure_ascii=False)
        assert gate_body['promises'] and gate_body['promises'][0]['text'].startswith('把木盒样品')
        assert '--win' in gate_body['bet_command_template']
        # 参数错误按中文提示返回 400。
        bad_gate = post_json(srv.port, '/api/gate/check', {'idea': ' ', 'months': 12},
                             token=srv.token, origin=srv.origin)
        assert bad_gate.status == 400

        freeze1 = post_json(srv.port, '/api/freeze/add',
                            {'title': '做木盒网站', 'mode': 'pause', 'until': later,
                             'reason': '先把样品寄出去', 'theme': 'wood', 'note': '到期再看'},
                            token=srv.token, origin=srv.origin)
        assert freeze1.status == 200
        freeze1_body = json_body(freeze1)
        freeze1_id = freeze1_body['id']
        assert freeze1_id.startswith('frz-') and freeze1_body['ok'] is True
        assert freeze1_body['status'] == 'paused' and freeze1_body['title'] == '做木盒网站'
        wake = post_json(srv.port, '/api/freeze/status',
                         {'id': freeze1_id, 'status': 'woken', 'reason': '提前想做了'},
                         token=srv.token, origin=srv.origin)
        assert wake.status == 200
        wake_body = json_body(wake)
        assert wake_body['status'] == 'woken' and wake_body['wake_date'] == today.isoformat()
        assert wake_body['early_wake'] is True and wake_body['wake_reason'] == '提前想做了'

        freeze2 = json_body(post_json(
            srv.port, '/api/freeze/add',
            {'title': '做木盒日历', 'mode': 'pause', 'until': later, 'reason': '等有空'},
            token=srv.token, origin=srv.origin))
        freeze2_id = freeze2['id']
        assert freeze2_id.startswith('frz-') and freeze2_id != freeze1_id
        drop = post_json(srv.port, '/api/freeze/status',
                         {'item_id': freeze2_id, 'target_status': 'dropped', 'reason': '不做了'},
                         token=srv.token, origin=srv.origin)
        assert drop.status == 200 and json_body(drop)['status'] == 'dropped'
        bad_freeze_status = post_json(srv.port, '/api/freeze/status',
                                      {'id': freeze2_id, 'status': 'later'},
                                      token=srv.token, origin=srv.origin)
        assert bad_freeze_status.status == 400

        bet1_resp = post_json(srv.port, '/api/bet/add',
                              {'title': '寄出三个木盒样品', 'deadline': later,
                               'win_criteria': '收到三条试用反馈', 'stop_criteria': '两周没人回复就停',
                               'first_ship': '先寄出三个粗版', 'theme': 'wood'},
                              token=srv.token, origin=srv.origin)
        assert bet1_resp.status == 200
        bet1_body = json_body(bet1_resp)
        bet1_id = bet1_body.get('id') or bet1_body.get('bet', {}).get('id')
        assert bet1_id.startswith('bet-') and bet1_body['status'] == 'active'
        assert bet1_body['win_criteria'] == '收到三条试用反馈'
        bet2_resp = post_json(srv.port, '/api/bet/add',
                              {'title': '写一篇木盒尺寸文章', 'deadline': later,
                               'win_criteria': '发布文章', 'stop_criteria': '一周没动笔',
                               'first_ship': '先列提纲'},
                              token=srv.token, origin=srv.origin)
        assert bet2_resp.status == 200
        bet2_id = json_body(bet2_resp).get('id') or json_body(bet2_resp).get('bet', {}).get('id')
        assert bet2_id.startswith('bet-') and bet2_id != bet1_id

        settle = post_json(srv.port, '/api/bet/settle',
                           {'id': bet1_id, 'outcome': 'continue', 'result': '寄出后收到两条反馈',
                            'settled_at': today.isoformat()},
                           token=srv.token, origin=srv.origin)
        assert settle.status == 200
        settle_body = json_body(settle)
        assert settle_body['status'] == 'continue' and settle_body['result'] == '寄出后收到两条反馈'
        assert settle_body['settled_at'] == today.isoformat()
        bad_settle = post_json(srv.port, '/api/bet/settle',
                               {'bet_id': bet1_id, 'outcome': 'continue', 'result': '重复结算'},
                               token=srv.token, origin=srv.origin)
        assert bad_settle.status == 400

        refute = post_json(srv.port, '/api/claim/refute',
                           {'claim_id': 'ins-1', 'source_type': 'insight',
                            'evidence_title': '木盒练习', 'reason': '这句说得不对。',
                            'offline_fact': '线下已经把三个样品寄给朋友试用'},
                           token=srv.token, origin=srv.origin)
        assert refute.status == 200
        refute_body = json_body(refute)
        assert refute_body['id'] == 'ins-1' and refute_body['status'] == 'dismissed'
        assert '这句说得不对。' in refute_body['reply'] and '线下已经把三个样品寄给朋友试用' in refute_body['reply']
        assert refute_body['writeback']['id'].startswith('wb-')
        assert refute_body['writeback']['msg'] == '线下已经把三个样品寄给朋友试用'
        assert refute_body['writeback']['ref'].startswith('页面更正：ins-1')

        extra = post_json(srv.port, '/api/writeback/add',
                          {'msg': '朋友反馈木盒盖子太紧', 'topic': 'wood',
                           'date': d_yesterday, 'ref': '电话补充'},
                          token=srv.token, origin=srv.origin)
        assert extra.status == 200
        extra_body = json_body(extra)
        assert extra_body['ok'] is True and extra_body['id'].startswith('wb-')
        assert extra_body['date'] == d_yesterday and extra_body['topic'] == 'wood'
        assert extra_body['msg'] == '朋友反馈木盒盖子太紧' and extra_body['ref'] == '电话补充'

        # 落盘文件与写前写后查询保持一致。
        bets_rows = read_jsonl(box.data / 'bets.jsonl')
        assert {r['id'] for r in bets_rows} == {bet1_id, bet2_id}
        assert next(r for r in bets_rows if r['id'] == bet1_id)['status'] == 'continue'
        freezes_rows = read_jsonl(box.data / 'freeze_list.jsonl')
        assert {r['id']: r['status'] for r in freezes_rows} == {freeze1_id: 'woken', freeze2_id: 'dropped'}
        insights_rows = {r['id']: r for r in read_jsonl(box.profile / 'insights.jsonl')}
        assert insights_rows['ins-1']['status'] == 'dismissed'
        assert insights_rows['ins-1']['reply'] == insights_rows['ins-1']['user_reply']
        writebacks_rows = read_jsonl(box.data / 'user_writebacks.jsonl')
        last_writeback = writebacks_rows[-1]
        assert last_writeback['id'] == extra_body['id']
        assert last_writeback['msg'] == '朋友反馈木盒盖子太紧'
        assert last_writeback['topic'] == 'wood' and last_writeback['date'] == d_yesterday
        assert last_writeback['ref'] == '电话补充' and last_writeback['source'] == 'desk'
        assert any(r.get('msg') == '线下已经把三个样品寄给朋友试用' and r.get('topic') == '纠正'
                   for r in writebacks_rows)

        after = json_body(http_request(srv.port, 'GET', '/api/desk?range=all'))
        assert after['range'] == 'all'
        assert {b['id']: b['status'] for b in after['bets']} == {bet1_id: 'continue', bet2_id: 'active'}
        assert {f['id']: f['status'] for f in after['freezes']} == {freeze1_id: 'woken', freeze2_id: 'dropped'}
        claim_ids = {c['id'] for c in after['letter']['claims']}
        assert 'ins-1' not in claim_ids and 'ins-2' in claim_ids
        fact_msgs = [w['msg'] for w in after['letter']['writebacks']]
        assert '线下已经把三个样品寄给朋友试用' in fact_msgs
        assert '朋友反馈木盒盖子太紧' in fact_msgs
        assert after['meta']['message_count'] == 8
        # 新增的活跃计划也会出现在列表里，方便网页刷新后立刻看到。
        assert any('写一篇木盒尺寸文章' in json.dumps(obj, ensure_ascii=False)
                   for obj in after['unshipped_objects'] + after['overflow_objects'])

    # 写入完成后，严格自检必须仍然通过（账本、引文与主题记录全部合法）。
    output = run_script('self_check', '--strict')
    assert '严格模式通过' in output and '0 失败' in output


# ===== 3. render.py 与 wm.py 接入 =====

def test_render_desk_only_and_render_all(box):
    build_site(box)
    out = run_script('render', 'desk')
    assert '生成 -> products/html/desk.html' in out
    desk_file = box.html / 'desk.html'
    assert desk_file.is_file()
    assert not (box.html / 'index.html').exists()
    assert not (box.html / 'ai-eyes.html').exists()
    html = desk_file.read_text(encoding='utf-8')
    assert '/*__DESK_DATA__*/null' not in html
    data, runtime = desk_constants(html)
    assert runtime['mode'] == 'static' and runtime['token'] == ''
    assert runtime['archiveUrl'] == '' and runtime['eyesUrl'] == ''
    assert data['range'] == '30d'
    assert set(data['offline_snapshots']) == {'30d', '90d', 'all'}
    # 当前时间窗只在顶层保存一份，快照里留空。
    assert data['offline_snapshots']['30d'] is None
    assert data['offline_snapshots']['90d']['meta']['message_count'] == 7
    assert data['offline_snapshots']['all']['meta']['message_count'] == 8
    assert data['headline']['total_actions'] == 6 and data['headline']['result_count'] == 2
    icons = {o['icon'] for o in data['shipped_objects'] + data['unshipped_objects'] + data['overflow_objects']}
    assert icons and icons <= {'exam', 'code', 'doc', 'audio', 'headphone', 'blueprint', 'ticket', 'folder'}
    # 原话里的尖括号由 JSON 注入层转义，不会变成可执行标签。
    assert '<img src=x onerror=window.__xss=1>' not in html
    assert '\\u003cimg src=x onerror=window.__xss=1' in html

    out_all = run_script('render', 'all')
    for name in ('desk.html', 'index.html', 'ai-eyes.html'):
        assert ('生成 -> products/html/' + name) in out_all
        path = box.html / name
        assert path.is_file() and path.stat().st_size > 1000
    eyes_text = (box.html / 'ai-eyes.html').read_text(encoding='utf-8')
    assert '/*__DATA__*/' not in eyes_text and 'const D = {' in eyes_text
    all_data, all_runtime = desk_constants((box.html / 'desk.html').read_text(encoding='utf-8'))
    assert all_data['headline']['total_actions'] == 6
    # 旁页已经生成时，普通离线工作台保留同目录链接；独立导出则在服务端路由里隐藏。
    assert all_runtime['archiveUrl'] == 'index.html' and all_runtime['eyesUrl'] == 'ai-eyes.html'
    assert all_data['offline_snapshots']['30d'] is None


def test_wm_open_help_exits_cleanly(box):
    output = run_script('wm', 'open', '--help', timeout=20)
    assert 'wm.py open' in output
    assert '--port' in output and '--no-browser' in output
    assert '在本机打开' in output


# ===== 4. Playwright 真实浏览器端到端 =====

def wait_until(page, expression, arg=None, timeout=5000, interval=50):
    """反复读取页面状态，直到表达式返回真值；页面启用了严格 CSP，不用 wait_for_function。"""
    deadline = time.monotonic() + timeout / 1000.0
    last = None
    while time.monotonic() < deadline:
        try:
            value = page.evaluate(expression, arg) if arg is not None else page.evaluate(expression)
            if value:
                return value
            last = value
        except Exception as exc:
            last = exc
        page.wait_for_timeout(interval)
    raise AssertionError('等待页面状态超时：%s（最后结果：%r）' % (expression, last))


def close_dialog(page, dialog_id):
    """像用户一样点弹窗右上角的关闭按钮，等它真正收起。"""
    page.click('#%s .close' % dialog_id)
    wait_until(page, "(id) => !document.getElementById(id).open", arg=dialog_id)


@requires_web
def test_playwright_offline_desk_page(box):
    playwright = pytest.importorskip('playwright.sync_api')
    build_site(box)
    run_script('render', 'desk')
    desk_path = box.html / 'desk.html'
    today = dt.date.today()
    errors, requests = [], []
    with playwright.sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page()
        page.on('console', lambda msg: errors.append('console: ' + msg.text) if msg.type == 'error' else None)
        page.on('pageerror', lambda exc: errors.append('pageerror: ' + str(exc)))
        page.on('request', lambda req: requests.append(req.url))
        page.goto(desk_path.as_uri())
        page.wait_for_selector('#words .word')

        # XSS 恶意字符串只作为纯文本出现，不产生可执行元素。
        assert page.evaluate('window.__xss') is None
        assert page.evaluate('DESK_DATA.prep_items[0].full').find('onerror=window.__xss=1') >= 0
        page.locator('#words .word').first.click()
        page.wait_for_selector('#source[open]')
        assert 'onerror=window.__xss=1' in page.locator('#quotes').text_content()
        assert page.locator('#quotes img').count() == 0
        assert page.evaluate('window.__xss') is None
        page.click('#source .close')
        wait_until(page, "() => !document.querySelector('#source').open")

        page.click('nav button[data-open="letter"]')
        page.wait_for_selector('#letter[open]')
        assert 'onerror=window.__xss=1' in page.locator('#claims').text_content()
        assert page.locator('#claims img').count() == 0
        assert page.evaluate('window.__xss') is None
        page.click('#letter .close')
        wait_until(page, "() => !document.querySelector('#letter').open")

        # 揭膜前：大字显示总动作数，描图纸可见。
        assert page.locator('#lead').text_content() == '最近 30 天，共记下'
        assert page.locator('#num').text_content() == '6'
        assert page.locator('#unit').text_content() == '次准备与推进。'
        assert page.locator('#action span').text_content() == '去掉 4 次准备'
        assert page.locator('#film').is_visible()
        assert page.locator('#restore').is_hidden()

        # 点折角揭膜后：大字切换成真正有结果的数量。
        page.click('.turn')
        wait_until(page, "() => document.querySelector('#desk').classList.contains('revealed')")
        wait_until(page, "() => document.querySelector('#film').hidden === true")
        assert page.locator('#lead').text_content() == '最近 30 天，真正做出结果的有'
        assert page.locator('#num').text_content() == '2'
        assert page.locator('#unit').text_content() == '件。'
        assert page.locator('#restore').is_visible()
        assert page.locator('#action span').text_content() == '挑两件事比一比'

        # 时间窗切换：90d 与 all 都从离线快照读取并重排整页。
        page.click('#ranges [data-range="all"]')
        wait_until(page, "() => document.querySelector('#ranges [data-range=\"all\"]').getAttribute('aria-pressed') === 'true'")
        assert page.locator('#lead').text_content() == '全部记录里，共记下'
        assert page.locator('#num').text_content() == '8'
        assert page.locator('#unit').text_content() == '次准备与推进。'
        assert page.locator('#film').is_visible()

        page.click('#ranges [data-range="90d"]')
        wait_until(page, "() => document.querySelector('#ranges [data-range=\"90d\"]').getAttribute('aria-pressed') === 'true'")
        assert page.locator('#lead').text_content() == '最近 90 天，共记下'
        assert page.locator('#num').text_content() == '7'

        # 揭开 90d 后挑两件事对比。
        page.click('.turn')
        wait_until(page, "() => document.querySelector('#desk').classList.contains('revealed')")
        wait_until(page, "() => document.querySelector('#film').hidden === true")
        page.click('#action')
        page.wait_for_selector('#compare[open]')
        assert page.locator('#compare').is_visible()
        assert page.locator('.pair select').count() == 2
        option_count = page.locator('.pair select').first.locator('option').count()
        assert option_count >= 2
        first_text = page.locator('.pair article').first.locator('strong').text_content()
        second_before = page.locator('.pair article').nth(1).locator('strong').text_content()
        assert '准备' in first_text and '推进' in first_text
        page.locator('.pair select').nth(1).select_option(index=0)
        wait_until(page, "(before) => document.querySelectorAll('.pair article strong')[1].textContent !== before",
                   arg=second_before)
        assert '准备' in page.locator('.pair article').nth(1).locator('strong').text_content()
        page.click('#prefill')
        page.wait_for_selector('#pledges[open]')
        prefill_title = page.locator('#betForm [name="title"]').input_value()
        assert prefill_title and prefill_title != ''

        # 离线页提交只做当前页面预览，并提示如何长久保存。
        page.fill('#betForm [name="deadline"]', (today + dt.timedelta(days=5)).isoformat())
        page.fill('#betForm [name="win_criteria"]', '做出三个样品')
        page.fill('#betForm [name="stop_criteria"]', '两周没人回复就停')
        page.fill('#betForm [name="first_ship"]', '先寄出一个粗版')
        page.click('#betForm button.primary')
        wait_until(page, "() => !document.querySelector('#toast').hidden && "
                         "document.querySelector('#toast').textContent.includes('已在当前页面预览效果')")
        toast_text = page.locator('#toast').text_content()
        assert 'python wm.py open' in toast_text
        assert prefill_title in page.locator('#bets').text_content()

        # 离线搜索提示只是精选样本。
        close_dialog(page, 'pledges')
        page.click('nav button[data-open="search"]')
        page.wait_for_selector('#search[open]')
        assert '当前为离线精选样本' in page.locator('#scope').text_content()
        assert 'python wm.py open' in page.locator('#scope').text_content()
        page.fill('#lookup [name="q"]', '木盒')
        page.wait_for_selector('#results .source')
        result_text = page.locator('#results').text_content()
        assert '木盒' in result_text and '月影假社' not in result_text

        assert errors == []
        assert all(url.startswith(('file:', 'data:')) for url in requests), requests
        browser.close()


@requires_web
def test_playwright_live_server_workflow_persists(box):
    playwright = pytest.importorskip('playwright.sync_api')
    site = build_site(box)
    today = site['today']
    errors, requests = [], []
    with running_server(box) as srv:
        with playwright.sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page()
            page.on('console', lambda msg: errors.append('console: ' + msg.text) if msg.type == 'error' else None)
            page.on('pageerror', lambda exc: errors.append('pageerror: ' + str(exc)))
            page.on('request', lambda req: requests.append(req.url))
            page.goto(srv.origin + '/')
            page.wait_for_selector('#words .word')

            # 1. 在界面表单里新增当前计划。
            page.click('nav button[data-open="pledges"]')
            page.wait_for_selector('#pledges[open]')
            page.click('#newBet summary')
            page.fill('#betForm [name="title"]', '测试新计划：寄出木盒')
            page.fill('#betForm [name="deadline"]', (today + dt.timedelta(days=7)).isoformat())
            page.fill('#betForm [name="win_criteria"]', '收到三条试用反馈')
            page.fill('#betForm [name="stop_criteria"]', '两周没人回复就停')
            page.fill('#betForm [name="first_ship"]', '先寄出三个粗版木盒')
            page.click('#betForm button.primary')
            wait_until(page, "() => !document.querySelector('#toast').hidden && "
                             "document.querySelector('#toast').textContent.includes('已加入当前计划')")
            wait_until(page, "() => document.querySelector('#count').textContent.includes('(1)')")
            bets = read_jsonl(box.data / 'bets.jsonl')
            added = next(r for r in bets if r['title'] == '测试新计划：寄出木盒')
            assert added['status'] == 'active' and added['theme'] == ''
            assert added['first_ship'] == '先寄出三个粗版木盒'
            assert '测试新计划：寄出木盒' in page.locator('#bets').text_content()

            # 2. 在界面里结算这张计划。
            sheet = page.locator('#bets article.sheet', has_text='测试新计划：寄出木盒').first
            sheet.locator('details summary').click()
            sheet.locator('textarea[name="result"]').fill('寄出后收到两条试用反馈')
            sheet.locator('select[name="outcome"]').select_option('continue')
            sheet.locator('form button.primary').click()
            wait_until(page, "() => !document.querySelector('#toast').hidden && "
                             "document.querySelector('#toast').textContent.includes('已记录结果')")
            settled = next(r for r in read_jsonl(box.data / 'bets.jsonl') if r['id'] == added['id'])
            assert settled['status'] == 'continue' and settled['result'] == '寄出后收到两条试用反馈'
            assert '寄出后收到两条试用反馈' in page.locator('#bets').text_content()

            # 3. 想开新坑先查旧账，然后放入先放一放清单。
            page.fill('#ideaForm [name="idea"]', '木盒')
            page.click('#ideaForm button')
            page.wait_for_selector('#check:not([hidden])')
            assert page.locator('#proposal').text_content() == '木盒'
            history_text = page.locator('#history').text_content()
            assert '以前提过的事' in history_text and '木盒' in history_text
            assert page.locator('#history .source').count() >= 1
            until = (today + dt.timedelta(days=10)).isoformat()
            page.fill('#freezeForm [name="until"]', until)
            page.click('#freezeForm button.primary')
            page.wait_for_selector('#drawer[open]')
            wait_until(page, "() => !document.querySelector('#toast').hidden && "
                             "document.querySelector('#toast').textContent.includes('已加入暂缓清单')")
            freezes = read_jsonl(box.data / 'freeze_list.jsonl')
            frozen = next(r for r in freezes if r['title'] == '木盒')
            assert frozen['mode'] == 'pause' and frozen['status'] == 'paused' and frozen['until'] == until
            drawer_text = page.locator('#freezes').text_content()
            assert '木盒' in drawer_text and '暂停中' in drawer_text
            close_dialog(page, 'drawer')

            # 4. 在镜中来信里划掉一句判断，并补记线下事实。
            page.click('nav button[data-open="letter"]')
            page.wait_for_selector('#letter[open]')
            claim = page.locator('#claims article.section', has_text='你说要把木盒做完').first
            claim.locator('button.claim').click()
            claim.locator('button', has_text='这句说得不对').click()
            offline_fact = '实际情况是上周已经寄出样木盒，并收到两条反馈'
            claim.locator('textarea[name="offline_fact"]').fill(offline_fact)
            claim.locator('form button.primary').click()
            wait_until(page, "() => !document.querySelector('#toast').hidden && "
                             "document.querySelector('#toast').textContent.includes('已划掉这句判断')")
            page.wait_for_selector('#claims .claim.crossed')
            assert page.locator('#claims').text_content().find(offline_fact) >= 0
            insights = {r['id']: r for r in read_jsonl(box.profile / 'insights.jsonl')}
            assert insights['ins-1']['status'] == 'dismissed' and offline_fact in insights['ins-1']['reply']
            assert insights['ins-1']['reply'] == insights['ins-1']['user_reply']
            written = read_jsonl(box.data / 'user_writebacks.jsonl')
            assert any(r['msg'] == offline_fact and r['topic'] == '纠正' and r['source'] == 'desk'
                       and r['ref'].startswith('页面更正：ins-1') for r in written)
            assert offline_fact in page.locator('#facts').text_content()

            offline2 = '线下又补记：朋友已经试用木盒一周'
            page.fill('#extra [name="date"]', today.isoformat())
            page.fill('#extra [name="topic"]', '木盒')
            page.fill('#extra [name="msg"]', offline2)
            page.click('#extra button.primary')
            wait_until(page, "() => !document.querySelector('#toast').hidden && "
                             "document.querySelector('#toast').textContent.includes('已经补进信里了')")
            wait_until(page, "(text) => document.querySelector('#facts').textContent.includes(text)", arg=offline2)
            written = read_jsonl(box.data / 'user_writebacks.jsonl')
            assert any(r['msg'] == offline2 and r['topic'] == '木盒' and r['date'] == today.isoformat()
                       for r in written)

            # 5. 全库搜索原话。
            close_dialog(page, 'letter')
            page.click('nav button[data-open="search"]')
            page.wait_for_selector('#search[open]')
            assert '条聊天原话里查找' in page.locator('#scope').text_content()
            page.fill('#lookup [name="q"]', '木盒')
            page.wait_for_selector('#results .source')
            results_text = page.locator('#results').text_content()
            assert '木盒' in results_text and '找到' in results_text
            assert '月影假社' not in results_text

            # 6. 刷新页面后确认所有改动仍然生效。
            page.reload()
            wait_until(page, "() => document.querySelector('#count').textContent.includes('当前计划')")
            page.click('nav button[data-open="pledges"]')
            page.wait_for_selector('#pledges[open]')
            bets_text = page.locator('#bets').text_content()
            assert '测试新计划：寄出木盒' in bets_text and '继续做' in bets_text and '寄出后收到两条试用反馈' in bets_text
            close_dialog(page, 'pledges')
            page.click('nav button[data-open="drawer"]')
            page.wait_for_selector('#drawer[open]')
            assert '木盒' in page.locator('#freezes').text_content()
            assert '暂停中' in page.locator('#freezes').text_content()
            close_dialog(page, 'drawer')
            page.click('nav button[data-open="letter"]')
            page.wait_for_selector('#letter[open]')
            facts_text = page.locator('#facts').text_content()
            assert offline_fact in facts_text and offline2 in facts_text
            assert '你说要把木盒做完' not in page.locator('#claims').text_content()
            assert page.evaluate('DESK_DATA.letter.claims.map(c => c.id)').count('ins-1') == 0

            assert errors == [], errors
            assert all(url.startswith(srv.origin) or url.startswith('data:') for url in requests), requests
            browser.close()


# ===== 5. 日常白话与零抽象护栏 =====

def test_plain_language_and_no_local_paths(box):
    docs = [
        SKILL / 'SKILL.md',
        SKILL / 'README.md',
        SKILL / 'references/PRODUCT_GUIDE.md',
        SKILL / 'references/roadmap.md',
        SKILL / 'assets/templates/VISUAL_DESIGN.md',
    ]
    targets = [TEMPLATE] + docs
    for path in targets:
        assert path.is_file(), path
    banned = ['印刷工作台', '桌边约定', '空白新念头纸', '封存抽屉', '落盘', '收口', '打穿']
    for path in targets:
        text = path.read_text(encoding='utf-8')
        for word in banned:
            assert word not in text, '%s 含有抽象黑话：%s' % (path.name, word)
        # 不能出现本机绝对路径、系统用户名或真实标识。
        local_paths = re.findall(
            r'(?<![A-Za-z0-9])[A-Za-z]:[\\/](?:[^\s`）)]{1,80})|'
            r'(?<![A-Za-z0-9])/(?:Users|home)/[A-Za-z0-9._-]+', text)
        assert not local_paths, '%s 含有本机绝对路径：%s' % (path.name, local_paths[:3])
        # 不能把当前机器的用户主目录路径或工作区路径写进发布文档。
        home_str = str(Path.home())
        repo_root = str(SKILL.parent.parent)
        for token in (home_str, home_str.replace('\\', '/'), repo_root, repo_root.replace('\\', '/')):
            assert token not in text, '%s 泄露本机路径：%s' % (path.name, token)
        # 复用技能自带的隐私扫描口径，确认没有邮箱、手机号、密钥等泄漏。
        import _privacy
        assert _privacy.scan_privacy(text, []) == [], path.name
    template = TEMPLATE.read_text(encoding='utf-8')
    # 离线模板不引用外部脚本、样式或图片。
    assert not re.search(r'<script[^>]+src=|<link[^>]+href=|@import|url\(\s*["\']?https?://', template, re.I)
    assert not re.search(r'\bfetch\(\s*["\']https?://', template)


# ===== 6. 红队回归：隐私、计数、上下文、并发与坏数据 =====

def test_p0_redact_txt_merges_and_excluded_source_hides_old_note(box):
    import _desk
    import _privacy
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    dump(box.data / 'layers/redact_list.json', {'姓名': ['虚构暗号']})
    write(box.data / 'privacy/redact.txt', '# 注释行里的词不算\n\n虚构暗号\n机密项目\n月影假社\n')

    # 纯文本脱敏词会与 JSON 清单合并，注释和空行会跳过。
    words = _privacy.load_redact_list(str(box.data))
    assert {'虚构暗号', '机密项目', '月影假社'} <= set(words)
    assert '# 注释行里的词不算' not in words and len(words) == len(set(words))
    assert _privacy.redact_text('虚构暗号 机密项目 月影假社', words) == '[已脱敏] [已脱敏] [已脱敏]'

    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_secret', date=d1, agent='codex', sid='s-secret', proj='demo/wood',
             msg='我打算整理资料，联系人虚构暗号，项目叫机密项目，公司是月影假社', role='user'),
        dict(msg_id='u_ok', date=d1, agent='codex', sid='s-ok', proj='demo/wood',
             msg='今天把木盒样品投递出去，收到付费反馈', role='user'),
    ])
    rows = _desk.search_corpus(str(box.data), '机密项目')
    assert [r['msg_id'] for r in rows] == ['u_secret']
    dumped = json.dumps(rows, ensure_ascii=False)
    for word in ('虚构暗号', '机密项目', '月影假社'):
        assert word not in dumped
    assert rows[0]['msg'].count('[已脱敏]') == 3
    payload = _desk.build_desk_payload(str(box.data), '30d', today=today)
    serialized = json.dumps(payload, ensure_ascii=False)
    for word in ('虚构暗号', '机密项目', '月影假社'):
        assert word not in serialized
    assert '[已脱敏]' in serialized

    # 启用来源排除后，旧的来信命中排除目录或引文不在可见原话里时只显示暂隐提示。
    dump(box.data / 'privacy/exclude.json', {'dirs': ['私密目录'], 'agents': ['cursor']})
    note_path = box.profile / 'note.md'
    write(note_path, '# 镜中来信 · %s\n\n旧报告里还留着「来自私密目录的秘密原话」。\n' % d1)
    later = (box.data / 'privacy/exclude.json').stat().st_mtime + 10
    os.utime(note_path, (later, later))
    hidden = _desk.build_desk_payload(str(box.data), '30d', today=today)
    assert hidden['letter']['paragraphs'] == [_privacy.HIDDEN_REPORT]
    assert _privacy.HIDDEN_REPORT in hidden['meta']['warnings']
    hidden_dump = json.dumps(hidden, ensure_ascii=False)
    assert '旧报告里还留着' not in hidden_dump
    assert '秘密原话' not in hidden_dump

    # 重新生成的来信引文能在可见原话里找到，并且比排除清单更新时，可以正常展示。
    write(note_path, '# 镜中来信 · %s\n\n你最近说「今天把木盒样品投递出去，收到付费反馈」。\n' % d1)
    os.utime(note_path, (later + 10, later + 10))
    shown = _desk.build_desk_payload(str(box.data), '30d', today=today)
    assert shown['letter']['title'] == '镜中来信 · %s' % d1
    assert any('收到付费反馈' in p for p in shown['letter']['paragraphs'])


def test_p0_non_result_quotes_never_count_as_results(box):
    import _antiloop as actions
    import _desk
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    quotes = ['下周准备参加考试，请帮我整理资料', '简历该怎么写？', '我还没投递简历']
    for index, quote in enumerate(quotes, 1):
        assert actions._shipped(quote) is False
        write_jsonl(box.data / 'corpus_dedup.jsonl', [
            dict(msg_id='u_q%d' % index, date=d1, agent='codex', sid='s-q%d' % index,
                 proj='demo/exam', msg=quote, role='user'),
        ])
        payload = _desk.build_desk_payload(str(box.data), '30d', today=today)
        assert payload['meta']['message_count'] == 1, quote
        assert payload['headline']['shipped_count'] == 0, quote
        assert payload['headline']['result_count'] == 0, quote
        assert payload['headline']['total_actions'] == payload['headline']['prep_count'], quote
        assert payload['shipped_objects'] == [], quote


def test_p0_ctx_msg_id_hits_31st_message_same_day(box):
    import _desk
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    rows = [dict(msg_id='u_long_%02d' % i, date=d1, agent='codex', sid='s-long', proj='demo/long',
                 msg='第%d条消息，聊聊木盒进度' % i, role='user', seq=i) for i in range(1, 32)]
    write_jsonl(box.data / 'corpus_dedup.jsonl', rows)
    target = rows[-1]['msg_id']

    direct = _desk.fetch_context(str(box.data), 's-long', '', 'codex', target, 2)
    assert [r['msg_id'] for r in direct] == ['u_long_29', 'u_long_30', 'u_long_31']
    assert [r['msg_id'] for r in direct if r.get('highlight')] == [target]

    with running_server(box) as srv:
        exact = http_request(srv.port, 'GET', '/api/ctx?sid=s-long&msg_id=%s&around=0' % target)
        assert exact.status == 200
        exact_body = json_body(exact)
        assert [r['msg_id'] for r in exact_body['messages']] == [target]
        assert exact_body['messages'][0]['highlight'] is True
        assert exact_body['note'] == ''

        wider = http_request(srv.port, 'GET', '/api/ctx?sid=s-long&msg_id=%s&around=2' % target)
        assert wider.status == 200
        wider_body = json_body(wider)
        assert [r['msg_id'] for r in wider_body['messages']] == ['u_long_29', 'u_long_30', 'u_long_31']
        assert [r['msg_id'] for r in wider_body['messages'] if r.get('highlight')] == [target]


def test_p0_old_claim_without_id_stays_dismissed_on_refetch(box):
    import _desk
    today = dt.date.today()
    write_jsonl(box.profile / 'insights.jsonl', [
        dict(status='active', type='pattern', fact='你最近总是把计划拖到明天', evidence=[]),
    ])
    before = _desk.build_desk_payload(str(box.data), 'all', today=today)
    assert len(before['letter']['claims']) == 1
    claim = before['letter']['claims'][0]
    assert claim['source_type'] == 'note' and claim['id'].startswith('note-')
    assert claim['status'] == 'active'

    with running_server(box) as srv:
        fact = '实际情况是上周已经按时做完'
        resp = post_json(srv.port, '/api/claim/refute', {
            'claim_id': claim['id'], 'source_type': claim['source_type'],
            'reason': '这句说得不对。', 'offline_fact': fact,
        }, token=srv.token, origin=srv.origin)
        assert resp.status == 200
        body = json_body(resp)
        assert body['ok'] is True and body['status'] == 'dismissed'
        assert body['writeback']['kind'] == 'claim_dismiss'
        assert body['writeback']['target_claim_id'] == claim['id']

        after = json_body(http_request(srv.port, 'GET', '/api/desk?range=all'))
        shown = [c for c in after['letter']['claims'] if c['id'] == claim['id']]
        assert len(shown) == 1
        assert shown[0]['status'] == 'dismissed'
        assert shown[0]['source_type'] == 'note'
        assert fact in shown[0]['reply']

        # 重新读盘组装的页面里，这条旧判断仍然是已划掉状态。
        again = _desk.build_desk_payload(str(box.data), 'all', today=today)
        assert [c['status'] for c in again['letter']['claims'] if c['id'] == claim['id']] == ['dismissed']


def test_p0_duplicate_op_id_only_writes_one_correction(box):
    write_jsonl(box.profile / 'insights.jsonl', [
        dict(id='ins-1', status='active', type='say_do', fact='你说过要从明天开始早睡', evidence=[], reply=''),
        dict(id='ins-2', status='active', type='flip', fact='你说过已经养成早睡习惯', evidence=[], reply=''),
        dict(id='ins-3', status='active', type='pattern', fact='你说过每天都会早起', evidence=[], reply=''),
    ])
    op_id = 'op-fixed-001'
    fact = '实际情况是已经连续早睡一周'
    with running_server(box) as srv:
        payload = {'claim_id': 'ins-1', 'source_type': 'insight', 'evidence_title': '早睡',
                   'reason': '这句说得不对。', 'offline_fact': fact, 'op_id': op_id}
        first = post_json(srv.port, '/api/claim/refute', payload, token=srv.token, origin=srv.origin)
        second = post_json(srv.port, '/api/claim/refute', payload, token=srv.token, origin=srv.origin)
        assert first.status == 200 and second.status == 200
        first_body, second_body = json_body(first), json_body(second)
        assert first_body['status'] == 'dismissed' and second_body['status'] == 'dismissed'
        assert first_body['writeback']['id'] == second_body['writeback']['id']
        rows = read_jsonl(box.data / 'user_writebacks.jsonl')
        hits = [r for r in rows if r.get('kind') == 'claim_dismiss' and r.get('op_id') == op_id]
        assert len(hits) == 1
        assert hits[0]['target_claim_id'] == 'ins-1' and hits[0]['msg'] == fact

        # 同一个 op_id 不能挪用到另一条判断上。
        misuse = post_json(srv.port, '/api/claim/refute', dict(payload, claim_id='ins-2'),
                           token=srv.token, origin=srv.origin)
        assert misuse.status == 400
        assert json_body(misuse)['ok'] is False
        assert read_jsonl(box.data / 'user_writebacks.jsonl') == rows
        insights = {r['id']: r for r in read_jsonl(box.profile / 'insights.jsonl')}
        assert insights['ins-2']['status'] == 'active'

        # 不传 op_id 时按内容生成固定编号，重复提交同样只留一条补记。
        implicit = {'claim_id': 'ins-3', 'source_type': 'insight', 'reason': '这句说得不对。',
                    'offline_fact': '实际情况是每天六点起床'}
        for _ in range(2):
            resp = post_json(srv.port, '/api/claim/refute', implicit, token=srv.token, origin=srv.origin)
            assert resp.status == 200
        after_rows = read_jsonl(box.data / 'user_writebacks.jsonl')
        implicit_hits = [r for r in after_rows
                         if r.get('kind') == 'claim_dismiss' and r.get('target_claim_id') == 'ins-3']
        assert len(implicit_hits) == 1
        assert len(after_rows) == 2
        assert not list(box.data.glob('*.lock'))


def test_p0_concurrent_reads_and_writes_never_return_500(box):
    build_site(box)
    writers, readers = 12, 12
    with running_server(box) as srv:
        barrier = threading.Barrier(writers + readers)

        def do_write(index):
            barrier.wait(timeout=15)
            headers = {'Content-Type': 'application/json', 'X-WM-Token': srv.token, 'Origin': srv.origin}
            return http_request(srv.port, 'POST', '/api/writeback/add',
                                body=json.dumps({'msg': '并发补记 %d' % index, 'topic': '并发'},
                                                ensure_ascii=False),
                                headers=headers, timeout=30)

        def do_read(index):
            barrier.wait(timeout=15)
            path = ('/api/desk?range=30d', '/api/search?q=%E6%9C%A8%E7%9B%92',
                    '/api/desk?range=all')[index % 3]
            return http_request(srv.port, 'GET', path, timeout=30)

        with ThreadPoolExecutor(max_workers=writers + readers) as pool:
            write_futures = [pool.submit(do_write, i) for i in range(writers)]
            read_futures = [pool.submit(do_read, i) for i in range(readers)]
            write_resp = [f.result(timeout=60) for f in write_futures]
            read_resp = [f.result(timeout=60) for f in read_futures]

        assert [r.status for r in write_resp] == [200] * writers
        assert [r.status for r in read_resp] == [200] * readers
        ids = []
        for index, response in enumerate(write_resp):
            body = json_body(response)
            assert body['ok'] is True and body['id'].startswith('wb-')
            assert body['msg'] == '并发补记 %d' % index
            ids.append(body['id'])
        assert len(set(ids)) == writers
        for response in read_resp:
            assert isinstance(json_body(response), dict)
        rows = read_jsonl(box.data / 'user_writebacks.jsonl')
        assert len(rows) == writers + 1
        assert set(ids) <= {r['id'] for r in rows}
        assert not list(box.data.glob('*.lock'))


def test_p0_machine_fields_never_redacted_when_words_match(box):
    import _antiloop as actions
    import _desk
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    dump(box.data / 'layers/redact_list.json', {'测试词': ['bet', 'open']})
    bet = actions.add_bet(str(box.data), '做木盒 bet 计划', (today + dt.timedelta(days=5)).isoformat(),
                          '收到 open 反馈', '两周没进展就停', first_ship='先寄出样品', today=today.isoformat())
    write_jsonl(box.data / 'promises.jsonl', [
        dict(id='p-open', date=d1, status='open', text='把 open 承诺做完', topic='wood'),
    ])

    payload = _desk.build_desk_payload(str(box.data), 'all', today=today)
    got_bet = next(b for b in payload['bets'] if b['id'] == bet['id'])
    assert got_bet['id'] == bet['id'] and got_bet['status'] == 'active'
    assert '[已脱敏]' in got_bet['title'] and 'bet' not in got_bet['title']
    assert payload['promises'][0]['id'] == 'p-open'
    assert payload['promises'][0]['status'] == 'open'
    assert '[已脱敏]' in payload['promises'][0]['text']

    with running_server(box) as srv:
        desk = json_body(http_request(srv.port, 'GET', '/api/desk?range=all'))
        server_bet = next(b for b in desk['bets'] if b['id'] == bet['id'])
        assert server_bet['status'] == 'active'
        assert desk['promises'][0]['id'] == 'p-open' and desk['promises'][0]['status'] == 'open'

        resp = post_json(srv.port, '/api/bet/add', {
            'title': 'open 新计划', 'deadline': (today + dt.timedelta(days=6)).isoformat(),
            'win_criteria': '收到 bet 反馈', 'stop_criteria': '两周不动就停',
        }, token=srv.token, origin=srv.origin)
        assert resp.status == 200
        body = json_body(resp)
        assert body['id'].startswith('bet-') and '[已脱敏]' not in body['id']
        assert body['status'] == 'active'
        assert body['title'] == '[已脱敏] 新计划'
        assert body['win_criteria'] == '收到 [已脱敏] 反馈'
        again = json_body(http_request(srv.port, 'GET', '/api/desk?range=all'))
        assert any(b['id'] == body['id'] and b['status'] == 'active' for b in again['bets'])


def test_p0_duplicate_msg_id_and_dropped_promises_never_count(box):
    import _antiloop as actions
    import _desk
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    write_jsonl(box.data / 'corpus_dedup.jsonl', [
        dict(msg_id='u_dup', date=d1, agent='codex', sid='s-dup', proj='demo/wood',
             msg='今天把木盒样品投递出去，收到了付费反馈', role='user'),
        dict(msg_id='u_dup', date=d1, agent='codex', sid='s-dup', proj='demo/wood',
             msg='我打算整理资料，再做一个木盒', role='user'),
        dict(msg_id='u_unique', date=d1, agent='claude-code', sid='s-unique', proj='demo/wood',
             msg='我打算整理资料，把木盒记录归档', role='user'),
    ])
    payload = _desk.build_desk_payload(str(box.data), '30d', today=today)
    assert payload['meta']['message_count'] == 2
    assert payload['headline']['shipped_count'] == 1
    assert payload['headline']['prep_count'] == 1
    assert payload['headline']['total_actions'] == 2
    assert len(_desk.search_corpus(str(box.data), '')) == 2

    write_jsonl(box.data / 'promises.jsonl', [
        dict(id='p-open', date=d1, status='open', text='把木盒样品寄给三位朋友试用', topic='wood'),
        dict(id='p-open-other', date=d1, status='open', text='每天跑步五公里', topic='health'),
        dict(id='p-closed', date=d1, status='closed', text='已经寄出木盒样品', topic='wood'),
        dict(id='p-drop', date=d1, status='dropped', text='木盒网站不做了', topic='wood'),
    ])
    payload2 = _desk.build_desk_payload(str(box.data), '30d', today=today)
    assert [p['id'] for p in payload2['promises']] == ['p-open', 'p-open-other']
    assert all(p['status'] == 'open' for p in payload2['promises'])

    gate = actions.build_gate_pack(str(box.data), '木盒', months=12, project_dir=str(box.project),
                                   today=today.isoformat())
    assert [r['msg_id'] for r in gate['history_samples']] == ['u_dup', 'u_unique']
    assert [p['id'] for p in gate['promises']] == ['p-open']
    assert gate['other_open_promises_count'] == 1


def test_p0_bad_corpus_lines_and_broken_stats_keep_pages_alive(box):
    today = dt.date.today()
    d1 = (today - dt.timedelta(days=1)).isoformat()
    good_user = json.dumps(dict(msg_id='u_ok', date=d1, agent='codex', sid='s-ok', proj='demo/wood',
                                msg='今天把木盒样品投递出去，收到付费反馈', role='user'), ensure_ascii=False)
    good_reply = json.dumps(dict(msg_id='a_ok', date=d1, agent='codex', sid='s-ok', proj='demo/wood',
                                 msg='好的，先记下来。', role='assistant'), ensure_ascii=False)
    write(box.data / 'corpus_dedup.jsonl', '\n'.join([
        good_user, '[1, 2, 3]', '"这不是对象"', '123', 'null', '{broken json', '',
    ]) + '\n')
    write(box.data / 'ai_messages.jsonl', '\n'.join([good_reply, '"坏行"', '[true]']) + '\n')

    with running_server(box) as srv:
        for broken in ('{not json', '[]', '{"codex": {"msgs": "bad"}}'):
            write(box.data / 'stats_agents.json', broken)
            home = http_request(srv.port, 'GET', '/')
            assert home.status == 200 and 'text/html' in home.headers['content-type']
            desk_resp = http_request(srv.port, 'GET', '/api/desk?range=all')
            assert desk_resp.status == 200
            desk = json_body(desk_resp)
            assert desk['meta']['message_count'] == 1
            assert desk['headline']['shipped_count'] == 1
            assert desk['meta']['warnings']
            export = http_request(srv.port, 'GET', '/api/export?range=all')
            assert export.status == 200 and 'text/html' in export.headers['content-type']
            assert '/*__DESK_DATA__*/null' not in export.text
