"""工具名称、支持范围与存档位置。"""
import os
import re
from pathlib import Path

AGENT_ALIASES = {
    'claudecode': 'claude-code', 'claude': 'claude-code',
    'googleantigravity': 'antigravity', 'deepseekharness': 'dsh',
    'devincli': 'devin-cli', 'devingui': 'devin-gui',
}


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
}


def norm_agent(name):
    name = (name or '').strip().lower()
    key = re.sub(r'[\s_-]+', '', name)
    return AGENT_ALIASES.get(key, key if key in AGENT_PATTERNS else name)


def known_agents():
    return tuple(AGENT_PATTERNS)


def get_agent_meta(name):
    return AGENT_PATTERNS.get(norm_agent(name), {}).copy()


def _locations(agent, home):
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
    return list(files.values())


def detect_all_agents(home=None):
    return {name: dict(get_agent_meta(name), files=source_files(name, home)) for name in known_agents()}
