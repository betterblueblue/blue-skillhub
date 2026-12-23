"""工具名称、支持范围与存档位置。"""
import os
import re
import zipfile
from pathlib import Path

AGENT_ALIASES = {
    'claudecode': 'claude-code', 'claude': 'claude-code',
    'googleantigravity': 'antigravity', 'deepseekharness': 'dsh',
    'devincli': 'devin-cli', 'devingui': 'devin-gui',
    'chatgptexport': 'chatgpt-export', 'chatgpt': 'chatgpt-export', 'openai': 'chatgpt-export',
    'claudeexport': 'claude-export', 'claudeai': 'claude-export', 'claudeweb': 'claude-export',
    'webnotes': 'web-notes', 'webnote': 'web-notes',
}

# 页面展示名（与 render.AGENT_NAMES 同口径；新导入来源也给出可读名称）。
AGENT_DISPLAY_NAMES = {
    'codex': 'Codex', 'claude-code': 'Claude Code', 'qwen': 'Qwen', 'workbuddy': 'WorkBuddy',
    'pi': 'Pi', 'atomcode': 'AtomCode', 'antigravity': 'Google Antigravity', 'zcode': 'zcode',
    'grok': 'Grok', 'cursor': 'Cursor', 'catpaw': 'CatPaw', 'dsh': 'DeepSeek Harness',
    'devin-cli': 'Devin CLI', 'devin-gui': 'Devin GUI',
    'chatgpt-export': 'ChatGPT 官方导出', 'claude-export': 'Claude 网页导出',
    'web-notes': '网页助手补充记录',
}


def display_name(name):
    key = norm_agent(name)
    return AGENT_DISPLAY_NAMES.get(key, name or key)


def _meta(how, *patterns, kind='jsonl', level='stable', has_ai=True):
    return dict(how=how, patterns=patterns, kind=kind, level=level, has_ai=has_ai)


AGENT_PATTERNS = {
    'codex': _meta('按年/月/日分层的 rollout 文件',
                   '.codex/sessions/*/*/*/*.jsonl',
                   '.codex/sessions/*/*/*/*.jsonl.zst',
                   '.t3/userdata/providers/*/*/sessions/*/*/*/*.jsonl',
                   '.t3/userdata/providers/*/*/sessions/*/*/*/*.jsonl.zst',
                   '.t3/userdata/providers/*/*/.codex/sessions/*/*/*/*.jsonl',
                   '.t3/userdata/providers/*/*/.codex/sessions/*/*/*/*.jsonl.zst'),
    'claude-code': _meta('主历史与项目会话',
                         '.claude/projects/*/*.jsonl', '.claude/history.jsonl',
                         '.t3/userdata/providers/*/*/projects/*/*.jsonl',
                         '.t3/userdata/providers/*/*/history.jsonl',
                         '.t3/userdata/providers/*/*/.claude/projects/*/*.jsonl',
                         '.t3/userdata/providers/*/*/.claude/history.jsonl'),
    'qwen': _meta('按项目的 chats 目录', '.qwen/projects/*/chats/*.jsonl'),
    'workbuddy': _meta('按项目的会话文件', '.workbuddy/projects/*/*.jsonl'),
    'pi': _meta('按项目的会话文件',
                '.pi/agent/sessions/*/*.jsonl',
                '.t3/userdata/providers/*/*/sessions/*/*.jsonl',
                '.t3/userdata/providers/*/*/agent/sessions/*/*.jsonl',
                '.t3/userdata/providers/*/*/.pi/agent/sessions/*/*.jsonl'),
    'atomcode': _meta('datalog 目录', '.atomcode/datalog/*/*.jsonl', level='limited'),
    'antigravity': _meta('IDE 与 CLI 的会话记录（含 T3 Code 托管 profile）',
                         '.gemini/antigravity/brain/*/.system_generated/logs/transcript.jsonl',
                         '.gemini/antigravity-cli/brain/*/.system_generated/logs/transcript.jsonl',
                         '.t3/userdata/providers/*/*/antigravity*/brain/*/.system_generated/logs/transcript.jsonl',
                         '.t3/userdata/providers/*/*/usage-home/.gemini/*/brain/*/.system_generated/logs/transcript.jsonl',
                         '.t3/userdata/providers/*/*/.gemini/*/brain/*/.system_generated/logs/transcript.jsonl'),
    'zcode': _meta('会话、消息与正文三表', '.zcode/cli/db/db.sqlite', kind='sqlite'),
    'grok': _meta('只采 shell 输入的 prompt_text', '.grok/logs/unified.jsonl', level='limited', has_ai=False),
    'cursor': _meta('cursorDiskKV 气泡', 'Cursor/User/globalStorage/state.vscdb',
                    'Cursor/User/workspaceStorage/*/state.vscdb', kind='sqlite', level='experimental'),
    'catpaw': _meta('纯文本记录，日期取文件修改时间', '.catpaw/projects/*/*/agent-transcripts/transcript.txt',
                    kind='txt', level='limited'),
    'dsh': _meta('DeepSeek Harness 会话，需 zstandard', '.dsh/sessions/*/*/session.jsonl.zstd',
                 kind='zstd', level='experimental'),
    'devin-cli': _meta('CLI 会话库', 'devin/cli/sessions.db', kind='sqlite', level='experimental'),
    'devin-gui': _meta('GUI 每库一会话', 'devin/User/acp-messages/*.db', kind='sqlite', level='experimental'),
    # 可选扩展：网页版助手记忆（<数据根>/imports/，目录为空时静默跳过）
    'chatgpt-export': _meta('网页版官方导出（ZIP 或 conversations.json），放在 <数据根>/imports/exports/ 或 imports/ 根目录',
                            'imports/exports/**/*.zip', 'imports/exports/**/*.json',
                            'imports/*.zip', 'imports/*.json', kind='export', level='optional', has_ai=True),
    'claude-export': _meta('Claude 网页版官方导出（ZIP 或 conversations.json），放在 <数据根>/imports/exports/ 或 imports/ 根目录',
                           'imports/exports/**/*.zip', 'imports/exports/**/*.json',
                           'imports/*.zip', 'imports/*.json', kind='export', level='optional', has_ai=True),
    'web-notes': _meta('网页助手结构化补充文档（.md / .json / .txt），放在 <数据根>/imports/web-notes/，只作写信参考，不写入原话',
                       'imports/web-notes/**/*.md', 'imports/web-notes/**/*.json',
                       'imports/web-notes/**/*.txt', kind='web_notes', level='optional', has_ai=False),
}

EXPORT_AGENTS = ('chatgpt-export', 'claude-export')
WEB_NOTES_AGENT = 'web-notes'


def norm_agent(name):
    name = (name or '').strip().lower()
    key = re.sub(r'[\s_-]+', '', name)
    return AGENT_ALIASES.get(key, key if key in AGENT_PATTERNS else name)


def known_agents():
    return tuple(AGENT_PATTERNS)


def get_agent_meta(name):
    return AGENT_PATTERNS.get(norm_agent(name), {}).copy()


def _import_roots(home=None):
    """网页导入目录只在当前确定的数据根下查找，绝不回退扫描用户主目录或 ~/.wordmirror/imports。"""
    env = os.environ.get('WORD_MIRROR_HOME')
    if env:
        root = Path(env)
    else:
        try:
            import _common
            root = Path(_common.BASE)
        except Exception:
            root = Path(home) / '.wordmirror' if home else Path.home() / '.wordmirror'
    return [root]


def _sniff_export_text(raw):
    """轻量从 conversations.json 开头判断导出属于 ChatGPT 还是 Claude。"""
    text = raw.decode('utf-8-sig', errors='ignore') if isinstance(raw, (bytes, bytearray)) else str(raw or '')
    chat = re.search(r'(?:^|[{,\[])\s*"chat_messages"\s*:', text)
    mapping = re.search(r'(?:^|[{,\[])\s*"(?:mapping|current_node)"\s*:', text)
    if chat and mapping:
        return 'claude' if chat.start() < mapping.start() else 'chatgpt'
    if chat:
        return 'claude'
    if mapping:
        return 'chatgpt'
    return ''


def sniff_export_platform(path):
    """按文件内容识别网页导出平台；无法确认（含损坏文件）返回空串。"""
    path = Path(path)
    try:
        stat = path.stat()
        return _sniff_export_cached(str(path.resolve()), stat.st_mtime_ns, stat.st_size)
    except Exception:
        return ''


def _sniff_export_cached(path_text, mtime_ns, size):
    path = Path(path_text)
    suffix = path.suffix.lower()
    raw = b''
    if suffix == '.zip':
        try:
            with zipfile.ZipFile(path) as zf:
                candidates = []
                for info in zf.infolist():
                    safe = str(info.filename or '').replace('\\', '/')
                    if safe.rsplit('/', 1)[-1].lower() == 'conversations.json':
                        candidates.append((len(safe), safe, info))
                if not candidates:
                    return ''
                _, _, info = min(candidates, key=lambda item: (item[0], item[1]))
                with zf.open(info) as stream:
                    raw = stream.read(512 * 1024)
        except Exception:
            return ''
    elif suffix == '.json':
        try:
            with path.open('rb') as stream:
                raw = stream.read(512 * 1024)
        except Exception:
            return ''
    else:
        return ''
    return _sniff_export_text(raw)


# 同一文件多次探测只嗅探一次（路径/修改时间/大小任一变化则重新判断）。
_sniff_export_cached = __import__('functools').lru_cache(maxsize=512)(_sniff_export_cached)


def _locations(agent, home):
    if agent in EXPORT_AGENTS or agent == WEB_NOTES_AGENT:
        for root in _import_roots(home):
            for pattern in AGENT_PATTERNS[agent]['patterns']:
                yield root, pattern
        return
    home = Path(home or Path.home())
    roots = [home]
    if agent in ('cursor', 'devin-cli', 'devin-gui'):
        roots = [home / 'AppData/Roaming', home / 'Library/Application Support', home / '.config']
        for var in ('APPDATA', 'XDG_CONFIG_HOME'):
            if os.environ.get(var):
                roots.append(Path(os.environ[var]))
    for root in dict.fromkeys(p.resolve() for p in roots):
        for pattern in AGENT_PATTERNS[agent]['patterns']:
            yield root, pattern


def source_exists(agent, home=None):
    if agent in EXPORT_AGENTS or agent == WEB_NOTES_AGENT:
        return bool(source_files(agent, home))
    for root, pattern in _locations(agent, home):
        parent = pattern.split('*')[0].rstrip('/') if '*' in pattern else os.path.dirname(pattern)
        if (root / parent).is_dir():
            return True
    return False


def source_files(agent, home=None):
    files = {}
    for root, pattern in _locations(agent, home):
        for path in sorted(root.glob(pattern)):
            if path.is_file():
                # 同一文件被默认路径与 T3 Code 通配路径同时命中时只采一次（Windows 盘符大小写也归并）
                files.setdefault(os.path.normcase(str(path.resolve())), path)
    if agent in EXPORT_AGENTS:
        platform = agent.split('-', 1)[0]
        # 嗅探不出平台（损坏或不完整文件）时只归口到第一个导出来源记录一次，
        # 避免同一份坏文件在 chatgpt-export / claude-export 名下被重复计入发现与跳过数。
        owner_unknown = agent == EXPORT_AGENTS[0]
        owned = []
        for path in files.values():
            sniffed = sniff_export_platform(path)
            if sniffed == platform or (not sniffed and owner_unknown):
                owned.append(path)
        return owned
    return list(files.values())


def detect_all_agents(home=None):
    return {name: dict(get_agent_meta(name), files=source_files(name, home)) for name in known_agents()}
