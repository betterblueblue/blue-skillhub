"""行动复盘：先排除不展示的来源，最后统一遮住私人信息。"""
import datetime as dt
import hashlib
import json
import re
import uuid
from collections import Counter, defaultdict
from contextvars import ContextVar
from itertools import zip_longest
from pathlib import Path

import _antiloop as actions
import _common as common
from _privacy import Privacy, HIDDEN_REPORT
import _themes as themes
from _registry import norm_agent


RANGES = {'30d': '最近 30 天', '90d': '最近 90 天', 'all': '全部'}
WINDOWS = {'7d': '最近 7 天', '30d': '最近 30 天', 'month': '本月', '90d': '最近 90 天', 'year': '今年', 'all': '全部'}
_FIELDS = ('msg_id', 'date', 'agent', 'sid', 'proj', 'msg')


def _read(path):
    return path.read_text(encoding='utf-8-sig') if path.is_file() else ''


def _day(value=None):
    if value is None:
        return dt.date.today()
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    if not common.valid_date(value):
        raise ValueError('请用 YYYY-MM-DD 填写有效日期。')
    return dt.date.fromisoformat(value)


def _key(text):
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def _valid_day(value):
    return common.valid_date(value) and '1900' <= value[:4] <= '2100'


def _dated(rows, name, policy, fields=('date',)):
    bad = 0
    for row in rows:
        if any((field in row and row[field] not in (None, '') and not _valid_day(row[field]))
               or (name == 'corpus_dedup.jsonl' and not row.get(field)) for field in fields):
            bad += 1
        elif policy.allowed(row):
            yield row
    if bad:
        policy.warnings.append(f'{name} 有 {bad} 条记录日期不对，已跳过。')


def _corpus(data_dir, policy, replies=False, *, context=False):
    name = 'ai_messages.jsonl' if replies else 'corpus_dedup.jsonl'
    path = Path(data_dir) / name if replies else common.corpus_path(data_dir)
    rows = common.read_ledger(path, strict=False, warnings=policy.warnings,
                              message_prefix='ai-line' if replies else 'line')
    if not replies:
        policy.index_sessions(rows)
    seen = set()
    valid = _dated(rows, name, policy)
    if not replies and path.name != name:
        valid = common.unique_messages((r for r in valid if isinstance(r.get('msg'), str) and
                                        r.get('role', 'user') in ('user', 'u', 'human')), {})
    for r in valid:
        if r['msg_id'] in seen or not isinstance(r.get('msg'), str) or not r['msg'].strip():
            continue
        if not replies and (r.get('role', 'user') not in ('user', 'u', 'human') or common.is_agent_dispatch(r['msg'])):
            continue
        seen.add(r['msg_id'])
        row = {k: str(r.get(k) or '') for k in _FIELDS}
        local_day = common.effective_local_date(r)
        if local_day:
            row['date'] = local_day
        row.update(role='assistant' if replies else 'user', seq=r.get('seq'),
                   agent=row['agent'] or str(r.get('source') or ''), proj=row['proj'] or str(r.get('project') or ''),
                   sid=row['sid'] or str(r.get('session_id') or ''))
        if context or getattr(policy, 'keep_order', False):
            row.update(ts=r.get('ts'), msg_fp=r.get('msg_fp'),
                       date_confidence=str(r.get('date_confidence') or ''))
            for key in ('source_file', 'source_name', 'turn_seq'):
                if key in r:
                    row[key] = r.get(key)
        yield row


def search_corpus(data_dir, query='', agent='', limit=40, *, warnings=None):
    policy = Privacy(data_dir, warnings)
    term, agent = query.strip().casefold(), norm_agent(agent)
    rows = [r for r in _corpus(data_dir, policy) if (not agent or norm_agent(r['agent']) == agent)
            and (not term or term in r['msg'].casefold() or term in r['proj'].casefold())]
    rows.sort(key=lambda r: r['date'], reverse=True)
    return policy.clean(rows[:max(1, min(int(limit), 200))])


def context_sessions(data_dir, policy, sid='', agent='', msg_id=''):
    """两种查询都先排除不可见会话，再按原编号、别名、指纹依次找原话。"""
    sessions = defaultdict(list)
    agent = norm_agent(agent)
    for replies in (False, True):
        for row in _corpus(data_dir, policy, replies, context=True):
            tool = norm_agent(row['agent'])
            if (not sid or row['sid'] == sid) and (not agent or agent == tool):
                sessions[tool, row['sid']].append(row)
    if msg_id:
        def find(target, fingerprint=False):
            for key, rows in sessions.items():
                for row in rows:
                    value = common.message_fingerprint(row) if fingerprint else row['msg_id']
                    if value == target:
                        return key, row['msg_id']

        hit = find(msg_id)
        if not hit:
            resolved = common.resolve_msg_id(Path(data_dir).parent, msg_id)
            if resolved != msg_id:
                hit = find(resolved)
            if not hit and resolved.startswith('fp_'):
                hit = find(resolved, fingerprint=True)
        if hit:
            key, msg_id = hit
            sessions = {key: sessions[key]}
        else:
            msg_id = ''
    for rows in sessions.values():
        for row in rows:
            row.pop('msg_fp', None)
    return sessions, msg_id


def _turn_seq_value(row):
    value = row.get('turn_seq')
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r'-?\d+', value.strip()):
        return int(value.strip())
    return None


def _ts_epoch(row):
    return common.precise_timestamp(row)


def _row_file_id(row):
    return str(row.get('source_file') or row.get('source_name') or '')


def order_session_rows(rows):
    """按单文件 turn_seq / 精确 ts 排序；跨文件或同一时刻无法唯一判定时标记不确定。

    返回 (排序后的行, 模式, 是否不确定)。模式为 turn_seq / ts / ts_uncertain / seq / raw。
    """
    rows = list(rows)
    if not rows:
        return [], 'raw', False
    all_seq = all(re.fullmatch(r'[0-9]{1,18}', str(row.get('seq'))) for row in rows)
    turn_nums = [_turn_seq_value(row) for row in rows]
    epochs = [_ts_epoch(row) for row in rows]
    file_ids = [_row_file_id(row) for row in rows]
    known_files = {value for value in file_ids if value}
    mixed_unknown = bool(known_files) and any(not value for value in file_ids)
    cross_file = len(known_files) > 1 or mixed_unknown

    def role_rank(row):
        return 0 if row.get('role') == 'user' else 1

    def seq_value(idx, row):
        return int(str(row.get('seq'))) if all_seq else idx

    if not cross_file:
        if all(value is not None for value in turn_nums):
            ordered = [row for _, row in sorted(enumerate(rows), key=lambda item: (
                turn_nums[item[0]], role_rank(item[1]), seq_value(item[0], item[1])))]
            return ordered, 'turn_seq', False
        if all(value is not None for value in epochs):
            tie = len(set(epochs)) < len(epochs)
            ordered = [row for _, row in sorted(enumerate(rows), key=lambda item: (
                epochs[item[0]], seq_value(item[0], item[1]), role_rank(item[1])))]
            return ordered, 'ts_uncertain' if tie else 'ts', tie
        if all_seq:
            ordered = sorted(rows, key=lambda row: (int(str(row.get('seq'))), role_rank(row)))
            return ordered, 'seq', True
        pairs = zip_longest([row for row in rows if row.get('role') == 'user'],
                            [row for row in rows if row.get('role') == 'assistant'])
        ordered = [row for pair in pairs for row in pair if row]
        return ordered, 'raw', True

    # 跨文件会话不能把不同文件的 turn_seq 拼成全局顺序：优先用精确本地时间（UTC epoch）。
    sort_ts = [epoch if epoch is not None else common.sortable_timestamp(row)
               for row, epoch in zip(rows, epochs)]
    uncertain = any(value is None for value in epochs)
    by_epoch = {}
    for idx, epoch in enumerate(epochs):
        if epoch is not None:
            by_epoch.setdefault(epoch, []).append(idx)
    for indices in by_epoch.values():
        if len(indices) <= 1:
            continue
        files_in_group = {file_ids[i] for i in indices}
        same_file = len(files_in_group) == 1 and bool(next(iter(files_in_group)))
        all_turn = all(turn_nums[i] is not None for i in indices)
        if not (same_file and all_turn):
            uncertain = True

    def cross_key(item):
        idx, row = item
        turn = turn_nums[idx]
        tie_turn = turn if turn is not None else seq_value(idx, row)
        return (sort_ts[idx], tie_turn, role_rank(row), seq_value(idx, row), file_ids[idx], idx)

    ordered = [row for _, row in sorted(enumerate(rows), key=cross_key)]
    return ordered, 'ts_uncertain' if uncertain else 'ts', uncertain


def fetch_context(data_dir, sid='', date='', agent='', msg_id='', around=10, *, warnings=None):
    if isinstance(msg_id, int):  # 旧调用的第五个位置参数是前后条数。
        around, msg_id = msg_id, ''
    if not sid.strip() and not msg_id:
        return []
    if date and not msg_id:
        _day(date)
    policy = Privacy(data_dir, warnings)
    width = max(0, min(int(around), 50))
    sessions, hit = context_sessions(data_dir, policy, sid, agent, msg_id)
    if msg_id and not hit:
        return []
    result = []
    for rows in sessions.values():
        rows, mode, uncertain = order_session_rows(rows)
        index = next((i for i, r in enumerate(rows) if (r['msg_id'] == hit if hit else
                      not date or r['date'] == date)), None)
        if index is None:
            continue
        rows[index]['highlight'] = True
        if uncertain:
            if mode == 'raw':
                rows[index]['note'] = '旧记录缺少顺序号，AI 回复与原话不一定一一对应。'
            elif mode == 'ts_uncertain':
                rows[index]['note'] = '多文件或同一时刻的记录无法唯一确定先后，相邻问答对应关系仅供参考。'
            for row in rows:
                row['order_uncertain'] = True
        result.extend(rows[max(0, index - width):index + width + 1])
        if msg_id:
            break
    for row in result:
        confidence = str(row.get('date_confidence') or '')
        estimated = bool(confidence) and confidence != 'exact'
        day = row.get('date') or ''
        row.setdefault('date_confidence', confidence)
        row['date_label'] = ('约 ' + day) if estimated and day else day
    return policy.clean(result)


_NOISE = re.compile(r'```[\s\S]*?(?:```|$)|`[^`]*`|(?:https?://|www\.)[^\s，。；！？]+|'
                    r'(?:[a-z]:|~|\.{1,2}|[\w.-]+)?[\\/][^\s，。；！？]+|\[已脱敏\]|'
                    r'\b[\w.-]+\.(?:py|js|ts|md|jsonl?|html|txt)\b', re.I)
_GREETING = re.compile(r'^(?:(?:你好|麻烦你?|帮我|请问|请你?|我想要|能不能|可以吗|给我|先把)[ ，,：:]*)+')
# 对应 art.js 中的设计图标，保留模板原有的小写标识。
_DESIGN_ICON = 'BLUEPRINT'.lower()
_ICONS = [('exam', '考试|备考|模考|考完|考了|成绩|真题|做题|刷题|错题|试题|交卷|行测|申论|复习|面试'), ('code', '代码|脚本|项目|仓库|skill|开发|网页|部署'),
          ('doc', '博客|文章|写作|简历|文档|日记'), ('audio', '英语|口语|录音|音频|听力'),
          ('headphone', '播客|剪辑|视频'), (_DESIGN_ICON, '架构|设计|规划|方案|产品'),
          ('ticket', '习惯|健康|锻炼|日程|实验')]


_CATEGORIES = dict(exam='考试与练习', code='开发', doc='写作', audio='音频', headphone='播客与视频',
                   ticket='习惯与日程', folder='其他记录', **{_DESIGN_ICON: '设计与规划'})
_MATERIAL = re.compile(r'^[^\u4e00-\u9fffA-Za-z0-9]|尊敬的|此致|敬礼|根据.{0,5}材料|给定资料|阅读以下|'
                       r'下列.{0,12}(?:说法|正确|错误|符合)|参考答案|题目解析|[A-DＡ-Ｄ][.．、：:]|'
                       r'^[0-9]+[、.．]|[甲乙丙丁](?:某|可以|应当|有权)|「.{35}|“.{35}')
_FRAGMENT = re.compile(r'^(?:\d|这些|那些|这个|那个|我|你|都|也|还|就|先|很|嗯|啊|是|不|要|再|都想|一起)*'
                       r'(?:想做|放着|做|弄|试试|看看|这样|那样|算了|研究一下|有新想法)(?:了|呀|吧|啊|呢|嘛|的|吗)*$')
_SUBJECT = re.compile(r'搜索|缓存|界面|前端|后端|数据库|接口|脚本|插件|组件|登录|权限|页面|文档|工作流|'
                      r'命令行|仪表盘|视频|音频|笔记|简历|文章|备考|错题|题库|测试|模型|助手|提示词|'
                      r'(?<![a-zA-Z])[A-Za-z][A-Za-z0-9_-]{2,13}(?![a-zA-Z0-9_-])')


def _substantial(text):
    return len(re.findall(r'[\u4e00-\u9fff]', text)) >= 4 and not _FRAGMENT.fullmatch(text)


_EXCLAMATION = re.compile(r'(?:哦|噢|啊|呀|哇|嗯|哈|呵|嘿|哎|唉|卧槽|我去|牛逼|牛批|绝了|厉害|太棒了|太好了|'
                          r'真棒|加油|冲鸭?|好耶|好的?|行吧|继续|开始吧|搞起|走起|奥利给|[\W_])+', re.I)


_SYSTEM = re.compile(r'[<>]|_request|delegated task|sub-agent|^\[[^\]\n]{1,32}:\s*the agent\b|^你是.{0,15}子代理', re.I)
_CHAT = re.compile(r'(?:可以|好的?|行了?|谢谢你?|多谢|牛逼|牛批|哈[咯喽]|你好|你安排吧?|还有啊?|是这样(?:的)?|漂亮|有点意思|'
                   r'早安|晚安|(?:今天)?(?:我)?(?:要|准备|先|去)?(?:吃饭|休息|睡觉)了?|(?:明早|明天|回头)再(?:看|聊)|没问题|收到|明白了?|知道了?|就这样|搞定了?|做完了?|'
                   r'(?:帮我|直接|先)?(?:提交(?:并?推送)?|推送|commit|push)(?:一波|一下)?(?:吧|了|啊)?|姓名[+和与]?性别|[\s，。！,.!])+', re.I)
_JUNK = re.compile(r'(?:the|and|for|img|image|sol|tmp|req|rea|src|onerror|window|xml|json|day\d+|desktop|users|[a-z]|'
                   r'.*账号|(?:[a-z0-9_-]+[-_])?(?:test|tmp|demo)|(?:demo|sample|tmp)[_-][a-z0-9_-]+)', re.I)


_DIALOGUE = re.compile(r'^(?:我|你|咱|他|她|它|这[个些样]|那[个些样就]|按(?:照)?你|提交|推送|帮我|麻烦|请|'
                       r'可以|还有|谢谢|多谢|你好|怎么|如何|为啥|为什么|是不是|能不能|现在|要睡|更想|想通过|'
                       r'先把|先帮|再来|继续做|直接做|好的|明白了|收到|算了)')
_NEGATED_PREP = re.compile(r'^(?:我(?:们)?|先|暂时|暂|就|也|还是|请)*(?:不|没|别|无需|无须|禁止|取消|放弃)')


def bad_title(text, *, phrase=False):
    text = text.strip()
    if not phrase and (len(text) < 2 or text in ('主播', '条例', '项目', '资料', '工具', '问题', '细节')
                       or _DIALOGUE.match(text) or re.search(r'[吗呢吧啊呀]$|[。！…]|[，,].*(?:帮|想|问|你|我)', text)):
        return True
    return (not text or len(text) > 48 or bool(_SYSTEM.search(text) or _CHAT.fullmatch(text) or _JUNK.fullmatch(text)
            or re.search(r'[?？/\\`{}=\n]|^好[了的].*做完了|^牛[逼批].*搞定了|\s[A-Za-z]$', text)
            or _FRAGMENT.fullmatch(text) or _EXCLAMATION.fullmatch(text)))


def noise(msg):
    text = common.strip_invisible(msg)
    return (text.startswith(('/', '／')) or common.is_filler(text) or bool(_EXCLAMATION.fullmatch(text))
            or len(text) > 600 or bool(_SYSTEM.search(text) or _CHAT.fullmatch(text) or _JUNK.fullmatch(text))
            or common.is_agent_dispatch(text) or bool(re.match(r'^(?:好了.*做完了\s+[a-z]|牛[逼批].*搞定了)', text, re.I))
            or bool(_FRAGMENT.fullmatch(text.rstrip('，。！？!?'))))


def _short(msg, topic=''):
    if noise(msg):
        return ''
    text = _GREETING.sub('', _NOISE.sub(' ', common.strip_invisible(msg)).strip())
    if not _substantial(text) or _MATERIAL.search(text):
        return ''
    parts = [p.strip() for p in re.split('[，,。！？；;：:\n]', text)]
    parts = [p for p in parts if actions._PREP.search(p) and not _NEGATED_PREP.match(p) and _substantial(p) and not noise(p)
             and not re.fullmatch(r'(?:啊|哇|哎|嗯|哈|卧槽|我去|好家伙|太牛了|牛逼|这个|那个|真是|又|还|搞什么)+.*', p)
             and not re.search(r'的时候$|^\d+都|(?:已|全部|逐步)完成|完成全部|帮我重构$', p)]
    if not parts:
        return ''
    for phrase in parts:
        if version := re.search(r'([Vv]\d+)(?:来)?重构$', phrase):
            return f'重构{version[1]}版本'
        if (re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9_-]{4,10}', phrase)
                and not any(_JUNK.fullmatch(m[0]) for m in _SUBJECT.finditer(phrase))
                and not bad_title(actions._PREP.sub('', phrase).strip() or phrase, phrase=True)
                and not re.search(r'方法论|赛道|路线图|^\d|(?:的|了|啊|呀|吗|呢|吧|然后|一下)$', phrase)):
            return phrase
    # 长句只取动作附近的名词，不把截断的半句话印在纸上。
    context = topic if (topic not in _CATEGORIES.values() and len(topic) <= 13 and '[' not in topic
                        and not bad_title(topic) and not actions._PREP.search(topic)) else ''
    for phrase in parts:
        match = actions._PREP.search(phrase)
        nearby = [m for m in _SUBJECT.finditer(phrase) if m.end() >= match.start()-10 and m.start() <= match.end()+12]
        nearby.sort(key=lambda m: min(abs(m.start()-match.end()), abs(m.end()-match.start())))
        subject = next((m[0] for m in nearby if not _JUNK.fullmatch(m[0])), context)
        if not subject:
            continue
        if '重构' in phrase:
            return f'重构{subject}' if _substantial('重构' + subject) else f'重构{subject}项目'
        if '架构' in phrase or '系统' in phrase:
            return f'梳理{subject}架构'
        if '工具' in phrase:
            return f'挑选{subject}工具'
        if '整理资料' in phrase:
            return f'整理{subject}资料'
        if '优化流程' in phrase:
            return f'优化{subject}流程'
        return f'研究{subject}方案'
    for pattern, label in [('整理资料', '整理手头的资料'), ('重构', '推敲重构方案'), ('系统|架构', '梳理系统架构'),
                           ('工具', '比较几种工具'), ('流程|方法论|研究一下', '先研究怎么做'),
                           ('计划|路线图', '重新做计划'), ('方向|赛道', '考虑换个方向')]:
        if any(re.search(pattern, p) for p in parts):
            return label
    return ''


def _project_name(project):
    # 有的工具把盘符和父目录也编码进了末级目录名。
    project = re.sub(r'^([a-z])-(?!-)', r'\1--', project.strip('-'), flags=re.I)
    name = common.topic({'proj': project})
    if (bad_title(name) or '[已脱敏]' in name or name in ('(none)', 'none', 'null', 'unknown', 'default', 'untitled', '.', '..', '~')
            or re.fullmatch(r'[a-z]:|[a-f0-9-]{6,}|\d+', name)):
        return ''
    return name


_EXERCISE = re.compile(
    r'下列|以下哪|以下关于|单选题?|多选题?|选择题|题干|选项|参考答案|正确答案|题目解析|'
    r'选(?:择)?\s*[A-DＡ-Ｄ](?![a-z])|(?<![A-Za-z])[(（]?[A-DＡ-Ｄ](?:[.．、：）)]|:(?![\\/]))', re.I)
_NOT_OWN_RESULT = re.compile(
    r'[?？]|[吗呢么吧嘛][啊呀。！!\s]*$|难道|岂不是|莫非|到底|是否|何时|什么时候|为什么|哪[个里种项]|'
    r'如果|假如|假设|要是|倘若|万一|一旦|只要|即使|即便|的话|等到|等我|预计|预期|希望|将要|即将|争取|'
    r'打算|计划|准备|下周|明天|下个月|将于|想要|快要|就要|应该|尚未|并非|不是|不算|不曾|'
    r'别人|人家|其他人|他人|他们|她们|[他她](?:的|说|已|刚)|同事|朋友|听说|据说|据报道|例如|举例|案例|'
    r'说[过了]?\s*[:：]?\s*[“「"]?(?:已经|已)|(?<!我)(?<!我们)(?<!自己)的(?:项目|产品|应用|网站|程序|插件)')
_CODE_RESULT = re.compile(
    r'[`{}=]|\b(?:INFO|WARN(?:ING)?|DEBUG|ERROR|TRACE|SUCCESS|LOG)\b|日志[：:]|'
    r'^\s*(?:#|//|\$|>|\d{2}:\d{2}:\d{2}|return\b|echo\b)|[A-Za-z_]\w*\s*\(', re.I | re.M)
def _shipped(msg):
    return common.is_shipped_action(msg)


def _action_quote(rows, policy):
    for row in rows:
        text = common.strip_invisible(row['msg'])
        if len(text) > 180 or _MATERIAL.search(text) or not common.is_clean_utterance(text):
            continue
        text = policy.clean(text)
        for sentence in re.split(r'[。！；\n]', text):
            sentence = sentence.strip()
            if (4 <= len(sentence) <= 56 and _substantial(sentence) and '[已脱敏]' not in sentence
                    and not re.search(r'^(?:因为|所以|但是|如果|假设|比如)|马上|快要|即将|之前|以后|去推进|吧$', sentence)
                    and not _MATERIAL.search(sentence) and not sentence.endswith(('？', '?', '…', '，', ','))
                    and (_shipped(sentence) if row['kind'] == 'ship' else actions._PREP.search(sentence))):
                return sentence
    return ''


def _icon(text, shipped):
    icon = next((key for key, pattern in _ICONS if re.search(pattern, text, re.I)), 'folder')
    return 'headphone' if icon == 'audio' and not shipped else icon


def _compare(objects):
    left = objects[0] if objects else None
    right = next((o for o in objects[1:] if o['kind'] != left['kind']), objects[1] if len(objects) > 1 else None)
    return dict(left_id=left['id'] if left else '', right_id=right['id'] if right else '',
                headline='这两件事分别做到哪一步了？' if right else '还没有两件事可以对照。',
                left_point=left['summary'] if left else '', right_point=right['summary'] if right else '',
                suggestion='左边这件事，哪一步最管用？右边这件事也试试这一步，先做点什么给别人看？' if right else '',
                prefill_bet_title=right['title'] if right else '')


def theme_inputs(data_dir, aliases):
    catalog = themes.load_themes(data_dir)
    links = themes.load_theme_links(data_dir, known={t['id'] for t in catalog})
    for link in links:
        if link['target_type'] == 'msg':
            link['target_id'] = common.resolve_msg_id(data_dir.parent, link['target_id'], aliases=aliases)
    return catalog, links


def _assign(rows, catalog, links):
    # 一条原话只算一次。手工归类优先；没有手工归类时才用主题词、线索名或项目名。
    assigned = defaultdict(list)
    for theme in catalog:
        if theme['status'] == 'active':
            for action, row, _ in themes.classify_messages(theme, links, rows):
                if action == 'link':
                    assigned[row['msg_id']].insert(0, theme)
                elif action == 'candidate':
                    assigned[row['msg_id']].append(theme)
    return assigned


def _objects(rows, catalog, assigned, bets, lines, policy, start, end, period, rules, report):
    import _chronicle as chronicle
    names = {t['id']: t['name'] for t in catalog}
    line_index = {(fact['d'], fact['q']): line['name'] for line in lines for fact in line['facts']}
    groups = {}

    def group_for(title, theme_id='', category='', corrected_key=''):
        if corrected_key:
            key = corrected_key
        elif theme_id:
            key = 'theme:' + theme_id
        elif category:
            key = 'category:' + category
        else:
            key = 'topic:' + re.sub(r'\s+', '', title.casefold())
        item = corrected_key or 'obj-' + _key(key)
        if not corrected_key:
            item = chronicle._root(rules['merged_stories'], item)
        key = item
        if item in rules['excluded_results']:
            return None
        if key not in groups:
            groups[key] = dict(title=title, prep=[], ship=[], progress=[], other=[], theme_id=theme_id,
                               related=set(), note='', date='')
        return groups[key]

    preparations = {}
    projects = {}
    for r in reversed(rows):
        if _SYSTEM.search(r['msg']) or _CHAT.fullmatch(r['msg']):
            continue
        matches = assigned.get(r['msg_id'], [])
        theme = matches[0] if matches else None
        category = ''
        title = theme['name'] if theme else line_index.get((r['date'], r['msg']))
        if title:
            title = policy.clean(title.strip())
        else:
            # 先遮住完整路径，再截项目名，避免截断邮箱等内容后无法识别。
            if r['proj'] not in projects:
                projects[r['proj']] = _project_name(policy.clean(r['proj']))
            title = projects[r['proj']]
            if not title:
                category = _icon(r['msg'], True)
                title = _CATEGORIES[category]
        kind = r['kind']
        title = r.get('corrected_title', title)
        group = group_for(title, theme['id'] if theme else '', category, r.get('corrected_id', ''))
        if group is None:
            continue
        group[kind].append(r)
        group['related'].update(t['id'] for t in matches[1:])
        if kind == 'prep':
            short = r.get('short') if 'short' in r else policy.clean(_short(policy.clean(r['msg']), title))
            if not short or '[已脱敏]' in short:
                continue
            if short in preparations:
                preparations[short]['count'] += 1
            elif len(preparations) < 16:
                preparations[short] = dict(id=r['msg_id'], msg_id=r['msg_id'], short=short, count=1, full=r['msg'],
                                           date=r['date'], agent=r['agent'], sid=r['sid'], topic=title,
                                           emphasis=('circle', 'underline', 'star', 'plain')[len(preparations) % 4])
    for item in preparations.values():
        if item['count'] > 1:
            item['short'] += f" ×{item['count']}"
    for b in bets:
        if b['status'] == 'active' and start <= b['created_at'] <= end:
            title = policy.clean(names.get(b.get('theme'), b['title']).strip())
            group = group_for(title, b.get('theme') or '')
            if group:
                group.update(note=b.get('first_ship') or b['title'], date=b['created_at'])
    for line in lines:
        if start <= line['last_date'] <= end and line['kind'] != 'closed' and not bad_title(line['name']):
            group = group_for(policy.clean(line['name'].strip()))
            if group:
                group.update(note=line['question'] or line['status'], date=line['last_date'])
    # 主线节点有两种：真实原话已在分组里，报告另写的事实只参与统计，不充当原话。
    priority = {}
    if report.lines:
        for key, line in report.stories.items():
            if key in rules['merged_stories']:
                continue
            facts = [f for f in line['extra'] if start <= f['d'] <= end]
            if key not in groups and not facts:
                continue
            group = group_for(line['name'], corrected_key=key)
            if group is not None:
                group.update(line=line, facts=facts)
                priority[key] = 3
        for key in report.action_claims:
            if key in groups:
                priority[key] = 2
        for promise in report.view['promises']:
            title = promise['text'].strip(' 。')
            if not start <= promise['date'] <= end or bad_title(title):
                continue
            group = group_for(title)
            if group is not None:
                group.update(note='还没办完的承诺', date=promise['date'], promise=True)
    objects = []
    for key, group in groups.items():
        title = group['title']
        prep, ship = len(group['prep']), len(group['ship'])
        manual = (key in rules['summary_edits'] or key in rules['merged_stories'].values() or key.startswith('split-'))
        line = group.get('line')
        if group.get('promise'):
            priority.setdefault(key, 2)
        if not manual and not group['theme_id'] and bad_title(title):
            continue
        if not manual and key not in priority and not (prep or ship or group['progress'] or group['date']):
            continue
        actions_only = group['ship'] + group['progress'] + group['prep']
        candidates = actions_only + group['other']
        if not manual and key not in priority and not group['date'] and not group['theme_id']:
            if report.stories and not chronicle.supplement(title, candidates):
                continue
            if len(actions_only) == 1 and actions_only[0].get('weak_topic') and not actions_only[0].get('short'):
                continue
        # 先给每个工具留一条，再按时间补齐，避免最后几条都来自同一工具。
        sources, tools = [], set()
        for row in candidates:
            if row['agent'] not in tools:
                sources.append(row)
                tools.add(row['agent'])
            if len(sources) == 8:
                break
        for row in candidates:
            if len(sources) == 8:
                break
            if row not in sources:
                sources.append(row)
        icon = _icon(title, ship)
        if icon == 'folder':
            icon = _icon(' '.join(r['msg'] for r in sources), ship)
        stamp = f'{ship}次' if ship else '未完'
        relevant = group['ship'] or group['progress'] or group['prep'] or group['other']
        latest = relevant[0]['date'] if relevant else group['date']
        summary = (f"{period}{'推进' if ship else '准备'} {ship or prep} 次，最近在 {latest[5:]}。"
                   if relevant else f'截至 {latest[5:]}，还没有推进记录。')
        if relevant and not (ship or prep or group['progress']):
            summary = relevant[0]['msg'][:72]
        if group['progress'] and not ship:
            summary = f"{period}推进 {len(group['progress'])} 次，最近在 {latest[5:]}。"
        quote = _action_quote(relevant, policy)
        if not relevant and group['note']:
            note = policy.clean(group['note']).strip()
            if len(note) <= 80 and not _MATERIAL.search(note) and common.is_clean_utterance(note):
                summary = note
        done = bool(ship)
        progress = len(group['progress'])
        if key in priority:
            latest = max([group['date'], *(r['date'] for r in candidates), *(f['d'] for f in group.get('facts', []))])
            if line:
                # 里程碑已算过的原话和同一会话当天的追问，不再各记一次推进。
                covered = {mid for event in line.get('events', []) for mid in event['refs']}
                sessions = {r['line_session'] for r in actions_only if 'line_session' in r}
                sessions.update(r['line_session'] for r in group['other'] if r['msg_id'] in covered)
                progress += len({r['line_session'] for r in group['other'] if 'line_session' in r} - sessions)
                for fact in group['facts']:
                    kind = fact.get('kind')
                    if not kind:
                        stage = chronicle._stage(fact['q'])
                        if stage == '完成':
                            kind = 'done'
                        elif stage != '推进' and actions._PREP.search(fact['q']) and not _NEGATED_PREP.match(fact['q']):
                            kind = 'prep'
                        else:
                            kind = 'progress'
                    ship += kind == 'done'
                    progress += kind == 'progress'
                    prep += kind == 'prep'
                last = max([f['d'] for f in line['extra']] + [report.by_id[mid]['date'] for mid in line['refs']], default='')
                # 完成某一步不代表整条主线结束。手工改的状态优先，完成日期不移到别的窗口。
                done = bool(ship) or (line['kind'] == 'closed' and start <= last <= end)
                if line.get('status_date'):
                    done = line['kind'] == 'closed' and (bool(ship) or start <= line['status_date'] <= end)
                    if done and not ship:
                        ship = 1
            elif group.get('promise'):
                done = False
            stamp = '已完成' if done else '未完'
            summary = f'推进 {progress + ship} 次，准备 {prep} 次。' if prep or ship or progress else (
                line['status'] if line and start <= last <= end else group['note'] or '这段时间有记录。')
        item = key
        edit = rules['summary_edits'].get(item, {})
        title = policy.clean(edit.get('title', title))
        summary = edit.get('summary', summary)
        confirmed = bool(key in priority or group.get('line') or group.get('facts'))
        evidence_level = 'confirmed' if confirmed else 'clue'
        evidence_label = '已确认成果' if confirmed else '正则待核实线索'
        objects.append(dict(id=item, related_themes=sorted(group['related']), kind='shipped' if done else 'unshipped', icon=icon,
                            evidence_level=evidence_level, evidence_label=evidence_label,
                            title=title, badge_text=title[:7],
                            stamp_text=stamp if len(stamp) <= 4 else '多次',
                            date_label=latest, last_date=latest, summary=summary,
                            status=line['status'] if line else ('已完成' if done else '进行中'),
                            milestones=[dict(date=f['d'], title=f['q'], kind=f['kind']) for f in group.get('facts', [])
                                        if f.get('kind') in ('done', 'progress', 'prep')],
                            quote_note=quote, promise_only=bool(group.get('promise') and not line and not candidates),
                            topic=title, theme_id=group['theme_id'], prep_count=prep, shipped_count=ship, progress_count=progress,
                            sources=[{k: r[k] for k in _FIELDS} for r in sources]))
    objects.sort(key=lambda o: (priority.get(o['id'], 0), o['shipped_count'] + o['progress_count'],
                                o['prep_count'], o['date_label']), reverse=True)
    shipped = [o for o in objects if o['kind'] == 'shipped']
    waiting = [o for o in objects if o['kind'] != 'shipped']
    slots = max(2, 6 - len(shipped)) if priority else 2
    visible = max(4, sum(o['id'] in report.stories for o in shipped))
    overflow = shipped[visible:] + waiting[slots:]
    confirmed_ids = [o['id'] for o in objects if o['evidence_level'] == 'confirmed']
    clue_ids = [o['id'] for o in objects if o['evidence_level'] == 'clue']
    result = dict(prep_items=list(preparations.values()), shipped_objects=shipped[:visible], unshipped_objects=waiting[:slots],
                  overflow_objects=overflow[:24], overflow_total=len(overflow), compare_default=_compare(objects),
                  result_evidence=dict(
                      confirmed_objects=confirmed_ids, clue_objects=clue_ids,
                      confirmed_count=len(confirmed_ids), clue_count=len(clue_ids),
                      note='“已确认成果”来自报告主线、里程碑或人工补记；“正则待核实线索”只是从原话关键词匹配出的完成线索，写进信或结论前须回看原话核实。'))
    counts = dict(prep=sum(o['prep_count'] for o in objects), shipped=sum(o['shipped_count'] for o in objects),
                  progress=sum(o['progress_count'] for o in objects),
                  advanced=sum(bool(o['shipped_count'] or o['progress_count']) for o in objects),
                  confirmed_results=sum(o['shipped_count'] for o in objects
                                        if o['kind'] == 'shipped' and o['evidence_level'] == 'confirmed'),
                  clue_results=sum(o['shipped_count'] for o in objects
                                   if o['kind'] == 'shipped' and o['evidence_level'] == 'clue'))
    return result, len(shipped), len(waiting), counts


def _letter(data_dir, policy, visible):
    import render
    note = policy.report(data_dir / 'profile/note.md', visible).strip()
    title = re.match(r'^#\s+(.+)', note)
    date = re.search(r'\d{4}-\d{2}-\d{2}', title[1] if title else '')
    paragraphs = re.split(r'\n\s*\n', note[title.end():].strip() if title else note)
    claims = []
    records = common.read_source_ledger(data_dir / 'user_writebacks.jsonl', strict=False, warnings=policy.warnings)
    writebacks, _ = common.active_writebacks(records)
    writebacks = list(_dated(writebacks, 'user_writebacks.jsonl', policy))
    corrections = {r['target_claim_id']: r for r in writebacks if r.get('kind') == 'claim_dismiss'
                   and isinstance(r.get('target_claim_id'), str)}
    insights = common.read_ledger(data_dir / 'profile/insights.jsonl', strict=False, warnings=policy.warnings)
    for r in _dated(insights, 'insights.jsonl', policy):
        fact = r.get('fact') or r.get('text')
        if not isinstance(fact, str) or not fact.strip() or r.get('status', 'active') not in ('active', 'confirmed', 'dismissed'):
            continue
        evidence = r.get('evidence') or []
        evidence = evidence if isinstance(evidence, list) else [evidence]
        if any(isinstance(e, dict) and not policy.allowed(e) for e in evidence):
            continue
        if policy.restricted and any((e.get('msg') if isinstance(e, dict) else e) not in visible
                                     for e in evidence if isinstance(e, str) or isinstance(e, dict) and isinstance(e.get('msg'), str)):
            continue
        key = str(r.get('id') or '').strip()
        claim_id = key or 'note-' + _key(' '.join(fact.split()).casefold())
        correction = corrections.get(claim_id)
        if key and r.get('status') == 'dismissed':
            # 有正式编号的判断同步完成后沿用旧版行为，移出列表。旧判断只能依靠补记保留划掉状态。
            continue
        status = 'dismissed' if correction else r.get('status', 'active')
        reply = (correction.get('reply') or correction.get('msg')) if correction else r.get('user_reply') or r.get('reply', '')
        claims.append(dict(id=claim_id, source_type='insight' if key else 'note', text=fact,
                           type_label=render.INSIGHT_TYPE.get(str(r.get('type')), '发现'), status=status,
                           evidence=evidence, reply=reply))
    return dict(title=title[1] if title else '镜中来信', date=date[0] if date else '',
                paragraphs=[p for p in paragraphs if p] or ['还没有来信。聊天里没提到的进展，可以在下面补上。'], claims=claims,
                writebacks=[{k: r.get(k, '') for k in ('id', 'date', 'topic', 'msg')}
                            for r in writebacks if policy.allowed(r)])


def _eyes(data_dir, rows, policy, visible):
    import render
    md = policy.report(data_dir / 'profile/ai-eyes.md', visible)
    try:
        stats = json.loads(_read(data_dir / 'stats_agents.json') or '{}')
        if not isinstance(stats, dict) or any(not isinstance(v, dict) or type(v.get('msgs')) is not int for v in stats.values()):
            raise ValueError
    except (OSError, ValueError, RecursionError):
        policy.warnings.append('stats_agents.json 格式不对，已按可用原话统计。')
        stats = {}
    counts = Counter(norm_agent(r['agent']) for r in rows if r['agent'])
    examples = {}
    for r in rows:
        if common.is_clean_utterance(r['msg']) and len(r['msg']) <= 150:
            examples[norm_agent(r['agent'])] = (r['date'], r['msg'], '')
    # 只统计回复数，不把整段 AI 对话塞进导出的网页。完整对话留在上下文查询里。
    replies = Counter(norm_agent(r['agent']) for r in _corpus(data_dir, policy, replies=True) if r['agent'])
    for tool in replies:
        counts.setdefault(tool, 0)
    if not policy.dirs and common.corpus_path(data_dir).name == 'corpus_dedup.jsonl':
        for name, values in stats.items():
            if isinstance(values, dict) and type(values.get('msgs')) is int:
                counts[norm_agent(name)] = values['msgs']
    cards, misreads = {}, []
    md = re.sub(r'^### (?=AI 也看错过)', '## ', md, flags=re.M)
    for section in re.split(r'(?=^## )', '## 工具\n' + md, flags=re.M):
        if not section.strip():
            continue
        title, blocks = render._parse_agent_section(section)
        if '看错' in title or '误读' in title:
            _, quotes, _ = render._parse_ai_section(section)
            for left, right in zip(quotes[::2], quotes[1::2]):
                misreads.append(dict(ai_say=left[1], user_reply=right[1], date=left[0], agent=left[2]))
            continue
        for b in blocks:
            if not b['head']:
                continue
            name, _, tag = b['head'].replace('：', ':').partition(':')
            tool = render._resolve_agent_id(name)
            cards[tool] = (tag.strip(), dict(render._agent_fields(b['prose'])), b['quotes'])
            counts.setdefault(tool, 0)
    agents = []
    for tool, count in counts.most_common():
        if tool in policy.agents:
            continue
        nickname, fields, quotes = cards.get(tool, ('', {}, []))
        date, quote, _ = quotes[0] if quotes else examples.get(tool, ('', '', ''))
        agents.append(dict(id=tool, name=render.AGENT_NAMES.get(tool, tool), nickname=nickname,
                           msgs=count, reply_count=replies[tool], role=policy.clean(fields.get('主要用来', '')),
                           style=fields.get('在这里怎么说话', ''),
                           quote=quote, quote_date=date))
    return dict(agents=agents, misreads=misreads, note=md if md == HIDDEN_REPORT else '')


# 仅在本机服务渲染当前请求时复用数据，命令行导出仍从文件读取。
_page_payload = ContextVar('desk_page_payload', default=None)


def build_desk_data(home, window='90d', project_dir=None, include_offline_snapshots=False, today=None,
                    *, date_from=None, date_to=None, preloaded=None):
    return build_desk_payload(Path(home) / 'data', window, project_dir, include_offline_snapshots, today,
                              date_from=date_from, date_to=date_to, extended=True, preloaded=preloaded)


def _prepare(data_dir, policy, cutoff, extended):
    import _chronicle as chronicle
    import render
    policy.keep_order = extended
    rows = sorted((r for r in _corpus(data_dir, policy) if r['date'] <= cutoff),
                  key=lambda row: (common.effective_local_date(row), common.sortable_timestamp(row),
                                   int(str(row.get('seq'))) if str(row.get('seq')).isdecimal() else 0))
    aliases = common.load_msg_id_aliases(data_dir.parent)
    catalog, links = theme_inputs(data_dir, aliases)
    rules = chronicle.load_overrides(data_dir)
    report = render.Report(data_dir, policy, rows, _day(cutoff), rules)
    cited = {mid for key in report.action_sections for _, refs in report.claims[key] for mid in refs}
    cited.update(report.match(f['d'], f['q']).get('msg_id') for line in report.lines for f in line['facts'])
    cited.update(mid for line in report.lines for event in line.get('events', []) for mid in event['refs'])
    clues = []
    for row in rows:
        msg = row['msg']
        # 保留用户写在图片前的准备事项，图片标签本身不参与分组和展示。
        if '<img' in msg.lower():
            msg = re.sub(r'<img\b[^>]*>', '', msg, flags=re.I).strip()
            row = dict(row, msg=msg)
        if _SYSTEM.search(msg):
            continue
        if extended:
            if not chronicle.eligible(msg, cited=row['msg_id'] in cited):
                continue
        elif actions._CODE.fullmatch(msg) or common.is_paste_or_code(msg) or _EXERCISE.search(msg):
            continue
        kind = 'prep' if actions._PREP.search(msg) and not _NEGATED_PREP.match(msg) else 'other'
        if extended or report.lines:
            kind = {'完成': 'ship', '推进': 'progress'}.get(chronicle._stage(msg), kind)
        elif _shipped(msg):
            kind = 'ship'
        if kind in ('ship', 'progress') and common.third_party_result(msg):
            kind = 'other'
        clues.append(dict(row, kind=kind))
    assigned = _assign(clues, catalog, links)
    groups, titles = {}, {}
    if extended or report.lines or any(rules[k] for k in ('excluded_results', 'summary_edits', 'merged_stories', 'split_nodes')):
        groups, titles = chronicle._groups(clues, assigned, policy, rules, aliases, report)
        for sid, members in groups.items():
            for _, row in members:
                row.update(corrected_id=sid, corrected_title=titles[sid], weak_topic=(
                    len(members) == 1 and sid not in report.stories and not _project_name(policy.clean(row['proj']))
                    and (titles[sid] == row['msg'][:24] or row['kind'] == 'other' or len(groups) > 100)))
                if row['kind'] == 'prep':
                    row['short'] = policy.clean(_short(policy.clean(row['msg']), titles[sid]))
        clues = [r for r in clues if 'corrected_id' in r]
    return dict(rows=rows, clues=clues, cutoff=cutoff, rules=rules, catalog=catalog, links=links, assigned=assigned,
                groups=groups, titles=titles, report=report, blocked=policy.blocked_sessions, warnings=list(policy.warnings))


def _suggestions(data, report, bets, freezes):
    import _memory as memory
    plan, hold = {}, {}
    planned = {report.clean(b['title']) for b in bets}
    held = {report.clean(f['title']) for f in freezes}
    for promise in report.view['promises']:
        text = promise['text']
        if text not in planned:
            plan[text] = dict(title=text, source='promise')
        if text not in held and promise in report.overdue:
            hold[text] = dict(title=text, source='promise')
    for line in report.lines:
        title = line['name']
        if line['kind'] == 'open' and title not in planned:
            plan.setdefault(title, dict(title=title, source='line'))
        if line['kind'] == 'stalled' and title not in held:
            hold.setdefault(title, dict(title=title, source='line'))
    return dict(plan_candidates=list(plan.values()), hold_candidates=list(hold.values()),
                public_draft=memory.public_draft(data.parent))


def build_desk_payload(data_dir, range_id='30d', project_dir=None, include_offline_snapshots=False, today=None,
                       *, date_from=None, date_to=None, extended=False, preloaded=None):
    import render
    data_dir = Path(data_dir)
    custom = date_from is not None or date_to is not None
    ranges = WINDOWS if extended else RANGES
    if custom:
        if not common.valid_date(date_from) or not common.valid_date(date_to):
            raise ValueError('请用 YYYY-MM-DD 填写有效的开始日期和结束日期。')
        if date_from > date_to:
            raise ValueError('开始日期不能晚于结束日期')
        range_id = 'custom'
        ranges = {**ranges, 'custom': '自选日期'}
    elif not isinstance(range_id, str) or range_id not in ranges:
        range_id = '30d'
    cached = None if custom or extended else _page_payload.get()
    if cached and cached[:4] == (data_dir, project_dir, range_id, include_offline_snapshots) and today is None:
        return cached[4]
    policy = Privacy(data_dir)
    day = _day(today)
    cutoff = max(day.isoformat(), date_to) if custom else day.isoformat()
    prepared = preloaded if preloaded is not None else {}
    identity = (data_dir, extended, frozenset(policy.agents), frozenset(policy.dirs), tuple(policy.words))
    if prepared.get('cutoff') != cutoff or prepared.get('identity') != identity:
        prepared.clear()
        prepared.update(_prepare(data_dir, policy, cutoff, extended), identity=identity)
    else:
        policy.blocked_sessions.update(prepared['blocked'])
        policy.warnings.extend(prepared['warnings'])
    rows, clues, assigned = prepared['rows'], prepared['clues'], prepared['assigned']
    latest = rows[-1]['date'] if rows else ''
    blank = max(0, (day - _day(latest)).days) if latest else 0
    end = _day(latest) if blank >= 30 and not extended else day
    note = f'最后一条记录在 {latest}，距今 {blank} 天。' if blank else ('' if rows else '还没有可展示的原话。')
    catalog, rules = prepared['catalog'], prepared['rules']
    bets = list(_dated(actions.list_bets(data_dir, True, day, warnings=policy.warnings), actions.BETS, policy,
                       ('created_at', 'deadline', 'settled_at')))
    freezes = list(_dated(actions.list_freezes(data_dir, True, day, warnings=policy.warnings), actions.FREEZES, policy,
                          ('created_at', 'updated_at', 'until', 'wake_date')))
    promises = list(_dated(common.read_all_promises(data_dir, project_dir, warnings=policy.warnings),
                           'promises.jsonl', policy))
    visible = {r['msg'] for r in rows} if policy.restricted else set()
    report = prepared['report']
    lines = [] if report.lines else render._eyes_lines(data_dir, md=policy.report(data_dir / 'profile/lines.md', visible))

    def window(key):
        stop = end.isoformat()
        if key == 'custom':
            start, stop = date_from, date_to
        elif key == 'all':
            start = rows[0]['date'] if rows else stop
            if report.lines:
                start = min([start, *(f['d'] for line in report.stories.values() for f in line['extra']),
                             *(p['date'] for p in report.view['promises'])])
        elif key in ('month', 'year'):
            start = end.replace(month=1 if key == 'year' else end.month, day=1).isoformat()
        else:
            start = (end - dt.timedelta(days=int(key[:-1]) - 1)).isoformat()
        selected = [r for r in rows if start <= r['date'] <= stop]
        events = [r for r in clues if start <= r['date'] <= stop]
        period = '全部记录里' if key == 'all' else ranges[key]
        objects, results, waiting, counts = _objects(
            events, catalog, assigned, bets, lines, policy, start, stop, period, rules, report)
        prep, advanced = counts['prep'], counts['advanced']
        advances = counts['shipped'] + counts['progress']
        hint = f'去掉这 {prep} 次查资料和准备，剩下 {advances} 次推进，落在 {advanced} 件事上。'
        if not prep:
            hint = f'没有准备记录，{advances} 次推进落在 {advanced} 件事上。' if advances else '还没有准备或推进记录。'
        elif not advances:
            hint = f'这 {prep} 次都是准备，还没有记录到实际推进。'
        return dict(range=key, span={'from': start, 'to': stop, 'note': note},
                    range_meta={'range': key, 'from': start, 'to': stop, 'message_count': len(selected),
                                'prep_count': prep, 'shipped_count': results, 'in_progress_count': waiting},
                    meta=dict(title='言镜 · 行动复盘', warnings=policy.warnings, agent_count=len({norm_agent(r['agent']) for r in selected if r['agent']}),
                              message_count=len(selected), total_corpus_count=len(rows), data_latest_date=latest, blank_days=blank),
                    headline=dict(total_actions=prep + advances, prep_count=prep, shipped_action_count=counts['shipped'],
                                  progress_action_count=counts['progress'],
                                  shipped_count=results, result_count=results, in_progress_count=waiting,
                                  confirmed_result_count=counts['confirmed_results'],
                                  clue_result_count=counts['clue_results'],
                                  evidence_note='已确认成果来自报告主线/里程碑/人工补记；正则待核实线索仅由关键词匹配，须核实原话。',
                                  before_prefix=f'{period}，共记下', before_suffix='次准备与推进。',
                                  after_prefix=f'{period}，真正做出结果的有', after_suffix='件。',
                                  peel_button=f'去掉 {prep} 次准备' if prep else '只看结果',
                                  peel_hint=hint),
                    **objects)

    keys = ranges if include_offline_snapshots else [range_id]
    views = {k: window(k) for k in keys}
    if 'extras' not in prepared:
        samples = []
        for r in reversed(rows):
            if len(r['msg']) <= 400 and common.is_clean_utterance(r['msg']):
                samples.append({k: v for k, v in r.items() if k not in ('ts', 'msg_fp')})
            if len(samples) == 200:
                break
        prepared['extras'] = policy.clean(dict(letter=_letter(data_dir, policy, visible),
                                               ai_eyes=_eyes(data_dir, rows, policy, visible), search_samples=samples))
        import _chronicle as chronicle
        chronicle.edit_tools(prepared['extras']['ai_eyes']['agents'], rules, policy)
        prepared['warnings'] = list(policy.warnings)
    data = dict(generated_at=dt.datetime.now().isoformat(timespec='seconds'),
                ranges=[dict(id=k, label=v) for k, v in ranges.items()], **views[range_id],
                bets=bets, freezes=freezes, promises=promises,
                offline_snapshots=views if include_offline_snapshots else {})
    if include_offline_snapshots:
        views[range_id] = None
    cleaned = policy.clean(data)
    cleaned.update(prepared['extras'])
    cleaned['report'] = report.view
    cleaned['suggestions'] = _suggestions(data_dir, report, bets, freezes)
    # 新验真卡中的关联编号不属于展示文字，不能被自定义词表改写。
    for source, target in zip(bets, cleaned['bets']):
        for field in ('idea_id', 'story_id', 'correction_sig'):
            if field in source:
                target[field] = source[field]
    return cleaned


def add_offline_writeback(data_dir, msg, topic='general', date=None, ref='页面补充', op_id=''):
    path = Path(data_dir) / 'user_writebacks.jsonl'
    common.assert_not_in_skill_dir(path)
    policy = Privacy(data_dir)
    if not isinstance(msg, str) or not msg.strip():
        raise ValueError('请写下实际发生的事。')
    row = dict(id='wb-' + uuid.uuid4().hex, date=_day(date).isoformat(), source='desk',
               topic=topic.strip() or 'general', msg=msg.strip(), ref=ref.strip() or '页面补充')
    if not op_id:
        common.append_jsonl_atomic(path, row)
    else:
        import _chronicle as chronicle
        sig = chronicle._sig([msg, topic, date, ref])
        with common.file_lock(path):
            records = common.read_source_ledger(path, fail_fast=True)
            prior = next((r for r in records if r.get('op_id') == op_id), None)
            if prior:
                if prior.get('signature') != sig:
                    raise ValueError('这个操作编号已用于其他内容。')
                return policy.clean(prior)
            row.update(op_id=op_id, signature=sig)
            common.atomic_write_jsonl(path, [*records, row])
    return policy.clean(row)


def refute_claim(data_dir, claim_id, source_type='insight', evidence_title='', reason='', offline_fact='', today=None, op_id=''):
    path = Path(data_dir) / 'profile/insights.jsonl'
    common.assert_not_in_skill_dir(path)
    policy = Privacy(data_dir)
    day = _day(today)
    reply = '；'.join(s.strip() for s in (reason, evidence_title, offline_fact) if s.strip()) or '这句说得不对。'
    if not claim_id.strip():
        raise ValueError('请选择要划掉的那句话。')
    claim_id, reason, offline_fact = claim_id.strip(), reason.strip(), offline_fact.strip()
    import _chronicle as chronicle
    sig = chronicle._sig([claim_id, source_type, evidence_title, reason, offline_fact])
    explicit_op = bool(op_id.strip())
    op_id = op_id.strip() or 'dismiss-' + _key(json.dumps([claim_id, reason, offline_fact], ensure_ascii=False))
    writebacks = Path(data_dir) / 'user_writebacks.jsonl'
    common.assert_not_in_skill_dir(writebacks)
    result = dict(id=claim_id, status='dismissed', reply=reply)
    # 固定按补记、判断的顺序拿锁。先核对两份文件，再写补记，最后同步判断。
    with common.file_lock(writebacks), common.file_lock(path):
        records = common.read_source_ledger(writebacks, fail_fast=True)
        if source_type == 'insight':
            rows = common.read_ledger(path, fail_fast=True)
            found = [row for row in rows if row.get('id') == claim_id]
            if not found and claim_id.startswith('note-'):
                source_type = 'note'
            elif len(found) != 1:
                raise ValueError('没找到这条发现，或编号重复，请刷新后再试。')
        prior = next((r for r in records if r.get('kind') == 'claim_dismiss' and r.get('op_id') == op_id), None)
        if prior:
            if explicit_op and prior.get('signature') != sig:
                raise ValueError('这个操作编号已用于其他内容。')
            if prior.get('target_claim_id') != claim_id:
                raise ValueError('这次操作已经用于另一条判断，请刷新后再试。')
            result.update(writeback=prior, reply=prior.get('reply') or prior.get('msg') or reply)
        elif explicit_op or offline_fact or source_type != 'insight':
            row = dict(id='wb-' + uuid.uuid4().hex, date=day.isoformat(), source='desk', topic='纠正',
                       msg=offline_fact or reply, ref=f'页面更正：{claim_id} {evidence_title}'.strip(),
                       kind='claim_dismiss', op_id=op_id, target_claim_id=claim_id, reply=reply, signature=sig)
            records.append(row)
            common.atomic_write_jsonl(writebacks, records)
            result['writeback'] = row
        if source_type == 'insight':
            latest = next((r for r in reversed(records) if r.get('kind') == 'claim_dismiss'
                           and r.get('target_claim_id') == claim_id), None)
            if latest and prior:
                reply = latest.get('reply') or latest.get('msg') or reply
            update = dict(status='dismissed', reply=reply, user_reply=reply)
            if any(found[0].get(k) != v for k, v in update.items()):
                found[0].update(update)
                common.atomic_write_jsonl(path, rows)
    return policy.clean(result)
