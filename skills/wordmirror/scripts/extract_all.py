"""按会话提取原话，用户和助手共用存档解析与写入检查。"""
import argparse
import datetime
import hashlib
import json
import os
import re
import sqlite3
import stat
import zipfile
from collections import Counter
from contextlib import closing
from pathlib import Path

import _common as common
import _privacy
import _registry as registry

H = os.path.expanduser('~')
BASE = common.BASE
# 单测可注入固定时区；None 时跟随 _common.LOCAL_TZ / 系统本地时区。
LOCAL_TZ = None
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
    """把时间戳或 ISO 时间统一换算到本地时区日期（YYYY-MM-DD），不再直接截前 10 位。"""
    tz = LOCAL_TZ if LOCAL_TZ is not None else common.LOCAL_TZ
    return common.local_date(ts, tz)


# ===== 网页版官方导出（ChatGPT / Claude）解析与安全读取 =====

_EXPORT_MAX_MEMBER = 200 * 1024 * 1024
_EXPORT_MAX_ENTRIES = 5000
_EXPORT_MAX_RATIO = 200


class ExportError(ValueError):
    """导出文件损坏、格式不符或存在安全风险。"""


def _safe_zip_name(name):
    norm = str(name or '').replace('\\', '/').strip()
    if not norm or norm.startswith('/') or '\x00' in norm:
        return None
    if re.match(r'^[A-Za-z]:', norm):
        return None
    parts = [part for part in norm.split('/') if part not in ('', '.')]
    if not parts or any(part == '..' for part in parts):
        return None
    return '/'.join(parts)


def _read_limited_stream(stream, limit):
    chunks, total = [], 0
    while True:
        chunk = stream.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise ExportError('导出文件过大，已拒绝读取')
        chunks.append(chunk)
    return b''.join(chunks)


def _load_export_payload(path):
    """只读加载导出 ZIP 或 conversations.json；ZIP 不解压到磁盘，拒绝路径穿越与异常压缩。"""
    path = Path(path)
    if path.suffix.lower() == '.zip':
        try:
            zf = zipfile.ZipFile(path)
        except (zipfile.BadZipFile, OSError) as exc:
            raise ExportError('压缩包损坏或无法读取') from exc
        with zf:
            infos = zf.infolist()
            if len(infos) > _EXPORT_MAX_ENTRIES:
                raise ExportError('压缩包文件数异常，已拒绝读取')
            candidates = []
            for info in infos:
                safe = _safe_zip_name(info.filename)
                if safe is None:
                    raise ExportError('压缩包内含不安全路径，已拒绝读取')
                mode = (info.external_attr >> 16) & 0o170000
                if mode == stat.S_IFLNK:
                    raise ExportError('压缩包内含链接文件，已拒绝读取')
                if info.file_size > _EXPORT_MAX_MEMBER:
                    raise ExportError('导出文件过大，已拒绝读取')
                if info.compress_size and info.file_size > 10 * 1024 * 1024 and \
                        info.file_size / max(info.compress_size, 1) > _EXPORT_MAX_RATIO:
                    raise ExportError('压缩包疑似异常压缩，已拒绝读取')
                if safe.lower().endswith('conversations.json'):
                    candidates.append((len(safe), safe, info))
            if not candidates:
                raise ExportError('压缩包里没有 conversations.json')
            _, _, info = min(candidates, key=lambda item: (item[0], item[1]))
            try:
                with zf.open(info) as stream:
                    raw = _read_limited_stream(stream, _EXPORT_MAX_MEMBER)
            except ExportError:
                raise
            except Exception as exc:
                raise ExportError('压缩包损坏或无法读取') from exc
    else:
        try:
            if path.stat().st_size > _EXPORT_MAX_MEMBER:
                raise ExportError('导出文件过大，已拒绝读取')
            raw = path.read_bytes()
        except ExportError:
            raise
        except OSError as exc:
            raise ExportError('导出文件无法读取') from exc
    try:
        value = json.loads(raw.decode('utf-8-sig'))
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ExportError('导出 JSON 格式损坏') from exc
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict):
        convs = value.get('conversations')
        if isinstance(convs, list):
            return [item for item in convs if isinstance(item, dict)]
        if 'mapping' in value or 'chat_messages' in value:
            return [value]
    raise ExportError('不是可识别的网页助手导出格式')


def _export_text(content, platform=None):
    """按平台只提取面向用户的文本块；Claude 只认 type=text，绝不拼入 thinking 内部推理。"""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        chunks = []
        for part in content:
            if isinstance(part, str):
                chunks.append(part)
            elif isinstance(part, dict):
                ptype = part.get('type')
                if platform == 'claude':
                    if ptype != 'text':
                        continue
                elif ptype in ('thinking', 'reasoning', 'tool_use', 'tool_call', 'function_call', 'function_calls'):
                    continue
                text = part.get('text')
                if isinstance(text, str):
                    chunks.append(text)
        return '\n'.join(chunks)
    if isinstance(content, dict):
        ctype = content.get('type')
        if platform == 'claude':
            if ctype is not None and ctype != 'text':
                return ''
        elif ctype in ('thinking', 'reasoning', 'tool_use', 'tool_call', 'function_call', 'function_calls'):
            return ''
        parts = content.get('parts')
        if isinstance(parts, list):
            text = _export_text(parts, platform)
            if text:
                return text
        for key in ('text', 'content'):
            value = content.get(key)
            if isinstance(value, str):
                return value
            if isinstance(value, list):
                text = _export_text(value, platform)
                if text:
                    return text
    return ''


class _ConversationSkipped(ValueError):
    """单条导出会话本身无法安全采用（例如缺少 current_node 且分支并列）。"""


def _export_timestamp_sort_key(ts):
    """把数字/ISO/缺失时间统一成可比较的数值时间戳，避免 str 与 int 直接比较崩溃。"""
    if isinstance(ts, bool) or ts is None:
        return 0.0
    if isinstance(ts, (int, float)):
        value = float(ts)
        if value > 1e12:
            value /= 1000.0
        return value if value == value else 0.0
    parsed = common.parse_local_time(ts)
    if parsed is None:
        return 0.0
    try:
        return parsed.timestamp()
    except (OverflowError, OSError, ValueError):
        return 0.0


def _chatgpt_leaf_path(mapping):
    """缺少 current_node 时只在存在唯一线性叶子路径时返回节点序列；并列分支返回 None 和原因。"""
    nodes = {nid: node for nid, node in mapping.items()
             if isinstance(nid, str) and isinstance(node, dict)}
    parent_of, children = {}, {}
    for nid, node in nodes.items():
        parent = node.get('parent')
        if isinstance(parent, str) and parent in nodes:
            parent_of[nid] = parent
            children.setdefault(parent, []).append(nid)
    leaves = [nid for nid in nodes if not children.get(nid)]
    if len(leaves) != 1:
        return None, '缺少 current_node 且存在 %d 条并列分支，无法确定主线，已跳过该会话' % len(leaves)
    path, seen, cur = [], set(), leaves[0]
    while cur in nodes and cur not in seen:
        seen.add(cur)
        path.append(nodes[cur])
        cur = parent_of.get(cur)
    path.reverse()
    return path, ''


def _conversation_messages(conv, platform):
    """返回 [(turn_seq, role, ts, text, inferred_date), ...]；缺消息时间时 ts 留空并给推断日期。"""
    if platform == 'chatgpt':
        mapping = conv.get('mapping')
        if not isinstance(mapping, dict):
            return None
        current = conv.get('current_node')
        if isinstance(current, str) and current in mapping:
            path_nodes, seen, node_id = [], set(), current
            while isinstance(node_id, str) and node_id in mapping and node_id not in seen:
                seen.add(node_id)
                node = mapping[node_id]
                if not isinstance(node, dict):
                    break
                path_nodes.append(node)
                node_id = node.get('parent')
            path_nodes.reverse()
        else:
            path_nodes, reason = _chatgpt_leaf_path(mapping)
            if path_nodes is None:
                raise _ConversationSkipped(reason)
        conv_ts = conv.get('create_time')
        conv_date = d2s(conv_ts) if conv_ts not in (None, '') else ''
        result = []
        for idx, node in enumerate(path_nodes, 1):
            msg = node.get('message')
            if not isinstance(msg, dict):
                continue
            author = msg.get('author') if isinstance(msg.get('author'), dict) else {}
            role = str(author.get('role') or msg.get('role') or '').lower()
            if role not in ('user', 'assistant') or author.get('name') == 'system':
                continue
            content = msg.get('content')
            if isinstance(content, dict) and content.get('content_type') in ('user_editable_context', 'system_error'):
                continue
            text = _export_text(content, 'chatgpt')
            if not text.strip():
                continue
            ts = msg.get('create_time')
            fallback = None
            if ts in (None, ''):
                ts = None
                fallback = conv_date
            result.append((idx, role, ts, text, fallback))
        return result
    chat = conv.get('chat_messages')
    if not isinstance(chat, list):
        return None
    conv_ts = conv.get('created_at') or conv.get('create_time')
    conv_date = d2s(conv_ts) if conv_ts not in (None, '') else ''
    result = []
    for idx, msg in enumerate(chat, 1):
        if not isinstance(msg, dict):
            continue
        sender = str(msg.get('sender') or msg.get('role') or '').lower()
        if sender in ('human', 'user'):
            role = 'user'
        elif sender in ('assistant', 'ai'):
            role = 'assistant'
        else:
            continue
        content = msg.get('content')
        if isinstance(content, (list, dict)):
            text = _export_text(content, 'claude')
        else:
            text = msg.get('text') if isinstance(msg.get('text'), str) else ''
            if not text.strip():
                text = _export_text(content, 'claude')
        if not text.strip():
            continue
        ts = msg.get('created_at') or msg.get('create_time')
        fallback = None
        if ts in (None, ''):
            ts = None
            fallback = conv_date
        result.append((idx, role, ts, text, fallback))
    return result


def _export_conversations(path, platform, skips=None):
    """返回该平台可解析的对话序列；合法但属于另一平台的导出返回空列表。"""
    payload = _load_export_payload(path)
    matched, other, skipped_any = [], False, False
    for conv in payload:
        try:
            messages = _conversation_messages(conv, platform)
        except _ConversationSkipped as exc:
            skipped_any = True
            if skips is not None:
                skips.append(str(exc))
            continue
        if messages is None:
            if platform == 'chatgpt' and isinstance(conv.get('chat_messages'), list):
                other = True
            elif platform == 'claude' and isinstance(conv.get('mapping'), dict):
                other = True
            continue
        if messages:
            matched.append((conv, messages))
    if not matched and other:
        return []
    if not matched and payload and not skipped_any:
        raise ExportError('不是可识别的网页助手导出格式')
    return matched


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
        self.health = dict(status='skipped', files_scanned=0, files_found=0, rows=0, bad_lines=0, error='',
                           skipped_files=0, skipped_conversations=0, skip_reasons={}, first_date='', last_date='')

    def _skip_file(self, reason):
        self.health['skipped_files'] += 1
        reasons = self.health.setdefault('skip_reasons', {})
        reasons[reason] = reasons.get(reason, 0) + 1

    def _skip_conversation(self, reason):
        self.health['skipped_conversations'] = self.health.get('skipped_conversations', 0) + 1
        reasons = self.health.setdefault('skip_reasons', {})
        reasons[reason] = reasons.get(reason, 0) + 1

    def _note_date(self, date):
        if not date:
            return
        if not self.health.get('first_date') or date < self.health['first_date']:
            self.health['first_date'] = date
        if not self.health.get('last_date') or date > self.health['last_date']:
            self.health['last_date'] = date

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
        kind = registry.get_agent_meta(self.agent)['kind']
        if kind == 'web_notes':
            self.health.update(status='skipped', note='网页助手补充文档只作写信参考，不写入原话语料')
            return
        files = registry.source_files(self.agent, self.home)
        self.health['files_found'] = len(files)
        for path in files:
            if self.ai and self.agent == 'claude-code' and (
                    path.parent == self.home / '.claude' or path.name == 'history.jsonl'):
                continue
            self.health['files_scanned'] += 1
            self.path = path
            self._source_name = path.name
            try:
                self.mtime = d2s(path.stat().st_mtime)
            except OSError:
                self._skip_file('文件无法读取')
                continue
            source = hashlib.sha256(str(path).encode()).hexdigest()[:16] + ''.join(path.suffixes)
            if kind == 'export':
                try:
                    yield from self.messages(self.export_events(path), source)
                except Exception:
                    self._skip_file('格式损坏或无法读取')
            elif kind == 'sqlite':
                try:
                    with closing(sqlite3.connect(path.as_uri() + '?mode=ro', uri=True)) as db:
                        yield from self.messages(self.database(db), source)
                except sqlite3.OperationalError:
                    raise
                except sqlite3.DatabaseError:
                    self._skip_file('数据库损坏或无法读取')
            elif kind == 'zstd':
                try:
                    import zstandard  # noqa: F401
                except ImportError:
                    self._skip_file('缺少 zstandard 依赖')
                    continue
                try:
                    yield from self.messages(self.dsh(), source)
                except ImportError:
                    self._skip_file('缺少 zstandard 依赖')
                except Exception:
                    self._skip_file('格式损坏或无法读取')
            elif kind == 'jsonl' and path.suffix == '.zst':
                try:
                    import zstandard
                except ImportError:
                    self._skip_file('缺少 zstandard 依赖')
                    continue
                try:
                    with zstandard.open(path, 'rt', encoding='utf-8', errors='replace') as stream:
                        yield from self.messages(self.events(stream), source)
                except Exception:
                    self._skip_file('格式损坏或无法读取')
            else:
                try:
                    with path.open(encoding='utf-8-sig', errors='replace') as stream:
                        events = self.catpaw(stream) if kind == 'txt' else self.events(stream)
                        yield from self.messages(events, source)
                except (OSError, UnicodeError):
                    self._skip_file('文件无法读取')
        if self.health['files_scanned']:
            self.health['status'] = 'ok' if self.health['rows'] else 'empty'

    def export_events(self, path):
        platform = 'chatgpt' if self.agent == 'chatgpt-export' else 'claude'
        skips = []
        try:
            conversations = _export_conversations(path, platform, skips=skips)
        except ExportError as exc:
            self._skip_file(str(exc))
            return
        except (OSError, ValueError, RecursionError, zipfile.BadZipFile):
            self._skip_file('格式损坏或无法读取')
            return
        for reason in skips:
            self._skip_conversation(reason)
        seen = getattr(self, '_export_seen', None)
        if seen is None:
            seen = self._export_seen = set()
        for conv, messages in conversations:
            title = str(conv.get('title') or conv.get('name') or '').strip()
            sid = str(conv.get('conversation_id') or conv.get('id') or conv.get('uuid') or '').strip()
            if not sid:
                first = next((m[3] for m in messages if m[2] is not None), messages[0][3] if messages else '')
                stamp = str(conv.get('create_time') or conv.get('created_at') or '')
                sid = 'export-' + hashlib.sha256((title + stamp + first).encode('utf-8')).hexdigest()[:16]
            proj = title or platform
            extra = {'title': title, 'export_format': platform}
            for turn_seq, role, ts, text, fallback in messages:
                if role != self.role:
                    continue
                key = (sid, turn_seq, str(ts), ' '.join(text.split()))
                if key in seen:
                    continue
                seen.add(key)
                yield sid, proj, ts, text, fallback, turn_seq, extra

    def messages(self, events, source):
        for event in events:
            if len(event) >= 7:
                sid, proj, ts, text, fallback, turn_seq, extra = event[:7]
            elif len(event) == 6:
                sid, proj, ts, text, fallback, turn_seq = event
                extra = None
            else:
                sid, proj, ts, text, fallback = event
                turn_seq, extra = None, None
            if not isinstance(text, str):
                continue
            msg = self.clean(text)
            # AI 短回复（如“可以”“同意”）是对话锚点，只过滤空文本/系统噪音，不再按字数一刀切。
            if not msg or len(msg) < (1 if self.ai else 2):
                continue
            date = d2s(ts)
            if date:
                confidence = 'exact'
            elif fallback is not None:
                confidence = 'inferred'
            else:
                confidence = 'file_mtime'
            date = date or (fallback if fallback is not None else '') or self.mtime
            self.seq[sid] += 1
            seq = self.seq[sid]
            mid = common.make_msg_id(self.agent, self.role, date, sid, seq, msg)
            self.health['rows'] += 1
            self._note_date(date)
            row = dict(agent=self.agent, date=date, proj=proj, sid=sid, msg=msg, msg_id=mid,
                       seq=seq, ts=ts, date_confidence=confidence, source_file=source)
            source_name = getattr(self, '_source_name', '')
            if source_name:
                row['source_name'] = source_name
            if isinstance(extra, dict):
                for key, value in extra.items():
                    if key not in row:
                        row[key] = value
            if turn_seq is not None:
                # turn_seq 只表示单个源文件/单次导出对话内的事件顺序，不跨文件拼接。
                row['turn_seq'] = turn_seq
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
        seen_codex_turns = set()
        codex_state = {'assistant_seen': False}

        def codex_turn_reset():
            # 新的一轮开始或上一轮结束：清空同轮去重集合，下一轮再次出现的相同短答正常保留。
            seen_codex_turns.clear()
            codex_state['assistant_seen'] = False

        def codex_turn_seen(text):
            # 同一轮里 event_msg 与 response_item 可能各输出一份相同正文（时间可能差几毫秒），只记一次。
            key = (self.role, ' '.join(str(text or '').split()))
            if key in seen_codex_turns:
                return True
            seen_codex_turns.add(key)
            return False

        for line_no, line in enumerate(stream, 1):
            if not line.strip():
                continue
            base = line_no * 1000
            o = self.parse(line)
            kind, ts = o.get('type'), o.get('timestamp')
            if agent == 'codex':
                p = o.get('payload') or {}
                ptype = p.get('type')
                if kind == 'session_meta':
                    sid, proj = p.get('id') or sid, p.get('cwd')
                elif kind == 'event_msg' and ptype in ('task_started', 'task_complete'):
                    codex_turn_reset()
                else:
                    is_event = kind == 'event_msg'
                    is_user_event = ((is_event and ptype == 'user_message') or
                                     (kind == 'response_item' and ptype == 'message' and p.get('role') == 'user'))
                    is_assistant_event = ((is_event and ptype == 'agent_message') or
                                          (kind == 'response_item' and ptype == 'message'
                                           and p.get('role') == 'assistant'))
                    text = None
                    if is_event and ptype in ('user_message', 'agent_message'):
                        text = p.get('message')
                    elif is_assistant_event or is_user_event:
                        parts = [c.get('text', '') for c in p.get('content', [])
                                 if isinstance(c, dict) and c.get('type', 'text') in ('text', 'output_text', 'input_text')
                                 and isinstance(c.get('text'), str)]
                        text = ' '.join(parts)
                    if is_user_event:
                        normalized = ' '.join(str(text or '').split())
                        if codex_state['assistant_seen'] or (
                                codex_state.get('last_user_kind') == kind
                                and codex_state.get('last_user_text') == normalized):
                            # 用户再次发言开启新一轮（或同一种表示的连续用户消息）：清空上一轮去重集合。
                            codex_turn_reset()
                        codex_state['last_user_kind'] = kind
                        codex_state['last_user_text'] = normalized
                    if self.ai:
                        should_emit = ((is_event and ptype == 'agent_message') or
                                       (kind == 'response_item' and ptype == 'message'
                                        and p.get('role') == 'assistant'))
                    else:
                        should_emit = is_user_event
                    if should_emit and not codex_turn_seen(text):
                        yield sid, proj, ts, text, None, base
                    if is_assistant_event:
                        codex_state['assistant_seen'] = True
            elif agent == 'claude-code' and (path.parent == self.home / '.claude' or path.name == 'history.jsonl'):
                yield o.get('sessionId', ''), o.get('project', ''), ts, _history(o, self.home), None, base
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
                for part_no, text in enumerate(parts):
                    yield sid, project, ts, text, None, base + part_no
            elif agent == 'workbuddy' and kind == 'message' and o.get('role') == self.role:
                if self.ai and o.get('status') == 'incomplete':
                    continue
                text = '\n'.join(p['text'] for p in o.get('content', [])
                                 if isinstance(p, dict) and isinstance(p.get('text'), str))
                if not self.ai:
                    text = re.sub(r'<(system-reminder|cb_summary|previous_assistant_message).*?</\1>', ' ', text, flags=re.S)
                    text = re.sub(r'</?user_query>', '', text)
                yield sid, proj, ts, text, None, base
            elif agent == 'atomcode':
                messages = o.get('messages', [])
                if not isinstance(messages, list):
                    continue
                for msg_no, msg in enumerate(messages):
                    if isinstance(msg, dict) and str(msg.get('role')).lower() == self.role:
                        content = msg.get('content')
                        if isinstance(content, dict):
                            yield sid, proj, msg.get('timestamp', ts), content.get('Text'), d2s(sid), base + msg_no
            elif agent == 'grok' and o.get('src') == 'shell':
                ctx = o.get('ctx')
                if isinstance(ctx, dict) and ctx.get('prompt_text'):
                    yield str(o.get('sid', '')), 'grok', o.get('ts'), str(ctx['prompt_text']), None, base
            elif agent == 'antigravity':
                text = o.get('content')
                if self.ai and kind in ('PLANNER_RESPONSE', 'MODEL_FINAL', 'FINAL_RESPONSE', 'AGENT_RESPONSE', 'MODEL_RESPONSE'):
                    yield sid, proj, o.get('created_at'), text, None, base
                elif not self.ai and kind == 'USER_INPUT' and isinstance(text, str):
                    text = re.sub(r'^<USER_REQUEST>\s*', '', text).split('</USER_REQUEST>')[0]
                    yield sid, proj, o.get('created_at'), text, None, base

    def catpaw(self, stream):
        proj = self.path.parents[2].name.split('--', 1)[-1]
        sid = self.path.parents[1].name
        buf, active, block_no = [], False, 0
        for line in stream:
            s = line.strip()
            if s in ('user:', 'assistant:') or s.startswith(('[Thinking]', '[Tool call]', '[Tool result]')):
                if buf:
                    yield sid, proj, None, '\n'.join(buf), None, block_no * 1000
                buf, active = [], s == self.role + ':'
                block_no += 1
            elif active:
                if self.ai:
                    buf.append(line.rstrip('\n'))
                else:
                    text = re.sub(r'^<user_query>|</user_query>$', '', s).strip()
                    if text:
                        buf.append(text)
        if buf:
            yield sid, proj, None, '\n'.join(buf), None, block_no * 1000

    def dsh(self):
        import zstandard
        sid, proj = self.path.parent.name, self.path.parents[1].name.strip('-')
        steps = {}
        with zstandard.open(self.path, 'rt', encoding='utf-8', errors='replace') as stream:
            for line_no, line in enumerate(stream, 1):
                base = line_no * 1000
                o = self.parse(line)
                data = o.get('data') or {}
                if o.get('type') == 'session' and o.get('cwd'):
                    proj = Path(o['cwd']).name
                elif not self.ai and o.get('type') == 'user/message':
                    yield sid, proj, o.get('time'), '\n'.join(_texts(data.get('content'))), None, base
                elif self.ai and o.get('type') == 'text-chunks':
                    key = data.get('turn'), data.get('step')
                    step = steps.setdefault(key, dict(texts=[], ts=None, turn_seq=base))
                    step['ts'] = step['ts'] or o.get('time0') or o.get('time')
                    step['texts'].extend(x for x in data.get('texts') or [] if isinstance(x, str))
        for step in steps.values():
            yield sid, proj, step['ts'], ''.join(step['texts']), None, step.get('turn_seq')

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
            for part_no, (mid, sid, ts, raw) in enumerate(db.execute(query), 1):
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
                    yield sid, projects.get(sid, (sid or '')[:8]), created, text, None, part_no * 1000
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
                    yield sid, projects.get(sid, ''), ts, text, None, pos * 1000
        elif self.agent == 'devin-gui':
            sid, proj, last_date = self.path.stem, '', ''
            for row_no, (kind, payload) in enumerate(
                    db.execute('select kind, payload from messages order by position'), 1):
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
                yield sid, proj or sid[:8], ts, '\n'.join(texts), last_date, row_no * 1000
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
            bubbles.append((sid, projects.get(sid, sid[:8]), o.get('createdAt'), text, None, key))
        ordered = sorted(bubbles, key=lambda row: (str(row[2] or ''), row[5]))
        for pos, row in enumerate(ordered, 1):
            yield row[0], row[1], row[2], row[3], row[4], pos * 1000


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
        meta = registry.get_agent_meta(agent)
        if meta.get('kind') == 'web_notes':
            continue
        if ai_clean and not meta['has_ai']:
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
    report = _report(Path(OUT).with_name('ingest_health.json'))
    last_run = report.get('last_run') if isinstance(report.get('last_run'), dict) else {}
    if last_run.get('supplemental_only'):
        print('新鲜度对账：这次只检查了补充文档来源，未改动原话语料。')
        return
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
    health = report.get('user', {})
    summary = report.get('user_summary') or {}
    selected = summary.get('selected_sources') if isinstance(summary.get('selected_sources'), list) else None
    if selected:
        names = [registry.norm_agent(a) for a in selected
                 if registry.get_agent_meta(registry.norm_agent(a)).get('kind') != 'web_notes']
        names = [a for a in names if a in registry.AGENT_PATTERNS]
        if not names:
            print('新鲜度对账：所选来源只含补充文档，没有原话需要核对。')
            return
        # 只探测白名单里的来源，绝不先跑全量 detector 扫描未选来源。
        detected = {a: dict(registry.get_agent_meta(a), files=registry.source_files(a, H))
                    for a in names}
        latest = {a: d for a, d in latest.items() if a in set(names)}
    else:
        detected = {a: m for a, m in registry.detect_all_agents(H).items()
                    if registry.get_agent_meta(a).get('kind') != 'web_notes'}
    warnings = []
    for agent, meta in detected.items():
        check = health.get(agent, {})
        files = meta['files']
        if not files and not check.get('rows') and check.get('status') != 'error' and agent not in latest:
            continue
        if (not files or not latest.get(agent) or check.get('status') != 'ok' or not check.get('rows')
                or check.get('files_scanned') != len(files) or check.get('bad_lines')
                or check.get('skipped_files')):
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
    if corpus is not None and not corpus and users:
        # corpus_all.jsonl 存在但为空：回退到同目录旧的 user_messages.jsonl，避免误判分歧或丢历史。
        corpus = None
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


def _old_rows_for(out, ai_clean, merge):
    """读取旧语料：--merge 走兼容合并读取；普通采集在 corpus_all.jsonl 不存在或为空时回退 user_messages.jsonl。"""
    if merge:
        return _old_corpus(out, ai_clean), 0
    rows, bad = common.read_jsonl(out)
    if not ai_clean and out.name == 'corpus_all.jsonl' and not rows:
        legacy = out.with_name('user_messages.jsonl')
        if legacy.exists():
            legacy_rows, legacy_bad = common.read_jsonl(legacy)
            if legacy_rows:
                return legacy_rows, legacy_bad
    return rows, bad


def _timeline(row):
    seq = str(row.get('seq'))
    return (common.effective_local_date(row) or row.get('date') or '',
            common.sortable_timestamp(row), int(seq) if seq.isdecimal() else 0)


def _merge_corpus(old_rows, new_rows, role, aliases=None, *, keep_old_only=True):
    """按精确身份对齐新旧记录；旧编号优先，旧记录缺精确时间时只在唯一匹配时合并。"""
    aliases = {} if aliases is None else aliases
    entries, exact_map, fallback_rows = [], {}, {}
    seqno = 0

    def record(entry, row, is_old, order):
        mid = row.get('msg_id')
        if isinstance(mid, str) and mid:
            entry['ids'].append((order, is_old, mid))
        if is_old:
            if not entry['seen_new']:
                entry['row'] = dict(row)
        else:
            entry['row'] = dict(row)
            entry['seen_new'] = True
        entry['order'] = min(entry.get('order', order), order)

    for is_old, rows in ((True, old_rows), (False, new_rows)):
        batch = [row for row in rows if isinstance(row, dict)]
        # 新旧两侧分别按批内出现顺序编号：同时间戳多轮真答各自保留，源文件补入更早记录也不串号。
        exact_keys = common.batch_exact_identities(batch)
        for row, exact in zip(batch, exact_keys):
            seqno += 1
            if exact is not None:
                entry = exact_map.get(exact)
                if entry is None:
                    entry = {'row': dict(row), 'ids': [], 'seen_new': False,
                             'exact': exact, 'order': seqno}
                    exact_map[exact] = entry
                    entries.append(entry)
                record(entry, row, is_old, seqno)
            else:
                fallback_rows.setdefault(common.fallback_identity(row), []).append((seqno, row, is_old))

    precise_by_fallback = {}
    for entry in entries:
        if entry.get('exact') is not None:
            precise_by_fallback.setdefault(common.fallback_identity(entry['row']), []).append(entry)

    for fb, items in fallback_rows.items():
        precise = precise_by_fallback.get(fb, [])
        if len(precise) == 1:
            # 旧记录缺精确时间：仅在同一天/同会话/同正文只有唯一精确记录时并入。
            target = precise[0]
            for order, row, is_old in items:
                record(target, row, is_old, order)
            continue
        # 没有精确记录（旧库重复副本）或多条精确记录无法判定归属时，旧记录自己保留一份，
        # 只合并缺时间记录之间的重复副本，不与不同时间的记录互相吞并。
        first_order, first_row, _ = items[0]
        entry = {'row': dict(first_row), 'ids': [], 'seen_new': False,
                 'exact': None, 'order': first_order}
        entries.append(entry)
        for order, row, is_old in items:
            record(entry, row, is_old, order)

    if not keep_old_only:
        entries = [entry for entry in entries if entry['seen_new']]

    def choose_primary(entry):
        old_ids = sorted((order, mid) for order, is_old, mid in entry['ids'] if is_old)
        new_ids = sorted((order, mid) for order, is_old, mid in entry['ids'] if not is_old)
        for _, mid in old_ids:
            if mid and mid not in used:
                return mid
        for _, mid in new_ids:
            if mid and mid not in aliases and mid not in used:
                return mid
        row = entry['row']
        agent = registry.norm_agent(row.get('agent') or row.get('source'))
        date = row.get('date') or ''
        sid = row.get('sid') or ''
        n = 0
        while True:
            n += 1
            mid = common.make_msg_id(agent, role, date, sid, n, row.get('msg') or '')
            if mid not in used and mid not in aliases:
                return mid

    used = set()
    primaries = {}
    # 先给有旧编号的条目定主编号，再处理只有新采集结果的条目，避免新旧编号互相占位。
    for entry in entries:
        if any(is_old and mid for _, is_old, mid in entry['ids']):
            primary = choose_primary(entry)
            if primary and primary not in used:
                primaries[id(entry)] = primary
                used.add(primary)
    for entry in entries:
        if id(entry) in primaries:
            continue
        primary = choose_primary(entry)
        primaries[id(entry)] = primary
        used.add(primary)

    result = []
    for entry in entries:
        primary = primaries[id(entry)]
        for _, is_old, mid in entry['ids']:
            if mid and mid != primary:
                # 新采集的临时编号不能覆盖一条历史保留别名（例如 partial merge 的预留编号）。
                if not is_old and mid in aliases and aliases.get(mid) != primary:
                    continue
                aliases[mid] = primary
        row = dict(entry['row'], msg_id=primary)
        if role == 'user':
            row['msg_fp'] = common.message_fingerprint(row)
        result.append(row)
    result.sort(key=_timeline)
    # 只补录部分会话时，新旧记录可能都从第 1 轮开始。按时间修正重号，不改变原话编号。
    last = Counter()
    for row in result:
        session = registry.norm_agent(row.get('agent')), row.get('sid') or ''
        if str(row.get('seq')).isdecimal():
            row['seq'] = max(last[session] + 1, int(row['seq']))
            last[session] = row['seq']
    return result


def parse_sources(raw):
    """解析 --sources 白名单：逗号分隔、大小写和别名归一；未知来源直接报错。"""
    if raw is None:
        return None
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError('--sources 不能为空，请用逗号分隔来源名，例如 codex,claude-code,chatgpt-export。')
    valid = list(registry.known_agents())
    selected, unknown = [], []
    for part in re.split(r'[,，]', raw.strip()):
        part = part.strip()
        if not part:
            continue
        name = registry.norm_agent(part)
        if name not in registry.AGENT_PATTERNS:
            unknown.append(part)
        elif name not in selected:
            selected.append(name)
    if unknown:
        raise ValueError('未知来源：%s。可选来源：%s。' % ('、'.join(unknown), '、'.join(valid)))
    if not selected:
        raise ValueError('--sources 至少需要一个来源名，可选：' + '、'.join(valid))
    return selected


def ingest(out, home, ai_clean=None, argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('--force', action='store_true', help='即使采集异常或数量骤降也替换旧文件')
    parser.add_argument('--merge', action='store_true',
                        help='与已有语料按 (agent, date, sid, 正文) 去重合并，保留本机已清缓存的历史记录')
    parser.add_argument('--sources', help='只扫描指定来源，逗号分隔（如 codex,claude-code,chatgpt-export）；不传则全量探测')
    args = parser.parse_args(argv)
    try:
        selected = parse_sources(args.sources)
        with common.merge_lock(Path(out).parent):
            return _ingest(Path(out), home, ai_clean, args.force, args.merge, selected)
    except (ValueError, OSError) as exc:
        print(f'采集停止：{exc}')
        return 2


def _merge_skip_reasons(checks):
    reasons = {}
    for check in checks.values():
        for reason, count in (check.get('skip_reasons') or {}).items():
            reasons[reason] = reasons.get(reason, 0) + count
    return reasons


def _ingest(out, home, ai_clean, force, merge, selected=None):
    side = 'ai' if ai_clean else 'user'
    store = out.parent.parent
    explicit_sources = selected is not None
    selected_set = set(selected) if explicit_sources else set(registry.known_agents())
    scan_order = [a for a in registry.known_agents() if a in selected_set]
    message_sources = [a for a in scan_order
                       if registry.get_agent_meta(a).get('kind') != 'web_notes'
                       and (not ai_clean or registry.get_agent_meta(a)['has_ai'])]

    # 只选补充文档（web-notes）或该类消息不适用时，不读旧语料、不动原话文件，也不覆盖其他来源体检。
    if explicit_sources and not message_sources:
        checks = {}
        for agent in scan_order:
            meta = registry.get_agent_meta(agent)
            if meta.get('kind') == 'web_notes':
                check = dict(status='skipped', files_scanned=0, files_found=0, rows=0, bad_lines=0,
                             error='', skipped_files=0, skipped_conversations=0, skip_reasons={},
                             first_date='', last_date='',
                             note='网页助手补充文档只作写信参考，不写入原话语料')
            else:
                check = dict(status='skipped', files_scanned=0, files_found=0, rows=0, bad_lines=0,
                             error='', skipped_files=0, skipped_conversations=0, skip_reasons={},
                             first_date='', last_date='', note='这类来源不产生所选侧的消息')
            checks[agent] = check
            print('%-14s msgs=%6d files=%d %s' % (agent, 0, 0, check['status']))
        health_path = out.with_name('ingest_health.json')
        report = _report(health_path)
        side_checks = report.get(side) if isinstance(report.get(side), dict) else {}
        side_checks.update(checks)
        report[side] = side_checks
        report['last_run'] = {'side': side, 'sources': scan_order, 'supplemental_only': True}
        common.atomic_write_json(health_path, report)
        print('所选来源只含补充文档或不产生这类消息，已保留现有语料文件不动。')
        return 0

    old_raw, bad = _old_rows_for(out, ai_clean, merge)
    old_rows = [r for r in old_raw if isinstance(r, dict)]
    previous = Counter(registry.norm_agent(r.get('agent')) for r in old_rows)
    total = len(old_raw) + bad
    del old_raw
    candidates, checks, issues, drop_issues = [], {}, [], []
    for agent in scan_order:
        meta = registry.get_agent_meta(agent)
        reader = SessionReader(agent, home, ai_clean)
        check = checks[agent] = reader.health
        if meta.get('kind') == 'web_notes':
            check.update(status='skipped', note='网页助手补充文档只作写信参考，不写入原话语料')
            print('%-14s msgs=%6d files=%d %s' % (agent, 0, 0, check['status']))
            continue
        if ai_clean and not meta['has_ai']:
            print('%-14s msgs=%6d files=%d %s' % (agent, 0, 0, check['status']))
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
    selected_previous = sum(previous.get(a, 0) for a in message_sources)
    guard_previous = selected_previous if explicit_sources else total
    if guard_previous >= 20 and len(candidates) * 10 < guard_previous * 7:
        drops = [f'{a} {previous.get(a, 0)}→{checks.get(a, {}).get("rows", 0)}'
                 for a in message_sources if checks.get(a, {}).get('rows', 0) < previous.get(a, 0)]
        label = '所选来源总条数' if explicit_sources else '总条数'
        drop_issues.append(f'{label}从 {guard_previous} 降到 {len(candidates)}，下降超过 30%：' + '，'.join(drops))
    merge_hints = {}
    aliases = common.load_msg_id_aliases(store, strict=True)
    role = 'assistant' if ai_clean else 'user'
    if merge:
        for agent in message_sources:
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
        to_write = _merge_corpus(old_rows, candidates, role, aliases, keep_old_only=True)
        merged_counts = Counter(registry.norm_agent(r.get('agent')) for r in to_write)
        for agent, check in checks.items():
            check['merge_kept'] = merged_counts.get(agent, 0)
        all_issues = list(issues)
        for hint in merge_hints.values():
            print(hint)
    else:
        if explicit_sources:
            selected_agents = set(message_sources)
            old_selected = [r for r in old_rows if registry.norm_agent(r.get('agent')) in selected_agents]
            preserved = [r for r in old_rows if registry.norm_agent(r.get('agent')) not in selected_agents]
            aligned = _merge_corpus(old_selected, candidates, role, aliases, keep_old_only=False)
            to_write = sorted(preserved + aligned, key=_timeline)
        else:
            to_write = _merge_corpus(old_rows, candidates, role, aliases, keep_old_only=False)
        all_issues = issues + drop_issues
    valid_ids = {row.get('msg_id') for row in to_write
                 if isinstance(row.get('msg_id'), str) and row.get('msg_id')}
    # 原话与 AI 回复共用一张别名表；校验别名时要把另一侧当前已存在的编号也算作有效目标。
    other_names = ('user_messages.jsonl', 'corpus_all.jsonl') if ai_clean else ('ai_messages.jsonl',)
    for name in other_names:
        other_path = out.with_name(name)
        if other_path.is_file():
            other_rows, _ = common.read_jsonl(other_path)
            valid_ids.update(row.get('msg_id') for row in other_rows
                             if isinstance(row, dict) and isinstance(row.get('msg_id'), str)
                             and row.get('msg_id'))
    aliases = common.compress_msg_id_aliases(aliases, valid_ids)
    health_path = out.with_name('ingest_health.json')
    report = _report(health_path)
    report[side] = checks
    report['last_run'] = {'side': side, 'sources': scan_order, 'supplemental_only': False}
    summary = dict(previous=guard_previous, rows=len(candidates), issues=all_issues, forced=force,
                   sources=scan_order, selected_sources=selected if explicit_sources else None,
                   files_found=sum(c.get('files_found', 0) for c in checks.values()),
                   skipped_files=sum(c.get('skipped_files', 0) for c in checks.values()),
                   skipped_conversations=sum(c.get('skipped_conversations', 0) for c in checks.values()),
                   skip_reasons=_merge_skip_reasons(checks),
                   source_dates={a: {'first': c.get('first_date', ''), 'last': c.get('last_date', ''),
                                     'rows': c.get('rows', 0), 'files_found': c.get('files_found', 0),
                                     'skipped_files': c.get('skipped_files', 0),
                                     'skip_reasons': c.get('skip_reasons') or {}}
                                 for a, c in checks.items()})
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
    alias_path = common.msg_id_aliases_path(store)
    if aliases or alias_path.exists():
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
