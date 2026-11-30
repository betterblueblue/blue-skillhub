# -*- coding: utf-8 -*-
"""统一提取管道：13 个 agent 的用户原话 -> corpus_all.jsonl
输出格式: {agent, date, proj, sid, msg}"""
import json, os, glob, re, sqlite3, datetime

import _common as common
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
    # T3 Code 等外壳包裹了 <user_request> 时，先提取内层真正的用户输入
    um = _USER_REQ_INNER_RE.search(m)
    if um:
        m = um.group(1).strip()
    m = _INJECT_RE.sub(' ', m).strip()
    if not m: return None
    for key in ('## My request for Codex:', '## My request for Qoder:'):
        if key in m:
            m = m.split(key, 1)[1].strip()
    if not m: return None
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

def write(out, agent, date, proj, sid, msg):
    if msg and len(msg) >= 2:
        out.write(json.dumps({'agent': agent, 'date': date, 'proj': proj, 'sid': sid, 'msg': msg}, ensure_ascii=False) + '\n')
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

def ex_codex(out):
    n = f = 0
    base = os.path.join(H, '.codex', 'sessions')
    if not os.path.isdir(base):
        return rec('codex', 0, 0)
    for year in sorted(os.listdir(base)):
        yd = os.path.join(base, year)
        if not os.path.isdir(yd): continue
        for month in sorted(os.listdir(yd)):
            md = os.path.join(yd, month)
            if not os.path.isdir(md): continue
            for day in sorted(os.listdir(md)):
                dd = os.path.join(md, day)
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
                            if t == 'event_msg' and p.get('type') == 'user_message':
                                m = p.get('message')
                                if isinstance(m, str):
                                    n += write(out, 'codex', d2s(o.get('timestamp','')), cwd, sid, clean(m))
                            # 2026-08+ 新版 rollout：用户消息改为 response_item/message（role=user，content 数组）
                            if t == 'response_item' and p.get('type') == 'message' and p.get('role') == 'user':
                                c = p.get('content', [])
                                m = ' '.join(x.get('text', '') for x in c if isinstance(x, dict)) if isinstance(c, list) else ''
                                if isinstance(m, str) and m.strip():
                                    n += write(out, 'codex', d2s(o.get('timestamp','')), cwd, sid, clean(m))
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
                if o.get('type') != 'user': continue
                c = o.get('message', {}).get('content')
                texts = []
                if isinstance(c, str): texts.append(c)
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and part.get('type') == 'text':
                            texts.append(part.get('text',''))
                for t in texts:
                    n += write(out, 'claude-code', d2s(o.get('timestamp','')), proj, sid, clean(t))
    # history.jsonl：Claude Code 主历史，每行一条用户 prompt（含已被清理会话的旧 prompt）。
    # display 是用户输入；/ 开头是斜杠命令，跳过；粘贴的内容在 pastedContents 里。
    hp = os.path.join(H, '.claude', 'history.jsonl')
    if os.path.isfile(hp):
        f += 1
        with open(hp, encoding='utf-8', errors='replace') as _fh:
            for line in _fh:
                try: o = json.loads(line)
                except Exception: continue
                m = (o.get('display') or '').strip()
                if not m or m.startswith('/'):
                    continue
                if m.startswith('[Pasted text'):
                    parts = []
                    for v in (o.get('pastedContents') or {}).values():
                        if isinstance(v, dict):
                            c = v.get('content')
                            if isinstance(c, str):
                                parts.append(c)
                            elif isinstance(c, list):
                                for item in c:
                                    if isinstance(item, dict) and item.get('type') == 'text':
                                        parts.append(item.get('text', ''))
                            elif v.get('contentHash'):  # 只有哈希：去 paste-cache 找正文
                                cf = os.path.join(H, '.claude', 'paste-cache', v['contentHash'] + '.txt')
                                if os.path.isfile(cf):
                                    try:
                                        parts.append(open(cf, encoding='utf-8', errors='replace').read())
                                    except Exception:
                                        pass
                    full = '\n'.join(x for x in parts if x).strip()
                    if full:
                        m = full
                    else:
                        continue
                m = clean(m)
                if m:
                    n += write(out, 'claude-code', d2s(o.get('timestamp', '')), o.get('project', ''), o.get('sessionId', ''), m)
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
                if o.get('type') != 'user': continue
                texts = []
                msg = o.get('message', {})
                c = msg.get('content')
                if isinstance(c, str): texts.append(c)
                elif isinstance(c, list):
                    for part in c:
                        if isinstance(part, dict) and part.get('type') == 'text':
                            texts.append(part.get('text',''))
                for part in (msg.get('parts') or []):
                    if isinstance(part, dict) and isinstance(part.get('text'), str):
                        texts.append(part['text'])
                for t in texts:
                    n += write(out, 'qwen', d2s(o.get('timestamp','')), o.get('cwd') or proj, sid, clean(t))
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
                if o.get('type') != 'message' or o.get('role') != 'user': continue
                texts = []
                for part in o.get('content', []):
                    if isinstance(part, dict) and isinstance(part.get('text'), str):
                        texts.append(part['text'])
                m = '\n'.join(texts)
                m = re.sub(r'<system-reminder.*?</system-reminder>', ' ', m, flags=re.S)
                m = re.sub(r'<cb_summary>.*?</cb_summary>', ' ', m, flags=re.S)
                m = re.sub(r'<user_query>(.*?)</user_query>', r'\1', m, flags=re.S)
                m = re.sub(r'<previous_assistant_message>.*?</previous_assistant_message>', ' ', m, flags=re.S)
                n += write(out, 'workbuddy', d2s(o.get('timestamp','')), proj, sid, clean(m))
    rec('workbuddy', n, f)

def ex_zcode(out):
    n = 0
    try:
        con = sqlite3.connect(os.path.join(H, '.zcode', 'cli', 'db', 'db.sqlite'))
        cur = con.cursor()
        # user message id 集合（message.data 只有元数据，正文在 part 表）
        user_msgs, msg_sess, msg_time = {}, {}, {}
        for (mid, sid, tc, data) in cur.execute('select id, session_id, time_created, data from message'):
            try: o = json.loads(data)
            except Exception: continue
            if o.get('role') == 'user':
                user_msgs[mid] = True
                msg_sess[mid] = sid
                msg_time[mid] = tc
        sess_proj = {}
        for (sid, d) in cur.execute('select id, directory from session'):
            sess_proj[sid] = d or ''
        for (pid, mid, sid, tc, data) in cur.execute('select id, message_id, session_id, time_created, data from part'):
            if mid not in user_msgs: continue
            try: o = json.loads(data)
            except Exception: continue
            t = o.get('text')
            if isinstance(t, str) and t.strip():
                m = re.sub(r'<system-reminder.*?</system-reminder>', ' ', t, flags=re.S)
                n += write(out, 'zcode', d2s(msg_time.get(mid) or tc), sess_proj.get(sid, sid[:8]), sid, clean(m))
    except Exception as e:
        print('zcode err', e)
    rec('zcode', n, 1)

def ex_grok(out):
    n = 0
    path = os.path.join(H, '.grok', 'logs', 'unified.jsonl')
    if not os.path.exists(path):
        return rec('grok', 0, 0)
    with open(path, encoding='utf-8', errors='replace') as _fh:
        for line in _fh:
            try: o = json.loads(line)
            except Exception: continue
            if o.get('src') != 'shell': continue
            ctx = o.get('ctx', {})
            if isinstance(ctx, dict) and ctx.get('prompt_text'):
                n += write(out, 'grok', d2s(o.get('ts','')), 'grok', str(o.get('sid','')), clean(str(ctx['prompt_text'])))
    rec('grok', n, 1)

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
                if msg.get('role') != 'user': continue
                texts = []
                for part in msg.get('content', []):
                    if isinstance(part, dict) and part.get('type') == 'text':
                        texts.append(part.get('text',''))
                n += write(out, 'pi', d2s(o.get('timestamp','')), proj, sid, clean('\n'.join(texts)))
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
                    if str(msg.get('role', '')).lower() != 'user': continue
                    c = msg.get('content', {})
                    t = c.get('Text') if isinstance(c, dict) else None
                    if t:
                        n += write(out, 'atomcode', date, proj, base, clean(t))
    rec('atomcode', n, f)

def ex_antigravity(out):
    # 数据源：brain transcript.jsonl（明文，type=USER_INPUT 即用户原话）；conversations/*.db 是 protobuf 二进制，弃用
    # IDE 数据在 .gemini/antigravity/，CLI（1.1.x）在 .gemini/antigravity-cli/，brain 结构相同，两棵树都收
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
                    if o.get('type') != 'USER_INPUT': continue
                    c = o.get('content', '')
                    if not isinstance(c, str) or not c.strip(): continue
                    c = re.sub(r'^<USER_REQUEST>\s*', '', c).strip()
                    c = re.sub(r'</USER_REQUEST>.*$', '', c, flags=re.S).strip()
                    n += write(out, 'antigravity', d2s(o.get('created_at', '')), cid[:8], cid, clean(c))
    rec('antigravity', n, f)

def ex_catpaw(out):
    # CatPaw IDE 版：transcript.txt 里 user:\n<user_query>...</user_query> 是用户原话；
    # assistant: 后面是 AI 回复，[Thinking]/[Tool call]/[Tool result] 是内部过程（跳过）。
    # transcript 无逐条时间戳 → 日期用文件 mtime 近似（会话文件的最后改动时间）。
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
            # 项目目录名形如 'idee--agent-反代'，取 '--' 之后的部分
            proj = proj_dir.split('--', 1)[1] if '--' in proj_dir else proj_dir
            sid = sess_dir
            date = datetime.date.fromtimestamp(os.path.getmtime(tf)).strftime('%Y-%m-%d')
            buf = []
            in_user = False
            with open(tf, encoding='utf-8', errors='replace') as _fh:
                for line in _fh:
                    st = line.strip()
                    if st == 'user:':
                        if in_user and buf:
                            m = clean('\n'.join(buf))
                            if m:
                                n += write(out, 'catpaw', date, proj, sid, m)
                        in_user = True
                        buf = []
                        continue
                    if st == 'assistant:' or st.startswith('[Thinking]') or st.startswith('[Tool call]') or st.startswith('[Tool result]'):
                        if in_user and buf:
                            m = clean('\n'.join(buf))
                            if m:
                                n += write(out, 'catpaw', date, proj, sid, m)
                        in_user = False
                        buf = []
                        continue
                    if in_user:
                        t = st
                        if t == '<user_query>' or t == '</user_query>':
                            continue
                        if t.startswith('<user_query>'):
                            t = t[len('<user_query>'):].strip()
                        if t.endswith('</user_query>'):
                            t = t[:-len('</user_query>')].strip()
                        if t:
                            buf.append(t)
            if in_user and buf:
                m = clean('\n'.join(buf))
                if m:
                    n += write(out, 'catpaw', date, proj, sid, m)
    rec('catpaw', n, f)

def ex_dsh(out):
    # DeepSeek Harness：~/.dsh/sessions/*/*/session.jsonl.zstd（zstd 压缩 jsonl）。
    # 用户原话 = type=user/message 的 data.content[].text；session 行给 cwd（项目）和 id。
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
                if t == 'user/message':
                    texts = []
                    for part in (o.get('data') or {}).get('content', []):
                        if isinstance(part, dict) and part.get('type') == 'text':
                            texts.append(part.get('text', ''))
                    m = clean('\n'.join(texts))
                    if m:
                        n += write(out, 'dsh', d2s(o.get('time', '')), proj, sid, m)
    rec('dsh', n, f)

def ex_cursor(out):
    # Cursor：%APPDATA%\Cursor\User\{globalStorage,workspaceStorage}\state.vscdb（sqlite）。
    # 气泡在 cursorDiskKV 表：key=bubbleId:<composerId>:<bubbleId>，value JSON，
    # type=1 用户 / type=2 AI，正文在 richText（ProseMirror JSON，递归取 text 节点），
    # createdAt 是 ISO 日期；会话头 composerHeaders 给 composerId -> workspaceId 映射。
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

    def _texts(node, acc):
        if isinstance(node, dict):
            t = node.get('text')
            if isinstance(t, str):
                acc.append(t)
            for v in node.values():
                _texts(v, acc)
        elif isinstance(node, list):
            for v in node:
                _texts(v, acc)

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
            if o.get('type') != 1:
                continue
            rt = o.get('richText')
            if not isinstance(rt, str):
                continue
            try:
                doc = json.loads(rt)
            except Exception:
                continue
            acc = []
            _texts(doc, acc)
            m = clean(''.join(acc))
            if m:
                parts = key.split(':')
                cid = parts[1] if len(parts) > 1 else ''
                proj = cid_ws.get(cid, cid[:8])
                n += write(out, 'cursor', (o.get('createdAt') or '')[:10], proj, cid, m)
    rec('cursor', n, f)

def ex_devin(out):
    # Devin 两个客户端：
    #   CLI → %APPDATA%\devin\cli\sessions.db 的 prompt_history（timestamp 是 epoch 秒；
    #         sessions.working_directory 给项目名，is_shell=1 是 shell 输入不算原话）
    #   GUI → %APPDATA%\devin\User\acp-messages\*.db，每库一会话；messages 表
    #         kind=user_message 的 payload.content[].content.text 是原话，
    #         _meta['cognition.ai/timestamp'] 是 ISO 时间；项目目录从工具调用 payload 的 cwd 反推
    n = f = 0
    appdata = os.environ.get('APPDATA') or os.path.join(H, 'AppData', 'Roaming')
    db = os.path.join(appdata, 'devin', 'cli', 'sessions.db')
    if os.path.isfile(db):
        try:
            con = sqlite3.connect(db)
            sess_proj = {}
            for sid, wd in con.execute('select id, working_directory from sessions'):
                sess_proj[sid] = os.path.basename((wd or '').rstrip('\\/')) or (sid or '')[:8]
            for content, ts, sid in con.execute('select content, timestamp, session_id from prompt_history where is_shell = 0'):
                n += write(out, 'devin-cli', d2s(ts), sess_proj.get(sid, ''), sid or '', clean(str(content)))
            con.close()
            f += 1
        except Exception as e:
            print('devin-cli err', e)
    for db in glob.glob(os.path.join(appdata, 'devin', 'User', 'acp-messages', '*.db')):
        f += 1
        sid = os.path.splitext(os.path.basename(db))[0]
        # 部分 user_message_chunk 没有 _meta 时间戳——沿用会话内上一条消息的时间，兜底取文件 mtime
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
                if kind != 'user_message':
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
                n += write(out, 'devin-gui', d2s(last_ts) or fb_date, proj or sid[:8], sid, clean('\n'.join(texts)))
            con.close()
        except Exception as e:
            print('devin-gui err', os.path.basename(db), e)
    rec('devin', n, f)


ALL = [ex_codex, ex_claude, ex_qwen, ex_workbuddy, ex_zcode, ex_grok, ex_pi, ex_atomcode, ex_antigravity, ex_catpaw, ex_dsh, ex_cursor, ex_devin]


def freshness_check():
    """新鲜度对账：某 agent 的会话文件最近还在更新，但提取到的最新原话停在几天前，
    大概率是新版本换了存法或有目录没适配（antigravity-cli 漏采 181 条的教训）。
    只警告不拦截；没提取到任何话的 agent 不查（grok 之类本来就无正文）。"""
    try:
        import detect_agents as det
    except Exception:
        return
    latest = {}
    try:
        with open(OUT, encoding='utf-8') as fh:
            for line in fh:
                try: o = json.loads(line)
                except Exception: continue
                a, d = o.get('agent', ''), o.get('date', '')
                if a and d and d > latest.get(a, ''):
                    latest[a] = d
    except OSError:
        return
    warn = 0
    for a, d in sorted(latest.items()):
        cfg = det.AGENT_PATTERNS.get(a)
        if not cfg:
            continue
        try:
            d_day = datetime.date.fromisoformat(d)
        except ValueError:
            continue
        newest = ''
        for pat in cfg.get('patterns', []):
            for fp in glob.glob(os.path.join(H, pat)):
                try:
                    mt = datetime.date.fromtimestamp(os.path.getmtime(fp)).isoformat()
                except OSError:
                    continue
                if mt > newest:
                    newest = mt
        if not newest or newest <= d:
            continue
        try:
            gap = (datetime.date.fromisoformat(newest) - d_day).days
        except ValueError:
            continue
        if gap > 3:
            warn += 1
            print('⚠ 新鲜度对账：%-14s 会话文件最近改到 %s，但提取到的最新原话停在 %s（差 %d 天）'
                  % (a, newest, d, gap))
            print('  可能有新的存档位置没适配——先跑 python scripts/detect_agents.py 对比文件数。')
    if not warn:
        print('新鲜度对账：各 agent 的会话文件和提取结果对得上。')


if __name__ == '__main__':
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as out:
        for fn in ALL:
            try:
                fn(out)
            except Exception as e:
                print(fn.__name__, 'ERR', e)
    print('===== stats =====')
    total = 0
    for a, (n, f) in sorted(stats.items()):
        print('%-14s msgs=%6d files=%d' % (a, n, f))
        total += n
    print('TOTAL user msgs:', total)
    freshness_check()
