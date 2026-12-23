# -*- coding: utf-8 -*-
"""WordMirror 脚本共用的数据定位、语料读取、信噪比过滤与个人表达指纹工具。"""
import collections
import datetime
import json
import os
import re
import hashlib
import math
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parents[1]

# 本地时区：单测可注入固定时区（例如 datetime.timezone(datetime.timedelta(hours=8))）；
# None 表示跟随系统本地时区。提取、写信底料和前后文排序共用这一套口径。
LOCAL_TZ = None
UTC8 = datetime.timezone(datetime.timedelta(hours=8))


def resolve_local_tz(tz=None):
    """返回解析时间用的本地时区；显式参数优先，其次模块常量 LOCAL_TZ，最后跟随系统。"""
    zone = LOCAL_TZ if tz is None else tz
    if zone is not None:
        return zone
    return datetime.datetime.now().astimezone().tzinfo


def parse_local_time(ts, tz=None):
    """把秒/毫秒时间戳或 ISO-8601 字符串换算成本地时区 datetime；无具体时刻返回 None。

    支持带 Z、带 +08:00 偏移、不带时区（按本地墙上时间）的 ISO 时间，以及秒级/毫秒级
    数值时间戳（毫秒按 > 1e12 识别）。只有日期的字符串不当作具体时刻，返回 None。
    """
    if ts is None or isinstance(ts, bool):
        return None
    zone = resolve_local_tz(tz)
    if isinstance(ts, datetime.datetime):
        try:
            return ts.astimezone(zone) if ts.tzinfo is not None else ts.replace(tzinfo=zone)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(ts, (int, float)):
        seconds = float(ts)
        if not math.isfinite(seconds) or seconds < 0:
            return None
        if seconds > 1e12:
            seconds /= 1000.0
        try:
            return datetime.datetime.fromtimestamp(seconds, tz=zone)
        except (OverflowError, OSError, ValueError):
            return None
    if isinstance(ts, str):
        s = ts.strip()
        if not s:
            return None
        if re.fullmatch(r'\d+(?:\.\d+)?', s):
            return parse_local_time(float(s), zone)
        # 只有日期没有时刻的字符串不参与小时统计，避免把零点当成凌晨。
        if re.fullmatch(r'\d{4}-\d{2}-\d{2}', s):
            return None
        iso = s[:-1] + '+00:00' if s.endswith(('Z', 'z')) else s
        try:
            parsed = datetime.datetime.fromisoformat(iso)
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            try:
                return parsed.astimezone(zone)
            except (OverflowError, OSError, ValueError):
                return None
        # 不带时区的 ISO 时间按本地墙上时间处理。
        return parsed.replace(tzinfo=zone)
    return None


def precise_local_datetime(row, tz=None):
    """返回可信的本地精确时刻；只有日期、推断日期或文件修改时间日期不当作精确实时。

    row 可以是含 ts/date_confidence 的记录，也可以是单独的时间戳值。
    """
    if not isinstance(row, dict):
        return parse_local_time(row, tz)
    confidence = str(row.get('date_confidence') or '').strip().lower()
    if confidence in ('inferred', 'file_mtime', 'estimated'):
        return None
    return parse_local_time(row.get('ts'), tz)


def precise_timestamp(row, tz=None):
    """返回可信精确时刻的 UTC epoch 秒数；没有精确时刻返回 None。"""
    parsed = precise_local_datetime(row, tz)
    if parsed is None:
        return None
    try:
        return parsed.timestamp()
    except (OverflowError, OSError, ValueError):
        return None


def effective_local_date(row, tz=None):
    """统一日期口径：优先用可信精确 ts 换算成本地日期，缺失时才退回 date 字段。"""
    if not isinstance(row, dict):
        row = {'ts': row}
    parsed = precise_local_datetime(row, tz)
    if parsed is not None:
        return parsed.date().isoformat()
    raw = row.get('date')
    if isinstance(raw, str):
        value = raw.strip()
        if valid_date(value):
            return value
        parsed = parse_local_time(value, tz)
        if parsed is not None:
            return parsed.date().isoformat()
    return ''


def sortable_timestamp(row, tz=None):
    """统一时间排序键（UTC epoch 秒）：优先精确 ts，缺失时退回 date 当天本地零点。"""
    epoch = precise_timestamp(row, tz)
    if epoch is not None:
        return epoch
    day = effective_local_date(row, tz)
    if day:
        try:
            midnight = datetime.datetime.combine(
                datetime.date.fromisoformat(day), datetime.time.min, tzinfo=resolve_local_tz(tz))
            return midnight.timestamp()
        except (OverflowError, OSError, ValueError):
            pass
    return 0.0


def local_date(ts, tz=None):
    """把原始时间戳或 ISO 时间换算成本地日期（YYYY-MM-DD）；无法解析返回空串。"""
    if ts is None or isinstance(ts, bool):
        return ''
    if isinstance(ts, str):
        s = ts.strip()
        if valid_date(s):
            return s
        parsed = parse_local_time(s, tz)
        return parsed.date().isoformat() if parsed is not None else ''
    if isinstance(ts, (int, float)):
        parsed = parse_local_time(ts, tz)
        return parsed.date().isoformat() if parsed is not None else ''
    if isinstance(ts, datetime.datetime):
        parsed = parse_local_time(ts, tz)
        return parsed.date().isoformat() if parsed is not None else ''
    return ''


def make_msg_id(agent, role, date, sid, seq, msg):
    prefix = 'a_' if role in ('assistant', 'ai', 'a') else 'u_'
    key = json.dumps([agent, prefix, date, sid, seq, msg], ensure_ascii=False, separators=(',', ':'))
    return prefix + hashlib.sha256(key.encode('utf-8')).hexdigest()[:16]


def _normalized_message(text):
    return ' '.join((text or '').split())


def session_identity(row):
    sid = row.get('sid') or row.get('session_id')
    if sid:
        return ('sid', str(sid))
    return ('proj', str(row.get('proj') or row.get('project') or ''))


def _precise_ts_token(row):
    """返回可信精确时间戳的原始记号；缺失或推断日期返回空串。"""
    if not isinstance(row, dict):
        return ''
    ts = row.get('ts')
    confidence = str(row.get('date_confidence') or '').strip().lower()
    if confidence in ('inferred', 'file_mtime', 'estimated') or ts is None or isinstance(ts, bool):
        return ''
    if isinstance(ts, str):
        value = ts.strip()
        return value if value and parse_local_time(value) is not None else ''
    return str(ts) if parse_local_time(ts) is not None else ''


def has_turn_order(row):
    """是否带有稳定轮次序 turn_seq（提取器写入的单文件事件序号）。"""
    if not isinstance(row, dict):
        return False
    turn = row.get('turn_seq')
    return turn is not None and not isinstance(turn, bool)


def message_identity(row):
    """返回消息的精确身份记号：优先精确 ts，其次稳定源事件序号；都没有返回空串。"""
    if not isinstance(row, dict):
        return ''
    ts_token = _precise_ts_token(row)
    if ts_token:
        return ts_token
    if has_turn_order(row):
        source = row.get('source_file') or row.get('source_name') or ''
        return 'evt:%s#%s' % (source, row.get('turn_seq'))
    return ''


def exact_identity(row):
    """有精确时间或稳定事件身份时的合并/去重键；无法确定精确身份返回 None。"""
    from _registry import norm_agent
    token = message_identity(row)
    if not token:
        return None
    return (norm_agent(row.get('agent') or row.get('source')), session_identity(row),
            token, _normalized_message(row.get('msg')))


def batch_exact_identities(rows):
    """按给定顺序为一整批记录生成精确身份键列表（与 rows 等长，无法确定精确身份的位置为 None）。

    同会话同时间同正文的多轮真实短答用出现序号区分，不再被误当重复吞掉；
    同一事件的重复副本（缺轮次序或 turn_seq 相同）共用同一序号，重复导入保持幂等；
    序号按批内出现顺序分配，源文件前面补了更早记录导致 turn_seq 整体平移时仍能对齐。
    """
    from _registry import norm_agent
    rows = list(rows)
    result = [None] * len(rows)
    states = {}
    for pos, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        base = exact_identity(row)
        if base is None:
            continue
        if not _precise_ts_token(row):
            # 缺精确 ts 时身份记号已含源文件与 turn_seq，重复副本自然共用同一身份。
            result[pos] = base + (0,)
            continue
        state = states.get(base)
        if state is None:
            state = {'occurrences': [], 'turns': {}}
            states[base] = state
        turn = row.get('turn_seq') if has_turn_order(row) else None
        if turn is not None and turn in state['turns']:
            index = state['turns'][turn]
        elif turn is not None and state['occurrences'] and state['occurrences'][0] is None:
            # 旧记录缺 turn_seq 时占第 0 条，后续首个带轮次序的记录归入同一序号。
            index = 0
            state['occurrences'][0] = turn
            state['turns'][turn] = 0
        elif turn is None:
            if not state['occurrences']:
                state['occurrences'].append(None)
            index = 0
        else:
            index = len(state['occurrences'])
            state['occurrences'].append(turn)
            state['turns'][turn] = index
        result[pos] = base + (index,)
    return result


def fallback_identity(row):
    """旧记录缺精确时间时退回 (agent, sid/proj, date, norm_text)。"""
    from _registry import norm_agent
    return (norm_agent(row.get('agent') or row.get('source')), str(row.get('date') or ''),
            session_identity(row), _normalized_message(row.get('msg')))


def make_msg_fingerprint(source, session_id, timestamp, text):
    key = [source, session_id, timestamp, _normalized_message(text)]
    raw = json.dumps(key, ensure_ascii=False, separators=(',', ':'))
    return 'fp_' + hashlib.sha256(raw.encode('utf-8')).hexdigest()[:16]


def message_fingerprint(row):
    from _registry import norm_agent
    sid = row.get('sid') or session_identity(row)[1]
    token = message_identity(row) or str(row.get('date') or '')
    return row.get('msg_fp') or make_msg_fingerprint(
        norm_agent(row.get('agent') or row.get('source')), sid, token, row.get('msg') or '')


def msg_id_aliases_path(home):
    return Path(home) / 'data' / 'msg_id_aliases.json'


def load_msg_id_aliases(home, *, strict=False):
    try:
        aliases = json.loads(msg_id_aliases_path(home).read_text(encoding='utf-8-sig'))
        if not isinstance(aliases, dict) or strict and any(
                not key or not isinstance(value, str) or not value for key, value in aliases.items()):
            raise ValueError
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError):
        if strict:
            raise ValueError('msg_id_aliases.json 损坏或无法读取，已停止合并。') from None
        return {}
    return {key: value for key, value in aliases.items()
            if key and isinstance(value, str) and value and key != value}


def save_msg_id_aliases(home, aliases):
    path = msg_id_aliases_path(home)
    assert_not_in_skill_dir(path)
    atomic_write_json(path, aliases)


def resolve_msg_id(home, msg_id, *, aliases=None):
    if aliases is None:
        aliases = load_msg_id_aliases(home)
    seen = set()
    current = msg_id
    for _ in range(16):
        seen.add(current)
        target = aliases.get(current)
        if not isinstance(target, str) or not target:
            break
        if target in seen:
            return msg_id
        current = target
    return current


@contextmanager
def _atomic_file(path):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=target.parent, delete=False)
    try:
        with tmp:
            yield tmp
            tmp.flush()
            os.fsync(tmp.fileno())
        # Windows 上读者刚打开旧文件时，替换可能短暂被拒绝。
        for attempt in range(12):
            try:
                os.replace(tmp.name, target)
                break
            except PermissionError as exc:
                if os.name != 'nt' or getattr(exc, 'winerror', None) not in (None, 5, 32) or attempt == 11:
                    raise
                time.sleep(min(0.01 * (attempt + 1), 0.08))
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def atomic_write_jsonl(path, rows):
    with _atomic_file(path) as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False) + '\n')


def atomic_write_json(path, obj):
    with _atomic_file(path) as stream:
        json.dump(obj, stream, ensure_ascii=False, indent=2)


def is_inside_skill_dir(cwd, skill_dir=None):
    root = Path(skill_dir or SKILL_DIR).resolve()
    path = Path(cwd).resolve()
    return path == root or root in path.parents


def assert_not_in_skill_dir(path, label='数据文件'):
    path = Path(path)
    if is_inside_skill_dir(path) or is_inside_skill_dir(path.parent):
        raise ValueError(f'不能把个人记录写进技能目录（{label}：{path}），请先设置数据目录。')


@contextmanager
def file_lock(path, timeout=5.0):
    path = Path(path)
    assert_not_in_skill_dir(path)
    lock = path.with_name(path.name + '.lock')
    lock.parent.mkdir(parents=True, exist_ok=True)
    deadline = time.monotonic() + timeout
    while True:
        try:
            fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            break
        except FileExistsError:
            if time.monotonic() >= deadline:
                raise TimeoutError(f'等待账本锁超时：{lock}，请确认是否还有其他写入操作。') from None
            time.sleep(0.05)
    try:
        os.close(fd)
        yield
    finally:
        lock.unlink(missing_ok=True)


@contextmanager
def merge_lock(data, timeout=120):
    """锁定同一个文件的首字节。进程退出由系统解锁，不按时间强拆仍在写入的锁。"""
    path = Path(data) / '.merge.lock'
    assert_not_in_skill_dir(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        import msvcrt
    else:
        import fcntl
    deadline = time.monotonic() + timeout
    with path.open('a+b') as stream:
        stream.seek(0)
        while True:
            try:
                if os.name == 'nt':
                    msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except (BlockingIOError, PermissionError):
                if time.monotonic() >= deadline:
                    raise TimeoutError('等待语料合并超时，请稍后再试。') from None
                time.sleep(0.05)
        try:
            yield
        finally:
            if os.name == 'nt':
                msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(stream, fcntl.LOCK_UN)


def corpus_path(data):
    # 原话文件随采集更新，旧去重文件可能尚未重建。
    data = Path(data)
    for name in ('user_messages.jsonl', 'corpus_all.jsonl'):
        if (data / name).exists():
            return data / name
    return data / 'corpus_dedup.jsonl'


def corpus_key(row):
    exact = exact_identity(row)
    if exact is not None:
        return ('id',) + exact
    return ('fb',) + fallback_identity(row)


def compress_msg_id_aliases(aliases, valid_ids):
    """压缩并校验别名链：只保留最终指向本次实际存在主编号的别名。"""
    raw = {key: value for key, value in (aliases or {}).items()
           if isinstance(key, str) and key and isinstance(value, str) and value}
    valid = {str(x) for x in (valid_ids or ()) if isinstance(x, str) and x}
    result = {}
    for key in raw:
        if key in valid:
            continue
        current = raw[key]
        seen = {key}
        ok = True
        for _ in range(64):
            if current in valid:
                break
            if current in seen:
                ok = False
                break
            seen.add(current)
            nxt = raw.get(current)
            if not isinstance(nxt, str) or not nxt or nxt == current:
                ok = False
                break
            current = nxt
        if ok and current in valid and current != key:
            result[key] = current
    return result


def _alias_mid(mid, primary, aliases):
    if isinstance(mid, str) and mid and isinstance(primary, str) and primary and mid != primary:
        aliases[mid] = primary


def unique_messages(rows, aliases):
    """保留同一会话里不同时间/事件的多轮短答，旧记录缺时间时只在唯一匹配时合并。"""
    rows = list(rows)
    entries = []
    exact_map = {}
    fallback_rows = {}
    identities = batch_exact_identities(rows)
    for pos, (row, exact) in enumerate(zip(rows, identities)):
        if not isinstance(row, dict):
            continue
        if exact is not None:
            entry = exact_map.get(exact)
            if entry is None:
                entry = {'row': row, 'pos': pos, 'ids': []}
                exact_map[exact] = entry
                entries.append(entry)
            else:
                _alias_mid(row.get('msg_id'), entry['row'].get('msg_id'), aliases)
            if row.get('msg_id'):
                entry['ids'].append(row.get('msg_id'))
            continue
        fallback_rows.setdefault(fallback_identity(row), []).append((pos, row))

    precise_by_fallback = {}
    for entry in entries:
        precise_by_fallback.setdefault(fallback_identity(entry['row']), []).append(entry)

    for fb, items in fallback_rows.items():
        precise = precise_by_fallback.get(fb, [])
        if len(precise) == 1:
            target = precise[0]
            for _, row in items:
                _alias_mid(row.get('msg_id'), target['row'].get('msg_id'), aliases)
                if row.get('msg_id'):
                    target['ids'].append(row.get('msg_id'))
            continue
        # 没有精确记录（旧库重复副本）或存在多条精确记录无法唯一匹配时，
        # 旧记录自身只保留一份，不错误并进任何一条不同时间的记录。
        first_pos, first_row = items[0]
        entry = {'row': first_row, 'pos': first_pos, 'ids': []}
        if first_row.get('msg_id'):
            entry['ids'].append(first_row.get('msg_id'))
        for _, row in items[1:]:
            _alias_mid(row.get('msg_id'), first_row.get('msg_id'), aliases)
        entries.append(entry)

    entries.sort(key=lambda item: item['pos'])
    yielded = set()
    for entry in entries:
        row = entry['row']
        # 同一条主记录只输出一次
        mid = row.get('msg_id')
        if isinstance(mid, str) and mid and mid in yielded:
            continue
        if isinstance(mid, str) and mid:
            yielded.add(mid)
        yield row

def ledger_error(path, bad, detail):
    return ValueError(f'{path} {detail}（坏行数：{bad}）。账本不完整，无法保证排除旧事实，请先修复。')


def read_ledger(path, *, validate=None, fail_fast=False, strict=True, warnings=None, message_prefix=''):
    """账本每行必须是 UTF-8 JSON 对象。查询报告坏行总数，写入时遇错即停。"""
    path = Path(path)
    rows, bad, first = [], 0, ''
    if not path.exists():
        return rows
    with path.open('rb') as stream:
        for n, line in enumerate(stream, 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line.decode('utf-8'))
                if not isinstance(row, dict):
                    raise ValueError('不是 JSON 对象')
                if validate:
                    validate(row)
                if message_prefix:
                    key = row.get('msg_id') or row.get('id')
                    row['msg_id'] = str(key) if key not in (None, '') else f'{message_prefix}:{n}'
            except (ValueError, RecursionError) as exc:
                bad += 1
                first = first or f'第{n}行有误：{exc}'
                if fail_fast:
                    raise ledger_error(path, bad, first + '，不是合法 JSON 记录') from exc
                continue
            rows.append(row)
    if bad and strict:
        raise ledger_error(path, bad, first)
    if bad and warnings is not None:
        warnings.append(f'{path.name} 有 {bad} 条记录格式不对，已跳过。')
    return rows


def read_source_ledger(path, *, strict=True, warnings=None, message_prefix='', fail_fast=False):
    """在筛选日期、主题和状态前逐行检查语料、写回和承诺。"""
    path = Path(path)
    promises = path.name == 'promises.jsonl'
    fields = ('msg', 'id', 'text', 'proj') if promises else ('msg', 'id')

    def validate(row):
        for key in fields:
            if key in row and not isinstance(row[key], str):
                raise ValueError(f'{key} 必须是字符串。')
        if promises and row.get('status') not in ('open', 'closed', 'dropped'):
            raise ValueError('承诺 status 只能是 open、closed 或 dropped。')

    return read_ledger(path, validate=validate, strict=strict, warnings=warnings, message_prefix=message_prefix,
                       fail_fast=fail_fast)


def append_jsonl_atomic(path, row, *, validate=None):
    assert_not_in_skill_dir(path)
    with file_lock(path):
        rows = (read_source_ledger(path, fail_fast=True) if Path(path).name == 'user_writebacks.jsonl'
                else read_ledger(path, fail_fast=True))
        if validate:
            validate(rows, row)
        rows.append(row)
        atomic_write_jsonl(path, rows)


def active_writebacks(records):
    replaced = set()
    for row in records:
        ids = row.get('supersedes')
        for value in ids if isinstance(ids, list) else [ids]:
            if isinstance(value, str) and value:
                replaced.add(value)
    active = [r for r in records if r.get('id') not in replaced]
    return active, replaced


def read_active_writebacks(data_dir):
    rows, bad = read_jsonl(Path(data_dir) / 'user_writebacks.jsonl')
    records = [r for r in rows if isinstance(r, dict) and isinstance(r.get('id', ''), str)]
    active, replaced = active_writebacks(records)
    return active, replaced, bad + len(rows) - len(records)


def read_all_promises(data_dir, project_dir=None, include_closed=False, *, strict=False, warnings=None):
    sources = [('global', Path(data_dir))]
    if project_dir and not is_inside_skill_dir(project_dir):
        sources.append(('project', Path(project_dir) / '.wordmirror'))
    result = []
    for scope, folder in sources:
        path = folder / 'promises.jsonl'
        rows = (read_source_ledger(path, strict=strict, warnings=warnings)
                if strict or warnings is not None else read_jsonl(path)[0])
        for row in rows:
            if isinstance(row, dict) and (include_closed or row.get('status') == 'open'):
                result.append(dict(row, _scope=scope))
    return result


def read_active_insights(data_dir, include_statuses=('active', 'confirmed')):
    rows, _ = read_jsonl(Path(data_dir) / 'profile/insights.jsonl')
    allowed = set(include_statuses) - {'dismissed', 'archived'}
    return [row for row in rows if isinstance(row, dict) and row.get('status') in allowed]


def read_dismissed_insights(data_dir):
    rows, _ = read_jsonl(Path(data_dir) / 'profile/insights.jsonl')
    return [r for r in rows if isinstance(r, dict) and r.get('status') == 'dismissed']


def _find_base():
    """返回 (数据仓库根, 定位方式说明)。"""
    def _has_data(p):
        return os.path.isdir(os.path.join(p, 'data'))
    env = os.environ.get('WORD_MIRROR_HOME')
    if env:
        if _has_data(env):
            return env, '环境变量 WORD_MIRROR_HOME'
        return env, '环境变量 WORD_MIRROR_HOME（还没有数据，首次写入时创建）'
    home = os.path.join(os.path.expanduser('~'), '.wordmirror')
    bind_p = os.path.join(home, 'bind.json')
    if os.path.isfile(bind_p):
        try:
            target = json.load(open(bind_p, encoding='utf-8')).get('home', '')
        except Exception:
            target = ''
        if target and _has_data(target):
            return target, 'bind 指针（%s）' % bind_p
    if _has_data(home):
        return home, '标准位置 ~/.wordmirror'
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        if _has_data(d) and any(os.path.exists(os.path.join(d, 'data', f))
                                for f in ('corpus_dedup.jsonl', 'corpus_all.jsonl')):
            return d, '仓库布局（向上找到 %s）' % d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return home, '默认 ~/.wordmirror（还没有数据，首次写入时创建）'


BASE, BASE_SOURCE = _find_base()
DATA = os.path.join(BASE, 'data')
PRODUCTS = os.path.join(BASE, 'products')

# 通用动作/领域参考词表（兼容旧 stats_wordfreq.json 口径；个人口头禅指纹改由 extract_personal_phrases 动态挖掘）
WORD_FREQ = ['继续', '完成', '搞定', '做完', '算了', '不做了', '放弃', '定了', '决定',
             '写', '改', '做', '用', '建', '删', '加', '提', '记', '查', '翻', '试',
             '代码', '项目', '方案', '数据库', '接口', '前端', '后端', '部署', '发布', '上线',
             '问题', '报错', '错了', '不对', '还原', '从头', '重新', '重试', '等一下',
             '月报', '周报', '总结', '复盘', 'TODO', 'OK', '版本']

# 关键词过滤词表：实体词抽取时要去掉的噪声词
FUNC_WORDS = ['这个', '那个', '这样', '那样', '可以', '应该', '需要', '觉得', '认为', '可能',
              '看看', '试试', '试试看', '先', '再', '然后', '但是', '所以', '因为', '如果',
              '我们', '你们', '他们', '自己', '什么', '怎么', '为什么', '哪里', '多少',
              '继续', '完成', '搞定', '做完', '算了', '不做了', '放弃', '定了', '决定',
              '写', '改', '做', '用', '建', '删', '加', '提', '记', '查', '翻', '试',
              '代码', '项目', '方案', '数据库', '接口', '前端', '后端', '部署', '发布', '上线',
              '谢谢', '好的', '明白', '清楚了', '麻烦', '帮忙', '帮我', '安排',
              '问题', '报错', '错了', '不对', '还原', '从头', '重新', '重试', '等一下',
              '月报', '周报', '总结', '复盘', 'TODO', 'OK', '版本',
              '是的', '嗯', '对', '好', '行', '了解', '同步', '确认', '理解',
              '还', '就', '也', '都', '要', '想', '会', '能', '没', '很',
              '吧', '吗', '呢', '把', '给', '跟', '和', '与', '及', '或',
              '但', '而', '并', '只', '才', '又', '最', '太', '真', '挺',
              '有点', '一下', '你', '我', '他', '她', '它', '这', '那',
              '是', '有', '说', '干', '弄', '整', '来', '去', '到', '在',
              '上', '下']

WORDS = WORD_FREQ

# 纯口水词：整句剔除这些应答/客套/语气词后什么都不剩，则属于无信息量应答
_FILLER_TOKENS = re.compile(
    r'(继续|接着来?|然后呢?|好的|好嘞|好吧|好|行吧|行|可以啊?|嗯+|收到|同意|认可|确认|要的?|需要|是的?|对啊?|'
    r'hi|hello|你好|bro|兄弟|谢谢|感谢|辛苦|ok|okay|yes|no|go|next|再见|拜拜|没问题|不错|牛啊?|赞|'
    r'你|我|那|就|吧|啊|呀|呢|嘛|哦|哈+|了|的|'
    r'[！!？?~…。，,、.\s])', re.I
)

# 代码/日志/配置粘贴特征：用于从矿脉中过滤掉非用户口语表达的整段粘贴
_CODE_LINE_RE = re.compile(
    r'^\s*(?:import |from |def |class |function |const |let |var |return |SELECT |CREATE |INSERT |UPDATE |'
    r'Traceback \(most recent|File "|at [^\s]+\(|Error:|Exception:|WARNING:|INFO:|DEBUG:|'
    r'diff --git|@@ |\+\+\+ |---|<\?xml|<!DOCTYPE|\{|\}|\[|\]|\$|PS [A-Z]:\\|[A-Z]:\\[^\s]+)',
    re.I
)
_CODE_SYMBOL_RE = re.compile(r'[{}<>;`\\|]|\b(?:https?://|def |function |const |import |Traceback)\b')
_INTERNAL_ID_RE = re.compile(r'\bC[01]\d\b')

# 个人表达指纹过滤：排除纯通用连接词/结构词/代码常用英文词
_PHRASE_STOP = {
    '一个', '这个', '那个', '一下', '现在', '目前', '已经', '还是', '不是', '没有', '可以', '需要',
    '应该', '如果', '因为', '所以', '但是', '不过', '然后', '或者', '以及', '还有', '怎么', '什么',
    '为什么', '哪里', '时候', '地方', '问题', '代码', '文件', '目录', '函数', '方法', '数据', '内容',
    '东西', '里面', '上面', '下面', '这里', '那里', '这样', '那样', '就是', '都是', '也是', '这是',
    '帮我', '帮忙', '看看', '看下', '改一下', '改下', '查一下', '检查一下', '看一下', '处理一下',
    '一下吧', '给我', '把我', '跟我', '让我', '我们', '你们', '他们', '自己', '大家', '知道', '觉得',
    '感觉', '可能', '大概', '基本', '主要', '直接', '一起', '开始', '完成', '出来', '进去', '回去',
    '测试', '模块', '接口', '逻辑', '功能', '重构', '方案', '报错', '样式', '边界', '用例', '组件',
    '项目', '版本', '配置', '部署', '上线', '结构', '实现', '修改', '优化', '修复', '支持', '处理',
    '单测', '打包', '导出', '导入', '查询', '更新', '删除', '新增', '整理', '检查', '看看', '解释',
    'the', 'and', 'for', 'with', 'that', 'this', 'from', 'have', 'are', 'not', 'but', 'you', 'your',
    'http', 'https', 'true', 'false', 'null', 'none', 'json', 'html', 'python', 'script', 'file',
    'error', 'line', 'lines', 'code', 'test', 'data', 'path', 'const', 'return', 'import', 'class',
    'function', 'pasted', 'text', 'delegated', 'task', 'node', 'thread', 'image', 'screenshot',
}


def strip_invisible(s):
    """去掉零宽字符并规整首尾空白。"""
    return re.sub(r'[\u200b\u200e\u200f\ufeff]', '', s or '').strip()


def is_filler(msg):
    """整句剔除口水应答后为空 → 没有实质信息量。"""
    m = strip_invisible(msg)
    if not m:
        return True
    return not _FILLER_TOKENS.sub('', m)


_USER_REQ_INNER_RE = re.compile(r'<user_request>\s*(.*?)\s*</user_request>', re.S)
_T3_INSTR_SHELL_RE = re.compile(r'^\s*(?:<USER_REQUEST>\s*)?<t3_code_instructions', re.I)
_T3_AGENT_NOTICE_RE = re.compile(
    r'^\s*\[T3 Code:\s*the agent in T3 thread.*?sent this message,\s*not the user\.\]',
    re.I | re.S)
_TRUNCATED_RE = re.compile(r'<truncated[^>]*>\s*', re.I)
_SYSTEM_SHELL_TAG_RE = re.compile(
    r'^\s*<(?:subagent_notification|subagent_report|task_notification|system-reminder|'
    r'in-app-browser-context|codex_internal_context|environment_context|turn_aborted|'
    r'local-command-caveat|command-name|runtime_info|workspace_folders|'
    r'ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)', re.I)
_DISPATCH_PREFIX_RE = re.compile(r'^Delegated task(?:\s+(?:node|notification))?\s*:', re.I)
_CONTINUATION_PREFIX = 'This session is being continued from a previous conversation that ran out of context.'


def _truncated_tail(m):
    """T3 Code 截断长消息时会在壳里留下 <truncated N bytes>；取出后面仍保留的用户正文。"""
    hits = list(_TRUNCATED_RE.finditer(m or ''))
    if not hits:
        return ''
    tail = m[hits[-1].end():]
    tail = re.split(r'</user_request>|</USER_REQUEST>|<runtime_info|<workspace_folders|'
                    r'<ADDITIONAL_METADATA|<USER_SETTINGS_CHANGE', tail, maxsplit=1, flags=re.I)[0]
    tail = re.sub(r'</?(?:user_request|t3_code_instructions)\s*>', ' ', tail, flags=re.I)
    return tail.strip()


def unwrap_user_message(msg):
    """剥掉 T3 Code / Antigravity 的外层系统壳，返回真正的用户文本；纯壳返回空串。"""
    m = strip_invisible(msg)
    if not m:
        return ''
    um = _USER_REQ_INNER_RE.search(m)
    if um and um.group(1).strip():
        return um.group(1).strip()
    if m.startswith('<USER_REQUEST>'):
        m = m[len('<USER_REQUEST>'):].strip()
        if '</USER_REQUEST>' in m:
            m = m.split('</USER_REQUEST>', 1)[0].strip()
    if _T3_INSTR_SHELL_RE.match(m):
        stripped = re.sub(r'<t3_code_instructions>.*?</t3_code_instructions>', ' ', m, flags=re.S | re.I).strip()
        if stripped != m:
            stripped = re.split(r'<runtime_info|<workspace_folders|<ADDITIONAL_METADATA', stripped, maxsplit=1, flags=re.I)[0]
            stripped = re.sub(r'</?(?:user_request|USER_REQUEST|t3_code_instructions)\s*>', ' ', stripped, flags=re.I).strip()
            if stripped:
                return stripped
        tail = _truncated_tail(m) if '<truncated' in m else ''
        if tail:
            return tail
        return ''
    if '<truncated' in m and '</user_request>' in m:
        tail = _truncated_tail(m)
        if tail:
            return tail
    return m


def is_agent_dispatch(msg):
    """高精度识别代理间自动派单/委托任务通知/系统注入壳，不误伤用户正常提问。
    包裹了真实 <user_request> 的用户消息不算派单。"""
    m = strip_invisible(msg)
    if not m:
        return False
    shell = bool(_T3_INSTR_SHELL_RE.match(m))
    inner = unwrap_user_message(m).strip()
    if not inner:
        return shell or bool(_SYSTEM_SHELL_TAG_RE.match(m))
    if _T3_AGENT_NOTICE_RE.match(inner):
        return True
    if _DISPATCH_PREFIX_RE.match(inner):
        return True
    if inner.startswith(_CONTINUATION_PREFIX):
        return True
    if _SYSTEM_SHELL_TAG_RE.match(inner):
        residual = re.sub(r'<([\w-]+)(?:\s[^>]*)?>.*?</\1>', ' ', inner, flags=re.S)
        residual = re.sub(r'<[^>]+>', ' ', residual).strip()
        return not residual
    return False


def is_paste_or_code(msg):
    """判断一条消息是否主要是粘贴的代码、报错栈、占位符、系统转派或配置块，而非用户自然口语。"""
    m = strip_invisible(msg)
    if not m:
        return True
    if is_agent_dispatch(m):
        return True
    if _INTERNAL_ID_RE.search(m):
        return True
    if '[Pasted text' in m or 'Delegated task node:' in m or '<t3_code_instructions>' in m:
        return True
    if m.startswith(('```', '{', '[', '<', 'Traceback', 'diff --git', 'PS ', 'http://', 'https://')):
        return True
    lines = [l for l in m.splitlines() if l.strip()]
    if len(lines) >= 6:
        code_lines = sum(1 for l in lines if _CODE_LINE_RE.match(l))
        if code_lines / len(lines) >= 0.35:
            return True
    # 超长文本中如果中文占比很低且代码符号密集，大概率是贴日志/英文文档/配置
    if len(m) > 260:
        zh = len(re.findall(r'[\u4e00-\u9fff]', m))
        sym = len(_CODE_SYMBOL_RE.findall(m))
        if zh / len(m) < 0.15 and sym >= 6:
            return True
    if len(m) > 1500:
        return True
    return False


def is_clean_utterance(msg):
    """适合展示或抽样的自然口语原话：非代码/路径/内部编号，非纯口水。"""
    m = strip_invisible(msg)
    if not m or is_filler(m) or is_paste_or_code(m):
        return False
    if re.search(r'[\\/{}<>`=]|https?:', m):
        return False
    return True


def topic(r):
    """从 proj 字段抽取归一化可读主题名：
    兼容 Claude/WorkBuddy/CatPaw 的盘符编码目录（如 D--work-demo-app、C--Users-foo-bar）
    与普通路径（D:\\work\\demo-app），避免同一项目跨工具被拆成不同主题。"""
    p = (r.get('proj') or '').replace('\\', '/').strip()
    if not p:
        return '(none)'
    seg = p.rstrip('/').split('/')[-1]
    # 剥离 Windows 盘符路径编码前缀：如 D--work-demo-app / c--Users-xxx-work-demo
    m_drive = re.match(r'^[a-zA-Z]--(.+)$', seg)
    if m_drive:
        rest = m_drive.group(1)
        # 剥离常见祖先父目录前缀（Users-<name>-、agent-、work-、projects-、repos-、code-、Desktop-）
        rest = re.sub(r'^(?:Users-[^-]+-)?(?:(?:agent|work|projects?|repos?|code|dev|Desktop|Documents)-)+', '', rest, flags=re.I)
        seg = rest or m_drive.group(1)
    seg = seg.strip('-').replace('--', '-').strip()
    if seg and re.fullmatch(r'[0-9a-fA-F\-]{6,40}', seg):
        return '(none)'
    return seg[:30].lower() if seg else '(none)'


def read_jsonl(path):
    rows, skipped = [], 0
    if not os.path.exists(path):
        return rows, skipped
    with open(path, 'rb') as _fh:
        for line in _fh:
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line.decode('utf-8')))
            except Exception:
                skipped += 1
    return rows, skipped


def valid_date(value):
    try:
        datetime.date.fromisoformat(value)
        return bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', value))
    except (TypeError, ValueError):
        return False


# ===== 动作完成/交付与第三方主语统一判断（desk / antiloop / chronicle 共用） =====

_ACTION_SHIP_RE = re.compile(
    r'考试|考完|模考|交卷|成绩|分数|投递|投了|简历|面试|笔试|(?<![a-z])offer(?![a-z])|'
    r'上线|发版|发布|内测|公测|开播|用户反馈|成交|付费|变现|投稿', re.I)
_ACTION_THIRD_PARTY_NAMES = (
    r'妈妈|爸爸|爸妈|父母|爸|妈|老婆|老公|对象|男朋友|女朋友|伴侣|孩子|儿子|女儿|娃|宝宝|'
    r'爷爷|奶奶|外公|外婆|姥姥|姥爷|哥哥|姐姐|弟弟|妹妹|室友|邻居|亲戚|老师|领导|老板|客户|'
    r'同事|同学|朋友|别人|人家|其他人|他人|他们|她们|大家|有人|网友|博主|作者|对方|他|她')
_ACTION_LEAD = (
    r'(?:(?:今天|昨天|前天|昨晚|今晚|刚才|刚刚|最近|上周|这周|周末|那天|当时|今年|去年|明年|'
    r'月底|月初|早上|上午|中午|下午|晚上|凌晨|在[^，,。；;！!\n\s]{1,4})\s*[,，、]?\s*){0,2}')
_ACTION_THIRD_PARTY_RE = re.compile(
    r'(?:^|[，,。；;：:！!\n\s])' + _ACTION_LEAD +
    r'(?:我(?:的)?|你(?:的)?)?(?:' + _ACTION_THIRD_PARTY_NAMES + r')'
    r'(?:(?:也|又|已经|已|刚|刚刚|终于|昨天|今天|都)\s*)*'
    r'(?:(?:说|表示|称|提到|宣称|声称|转述|透露)(?:过)?\s*[，,：:]?\s*(?:已经|已)?\s*)?'
    r'(?:(?:把|将)\s*[^，,。；;！!\n]{0,12}?\s*)?'
    r'(?:完成|做完|写完|写好|做好|做出来|写出来|画出来|发布|上线|发版|内测|公测|开播|成交|付费|投稿|投递|'
    r'拿到|收到|通过|考完|考了|成功|做出了|搞定了?|实现了|写了|画了)', re.I)
_ACTION_TRANSITION_RE = re.compile(
    r'没(?:想到|料到|成想|白费|白做|白干|白忙|白跑|白熬|白折腾|白努力|白写|白学|白练|白花)')
_ACTION_SPLIT_RE = re.compile(
    r'[，,。；;！!\n]|(?:但(?:是)?|不过|然而|可是|却)|' + _ACTION_TRANSITION_RE.pattern)
_ACTION_NOT_RESULT_RE = re.compile(
    r'[?？]|怎么|如何|能不能|是不是|行不行|帮我整理|请问|准备|打算|计划|下周|明天|整理资料|想做|'
    r'还没|尚未|没有|没|未|别|不要|不想|不能|不打算|不发|不投|不交|不做|算了|先不|还要|还得|未来|吗\s*$|'
    r'不(?:再|去|过|做|进行|正式|直接|马上|准备|开始)*\s*(?:' + _ACTION_SHIP_RE.pattern + ')', re.I)
_ACTION_NOT_OWN_RE = re.compile(
    r'[?？]|[吗呢么吧嘛][啊呀。！!\s]*$|难道|岂不是|莫非|到底|是否|何时|什么时候|为什么|哪[个里种项]|'
    r'如果|假如|假设|要是|倘若|万一|一旦|只要|即使|即便|的话|等到|等我|预计|预期|希望|将要|即将|争取|'
    r'打算|计划|准备|下周|明天|下个月|将于|想要|快要|就要|应该|尚未|并非|不是|不算|不曾|'
    r'别人|人家|其他人|他人|他们|她们|[他她](?:的|说|已|刚)|同事|朋友|听说|据说|据报道|例如|举例|案例|'
    r'说[过了]?\s*[:：]?\s*[“「"]?(?:已经|已)|(?<!我)(?<!我们)(?<!自己)的(?:项目|产品|应用|网站|程序|插件)')
_ACTION_CODE_RESULT_RE = re.compile(
    r'[`{}=]|\b(?:INFO|WARN(?:ING)?|DEBUG|ERROR|TRACE|SUCCESS|LOG)\b|日志[：:]|'
    r'^\s*(?:#|//|\$|>|\d{2}:\d{2}:\d{2}|return\b|echo\b)|[A-Za-z_]\w*\s*\(', re.I | re.M)
_ACTION_EXERCISE_RE = re.compile(
    r'下列|以下哪|以下关于|单选题?|多选题?|选择题|题干|选项|参考答案|正确答案|题目解析|'
    r'选(?:择)?\s*[A-DＡ-Ｄ](?![a-z])|(?<![A-Za-z])[(（]?[A-DＡ-Ｄ](?:[.．、：）)]|:(?![\\/]))', re.I)


def mask_action_transitions(text):
    """把“没想到/没白费”等转折短语换成停顿，避免把转折误当成否定完成。"""
    return _ACTION_TRANSITION_RE.sub('，', text or '')


def third_party_result(text):
    """检测第三方主语做出的完成/交付动作（允许“今天妈妈…”“昨天同事…”这类前置词）。"""
    return bool(_ACTION_THIRD_PARTY_RE.search(mask_action_transitions(text)))


def action_not_result(text):
    """统一判断未来计划、否定、疑问或非完成表述，已排除转折短语。"""
    return bool(_ACTION_NOT_RESULT_RE.search(mask_action_transitions(text)))


def is_shipped_action(text):
    """统一判断是否用户本人已经做出的对外交卷/完成动作。"""
    if not isinstance(text, str) or not text.strip():
        return False
    if (_ACTION_EXERCISE_RE.search(text) or _ACTION_CODE_RESULT_RE.search(text)
            or _ACTION_NOT_OWN_RE.search(text)):
        return False
    masked = mask_action_transitions(text)
    for part in _ACTION_SPLIT_RE.split(masked):
        part = part.strip()
        if not part:
            continue
        if (_ACTION_EXERCISE_RE.search(part) or _ACTION_CODE_RESULT_RE.search(part)
                or _ACTION_NOT_OWN_RE.search(part) or _ACTION_NOT_RESULT_RE.search(part)):
            continue
        if third_party_result(part):
            continue
        if _ACTION_SHIP_RE.search(part):
            return True
    return False


def extract_personal_phrases(rows, top_n=30, min_count=3, min_days=2):
    """从用户真实语料中自动挖掘个人高频表达指纹（不依赖写死词表）。

    结合中文 2-6 字高内聚短语、独立短句口头禅和英文口头词，按跨天/跨会话复现度打分，
    并去除高频子串冗余，确保挖出的是用户本人的说话习惯而非单次粘贴或通用停用词。
    """
    usable = [r for r in rows if r.get('date') and not is_paste_or_code(r.get('msg', ''))]
    if not usable:
        return []

    # 按自然边界切分子句，统计 2-5 字中文 n-gram 与独立短句/英文词的频次、跨天数、跨会话数
    stats = {}  # phrase -> {'count': int, 'days': set, 'sids': set, 'agents': Counter, 'months': Counter, 'examples': list}

    def _add(phrase, r, left_ch='^', right_ch='$'):
        st = stats.get(phrase)
        if st is None:
            st = {
                'count': 0,
                'days': set(),
                'sids': set(),
                'agents': collections.Counter(),
                'months': collections.Counter(),
                'lefts': collections.Counter(),
                'rights': collections.Counter(),
                'examples': [],
            }
            stats[phrase] = st
        st['count'] += 1
        st['lefts'][left_ch] += 1
        st['rights'][right_ch] += 1
        d = r.get('date', '')
        st['days'].add(d)
        st['sids'].add((r.get('agent', ''), r.get('sid') or d))
        st['agents'][r.get('agent', '')] += 1
        if len(d) >= 7:
            st['months'][d[:7]] += 1
        if len(st['examples']) < 3:
            snippet = strip_invisible(r.get('msg', '')).replace('\n', ' ')
            if 4 <= len(snippet) <= 120 and all(e['msg'] != snippet for e in st['examples']):
                st['examples'].append({
                    'date': d,
                    'agent': r.get('agent', ''),
                    'sid': r.get('sid', ''),
                    'msg': snippet,
                })

    # 切分符含中英文标点与空白，提升中文片段内聚性
    split_re = re.compile(r'[，。！？、；：\u201c\u201d\u2018\u2019"\'（）()\[\]【】\s,.;:!?~…\-—/\\]+')
    en_re = re.compile(r'\b[a-zA-Z]{2,12}\b')
    zh_clause_re = re.compile(r'[\u4e00-\u9fff]{2,14}')
    bad_edge = set('的了呢吧吗啊呀嘛哦哈在和跟与把被对给从向也就都还很更最太真挺这那你我他她它个才只又并而但')

    for r in usable:
        m = strip_invisible(r.get('msg', ''))
        if not m or is_filler(m):
            continue
        seen_in_msg = {}  # phrase -> (left_ch, right_ch)
        # 1. 完整短句（2-10 字，非纯口水）直接作为高价值口头禅候选
        if 2 <= len(m) <= 10 and not re.search(r'[\\/{}<>`=]', m):
            seen_in_msg[m] = ('^', '$')
        # 2. 子句内中文短语（2-5 字），记录左右邻接字以剔除切词残片（如“才这段逻”）
        for chunk in split_re.split(m):
            chunk = chunk.strip()
            if not chunk:
                continue
            for seg in zh_clause_re.findall(chunk):
                L = len(seg)
                if 2 <= L <= 6 and seg[0] not in bad_edge and seg[-1] not in bad_edge:
                    seen_in_msg.setdefault(seg, ('^', '$'))
                for n in (2, 3, 4):
                    if L < n:
                        continue
                    for i in range(L - n + 1):
                        g = seg[i:i + n]
                        if g[0] in bad_edge or g[-1] in bad_edge:
                            continue
                        if g in _PHRASE_STOP or g in FUNC_WORDS:
                            continue
                        lch = seg[i - 1] if i > 0 else '^'
                        rch = seg[i + n] if i + n < L else '$'
                        seen_in_msg.setdefault(g, (lch, rch))
            # 3. 高频英文口语词（排除常见编程词）
            for w in en_re.findall(chunk):
                wl = w.lower()
                if wl not in _PHRASE_STOP and len(wl) >= 2:
                    seen_in_msg.setdefault(wl, ('^', '$'))
        for p, (lch, rch) in seen_in_msg.items():
            if p not in _PHRASE_STOP and not is_filler(p):
                _add(p, r, lch, rch)

    # 数据量较小时自动放宽门槛，确保小语料也有产出
    eff_min_days = 1 if len({r.get('date', '') for r in usable}) < 5 else min_days
    eff_min_count = 2 if len(usable) < 80 else min_count

    cands = []
    for p, st in stats.items():
        if st['count'] < eff_min_count or len(st['days']) < eff_min_days:
            continue
        # 左右邻接锁死检查：如果 >=85% 次数的左邻或右邻都是同一个汉字（且非句首/句尾边界），
        # 说明它只是某个更长词被硬切开的残片（如“才这段逻”），直接淘汰
        top_l, cnt_l = st['lefts'].most_common(1)[0]
        top_r, cnt_r = st['rights'].most_common(1)[0]
        if st['count'] >= 3:
            if top_l != '^' and cnt_l / st['count'] >= 0.85 and len(st['lefts']) <= 2:
                continue
            if top_r != '$' and cnt_r / st['count'] >= 0.85 and len(st['rights']) <= 2:
                continue
        # 评分：兼顾跨天稳定性、跨会话普及度与表达长度（3-5 字短语比泛化 2 字词更具个人辨识度）
        len_bonus = 1.4 if 3 <= len(p) <= 6 else 1.0
        score = st['count'] * (1 + 0.5 * len(st['days']) + 0.4 * len(st['sids'])) * len_bonus
        cands.append((score, p, st))
    cands.sort(key=lambda x: (-x[0], -x[2]['count'], -len(x[1])))

    # 子串去冗余：若较短词 A 绝大多数时候只是较长词 B 的一部分，丢弃 A；
    # 若长词 B 频次远低于短词 A，允许保留，只去掉几乎被包含的残片
    kept = []
    for score, p, st in cands:
        redundant = False
        for _, kp, kst in kept:
            if p in kp and st['count'] <= kst['count'] * 1.25:
                redundant = True
                break
            if kp in p and kst['count'] >= st['count'] * 1.6 and len(p) - len(kp) <= 2:
                redundant = True
                break
        if redundant:
            continue
        kept.append((score, p, st))
        if len(kept) >= top_n:
            break

    out = []
    for _, p, st in kept:
        days_sorted = sorted(d for d in st['days'] if d)
        out.append({
            'phrase': p,
            'count': st['count'],
            'days': len(days_sorted),
            'sessions': len(st['sids']),
            'first': days_sorted[0] if days_sorted else '',
            'last': days_sorted[-1] if days_sorted else '',
            'agents': dict(st['agents'].most_common(4)),
            'months': dict(sorted(st['months'].items())),
            'examples': st['examples'],
        })
    return out
