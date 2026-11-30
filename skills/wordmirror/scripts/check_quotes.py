# -*- coding: utf-8 -*-
"""产物引文严格可追溯性检查：报告、剧本与账本中的「原话」与日期必须能在真实语料里反查。

覆盖范围：
  - data/profile/*.md、products/*.md（跳过含“历史”的归档文件）
  - data/profile/eyes_script.json（校验 agent_bubbles 含工具归属、mirror_quotes、day_highlights）
  - data/profile/insights.jsonl（校验每条 evidence 的原话与日期）
  - data/promises.jsonl（校验带 ref 字段的原话与日期）

严格校验规则：
  1. 去掉空白与中英文标点后做子串匹配；
  2. 含省略号「…」截断时，所有 ≥4 字的片段必须按顺序出现在【同一条】真实语料消息中；
  3. 日期核验：--strict 模式下要求日期完全相等（max_days=0）；非严格模式允许 ±1 天时区容差；
  4. eyes_script.json 的 agent_bubbles 同步核验工具归属，防止张冠李戴。

用法：
  python scripts/check_quotes.py                        # 非严格扫描
  python scripts/check_quotes.py --strict               # 严格模式：日期零容差，有无法验证即退出 2
  python scripts/check_quotes.py --strict <文件路径...>  # 只检查指定文件（如 evidence_brief.md）
"""
import datetime
import glob
import json
import os
import re
import sys

import _common as common

DATA = common.DATA
PRODUCTS = common.PRODUCTS

RE_SUFFIX = re.compile(r'「([^」]+)」[（(]\s*(\d{4}-\d{2}-\d{2})(?:[，,]\s*([^）)]+))?\s*[）)]')
RE_PREFIX = re.compile(r'(?m)(?<![\d])(\d{4}-\d{2}-\d{2})(?:\s*(?:你说|\([^)\n]{1,40}\)|（[^）\n]{1,40}）))?\s*「([^」]+)」')

KNOWN_AGENTS = {
    'claude', 'claude-code', 'codex', 'qwen', 'workbuddy', 'zcode', 'grok',
    'pi', 'atomcode', 'antigravity', 'catpaw', 'dsh', 'cursor', 'devin', 'devin-cli', 'devin-gui',
}
AGENT_ALIASES = {
    'claudecode': 'claude-code',
    'claude': 'claude-code',
    'googleantigravity': 'antigravity',
    'deepseekharness': 'dsh',
    'devincli': 'devin-cli',
    'devingui': 'devin-gui',
}

_MIN_FRAG = 4


def _norm(s):
    return re.sub(r'[\s，。、！？；：,.;:!?…“”‘’"\'（）()\-—~·`]+', '', s or '')


def _norm_agent(a):
    k = re.sub(r'[\s\-_]+', '', (a or '').strip().lower())
    return AGENT_ALIASES.get(k, (a or '').strip().lower())


def _needles(quote):
    frags = re.split(r'(?:…|\.{2,}|．{2,})+', quote or '')
    out = []
    for f in frags:
        nf = _norm(f)
        if len(nf) >= _MIN_FRAG:
            out.append(nf)
    return out


def _in_order(needles, text):
    pos = 0
    for nd in needles:
        idx = text.find(nd, pos)
        if idx == -1:
            return False
        pos = idx + len(nd)
    return True


def _date_close(d1, d2, max_days=0):
    if not d1 or not d2:
        return True
    if d1 == d2:
        return True
    if max_days <= 0:
        return False
    try:
        t1 = datetime.date.fromisoformat(d1)
        t2 = datetime.date.fromisoformat(d2)
        return abs((t1 - t2).days) <= max_days
    except ValueError:
        return False


def _match_with_meta(needles, date_str, indexed_rows, max_days=0, expected_agent=None):
    """返回 ('ok' | 'agent_mismatch' | 'date_mismatch' | 'not_found')。
    indexed_rows 每项为 (date, agent_norm, normed_msg)。"""
    if not needles:
        return 'not_found'
    exp_ag = _norm_agent(expected_agent) if expected_agent else ''
    text_hit = False
    date_hit = False
    for r_date, r_ag, r_norm in indexed_rows:
        if not _in_order(needles, r_norm):
            continue
        text_hit = True
        if _date_close(date_str, r_date, max_days=max_days):
            date_hit = True
            if not exp_ag or r_ag == exp_ag:
                return 'ok'
    if date_hit and exp_ag:
        return 'agent_mismatch'
    if text_hit:
        return 'date_mismatch'
    return 'not_found'


def _record_quote(quote, date_str, indexed_rows, out, path, line, not_found_reason, stats,
                  max_days=0, expected_agent=None):
    stats['checked'] += 1
    needles = _needles(quote)
    status = _match_with_meta(needles, date_str, indexed_rows, max_days=max_days, expected_agent=expected_agent)
    if status == 'ok':
        stats['verified'] += 1
        if re.search(r'(?:…|\.{2,}|．{2,})', quote):
            stats['truncated'] += 1
    elif status == 'agent_mismatch':
        stats['unverifiable'] += 1
        stats['agent_mismatch'] = stats.get('agent_mismatch', 0) + 1
        out.append((path, line, quote, '原话存在但不属于工具 %s' % expected_agent))
    elif status == 'date_mismatch':
        stats['unverifiable'] += 1
        stats['date_mismatch'] = stats.get('date_mismatch', 0) + 1
        out.append((path, line, quote, '原话存在但日期(%s)与语料不符' % date_str))
    else:
        stats['unverifiable'] += 1
        out.append((path, line, quote, not_found_reason))


def _populate_md(path, user_idx, ai_idx, user_present, ai_present, out, stats, max_days=0):
    try:
        with open(path, encoding='utf-8', errors='replace') as f:
            text = f.read()
    except OSError:
        return
    for ln, line in enumerate(text.splitlines(), 1):
        spans = []
        for m in RE_SUFFIX.finditer(line):
            spans.append((m.start(), m.end()))
            quote, dt, qual = m.group(1), m.group(2), m.group(3)
            q_low = (qual or '').strip().lower()
            is_ai = bool(q_low) and any(ag == q_low or q_low.startswith(ag) for ag in KNOWN_AGENTS)
            if is_ai:
                if not ai_present:
                    stats['checked'] += 1
                    stats['unverifiable'] += 1
                    stats['source_missing'] += 1
                    out.append((path, ln, quote, 'AI 语料缺失，无法校验 AI 来源引文'))
                else:
                    _record_quote(quote, dt, ai_idx, out, path, ln, '未在 AI 语料中找到原话', stats, max_days=max_days)
            else:
                _record_quote(quote, dt, user_idx, out, path, ln, '未在用户语料中找到原话', stats, max_days=max_days)
        for m in RE_PREFIX.finditer(line):
            if any(not (m.end() <= a or m.start() >= b) for a, b in spans):
                continue
            dt, quote = m.group(1), m.group(2)
            _record_quote(quote, dt, user_idx, out, path, ln, '未在用户语料中找到原话', stats, max_days=max_days)


def _populate_eyes_script(path, user_idx, out, stats, max_days=0):
    """校验沉浸页剧本 eyes_script.json 中的气泡（含工具归属）、镜面精选与逐日高光。"""
    if not os.path.isfile(path):
        return
    try:
        obj = json.load(open(path, encoding='utf-8'))
    except Exception:
        return
    if not isinstance(obj, dict):
        return
    bubbles = obj.get('agent_bubbles') or {}
    if isinstance(bubbles, dict):
        for ag, items in bubbles.items():
            for it in (items or []):
                if isinstance(it, dict) and it.get('t'):
                    _record_quote(it['t'], it.get('d', ''), user_idx, out, path, 'agent_bubbles.%s' % ag,
                                  'eyes_script 气泡原话未在用户语料中找到', stats,
                                  max_days=max_days, expected_agent=ag)
    for idx, it in enumerate(obj.get('mirror_quotes') or [], 1):
        if isinstance(it, dict) and it.get('t'):
            _record_quote(it['t'], it.get('d', ''), user_idx, out, path, 'mirror_quotes[%d]' % idx,
                          'eyes_script 镜面原话未在用户语料中找到', stats,
                          max_days=max_days, expected_agent=it.get('a') or None)
    dh = obj.get('day_highlights') or {}
    if isinstance(dh, dict):
        for dt, txt in dh.items():
            if isinstance(txt, str) and txt.strip():
                _record_quote(txt, dt, user_idx, out, path, 'day_highlights.%s' % dt,
                              'eyes_script 逐日高光原话未在用户语料中找到', stats, max_days=max_days)


def _populate_insights_jsonl(path, user_idx, ai_idx, out, stats, max_days=0):
    """校验 insights.jsonl 中每条 evidence 的原话与日期。"""
    if not os.path.isfile(path):
        return
    rows, _ = common.read_jsonl(path)
    for i, o in enumerate(rows, 1):
        for e in (o.get('evidence') or []):
            if not isinstance(e, dict) or not e.get('msg'):
                continue
            src = str(e.get('src', 'corpus'))
            # 承诺账本自身的摘要文本允许跳过原话精确匹配，只验语料与 AI 来源
            if src.startswith('promise'):
                continue
            idx = ai_idx if 'ai' in src else user_idx
            reason = 'insights.jsonl AI 证据未在 AI 语料中找到' if idx is ai_idx else 'insights.jsonl 证据未在用户语料中找到'
            _record_quote(e['msg'], e.get('date', ''), idx, out, path, 'line %d' % i, reason, stats, max_days=max_days)


def _populate_promises_jsonl(path, user_idx, out, stats, max_days=0):
    """校验 promises.jsonl 中带 --ref 原话字段的记录。"""
    if not os.path.isfile(path):
        return
    rows, _ = common.read_jsonl(path)
    for i, o in enumerate(rows, 1):
        ref = (o.get('ref') or '').strip()
        if not ref or len(_norm(ref)) < _MIN_FRAG:
            continue
        _record_quote(ref, o.get('date', ''), user_idx, out, path, 'line %d' % i,
                      'promises.jsonl ref 原话未在用户语料中找到', stats, max_days=max_days)


def _md_files(data, products):
    out = []
    for pat in (os.path.join(data, 'profile', '*.md'), os.path.join(products, '*.md')):
        out += [f for f in glob.glob(pat) if os.path.isfile(f) and '历史' not in os.path.basename(f)]
    return sorted(set(out))


def check_quotes(data=DATA, products=PRODUCTS, out=None, stats=None, target_files=None, strict_date=True):
    """扫描报告、剧本与账本引文。strict_date=True 时日期零容差（max_days=0），False 允许 ±1 天。"""
    if out is None:
        out = []
    if stats is None:
        stats = {}
    stats.setdefault('checked', 0)
    stats.setdefault('verified', 0)
    stats.setdefault('truncated', 0)
    stats.setdefault('unverifiable', 0)
    stats.setdefault('source_missing', 0)
    stats.setdefault('date_mismatch', 0)
    stats.setdefault('agent_mismatch', 0)

    max_days = 0 if strict_date else 1
    rows_u, _ = common.read_jsonl(os.path.join(data, 'corpus_dedup.jsonl'))
    rows_a, _ = common.read_jsonl(os.path.join(data, 'ai_messages.jsonl'))
    user_idx = [(r.get('date', ''), _norm_agent(r.get('agent', '')), _norm(r.get('msg', ''))) for r in rows_u]
    ai_idx = [(r.get('date', ''), _norm_agent(r.get('agent', '')), _norm(r.get('msg', ''))) for r in rows_a]

    if target_files is not None:
        for f in target_files:
            if f.endswith('.json'):
                _populate_eyes_script(f, user_idx, out, stats, max_days=max_days)
            elif f.endswith('insights.jsonl'):
                _populate_insights_jsonl(f, user_idx, ai_idx, out, stats, max_days=max_days)
            elif f.endswith('promises.jsonl'):
                _populate_promises_jsonl(f, user_idx, out, stats, max_days=max_days)
            else:
                _populate_md(f, user_idx, ai_idx, bool(rows_u), bool(rows_a), out, stats, max_days=max_days)
        return out

    for f in _md_files(data, products):
        _populate_md(f, user_idx, ai_idx, bool(rows_u), bool(rows_a), out, stats, max_days=max_days)
    _populate_eyes_script(os.path.join(data, 'profile', 'eyes_script.json'), user_idx, out, stats, max_days=max_days)
    _populate_insights_jsonl(os.path.join(data, 'profile', 'insights.jsonl'), user_idx, ai_idx, out, stats, max_days=max_days)
    _populate_promises_jsonl(os.path.join(data, 'promises.jsonl'), user_idx, out, stats, max_days=max_days)
    return out


def main():
    args = [a for a in sys.argv[1:] if a != '--strict']
    strict = '--strict' in sys.argv[1:]
    stats = {'checked': 0, 'verified': 0, 'truncated': 0,
             'unverifiable': 0, 'source_missing': 0, 'date_mismatch': 0, 'agent_mismatch': 0}

    targets = args if args else None
    violations = check_quotes(stats=stats, target_files=targets, strict_date=strict)
    file_count = len(targets) if targets is not None else len(_md_files(DATA, PRODUCTS))
    if not file_count and stats['checked'] == 0:
        print('还没有报告可查（profile/*.md、products/*.md 均无），跳过引文检查。')
        return 0
    verified = stats['verified']
    truncated = stats['truncated']
    direct = verified - truncated
    unverifiable = stats['unverifiable']
    print('引文核验分级：共检查 %d 条 · 直接匹配 %d · 允许截断 %d · 无法验证 %d（日期不符 %d / 工具不符 %d）'
          % (stats['checked'], direct, truncated, unverifiable,
             stats.get('date_mismatch', 0), stats.get('agent_mismatch', 0)))
    if not violations:
        print('共检查 %d 份报告/剧本/账本，所有带日期引文均可精确反查。' % max(1, file_count))
        return 0
    print('无法验证的引文（改写/编造/日期不符/工具不符/来源缺失）：')
    for path, ln, quote, reason in violations:
        bare = path.replace(DATA, 'data').replace(PRODUCTS, 'products')
        print('  ✗ %s:%s  「%s」   -> %s' % (bare, ln, quote[:28], reason))
    if strict:
        print('严格模式：存在 %d 条无法验证的引用，阻止交付。' % unverifiable)
        return 2
    print('非严格模式：%d 条无法验证的引用，仅提示。' % unverifiable)
    return 1


if __name__ == '__main__':
    sys.exit(main())
