# -*- coding: utf-8 -*-
"""WordMirror 脚本共用的数据定位、语料读取、信噪比过滤与个人表达指纹工具。"""
import collections
import datetime
import json
import os
import re


def _find_base():
    """返回 (数据仓库根, 定位方式说明)。"""
    def _has_data(p):
        return os.path.isdir(os.path.join(p, 'data'))
    env = os.environ.get('WORD_MIRROR_HOME')
    if env:
        if _has_data(env):
            return env, '环境变量 WORD_MIRROR_HOME'
        return env, '环境变量 WORD_MIRROR_HOME（还没有数据，首次写入时创建）'
    home = os.path.join(os.path.expanduser('~'), '.wordmirror')
    bind_p = os.path.join(home, 'bind.json')
    if os.path.isfile(bind_p):
        try:
            target = json.load(open(bind_p, encoding='utf-8')).get('home', '')
        except Exception:
            target = ''
        if target and _has_data(target):
            return target, 'bind 指针（%s）' % bind_p
    if _has_data(home):
        return home, '标准位置 ~/.wordmirror'
    d = os.path.dirname(os.path.abspath(__file__))
    while True:
        if _has_data(d) and any(os.path.exists(os.path.join(d, 'data', f))
                                for f in ('corpus_dedup.jsonl', 'corpus_all.jsonl')):
            return d, '仓库布局（向上找到 %s）' % d
        parent = os.path.dirname(d)
        if parent == d:
            break
        d = parent
    return home, '默认 ~/.wordmirror（还没有数据，首次写入时创建）'


BASE, BASE_SOURCE = _find_base()
DATA = os.path.join(BASE, 'data')
PRODUCTS = os.path.join(BASE, 'products')

# 通用动作/领域参考词表（兼容旧 stats_wordfreq.json 口径；个人口头禅指纹改由 extract_personal_phrases 动态挖掘）
WORD_FREQ = ['继续', '完成', '搞定', '做完', '算了', '不做了', '放弃', '定了', '决定',
             '写', '改', '做', '用', '建', '删', '加', '提', '记', '查', '翻', '试',
             '代码', '项目', '方案', '数据库', '接口', '前端', '后端', '部署', '发布', '上线',
             '问题', '报错', '错了', '不对', '还原', '从头', '重新', '重试', '等一下',
             '月报', '周报', '总结', '复盘', 'TODO', 'OK', '版本']

# 关键词过滤词表：实体词抽取时要去掉的噪声词
FUNC_WORDS = ['这个', '那个', '这样', '那样', '可以', '应该', '需要', '觉得', '认为', '可能',
              '看看', '试试', '试试看', '先', '再', '然后', '但是', '所以', '因为', '如果',
              '我们', '你们', '他们', '自己', '什么', '怎么', '为什么', '哪里', '多少',
              '继续', '完成', '搞定', '做完', '算了', '不做了', '放弃', '定了', '决定',
              '写', '改', '做', '用', '建', '删', '加', '提', '记', '查', '翻', '试',
              '代码', '项目', '方案', '数据库', '接口', '前端', '后端', '部署', '发布', '上线',
              '谢谢', '好的', '明白', '清楚了', '麻烦', '帮忙', '帮我', '安排',
              '问题', '报错', '错了', '不对', '还原', '从头', '重新', '重试', '等一下',
              '月报', '周报', '总结', '复盘', 'TODO', 'OK', '版本',
              '是的', '嗯', '对', '好', '行', '了解', '同步', '确认', '理解',
              '还', '就', '也', '都', '要', '想', '会', '能', '没', '很',
              '吧', '吗', '呢', '把', '给', '跟', '和', '与', '及', '或',
              '但', '而', '并', '只', '才', '又', '最', '太', '真', '挺',
              '有点', '一下', '你', '我', '他', '她', '它', '这', '那',
              '是', '有', '说', '干', '弄', '整', '来', '去', '到', '在',
              '上', '下']

WORDS = WORD_FREQ

# 纯口水词：整句剔除这些应答/客套/语气词后什么都不剩，则属于无信息量应答
_FILLER_TOKENS = re.compile(
    r'(继续|接着来?|然后呢?|好的|好嘞|好吧|好|行吧|行|可以啊?|嗯+|收到|同意|认可|确认|要的?|需要|是的?|对啊?|'
    r'hi|hello|你好|bro|兄弟|谢谢|感谢|辛苦|ok|okay|yes|no|go|next|再见|拜拜|没问题|不错|牛啊?|赞|'
    r'你|我|那|就|吧|啊|呀|呢|嘛|哦|哈+|了|的|'
    r'[！!？?~…。，,、.\s])', re.I
)

# 代码/日志/配置粘贴特征：用于从矿脉中过滤掉非用户口语表达的整段粘贴
_CODE_LINE_RE = re.compile(
    r'^\s*(?:import |from |def |class |function |const |let |var |return |SELECT |CREATE |INSERT |UPDATE |'
    r'Traceback \(most recent|File "|at [^\s]+\(|Error:|Exception:|WARNING:|INFO:|DEBUG:|'
    r'diff --git|@@ |\+\+\+ |---|<\?xml|<!DOCTYPE|\{|\}|\[|\]|\$|PS [A-Z]:\\|[A-Z]:\\[^\s]+)',
    re.I
)
_CODE_SYMBOL_RE = re.compile(r'[{}<>;`\\|]|\b(?:https?://|def |function |const |import |Traceback)\b')
_INTERNAL_ID_RE = re.compile(r'\bC[01]\d\b')

# 个人表达指纹过滤：排除纯通用连接词/结构词/代码常用英文词
_PHRASE_STOP = {
    '一个', '这个', '那个', '一下', '现在', '目前', '已经', '还是', '不是', '没有', '可以', '需要',
    '应该', '如果', '因为', '所以', '但是', '不过', '然后', '或者', '以及', '还有', '怎么', '什么',
    '为什么', '哪里', '时候', '地方', '问题', '代码', '文件', '目录', '函数', '方法', '数据', '内容',
    '东西', '里面', '上面', '下面', '这里', '那里', '这样', '那样', '就是', '都是', '也是', '这是',
    '帮我', '帮忙', '看看', '看下', '改一下', '改下', '查一下', '检查一下', '看一下', '处理一下',
    '一下吧', '给我', '把我', '跟我', '让我', '我们', '你们', '他们', '自己', '大家', '知道', '觉得',
    '感觉', '可能', '大概', '基本', '主要', '直接', '一起', '开始', '完成', '出来', '进去', '回去',
    '测试', '模块', '接口', '逻辑', '功能', '重构', '方案', '报错', '样式', '边界', '用例', '组件',
    '项目', '版本', '配置', '部署', '上线', '结构', '实现', '修改', '优化', '修复', '支持', '处理',
    '单测', '打包', '导出', '导入', '查询', '更新', '删除', '新增', '整理', '检查', '看看', '解释',
    'the', 'and', 'for', 'with', 'that', 'this', 'from', 'have', 'are', 'not', 'but', 'you', 'your',
    'http', 'https', 'true', 'false', 'null', 'none', 'json', 'html', 'python', 'script', 'file',
    'error', 'line', 'lines', 'code', 'test', 'data', 'path', 'const', 'return', 'import', 'class',
    'function', 'pasted', 'text', 'delegated', 'task', 'node', 'thread', 'image', 'screenshot',
}


def strip_invisible(s):
    """去掉零宽字符并规整首尾空白。"""
    return re.sub(r'[\u200b\u200e\u200f\ufeff]', '', s or '').strip()


def is_filler(msg):
    """整句剔除口水应答后为空 → 没有实质信息量。"""
    m = strip_invisible(msg)
    if not m:
        return True
    return not _FILLER_TOKENS.sub('', m)


def is_paste_or_code(msg):
    """判断一条消息是否主要是粘贴的代码、报错栈、占位符、系统转派或配置块，而非用户自然口语。"""
    m = strip_invisible(msg)
    if not m:
        return True
    if _INTERNAL_ID_RE.search(m):
        return True
    if '[Pasted text' in m or 'Delegated task node:' in m or '<t3_code_instructions>' in m:
        return True
    if m.startswith(('```', '{', '[', '<', 'Traceback', 'diff --git', 'PS ', 'http://', 'https://')):
        return True
    lines = [l for l in m.splitlines() if l.strip()]
    if len(lines) >= 6:
        code_lines = sum(1 for l in lines if _CODE_LINE_RE.match(l))
        if code_lines / len(lines) >= 0.35:
            return True
    # 超长文本中如果中文占比很低且代码符号密集，大概率是贴日志/英文文档/配置
    if len(m) > 260:
        zh = len(re.findall(r'[\u4e00-\u9fff]', m))
        sym = len(_CODE_SYMBOL_RE.findall(m))
        if zh / len(m) < 0.15 and sym >= 6:
            return True
    if len(m) > 1500:
        return True
    return False


def is_clean_utterance(msg):
    """适合展示或抽样的自然口语原话：非代码/路径/内部编号，非纯口水。"""
    m = strip_invisible(msg)
    if not m or is_filler(m) or is_paste_or_code(m):
        return False
    if re.search(r'[\\/{}<>`=]|https?:', m):
        return False
    return True


def topic(r):
    """从 proj 字段抽取归一化可读主题名：
    兼容 Claude/WorkBuddy/CatPaw 的盘符编码目录（如 E--agent-blue-skillhub、C--Users-foo-bar）
    与普通路径（E:\\agent\\blue-skillhub），避免同一项目跨工具被拆成不同主题。"""
    p = (r.get('proj') or '').replace('\\', '/').strip()
    if not p:
        return '(none)'
    seg = p.rstrip('/').split('/')[-1]
    # 剥离 Windows 盘符路径编码前缀：如 E--agent-blue-skillhub / c--Users-xxx-agent-demo
    m_drive = re.match(r'^[a-zA-Z]--(.+)$', seg)
    if m_drive:
        rest = m_drive.group(1)
        # 剥离常见祖先父目录前缀（Users-<name>-、agent-、work-、projects-、repos-、code-、Desktop-）
        rest = re.sub(r'^(?:Users-[^-]+-)?(?:(?:agent|work|projects?|repos?|code|dev|Desktop|Documents)-)+', '', rest, flags=re.I)
        seg = rest or m_drive.group(1)
    seg = seg.strip('-').replace('--', '-').strip()
    if seg and re.fullmatch(r'[0-9a-fA-F\-]{6,40}', seg):
        return '(none)'
    return seg[:30].lower() if seg else '(none)'


def read_jsonl(path):
    rows, skipped = [], 0
    if not os.path.exists(path):
        return rows, skipped
    with open(path, encoding='utf-8', errors='replace') as _fh:
        for line in _fh:
            line = line.strip()
            if not line:
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                skipped += 1
    return rows, skipped


def valid_date(value):
    try:
        datetime.date.fromisoformat(value)
        return bool(re.fullmatch(r'\d{4}-\d{2}-\d{2}', value))
    except (TypeError, ValueError):
        return False


def extract_personal_phrases(rows, top_n=30, min_count=3, min_days=2):
    """从用户真实语料中自动挖掘个人高频表达指纹（不依赖写死词表）。

    结合中文 2-6 字高内聚短语、独立短句口头禅和英文口头词，按跨天/跨会话复现度打分，
    并去除高频子串冗余，确保挖出的是用户本人的说话习惯而非单次粘贴或通用停用词。
    """
    usable = [r for r in rows if r.get('date') and not is_paste_or_code(r.get('msg', ''))]
    if not usable:
        return []

    # 按自然边界切分子句，统计 2-5 字中文 n-gram 与独立短句/英文词的频次、跨天数、跨会话数
    stats = {}  # phrase -> {'count': int, 'days': set, 'sids': set, 'agents': Counter, 'months': Counter, 'examples': list}

    def _add(phrase, r, left_ch='^', right_ch='$'):
        st = stats.get(phrase)
        if st is None:
            st = {
                'count': 0,
                'days': set(),
                'sids': set(),
                'agents': collections.Counter(),
                'months': collections.Counter(),
                'lefts': collections.Counter(),
                'rights': collections.Counter(),
                'examples': [],
            }
            stats[phrase] = st
        st['count'] += 1
        st['lefts'][left_ch] += 1
        st['rights'][right_ch] += 1
        d = r.get('date', '')
        st['days'].add(d)
        st['sids'].add((r.get('agent', ''), r.get('sid') or d))
        st['agents'][r.get('agent', '')] += 1
        if len(d) >= 7:
            st['months'][d[:7]] += 1
        if len(st['examples']) < 3:
            snippet = strip_invisible(r.get('msg', '')).replace('\n', ' ')
            if 4 <= len(snippet) <= 120 and all(e['msg'] != snippet for e in st['examples']):
                st['examples'].append({
                    'date': d,
                    'agent': r.get('agent', ''),
                    'sid': r.get('sid', ''),
                    'msg': snippet,
                })

    # 切分符含中英文标点与空白，提升中文片段内聚性
    split_re = re.compile(r'[，。！？、；：\u201c\u201d\u2018\u2019"\'（）()\[\]【】\s,.;:!?~…\-—/\\]+')
    en_re = re.compile(r'\b[a-zA-Z]{2,12}\b')
    zh_clause_re = re.compile(r'[\u4e00-\u9fff]{2,14}')
    bad_edge = set('的了呢吧吗啊呀嘛哦哈在和跟与把被对给从向也就都还很更最太真挺这那你我他她它个才只又并而但')

    for r in usable:
        m = strip_invisible(r.get('msg', ''))
        if not m or is_filler(m):
            continue
        seen_in_msg = {}  # phrase -> (left_ch, right_ch)
        # 1. 完整短句（2-10 字，非纯口水）直接作为高价值口头禅候选
        if 2 <= len(m) <= 10 and not re.search(r'[\\/{}<>`=]', m):
            seen_in_msg[m] = ('^', '$')
        # 2. 子句内中文短语（2-5 字），记录左右邻接字以剔除切词残片（如“才这段逻”）
        for chunk in split_re.split(m):
            chunk = chunk.strip()
            if not chunk:
                continue
            for seg in zh_clause_re.findall(chunk):
                L = len(seg)
                if 2 <= L <= 6 and seg[0] not in bad_edge and seg[-1] not in bad_edge:
                    seen_in_msg.setdefault(seg, ('^', '$'))
                for n in (2, 3, 4):
                    if L < n:
                        continue
                    for i in range(L - n + 1):
                        g = seg[i:i + n]
                        if g[0] in bad_edge or g[-1] in bad_edge:
                            continue
                        if g in _PHRASE_STOP or g in FUNC_WORDS:
                            continue
                        lch = seg[i - 1] if i > 0 else '^'
                        rch = seg[i + n] if i + n < L else '$'
                        seen_in_msg.setdefault(g, (lch, rch))
            # 3. 高频英文口语词（排除常见编程词）
            for w in en_re.findall(chunk):
                wl = w.lower()
                if wl not in _PHRASE_STOP and len(wl) >= 2:
                    seen_in_msg.setdefault(wl, ('^', '$'))
        for p, (lch, rch) in seen_in_msg.items():
            if p not in _PHRASE_STOP and not is_filler(p):
                _add(p, r, lch, rch)

    # 数据量较小时自动放宽门槛，确保小语料也有产出
    eff_min_days = 1 if len({r.get('date', '') for r in usable}) < 5 else min_days
    eff_min_count = 2 if len(usable) < 80 else min_count

    cands = []
    for p, st in stats.items():
        if st['count'] < eff_min_count or len(st['days']) < eff_min_days:
            continue
        # 左右邻接锁死检查：如果 >=85% 次数的左邻或右邻都是同一个汉字（且非句首/句尾边界），
        # 说明它只是某个更长词被硬切开的残片（如“才这段逻”），直接淘汰
        top_l, cnt_l = st['lefts'].most_common(1)[0]
        top_r, cnt_r = st['rights'].most_common(1)[0]
        if st['count'] >= 3:
            if top_l != '^' and cnt_l / st['count'] >= 0.85 and len(st['lefts']) <= 2:
                continue
            if top_r != '$' and cnt_r / st['count'] >= 0.85 and len(st['rights']) <= 2:
                continue
        # 评分：兼顾跨天稳定性、跨会话普及度与表达长度（3-5 字短语比泛化 2 字词更具个人辨识度）
        len_bonus = 1.4 if 3 <= len(p) <= 6 else 1.0
        score = st['count'] * (1 + 0.5 * len(st['days']) + 0.4 * len(st['sids'])) * len_bonus
        cands.append((score, p, st))
    cands.sort(key=lambda x: (-x[0], -x[2]['count'], -len(x[1])))

    # 子串去冗余：若较短词 A 绝大多数时候只是较长词 B 的一部分，丢弃 A；
    # 若长词 B 频次远低于短词 A，允许保留，只去掉几乎被包含的残片
    kept = []
    for score, p, st in cands:
        redundant = False
        for _, kp, kst in kept:
            if p in kp and st['count'] <= kst['count'] * 1.25:
                redundant = True
                break
            if kp in p and kst['count'] >= st['count'] * 1.6 and len(p) - len(kp) <= 2:
                redundant = True
                break
        if redundant:
            continue
        kept.append((score, p, st))
        if len(kept) >= top_n:
            break

    out = []
    for _, p, st in kept:
        days_sorted = sorted(d for d in st['days'] if d)
        out.append({
            'phrase': p,
            'count': st['count'],
            'days': len(days_sorted),
            'sessions': len(st['sids']),
            'first': days_sorted[0] if days_sorted else '',
            'last': days_sorted[-1] if days_sorted else '',
            'agents': dict(st['agents'].most_common(4)),
            'months': dict(sorted(st['months'].items())),
            'examples': st['examples'],
        })
    return out
