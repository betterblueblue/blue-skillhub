# -*- coding: utf-8 -*-
"""wm.py letter 命令与 self_check --scope letter 回归测试。

全部使用 tmp_path 虚构数据 + WORD_MIRROR_HOME 隔离环境变量，不碰 ~/.wordmirror。
"""
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest


SCRIPTS = Path(__file__).resolve().parents[1] / 'scripts'
WM = SCRIPTS / 'wm.py'
SELF_CHECK = SCRIPTS / 'self_check.py'
DAY = '2025-12-31'

LEAF = '今天先画两片叶子。'
PAINT = '再涂色，最后晾干。'
BOOK = '明年还想继续画一本植物图鉴。'
BODY = ('见字如面。\n\n'
        '春天你写下「今天先画两片叶子。」，说先别急着上色。\n\n'
        '后来你又提醒我「再涂色，最后晾干。」，事情总得一步一步来。\n\n'
        '年末你还提起「明年还想继续画一本植物图鉴。」，那就慢慢画下去。')
ANCHORS = [f'{LEAF}|u_leaf', f'{PAINT}|u_paint', f'{BOOK}|u_book']


@pytest.fixture
def box(tmp_path):
    home = tmp_path / 'home'
    root = tmp_path / 'store'
    project = tmp_path / 'project'
    roaming = home / 'AppData/Roaming'
    for folder in (home, root / 'data', project, roaming):
        folder.mkdir(parents=True)
    env = dict(os.environ)
    env.update({
        'HOME': str(home), 'USERPROFILE': str(home), 'WORD_MIRROR_HOME': str(root),
        'APPDATA': str(roaming), 'LOCALAPPDATA': str(home / 'AppData/Local'),
        'XDG_CONFIG_HOME': str(home / '.config'),
        'PYTHONIOENCODING': 'utf-8', 'PYTHONDONTWRITEBYTECODE': '1',
        'GIT_CEILING_DIRECTORIES': str(tmp_path),
    })
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'BASH_ENV'):
        env.pop(name, None)
    return SimpleNamespace(home=home, root=root, data=root / 'data', project=project,
                           tmp_path=tmp_path, env=env)


def write_jsonl(path, rows):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(''.join(json.dumps(row, ensure_ascii=False) + '\n' for row in rows), encoding='utf-8')


def read_jsonl(path):
    return [json.loads(line) for line in Path(path).read_text(encoding='utf-8').splitlines() if line.strip()]


def message(text, date, msg_id=None, agent='codex', sid='garden', proj='garden'):
    row = dict(msg=text, date=date, agent=agent, sid=sid, proj=proj, role='user')
    if msg_id:
        row['msg_id'] = msg_id
    return row


def seed_corpus(box, include_previous_year=True):
    rows = [message(LEAF, '2025-03-01', 'u_leaf'),
            message(PAINT, '2025-05-02', 'u_paint'),
            message(BOOK, '2025-09-10', 'u_book')]
    if include_previous_year:
        rows.insert(0, message('去年刚学着画线稿。', '2024-12-20', 'u_old'))
    write_jsonl(box.data / 'user_messages.jsonl', rows)


def run_script(script, args, box, *, input_text=None):
    return subprocess.run([sys.executable, str(script), *args], cwd=box.project, env=box.env,
                          input=input_text, capture_output=True, text=True, encoding='utf-8')


def wm(box, *args, input_text=None):
    return run_script(WM, list(args), box, input_text=input_text)


def wm_raw(box, *args, input_bytes):
    """按原始字节喂标准输入，避免 Windows 文本模式把 CRLF 再转义一次。"""
    r = subprocess.run([sys.executable, str(WM), *args], cwd=box.project, env=box.env,
                       input=input_bytes, capture_output=True)
    return SimpleNamespace(returncode=r.returncode,
                           stdout=r.stdout.decode('utf-8', errors='replace'),
                           stderr=r.stderr.decode('utf-8', errors='replace'))


def self_check(box, *args):
    return run_script(SELF_CHECK, list(args), box)


def save_annual(box, *extra, input_text=None):
    return wm(box, 'letter', 'save', '--title', '写给画画的朋友', '--date', DAY,
              *extra,
              '--body', BODY, '--kind', 'annual',
              '--anchor', ANCHORS[0], '--anchor', ANCHORS[1], '--anchor', ANCHORS[2],
              input_text=input_text)


# ===== wm.py letter pack =====

def test_letter_pack_cli_text_json_year_and_range(box):
    seed_corpus(box)
    r = wm(box, 'letter', 'pack')
    assert r.returncode == 0, r.stderr
    assert '朋友长信底料包（全部可见记录）' in r.stdout
    assert '【覆盖】' in r.stdout and '【防踩雷底账】' in r.stdout

    r = wm(box, 'letter', 'pack', '--year', '2025', '--json')
    assert r.returncode == 0, r.stderr
    pack = json.loads(r.stdout)
    assert pack['range'] == {'mode': 'year', 'year': 2025, 'from': '2025-01-01', 'to': '2025-12-31'}
    assert pack['coverage']['total_messages'] == 3
    assert {'range', 'as_of', 'coverage', 'rhythm', 'phrasing', 'moments', 'guardrails'} <= set(pack)

    r = wm(box, 'letter', 'pack', '--year', '2025')
    assert r.returncode == 0, r.stderr
    assert '年度朋友长信底料包（2025 年）' in r.stdout
    assert '2025-03-01' in r.stdout

    r = wm(box, 'letter', 'pack', '--from', '2025-05-01', '--to', '2025-09-30', '--json')
    assert r.returncode == 0, r.stderr
    custom = json.loads(r.stdout)
    assert custom['range'] == {'mode': 'custom', 'year': None, 'from': '2025-05-01', 'to': '2025-09-30'}
    assert custom['coverage']['total_messages'] == 2

    # --year 与 --from/--to 互斥
    r = wm(box, 'letter', 'pack', '--year', '2025', '--from', '2025-01-01')
    assert r.returncode != 0
    assert '不能同时' in (r.stdout + r.stderr)

    # 非法日期与非法年份都要清晰报错并非零退出
    r = wm(box, 'letter', 'pack', '--from', '2025-02-30')
    assert r.returncode != 0
    assert '日期' in (r.stdout + r.stderr)

    r = wm(box, 'letter', 'pack', '--year', '25')
    assert r.returncode != 0
    assert '年份' in (r.stdout + r.stderr)


# ===== wm.py letter verify =====

def test_letter_verify_cli_passes_and_blocks_fabricated_quote(box):
    seed_corpus(box)
    args = ['letter', 'verify', '--title', '写给画画的朋友', '--date', DAY,
            '--body', BODY, '--kind', 'annual',
            '--anchor', ANCHORS[0], '--anchor', ANCHORS[1], '--anchor', ANCHORS[2]]
    r = wm(box, *args)
    assert r.returncode == 0, r.stdout + r.stderr
    assert '核验通过' in r.stdout and '3' in r.stdout

    r = wm(box, *args, '--json')
    assert r.returncode == 0, r.stdout + r.stderr
    result = json.loads(r.stdout)
    assert result['ok'] is True and result['kind'] == 'annual' and result['quote_count'] == 3
    assert result['errors'] == [] and len(result['resolved_anchors']) == 3

    # 夹带未登记的「编造原话」→ 非零退出并列出错误
    bad_body = BODY + '\n\n那时你还说「编造原话」。'
    bad_args = ['letter', 'verify', '--title', '写给画画的朋友', '--date', DAY,
                '--body', bad_body, '--kind', 'annual',
                '--anchor', ANCHORS[0], '--anchor', ANCHORS[1], '--anchor', ANCHORS[2]]
    r = wm(box, *bad_args)
    assert r.returncode != 0
    assert '核验未通过' in r.stdout and '没有对应的有效原话出处' in r.stdout

    r = wm(box, *bad_args, '--json')
    assert r.returncode != 0
    bad = json.loads(r.stdout)
    assert bad['ok'] is False and any('没有对应的有效原话出处' in e for e in bad['errors'])

    # --body 与 --body-file 互斥、也不能都不给
    r = wm(box, 'letter', 'verify', '--title', 'x', '--date', DAY, '--kind', 'annual',
           '--body', BODY, '--body-file', '-', input_text=BODY)
    assert r.returncode != 0 and '不能同时' in (r.stdout + r.stderr)
    r = wm(box, 'letter', 'verify', '--title', 'x', '--date', DAY, '--kind', 'annual')
    assert r.returncode != 0 and '--body' in (r.stdout + r.stderr)


# ===== wm.py letter save =====

def test_letter_save_body_file_bom_crlf_stdin_kind_and_plain_body(box):
    seed_corpus(box)
    body = BODY + '\n\n' + '这一页只是多写几句，把长信写得更完整一些。' * 6 + '\n\n最后一段收个尾。'
    # 文件路径：UTF-8 BOM + CRLF 多段长信
    src = box.project / '长信.txt'
    src.write_bytes(b'\xef\xbb\xbf' + body.replace('\n', '\r\n').encode('utf-8'))
    r = wm(box, 'letter', 'save', '--title', '年度长信一', '--date', DAY,
           '--body-file', str(src), '--kind', 'annual',
           '--anchor', ANCHORS[0], '--anchor', ANCHORS[1], '--anchor', ANCHORS[2])
    assert r.returncode == 0, r.stdout + r.stderr
    rows = read_jsonl(box.data / 'letters_inbox.jsonl')
    assert len(rows) == 1
    row = rows[0]
    assert row['kind'] == 'annual'
    assert row['body'] == body
    assert '\r' not in row['body'] and '\ufeff' not in row['body']
    assert len(row['body'].split('\n\n')) >= 4
    assert row['anchors'] == [dict(quote=LEAF, msg_id='u_leaf'),
                              dict(quote=PAINT, msg_id='u_paint'),
                              dict(quote=BOOK, msg_id='u_book')]

    # stdin（--body-file -）：同样带 BOM 与 CRLF
    stdin_body = ('第二次写信，还是那几句老话。\n\n'
                  '你说「今天先画两片叶子。」，这句话一直记着。\n\n'
                  '末尾再念一遍「今天先画两片叶子。」。')
    r = wm_raw(box, 'letter', 'save', '--title', '年度长信二', '--date', DAY,
               '--body-file', '-', '--kind', 'annual', '--anchor', ANCHORS[0],
               input_bytes=b'\xef\xbb\xbf' + stdin_body.replace('\n', '\r\n').encode('utf-8'))
    assert r.returncode == 0, r.stdout + r.stderr
    rows = read_jsonl(box.data / 'letters_inbox.jsonl')
    assert len(rows) == 2
    stdin_row = rows[1]
    assert stdin_row['kind'] == 'annual' and stdin_row['body'] == stdin_body
    assert '\r' not in stdin_row['body'] and '\ufeff' not in stdin_row['body']

    # 原有 --body 用法保持兼容，默认仍是阶段来信
    r = wm(box, 'letter', 'save', '--title', '阶段小札', '--date', DAY,
           '--body', '今天先画两片叶子。', '--anchor', ANCHORS[0])
    assert r.returncode == 0, r.stdout + r.stderr
    rows = read_jsonl(box.data / 'letters_inbox.jsonl')
    assert len(rows) == 3
    plain = rows[2]
    assert plain['kind'] == 'stage' and plain['body'] == '今天先画两片叶子。'
    assert plain['anchors'] == [dict(quote=LEAF, msg_id='u_leaf')]

    # list 保留原有字段，同时标出年度长信 / 阶段来信
    r = wm(box, 'letter', 'list')
    assert r.returncode == 0, r.stderr
    for item in rows:
        assert item['letter_id'] in r.stdout and item['title'] in r.stdout and item['date'] in r.stdout
    assert '年度长信' in r.stdout and '阶段来信' in r.stdout


# ===== self_check --strict --scope letter =====

def test_self_check_letter_scope_minimal_home(box):
    seed_corpus(box, include_previous_year=False)
    # 最小语料目录：没有 report_evidence.json，也没有 profile 画像文件
    assert not (box.data / 'report_evidence.json').exists()
    assert not (box.data / 'profile').exists()

    # 还没有任何来信：必须失败
    r = self_check(box, '--strict', '--scope', 'letter')
    assert r.returncode != 0
    assert '来信严格验真' in r.stdout and '没有可核验的来信' in r.stdout

    # 收藏合法年度长信后，不依赖画像与报告也能通过严格验真
    r = save_annual(box)
    assert r.returncode == 0, r.stdout + r.stderr
    assert not (box.data / 'report_evidence.json').exists()
    assert not (box.data / 'profile').exists()

    r = self_check(box, '--strict', '--scope', 'letter')
    assert r.returncode == 0, r.stdout + r.stderr
    assert '严格模式通过' in r.stdout and '0 失败' in r.stdout
    assert '✓ 来信严格验真' in r.stdout

    # 篡改信箱：年度长信正文夹带未登记引文，必须拦住
    path = box.data / 'letters_inbox.jsonl'
    rows = read_jsonl(path)
    rows[0]['body'] = rows[0]['body'] + '\n\n后来又补了一句「编造原话」。'
    write_jsonl(path, rows)
    r = self_check(box, '--strict', '--scope', 'letter')
    assert r.returncode != 0
    assert '✗ 来信严格验真' in r.stdout and '没有对应的有效原话出处' in r.stdout


def test_letter_scope_rejects_corrupt_privacy_and_bad_offline_page(box):
    seed_corpus(box, include_previous_year=False)
    r = save_annual(box)
    assert r.returncode == 0, r.stdout + r.stderr

    # 合法离线页通过当前检查
    page_dir = box.root / 'products/html'
    page_dir.mkdir(parents=True)
    page = page_dir / 'desk.html'
    good = ('<!doctype html><html><head><meta http-equiv="Content-Security-Policy" '
            'content="default-src \'none\'; connect-src \'none\'"></head><body>'
            '<script>\nconst DESK_RUNTIME = {"mode":"static"};\n'
            'const DESK_DATA = {"periods":{},"chronicle":{},"memory":{},"perspectives":{},"letters":[{"title":"写给画画的朋友","date":"2025-12-31","body":'
            + json.dumps(BODY, ensure_ascii=False) + '}]};\n'
            '</script></body></html>')
    page.write_text(good, encoding='utf-8')
    r = self_check(box, '--strict', '--scope', 'letter')
    assert r.returncode == 0, r.stdout + r.stderr
    assert '✓ 行动复盘离线页' in r.stdout

    # 离线页夹带外联与令牌 → 必须失败
    page.write_text(good.replace('<body>', '<body><a href="https://example.invalid/x">x</a>')
                    + 'X-WM-Token', encoding='utf-8')
    r = self_check(box, '--strict', '--scope', 'letter')
    assert r.returncode != 0
    assert '✗ 行动复盘离线页' in r.stdout

    # 隐私脱敏规则文件损坏 → 直接失败，绝不跳过
    page.write_text(good, encoding='utf-8')
    (box.data / 'layers').mkdir(parents=True, exist_ok=True)
    (box.data / 'layers/redact_list.json').write_text('{坏文件', encoding='utf-8')
    r = self_check(box, '--strict', '--scope', 'letter')
    assert r.returncode != 0
    assert '✗ 隐私脱敏规则' in r.stdout
