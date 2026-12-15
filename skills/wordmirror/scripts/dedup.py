"""仅合并同工具、同会话、同日的重复导入。"""
import os
import re
from collections import Counter

import _common as common

DATA = common.DATA
SRC = os.path.join(DATA, 'corpus_all.jsonl')
DST = os.path.join(DATA, 'corpus_dedup.jsonl')


def main():
    if not os.path.isfile(SRC):
        raise FileNotFoundError(SRC)
    seen, out = set(), []
    rows, skipped = common.read_jsonl(SRC)
    sequence = Counter()
    for row in rows:
        agent, sid, date = row.get('agent'), row.get('sid'), row.get('date')
        session = ('sid', sid) if sid else ('proj', row.get('proj'))
        key = (agent, session, date, re.sub(r'\s+', '', row['msg']))
        sequence[agent, sid] += 1
        if key in seen:
            continue
        seen.add(key)
        seq = row.setdefault('seq', sequence[agent, sid])
        if not row.get('msg_id'):
            row['msg_id'] = common.make_msg_id(agent, 'user', date, sid, seq, row['msg'])
        out.append(row)
    if skipped:
        print('警告：语料中有 %d 行坏行已跳过。' % skipped)
    common.atomic_write_jsonl(DST, out)
    print('去重：%d 条 → %d 条' % (len(rows), len(out)))


if __name__ == '__main__':
    main()
