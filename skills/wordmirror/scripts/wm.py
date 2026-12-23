# -*- coding: utf-8 -*-
"""wm · 言镜（wordmirror）——记账/写回 + 按意思搜 + 数据绑定的命令行工具。

查旧话、看数据、出报告、提取存档，这些活 AI 按 SKILL.md / references 自己干（逐个脚本跑），
不在这做编排。这里只留 AI 干不了、或必须保格式的命令：

记账 / 写回（只走命令，保证格式对、坏行拦得住）：
    python wm.py open [--port 0] [--no-browser]   打开仅本机可用的行动复盘
    python wm.py sync [--full]   手动更新来龙去脉
    python wm.py memory list / add / toggle / edit / dismiss / export   查看、修改或导出 AI 记忆卡
    python wm.py letter list [--all]   查看已收藏的阶段来信与年度长信
    python wm.py letter pack [--year YYYY] [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--as-of YYYY-MM-DD] [--json]
        只读生成年度朋友长信底料包（覆盖、节奏、片段候选、防踩雷底账）
    python wm.py letter verify --title 标题 --date YYYY-MM-DD (--body 正文 | --body-file 文件或-)
        [--kind annual|stage] [--year YYYY | --from YYYY-MM-DD --to YYYY-MM-DD] [--anchor 原话|msg_id ...] [--json]
        写信前先核验：年度长信要求每处「」引文都有逐字对应的用户原话出处
    python wm.py letter save --title 标题 --date YYYY-MM-DD (--body 正文 | --body-file 文件或-)
        [--kind annual|stage] [--year YYYY | --from YYYY-MM-DD --to YYYY-MM-DD] [--anchor 原话|msg_id ...]
        收藏来信；--body-file 按 UTF-8 读取（自动去 BOM）并规范换行，传 - 从标准输入读取
    python wm.py web-prompt [--save 路径]   输出可直接复制给网页 AI 的补充记忆提示词（可选保存到文件）
    python wm.py letter remove / restore / rebut   移出、恢复或反驳已收藏来信
    python wm.py story list / show / merge / split / edit / exclude / undo   查阅和纠正事项
    python wm.py shelved list / drop / promote   查看、放下或重新开始搁置想法
    python wm.py promise           看说过要做的事
    python wm.py promise add 要做的事 / promise done 关键词 / promise drop 关键词
    python wm.py wb add "事实" --topic 主题 [--agent 工具名] [--kind decision --reason 理由 --revisit 重开条件]  记下一条确认过的事
    python wm.py wb list [--topic 主题] [--kind 类型] [--all]   看生效的记录，--all 显示全部正文
    python wm.py theme add <id> --name 名称 [--reactivate] / theme list / theme archive <id>
    python wm.py theme link / exclude / skip / view / compare   归类、查阅和对照主题
    python wm.py review pack [--theme 主题] [--since YYYY-MM-DD] [--json]   回头查账
    python wm.py insight list [--all] / insight set <id> confirmed|dismissed|archived [--reply 回应]
    python wm.py corr add "纠正内容" --rule 以后怎么做   记一条确认过的 Agent 纠正
    python wm.py corr list         看纠正记录
    python wm.py freeze add "名称" --mode pause|drop [--until YYYY-MM-DD] / list / wake <id> / drop <id>   停工单
    python wm.py bet add "方向名" --deadline YYYY-MM-DD --win 过线条件 --stop 撤退条件 / list / settle <id> continue|pivot|drop --result 真实成绩单
    python wm.py audit [--from YYYY-MM-DD] [--to YYYY-MM-DD] [--theme 主题] [--json]   回看交卷和准备线索
    python wm.py gate "新方向" [--keywords 词1,词2] [--months 12] [--json]   开工前查旧账

按意思搜（向量，AI 现场算不了）：
    python wm.py vec build [--update] / vec query "问题" / vec status

断点（初始化/更新做到哪一步，中断后接着做）：
    python wm.py progress start / progress done <步骤> [--note 说明] / progress

归属核对（写报告时确认一句话说的是谁/哪件事）：
    python wm.py ctx <msg_id 或 sid> [YYYY-MM-DD] [--agent 工具] [--around 15 | --all]

数据绑定（数据在别处时接上）：
    python wm.py bind <仓库根> / bind --clear

设计原则（references/DESIGN.md）：每人自己跑自己的；数据全程在自己电脑上；不写死路径。
"""
import os, sys, subprocess, json, datetime, re
import argparse
from contextlib import ExitStack
from pathlib import Path
import _common as common
from _registry import norm_agent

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

def _check_supersedes(rows, row):
    existing = {r.get('id') for r in rows}
    ids = row.get('supersedes', [])
    for key in ids if isinstance(ids, list) else [ids]:
        if key not in existing:
            raise ValueError(f'--supersedes 指向的 id「{key}」不存在，未写入。先用 wb list 查现存条目的 id。')


def cmd_wb(args):
    if not args or args[0] not in ('add', 'list'):
        print('用法：python wm.py wb add "事实内容" --topic 主题 [--ref 依据] [--date 原始日期] [--agent 工具名]')
        print('                          [--kind decision --reason 理由 --revisit 重开条件] [--supersedes 旧id]')
        print('      python wm.py wb list [--topic 主题] [--kind 类型] [--all]  # 只列生效记录，--all 显示全部正文')
        return
    wb_p = os.path.join(DATA, 'user_writebacks.jsonl')
    if args[0] == 'list':
        parser = _Parser(prog='wm.py wb list')
        parser.add_argument('--topic')
        parser.add_argument('--kind')
        parser.add_argument('--all', action='store_true')
        opts = parser.parse_args(args[1:])
        alive, replaced, bad = common.read_active_writebacks(DATA)
        if opts.topic is not None:
            alive = [r for r in alive if r.get('topic') == opts.topic]
        if opts.kind is not None:
            alive = [r for r in alive if r.get('kind', 'fact') == opts.kind]
        if bad:
            print('警告：跳过 %d 条损坏的写回记录' % bad)
        if not alive:
            print('还没有写回记录。')
            return
        for o in alive if opts.all else alive[-20:]:
            msg = o.get('msg', '')
            print('  %s | %-18s | %s | %s' % (o.get('id', '(无id·不可supersedes)'), o.get('date', '?'),
                                            o.get('source', o.get('topic', '?')), msg if opts.all else msg[:60]))
        if not opts.all and len(alive) > 20:
            print('  …（共 %d 条在生效，另有 %d 条已被新条目顶替，显示最近 20 条）' % (len(alive), len(replaced)))
        return
    # add：解析 --topic/--ref/--agent/--date/--supersedes 等选项，其余为内容
    text, options, supersedes = [], {}, []
    tokens = iter(args[1:])
    for token in tokens:
        if not token.startswith('--'):
            text.append(token)
            continue
        if token not in ('--topic', '--ref', '--agent', '--kind', '--reason', '--revisit', '--status', '--date', '--supersedes'):
            raise ValueError(f'未知选项：{token}')
        value = next(tokens, '')
        if not value.strip() or value.startswith('--'):
            raise ValueError(f'{token} 缺少参数值。')
        if token == '--supersedes':
            supersedes.append(value)
        else:
            options[token[2:]] = value
    src_date = options.get('date')
    msg = ' '.join(text).strip()
    if not msg:
        print('内容不能为空。用法：python wm.py wb add "事实内容" --topic 主题')
        sys.exit(1)
    if src_date and not valid_date(src_date):
        print('原始日期必须是有效的 YYYY-MM-DD。')
        sys.exit(1)
    common.assert_not_in_skill_dir(wb_p)
    row = {'id': 'wb-' + datetime.datetime.now().strftime('%Y%m%d%H%M%S%f'),
           'date': src_date or datetime.date.today().isoformat(), 'source': options.get('agent', 'cli'),
           'topic': options.get('topic', 'general'), 'msg': msg, 'ref': options.get('ref', '用户当次确认')}
    for key in ('kind', 'reason', 'revisit', 'status'):
        if key in options:
            row['revisit_when' if key == 'revisit' else key] = options[key]
    if supersedes:
        row['supersedes'] = supersedes[0] if len(supersedes) == 1 else supersedes
    common.append_jsonl_atomic(wb_p, row, validate=_check_supersedes)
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
    common.assert_not_in_skill_dir(p)
    row = {'date': datetime.date.today().isoformat(), 'agent': agent,
           'correction': correction, 'rule': rule, 'ref': ref or '用户当次确认'}
    common.append_jsonl_atomic(p, row)
    print('记下了这条纠正：%s（%s）' % (rule, p))


# ===== 欠账本（说要做的事，两层：项目 + 全局）=====

def _load_promises(path):
    rows, bad = read_jsonl(path)
    if bad:
        print(f'警告：欠账本 {path} 有 {bad} 行不是合法 JSON，已跳过。')
    return rows


def _update_promise(kw, updates, *, only_open):
    # 两层账本一起查重；按固定顺序锁住，直到唯一命中的记录保存完毕。
    paths = sorted({os.path.realpath(p) for p in _ledger_paths()}, key=os.path.normcase)
    hits = []
    with ExitStack() as locks:
        for pf in paths:
            if not os.path.exists(pf):
                continue
            common.assert_not_in_skill_dir(pf)
            locks.enter_context(common.file_lock(pf))
            items = common.read_ledger(pf, fail_fast=True)
            for item in items:
                if (not only_open or item.get('status') == 'open') and kw in item.get('text', ''):
                    hits.append((pf, items, item))
        if len(hits) != 1:
            if only_open and not hits:
                raise ValueError(f'没找到开着的事里含「{kw}」的。')
            for n, (pf, _, item) in enumerate(hits, 1):
                print('  %d) [%s] %s 记的（%s）| %s' % (n, _ledger_tag(pf), item.get('date', '?'), pf, item.get('text', '')))
            raise ValueError(f'关键词「{kw}」命中 {len(hits)} 条，未修改；请使用能唯一定位事项的关键词。')
        pf, items, hit = hits[0]
        hit.update(updates)
        common.atomic_write_jsonl(pf, items)
        return hit, pf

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
        use_global = '--global' in args
        if not use_global and common.is_inside_skill_dir(os.getcwd()):
            sys.exit('不能在技能目录内记项目账。请切换到真实项目目录或显式加 --global。')
        args = [arg for arg in args if arg != '--global']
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
        pf = os.path.join(DATA, 'promises.jsonl') if use_global else _promises_file()
        common.assert_not_in_skill_dir(pf)
        row = {'date': src_date or datetime.date.today().isoformat(), 'text': text,
               'status': 'open', 'agent': agent}
        if proj:
            row['proj'] = proj
        if ref:
            row['ref'] = ref
        common.append_jsonl_atomic(pf, row)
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
        hit, pf = _update_promise(kw, updates, only_open=False)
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
        updates = dict(status='closed' if sub == 'done' else 'dropped',
                       closed_date=closed_date or datetime.date.today().isoformat())
        hit, pf = _update_promise(kw, updates, only_open=True)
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
    parser = argparse.ArgumentParser(prog='wm.py ctx')
    parser.add_argument('target')
    parser.add_argument('date', nargs='?')
    parser.add_argument('--agent', type=norm_agent)
    parser.add_argument('--around', '--n', type=int, default=15)
    parser.add_argument('--all', action='store_true')
    opt = parser.parse_args(args)
    if opt.around < 0:
        parser.error('--around 不能为负数')

    from _desk import context_sessions, order_session_rows
    from _privacy import Privacy
    policy = Privacy(DATA)
    sessions, hit = context_sessions(DATA, policy, agent=opt.agent, msg_id=opt.target)
    keys = list(sessions) if hit else [k for k in sessions if k[1] == opt.target]
    if not keys:
        keys = [k for k in sessions if k[1].startswith(opt.target)]
    shown = False
    for key in keys:
        ordered_rows, mode, uncertain = order_session_rows(sessions[key])
        items = [('用户' if row['role'] == 'user' else 'AI', row) for row in ordered_rows]
        turns = []
        for role, row in items:
            if not turns or role == '用户':
                turns.append([])
            target = row['msg_id'] == hit if hit else not opt.date or row['date'] == opt.date
            turns[-1].append((role, row, target))
        matches = [i for i, turn in enumerate(turns) if any(p[2] for p in turn)]
        if not matches:
            continue
        shown = True
        print(policy.clean('=== %s | sid=%s ===' % key))
        if uncertain:
            if mode == 'ts_uncertain':
                print('多文件或同一时刻的记录无法唯一确定先后，相邻问答对应关系仅供参考。')
            else:
                print('旧记录缺少精确时间顺序，相邻问答对应关系仅供参考。')
        start = 0 if opt.all else max(0, matches[0] - opt.around)
        stop = len(turns) if opt.all else matches[-1] + opt.around + 1
        for i, turn in enumerate(turns[start:stop], start + 1):
            for role, row, target in turn:
                print('%s 第%d轮 [%s] seq=%s msg_id=%s %s | %s' % (
                    '→' if target else ' ', i, role, row.get('seq', '-'), row.get('msg_id', '-'),
                    row.get('date', ''), policy.clean(row['msg'])))
    if not shown:
        sys.exit('找不到符合条件的会话或消息：%s' % opt.target)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, '参数不对，请检查命令：%s\n' % self.format_usage().replace('usage:', '用法：').strip())


def _insight(opts):
    path = os.path.join(DATA, 'profile', 'insights.jsonl')
    if opts.action == 'list':
        rows = read_jsonl(path)[0] if opts.all else common.read_active_insights(DATA)
        if not rows:
            print('还没有符合条件的发现。')
        for row in rows:
            if isinstance(row, dict):
                print(row.get('id', '?'), row.get('status', '?'), row.get('fact') or row.get('text', ''),
                      row.get('user_reply') or row.get('reply', ''))
        return
    common.assert_not_in_skill_dir(path)
    with common.file_lock(path):
        rows = common.read_ledger(path, fail_fast=True)
        matches = [r for r in rows if r.get('id') == opts.id]
        if len(matches) != 1 or not opts.id.strip():
            raise ValueError('找不到这条发现，或编号重复，未修改。')
        row = matches[0]
        row['status'] = opts.status
        legacy = row.pop('reply', None)
        if opts.reply is not None:
            row['user_reply'] = opts.reply
        elif legacy and not row.get('user_reply'):
            row['user_reply'] = legacy
        common.atomic_write_jsonl(path, rows)
    print('已更新发现：' + opts.id)


def _show_pack(result, as_json):
    if as_json:
        print(json.dumps(result, ensure_ascii=False))
        return
    if result.get('hint'):
        print(result['hint'])
    if result.get('split_date'):
        print('从这天起算后段：', result['split_date'])
    if 'reference' in result:
        for key, label in [('reference', '参照'), ('focus', '本次')]:
            print(label + '：' + result[key]['theme_id'])
            _show_pack(result[key], False)
        return
    if 'theme' in result:
        name = result['theme']['name'] + ('（已归档）' if result['theme']['status'] == 'archived' else '')
        print(name, '排除', result['excluded_count'], '暂不归类', result['skipped_count'])
    actions = {'link': '归类', 'exclude': '排除', 'skip': '暂不归类'}
    for link in result.get('theme_links', []):
        print(link['date'], actions[link['action']], link['target_type'], link['target_id'],
              link['agent'], ','.join(link['themes']), link['note'])
    if 'corpus_latest_date' in result:
        print('最近一次对话：', result['corpus_latest_date'] or '暂无')
    labels = {'confirmed_msgs': '已确认原话', 'candidate_msgs': '待确认原话', 'writebacks': '已有记录',
              'open_promises': '未完成', 'closed_promises': '已完成', 'new_records': '新增原话',
              'decisions_and_checks': '决定和待核实事项', 'facts': '事实',
              'superseded_writebacks': '已被替换，勿采用', 'dismissed_insights': '已否认，勿采用'}
    for key, label in labels.items():
        for row in result.get(key, []):
            print(label, ' | '.join(str(row[k]) for k in ('date', 'closed_date', 'id', 'msg_id', 'agent', 'proj',
                  'sid', 'msg', 'text', 'fact', 'link_note', 'reason', 'revisit_when', 'user_reply') if row.get(k)))
    if 'blocked_history' in result:
        _show_pack(result['blocked_history'], False)


def _records(cmd, args):
    import _themes as themes
    parser = _Parser(prog='wm.py ' + cmd)
    sub = parser.add_subparsers(dest='action', required=True)
    if cmd == 'insight':
        sub.add_parser('list').add_argument('--all', action='store_true')
        update = sub.add_parser('set')
        update.add_argument('id')
        update.add_argument('status', choices=['confirmed', 'dismissed', 'archived'])
        update.add_argument('--reply')
        return _insight(parser.parse_args(args))
    project = os.getcwd()
    if cmd == 'review':
        pack = sub.add_parser('pack')
        pack.add_argument('--theme')
        pack.add_argument('--since')
        pack.add_argument('--json', action='store_true')
        opts = parser.parse_args(args)
        return _show_pack(themes.build_review_pack(DATA, opts.theme, opts.since, project), opts.json)
    add = sub.add_parser('add')
    add.add_argument('id')
    add.add_argument('--name', required=True)
    add.add_argument('--reactivate', action='store_true')
    for key in ('boundary', 'keywords', 'dirs'):
        add.add_argument('--' + key)
    sub.add_parser('list').add_argument('--all', action='store_true')
    sub.add_parser('archive').add_argument('id')
    for action in ('link', 'exclude', 'skip'):
        operation = sub.add_parser(action)
        if action != 'skip':
            operation.add_argument('--theme', required=True)
        target = operation.add_mutually_exclusive_group(required=True)
        target.add_argument('--msg')
        target.add_argument('--sid')
        operation.add_argument('--agent', default='')
        operation.add_argument('--note' if action == 'link' else '--reason', dest='note', default='')
    view = sub.add_parser('view')
    view.add_argument('--limit', type=int)
    compare = sub.add_parser('compare')
    choice = compare.add_mutually_exclusive_group()
    choice.add_argument('--with', dest='ref')
    choice.add_argument('--split')
    for p in (view, compare):
        p.add_argument('id')
        p.add_argument('--from', dest='start')
        p.add_argument('--to', dest='end')
        p.add_argument('--json', action='store_true')
    opts = parser.parse_args(args)
    if opts.action == 'list':
        rows = [r for r in themes.load_themes(DATA, True) if opts.all or r['status'] == 'active']
        if not rows:
            print('还没有符合条件的主题。')
        for row in rows:
            print(row['id'], row['name'], row['boundary'], '已归档' if row['status'] == 'archived' else '')
    elif opts.action == 'add':
        row = themes.upsert_theme(DATA, opts.id, opts.name, opts.boundary, opts.keywords, opts.dirs, opts.reactivate)
        print('已保存主题：', row['id'], row['name'])
    elif opts.action == 'archive':
        print('已归档：', themes.archive_theme(DATA, opts.id)['name'])
    elif opts.action in ('link', 'exclude', 'skip'):
        kind = 'msg' if opts.msg is not None else 'sid'
        row = themes.append_theme_link(DATA, opts.action, kind, getattr(opts, kind),
                                       getattr(opts, 'theme', None), opts.agent, opts.note)
        print('已记下归类选择：', row['id'])
    elif opts.action == 'view':
        if opts.limit is not None and opts.limit < 1:
            raise ValueError('显示条数至少为 1。')
        result = themes.collect_theme_view(DATA, opts.id, opts.start, opts.end, project)
        if opts.limit:
            for field in ('confirmed_msgs', 'candidate_msgs'):
                result[field] = result[field][-opts.limit:]
        _show_pack(result, opts.json)
    else:
        result = themes.build_compare_view(DATA, opts.id, opts.ref, opts.split, opts.start, opts.end, project)
        _show_pack(result, opts.json)


class _ActionParser(_Parser):
    def error(self, message):
        if 'YYYY-MM-DD' in message:
            self.exit(2, '日期不对，请填写有效日期，格式为 YYYY-MM-DD。\n')
        super().error(message)


def _action_date(value):
    if not valid_date(value):
        raise argparse.ArgumentTypeError('YYYY-MM-DD')
    return value


def _action_parser(cmd):
    parser = _ActionParser(prog='wm.py ' + cmd, allow_abbrev=False)
    if cmd == 'audit':
        parser.add_argument('--from', dest='start', type=_action_date)
        parser.add_argument('--to', dest='end', type=_action_date)
        parser.add_argument('--theme')
    elif cmd == 'gate':
        parser.add_argument('idea')
        parser.add_argument('--keywords')
        parser.add_argument('--months', type=int, default=12)
    else:
        sub = parser.add_subparsers(dest='action', required=True)
        add = sub.add_parser('add', allow_abbrev=False)
        add.add_argument('title')
        add.add_argument('--theme', default='')
        listing = sub.add_parser('list', allow_abbrev=False)
        listing.add_argument('--all', action='store_true')
        listing.add_argument('--json', action='store_true')
        if cmd == 'freeze':
            add.add_argument('--mode', choices=('pause', 'drop'), required=True)
            add.add_argument('--until', type=_action_date)
            add.add_argument('--reason', default='')
            add.add_argument('--note', default='')
            listing.add_argument('--due', type=_action_date)
            for name in ('wake', 'drop'):
                change = sub.add_parser(name, allow_abbrev=False)
                change.add_argument('id')
                change.add_argument('--reason', default='')
        else:
            add.add_argument('--deadline', type=_action_date, required=True)
            add.add_argument('--win', required=True)
            add.add_argument('--stop', required=True)
            add.add_argument('--first-ship', default='')
            settle = sub.add_parser('settle', allow_abbrev=False)
            settle.add_argument('id')
            settle.add_argument('outcome', choices=('continue', 'pivot', 'drop'))
            settle.add_argument('--result', required=True)
            settle.add_argument('--date', type=_action_date)
        return parser
    parser.add_argument('--json', action='store_true')
    return parser


def _show_action_row(row):
    labels = {'paused': '已暂停', 'woken': '已解封', 'dropped': '已放弃', 'active': '待结算',
              'continue': '继续', 'pivot': '换方向'}
    parts = [row['id'], row['title'], labels[row['status']]]
    if row.get('due'):
        parts.append('已到解封日')
    if row.get('overdue') and row['status'] == 'active':
        parts.append('已超期')
    if row.get('early_wake'):
        parts.append('提前解封')
    for key, label in [('until', '原定解封日'), ('deadline', '截止日'), ('reason', '理由'), ('note', '想法'),
                       ('wake_reason', '变更原因'), ('win_criteria', '过线'), ('stop_criteria', '撤退'),
                       ('first_ship', '第一次交卷'), ('result', '实际结果')]:
        if row.get(key):
            parts.append(label + '：' + str(row[key]))
    print(' | '.join(parts))


def _show_actions(result):
    if isinstance(result, list):
        if not result:
            print('没有符合条件的记录。')
        for row in result:
            _show_action_row(row)
        return
    print(result['note'])
    if 'total_messages' in result:
        print('账本截至：', result['as_of'])
        print('原话', result['total_messages'], '条，交卷线索', result['external_ship_count'],
              '条，准备线索', result['internal_prep_count'], '条。')
        for key, count in result['theme_attention'].items():
            print('主题', key, '命中', count, '条。')
        for month, rows in result['new_starts_by_month'].items():
            for row in rows:
                print(month, '新方向线索', row['msg_id'], row['msg'])
    else:
        print('准备新开：', result['idea'])
        print('其他开工线索', result['other_starts_count'], '条，其他未完成承诺',
              result['other_open_promises_count'], '条。')
    for key, label in [('external_samples', '交卷'), ('internal_samples', '准备'), ('history_samples', '旧话')]:
        for row in result.get(key, []):
            print(label, row['date'], row['agent'], row['sid'], row['msg_id'], row['msg'])
    for key in ('active_bets', 'paused_freezes', 'dropped_freezes'):
        for row in result.get(key, []):
            _show_action_row(row)
    for row in result.get('promises', []):
        print('未完成' if row['status'] == 'open' else '已放弃', row.get('text', ''))
    if 'bet_command_template' in result:
        print('决定开工的话，先填好这张验真卡：')
        print(result['bet_command_template'])


def _actions(cmd, args):
    import _antiloop as actions
    opts = _action_parser(cmd).parse_args(args)
    if cmd == 'audit':
        result = actions.build_audit_view(DATA, opts.start, opts.end, opts.theme, os.getcwd())
    elif cmd == 'gate':
        # 旧命令行还会单独列出“已放弃”的历史，不把它算进未完成承诺。
        result = actions.build_gate_pack(DATA, opts.idea, opts.keywords, opts.months, os.getcwd(), include_dropped=True)
    elif opts.action == 'list':
        if cmd == 'freeze':
            result = actions.list_freezes(DATA, opts.all, opts.due, strict=True)
            if opts.due:
                result = [r for r in result if r['due']]
        else:
            result = actions.list_bets(DATA, opts.all, strict=True)
    elif cmd == 'freeze':
        if opts.action == 'add':
            row = actions.add_freeze(DATA, opts.title, opts.mode, opts.until or '', opts.reason, opts.theme, opts.note)
        else:
            status = 'woken' if opts.action == 'wake' else 'dropped'
            row = actions.update_freeze_status(DATA, opts.id, status, opts.reason)
        return _show_action_row(row)
    elif opts.action == 'add':
        return _show_action_row(actions.add_bet(DATA, opts.title, opts.deadline, opts.win, opts.stop,
                                                opts.first_ship, opts.theme))
    else:
        return _show_action_row(actions.settle_bet(DATA, opts.id, opts.outcome, opts.result, opts.date))
    if opts.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        _show_actions(result)


def _chronicle(cmd, args):
    import uuid
    import _chronicle as engine
    parser = _ActionParser(prog='wm.py ' + cmd, allow_abbrev=False)
    if cmd == 'sync':
        parser.add_argument('--full', action='store_true')
        report = engine.sync_chronicle(BASE, full=parser.parse_args(args).full)
        mode = '全量' if report['mode'] == 'full' else '增量'
        print(f"{mode}更新：重算 {len(report['recomputed_stories'])} 件，未变动 {len(report['unchanged_stories'])} 件，"
              f"耗时 {report['elapsed_ms']} 毫秒。")
        return
    sub = parser.add_subparsers(dest='action', required=True)
    listing = sub.add_parser('list')
    if cmd == 'shelved':
        listing.add_argument('--as-of', type=_action_date)
        sub.add_parser('drop').add_argument('idea_id')
        promote = sub.add_parser('promote', allow_abbrev=False)
        promote.add_argument('idea_id')
        promote.add_argument('--step', required=True)
        promote.add_argument('--due', required=True, type=_action_date)
        promote.add_argument('--proof', default='')
    else:
        sub.add_parser('show').add_argument('story_id')
        merge = sub.add_parser('merge')
        merge.add_argument('source_story_id')
        merge.add_argument('target_story_id')
        split = sub.add_parser('split')
        split.add_argument('story_id')
        split.add_argument('msg_id')
        edit = sub.add_parser('edit', allow_abbrev=False)
        edit.add_argument('story_id')
        edit.add_argument('--summary', required=True)
        edit.add_argument('--title', default=argparse.SUPPRESS)
        exclude = sub.add_parser('exclude', allow_abbrev=False)
        exclude.add_argument('item_id')
        exclude.add_argument('--msg-id', default='')
        exclude.add_argument('--reason', default='')
        sub.add_parser('undo').add_argument('target_op_id')
    fields = vars(parser.parse_args(args))
    action = fields.pop('action')
    if action in ('list', 'show'):
        view = engine.get_chronicle_view(BASE, as_of=fields.get('as_of'))
        if cmd == 'shelved':
            ideas = [i for i in view['shelved_ideas'] if i['status'] == 'active']
            if not ideas:
                print('没有待处理的搁置想法。')
            for idea in ideas:
                print(idea['idea_id'], idea['title'], f"聊过 {idea['chat_count']} 次，停了 {idea['idle_days']} 天。")
            return
        stories = view['stories']
        if action == 'show':
            stories = [s for s in stories if s['story_id'] == fields['story_id']]
            if not stories:
                raise ValueError('没有找到这件事。')
        if not stories:
            print('还没有可展示的事项。')
        for story in stories:
            print(story['story_id'], story['title'], story['status'], story['summary'])
            if action == 'show':
                for node in story['nodes']:
                    print(node['date'], node['stage'], node['tool'], node['msg_id'], node['excerpt'])
        return
    if action == 'undo':
        result = engine.undo_correction(BASE, fields['target_op_id'])
        print('已撤销操作：', result['target_op_id'])
        return
    actions = dict(merge='merge_story', split='split_node', edit='edit_summary', exclude='exclude_result',
                   drop='shelved_drop', promote='shelved_promote')
    result = engine.apply_correction(BASE, dict(fields, action=actions[action], op_id=uuid.uuid4().hex))
    print('已保存，操作编号：', result['op_id'])
    if 'bet_id' in result:
        print('已转入当前计划，验真卡编号：', result['bet_id'])


def _add_letter_body_arguments(parser):
    """--body 与 --body-file 二选一；两者互斥与不能为空交由 _read_letter_body 统一检查。"""
    parser.add_argument('--body')
    parser.add_argument('--body-file', dest='body_file')


def _read_letter_body(body, body_file):
    """读取来信正文，供 letter verify 与 letter save 共用。

    --body 与 --body-file 互斥且必填；--body-file 传 - 从标准输入读取，否则读取文件。
    统一按 UTF-8（utf-8-sig 自动去 BOM）读取，并把 \r\n 与 \r 归一成 \n。
    """
    if body is not None and body_file is not None:
        raise ValueError('--body 与 --body-file 不能同时填写，请二选一。')
    if body is None and body_file is None:
        raise ValueError('请用 --body 或 --body-file 提供来信正文。')
    try:
        if body_file is not None:
            if body_file == '-':
                buffer = getattr(sys.stdin, 'buffer', None)
                text = (buffer.read().decode('utf-8-sig') if buffer is not None
                        else sys.stdin.read().lstrip('\ufeff'))
            else:
                with open(body_file, 'r', encoding='utf-8-sig', newline='') as stream:
                    text = stream.read()
        else:
            text = body
    except UnicodeDecodeError:
        raise ValueError('来信正文必须是 UTF-8 编码的文字。') from None
    text = text.replace('\r\n', '\n').replace('\r', '\n')
    if not text.strip():
        raise ValueError('来信正文不能为空。')
    return text


def _parse_letter_anchors(values):
    anchors = []
    for value in values:
        quote, sep, mid = value.rpartition('|')
        if not sep:
            raise ValueError('请按“原话|msg_id”填写原话出处。')
        anchors.append(dict(quote=quote, msg_id=mid))
    return anchors


def _memory_command(cmd, args):
    import uuid
    import _memory as memory
    parser = _ActionParser(prog='wm.py ' + cmd, allow_abbrev=False)
    sub = parser.add_subparsers(dest='action', required=True)
    listing = sub.add_parser('list', allow_abbrev=False)
    if cmd == 'memory':
        listing.add_argument('--scene', choices=memory.SCENES)
        sub.add_parser('export', allow_abbrev=False).add_argument('--scene', required=True, choices=memory.SCENES)
        add = sub.add_parser('add', allow_abbrev=False)
        add.add_argument('--scene', required=True, choices=memory.PRIVATE)
        add.add_argument('--text', required=True)
        for name in ('toggle', 'edit', 'dismiss'):
            change = sub.add_parser(name, allow_abbrev=False)
            change.add_argument('card_id')
            if name == 'toggle':
                change.add_argument('--enabled', required=True, choices=('true', 'false'))
            elif name == 'edit':
                change.add_argument('--text', required=True)
            else:
                change.add_argument('--restore', action='store_true')
    else:
        listing.add_argument('--all', action='store_true')
        pack = sub.add_parser('pack', allow_abbrev=False)
        pack.add_argument('--year')
        pack.add_argument('--from', dest='date_from', type=_action_date)
        pack.add_argument('--to', dest='date_to', type=_action_date)
        pack.add_argument('--as-of', dest='as_of', type=_action_date)
        pack.add_argument('--json', action='store_true')
        verify = sub.add_parser('verify', allow_abbrev=False)
        verify.add_argument('--title', required=True)
        verify.add_argument('--date', type=_action_date, required=True)
        _add_letter_body_arguments(verify)
        verify.add_argument('--anchor', action='append', default=[])
        verify.add_argument('--kind', choices=memory.LETTER_KINDS, default=None)
        verify.add_argument('--year')
        verify.add_argument('--from', dest='date_from', type=_action_date)
        verify.add_argument('--to', dest='date_to', type=_action_date)
        verify.add_argument('--json', action='store_true')
        save = sub.add_parser('save', allow_abbrev=False)
        save.add_argument('--title', required=True)
        save.add_argument('--date', type=_action_date, required=True)
        _add_letter_body_arguments(save)
        save.add_argument('--anchor', action='append', default=[])
        save.add_argument('--kind', choices=memory.LETTER_KINDS, default=None)
        save.add_argument('--year')
        save.add_argument('--from', dest='date_from', type=_action_date)
        save.add_argument('--to', dest='date_to', type=_action_date)
        for name in ('remove', 'restore', 'rebut'):
            change = sub.add_parser(name, allow_abbrev=False)
            change.add_argument('letter_id')
            if name == 'rebut':
                change.add_argument('--quote', required=True)
                change.add_argument('--note', required=True)
    fields = vars(parser.parse_args(args))
    action = fields['action']
    if action == 'export':
        print(memory.export_memory_markdown(BASE, fields['scene']), end='')
        return
    if action == 'list':
        if cmd == 'memory':
            view = memory.get_memory_view(BASE, fields['scene'])
            for scene, cards in view['scenes'].items():
                print(memory.SCENES[scene])
                for card in cards:
                    status = '已划掉' if card['dismissed'] else '已勾选' if card['enabled'] else '未勾选'
                    print(card['card_id'], status, card['text'])
            if view['note']:
                print(view['note'])
        else:
            letters = memory.list_letters(BASE, include_archived=fields['all'])
            if not letters:
                print('还没有收藏阶段来信。')
            for row in letters:
                kind_label = '年度长信' if row.get('kind') == 'annual' else '阶段来信'
                print(row['letter_id'], row['date'], row['title'], kind_label,
                      '已移出' if row['archived'] else '')
                print(row['body'])
                for anchor in row['anchors']:
                    print('原话：', anchor['quote'], anchor['resolved_msg_id'])
                for reply in row['rebuttals']:
                    print('对「' + reply['quote'] + '」的看法：', reply['note'])
        return
    if action == 'pack':
        import _letter_pack as letter_pack
        pack_data = letter_pack.build_letter_pack(BASE, year=fields['year'], date_from=fields['date_from'],
                                                   date_to=fields['date_to'], as_of=fields['as_of'])
        if fields['json']:
            print(json.dumps(pack_data, ensure_ascii=False))
        else:
            sys.stdout.write(letter_pack.format_letter_pack_text(pack_data))
        return
    if action == 'verify':
        if fields['kind'] is None:
            message = '提示：未指定 --kind，按阶段来信核验；如果这是年度长信，请显式加 --kind annual。'
            print(message, file=sys.stderr if fields['json'] else sys.stdout)
            fields['kind'] = 'stage'
        res = memory.verify_letter(BASE, title=fields['title'], date=fields['date'],
                                   body=_read_letter_body(fields.get('body'), fields.get('body_file')),
                                   anchors=_parse_letter_anchors(fields.get('anchor') or []),
                                   kind=fields['kind'], year=fields.get('year'),
                                   date_from=fields.get('date_from'), date_to=fields.get('date_to'))
        if fields['json']:
            print(json.dumps(res, ensure_ascii=False))
        elif res['ok']:
            print('核验通过：已核验 %d 处引文，%d 条原话出处有效。'
                  % (res['quote_count'], len(res['resolved_anchors'])))
            for warning in res.get('warnings') or []:
                print('提醒：' + warning)
        else:
            print('核验未通过：')
            for error in res['errors']:
                print(' - ' + error)
            for warning in res.get('warnings') or []:
                print('提醒：' + warning)
        if not res['ok']:
            sys.exit(1)
        return
    fields['op_id'] = uuid.uuid4().hex
    if cmd == 'memory':
        if fields.pop('restore', False):
            fields['action'] = 'restore'
        if action == 'toggle':
            fields['enabled'] = fields['enabled'] == 'true'
        print('已保存 AI 记忆卡：', memory.apply_memory_action(BASE, fields)['card_id'])
    else:
        if action == 'save':
            fields['body'] = _read_letter_body(fields.pop('body', None), fields.pop('body_file', None))
            fields['anchors'] = _parse_letter_anchors(fields.pop('anchor', []))
            if fields.get('kind') is None:
                print('提示：未指定 --kind，按阶段来信保存；如果这是年度长信，请显式加 --kind annual。')
                fields['kind'] = 'stage'
        label = '年度长信' if fields.get('kind') == 'annual' else '阶段来信'
        print('已保存%s的更改：' % label, memory.apply_letter_action(BASE, fields)['letter_id'])


def cmd_web_prompt(args):
    notes_dir = Path(BASE) / 'imports' / 'web-notes'
    parser = _ActionParser(prog='wm.py web-prompt', allow_abbrev=False)
    parser.add_argument('--save', help=(
        '把提示词同时保存到这个文件（UTF-8）；网页 AI 生成的补充文档请另存到 %s，扩展名 .md / .json / .txt'
        % notes_dir))
    opts = parser.parse_args(args)
    import _letter_pack as letter_pack
    text = letter_pack.web_prompt_text(BASE)
    if opts.save:
        target = os.path.abspath(opts.save)
        os.makedirs(os.path.dirname(target) or '.', exist_ok=True)
        with open(target, 'w', encoding='utf-8', newline='\n') as stream:
            stream.write(text)
    # 本机绝对保存路径只放在 CLI 外围提示里，不进入要粘贴给第三方网页 AI 的提示词正文。
    print('保存提示：网页 AI 生成的补充文档请保存到本机目录 %s（扩展名 .md / .json / .txt）；'
          '下面只输出提示词正文，可整段复制。' % notes_dir, file=sys.stderr)
    sys.stdout.write(text if text.endswith('\n') else text + '\n')


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == 'open':
        import _server
        parser = _Parser(prog='wm.py open', description='在本机打开言镜行动复盘。', allow_abbrev=False)
        parser.add_argument('--port', type=int, default=0, help='指定本机端口，默认自动选择空闲端口')
        parser.add_argument('--no-browser', action='store_true', help='只显示地址，不自动打开浏览器')
        opts = parser.parse_args(sys.argv[2:])
        _server.serve(DATA, port=opts.port, open_browser=not opts.no_browser, project_dir=os.getcwd())
    elif cmd in ('memory', 'letter'):
        _memory_command(cmd, sys.argv[2:])
    elif cmd in ('sync', 'story', 'shelved'):
        _chronicle(cmd, sys.argv[2:])
    elif cmd in ('freeze', 'bet', 'audit', 'gate'):
        _actions(cmd, sys.argv[2:])
    elif cmd in ('theme', 'review', 'insight'):
        _records(cmd, sys.argv[2:])
    elif cmd == 'ctx':
        cmd_ctx(sys.argv[2:])
    elif cmd == 'web-prompt':
        cmd_web_prompt(sys.argv[2:])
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
    try:
        main()
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
