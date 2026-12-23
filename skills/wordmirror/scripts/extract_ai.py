"""提取助手正式回复，与原话共用解析、编号、覆盖检查与 --merge 增量合并。"""
import json
import os
import re
import unicodedata

import _common as common
from extract_all import bind_extractors, d2s, ingest

H = os.path.expanduser('~')
BASE = common.BASE
OUT = os.path.join(common.DATA, 'ai_messages.jsonl')
MAXLEN = 1200
BOILER_AI = (
    'The user wants me', 'I need to', "I'll start", "I'll begin",
    'Let me first', 'I should first', 'First, I', 'Let me',
)


_SYSTEM_SHELL_RE = re.compile(
    r'^\s*<(?:system-reminder|environment_context|turn_aborted|runtime_info|workspace_folders|'
    r'ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)\b', re.I | re.S)
_SYSTEM_SHELL_BLOCK_RE = re.compile(
    r'<(system-reminder|environment_context|turn_aborted|runtime_info|workspace_folders|'
    r'ADDITIONAL_METADATA|USER_SETTINGS_CHANGE)>.*?</\1>', re.I | re.S)


_TOOL_TAG_RE = re.compile(
    r'<(?:antml:)?(?:tool_calls?|function_calls?|tool_use)\b', re.I)
_HTML_TAG_RE = re.compile(r'<[^>]+>')


def _has_language(text):
    return any(unicodedata.category(ch)[0] in ('L', 'N') for ch in text)


def _nonverbal_or_tool_fragment(text):
    """识别纯标点/省略号、纯工具调用标签或纯 JSON 工具参数等非自然语言残片。"""
    stripped = text.strip()
    if not stripped or not _has_language(stripped):
        return True
    if _TOOL_TAG_RE.search(stripped):
        return True
    if stripped[0] in '{[' and stripped[-1] in '}]':
        try:
            parsed = json.loads(stripped)
            if isinstance(parsed, (dict, list)):
                return True
        except (ValueError, RecursionError):
            pass
    # 只剩 XML/HTML 标签外壳、去掉标签后没有文字或数字的也算工具残片。
    without_tags = _HTML_TAG_RE.sub('', stripped).strip()
    if without_tags != stripped and not _has_language(without_tags):
        return True
    return False


def clean_ai(m):
    """过滤空文本、纯系统噪音、纯标点与工具参数残片；保留“可以”“同意”这类短回复锚点。"""
    m = common.strip_invisible(m or '').strip()
    if not m or m.startswith(BOILER_AI):
        return None
    if _SYSTEM_SHELL_RE.match(m):
        stripped = _SYSTEM_SHELL_BLOCK_RE.sub(' ', m).strip()
        if not stripped or stripped.startswith(('<', '[')):
            return None
        m = stripped
    if common.is_agent_dispatch(m):
        return None
    if _nonverbal_or_tool_fragment(m):
        return None
    return m[:MAXLEN]


ALL = bind_extractors(globals(), clean_ai)


def main(argv=None):
    return ingest(OUT, H, clean_ai, argv)


if __name__ == '__main__':
    raise SystemExit(main())
