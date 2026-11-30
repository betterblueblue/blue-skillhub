# -*- coding: utf-8 -*-
"""wm · 言镜（wordmirror）——记账/写回 + 按意思搜 + 数据绑定的命令行工具。

查旧话、看数据、出报告、提取存档，这些活 AI 按 SKILL.md / references 自己干（逐个脚本跑），
不在这做编排。这里只留 AI 干不了、或必须保格式的命令：

记账 / 写回（只走命令，保证格式对、坏行拦得住）：
    python wm.py promise           看说过要做的事
    python wm.py promise add 要做的事 / promise done 关键词 / promise drop 关键词
    python wm.py wb add "事实" --topic 主题 [--agent 工具名] [--kind decision --reason 理由 --revisit 重开条件]  记下一条确认过的事
    python wm.py wb list           看记下的事
    python wm.py corr add "纠正内容" --rule 以后怎么做   记一条确认过的 Agent 纠正
    python wm.py corr list         看纠正记录

按意思搜（向量，AI 现场算不了）：
    python wm.py vec build [--update] / vec query "问题" / vec status

断点（初始化/更新做到哪一步，中断后接着做）：
    python wm.py progress start / progress done <步骤> [--note 说明] / progress

归属核对（写报告时确认一句话说的是谁/哪件事）：
    python wm.py ctx <sid> <YYYY-MM-DD> [--n 前后各几条]   打印同会话该日前后的原话

数据绑定（数据在别处时接上）：
    python wm.py bind <仓库根> / bind --clear

设计原则（references/DESIGN.md）：每人自己跑自己的；数据全程在自己电脑上；不写死路径。
"""
import os, sys, subprocess, json, datetime, re

from _common import BASE, BASE_SOURCE, DATA, PRODUCTS, WORDS, topic, read_jsonl, valid_date

def _promises_file():
    """账本分两层：在仓库实例目录里干活 → 全局 data/；在其他项目目录 → 该目录 .wordmirror/。"""
    cwd = os.getcwd()
    if os.path.normcase(os.path.abspath(cwd)) == os.path.normcase(os.path.abspath(BASE)):
        return os.path.join(DATA, 'promises.jsonl')
    return os.path.join(cwd, '.wordmirror', 'promises.jsonl')

def _ledger_paths():
    """开场/查询要看的所有账本：当前项目层 + 全局层（去重）。"""
    paths = [_promises_file()]
    g = os.path.join(DATA, 'promises.jsonl')
    if os.path.normcase(os.path.abspath(g)) != os.path.normcase(os.path.abspath(paths[0])):
        paths.append(g)
    return paths


def cmd_vec(args):
    """语义检索入口。转发给 vecsearch.py（依赖 chromadb + sentence-transformers，本机跑）。"""
    sub = args[0] if args else 'status'
    rp = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'vecsearch.py')
    r = subprocess.run([sys.executable, rp, sub] + args[1:])
    sys.exit(r.returncode)


def cmd_bind(args):
    """数据在别处时，用 bind 把两者接上。指针在 ~/.wordmirror/bind.json。"""
    home = os.path.join(os.path.expanduser('~'), '.wordmirror')
    bind_p = os.path.join(home, 'bind.json')
    if args and args[0] == '--clear':
        if os.path.isfile(bind_p):
            os.remove(bind_p)
            print('已解绑：%s 已删除。定位回到默认顺序（见 references/data-locations.md）。' % bind_p)
        else:
            print('本来就没有绑定（%s 不存在）。' % bind_p)
        return
    if not args:
        print('用法：python wm.py bind <完整仓库根目录>   # 绑定已有数据（该目录下须有 data/）')
        print('      python wm.py bind --clear            # 解绑')
        return
    target = os.path.abspath(args[0])
    if not os.path.isdir(os.path.join(target, 'data')):
        print('%s 下面没有 data/——要指向完整仓库的根目录（里面应有 data/corpus_dedup.jsonl）。' % target)
        sys.exit(1)
    os.makedirs(home, exist_ok=True)
    with open(bind_p, 'w', encoding='utf-8') as f:
        json.dump({'home': target}, f, ensure_ascii=False)
    print('已绑定：%s（指针写在 %s）' % (target, bind_p))
    print('之后查旧话、生成网页、记账都用这份数据了。')
    print('解绑：python wm.py bind --clear')

# ===== 写回（"记住这个"——走命令保证格式，见 writeback-protocol.md 硬门槛）=====

def _wb_rows(path, strict=False):
    """读全部写回行；strict 时坏行直接拦下（写操作不许碰坏文件）。"""
    rows = []
    if os.path.exists(path):
        for i, line in enumerate(open(path, encoding='utf-8'), 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                if strict:
                    print('写回文件 %s 第 %d 行不是合法 JSON。先手工修复或删掉那行，我不替你静默改账。' % (path, i))
                    sys.exit(1)
                print('警告：第 %d 行不是合法 JSON，跳过' % i)
    return rows


def cmd_wb(args):
    if not args or args[0] not in ('add', 'list'):
        print('用法：python wm.py wb add "事实内容" --topic 主题 [--ref 依据] [--date 原始日期] [--agent 工具名]')
        print('                          [--kind decision --reason 理由 --revisit 重开条件] [--supersedes 旧id]')
        print('      python wm.py wb list           # 看已写回的事实（被 supersedes 顶替的旧条不显示）')
        return
    wb_p = os.path.join(DATA, 'user_writebacks.jsonl')
    if args[0] == 'list':
        rows = _wb_rows(wb_p)
        if not rows:
            print('还没有写回记录。')
            return
        dead = {o.get('supersedes') for o in rows if o.get('supersedes')}
        alive = [o for o in rows if o.get('id') not in dead]
        for o in alive[-20:]:
            print('  %s | %-18s | %s | %s' % (o.get('id', '(无id·不可supersedes)'), o.get('date', '?'),
                                            o.get('source', o.get('topic', '?')), o.get('msg', '')[:60]))
        if len(alive) > 20:
            print('  …（共 %d 条在生效，另有 %d 条已被新条目顶替，显示最近 20 条）' % (len(alive), len(rows) - len(alive)))
        return
    # add：解析 --topic/--ref/--agent/--date/--supersedes 等选项，其余为内容
    text, topic, ref, agent = [], 'general', '', 'cli'
    kind, reason, revisit, status, src_date, supersedes = '', '', '', '', '', ''
    i = 1
    while i < len(args):
        if args[i] == '--topic' and i + 1 < len(args):
            topic = args[i + 1]; i += 2
        elif args[i] == '--ref' and i + 1 < len(args):
            ref = args[i + 1]; i += 2
        elif args[i] == '--agent' and i + 1 < len(args):
            agent = args[i + 1]; i += 2
        elif args[i] == '--kind' and i + 1 < len(args):
            kind = args[i + 1]; i += 2
        elif args[i] == '--reason' and i + 1 < len(args):
            reason = args[i + 1]; i += 2
        elif args[i] == '--revisit' and i + 1 < len(args):
            revisit = args[i + 1]; i += 2
        elif args[i] == '--status' and i + 1 < len(args):
            status = args[i + 1]; i += 2
        elif args[i] == '--date' and i + 1 < len(args):
            src_date = args[i + 1]; i += 2
        elif args[i] == '--supersedes' and i + 1 < len(args):
            supersedes = args[i + 1]; i += 2
        else:
            text.append(args[i]); i += 1
    msg = ' '.join(text).strip()
    if not msg:
        print('内容不能为空。用法：python wm.py wb add "事实内容" --topic 主题')
        sys.exit(1)
    if src_date and not valid_date(src_date):
        print('原始日期必须是有效的 YYYY-MM-DD。')
        sys.exit(1)
    os.makedirs(DATA, exist_ok=True)
    rows = _wb_rows(wb_p, strict=True)  # 写操作前查损：不修复也不吞坏行
    if supersedes and not any(o.get('id') == supersedes for o in rows):
        print('--supersedes 指向的 id「%s」不存在，未写入。先用 wb list 查现存条目的 id。' % supersedes)
        sys.exit(1)
    row = {'id': 'wb-' + datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'),
           'date': src_date or datetime.date.today().isoformat(), 'source': agent,
           'topic': topic, 'msg': msg, 'ref': ref or '用户当次确认'}
    if kind:
        row['kind'] = kind
    if reason:
        row['reason'] = reason
    if revisit:
        row['revisit_when'] = revisit
    if status:
        row['status'] = status
    if supersedes:
        row['supersedes'] = supersedes
    with open(wb_p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    print('记下了：%s（%s）' % (msg, wb_p))
    if supersedes:
        print('  旧条目 %s 已被它顶替——旧行保留可查，不再生效。' % supersedes)



# ===== 纠正记录（用户确认后，记住以后别再犯） =====
def cmd_corr(args):
    if not args or args[0] not in ('add', 'list'):
        print('用法：python wm.py corr add "纠正内容" --rule "以后怎么做" [--ref 依据] [--agent 工具名]')
        print('      python wm.py corr list')
        return
    p = os.path.join(DATA, 'profile', 'corrections.jsonl')
    if args[0] == 'list':
        if not os.path.exists(p):
            print('还没有纠正记录。')
            return
        for line in open(p, encoding='utf-8'):
            try:
                row = json.loads(line)
            except Exception:
                continue
            print('  %s | %s' % (row.get('date', '?'), row.get('rule', row.get('correction', ''))))
        return
    text, rule, ref, agent = [], '', '', 'cli'
    i = 1
    while i < len(args):
        if args[i] == '--rule' and i + 1 < len(args):
            rule = args[i + 1]; i += 2
        elif args[i] == '--ref' and i + 1 < len(args):
            ref = args[i + 1]; i += 2
        elif args[i] == '--agent' and i + 1 < len(args):
            agent = args[i + 1]; i += 2
        else:
            text.append(args[i]); i += 1
    correction = ' '.join(text).strip()
    if not correction or not rule:
        print('纠正内容和 --rule 不能为空。')
        sys.exit(1)
    os.makedirs(os.path.dirname(p), exist_ok=True)
    if os.path.exists(p):
        for n, line in enumerate(open(p, encoding='utf-8'), 1):
            if line.strip():
                try: json.loads(line)
                except Exception:
                    print('纠正记录 %s 第 %d 行不是合法 JSON。先修复，不静默改账。' % (p, n))
                    sys.exit(1)
    row = {'date': datetime.date.today().isoformat(), 'agent': agent,
           'correction': correction, 'rule': rule, 'ref': ref or '用户当次确认'}
    with open(p, 'a', encoding='utf-8') as f:
        f.write(json.dumps(row, ensure_ascii=False) + '\n')
    print('记下了这条纠正：%s（%s）' % (rule, p))


# ===== 欠账本（说要做的事，两层：项目 + 全局）=====

def _load_promises(path, strict=False):
    out = []
    if os.path.exists(path):
        for i, line in enumerate(open(path, encoding='utf-8'), 1):
            line = line.strip()
            if not line:
                continue
            try:
                o = json.loads(line)
            except Exception:
                if strict:
                    # 写操作不许碰损坏的账本——重写整份文件会把坏行永久吞掉
                    print('账本 %s 第 %d 行不是合法 JSON。先手工修复或删掉那行再操作，我不替你静默改账。' % (path, i))
                    sys.exit(1)
                print('警告：欠账本 %s 第 %d 行不是合法 JSON，跳过（查询不受影响）' % (path, i))
                continue
            o['_line'] = i
            out.append(o)
    return out

def _ledger_tag(path):
    """项目账本 = 当前目录 .wordmirror 下的那本；其余（含默认 ~/.wordmirror）都算全局账本。"""
    proj = os.path.join(os.getcwd(), '.wordmirror', 'promises.jsonl')
    return '项目账本' if os.path.normcase(os.path.abspath(path)) == os.path.normcase(os.path.abspath(proj)) else '全局账本'

def _tracker_note(today):
    """档案 tracker 里的搁置事项也报一声——只读提醒，不动账（SKILL.md 开工检查的数据源）。"""
    try:
        tr = json.load(open(os.path.join(DATA, 'tracker_items.json'), encoding='utf-8'))
        tr = tr if isinstance(tr, list) else tr.get('items', [])
        st = sorted((r for r in tr if r.get('status') == 'stalled'), key=lambda r: r.get('date', ''))
    except Exception:
        return
    if not st:
        return
    r0 = st[0]
    days = (today - datetime.date.fromisoformat(r0['date'])).days if r0.get('date') else '?'
    print('另外，还记着 %d 件事一直没动，最老一件：' % len(st))
    print('  %s 记的（%d 天）| %s' % (r0.get('date', '?'), days, r0.get('title', r0.get('desc', ''))))

def cmd_promise(args):
    if not args:
        infos = [(path, _load_promises(path)) for path in _ledger_paths()]
        rows = []
        for path, items in infos:
            for o in items:
                if o.get('status') == 'open':
                    rows.append((_ledger_tag(path), o))
        today = datetime.date.today()
        if not rows:
            print('没有还没做完的事。')
            _tracker_note(today)
            return
        rows.sort(key=lambda t: t[1].get('date', ''))
        tag_plain = {'全局账本': '全局', '项目账本': '这个目录'}
        print('还没做完的事 %d 件（从老到新）:' % len(rows))
        for tag, o in rows:
            days = (today - datetime.date.fromisoformat(o['date'])).days if o.get('date') else '?'
            print('  [%s] %s 记的（%d 天）| %s' % (tag_plain.get(tag, tag), o.get('date', '?'), days, o.get('text', '')))
        _tracker_note(today)
        return
    sub = args[0]
    if sub == 'add':
        # 解析可选元数据 --agent/--date/--proj/--ref，其余为要做的事
        text_parts, agent, src_date, proj, ref = [], 'cli', '', '', ''
        i = 1
        while i < len(args):
            if args[i] == '--agent' and i + 1 < len(args):
                agent = args[i + 1]; i += 2
            elif args[i] == '--date' and i + 1 < len(args):
                src_date = args[i + 1]; i += 2
            elif args[i] == '--proj' and i + 1 < len(args):
                proj = args[i + 1]; i += 2
            elif args[i] == '--ref' and i + 1 < len(args):
                ref = args[i + 1]; i += 2
            else:
                text_parts.append(args[i]); i += 1
        text = ' '.join(text_parts).strip()
        if not text:
            print('用法：python wm.py promise add 要做的事 [--agent 工具名] [--date 原始日期] [--proj 项目] [--ref 原话]')
            sys.exit(1)
        if src_date and not valid_date(src_date):
            print('原始日期必须是有效的 YYYY-MM-DD。')
            sys.exit(1)
        pf = _promises_file()
        os.makedirs(os.path.dirname(pf), exist_ok=True)
        # 坏行拦截：写操作前确认现有文件每行都合法（写入不修复也不吞坏行），与 wb add 对齐
        if os.path.exists(pf):
            for i, line in enumerate(open(pf, encoding='utf-8'), 1):
                line = line.strip()
                if line:
                    try:
                        json.loads(line)
                    except Exception:
                        print('欠账本 %s 第 %d 行不是合法 JSON。先手工修复或删掉那行，我不替你静默改账。' % (pf, i))
                        sys.exit(1)
        row = {'date': src_date or datetime.date.today().isoformat(), 'text': text,
               'status': 'open', 'agent': agent}
        if proj:
            row['proj'] = proj
        if ref:
            row['ref'] = ref
        with open(pf, 'a', encoding='utf-8') as f:
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
        print('记下了：%s（%s）' % (text, pf))
    elif sub == 'revise':
        kw_parts, updates = [], {}
        i = 1
        while i < len(args):
            if args[i] in ('--date', '--proj', '--ref') and i + 1 < len(args):
                key = {'--date': 'date', '--proj': 'proj', '--ref': 'ref'}[args[i]]
                updates[key] = args[i + 1]
                i += 2
            else:
                kw_parts.append(args[i]); i += 1
        kw = ' '.join(kw_parts).strip()
        # 仅用于修正已登记事项的来源元数据，不改变状态或历史原话
        if not kw or not updates:
            print('用法：python wm.py promise revise 关键词 [--date 原始日期] [--proj 项目] [--ref 原话]')
            sys.exit(1)
        if 'date' in updates and not valid_date(updates['date']):
            print('原始日期必须是有效的 YYYY-MM-DD。')
            sys.exit(1)
        hits = []
        for pf in _ledger_paths():
            items = _load_promises(pf, strict=True)
            for o in items:
                if kw in o.get('text', ''): hits.append((pf, items, o))
        if len(hits) != 1:
            print('关键词命中 %d 条，未修改；请使用能唯一定位事项的关键词。' % len(hits))
            sys.exit(1)
        pf, items, hit = hits[0]
        hit.update(updates)
        with open(pf, 'w', encoding='utf-8') as f:
            for o in items:
                line = dict(o); line.pop('_line', None)
                f.write(json.dumps(line, ensure_ascii=False) + '\n')
        print('已修正：%s（%s）' % (hit['text'], pf))
        return
    elif sub in ('done', 'drop'):
        kw_parts, closed_date = [], ''
        i = 1
        while i < len(args):
            if args[i] == '--date' and i + 1 < len(args):
                closed_date = args[i + 1]; i += 2
            else:
                kw_parts.append(args[i]); i += 1
        kw = ' '.join(kw_parts).strip()
        if not kw:
            print('必须给关键词，否则分不清要划哪笔。用法：python wm.py promise done 关键词 [--date YYYY-MM-DD]')
            sys.exit(1)
        if closed_date and not valid_date(closed_date):
            print('收线日期必须是有效的 YYYY-MM-DD。')
            sys.exit(1)
        # 先扫两层账本，收集全部 open 命中项（先不划，避免静默划错）
        hits = []  # (pf, items, o)
        for pf in _ledger_paths():
            items = _load_promises(pf, strict=True)  # 写操作前严格查损，坏账本宁可停也不吞
            for o in items:
                if o.get('status') == 'open' and kw in o.get('text', ''):
                    hits.append((pf, items, o))
        if not hits:
            print('没找到开着的事里含「%s」的。' % kw)
            sys.exit(1)
        if len(hits) > 1:
            print('关键词「%s」命中 %d 条开着的事项——为避免划错，先停手不划。请用更精确的关键词重跑，或按下面清单确认要划哪条：' % (kw, len(hits)))
            for n, (pf, _, o) in enumerate(hits, 1):
                print('  %d) [%s] %s 记的（%s）| %s' % (n, _ledger_tag(pf), o.get('date', '?'), pf, o.get('text', '')))
            sys.exit(1)
        pf, items, hit = hits[0]
        hit['status'] = 'closed' if sub == 'done' else 'dropped'
        hit['closed_date'] = closed_date or datetime.date.today().isoformat()
        with open(pf, 'w', encoding='utf-8') as f:
            for o in items:
                line = dict(o); line.pop('_line', None)
                f.write(json.dumps(line, ensure_ascii=False) + '\n')
        print('划掉了：%s（收线日 %s，%s）' % (hit['text'], hit['closed_date'], pf))
        return
    else:
        print('用法：python wm.py promise / promise add 文本 / promise done 关键词')

PROGRESS_STEPS = ['detect', 'extract_user', 'extract_ai', 'dedup', 'sessions', 'stats', 'materials',
                  'brief', 'distill', 'promises', 'insights', 'critic', 'render', 'self_check']

def _progress_file():
    return os.path.join(DATA, 'progress.json')

def cmd_progress(args):
    """初始化/更新的断点：每做完一步记一笔，中断后从下一步接着做。"""
    pf = _progress_file()
    state = {}
    if os.path.exists(pf):
        try:
            state = json.load(open(pf, encoding='utf-8'))
        except Exception:
            print('progress.json 坏了，先 `python wm.py progress start` 重开一轮')
            sys.exit(1)
    sub = args[0] if args else ''
    if sub == 'start':
        state = {'started': datetime.datetime.now().isoformat(timespec='seconds'), 'steps': {}}
    elif sub == 'done':
        if len(args) < 2 or args[1] not in PROGRESS_STEPS:
            print('用法：python wm.py progress done <步骤> [--note 说明]；步骤只能是：%s' % ' / '.join(PROGRESS_STEPS))
            sys.exit(1)
        if 'started' not in state:
            print('还没开始一轮，先 `python wm.py progress start`')
            sys.exit(1)
        note = args[args.index('--note') + 1] if '--note' in args and args.index('--note') + 1 < len(args) else ''
        state['steps'][args[1]] = {'at': datetime.datetime.now().isoformat(timespec='seconds'), 'note': note}
    elif sub:
        print('用法：python wm.py progress / progress start / progress done <步骤> [--note 说明]')
        sys.exit(1)
    if sub:
        os.makedirs(os.path.dirname(pf), exist_ok=True)
        with open(pf, 'w', encoding='utf-8') as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
    if 'started' not in state:
        print('没有进行中的一轮。')
        return
    done = state.get('steps', {})
    todo = [s for s in PROGRESS_STEPS if s not in done]
    print('这一轮 %s 开始，已完成 %d/%d 步' % (state['started'], len(PROGRESS_STEPS) - len(todo), len(PROGRESS_STEPS)))
    print('下一步：%s' % todo[0] if todo else '全部完成')

def cmd_ctx(args):
    """归属核对：打印同一会话在某日前后的用户原话及同日关联 AI 回复线索。
    写报告前用它回看双向语境，确认实体归属与纠错关系。"""
    if len(args) < 2:
        print('用法：python wm.py ctx <sid> <YYYY-MM-DD> [--n 前后各几条]')
        return
    sid, date = args[0], args[1]
    n = 8
    if '--n' in args:
        i = args.index('--n')
        n = int(args[i + 1])
    all_rows, _ = read_jsonl(os.path.join(DATA, 'corpus_dedup.jsonl'))
    rows = [o for o in all_rows if str(o.get('sid', '')).startswith(sid)]
    if not rows:
        print('没找到 sid 以 %s 开头的会话' % sid)
        return
    idx = next((i for i, o in enumerate(rows) if str(o.get('date', '')).startswith(date)), None)
    if idx is None:
        print('这个会话里没有 %s 的消息；共 %d 条，范围 %s ~ %s'
              % (date, len(rows), rows[0].get('date'), rows[-1].get('date')))
        return
    print('=== 用户原话（同会话上下文）===')
    for i in range(max(0, idx - n), min(len(rows), idx + n + 1)):
        o = rows[i]
        mark = '→' if str(o.get('date', '')).startswith(date) else ' '
        print('%s [用户] %s %s | %s' % (mark, o.get('date', ''), o.get('agent', ''),
                                       (o.get('msg') or '').replace('\n', ' ')[:140]))
    ai_rows, _ = read_jsonl(os.path.join(DATA, 'ai_messages.jsonl'))
    rel_ai = [o for o in ai_rows if str(o.get('sid', '')).startswith(sid) and str(o.get('date', '')).startswith(date)]
    if rel_ai:
        print('=== 同会话同日 AI 回复线索（无精确轮次顺序，仅供核对）===')
        for o in rel_ai[:5]:
            print('  [AI  ] %s %s | %s' % (o.get('date', ''), o.get('agent', ''),
                                          (o.get('msg') or '').replace('\n', ' ')[:180]))


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == 'ctx':
        cmd_ctx(sys.argv[2:])
    elif cmd == 'promise':
        cmd_promise(sys.argv[2:])
    elif cmd == 'bind':
        cmd_bind(sys.argv[2:])
    elif cmd == 'vec':
        cmd_vec(sys.argv[2:])
    elif cmd == 'wb':
        cmd_wb(sys.argv[2:])
    elif cmd == 'corr':
        cmd_corr(sys.argv[2:])
    elif cmd == 'progress':
        cmd_progress(sys.argv[2:])
    else:
        print('不认识的命令：%s' % cmd)
        print(__doc__)

if __name__ == '__main__':
    main()
