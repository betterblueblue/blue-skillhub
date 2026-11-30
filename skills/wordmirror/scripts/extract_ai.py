# -*- coding: utf-8 -*-
"""AI 消息提取器：12 个 agent 的 assistant 侧 -> ai_messages.jsonl
输出: {agent, date, proj, sid, msg}  msg 取 AI 回复正文（截断到前 1200 字符，蒸馏够用）"""
import json, os, glob, re, sqlite3, datetime

import _common as common
H = os.path.expanduser('~')
BASE = common.BASE
OUT = os.path.join(common.DATA, 'ai_messages.jsonl')
MAXLEN = 1200

def write(out, agent, date, proj, sid, msg):
    msg = clean_ai(msg)
    if msg and len(msg) >= 10:
        out.write(json.dumps({'agent': agent, 'date': date, 'proj': proj, 'sid': sid, 'msg': msg[:MAXLEN]}, ensure_ascii=False) + '\n')
        return 1
    return 0

def d2s(ts):
    try:
        if isinstance(ts, (int, float)) and ts:
            return datetime.datetime.fromtimestamp(ts/1000 if ts > 1e12 else ts).strftime('%Y-%m-%d')
        return str(ts)[:10] if ts else ''
    except Exception:
        return ''

stats = {}
def rec(agent, n, files):
    stats[agent] = (n, files)

BOILER_AI = (
    'The user wants me', 'I need to', 'I\'ll start', 'I\'ll begin',
    'Let me first', 'I should first', 'First, I', 'Let me',  # 这些是思考/开场白,过滤
)


def clean_ai(m):
    """过滤 AI 的思考/开场白，只留正式回复。"""
    m = (m or '').strip()
    if not m:
        return None
    for p in BOILER_AI:
        if m.startswith(p):
            return None
    return m

def ex_codex(out):
    n = f = 0
    base = os.path.join(H, '.codex', 'sessions')
    if not os.path.isdir(base):
        return rec('codex', 0, 0)
    for year in sorted(os.listdir(base)):
        yd = os.path.join(base, year)
        if not os.path.isdir(yd): continue
        for month in sorted(os.listdir(yd)):
            md = os.path.join(base, year, month)
            if not os.path.isdir(md): continue
            for day in sorted(os.listdir(md)):
                dd = os.path.join(base, year, month, day)
                if not os.path.isdir(dd): continue
                for fn in os.listdir(dd):
                    if not fn.endswith('.jsonl'): continue
                    f += 1
                    sid = cwd = None
                    with open(os.path.join(dd, fn), encoding='utf-8', errors='replace') as _fh:
                        for line in _fh:
                            try: o = json.loads(line)
                            except Exception: continue
                            t, p = o.get('type'), o.get('payload', {})
                            if t == 'session_meta':
                                sid, cwd = p.get('id'), p.get('cwd'); continue
                            # agent_message = AI 给用户的正式回复（非工具/思考）
                            if t == 'event_msg' and p.get('type') == 'agent_message':
                                m = p.get('message')
                                if isinstance(m, str) and len(m) > 30:
                                    n += write(out, 'codex', d2s(o.get('timestamp','')), cwd, sid, m)
                            # 2026-08+ 新版 rollout：AI 回复改为 response_item/message（role=assistant）
                            if t == 'response_item' and p.get('type') == 'message' and p.get('role') == 'assistant':
                                c = p.get('content', [])
                                m = ' '.join(x.get('text', '') for x in c if isinstance(x, dict)) if isinstance(c, list) else ''
                                if isinstance(m, str) and len(m) > 30:
                                    n += write(out, 'codex', d2s(o.get('timestamp','')), cwd, sid, m)
    rec('codex', n, f)

def ex_claude(out):
    n = f = 0
    for path in glob.glob(os.path.join(H, '.claude', 'projects', '*', '*.jsonl')):
        f += 1
        proj = os.path.basename(os.path.dirname(path))
        sid = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding='utf-8', errors='replace') as _fh:
            for line in _fh:
                try: o = json.loads(line)
                except Exception: continue
                if o.get('type') != 'assistant': continue
                msg = o.get('message', {})
                texts = []
                for part in (msg.get('content') or []):
                    if isinstance(part, dict) and part.get('type') == 'text':
                        texts.append(part.get('text',''))
                m = '\n'.join(texts).strip()
                if len(m) > 30:
                    n += write(out, 'claude-code', d2s(o.get('timestamp','')), proj, sid, m)
    rec('claude-code', n, f)

def ex_qwen(out):
    n = f = 0
    for path in glob.glob(os.path.join(H, '.qwen', 'projects', '*', 'chats', '*.jsonl')):
        f += 1
        proj = os.path.basename(os.path.dirname(os.path.dirname(path)))
        sid = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding='utf-8', errors='replace') as _fh:
            for line in _fh:
                try: o = json.loads(line)
                except Exception: continue
                if o.get('type') != 'assistant': continue
                msg = o.get('message', {})
                texts = []
                c = msg.get('content')
                if isinstance(c, str): texts.append(c)
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and part.get('type') == 'text':
                            texts.append(part.get('text',''))
                for part in (msg.get('parts') or []):
                    if isinstance(part, dict) and isinstance(part.get('text'), str):
                        texts.append(part['text'])
                m = '\n'.join(texts).strip()
                if len(m) > 30:
                    n += write(out, 'qwen', d2s(o.get('timestamp','')), proj, sid, m)
    rec('qwen', n, f)

def ex_workbuddy(out):
    n = f = 0
    for path in glob.glob(os.path.join(H, '.workbuddy', 'projects', '*', '*.jsonl')):
        f += 1
        proj = os.path.basename(os.path.dirname(path))
        sid = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding='utf-8', errors='replace') as _fh:
            for line in _fh:
                try: o = json.loads(line)
                except Exception: continue
                if o.get('type') != 'message' or o.get('role') != 'assistant': continue
                if o.get('status') == 'incomplete': continue  # 429错误等
                texts = []
                for part in o.get('content', []):
                    if isinstance(part, dict) and isinstance(part.get('text'), str):
                        texts.append(part['text'])
                m = '\n'.join(texts).strip()
                if len(m) > 30:
                    n += write(out, 'workbuddy', d2s(o.get('timestamp','')), proj, sid, m)
    rec('workbuddy', n, f)

def ex_zcode(out):
    n = 0
    try:
        con = sqlite3.connect(os.path.join(H, '.zcode', 'cli', 'db', 'db.sqlite'))
        cur = con.cursor()
        ai_msgs, msg_sess, msg_time = {}, {}, {}
        for (mid, sid, tc, data) in cur.execute('select id, session_id, time_created, data from message'):
            try: o = json.loads(data)
            except Exception: continue
            if o.get('role') == 'assistant':
                ai_msgs[mid] = True
                msg_sess[mid] = sid
                msg_time[mid] = tc
        sess_proj = {}
        for (sid, d) in cur.execute('select id, directory from session'):
            sess_proj[sid] = d or ''
        for (pid, mid, sid, tc, data) in cur.execute('select id, message_id, session_id, time_created, data from part'):
            if mid not in ai_msgs: continue
            try: o = json.loads(data)
            except Exception: continue
            t = o.get('text')
            if isinstance(t, str) and len(t) > 30:
                n += write(out, 'zcode', d2s(msg_time.get(mid) or tc), sess_proj.get(sid, sid[:8]), sid, t)
    except Exception as e:
        print('zcode err', e)
    rec('zcode', n, 1)

def ex_pi(out):
    n = f = 0
    for path in glob.glob(os.path.join(H, '.pi', 'agent', 'sessions', '*', '*.jsonl')):
        f += 1
        proj = os.path.basename(os.path.dirname(path))
        sid = os.path.splitext(os.path.basename(path))[0]
        with open(path, encoding='utf-8', errors='replace') as _fh:
            for line in _fh:
                try: o = json.loads(line)
                except Exception: continue
                if o.get('type') != 'message': continue
                msg = o.get('message', {})
                if msg.get('role') != 'assistant': continue
                texts = []
                for part in msg.get('content', []):
                    if isinstance(part, dict) and part.get('type') == 'text':
                        texts.append(part.get('text',''))
                m = '\n'.join(texts).strip()
                if len(m) > 30:
                    n += write(out, 'pi', d2s(o.get('timestamp','')), proj, sid, m)
    rec('pi', n, f)

def ex_atomcode(out):
    n = f = 0
    for path in glob.glob(os.path.join(H, '.atomcode', 'datalog', '*', '*.jsonl')):
        f += 1
        proj = os.path.basename(os.path.dirname(path))
        base = os.path.splitext(os.path.basename(path))[0]
        date = base[:10]
        with open(path, encoding='utf-8', errors='replace') as _fh:
            for line in _fh:
                try: o = json.loads(line)
                except Exception: continue
                for msg in o.get('messages', []):
                    if str(msg.get('role','')).lower() != 'assistant': continue
                    c = msg.get('content', {})
                    t = c.get('Text') if isinstance(c, dict) else None
                    if t and len(t) > 30:
                        n += write(out, 'atomcode', date, proj, base, t)
    rec('atomcode', n, f)

def ex_antigravity(out):
    # AI 侧：IDE 数据在 .gemini/antigravity/，CLI（1.1.x）在 .gemini/antigravity-cli/，两棵树都收。
    # transcript 里正式回复是 PLANNER_RESPONSE（AGENT_RESPONSE 等旧类型名留作兼容）；
    # GENERIC 是工具输出摘要，不收；空 content（占位）由长度门槛挡掉。
    n = f = 0
    roots = ('antigravity', 'antigravity-cli')
    for root in roots:
        for tf in glob.glob(os.path.join(H, '.gemini', root, 'brain', '*', '.system_generated', 'logs', 'transcript.jsonl')):
            f += 1
            cid = os.path.basename(os.path.dirname(os.path.dirname(os.path.dirname(tf))))
            with open(tf, encoding='utf-8', errors='replace') as _fh:
                for line in _fh:
                    try: o = json.loads(line)
                    except Exception: continue
                    if o.get('type') not in ('PLANNER_RESPONSE', 'MODEL_FINAL', 'FINAL_RESPONSE', 'AGENT_RESPONSE', 'MODEL_RESPONSE'): continue
                    c = o.get('content', '')
                    if isinstance(c, str) and len(c) > 30:
                        n += write(out, 'antigravity', d2s(o.get('created_at','')), cid[:8], cid, c)
    rec('antigravity', n, f)

def ex_catpaw(out):
    # CatPaw IDE 版 AI 回复：assistant: 后正文；[Tool call]/[Tool result] 起的工具块整段跳过。
    n = f = 0
    base = os.path.join(H, '.catpaw', 'projects')
    if not os.path.isdir(base):
        return rec('catpaw', 0, 0)
    for proj_dir in os.listdir(base):
        pd = os.path.join(base, proj_dir)
        if not os.path.isdir(pd):
            continue
        for sess_dir in os.listdir(pd):
            tf = os.path.join(pd, sess_dir, 'agent-transcripts', 'transcript.txt')
            if not os.path.isfile(tf):
                continue
            f += 1
            proj = proj_dir.split('--', 1)[1] if '--' in proj_dir else proj_dir
            sid = sess_dir
            date = datetime.date.fromtimestamp(os.path.getmtime(tf)).strftime('%Y-%m-%d')
            buf = []
            in_ai = False
            in_tool = False
            with open(tf, encoding='utf-8', errors='replace') as _fh:
                for line in _fh:
                    st = line.strip()
                    if st == 'assistant:':
                        if in_ai and buf:
                            m = '\n'.join(buf).strip()
                            if len(m) >= 10:
                                n += write(out, 'catpaw', date, proj, sid, m)
                        in_ai = True
                        in_tool = False
                        buf = []
                        continue
                    if st == 'user:' or st == '<user_query>':
                        if in_ai and buf:
                            m = '\n'.join(buf).strip()
                            if len(m) >= 10:
                                n += write(out, 'catpaw', date, proj, sid, m)
                        in_ai = False
                        in_tool = False
                        buf = []
                        continue
                    if st.startswith('[Tool call]') or st.startswith('[Tool result]'):
                        in_tool = True
                        continue
                    if st.startswith('[Thinking]'):
                        in_tool = False
                        continue
                    if in_ai and not in_tool:
                        buf.append(line.rstrip('\n'))
            if in_ai and buf:
                m = '\n'.join(buf).strip()
                if len(m) >= 10:
                    n += write(out, 'catpaw', date, proj, sid, m)
    rec('catpaw', n, f)

def ex_dsh(out):
    # DeepSeek Harness AI 回复：正式文本走 text-chunks 事件（data.texts 数组），
    # 按 (turn, step) 聚合；思考走 reasoning-chunks，不采。
    n = f = 0
    base = os.path.join(H, '.dsh', 'sessions')
    if not os.path.isdir(base):
        return rec('dsh', 0, 0)
    try:
        import zstandard
    except ImportError:
        print('dsh 跳过：缺 zstandard，先 pip install zstandard 再跑')
        return rec('dsh', 0, 0)
    dctx = zstandard.ZstdDecompressor()
    for proj_dir in os.listdir(base):
        pd = os.path.join(base, proj_dir)
        if not os.path.isdir(pd):
            continue
        for sess_dir in os.listdir(pd):
            sf = os.path.join(pd, sess_dir, 'session.jsonl.zstd')
            if not os.path.isfile(sf):
                continue
            f += 1
            sid = sess_dir
            proj = proj_dir.strip('-')
            try:
                with open(sf, 'rb') as fh:
                    with dctx.stream_reader(fh) as r:
                        data = r.read()
            except Exception:
                continue
            steps = {}
            for ln in data.decode('utf-8', 'replace').splitlines():
                try:
                    o = json.loads(ln)
                except Exception:
                    continue
                t = o.get('type')
                if t == 'session':
                    cwd = o.get('cwd', '')
                    if cwd:
                        proj = os.path.basename(cwd.rstrip('\\/'))
                    continue
                if t == 'text-chunks':
                    d = o.get('data') or {}
                    key = (d.get('turn'), d.get('step'))
                    # dsh 的 text-chunks 时间戳在 time0（不是 time），date 全空就是取错了字段
                    ts = o.get('time0') or o.get('time', '')
                    s = steps.setdefault(key, {'texts': [], 'time': ts})
                    for x in (d.get('texts') or []):
                        if isinstance(x, str):
                            s['texts'].append(x)
                    if not s['time']:
                        s['time'] = ts
            for key in sorted(steps):
                s = steps[key]
                m = ''.join(s['texts']).strip()
                if len(m) >= 10:
                    n += write(out, 'dsh', d2s(s['time']), proj, sid, m)
    rec('dsh', n, f)

def ex_cursor(out):
    # Cursor AI 气泡：type=2 的 bubbleId，正文在 text 字段（markdown）。
    n = f = 0
    bases = []
    appdata = os.environ.get('APPDATA')
    if appdata:
        bases.append(os.path.join(appdata, 'Cursor', 'User'))
    bases += [
        os.path.join(H, 'Library', 'Application Support', 'Cursor', 'User'),  # macOS
        os.path.join(H, '.config', 'Cursor', 'User'),                          # Linux
        os.path.join(H, 'AppData', 'Roaming', 'Cursor', 'User'),               # Windows 兜底
    ]
    dbs = []
    for base in bases:
        if not os.path.isdir(base):
            continue
        g = os.path.join(base, 'globalStorage', 'state.vscdb')
        if os.path.isfile(g):
            dbs.append(g)
        ws = os.path.join(base, 'workspaceStorage')
        if os.path.isdir(ws):
            for d in os.listdir(ws):
                p = os.path.join(ws, d, 'state.vscdb')
                if os.path.isfile(p):
                    dbs.append(p)
    if not dbs:
        return rec('cursor', 0, 0)
    for db in dbs:
        f += 1
        cid_ws = {}
        try:
            con = sqlite3.connect(db)
            cur = con.cursor()
            try:
                for cid, wsid in cur.execute('select composerId, workspaceId from composerHeaders'):
                    cid_ws[cid] = wsid or ''
            except Exception:
                pass
            try:
                cur.execute("select key, value from cursorDiskKV where key like 'bubbleId:%' and value is not null")
                rows = cur.fetchall()
            except Exception:
                rows = []
            con.close()
        except Exception:
            continue
        for key, val in rows:
            s = val.decode('utf-8', 'replace') if isinstance(val, bytes) else val
            try:
                o = json.loads(s)
            except Exception:
                continue
            if o.get('type') != 2:
                continue
            t = o.get('text')
            if isinstance(t, str) and len(t) >= 10:
                parts = key.split(':')
                cid = parts[1] if len(parts) > 1 else ''
                proj = cid_ws.get(cid, cid[:8])
                n += write(out, 'cursor', (o.get('createdAt') or '')[:10], proj, cid, t)
    rec('cursor', n, f)

def ex_devin(out):
    # 与 extract_all 同源两个客户端：CLI 的 message_nodes.chat_message（role=assistant，
    # 同一 message_id 会出现在多个节点上，按 id 去重）；GUI 的 acp-messages/*.db 里
    # kind=agent_message 的 payload（每行即一条完整消息，取 content[].content.text）。
    n = f = 0
    appdata = os.environ.get('APPDATA') or os.path.join(H, 'AppData', 'Roaming')
    db = os.path.join(appdata, 'devin', 'cli', 'sessions.db')
    if os.path.isfile(db):
        try:
            con = sqlite3.connect(db)
            sess_proj = {}
            for sid, wd in con.execute('select id, working_directory from sessions'):
                sess_proj[sid] = os.path.basename((wd or '').rstrip('\\/')) or (sid or '')[:8]
            seen = set()
            for sid, cm, tc in con.execute('select session_id, chat_message, created_at from message_nodes order by row_id'):
                try:
                    o = json.loads(cm)
                except Exception:
                    continue
                if o.get('role') != 'assistant':
                    continue
                mid = o.get('message_id') or ''
                if mid in seen:
                    continue
                seen.add(mid)
                t = o.get('content')
                if isinstance(t, str) and len(t) > 30:
                    n += write(out, 'devin-cli', d2s(tc), sess_proj.get(sid, ''), sid, clean_ai(t))
            con.close()
            f += 1
        except Exception as e:
            print('devin-cli err', e)
    for db in glob.glob(os.path.join(appdata, 'devin', 'User', 'acp-messages', '*.db')):
        f += 1
        sid = os.path.splitext(os.path.basename(db))[0]
        last_ts = ''
        fb_date = datetime.date.fromtimestamp(os.path.getmtime(db)).strftime('%Y-%m-%d')
        proj = ''
        try:
            con = sqlite3.connect(db)
            for kind, payload in con.execute('select kind, payload from messages order by position'):
                if kind == 'tool_call' and not proj:
                    m = re.search(r'"(?:cwd|workdir|directory)"\s*:\s*"([^"]+)"', payload)
                    if m:
                        proj = os.path.basename(m.group(1).rstrip('\\/'))
                if kind != 'agent_message':
                    continue
                try:
                    o = json.loads(payload)
                except Exception:
                    continue
                texts = []
                for c in o.get('content', []):
                    if not isinstance(c, dict):
                        continue
                    inner = c.get('content') or {}
                    if isinstance(inner, dict) and inner.get('type') == 'text':
                        texts.append(inner.get('text', ''))
                    t0 = (c.get('_meta') or {}).get('cognition.ai/timestamp')
                    if t0:
                        last_ts = t0
                m = clean_ai('\n'.join(texts))
                if m and len(m) > 30:
                    n += write(out, 'devin-gui', d2s(last_ts) or fb_date, proj or sid[:8], sid, m)
            con.close()
        except Exception as e:
            print('devin-gui err', os.path.basename(db), e)
    rec('devin', n, f)


ALL = [ex_codex, ex_claude, ex_qwen, ex_workbuddy, ex_zcode, ex_pi, ex_atomcode, ex_antigravity, ex_catpaw, ex_dsh, ex_cursor, ex_devin]

if __name__ == '__main__':
    with open(OUT, 'w', encoding='utf-8') as out:
        for fn in ALL:
            try:
                fn(out)
            except Exception as e:
                print(fn.__name__, 'ERR', e)
    print('===== AI 消息统计 =====')
    total = 0
    for a, (n, f) in sorted(stats.items()):
        print('%-14s msgs=%6d files=%d' % (a, n, f))
        total += n
    print('TOTAL ai msgs:', total)
