# -*- coding: utf-8 -*-
"""核验报告、剧本和账本引文。--strict 要求日期完全一致且至少有一条可查引文。"""
import datetime
import json
import os
import re
import sys
from pathlib import Path

import _common as common
from _registry import known_agents, norm_agent

DATA, PRODUCTS = common.DATA, common.PRODUCTS
ELLIPSIS = re.compile(r'(?:…|\.{2,}|．{2,})+')
REVERSAL = re.compile('不|没|别|未|非|停止|放弃|取消|拒绝|砍掉|撤回|停掉')
DATE = r'\d{4}-\d{2}-\d{2}'
TAG = r'\[([ua]_[\w-]+)\]'
PREFIX = re.compile(rf'(?<!\d)({DATE})\s*(?:你说|[（(]([^）)]*)[）)])?\s*(?:{TAG})?\s*$')
SUFFIX = re.compile(rf'\s*(?:{TAG}\s*)?(?:[（(]\s*({DATE})?\s*(?:[，,]\s*([^）)]*))?[）)])?\s*(?:{TAG})?')


def _norm(s):
    return re.sub(r'[\s，。、！？；：,.;:!?…“”‘’"\'（）()\-—~·`]+', '', s or '')


def _date_close(d1, d2, max_days=0):
    if not common.valid_date(d1) or not common.valid_date(d2):
        return False
    return abs((datetime.date.fromisoformat(d1) - datetime.date.fromisoformat(d2)).days) <= max_days


def _match(parts, text):
    pos = 0
    reversal = False
    for part in parts:
        start = text.find(part, pos)
        if start < 0:
            return 'not_found'
        if pos and REVERSAL.search(text, pos, start):
            reversal = True
        pos = start + len(part)
    return 'negation_omitted' if reversal else 'ok'


def _index(data, name):
    rows, _ = common.read_jsonl(Path(data) / name)
    entries, by_id = [], {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        entry = (row.get('date'), norm_agent(row.get('agent')), _norm(row.get('msg')))
        entries.append(entry)
        if row.get('msg_id'):
            by_id.setdefault(row['msg_id'], []).append(entry)
    return entries, by_id


def _verify(index, quote, date, agent, mid, tolerance):
    entries, by_id = index
    if not date:
        return 'date_missing'
    if mid is not None:
        tolerance = 0
        if not isinstance(mid, str) or mid not in by_id:
            return 'msg_id_not_found'
        entries = by_id[mid]
        if len(entries) != 1:
            return 'msg_id_ambiguous'
    if not entries:
        return 'source_missing'
    parts = list(filter(None, map(_norm, ELLIPSIS.split(quote))))
    if sum(map(len, parts)) < 2:
        return 'not_found'
    errors = set()
    for day, tool, text in entries:
        result = _match(parts, text)
        if result == 'not_found':
            continue
        if not day:
            errors.add('date_missing')
        elif not _date_close(date, day, tolerance):
            errors.add('date_mismatch')
        elif agent and tool != agent:
            errors.add('agent_mismatch')
        elif result == 'ok':
            return 'ok'
        else:
            errors.add(result)
    return next((k for k in ('negation_omitted', 'agent_mismatch', 'date_missing', 'date_mismatch') if k in errors), 'not_found')


def _markdown(lines):
    for ln, line in enumerate(lines, 1):
        end = 0
        for m in re.finditer(r'「([^」]+)」', line):
            before = line[end:m.start()]
            prefix = PREFIX.search(before)
            tag = re.search(TAG + r'\s*$', before)
            suffix = SUFFIX.match(line, m.end())
            end = suffix.end()
            first, date, qual, last = suffix.groups()
            mid = first or last or (tag and tag[1])
            if prefix:
                date = date or prefix[1]
                qual = qual or prefix[2]
            if not date and not mid and not qual and not suffix.group().strip():
                # 不把普通的书名、称呼或强调文字当成原话。
                if not re.search(r'(?:原话|你说|他说|她说)[：:]?\s*$', before):
                    continue
            fields = [s.strip().strip('[]') for s in re.split('[，,]', qual or '')]
            agent = norm_agent(fields[0])
            if len(fields) > 1:
                mid = fields[-1]
            elif agent.startswith(('u_', 'a_')):
                mid, agent = fields[0], ''
            elif agent not in known_agents() and not mid:
                agent = ''
            ai = mid.startswith('a_') if mid else bool(agent)
            yield ln, m[1], date, agent, mid, ai


def _objects(obj, loc, tool='', day='', kind=''):
    """只读取有来源的引文，不把群聊剧本的创作台词当成真实消息。"""
    if isinstance(obj, list):
        for i, item in enumerate(obj):
            yield from _objects(item, f'{loc}[{i}]', tool, day, kind)
        return
    if not isinstance(obj, dict):
        return
    mid = (obj.get('msg_id') or '') if 'msg_id' in obj else None
    src = str(obj.get('src', ''))
    agent = norm_agent(obj.get('agent') or obj.get('a') or '')
    if agent in ('cli', 'initialization') and 'ref' in obj:
        agent = ''
    if not agent and norm_agent(src) in known_agents():
        agent = norm_agent(src)
    date = obj.get('date') or obj.get('d') or day
    quote = next((obj.get(k) for k in ('ref', 'msg', 'quote', 't', 'text') if isinstance(obj.get(k), str) and obj[k]), '')
    if 'msg_id' in obj or (quote and not src.startswith('promise') and (
            obj.get('ref') or obj.get('msg') or obj.get('quote') or kind in ('agent_bubbles', 'mirror_quotes', 'day_highlights'))):
        ai = src.startswith('ai') or obj.get('role') in ('assistant', 'ai') or str(mid).startswith('a_')
        yield loc, quote, date, tool or agent, mid, ai
    for key, child in obj.items():
        path = f'{loc}.{key}'
        if key == 'agent_bubbles' and isinstance(child, dict):
            for ag, items in child.items():
                yield from _objects(items, f'{path}.{ag}', norm_agent(ag), kind=key)
        elif key == 'day_highlights' and isinstance(child, dict):
            for dt, item in child.items():
                if isinstance(item, str):
                    item = {'t': item}
                yield from _objects(item, f'{path}.{dt}', day=dt, kind=key)
        elif isinstance(child, (dict, list)):
            yield from _objects(child, path, kind=key)


def verify_report_evidence(home, *, stats=None):
    """核对所有编号和里程碑的准确日期。旧版报告仍按原规则检查。"""
    import _memory as memory
    errors = []
    try:
        report = memory.load_report_evidence(home)
        if report is None:
            return []
        for loc, mid, reason in memory.report_errors(home, report):
            if reason:
                errors.append(f'{loc} msg_id={mid}：{reason}。')
            if stats is not None:
                stats['checked'] = stats.get('checked', 0) + 1
                stats['verified'] = stats.get('verified', 0) + int(not reason)
                if reason == '里程碑日期与原话日期不符':
                    stats['date_mismatch'] = stats.get('date_mismatch', 0) + 1
    except (ValueError, OSError, RecursionError) as exc:
        errors.append('无法核验报告证据：' + str(exc))
    return errors


def _files(data, products):
    profile = Path(data) / 'profile'
    paths = [p for root in (profile, Path(products)) for p in root.glob('*.md') if '历史' not in p.name]
    paths.extend((profile / 'eyes_script.json', profile / 'insights.jsonl', Path(data) / 'promises.jsonl',
                  Path(data) / 'report_evidence.json'))
    if not common.is_inside_skill_dir(os.getcwd()):
        paths.append(Path.cwd() / '.wordmirror/promises.jsonl')
    return sorted({p for p in paths if p.is_file()})


def check_quotes(data=DATA, products=PRODUCTS, out=None, stats=None, target_files=None, strict_date=True):
    out = [] if out is None else out
    stats = {} if stats is None else stats
    for key in ('checked', 'verified', 'truncated', 'unverifiable', 'source_missing', 'date_mismatch', 'agent_mismatch'):
        stats.setdefault(key, 0)
    aliases = common.load_msg_id_aliases(Path(data).parent)
    source = Path(data) / 'corpus_dedup.jsonl'
    if not source.is_file():
        source = common.corpus_path(data)
    indexes = (_index(data, source.name), _index(data, 'ai_messages.jsonl'))
    files = _files(data, products) if target_files is None else list(map(Path, target_files))
    stats['files'] = len(files)

    def fail(loc, quote, code, detail):
        stats['unverifiable'] += 1
        stats[code] = stats.get(code, 0) + 1
        out.append((str(path), loc, quote, f'{code}: {detail}'))

    def inspect(records):
        for loc, quote, date, agent, mid, ai in records:
            stats['checked'] += 1
            resolved = common.resolve_msg_id(None, mid, aliases=aliases) if isinstance(mid, str) else mid
            if isinstance(mid, str) and len(indexes[bool(ai)][1].get(mid, ())) > 1:
                result = 'msg_id_ambiguous'
            else:
                result = _verify(indexes[bool(ai)], quote, date, agent, resolved, 0 if strict_date else 1)
            if result == 'ok':
                stats['verified'] += 1
                stats['truncated'] += int(bool(ELLIPSIS.search(quote)))
                continue
            role = 'AI' if ai else '用户'
            reason = {
                'source_missing': f'{role}语料缺失', 'not_found': f'未在{role}语料中找到原话',
                'date_missing': '引文或语料缺少日期', 'date_mismatch': f'日期 {date} 与语料不符',
                'agent_mismatch': f'原话不属于工具 {agent}', 'negation_omitted': '省略了否定或反转词',
                'msg_id_not_found': f'{role}语料中没有这个消息编号', 'msg_id_ambiguous': '消息编号重复',
            }[result]
            fail(loc, quote, result, reason + (f' [{mid}]' if mid is not None else ''))

    for path in files:
        if not path.is_file():
            fail('-', '', 'file_missing', '指定文件不存在')
            continue
        if path.name == 'report_evidence.json' and path.resolve() == (Path(data) / path.name).resolve():
            for error in verify_report_evidence(Path(data).parent, stats=stats):
                fail('$', '', 'report_evidence', error)
            continue
        try:
            with path.open(encoding='utf-8-sig') as stream:
                if path.suffix == '.jsonl':
                    for ln, line in enumerate(stream, 1):
                        if line.strip():
                            try:
                                inspect(_objects(json.loads(line), f'line {ln}'))
                            except json.JSONDecodeError as exc:
                                fail(ln, line.strip(), 'invalid_json', str(exc))
                elif path.suffix == '.json':
                    inspect(_objects(json.load(stream), '$'))
                else:
                    inspect(_markdown(stream))
        except json.JSONDecodeError as exc:
            fail(exc.lineno, '', 'invalid_json', str(exc))
        except (OSError, UnicodeError) as exc:
            fail('-', '', 'read_error', str(exc))
    return out


def main():
    args = [a for a in sys.argv[1:] if a != '--strict']
    strict = '--strict' in sys.argv[1:]
    stats = {}
    violations = check_quotes(stats=stats, target_files=args or None, strict_date=strict)
    if not stats['files']:
        if strict:
            print('zero_checked: 没有可核验的报告、剧本或账本。')
            return 2
        print('还没有报告可查，跳过引文检查。')
        return 0
    print('引文核验分级：共检查 %d 条 · 直接匹配 %d · 允许截断 %d · 无法验证 %d（日期不符 %d / 工具不符 %d）'
          % (stats['checked'], stats['verified'] - stats['truncated'], stats['truncated'], stats['unverifiable'],
             stats['date_mismatch'], stats['agent_mismatch']))
    for path, ln, quote, reason in violations:
        print('  ✗ %s:%s  「%s」   -> %s' % (path, ln, quote[:80], reason))
    if strict and not stats['checked']:
        print('zero_checked: 没有核验到任何有效引文：' + '、'.join(map(str, args or _files(DATA, PRODUCTS))))
        return 2
    if violations:
        return 2 if strict else 1
    print('共检查 %d 份报告/剧本/账本，所有带日期引文均可精确反查。' % stats['files'])
    return 0


if __name__ == '__main__':
    sys.exit(main())
