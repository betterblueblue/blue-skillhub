# -*- coding: utf-8 -*-
"""言镜（wordmirror）自检脚本：改版、重蒸馏或提交前跑一遍，快速校验结构、隐私、引文与交接缝。

用法：
  python scripts/self_check.py            # 快检（非严格引文模式）
  python scripts/self_check.py --strict   # 严格交付模式（引文不可验证直接判失败）
  python scripts/self_check.py --strict --scope letter   # 年度长信快车道：只验数据目录、隐私清单、可见语料、已收藏来信与离线页
  python scripts/self_check.py --web      # 连浏览器一起验
"""
import argparse
import shutil
from collections import Counter
import glob
import json
import os
import re
import subprocess
import sys
from pathlib import Path

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROJECT = os.getcwd()
parser = argparse.ArgumentParser(description=__doc__)
mode = parser.add_mutually_exclusive_group()
mode.add_argument('--mode', choices=['dev'])
mode.add_argument('--strict', action='store_true')
parser.add_argument('--web', action='store_true')
parser.add_argument('--scope', choices=('all', 'letter'), default='all')
parser.add_argument('--require-annual', action='store_true', help='--strict --scope letter 时强制要求至少有一封年度长信')
args = parser.parse_args()
strict = args.strict
dev = args.mode == 'dev'
sys.dont_write_bytecode = True
if dev:
    os.environ['WORD_MIRROR_HOME'] = BASE
import _common as common
import _privacy as privacy
import _memory as memory

DATA = os.path.abspath(common.DATA)
PROD = os.path.abspath(common.PRODUCTS)
os.chdir(BASE)
RUN = dict(capture_output=True, text=True, encoding='utf-8', errors='replace')

PASS, FAIL, WARN = '✓', '✗', '!'
results = []


def check(name, ok, detail=''):
    results.append((PASS if ok is True else (WARN if ok is None else FAIL), name, detail))


def finish():
    fails = sum(mark == FAIL for mark, _, _ in results)
    warns = sum(mark == WARN for mark, _, _ in results)
    for mark, name, detail in results:
        print(' %s %-16s %s' % (mark, name, detail))
    print('结果: %d 通过 / %d 警告 / %d 失败' % (len(results) - fails - warns, warns, fails))
    if fails:
        sys.exit(1)
    print('结论: ' + ('出厂静态检查通过' if dev else '严格模式通过' if strict else '检查通过'))


def validate_offline_page(page):
    """核对离线单页：零外联、零令牌、CSP、零内部淘汰词，且双态数据齐全。"""
    decoder = json.JSONDecoder()
    runtime = decoder.raw_decode(page.split('const DESK_RUNTIME = ', 1)[1])[0]
    content = decoder.raw_decode(page.split('const DESK_DATA = ', 1)[1])[0]
    if not isinstance(content, dict):
        return False, '离线页 DESK_DATA 不是 JSON 对象'
    old = '干活 照镜 完整事脉 今昔对答 成功配方 想法坟场 群聊剧场 镜中来信 开新坑 查旧账 落盘 收口 闭环 snapshot msg_id'.split() + ['蓝 2']
    # 不把用户原话误判为界面文案。
    ui = re.sub(r'^const DESK_DATA = .*$', '', page, flags=re.M)
    terms = [word for word in old if word in ui]
    external = re.search(r'''(?:src|href)\s*=\s*['"]https?://|url\(\s*['"]?https?://|@import|fetch\(['"]https?://''', ui, re.I)
    safe = runtime == {'mode': 'static'} and 'X-WM-Token' not in page and "connect-src 'none'" in ui
    complete = ({'periods', 'chronicle', 'memory', 'perspectives', 'letters'} <= content.keys()
                and isinstance(content.get('letters'), list))
    ok = safe and complete and not terms and not external
    detail = ('零外联、零令牌、零淘汰词，双态数据齐全' if ok
              else f'安全:{safe} 数据齐全:{complete} 外联:{bool(external)} 淘汰词:{terms}')
    return ok, detail


def run_web_check(desk_file):
    """浏览器全页加载检查；未生成离线页直接失败，playwright 缺失则警告跳过。"""
    if not desk_file.is_file():
        check('浏览器全页加载', False, '缺少 desk.html，请先运行 python scripts/render.py all。')
        return
    try:
        from playwright.sync_api import sync_playwright
        errs = []
        with sync_playwright() as pw:
            b = pw.chromium.launch()
            pg = b.new_page()
            pg.on('pageerror', lambda e: errs.append(str(e)[:80]))
            pg.on('console', lambda m: errs.append(m.text[:80]) if m.type == 'error' else None)
            pg.goto(desk_file.as_uri())
            if not pg.locator('#ranges button').count():
                errs.append('行动页未初始化')
            pg.locator('#mirrorTab').click()
            if pg.locator('#mirror [role=tab]').count() != 6:
                errs.append('缺少复盘标签')
            b.close()
        detail = '1 页双态零JS错误'
        check('浏览器全页加载', not errs, detail if not errs else str(errs[:2]))
    except ImportError:
        check('浏览器全页加载', None, 'playwright 未装，跳过')


def run_letter_scope():
    """年度长信快车道：不依赖画像与报告，独立验真数据、隐私清单、语料、来信与离线页。"""
    home = Path(DATA).parent
    # 1. 数据目录与隐私脱敏规则：文件损坏直接判失败，绝不跳过。
    ok_dir = os.path.isdir(DATA)
    check('数据目录', ok_dir, '数据目录就位' if ok_dir else '未找到数据目录：' + DATA)
    policy = None
    try:
        words = privacy.load_redact_list(DATA)
        policy = privacy.Privacy(DATA)
        check('隐私脱敏规则', True, '脱敏词 %d 条，来源排除清单合法' % len(words))
    except (OSError, ValueError, RecursionError) as exc:
        check('隐私脱敏规则', False, str(exc) or '隐私脱敏规则文件损坏')
    # 2. 可见语料必须非空。
    if policy is None:
        check('可见语料非空', False, '隐私规则无法读取，未能核对语料')
    else:
        try:
            sources = memory.Sources(home, policy)
            check('可见语料非空', bool(sources.visible),
                  '可见原话 %d 条' % len(sources.visible) if sources.visible
                  else '没有可见原话，请先导入语料。')
        except (OSError, ValueError, RecursionError) as exc:
            check('可见语料非空', False, str(exc) or '语料无法读取')
    # 3. 逐封核验未移出的来信：没有可核验来信、任一来信不通过都算失败。
    try:
        verified = memory.verify_saved_letters(home)
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        check('来信严格验真', False, str(exc) or '来信账本无法读取')
    else:
        failed = [row for row in verified if not row['ok']]
        if not verified:
            check('来信严格验真', False, '没有可核验的来信，请先收藏一封年度长信。')
        elif failed:
            detail = '；'.join(
                '%s：%s' % (row.get('letter_id') or '来信', '，'.join(row.get('errors') or ['核验失败']))
                for row in failed)
            check('来信严格验真', False, '%d 封来信中有 %d 封未通过：%s' % (len(verified), len(failed), detail))
        else:
            annual = sum(1 for row in verified if row.get('kind') == 'annual')
            stage = len(verified) - annual
            quotes = sum(row.get('quote_count') or 0 for row in verified)
            check('来信严格验真', True, '已核验 %d 封来信（年度长信 %d 封，阶段来信 %d 封），共 %d 处引文'
                  % (len(verified), annual, stage, quotes))
            if annual == 0:
                check('年度长信', False if args.require_annual else None,
                      '当前信箱只有阶段来信，没有年度长信；年度长信请用 wm.py letter save --kind annual 收藏'
                      + ('（已开启 --require-annual）。' if args.require_annual else '。'))
    # 4. 离线单页已存在时复用同一套离线页检查；--web 时再跑浏览器。
    desk_file = Path(PROD) / 'html/desk.html'
    if desk_file.is_file():
        try:
            page_text = desk_file.read_text(encoding='utf-8')
            ok, detail = validate_offline_page(page_text)
            if ok:
                content = json.JSONDecoder().raw_decode(page_text.split('const DESK_DATA = ', 1)[1])[0]
                embedded = content.get('letters') if isinstance(content, dict) else None
                embedded_visible = [item for item in embedded
                                    if isinstance(item, dict) and not item.get('archived')] \
                    if isinstance(embedded, list) else []
                visible = memory.count_visible_letters(home)
                if not isinstance(embedded, list) or len(embedded_visible) != visible:
                    ok = False
                    detail = (f'离线页内嵌可见来信 {len(embedded_visible)} 封，当前信箱未移出可见来信 {visible} 封，'
                              '对不上；请重新运行 python scripts/render.py all 更新离线页')
                else:
                    view_policy = policy
                    if view_policy is None:
                        try:
                            view_policy = privacy.Privacy(DATA)
                        except (OSError, ValueError, RecursionError):
                            view_policy = None

                    def clean_text(value):
                        text = str(value or '')
                        return view_policy.clean(text) if view_policy is not None else text

                    def letter_tuple(item):
                        if not isinstance(item, dict):
                            return None
                        return (clean_text(item.get('title')), clean_text(item.get('date')),
                                clean_text(item.get('body')))

                    expected = Counter(letter_tuple(item) for item in memory.list_letters(home, include_archived=False))
                    actual = Counter(letter_tuple(item) for item in embedded_visible)
                    if expected != actual:
                        ok = False
                        detail = ('离线页内嵌来信与当前信箱未移出信件的内容或日期不一致'
                                  '（已逐封核对脱敏后的标题、日期、正文）；请重新运行 python scripts/render.py all 更新离线页')
                    else:
                        detail = f'{detail}；离线页可见来信 {len(embedded_visible)} 封与信箱一致'
            check('行动复盘离线页', ok, detail)
        except (OSError, ValueError, TypeError, IndexError, KeyError, AttributeError) as exc:
            check('行动复盘离线页', False, str(exc) or '离线页格式有误')
    else:
        check('行动复盘离线页', None, '还没有 products/html/desk.html，跳过')
    if args.web:
        run_web_check(desk_file)
    else:
        check('浏览器全页加载', None, '跳过（--web 开启）')


# 年度长信快车道只验来信相关项；--mode dev 仍按原规则做全量出厂静态检查。
if not dev and args.scope == 'letter':
    run_letter_scope()
    finish()
    sys.exit(0)


BS = chr(92)

# ===== 1. 旧命名残留 =====
OLD_NAMES = ['产出样例', '承诺追踪器', '画像与协作', '年度之书', '项目基因库', '决策档案',
             '能力光谱', '文娟记忆包', '时间胶囊', '提问模式', '每日传记', '跨agent人格']
hits = []
scan_files = []
patterns = ['scripts/*.py', 'references/*.md', 'assets/desk/*', '*.md']
if os.path.isdir('assets/templates'):
    patterns.append('assets/templates/*')
if not dev:
    patterns.append(os.path.join(PROD, 'html/*.html'))


def template_text(path):
    text = Path(path).read_text(encoding='utf-8', errors='replace')
    if Path(path).name == 'desk.html':
        return re.sub(r'^const DESK_DATA = .*$', '', text, flags=re.M)
    return text

for pat in patterns:
    scan_files += [f for f in glob.glob(pat) if os.path.isfile(f)]
for f in scan_files:
    if 'A1_' in f or '手调版' in f or f.replace(BS, '/').endswith('scripts/self_check.py'):
        continue
    try:
        t = template_text(f)
    except OSError:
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
        t = template_text(f)
    except OSError:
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
    'scripts/_desk.py', 'scripts/_server.py', 'scripts/_memory.py', 'scripts/_chronicle.py',
] if not os.path.exists(f)]
check('关键文件存在', not missing_core, '核心文件齐全' if not missing_core else '缺: ' + ', '.join(missing_core))

# ===== 3. 双态单页与离线隐私 =====
import render

missing_tpl = [name for name in render.MODULES if not (render.ASSETS / name).is_file()]
check('行动复盘六模块', not missing_tpl, '缺: ' + ', '.join(missing_tpl) if missing_tpl else '六个文件齐全')
desk_file = Path(PROD) / 'html/desk.html'
if not missing_tpl and (dev or desk_file.is_file()):
    try:
        # 开发检查只组装空白样本，不读取用户的工作目录。
        page = (render.build_desk_page(Path(BASE) / 'assets/desk/empty/data')[1] if dev
                else desk_file.read_text(encoding='utf-8'))
        ok, detail = validate_offline_page(page)
        check('行动复盘离线页', ok, detail)
    except (OSError, ValueError, TypeError, IndexError, KeyError) as exc:
        check('行动复盘离线页', False, str(exc))
elif not dev:
    check('行动复盘离线页', False if strict else None, '请先运行 python scripts/render.py all。')

# ===== 5. skill 包结构与出厂零真实数据 =====
sk_struct = []
required_refs = [
    'SKILL.md',
    'references/DESIGN.md',
    'references/PRODUCT_GUIDE.md',
    'references/data-locations.md',
    'references/privacy-rules.md',
    'references/ingest-protocol.md',
    'references/distill-report-protocol.md',
    'references/review-session-protocol.md',
    'references/writeback-protocol.md',
    'references/web-memory-import.md',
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
                         'freeze_list.jsonl', 'bets.jsonl', 'desk_overrides.json', memory.MEMORY, memory.LETTERS, memory.REPORT]
        r = subprocess.run(['git', 'ls-files', '--', *private_files], cwd=DATA, **RUN)
        if r.returncode != 0:
            check(label, None, '非 Git 仓库或查询失败，跳过：' + r.stderr.strip())
        else:
            tracked = r.stdout.splitlines()
            check(label, not tracked, '写回文件被 git 跟踪：' + '、'.join(tracked) if tracked else '未被跟踪')
    except OSError as exc:
        check(label, None, 'git 不可用，跳过：' + str(exc))

home = Path(DATA).parent
if (home / 'data/layers/public.md').exists():
    try:
        public_text = memory.read_public_text(home)
        # 公开入口只检查通用格式。完整自检另按私人清单检查，绝不输出命中内容。
        check('公开名片隔离检查', not memory.public_leaks(public_text), '核对手机号、邮箱、证件号码和本机路径')
        hits = privacy.scan_privacy(public_text, privacy.load_redact_list(DATA))
        check('public.md 隐私检查', not hits, '发现 %d 处敏感信息' % len(hits))
    except (OSError, ValueError) as exc:
        check('public.md 隐私检查', False, str(exc))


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

# ===== 11. 新版按证据索引核对分篇，旧档案仍检查原文件 =====
v2 = (home / 'data' / memory.REPORT).exists()
if v2:
    try:
        report = memory.load_report_evidence(home)
        sections = report['sections']
        if not sections:
            raise ValueError('缺少分篇正文。')
        names = set(sections) if isinstance(sections, dict) else set()
        for part in sections.values() if isinstance(sections, dict) else sections:
            if isinstance(part, dict):
                names.update(part[k] for k in ('id', 'section', 'name', 'title', 'key') if isinstance(part.get(k), str))
                part = next((part[k] for k in ('body', 'text', 'content', 'markdown', 'path', 'file') if part.get(k)), '')
            text = memory._text(part, '分篇正文')
            if '\n' not in text and text.endswith('.md'):
                root = (home / 'data').resolve()
                source = (root / text.removeprefix('data/')).resolve()
                if not source.is_relative_to(root) or not source.is_file() or not source.read_text(encoding='utf-8-sig').strip():
                    raise ValueError('分篇正文文件缺失或为空。')
        if names and any(c['section'] not in names for c in report['claims']):
            raise ValueError('报告判断找不到对应分篇。')
        check('新版报告分篇正文', True, '分篇正文齐全')
    except (ValueError, OSError, RecursionError) as exc:
        check('新版报告分篇正文', False, str(exc))

has_profile = os.path.exists(os.path.join(DATA, 'profile', 'portrait.md')) or has_corpus
for need in () if v2 else ('portrait.md', 'habits.md'):
    p = os.path.join(DATA, 'profile', need)
    if os.path.exists(p):
        check('画像就位(%s)' % need, True)
    elif not has_corpus:
        check('画像就位(%s)' % need, None, '还没提取语料，跳过')
    else:
        check('画像就位(%s)' % need, False, '数据在但 %s 缺失——按 ingest-protocol.md 整理' % need)

SIX_PAGE_MD = ['lines.md', 'noticed.md', 'ai-eyes.md', 'timeline.md']
if not v2 and has_profile:
    missing_sp = [f for f in SIX_PAGE_MD if not os.path.exists(os.path.join(DATA, 'profile', f))]
    check('六页报告源就位', not missing_sp,
          '六页源齐全' if not missing_sp else '缺: ' + ', '.join(missing_sp))
elif not v2:
    check('六页报告源就位', None, '还没数据，跳过')

for label, fname in () if v2 else (('证据底稿就位', 'evidence_brief.md'), ('首页短笺就位', 'note.md'), ('沉浸页剧本就位', 'eyes_script.json')):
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
    chs = [{'name': match[1].strip()} for title in stages
           if (match := re.match(r'(.+?)[（(]\d{4}-\d{2}(?:\s*[~～至-]\s*\d{4}-\d{2})?[）)]\s*$', title))]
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

def validate_overrides(data):
    import _chronicle as chronicle
    import _antiloop as actions
    import _desk as desk
    rules = chronicle.load_overrides(data)
    tables = dict(exclude_result='excluded_results', edit_summary='summary_edits', split_node='split_nodes',
                  merge_story='merged_stories', recipe_feedback='recipe_feedback', shelved_drop='shelved_actions',
                  shelved_promote='shelved_actions')
    report_tables = dict(tool_edit='tool_edits', line_status='line_statuses', milestone_add='added_milestones',
                         insight_reply='insight_replies')
    tables.update(report_tables)
    require, text = memory._require, memory._text
    require(set(rules) == set(tables.values()) | {'ops'}, '纠错记录有未知字段。')

    def check_change(action, item):
        fields = {'tool_edit': 'nickname summary', 'line_status': 'status date',
                  'milestone_add': 'line date kind title', 'insight_reply': 'title action note'}[action]
        memory._fields(item, fields, '报告纠错')
        for name in fields.split():
            if name != 'note':
                text(item[name], name)
        if 'date' in item:
            require(common.valid_date(item['date']) and item['date'] <= desk._day().isoformat(), '纠错日期有误。')
        if action == 'tool_edit':
            require(len(item['nickname']) <= 12, '工具称呼超过 12 字。')
        elif action == 'line_status':
            require(item['status'] in ('进行中', '已完成', '已搁置'), '主线状态不对。')
        elif action == 'milestone_add':
            require(item['kind'] in ('done', 'progress'), '补记类型不对。')
        else:
            require(item['action'] in ('confirm', 'dismiss', 'note') and isinstance(item['note'], str)
                    and (item['action'] != 'note' or item['note'].strip()), '观点回应不对。')

    for action, table in report_tables.items():
        for key, value in rules[table].items():
            text(key, '纠错对象')
            check_change(action, value)
    ops = {}
    for op in rules['ops']:
        memory._fields(op, 'op_id action at result signature', '纠错操作',
                       'table key previous value undone_by original saved_rule')
        key, action = text(op['op_id'], '操作编号'), text(op['action'], '操作名称')
        if 'saved_rule' in op:
            require(action in ('tool_edit', 'insight_reply') and type(op['saved_rule']) is bool, '记住规则选项不对。')
        if 'original' in op:
            original = op['original']
            require(action == 'insight_reply' and isinstance(original, dict)
                    and set(original) <= {'status', 'reply', 'user_reply'}
                    and all(isinstance(v, str) for v in original.values())
                    and original.get('status', 'active') in ('active', 'confirmed', 'dismissed', 'archived'),
                    '原观点状态或回应不对。')
        if action in report_tables:
            check_change(action, op.get('value'))
            if op.get('previous') is not None:
                check_change(action, op['previous'])
        memory._stamp(op['at'])
        memory._check_ops({key: op['signature']})
        result = op['result']
        require(key not in ops and isinstance(result, dict) and result.get('op_id') == key and result.get('action') == action,
                '纠错操作重复或结果不匹配。')
        if action == 'undo':
            target = text(result.get('target_op_id'), '撤销目标')
            require(target in ops and ops[target].get('undone_by') == key, '撤销操作找不到对应记录。')
        else:
            require(action in tables and op.get('table') == tables[action] and 'previous' in op and 'value' in op,
                    '纠错操作与记录不匹配。')
            text(op.get('key'), '纠错对象')
        ops[key] = op
    for op in ops.values():
        if 'undone_by' in op:
            undo = ops.get(text(op['undone_by'], '撤销编号'), {})
            require(undo.get('result', {}).get('target_op_id') == op['op_id'], '撤销编号没有对应的操作。')
    index = memory.Sources(data.parent, legacy=True)
    rows = chronicle._sources(data, index.policy)
    catalog, links = desk.theme_inputs(data, index.aliases)
    origins = chronicle.origins(rows, desk._assign(rows, catalog, links), index.policy)
    stories = {chronicle.story_key(key) for key, _ in origins.values()}
    # 先算出未纠正的报告事项，再检查拆分、合并和移出操作引用的原编号。
    report = render.Report(data, index.policy, rows, desk._day())
    stories.update(chronicle.story_key('topic:' + re.sub(r'\s+', '', line['name'].casefold()))
                   for line in report.lines if line['name'])
    for mid, split in rules['split_nodes'].items():
        index.check(mid)
        memory._fields(split, 'story_id target_story_id', '拆分记录')
        stories.add(text(split['target_story_id'], '新事项编号'))
    for split in rules['split_nodes'].values():
        require(split['story_id'] in stories, '拆分记录找不到原事项。')
    for key, target in rules['merged_stories'].items():
        require(key in stories and text(target, '目标事项') in stories, '合并记录找不到事项。')
        chronicle._root(rules['merged_stories'], key)
    for key, edit in rules['summary_edits'].items():
        require(key in stories and isinstance(edit, dict) and edit and set(edit) <= {'summary', 'title'}, '找不到事项或总结格式有误。')
        for value in edit.values():
            text(value, '事项标题或总结')
    for key, item in rules['excluded_results'].items():
        memory._fields(item, 'msg_id item_id reason', '排除记录')
        require(all(isinstance(s, str) for s in item.values()) and key and key == (item['msg_id'] or item['item_id']),
                '请检查排除记录里的编号和理由。')
        if item['msg_id']:
            index.check(item['msg_id'])
        else:
            require(key in stories, '排除记录找不到事项。')
    recipes = {'recipe-' + desk._key(stage) for stage in ('转折', '推进', '完成')}
    recipes.update(r['recipe_id'] for r in chronicle._report_recipes(report, rules, []))
    for key, item in rules['recipe_feedback'].items():
        memory._fields(item, 'status note', '做法反馈')
        require(key in recipes and
                item['status'] in ('confirmed', 'dismissed') and isinstance(item['note'], str), '做法编号或反馈有误。')
    ideas = {'idea-' + desk._key(sid) for sid in stories}
    ideas.update('idea-' + desk._key(chronicle.story_key(stage + ':' + title))
                 for title, _, _, _, stage in chronicle._other_ideas(report, desk._day()))
    for key, item in rules['shelved_actions'].items():
        memory._fields(item, 'status', '搁置想法', 'bet_id')
        require(key in ideas and item['status'] in ('dismissed', 'promoted'), '搁置想法编号或状态有误。')
        if item['status'] == 'promoted':
            require(any(r['id'] == item.get('bet_id') and r.get('idea_id') == key
                        for r in actions.read_records(data, actions.BETS)), '搁置想法找不到对应的验真卡。')


def check_private_file(name):
    data = home / 'data'
    if name == 'desk_overrides.json':
        validate_overrides(data)
    elif name == memory.REPORT:
        import check_quotes
        errors = check_quotes.verify_report_evidence(home)
        if errors:
            raise ValueError('；'.join(errors))
    else:
        records = memory._read_letters(home) if name == memory.LETTERS else memory._read_memory(home, memory._policy(data))['cards']
        index = memory.Sources(home)
        if name == memory.LETTERS:
            for record in records:
                for anchor in record['anchors']:
                    index.check_anchor(anchor)
        for loc, mid in memory.iter_references(records):
            reason = index.error(mid)
            if reason:
                raise ValueError(f'{loc} msg_id={mid}：{reason}。')


for name in ('desk_overrides.json', memory.MEMORY, memory.LETTERS, memory.REPORT):
    if (Path(DATA) / name).exists():
        try:
            check_private_file(name)
            check(name, True, '格式和引用有效')
        except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
            check(name, False, str(exc))

# 全量检查里若已有私人信箱，再按来信规则复核每封未移出的来信。
if (Path(DATA) / memory.LETTERS).exists():
    try:
        verified = memory.verify_saved_letters(home)
        failed = [row for row in verified if not row['ok']]
        if failed:
            detail = '；'.join(
                '%s：%s' % (row.get('letter_id') or '来信', '，'.join(row.get('errors') or ['核验失败']))
                for row in failed)
            check('来信严格验真', False, detail)
        else:
            check('来信严格验真', True, '已核验 %d 封未移出来信' % len(verified))
    except (OSError, ValueError, TypeError, KeyError, RecursionError) as exc:
        check('来信严格验真', False, str(exc))

# ===== 17. 浏览器全页加载（--web）=====
if args.web:
    run_web_check(desk_file)
else:
    check('浏览器全页加载', None, '跳过（--web 开启）')

# ===== 汇总 =====
finish()
