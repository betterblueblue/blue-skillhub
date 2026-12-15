"""言镜第二期回归。所有存档、账本、项目和发布目标都在每个用例自己的临时目录里。"""
import hashlib
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace

import pytest


SKILL = Path(__file__).resolve().parents[1]
SCRIPTS = SKILL / 'scripts'
DAY = '2026-01-01'
REPLY = '从你的提问看，你特别在意星图上的标注是否清晰，我会把每个星座的名字都放在旁边。'
CORRECTION = '不对，我没让你给每个星座都加名字，只标北斗就好。'


@pytest.fixture(autouse=True)
def box(tmp_path, monkeypatch):
    home, root, project = (tmp_path / name for name in ('home', 'store', '虚构项目'))
    roaming = home / 'AppData/Roaming'
    project.mkdir()
    roaming.mkdir(parents=True)
    for name, value in {
        'HOME': home, 'USERPROFILE': home, 'WORD_MIRROR_HOME': root,
        'APPDATA': roaming, 'LOCALAPPDATA': home / 'AppData/Local', 'XDG_CONFIG_HOME': home / '.config',
        'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1', 'GIT_CEILING_DIRECTORIES': tmp_path,
    }.items():
        monkeypatch.setenv(name, str(value))
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'BASH_ENV'):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(project)
    monkeypatch.syspath_prepend(str(SCRIPTS))
    return SimpleNamespace(home=home, project=project, roaming=roaming, data=root / 'data',
                           profile=root / 'data/profile', html=root / 'products/html')


def run(name, *args, code=0, cwd=None, scripts=SCRIPTS):
    cmd = [sys.executable, str(scripts / (name + '.py')), *map(str, args)]
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, encoding='utf-8', timeout=60)
    output = result.stdout + result.stderr
    print('python scripts/' + name + '.py', *args, '退出码', result.returncode)
    print(output, end='')
    assert result.returncode == code, output
    return output


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding='utf-8')


def dump(path, value):
    write(path, json.dumps(value, ensure_ascii=False))


def jsonl(path, rows):
    write(path, ''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows))


def load(path):
    return json.loads(path.read_text(encoding='utf-8'))


def rows(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line]


def message(text, date=DAY, agent='codex', sid='stars', **fields):
    return dict(msg=text, date=date, agent=agent, sid=sid, proj='sky', **fields)


def archive(box, turns):
    events = [dict(type='session_meta', payload=dict(id='stars', cwd='sky'))]
    for day, question, answer in turns:
        for kind, text in [('user_message', question), ('agent_message', answer)]:
            if text:
                events.append(dict(type='event_msg', timestamp=day + 'T12:00:00Z',
                                   payload=dict(type=kind, message=text)))
    jsonl(box.home / '.codex/sessions/2026/01/01/rollout-stars.jsonl', events)


def test_registry_and_detection(box, monkeypatch):
    import _registry
    import render
    for alias, name in [('Claude Code', 'claude-code'), ('DeepSeek Harness', 'dsh'),
                        ('Google Antigravity', 'antigravity'), ('Devin CLI', 'devin-cli'), ('Devin_GUI', 'devin-gui')]:
        assert _registry.norm_agent(alias) == render._resolve_agent_id(alias) == name
        assert _registry.get_agent_meta(alias) == _registry.AGENT_PATTERNS[name]
    monkeypatch.setenv('XDG_CONFIG_HOME', str(box.roaming))
    sources = {'cursor': 'Cursor/User/globalStorage/state.vscdb', 'devin-cli': 'devin/cli/sessions.db',
               'devin-gui': 'devin/User/acp-messages/stars.db'}
    for source in sources.values():
        write(box.roaming / source, '')
    detected = _registry.detect_all_agents()
    output = run('detect_agents')
    for agent, source in sources.items():
        assert detected[agent]['files'] == [box.roaming / source]
        assert re.search(rf'✓ {agent}\s+1 个文件', output)
    assert '可采集 agent: 3 个' in output


def test_drop_preserves_bytes_until_forced(box):
    corpus = box.data / 'corpus_all.jsonl'
    jsonl(corpus, [message(f'旧星图第{i}页') for i in range(50)])
    before = corpus.read_bytes()
    new = [f'新版星图第{i}页' for i in range(5)]
    archive(box, [(DAY, text, None) for text in new])
    run('extract_all', code=2)
    assert corpus.read_bytes() == before
    report = box.data / 'ingest_health.json'
    summary = load(report)['user_summary']
    assert (summary['previous'], summary['rows'], summary['forced']) == (50, 5, False)
    assert summary['issues'] and load(report)['user']['codex']['rows'] == 5
    run('extract_all', '--force')
    assert [r['msg'] for r in rows(corpus)] == new
    assert load(report)['user_summary']['forced'] is True


def test_devin_replies_without_source_ids(box):
    path = box.roaming / 'devin/cli/sessions.db'
    path.parent.mkdir(parents=True)
    replies = [f'第{i}轮：{REPLY}' for i in range(3)]
    with closing(sqlite3.connect(path)) as db, db:
        db.executescript("""
            CREATE TABLE sessions(id, working_directory);
            INSERT INTO sessions VALUES ('stars', 'sky');
            CREATE TABLE message_nodes(row_id, session_id, chat_message, created_at);
        """)
        for i, text in enumerate(replies):
            db.execute('INSERT INTO message_nodes VALUES (?, ?, ?, ?)',
                       (i, 'stars', json.dumps(dict(role='assistant', content=text)), DAY))
    run('extract_ai')
    actual = rows(box.data / 'ai_messages.jsonl')
    assert [(r['agent'], r['msg']) for r in actual] == [('devin-cli', t) for t in replies]
    assert len({r['msg_id'] for r in actual}) == 3


def test_zcode_read_only_even_if_file_disappears(box, monkeypatch):
    import extract_all
    path = box.home / '.zcode/cli/db/db.sqlite'
    path.parent.mkdir(parents=True)
    # 模拟探测到文件后、打开数据库前文件消失，不能只测空目录跳过。
    path.touch()
    connect = sqlite3.connect

    def disappear(database, **kwargs):
        assert kwargs.get('uri') and 'mode=ro' in database
        path.unlink()
        return connect(database, **kwargs)

    monkeypatch.setattr(sqlite3, 'connect', disappear)
    reader = extract_all.SessionReader('zcode', box.home)
    with pytest.raises(sqlite3.OperationalError, match='unable to open database file'):
        list(reader.rows())
    assert not path.exists()


def test_dedup_keeps_distinct_agents(box):
    jsonl(box.data / 'corpus_all.jsonl', [message('画出北斗', agent=a) for a in ('codex', 'codex', 'cursor')])
    run('dedup')
    items = rows(box.data / 'corpus_dedup.jsonl')
    assert [r['agent'] for r in items] == ['codex', 'cursor']
    assert len({r['msg_id'] for r in items if r['msg_id'].startswith('u_')}) == 2


def test_ctx_complete_turns_and_direct_lookup(box):
    archive(box, [(DAY, CORRECTION if i == 20 else f'请看星图第{i}页', f'第{i}页：{REPLY}') for i in range(1, 21)])
    for step in ('extract_all', 'extract_ai', 'dedup'):
        run(step)
    users = rows(box.data / 'corpus_dedup.jsonl')
    replies = rows(box.data / 'ai_messages.jsonl')
    assert len(users) == len(replies) == 20
    full = run('wm', 'ctx', 'stars', DAY)
    assert full.count('[用户]') == full.count('[AI]') == 20
    direct = run('wm', 'ctx', users[-1]['msg_id'], '--around', '1')
    assert '第18轮' not in direct and '→ 第20轮 [用户]' in direct
    for text in (full, direct):
        ai = f"第19轮 [AI] seq=19 msg_id={replies[18]['msg_id']} {DAY} | 第19页：{REPLY}"
        user = f"第20轮 [用户] seq=20 msg_id={users[-1]['msg_id']} {DAY} | {CORRECTION}"
        assert text.index(ai) < text.index(user)


def test_skill_folder_is_not_a_project(box, tmp_path):
    # 在副本中运行，拦截失效也不会把假账写进仓库。
    skill = tmp_path / 'skills/wordmirror'
    scripts = skill / 'scripts'
    scripts.mkdir(parents=True)
    for path in SCRIPTS.glob('*.py'):
        shutil.copyfile(path, scripts / path.name)
    output = run('wm', 'promise', 'add', '核对星图', scripts=scripts, cwd=skill, code=1)
    assert '不能在技能目录内记项目账' in output and '--global' in output
    assert not (skill / '.wordmirror').exists() and not (box.data / 'promises.jsonl').exists()


@pytest.fixture
def quoted(box):
    jsonl(box.data / 'corpus_dedup.jsonl', [message('说人话', msg_id='u_short'),
                                          message('我决定不再印刷星图', msg_id='u_long')])
    jsonl(box.data / 'ai_messages.jsonl', [message(REPLY, msg_id='a_one')])
    return box.profile / 'note.md'


@pytest.mark.parametrize('text,reason', [
    (None, 'file_missing'), ('# 没有引文', 'zero_checked'), ('你说「说人话」', 'date_missing'),
    (f'「{REPLY}」（{DAY}，Cursor）', 'agent_mismatch'),
    (f'{DAY} 「我决定……印刷星图」', 'negation_omitted'),
    (f'{DAY} [u_missing] 「说人话」', 'msg_id_not_found'),
    (f'{DAY} [u_long] 「说人话」', 'not_found'),
])
def test_strict_rejects_invalid_quote(quoted, text, reason):
    if text is not None:
        write(quoted, text)
    output = run('check_quotes', '--strict', quoted, code=2)
    assert reason + ':' in output and str(quoted) in output


def test_strict_without_any_reports():
    assert 'zero_checked:' in run('check_quotes', '--strict', code=2)


def test_short_quote_and_valid_ids(quoted):
    write(quoted, f'{DAY} 「说人话」\n{DAY} [u_long] 「我决定不再印刷星图」\n「{REPLY}」（{DAY}，Codex，a_one）')
    assert '共检查 3 条 · 直接匹配 3' in run('check_quotes', '--strict', quoted)


def test_both_promise_ledgers(box, quoted):
    for extra, ref in [(['--global'], '虚构全局引文'), ([], '虚构项目引文')]:
        run('wm', 'promise', 'add', '整理星图', '--date', DAY, '--ref', ref, *extra)
    output = run('check_quotes', '--strict', code=2)
    for folder, ref in [(box.data, '虚构全局引文'), (box.project / '.wordmirror', '虚构项目引文')]:
        assert f"{folder / 'promises.jsonl'}:line 1  「{ref}」" in output
    assert output.count('not_found:') == 2


QUESTIONS = ['我打算下周把星图的纸质目录全部整理完毕', CORRECTION, '我决定把北斗标成蓝色，其他星座保持灰色。']
DAYS = [DAY, '2026-01-02', '2026-03-08']


def profile(box):
    first, second, last = [f'- {d} 「{q}」\n' for d, q in zip(DAYS, QUESTIONS)]
    for name, text in {
        'evidence_brief': '# 证据底稿\n' + first + second + last,
        'portrait': '## 一句话\n喜欢给星图做标注。\n' + first,
        'habits': '## 怎么沟通\n先问清范围。\n' + second,
        'lines': '## 整理星图 · 还在走\n' + first + last,
        'noticed': '**标注逐渐减少**\n' + second + last,
        'ai-eyes': '### Codex：标注帮手\n' + second,
        'timeline': '### 绘制星图（2026-01 ~ 2026-03）\n' + first + last,
        'note': '这段时间，你只保留了北斗的名字。\n' + last,
    }.items():
        write(box.profile / (name + '.md'), text)
    dump(box.profile / 'eyes_script.json', {
        'group_chat': [dict(kind='sys', text='星图小组来了'), dict(kind='ai', agent='Codex', text='只留北斗'),
                       dict(kind='me', text='隐藏的台词')],
        'mirror_quotes': [dict(t=QUESTIONS[0], d=DAY, a='codex', zone='think')],
        'agent_bubbles': {'Codex': [dict(t=CORRECTION, d=DAYS[1])]},
        'day_highlights': {DAYS[2]: QUESTIONS[2]},
    })


def stats_snapshot(box):
    return {p.name: (p.stat().st_mtime_ns, hashlib.sha256(p.read_bytes()).hexdigest())
            for p in box.data.glob('stats_*.json')}


def eyes_data(box):
    html = (box.html / 'ai-eyes.html').read_text(encoding='utf-8')
    return json.JSONDecoder().raw_decode(html.split('const D = ', 1)[1])[0]


def test_archive_to_strict_report(box):
    archive(box, [(d, q, REPLY) for d, q in zip(DAYS, QUESTIONS)])
    for step in ('extract_all', 'extract_ai', 'dedup', 'build_session_cards', 'compute_stats',
                 'distill_materials', 'distill_insights'):
        run(step)
    health = load(box.data / 'ingest_health.json')
    assert health['user']['codex']['rows'] == health['ai']['codex']['rows'] == 3
    assert [r['msg'] for r in rows(box.data / 'corpus_dedup.jsonl')] == QUESTIONS
    card, = rows(box.data / 'sessions.jsonl')
    assert card['n_user'] == card['n_ai'] == 3 and card['ai_conclusion'] == REPLY
    mirror = load(box.data / 'materials_ai_mirror.json')
    assert mirror['ai_corrections'][0]['user_msg'] == CORRECTION and mirror['ai_observations']
    assert any(c['type'] == 'say_do' for c in load(box.data / 'materials_insights.json'))
    profile(box)
    run('render', 'all')
    assert QUESTIONS[2] in (box.html / 'index.html').read_text(encoding='utf-8')
    assert eyes_data(box)['mirror'][0]['t'] == QUESTIONS[0]
    assert '无法验证 0' in run('check_quotes', '--strict')
    before = stats_snapshot(box)
    assert {'stats_agents.json', 'stats_fingerprint.json', 'stats_wordfreq.json'} <= before.keys()
    web = os.getenv('WORDMIRROR_TEST_WEB') == '1'
    output = run('self_check', '--strict', *(['--web'] if web else []))
    assert stats_snapshot(box) == before
    assert '严格模式通过' in output
    git_line = next(line for line in output.splitlines() if '写回文件未进 git' in line)
    assert git_line.strip().startswith('!') and '跳过' in git_line
    if web:
        assert '2 页零JS错误' in output


@pytest.fixture
def ready(box):
    jsonl(box.data / 'corpus_dedup.jsonl', [message(q, d) for d, q in zip(DAYS, QUESTIONS)])
    run('compute_stats')
    profile(box)
    run('render', 'all')
    return box


@pytest.mark.parametrize('name', ['evidence_brief.md', 'note.md', 'eyes_script.json'])
def test_strict_missing_required_source(ready, name):
    (ready.profile / name).unlink()
    output = run('self_check', '--strict', code=1)
    assert re.search(rf'✗ .*缺 {re.escape(name)}', output) and '/ 1 失败' in output


def test_self_check_reports_all_quote_locations(ready):
    path = ready.profile / 'note.md'
    write(path, f'# 短笺\n{DAY} 「虚构北极星」\n\n{DAY} 「虚构南极星」')
    output = run('self_check', '--strict', code=1)
    for line, quote in [(2, '虚构北极星'), (4, '虚构南极星')]:
        assert f'{path}:{line}  「{quote}」   -> not_found:' in output


def test_public_privacy_failure(ready):
    dump(ready.data / 'layers/redact_list.json', {'names': ['星尘假社']})
    write(ready.data / 'layers/public.md', '公开说明：星尘假社')
    output = run('self_check', '--strict', code=1)
    assert re.search('✗ public.md 隐私检查 +发现 1 处敏感信息', output)


def test_dev_in_empty_project(box):
    assert not any(box.project.iterdir()) and not box.data.exists()
    output = run('self_check', '--mode', 'dev')
    assert '0 失败' in output and '出厂静态检查通过' in output
    assert not any(box.project.iterdir()) and not box.data.exists()


def test_superseded_and_closed_do_not_return(box):
    old, current, closed, pending = '旧版纸星盘', '新版云星盘', '手绘天球仪', '修复月面图册'
    jsonl(box.data / 'corpus_dedup.jsonl', [message('今晚观察彗星', DAYS[-1])])
    jsonl(box.data / 'user_writebacks.jsonl', [message(old, id='old'), message(current, id='new', supersedes=['old'])])
    # 在子进程中导入，避免复用其他测试导入时确定的数据目录。
    script = 'import json, vecsearch; print(json.dumps(list(vecsearch._iter_rows())))'
    indexed = json.loads(subprocess.check_output([sys.executable, '-c', script], cwd=SCRIPTS, encoding='utf-8'))
    assert [r['msg'] for r in indexed if r['_src'] == 'user_writebacks.jsonl'] == [current]
    jsonl(box.data / 'promises.jsonl', [dict(date=DAY, status='closed', text=closed)])
    dump(box.data / 'materials_decisions.json', {'commitments': [dict(date=DAY, text=t) for t in (old, closed, pending)]})
    run('distill_insights')
    candidates = load(box.data / 'materials_insights.json')
    assert [c['evidence'][0]['msg'] for c in candidates if c['type'] == 'say_do'] == [pending]
    assert old not in str(candidates) and closed not in str(candidates)

    # 旧写回也不能当作仍在推进的依据。仅新写回可以抵消对应的欠账。
    jsonl(box.data / 'promises.jsonl', [dict(date=DAY, status='open', text=t) for t in ('纸星盘和星表', '云星盘和月表')])
    jsonl(box.data / 'user_writebacks.jsonl', [message(old, DAYS[1], id='old'),
                                               message(current, DAYS[1], id='new', supersedes='old')])
    dump(box.data / 'materials_decisions.json', {'commitments': []})
    run('distill_insights')
    candidates = load(box.data / 'materials_insights.json')
    assert [c['evidence'][0]['msg'] for c in candidates if c['type'] == 'say_do'] == ['纸星盘和星表']


def test_dismissed_not_on_index(box):
    jsonl(box.profile / 'insights.jsonl', [dict(status='dismissed', fact='星图已过时'),
                                           dict(status='active', fact='星图需更新')])
    run('render', 'all')
    index = (box.html / 'index.html').read_text(encoding='utf-8')
    assert '星图需更新' in index and '星图已过时' not in index


def test_auto_sampling_and_share_privacy(box):
    once, blocked, safe = '私密星云暗号', '月影假社', '先说结论'
    items = [message(once, agent='cursor')]
    items.extend(message(text, d, sid=d) for text in (safe, blocked) for d in DAYS)
    jsonl(box.data / 'corpus_dedup.jsonl', items)
    dump(box.data / 'layers/redact_list.json', {'names': [blocked]})
    run('render', 'all')
    data = eyes_data(box)
    assert data['auto_sampled'] and data['sampling_note'] == '脚本抽样（未经人工精选）'
    assert not data['group_chat'] and [p['text'] for p in data['phrases_raw']] == [safe]
    assert {a['id'] for a in data['agents']} == {'cursor', 'codex'}
    assert once not in str(data) and blocked not in str(data)
    assert next(a for a in data['agents'] if a['id'] == 'cursor')['sample']['d'] == ''
    dump(box.profile / 'eyes_script.json', {'group_chat': [dict(kind='me', text='来自' + blocked, fact=blocked)]})
    run('render', 'all')
    chat = eyes_data(box)['group_chat']
    assert chat == [dict(kind='me', text='来自[已脱敏]', fact='[已脱敏]')]


def test_line_wall_and_unabridged_index(box):
    days = [f'2026-02-{n:02}' for n in range(1, 9)]
    jsonl(box.data / 'corpus_dedup.jsonl', [message(f'星图第{i}页', d) for i, d in enumerate(days, 1)])
    write(box.profile / 'lines.md', '## 星图 · 还在走\n' + ''.join(
        f'- {d} 「星图第{i}页」\n' for i, d in enumerate(days, 1)))
    run('render', 'all')
    line, = eyes_data(box)['lines']
    assert [f['d'] for f in line['facts']] == days[:6]
    record, = rows(box.profile / 'lines.jsonl')
    assert record['last_date'] == days[-1]


def test_export_and_calendar_templates():
    templates = SKILL / 'assets/templates'
    eyes = (templates / 'ai_eyes.html').read_text(encoding='utf-8')
    export = eyes.split("$('#wx-save').onclick", 1)[1].split('c.toBlob', 1)[0]
    keep = re.search(r'const keep = (L\.filter\(.*?\));', export)[1]
    assert "!items[i].classList.contains('pending')" in keep and 'keep.map(' in export
    shell = (templates / 'read_shell.html').read_text(encoding='utf-8')
    calendar = shell.split('var startParts =', 1)[1].split('var ym =', 1)[0]
    assert 'setDate(' in calendar and '86400000' not in calendar
    if shutil.which('node'):
        # 执行模板原句，跨过纽约冬令时切换那天，不能把 11 月 1 日算两遍。
        js = """
        const L = ['可见','未显示','已划掉'];
        const items = ['', 'pending', 'off'].map(k => ({classList:{contains:x=>x===k}}));
        const S = {start:'2026-10-31'};
        var startParts = """ + calendar + '\nconsole.log(JSON.stringify([' + keep + ', dateOf(2).getDate()]));'
        actual = subprocess.check_output(['node', '-e', js], env=dict(os.environ, TZ='America/New_York'))
        assert json.loads(actual) == [['可见'], 2]


def test_sync_whitelist_only(tmp_path, box):
    text = (SCRIPTS / 'sync.sh').read_text(encoding='utf-8')
    allowed = {'SKILL.md', 'README.md', 'LICENSE', 'references', 'scripts', 'assets'}
    assert set(re.search(r'^ALLOW=\(([^)]+)\)', text, re.M)[1].split()) == allowed
    assert re.findall(r'^\s*cp\s+(.+)$', text, re.M) == ['-R "$SRC/$item" "$dest/wordmirror/"']
    assert '_prototype' not in text and 'for item in "${ALLOW[@]}"' in text
    bash = shutil.which('bash')
    if not bash or (os.name == 'nt' and 'system32' in bash.lower()):
        return
    # 只发布临时构造的技能包；在 Bash 内用当前目录设置 HOME，兼容 Git Bash 的盘符转换。
    src = tmp_path / 'skills/wordmirror'
    write(src / 'scripts/sync.sh', text)
    for name in ('SKILL.md', 'README.md', 'LICENSE', 'references/a.md', 'assets/b.txt',
                 '_prototype/secret', 'tests/private.py', 'unknown.txt', 'scripts/__pycache__/junk'):
        write(src / name, '虚构样本')
    dest = box.home / '.agents/skills'
    dest.mkdir(parents=True)
    result = subprocess.run([bash, '-c', 'export HOME="$PWD/home"; bash skills/wordmirror/scripts/sync.sh'],
                            cwd=tmp_path, capture_output=True, encoding='utf-8', timeout=30)
    print(result.stdout, result.stderr)
    assert result.returncode == 0
    published = dest / 'wordmirror'
    assert {p.name for p in published.iterdir()} == allowed
    assert (published / 'assets/b.txt').read_bytes() == (src / 'assets/b.txt').read_bytes()
    assert not (published / 'scripts/__pycache__').exists()
