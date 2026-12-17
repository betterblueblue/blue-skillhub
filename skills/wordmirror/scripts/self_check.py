# -*- coding: utf-8 -*-
"""言镜（wordmirror）自检脚本：改版、重蒸馏或提交前跑一遍，快速校验结构、隐私、引文与交接缝。

用法：
  python scripts/self_check.py            # 快检（非严格引文模式）
  python scripts/self_check.py --strict   # 严格交付模式（引文不可验证直接判失败）
  python scripts/self_check.py --web      # 连浏览器一起验
"""
import argparse
import shutil
import glob
import json
import os
import re
import subprocess
import sys

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.getcwd()
parser = argparse.ArgumentParser(description=__doc__)
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--mode', choices=['dev'])
mode.add_argument('--strict', action='store_true')
parser.add_argument('--web', action='store_true')
args = parser.parse_args()
strict = args.strict
dev = args.mode == 'dev'
sys.dont_write_bytecode = True
if dev:
    os.environ['WORD_MIRROR_HOME'] = BASE
import _common as common
import _privacy as privacy

DATA = os.path.abspath(common.DATA)
PROD = os.path.abspath(common.PRODUCTS)
os.chdir(BASE)
RUN = dict(capture_output=True, text=True, encoding='utf-8', errors='replace')

PASS, FAIL, WARN = '✓', '✗', '!'
results = []


def check(name, ok, detail=''):
    results.append((PASS if ok is True else (WARN if ok is None else FAIL), name, detail))


BS = chr(92)

# ===== 1. 旧命名残留 =====
OLD_NAMES = ['产出样例', '承诺追踪器', '画像与协作', '年度之书', '项目基因库', '决策档案',
             '能力光谱', '文娟记忆包', '时间胶囊', '提问模式', '每日传记', '跨agent人格']
hits = []
scan_files = []
patterns = ['scripts/*.py', 'references/*.md', 'assets/templates/*', '*.md']
if not dev:
    patterns.extend([os.path.join(PROD, '*.md'), os.path.join(PROD, 'html/*.html'), os.path.join(DATA, '*.json')])
for pat in patterns:
    scan_files += [f for f in glob.glob(pat) if os.path.isfile(f)]
for f in scan_files:
    if 'A1_' in f or '手调版' in f or f.replace(BS, '/').endswith('scripts/self_check.py'):
        continue
    try:
        t = open(f, encoding='utf-8', errors='replace').read()
    except Exception:
        continue
    for k in OLD_NAMES:
        if k in t:
            hits.append('%s -> %s' % (f, k))
check('旧命名残留', not hits, '; '.join(hits[:5]) if hits else '扫描 %d 个文件零残留' % len(scan_files))

# ===== 1b. 旧六页前身文件名残留 =====
OLD6_FILES = ['recurs.md', 'decisions.md', 'tasks.md', 'ai-view.md']
ALLOW_HIST = ('旧版', '历史', '参考用', '-历史', '前身', '已并入')
hits6 = []
for f in scan_files:
    if 'A1_' in f or f.replace(BS, '/').endswith('scripts/self_check.py'):
        continue
    try:
        t = open(f, encoding='utf-8', errors='replace').read()
    except Exception:
        continue
    for k in OLD6_FILES:
        for ln in t.splitlines():
            if k in ln and not any(c in ln for c in ALLOW_HIST):
                hits6.append('%s -> %s' % (f, k))
                break
check('旧六页前身残留', not hits6, '; '.join(sorted(set(hits6))[:5]) if hits6 else '无旧前身文件被引用')

# ===== 2. 关键文件存在 =====
missing_core = [f for f in [
    'SKILL.md', 'README.md', 'scripts/wm.py', 'scripts/render.py', 'scripts/check_quotes.py',
    'scripts/_antiloop.py', 'scripts/_themes.py', 'scripts/vecsearch.py', 'scripts/extract_all.py', 'scripts/extract_ai.py',
    'scripts/compute_stats.py', 'scripts/distill_materials.py', 'scripts/distill_insights.py',
    'scripts/_desk.py', 'scripts/_server.py', 'assets/templates/press_desk.html',
] if not os.path.exists(f)]
check('关键文件存在', not missing_core, '核心文件齐全' if not missing_core else '缺: ' + ', '.join(missing_core))

# ===== 3. index 链接 =====
idx_p = os.path.join(PROD, 'html/index.html')
if dev:
    pass
elif not os.path.exists(idx_p):
    check('index 链接', None, '还没有产物（先按 ingest-protocol.md 提取 + render.py all），跳过')
else:
    t = open(idx_p, encoding='utf-8').read()
    links = re.findall(r'href="file:///([^"]+)"', t)
    dead = [l for l in links if not os.path.exists(l)]
    mds = [os.path.basename(f) for f in glob.glob(os.path.join(PROD, '*.md'))]
    linked_mds = [os.path.basename(l) for l in links if l.endswith('.md')]
    orphan = [md for md in mds if md not in linked_mds and '随身说明书' not in md]
    check('index 链接', not dead and not orphan,
          '%d 链接零死链' % len(links) if not dead and not orphan else '死链:%s 孤儿:%s' % (dead, orphan))

# ===== 4. 读页模板存在 =====
missing_tpl = [f for f in ('read_shell.html', 'ai_eyes.html')
               if not os.path.exists(os.path.join('assets', 'templates', f))]
check('读页模板存在', not missing_tpl, '模板齐全' if not missing_tpl else '缺: ' + ', '.join(missing_tpl))

# ===== 4b. 沉浸页产物：零外联 + 数据已注入 =====
ae_p = os.path.join(PROD, 'html/ai-eyes.html')
if dev:
    pass
elif not os.path.exists(ae_p):
    check('沉浸页产物', None, '还没生成（render.py all 会随 index 一起出；语料为空时不出），跳过')
else:
    t = open(ae_p, encoding='utf-8').read()
    ext = re.findall(r'(?:src|href)\s*=\s*"https?://|url\(\s*https?://|fetch\(|XMLHttpRequest|import\(', t)
    filled = '/*__DATA__*/' not in t and 'const D = {' in t
    secs = all('id="s-%s"' % s in t for s in ('mirror', 'phone', 'chat', 'wall'))
    check('沉浸页产物', not ext and filled and secs,
          '零外联、数据已注入、四区块齐' if not ext and filled and secs
          else '外联:%s 数据未注入:%s 缺区块:%s' % (ext[:2] or '无', not filled, not secs))

# ===== 5. skill 包结构与出厂零真实数据 =====
sk_struct = []
required_refs = [
    'SKILL.md',
    'references/DESIGN.md',
    'references/PRODUCT_GUIDE.md',
    'references/new-idea-gate-protocol.md',
    'references/init-protocol.md',
    'references/ingest-protocol.md',
    'references/distill-report-protocol.md',
    'references/distill-prompts.md',
    'references/portrait-template.md',
    'references/habits-template.md',
    'references/query-protocol.md',
    'references/writeback-protocol.md',
    'references/privacy-rules.md',
    'references/mirror-protocol.md',
    'references/mirror-letter-protocol.md',
    'references/review-session-protocol.md',
    'references/data-locations.md',
    'scripts/wm.py',
]
for f in required_refs:
    if not os.path.exists(f):
        sk_struct.append(f)
skm = open('SKILL.md', encoding='utf-8').read() if os.path.exists('SKILL.md') else ''
if 'allowed-tools' not in skm:
    sk_struct.append('SKILL.md 缺 allowed-tools')
if 'references/' not in skm:
    sk_struct.append('SKILL.md 缺按需加载表')
if re.search(r'[A-Z]:\\agent', skm):
    sk_struct.append('SKILL.md 仍有写死绝对路径')
for leak in ['portrait.md', 'habits.md']:
    if os.path.exists(leak):
        sk_struct.append('用户数据泄漏进 skill 包: ' + leak)
check('skill 包结构', not sk_struct, '标准结构完整，零用户数据' if not sk_struct else '缺/违规: ' + ', '.join(sk_struct))

# ===== 6. skill layers 零真实数据 =====
try:
    rl = json.load(open(os.path.join('assets', 'layers', 'redact_list.json'), encoding='utf-8'))
    leak = [k for k, v in rl.items() if isinstance(v, list) and v]
    check('skill layers 零真实数据', not leak, '清单全空，安全' if not leak else '清单混入真实数据: %s' % leak)
except Exception as e:
    check('skill layers 零真实数据', False, str(e)[:80])

def finish():
    fails = sum(mark == FAIL for mark, _, _ in results)
    warns = sum(mark == WARN for mark, _, _ in results)
    for mark, name, detail in results:
        print(' %s %-16s %s' % (mark, name, detail))
    print('结果: %d 通过 / %d 警告 / %d 失败' % (len(results) - fails - warns, warns, fails))
    if fails:
        sys.exit(1)
    print('结论: ' + ('出厂静态检查通过' if dev else '严格模式通过' if strict else '检查通过'))


if dev:
    finish()
    sys.exit(0)

# ===== 7. 在数据所在目录判断是否被跟踪 =====
label = '写回文件未进 git'
if not shutil.which('git') or not os.path.isdir(DATA):
    check(label, None, '找不到 git 或数据目录，跳过')
else:
    try:
        private_files = ['user_writebacks.jsonl', 'themes.json', 'theme_links.jsonl',
                         'freeze_list.jsonl', 'bets.jsonl']
        r = subprocess.run(['git', 'ls-files', '--', *private_files], cwd=DATA, **RUN)
        if r.returncode != 0:
            check(label, None, '非 Git 仓库或查询失败，跳过：' + r.stderr.strip())
        else:
            tracked = r.stdout.splitlines()
            check(label, not tracked, '写回文件被 git 跟踪：' + '、'.join(tracked) if tracked else '未被跟踪')
    except OSError as exc:
        check(label, None, 'git 不可用，跳过：' + str(exc))

public = os.path.join(DATA, 'layers', 'public.md')
if os.path.isfile(public):
    with open(public, encoding='utf-8') as stream:
        hits = privacy.scan_privacy(stream.read(), privacy.load_redact_list(DATA))
    check('public.md 隐私检查', not hits, '发现 %d 处敏感信息' % len(hits))


def ingest_errors(node, path=''):
    if isinstance(node, dict):
        if node.get('status') == 'error':
            yield path or '提取记录'
        for key, val in node.items():
            yield from ingest_errors(val, (path + '.' + key).strip('.'))
    elif isinstance(node, list):
        for i, val in enumerate(node):
            yield from ingest_errors(val, f'{path}[{i}]')


health = os.path.join(DATA, 'ingest_health.json')
if os.path.isfile(health):
    try:
        with open(health, encoding='utf-8') as stream:
            errors = list(ingest_errors(json.load(stream)))
        check('ingest_health.json', None if errors else True, '提取失败：' + '、'.join(errors) if errors else '无提取错误')
    except (ValueError, OSError) as exc:
        check('ingest_health.json', False, str(exc))

# ===== 8. 产品层无能力编号 =====
leak_c = []
for f in glob.glob(os.path.join(PROD, '*.md')) + glob.glob(os.path.join(PROD, 'html/*.html')):
    if 'A1_' in f:
        continue
    t = open(f, encoding='utf-8', errors='replace').read()
    if re.search(r'\bC0\d\b|\bC1\d\b', t):
        leak_c.append(f)
check('产品层无能力编号', not leak_c, '干净' if not leak_c else str(leak_c))

# ===== 9. JSON 文件合法（含 eyes_script.json）=====
bad_json = []
json_targets = (
    [os.path.join(DATA, 'tracker_items.json'), os.path.join(DATA, 'profile', 'eyes_script.json')]
    + glob.glob(os.path.join(DATA, 'materials_*.json'))
    + glob.glob(os.path.join(DATA, 'stats_*.json'))
)
for f in json_targets:
    if not os.path.exists(f):
        continue
    try:
        json.load(open(f, encoding='utf-8'))
    except Exception as e:
        bad_json.append('%s (%s)' % (os.path.basename(f), str(e)[:50]))
check('JSON 合法性', not bad_json, '全部合法' if not bad_json else '; '.join(bad_json))

# ===== 10. 仅读取统计结果，容许文件系统时间精度误差 =====
_cdp = os.path.join(DATA, 'corpus_dedup.jsonl')
has_corpus = os.path.exists(_cdp) and any(l.strip() for l in open(_cdp, encoding='utf-8', errors='replace'))
if not has_corpus:
    check('统计文件时效', None, '还没提取语料，跳过')
else:
    stats = glob.glob(os.path.join(DATA, 'stats_*.json'))
    stale = [os.path.basename(p) for p in stats if os.path.getmtime(p) + 2 < os.path.getmtime(_cdp)]
    check('统计文件时效', bool(stats) and not stale,
          '缺 stats_*.json' if not stats else '早于语料：' + '、'.join(stale) if stale else '统计未过期')

# ===== 11. 用户画像与六页报告源就位 =====
has_profile = os.path.exists(os.path.join(DATA, 'profile', 'portrait.md')) or has_corpus
for need in ('portrait.md', 'habits.md'):
    p = os.path.join(DATA, 'profile', need)
    if os.path.exists(p):
        check('画像就位(%s)' % need, True)
    elif not has_corpus:
        check('画像就位(%s)' % need, None, '还没提取语料，跳过')
    else:
        check('画像就位(%s)' % need, False, '数据在但 %s 缺失——按 init-protocol.md 整理' % need)

SIX_PAGE_MD = ['lines.md', 'noticed.md', 'ai-eyes.md', 'timeline.md']
if has_profile:
    missing_sp = [f for f in SIX_PAGE_MD if not os.path.exists(os.path.join(DATA, 'profile', f))]
    check('六页报告源就位', not missing_sp,
          '六页源齐全' if not missing_sp else '缺: ' + ', '.join(missing_sp))
else:
    check('六页报告源就位', None, '还没数据，跳过')

for label, fname in (('证据底稿就位', 'evidence_brief.md'), ('首页短笺就位', 'note.md'), ('沉浸页剧本就位', 'eyes_script.json')):
    p = os.path.join(DATA, 'profile', fname)
    if has_profile:
        exists = os.path.isfile(p)
        check(label, True if exists else (False if strict and has_corpus else None),
              '%s 已就位' % fname if exists else '缺 %s' % fname)
    else:
        check(label, None, '还没数据，跳过')

# ===== 12. 产物引文严格可追溯（check_quotes，含 eyes_script.json 与日期校验）=====
# 引文索引依赖字符串语料。先检查类型，坏行统一在第 16 项报告。
corpus_error = None
try:
    common.read_source_ledger(_cdp)
except (OSError, ValueError) as exc:
    corpus_error = str(exc)
    check('产物引文可追溯', False, '语料损坏，无法核对引文，详见账本行检查。')
else:
    cmd = [sys.executable, '-B', os.path.join(BASE, 'scripts/check_quotes.py')]
    if strict:
        cmd.append('--strict')
    try:
        r = subprocess.run(cmd, cwd=PROJECT, env=dict(os.environ, PYTHONIOENCODING='utf-8'), **RUN)
        ok = True if not r.returncode else (None if not strict and r.returncode == 1 and not r.stderr else False)
        check('产物引文可追溯', ok, '\n' + r.stdout + r.stderr)
    except (OSError, subprocess.SubprocessError) as exc:
        check('产物引文可追溯', False, '\n'.join(str(s or '') for s in (
            exc, getattr(exc, 'stdout', ''), getattr(exc, 'stderr', ''))))

# ===== 13. 04 发现每条至少两条带日期原话 =====
np_ = os.path.join(DATA, 'profile', 'noticed.md')
if not os.path.exists(np_):
    check('04 发现有证据', None, '还没有 noticed.md，跳过')
else:
    weak, n_find = [], 0
    block = None
    _ev_re = re.compile(r'(?:\d{4}-\d{2}(?:-\d{2})?[^\n]*「[^」]+」|「[^」]+」[（(]\s*\d{4}-\d{2}-\d{2})')

    def _close(b):
        if b and len(_ev_re.findall(b[1])) < 2:
            weak.append(b[0][:30])

    for ln in open(np_, encoding='utf-8', errors='replace').read().splitlines():
        if re.match(r'\*\*[^*]', ln.strip()):
            _close(block)
            n_find += 1
            block = [ln.strip('* '), '']
        elif ln.startswith('#'):
            _close(block)
            block = None
        elif block:
            block[1] += ln + '\n'
    _close(block)
    check('04 发现有证据', not weak,
          '%d 条发现都有 ≥2 条带日期原话' % n_find if not weak else '证据不足两条: %s' % weak)

# ===== 14. 交接缝对账（lines.md <-> render._eyes_lines <-> lines.jsonl）=====
lp = os.path.join(DATA, 'profile', 'lines.md')
if not os.path.exists(lp):
    check('交接缝对账', None, '还没有 lines.md，跳过')
else:
    import render as _r
    md = open(lp, encoding='utf-8', errors='replace').read()
    n_head = len(re.findall(r'^##+ ', md, re.M))
    parsed = _r._eyes_lines()
    probs = []
    if n_head != len(parsed):
        probs.append('lines.md 有 %d 个线标题但只解析出 %d 条——检查标题是否含状态（还在走/已经收线/没了下文）' % (n_head, len(parsed)))
    lj = os.path.join(DATA, 'profile', 'lines.jsonl')
    if os.path.exists(lj):
        n_idx = sum(1 for l in open(lj, encoding='utf-8') if l.strip())
        if n_idx != len(parsed):
            probs.append('lines.jsonl %d 条 ≠ 解析 %d 条——重跑 render.py all' % (n_idx, len(parsed)))
    elif parsed:
        probs.append('缺 lines.jsonl 索引——跑一次 render.py all 会生成')
    check('交接缝对账', not probs, '线散文与索引对得上' if not probs else '；'.join(probs))

# ===== 15. 回放与名牌供料检查 =====
def _w(s):
    return sum(1 if ord(c) > 0x2E7F else .5 for c in s)

feed = []
ap = os.path.join(DATA, 'profile', 'ai-eyes.md')
if os.path.exists(ap):
    for key, t in re.findall(r'^### ([\w\- /]+)[：:](.+?)\s*$', open(ap, encoding='utf-8', errors='replace').read(), re.M):
        if '/' in key:
            feed.append('ai-eyes.md「%s」几个工具合一张卡，拆开各写一张' % key.strip())
        if _w(t) > 12:
            feed.append('ai-eyes.md「%s」的称呼超过 12 字，名牌放不下一行' % key.strip())
tp = os.path.join(DATA, 'profile', 'timeline.md')
if os.path.exists(tp):
    stages = re.findall(r'^### (.+)$', open(tp, encoding='utf-8', errors='replace').read(), re.M)
    import render as _r
    chs = _r._story_chapters()
    if stages and len(chs) < len(stages):
        feed.append('timeline.md 有 %d 个阶段只有 %d 个写了（YYYY-MM ~ YYYY-MM）区间' % (len(stages), len(chs)))
    feed += ['timeline.md 阶段「%s」超过 12 字，回放大字会被压小' % c['name'] for c in chs if _w(c['name']) > 12]
check('回放与名牌供料', True if not feed else None, '工具卡一卡一称呼、阶段带区间' if not feed else '；'.join(feed))

# ===== 16. 账本合法性 =====
bad_led = [corpus_error] if corpus_error else []
for name in ('freeze_list.jsonl', 'bets.jsonl'):
    if os.path.exists(os.path.join(DATA, name)):
        try:
            import _antiloop
            _antiloop.read_records(DATA, name)
        except (ImportError, OSError, ValueError) as exc:
            bad_led.append(str(exc))
if any(os.path.exists(os.path.join(DATA, f)) for f in ('themes.json', 'theme_links.jsonl')):
    try:
        import _themes
        _themes.load_themes(DATA, strict=True)
        _themes.load_theme_links(DATA, strict=True)
    except (ImportError, OSError, ValueError) as exc:
        bad_led.append('主题记录有误：' + str(exc))
insight_ids = set()


def check_insight(row):
    if 'id' in row:
        key = row['id']
        if not isinstance(key, str) or not key.strip():
            raise ValueError('发现编号不能为空。')
        if key in insight_ids:
            raise ValueError('发现编号重复：' + key)
        insight_ids.add(key)
    if row.get('status') not in ('active', 'confirmed', 'dismissed', 'archived'):
        raise ValueError('发现的 status 不合法。')
    if not isinstance(row.get('fact'), str) or not row['fact'].strip():
        raise ValueError('发现的 fact 必须是非空文字。')


try:
    common.read_ledger(os.path.join(DATA, 'profile', 'insights.jsonl'), validate=check_insight)
except (OSError, ValueError) as exc:
    bad_led.append(str(exc))
wb_ids, wb_sups = set(), []
for name in ('promises.jsonl', 'user_writebacks.jsonl'):
    try:
        records = common.read_source_ledger(os.path.join(DATA, name))
    except (OSError, ValueError) as exc:
        bad_led.append(str(exc))
        continue
    if name == 'user_writebacks.jsonl':
        for row in records:
            if row.get('id'):
                wb_ids.add(row['id'])
            ids = row.get('supersedes')
            if ids:
                wb_sups.extend(ids if isinstance(ids, list) else [ids])
dangling = [s for s in wb_sups if not isinstance(s, str) or s not in wb_ids]
if dangling:
    bad_led.append('supersedes 指向不存在的 id: %s' % dangling)
check('账本行合法', not bad_led, '全部合法' if not bad_led else '；'.join(bad_led[:3]))

# ===== 17. 浏览器全页加载（--web）=====
if args.web:
    pages = [p for p in ('desk.html', 'index.html', 'ai-eyes.html') if os.path.isfile(os.path.join(PROD, 'html', p))]
    missing = [name for name in ('desk.html', 'index.html') if name not in pages]
    if missing:
        check('浏览器全页加载', False, '缺少网页：' + '、'.join(missing) + '，请先运行 python scripts/render.py all。')
        finish()
    try:
        from playwright.sync_api import sync_playwright
        errs = []
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page()
            pg.on('pageerror', lambda e: errs.append(str(e)[:80]))
            for u in pages:
                pg.goto('file:///' + os.path.join(PROD, 'html', u).replace(BS, '/'))
                pg.wait_for_timeout(400)
            b.close()
        detail = '%d 页零JS错误' % len(pages)
        if len(pages) == 3:
            detail += '（工作台正常，原有 2 页零JS错误）'
        check('浏览器全页加载', not errs, detail if not errs else str(errs[:2]))
    except ImportError:
        check('浏览器全页加载', None, 'playwright 未装，跳过')
else:
    check('浏览器全页加载', None, '跳过（--web 开启）')

# ===== 汇总 =====
finish()
