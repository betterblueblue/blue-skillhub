"""仅合并同工具、同会话、同日的重复导入。"""
import os
from pathlib import Path
from collections import Counter

import _common as common

DATA = common.DATA
SRC = os.path.join(DATA, 'corpus_all.jsonl')
DST = os.path.join(DATA, 'corpus_dedup.jsonl')


def main():
    if not os.path.isfile(SRC):
        raise FileNotFoundError(SRC)
    with common.merge_lock(Path(SRC).parent):
        _dedup(Path(SRC).parent.parent)


def _dedup(home):
    aliases = common.load_msg_id_aliases(home, strict=True)
    rows = common.read_source_ledger(SRC, fail_fast=True)
    sequence = Counter()
    for row in rows:
        agent, sid, date = row.get('agent'), row.get('sid'), row.get('date')
        sequence[agent, sid] += 1
        seq = row.setdefault('seq', sequence[agent, sid])
        if not row.get('msg_id'):
            row['msg_id'] = common.make_msg_id(agent, 'user', date, sid, seq, row['msg'])
    out = list(common.unique_messages(rows, aliases))
    for row in out:
        aliases.pop(row['msg_id'], None)
    if aliases or common.msg_id_aliases_path(home).exists():
        common.save_msg_id_aliases(home, aliases)
    common.atomic_write_jsonl(DST, out)
    print('去重：%d 条 → %d 条' % (len(rows), len(out)))


if __name__ == '__main__':
    main()
