"""提取助手正式回复，与原话共用解析、编号、覆盖检查与 --merge 增量合并。"""
import os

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


def clean_ai(m):
    m = (m or '').strip()
    if not m or m.startswith(BOILER_AI):
        return None
    return m[:MAXLEN]


ALL = bind_extractors(globals(), clean_ai)


def main(argv=None):
    return ingest(OUT, H, clean_ai, argv)


if __name__ == '__main__':
    raise SystemExit(main())
