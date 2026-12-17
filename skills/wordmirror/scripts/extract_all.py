"""按会话提取原话，用户和助手共用存档解析与写入检查。"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path

import _common as common
import _privacy
import _registry as registry

H = os.path.expanduser('~')
BASE = common.BASE
OUT = os.path.join(common.DATA, 'corpus_all.jsonl')

BOILER_PREFIX = (
    '# AGENTS.md', '# Context from my IDE setup', 'The following is the Codex agent history',
    'The Codex agent has requested', '>>> APPROVAL', 'Assess the exact planned action',
    'Planned action JSON', '>>> TRANSCRIPT', '<subagent_notification',
    '<in-app-browser-context', '<codex_internal_context', '<environment_context',
    '<turn_aborted', 'Reviewed Codex session id', '</image', '<image ',
    '<local-command-caveat', '<command-name>', '<system-reminder', '[Request interrupted',
    '<skill name=', 'You are AtomCode', '# Apps are currently in',
    'The approval policy changed',  # dsh 把审批策略变更也注入 user/message，非用户原话
    'Base directory for this skill',  # claude code 加载 skill 注入的路径提示
    '[Your previous response had no visible output',  # 无输出时的系统重试提示
    '这个会话即将结束',  # 会话收尾的交接文档提示，非用户原话
    'Please continue and',  # 系统续写提示
    'Delegated task node:',  # T3 Code / 编排器自动回传的子代理结果通知，非用户原话
    '[Pasted text',  # Claude Code 粘贴占位符
)

# 注入块（系统指令/运行时元信息/子代理通知/粘贴占位符）：从消息中间剥掉
_INJECT_RE = re.compile(
    r'<system-reminder>.*?</system-reminder>'
    r'|<cb_summary>.*?</cb_summary>'
    r'|<subagent_notification>.*?</subagent_notification>'
    r'|<in-app-browser-context>.*?</in-app-browser-context>'
    r'|<t3_code_instructions>.*?</t3_code_instructions>'
    r'|<runtime_info>.*?</runtime_info>'
    r'|<workspace_folders>.*?</workspace_folders>'
    r'|<ADDITIONAL_METADATA>.*?</ADDITIONAL_METADATA>'
    r'|<USER_SETTINGS_CHANGE>.*?</USER_SETTINGS_CHANGE>'
    r'|\[Pasted text #\d+[^\]]*\]',
    re.S,
)
_USER_REQ_INNER_RE = re.compile(r'<user_request>\s*(.*?)\s*</user_request>', re.S)

# 纯工具/系统噪声：命中就整条丢
NOISE_MARKERS = (
    'TodoWrite tool hasn\'t been used',
    'Background subagent',
    '# Open Design charter',
    'Delegated task node:',
)

def clean(m):
    m = m.strip()
    if not m: return None
    # T3 Code / Antigravity 外壳：剥掉系统指令，取出 <user_request> 里的真实用户原话
    m = common.unwrap_user_message(m).strip()
    if not m: return None
    m = _INJECT_RE.sub(' ', m).strip()
    if not m: return None
    for key in ('## My request for Codex:', '## My request for Qoder:'):
        if key in m:
            m = m.split(key, 1)[1].strip()
    if not m: return None
    if common.is_agent_dispatch(m): return None
    for p in BOILER_PREFIX:
        if m.startswith(p): return None
    if m.startswith('{') and ('"command"' in m[:300] or '"cwd"' in m[:300] or '"arguments"' in m[:300]): return None
    if m.startswith('|# Files mentioned') or m.startswith('|<in-app-browser'): return None
    if re.match(r'^\[\d+\] (tool|assistant)', m): return None
    if re.match(r'^<[\w-]+[ >]', m): return None
    if m.startswith('# Instructions (read first)'): return None
    for k in NOISE_MARKERS:
        if k in m: return None
    m2 = re.sub(r'^\[\$[\w-]+\]\([^)]*\)\s*', '', m)
    return m2.strip() or None


def d2s(ts):
    try:
        if isinstance(ts, (int, float)):
            return datetime.date.fromtimestamp(ts / 1000 if ts > 1e12 else ts).isoformat()
        if isinstance(ts, str) and common.valid_date(ts[:10]):
            return ts[:10]
    except (ValueError, OSError, OverflowError):
        pass
    return ''


def _texts(content):
    if isinstance(content, str):
        return [content]
    return [p['text'] for p in content or [] if isinstance(p, dict) and
            p.get('type', 'text') == 'text' and isinstance(p.get('text'), str)]


def _history(record, home):
    text = (record.get('display') or '').strip()
    if text.startswith('/'):
        return ''
    if not text.startswith('[Pasted text'):
        return text
    parts = []
    for item in (record.get('pastedContents') or {}).values():
        if not isinstance(item, dict):
            continue
        parts.extend(_texts(item.get('content')))
        key = item.get('contentHash')
        if not item.get('content') and key and re.fullmatch(r'[\w-]+', key):
            cache = home / '.claude/paste-cache' / (key + '.txt')
            if cache.is_file():
                parts.append(cache.read_text(encoding='utf-8', errors='replace'))
    return '\n'.join(parts)


def _zcode_synthetic_message(data):
    """zcode 把注入提醒/系统摘要也写成 role=user；靠 synthetic 与 semantics 识别，避免混进用户原话。"""
    if not isinstance(data, dict):
        return True
    if data.get('synthetic') is True:
        return True
    sem = data.get('semantics')
    if isinstance(sem, dict):
        if sem.get('origin') in ('agent_runtime', 'system'):
            return True
        if sem.get('kind') in ('system_reminder', 'todo_reminder', 'background_notification',
                               'compact_summary', 'timeline_event'):
            return True
        if sem.get('transcriptVisibility') == 'hidden' or sem.get('uiVisibility') == 'hidden':
            return True
    meta = data.get('metadata')
    if isinstance(meta, dict):
        if meta.get('visibility') == 'model-only':
            return True
        runtime = meta.get('runtimeMessage')
        if isinstance(runtime, dict) and runtime.get('source') in (
                'total_tokens_reminder', 'environment', 'todo_reminder'):
            return True
    return False


def _zcode_part_text(data):
    """兼容 zcode part.data 的正文格式：text 字符串，或 content 字符串/文本块列表。"""
    if not isinstance(data, dict):
        return None
    if data.get('type') not in (None, 'text'):
        return None
    text = data.get('text')
    if isinstance(text, str):
        return text
    content = data.get('content')
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts = [p.get('text') for p in content
                 if isinstance(p, dict) and p.get('type', 'text') == 'text' and isinstance(p.get('text'), str)]
        if parts:
            return '\n'.join(parts)
    return None


class SessionReader:
    """一个工具的一次采集；同一会话跨文件连续编号。"""
    def __init__(self, agent, home, ai_clean=None):
        self.agent = agent
        self.home = Path(home)
        self.ai = ai_clean is not None
        self.clean = ai_clean or clean
        self.role = 'assistant' if self.ai else 'user'
        self.seq = Counter()
        self.health = dict(status='skipped', files_scanned=0, rows=0, bad_lines=0, error='')

    def parse(self, raw):
        try:
            value = json.loads(raw)
            if isinstance(value, dict):
                return value
        except (ValueError, TypeError):
            pass
        self.health['bad_lines'] += 1
        return {}

    def rows(self):
        for path in registry.source_files(self.agent, self.home):
            if self.ai and self.agent == 'claude-code' and (
                    path.parent == self.home / '.claude' or path.name == 'history.jsonl'):
                continue
            self.health['files_scanned'] += 1
            self.path = path
            self.mtime = d2s(path.stat().st_mtime)
            source = hashlib.sha256(str(path).encode()).hexdigest()[:16] + ''.join(path.suffixes)
            kind = registry.get_agent_meta(self.agent)['kind']
            if kind == 'sqlite':
                with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                    yield from self.messages(self.database(db), source)
            elif kind == 'zstd':
                yield from self.messages(self.dsh(), source)
            elif kind == 'jsonl' and path.suffix == '.zst':
                try:
                    import zstandard
                except ImportError:
                    self.health['bad_lines'] += 1
                    continue
                try:
                    with zstandard.open(path, 'rt', encoding='utf-8', errors='replace') as stream:
                        yield from self.messages(self.events(stream), source)
                except Exception:
                    self.health['bad_lines'] += 1
                    continue
            else:
                with path.open(encoding='utf-8-sig', errors='replace') as stream:
                    events = self.catpaw(stream) if kind == 'txt' else self.events(stream)
                    yield from self.messages(events, source)
        if self.health['files_scanned']:
            self.health['status'] = 'ok' if self.health['rows'] else 'empty'

    def messages(self, events, source):
        short = self.agent in ('catpaw', 'cursor', 'dsh')
        for sid, proj, ts, text, fallback in events:
            if not isinstance(text, str) or (self.ai and not short and len(text) <= 30):
                continue
            msg = self.clean(text)
            if not msg or len(msg) < (10 if self.ai else 2):
                continue
            date = d2s(ts)
            confidence = 'exact' if date else 'inferred' if fallback else 'file_mtime'
            date = date or fallback or self.mtime
            self.seq[sid] += 1
            seq = self.seq[sid]
            mid = common.make_msg_id(self.agent, self.role, date, sid, seq, msg)
            self.health['rows'] += 1
            row = dict(agent=self.agent, date=date, proj=proj, sid=sid, msg=msg, msg_id=mid,
                       seq=seq, ts=ts, date_confidence=confidence, source_file=source)
            if not self.ai:
                row['msg_fp'] = common.message_fingerprint(row)
            yield row

    def events(self, stream):
        agent, path = self.agent, self.path
        sid, proj = path.stem, path.parent.name
        if agent == 'qwen':
            proj = path.parents[1].name
        elif agent == 'antigravity':
            sid = path.parents[2].name
            proj = sid[:8]
        elif agent == 'codex':
            proj = ''
        for line in stream:
            if not line.strip():
                continue
            o = self.parse(line)
            kind, ts = o.get('type'), o.get('timestamp')
            if agent == 'codex':
                p = o.get('payload') or {}
                if kind == 'session_meta':
                    sid, proj = p.get('id') or sid, p.get('cwd')
                elif kind == 'event_msg' and p.get('type') == ('agent_message' if self.ai else 'user_message'):
                    yield sid, proj, ts, p.get('message'), None
                elif kind == 'response_item' and p.get('type') == 'message' and p.get('role') == self.role:
                    parts = [c.get('text', '') for c in p.get('content', []) if isinstance(c, dict)]
                    yield sid, proj, ts, ' '.join(parts), None
            elif agent == 'claude-code' and (path.parent == self.home / '.claude' or path.name == 'history.jsonl'):
                yield o.get('sessionId', ''), o.get('project', ''), ts, _history(o, self.home), None
            elif agent in ('claude-code', 'qwen', 'pi'):
                message = o.get('message') or {}
                if agent == 'pi':
                    if kind != 'message' or message.get('role') != self.role:
                        continue
                elif kind != self.role:
                    continue
                parts = _texts(message.get('content'))
                project = proj
                if agent == 'qwen':
                    parts.extend(_texts(message.get('parts')))
                    project = o.get('cwd') or proj
                if self.ai or agent == 'pi':
                    parts = ['\n'.join(parts)]
                for text in parts:
                    yield sid, project, ts, text, None
            elif agent == 'workbuddy' and kind == 'message' and o.get('role') == self.role:
                if self.ai and o.get('status') == 'incomplete':
                    continue
                text = '\n'.join(p['text'] for p in o.get('content', [])
                                 if isinstance(p, dict) and isinstance(p.get('text'), str))
                if not self.ai:
                    text = re.sub(r'<(system-reminder|cb_summary|previous_assistant_message).*?</\1>', ' ', text, flags=re.S)
                    text = re.sub(r'</?user_query>', '', text)
                yield sid, proj, ts, text, None
            elif agent == 'atomcode':
                for msg in o.get('messages', []):
                    if str(msg.get('role')).lower() == self.role:
                        content = msg.get('content')
                        if isinstance(content, dict):
                            yield sid, proj, msg.get('timestamp', ts), content.get('Text'), d2s(sid)
            elif agent == 'grok' and o.get('src') == 'shell':
                ctx = o.get('ctx')
                if isinstance(ctx, dict) and ctx.get('prompt_text'):
                    yield str(o.get('sid', '')), 'grok', o.get('ts'), str(ctx['prompt_text']), None
            elif agent == 'antigravity':
                text = o.get('content')
                if self.ai and kind in ('PLANNER_RESPONSE', 'MODEL_FINAL', 'FINAL_RESPONSE', 'AGENT_RESPONSE', 'MODEL_RESPONSE'):
                    yield sid, proj, o.get('created_at'), text, None
                elif not self.ai and kind == 'USER_INPUT' and isinstance(text, str):
                    text = re.sub(r'^<USER_REQUEST>\s*', '', text).split('</USER_REQUEST>')[0]
                    yield sid, proj, o.get('created_at'), text, None

    def catpaw(self, stream):
        proj = self.path.parents[2].name.split('--', 1)[-1]
        sid = self.path.parents[1].name
        buf, active = [], False
        for line in stream:
            s = line.strip()
            if s in ('user:', 'assistant:') or s.startswith(('[Thinking]', '[Tool call]', '[Tool result]')):
                if buf:
                    yield sid, proj, None, '\n'.join(buf), None
                buf, active = [], s == self.role + ':'
            elif active:
                if self.ai:
                    buf.append(line.rstrip('\n'))
                else:
                    text = re.sub(r'^<user_query>|</user_query>$', '', s).strip()
                    if text:
                        buf.append(text)
        if buf:
            yield sid, proj, None, '\n'.join(buf), None

    def dsh(self):
        import zstandard
        sid, proj = self.path.parent.name, self.path.parents[1].name.strip('-')
        steps = {}
        with zstandard.open(self.path, 'rt', encoding='utf-8', errors='replace') as stream:
            for line in stream:
                o = self.parse(line)
                data = o.get('data') or {}
                if o.get('type') == 'session' and o.get('cwd'):
                    proj = Path(o['cwd']).name
                elif not self.ai and o.get('type') == 'user/message':
                    yield sid, proj, o.get('time'), '\n'.join(_texts(data.get('content'))), None
                elif self.ai and o.get('type') == 'text-chunks':
                    key = data.get('turn'), data.get('step')
                    step = steps.setdefault(key, dict(texts=[], ts=None))
                    step['ts'] = step['ts'] or o.get('time0') or o.get('time')
                    step['texts'].extend(x for x in data.get('texts') or [] if isinstance(x, str))
        for step in steps.values():
            yield sid, proj, step['ts'], ''.join(step['texts']), None

    def database(self, db):
        if self.agent == 'zcode':
            projects = dict(db.execute('select id, directory from session'))
            times = {}
            for mid, ts, raw in db.execute('select id, time_created, data from message'):
                data = self.parse(raw)
                if not isinstance(data, dict) or data.get('role') != self.role:
                    continue
                if data.get('synthetic') is True or (not self.ai and _zcode_synthetic_message(data)):
                    continue
                created = ts
                if not created and isinstance(data.get('time'), dict):
                    created = data['time'].get('created')
                times[mid] = created
            query = 'select message_id, session_id, time_created, data from part order by time_created, id'
            for mid, sid, ts, raw in db.execute(query):
                if mid in times:
                    data = self.parse(raw)
                    if isinstance(data, dict) and data.get('synthetic') is True:
                        continue
                    text = _zcode_part_text(data)
                    if isinstance(text, str) and not self.ai:
                        text = re.sub(r'<system-reminder.*?</system-reminder>', ' ', text, flags=re.S)
                    created = times[mid] or ts
                    if not created and isinstance(data, dict) and isinstance(data.get('time'), dict):
                        created = data['time'].get('start')
                    yield sid, projects.get(sid, (sid or '')[:8]), created, text, None
        elif self.agent == 'cursor':
            yield from self.cursor(db)
        elif self.agent == 'devin-cli':
            projects = {sid: Path(wd or '').name or (sid or '')[:8]
                        for sid, wd in db.execute('select id, working_directory from sessions')}
            if not self.ai:
                query = 'select content, timestamp, session_id from prompt_history where is_shell = 0 order by timestamp, rowid'
                for text, ts, sid in db.execute(query):
                    yield sid or '', projects.get(sid, ''), ts, text, None
                return
            seen = set()
            query = 'select session_id, chat_message, created_at from message_nodes order by row_id'
            for pos, (sid, raw, ts) in enumerate(db.execute(query), 1):
                o = self.parse(raw)
                if o.get('role') != 'assistant':
                    continue
                text = o.get('content')
                if not isinstance(text, str):
                    continue
                mid = o.get('message_id') or (self.path, pos, hashlib.sha256(text.encode()).digest())
                if (sid, mid) not in seen:
                    seen.add((sid, mid))
                    yield sid, projects.get(sid, ''), ts, text, None
        elif self.agent == 'devin-gui':
            sid, proj, last_date = self.path.stem, '', ''
            for kind, payload in db.execute('select kind, payload from messages order by position'):
                if kind == 'tool_call' and not proj:
                    match = re.search(r'"(?:cwd|workdir|directory)"\s*:\s*"([^"]+)"', payload)
                    if match:
                        proj = Path(match.group(1)).name
                if kind != ('agent_message' if self.ai else 'user_message'):
                    continue
                texts, ts = [], None
                for part in self.parse(payload).get('content', []):
                    if not isinstance(part, dict):
                        continue
                    inner = part.get('content') or {}
                    if isinstance(inner, dict) and inner.get('type') == 'text':
                        texts.append(inner.get('text', ''))
                    ts = (part.get('_meta') or {}).get('cognition.ai/timestamp') or ts
                yield sid, proj or sid[:8], ts, '\n'.join(texts), last_date
                last_date = d2s(ts) or last_date

    def cursor(self, db):
        tables = {name for name, in db.execute('select name from sqlite_master')}
        if 'cursorDiskKV' not in tables:
            return
        projects = {}
        if 'composerHeaders' in tables:
            projects = dict(db.execute('select composerId, workspaceId from composerHeaders'))
        bubbles = []
        query = "select key, value from cursorDiskKV where key like 'bubbleId:%' and value is not null"
        for key, raw in db.execute(query):
            o = self.parse(raw)
            if o.get('type') != (2 if self.ai else 1):
                continue
            if self.ai:
                text = o.get('text')
            elif isinstance(o.get('richText'), str):
                text = ''.join(_rich_text(self.parse(o['richText'])))
            else:
                continue
            sid = key.split(':')[1]
            bubbles.append((sid, projects.get(sid, sid[:8]), o.get('createdAt'), text, None))
        yield from sorted(bubbles, key=lambda row: str(row[2] or ''))


def _rich_text(node):
    if isinstance(node, dict):
        if isinstance(node.get('text'), str):
            yield node['text']
        for child in node.values():
            yield from _rich_text(child)
    elif isinstance(node, list):
        for child in node:
            yield from _rich_text(child)


def bind_extractors(namespace, ai_clean=None):
    """保留原来的 ex_工具名(out) 调用方式。"""
    def bind(name, agents):
        def extract(out):
            for agent in agents:
                reader = SessionReader(agent, namespace['H'], ai_clean)
                for row in reader.rows():
                    out.write(json.dumps(row, ensure_ascii=False) + '\n')
                namespace['stats'][agent] = (reader.health['rows'], reader.health['files_scanned'])
        extract.__name__ = 'ex_' + name
        namespace[extract.__name__] = extract
        return extract

    namespace['stats'] = {}
    functions = []
    for agent in registry.known_agents():
        if ai_clean and not registry.get_agent_meta(agent)['has_ai']:
            continue
        name = 'claude' if agent == 'claude-code' else agent.replace('-', '_')
        functions.append(bind(name, [agent]))
    bind('devin', ['devin-cli', 'devin-gui'])
    return functions


def _report(path):
    try:
        report = json.loads(path.read_text(encoding='utf-8'))
        return report if isinstance(report, dict) else {}
    except (FileNotFoundError, ValueError):
        return {}


def _zcode_latest_date(path):
    """只读取 zcode 库里最新一条真实用户消息的日期；文件被迁移/启动触碰不算新对话。"""
    latest = ''
    try:
        with closing(sqlite3.connect(Path(path).as_uri() + '?mode=ro', uri=True)) as db:
            for ts, raw in db.execute('select time_created, data from message'):
                try:
                    data = json.loads(raw)
                except (TypeError, ValueError):
                    continue
                if not isinstance(data, dict) or data.get('role') != 'user' or _zcode_synthetic_message(data):
                    continue
                created = ts
                if not created and isinstance(data.get('time'), dict):
                    created = data['time'].get('created')
                date = d2s(created)
                if date > latest:
                    latest = date
    except (sqlite3.Error, OSError):
        return ''
    return latest


def _newest_source_date(agent, files):
    if agent == 'zcode':
        dates = [d for d in (_zcode_latest_date(p) for p in files) if d]
        if dates:
            return max(dates)
    return max(d2s(p.stat().st_mtime) for p in files)


def freshness_check():
    rows, bad = common.read_jsonl(OUT)
    if not rows:
        print('新鲜度对账：语料为空。')
        return
    latest = {}
    for row in rows:
        agent = registry.norm_agent(row.get('agent'))
        date = row.get('date')
        if common.valid_date(date):
            latest[agent] = max(latest.get(agent, ''), date)
    health = _report(Path(OUT).with_name('ingest_health.json')).get('user', {})
    detected = registry.detect_all_agents(H)
    warnings = []
    for agent, meta in detected.items():
        check = health.get(agent, {})
        files = meta['files']
        if not files and not check.get('rows') and check.get('status') != 'error' and agent not in latest:
            continue
        if (not files or not latest.get(agent) or check.get('status') != 'ok' or not check.get('rows')
                or check.get('files_scanned') != len(files) or check.get('bad_lines')):
            warnings.append(agent + ' 存档、体检或语料不完整')
            continue
        newest = _newest_source_date(agent, files)
        if newest and (datetime.date.fromisoformat(newest) - datetime.date.fromisoformat(latest[agent])).days > 3:
            warnings.append(f'{agent} 存档更新到 {newest}，最新原话停在 {latest[agent]}')
    if not latest or bad or set(latest) - set(detected):
        warnings.append('语料中有未知工具、坏行或缺失日期')
    print('新鲜度对账：' + ('；'.join(warnings) if warnings else '各 agent 的会话文件和提取结果对得上。'))


_merge_key = common.corpus_key


def _old_corpus(out, replies):
    existing = {name: common.read_source_ledger(out.with_name(name), fail_fast=True)
                for name in ('corpus_all.jsonl', 'user_messages.jsonl', 'ai_messages.jsonl')
                if out.with_name(name).exists()}
    corpus, users = existing.get('corpus_all.jsonl'), existing.get('user_messages.jsonl')
    if corpus is not None and users is not None and corpus != users:
        # 允许同一条记录有不同编号的重复副本，但两个文件必须包含相同的历史内容。
        def content(rows):
            return {json.dumps({k: v for k, v in row.items() if k != 'msg_id'}, sort_keys=True) for row in rows}
        left, right = content(corpus), content(users)
        if left != right:
            raise ValueError(f'语料存在分歧：corpus_all.jsonl 独有 {len(left-right)} 条，'
                             f'user_messages.jsonl 独有 {len(right-left)} 条，已停止覆盖。')
        ids = {row.get('msg_id') for row in corpus}
        corpus.extend(r for r in users if r.get('msg_id') not in ids)
    if replies:
        return existing.get('ai_messages.jsonl', [])
    if corpus is not None or users is not None:
        return corpus if corpus is not None else users
    return common.read_source_ledger(out.with_name('corpus_dedup.jsonl'), fail_fast=True)


def _timeline(row):
    ts = row.get('ts')
    if isinstance(ts, (float, int)):
        ts = ts / 1000 if ts > 1e12 else ts
    else:
        try:
            ts = datetime.datetime.fromisoformat(str(ts).replace('Z', '+00:00')).timestamp()
        except (ValueError, OSError, OverflowError):
            ts = 0
    seq = str(row.get('seq'))
    return row.get('date') or '', ts, int(seq) if seq.isdecimal() else 0


def _merge_corpus(old_rows, new_rows, role, aliases=None):
    """新记录更新项目、日期和顺序，原话沿用首次保存的编号。"""
    aliases = {} if aliases is None else aliases
    merged, owners, primary, fingerprints = {}, {}, {}, {}
    for previous, rows in ((True, old_rows), (False, new_rows)):
        sequence = Counter()
        for row in rows:
            if not isinstance(row, dict):
                continue
            key = _merge_key(row)
            agent, date, session, _ = key
            if role == 'user':
                fp = common.message_fingerprint(row)
                key = fingerprints.setdefault((agent, session, fp), key)
            sid = row.get('sid') or ''
            sequence[agent, sid] += 1
            mid = row.get('msg_id') or common.make_msg_id(
                agent, role, date, sid, row.get('seq', sequence[agent, sid]), row.get('msg') or '')
            # 旧编号优先。新采集的临时编号不能占用另一条原话的历史别名。
            if previous or mid not in aliases:
                if owners.setdefault(mid, key) == key:
                    primary.setdefault(key, mid)
            merged[key] = row

    for key, row in merged.items():
        if key not in primary:
            n = 0
            while True:
                n += 1
                mid = common.make_msg_id(key[0], role, key[1], row.get('sid') or '', n, row['msg'])
                if mid not in owners and mid not in aliases:
                    primary[key] = mid
                    owners[mid] = key
                    break
        row = merged[key] = dict(row, msg_id=primary[key])
        if role == 'user':
            row['msg_fp'] = common.message_fingerprint(row)
        aliases.pop(primary[key], None)
    for mid, key in owners.items():
        if mid != primary[key]:
            aliases[mid] = primary[key]
    for mid in list(aliases):
        aliases[mid] = common.resolve_msg_id(None, mid, aliases=aliases)
    result = sorted(merged.values(), key=_timeline)
    # 只补录部分会话时，新旧记录可能都从第 1 轮开始。按时间修正重号，不改变原话编号。
    last = Counter()
    for row in result:
        session = registry.norm_agent(row.get('agent')), row.get('sid') or ''
        if str(row.get('seq')).isdecimal():
            row['seq'] = max(last[session] + 1, int(row['seq']))
            last[session] = row['seq']
    return result


def ingest(out, home, ai_clean=None, argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true', help='即使采集异常或数量骤降也替换旧文件')
    parser.add_argument('--merge', action='store_true',
                        help='与已有语料按 (agent, date, sid, 正文) 去重合并，保留本机已清缓存的历史记录')
    args = parser.parse_args(argv)
    try:
        with common.merge_lock(Path(out).parent):
            return _ingest(Path(out), home, ai_clean, args.force, args.merge)
    except (ValueError, OSError) as exc:
        print(f'采集停止：{exc}')
        return 2


def _ingest(out, home, ai_clean, force, merge):
    side = 'ai' if ai_clean else 'user'
    store = out.parent.parent
    old_raw, bad = (_old_corpus(out, ai_clean), 0) if merge else common.read_jsonl(out)
    old_rows = [r for r in old_raw if isinstance(r, dict)]
    previous = Counter(registry.norm_agent(r.get('agent')) for r in old_rows)
    total = len(old_raw) + bad
    del old_raw
    candidates, checks, issues, drop_issues = [], {}, [], []
    for agent in registry.known_agents():
        reader = SessionReader(agent, home, ai_clean)
        check = checks[agent] = reader.health
        if ai_clean and not registry.get_agent_meta(agent)['has_ai']:
            continue
        try:
            candidates.extend(reader.rows())
            if previous[agent] and not check['rows'] and registry.source_exists(agent, home):
                drop_issues.append(f'{agent} 源目录仍在，消息从 {previous[agent]} 条降到 0 条')
        except Exception as exc:
            error = _privacy.redact_text(f'{type(exc).__name__}: {exc}')
            check.update(status='error', error=error)
            issues.append(f'{agent} 采集失败：{error}')
        print('%-14s msgs=%6d files=%d %s' % (agent, check['rows'], check['files_scanned'], check['status']))
    print(f'TOTAL {side} msgs:', len(candidates))
    if total >= 20 and len(candidates) * 10 < total * 7:
        drops = [f'{a} {n}→{checks.get(a, {}).get("rows", 0)}' for a, n in previous.items()
                 if checks.get(a, {}).get('rows', 0) < n]
        drop_issues.append(f'总条数从 {total} 降到 {len(candidates)}，下降超过 30%：' + '，'.join(drops))
    merge_hints = {}
    if merge:
        for agent in registry.known_agents():
            if ai_clean and not registry.get_agent_meta(agent)['has_ai']:
                continue
            check = checks[agent]
            prev, curr = previous.get(agent, 0), check.get('rows', 0)
            check['previous_rows'] = prev
            check['merged'] = True
            hint = ''
            if prev > 0 and (curr == 0 or curr * 10 < prev * 7):
                if curr == 0:
                    hint = f'{agent} 旧库有记录但本次归零（旧库 {prev} 条，本次 0 条），已保留旧记录'
                else:
                    hint = f'{agent} 旧库有记录但本次暴跌（旧库 {prev} 条，本次 {curr} 条，下降超过 30%），已合并保留旧记录'
                merge_hints[agent] = hint
            check['merge_hint'] = hint
            check['hint'] = hint
        aliases = common.load_msg_id_aliases(store, strict=True)
        to_write = _merge_corpus(old_rows, candidates, 'assistant' if ai_clean else 'user', aliases)
        merged_counts = Counter(registry.norm_agent(r.get('agent')) for r in to_write)
        for agent, check in checks.items():
            check['merge_kept'] = merged_counts.get(agent, 0)
        all_issues = list(issues)
        for hint in merge_hints.values():
            print(hint)
    else:
        to_write = candidates
        all_issues = issues + drop_issues
    health_path = out.with_name('ingest_health.json')
    report = _report(health_path)
    report[side] = checks
    summary = dict(previous=total, rows=len(candidates), issues=all_issues, forced=force)
    if merge:
        summary.update(merged=True, merged_rows=len(to_write), merge_hints=merge_hints,
                       warnings=list(merge_hints.values()))
    report[side + '_summary'] = summary
    common.atomic_write_json(health_path, report)
    for issue in all_issues:
        print(issue)
    if all_issues and not force:
        print('已停止覆盖，保留旧文件。确认接受本次结果后可用 --force。')
        return 2
    _privacy.ensure_layers_templates(out.parent, common.SKILL_DIR)
    if merge and (aliases or common.msg_id_aliases_path(store).exists()):
        # 先保存别名。如果写语料时中断，旧库仍可用原编号直接查询。
        common.save_msg_id_aliases(store, aliases)
    common.atomic_write_jsonl(out, to_write)
    if not ai_clean and out.name == 'corpus_all.jsonl':
        # 老版去重脚本仍读 corpus_all，新版原话导出使用与助手记录对应的文件名。
        common.atomic_write_jsonl(out.with_name('user_messages.jsonl'), to_write)
    if merge:
        print(f'已按 --merge 合并 {len(to_write)} 条（本次新提取 {len(candidates)} 条，保留旧库历史）。')
    return 0


ALL = bind_extractors(globals())


def main(argv=None):
    status = ingest(OUT, H, argv=argv)
    if not status:
        freshness_check()
    return status


if __name__ == '__main__':
    raise SystemExit(main())
