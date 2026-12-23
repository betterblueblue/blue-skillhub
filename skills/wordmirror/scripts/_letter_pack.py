# -*- coding: utf-8 -*-
"""年度朋友长信底料包：只读提取可见原话的覆盖、节奏、说法参考、片段候选与防踩雷底账。

只读：不写任何文件到数据目录或磁盘；只用 Python 标准库 + 本技能现有模块。
所有输出文本都经过 Privacy.clean 脱敏；先按完整会话排除隐私，再按日期范围筛选。
"""
import bisect
import collections
import datetime as dt
import json
import math
import os
import re
from functools import lru_cache
from pathlib import Path

import _common as common
import _memory as memory
from _privacy import Privacy
from _registry import norm_agent


# 单测可把它替换成固定时区；None 表示跟随系统本地时区。
LOCAL_TZ = None
# 单测可注入“今天”的日期，None 表示跟随本地系统日期。
TODAY = None

MOMENTS_GROUPS = ('contrast_and_rigor', 'honesty_and_joy', 'life_glimpses', 'recurring_pulls')
MOMENT_LIMIT = 10  # 每组最多保留 10 条（要求 6–12 条）

# 约会工具：日期统一用 YYYY-MM-DD，年份统一成四位整数。
_DATE_RE = re.compile(r'^\d{4}-\d{2}-\d{2}$')
_YEAR_RE = re.compile(r'^\d{4}$')


# ===== 通用小工具 =====

def _text(value):
    if isinstance(value, str):
        return value
    if value is None:
        return ''
    return str(value)


def _clean(policy, value):
    """输出前统一脱敏。"""
    return policy.clean(_text(value))


def _compact(value):
    return ''.join(_text(value).split())


def _clip(policy, value, limit):
    """先脱敏再截断，避免截断点把敏感词或脱敏标记切成半截。"""
    cleaned = policy.clean(_text(value))
    if len(cleaned) <= limit:
        return cleaned
    clipped = cleaned[:limit]
    # 截断点若落在 [已脱敏] 中间，退回到标记开头。
    tail = clipped.rfind('[')
    if tail >= 0 and ']' not in clipped[tail:]:
        clipped = clipped[:tail]
    return clipped.rstrip() + '…'


@lru_cache(maxsize=256)
def _norm_tool(name):
    return norm_agent(name) or '未知工具'


def _row_tool(row):
    return _norm_tool(_text(row.get('agent') or row.get('source') or ''))


def _row_sid(row):
    return _text(row.get('sid') or row.get('session_id') or '')


def _row_proj(row):
    return common.topic({'proj': _text(row.get('proj') or row.get('project') or '')})


def _seq_int(value):
    return int(value) if isinstance(value, int) and not isinstance(value, bool) or (
        isinstance(value, str) and value.isdecimal()) else 0


# ===== 参数校验与日期范围 =====

def _parse_day(value, label):
    if not isinstance(value, str) or not _DATE_RE.match(value) or not common.valid_date(value):
        raise ValueError(f'{label}请用有效日期，格式为 YYYY-MM-DD。')
    return value


def _normalize_window(year, date_from, date_to, as_of):
    """返回 (mode, year, from, to, as_of)。year 与 date_from/date_to 互斥。"""
    if year is not None:
        if date_from is not None or date_to is not None:
            raise ValueError('年份（--year）与起止日期（--from/--to）不能同时填写。')
        if isinstance(year, bool):
            raise ValueError('年份请用四位数字，例如 2025。')
        if isinstance(year, int):
            year_int = year
        elif isinstance(year, str) and _YEAR_RE.match(year.strip()):
            year_int = int(year.strip())
        else:
            raise ValueError('年份请用四位数字，例如 2025。')
        if not 1000 <= year_int <= 9999:
            raise ValueError('年份请用四位数字，例如 2025。')
        mode = 'year'
        win_from = f'{year_int:04d}-01-01'
        win_to = f'{year_int:04d}-12-31'
    else:
        year_int = None
        if date_from is not None:
            date_from = _parse_day(date_from, '开始日期')
        if date_to is not None:
            date_to = _parse_day(date_to, '结束日期')
        if date_from and date_to and date_from > date_to:
            raise ValueError('开始日期不能晚于结束日期。')
        mode = 'custom' if (date_from is not None or date_to is not None) else 'all'
        win_from, win_to = date_from, date_to
    as_of_day = None
    if as_of is not None:
        if isinstance(as_of, dt.datetime):
            as_of = as_of.date()
        if isinstance(as_of, dt.date):
            as_of = as_of.isoformat()
        as_of_day = _parse_day(as_of, 'as_of')
    return mode, year_int, win_from, win_to, as_of_day


# ===== 原始时间戳解析 =====

def _parse_local_time(ts, tz):
    """把秒/毫秒时间戳或 ISO 字符串换算成本地时间；没有具体时刻时返回 None。"""
    return common.parse_local_time(ts, tz)


def _today_local(tz):
    """返回本地日期；单测可通过模块变量 TODAY 注入固定日期。"""
    fixed = TODAY
    if fixed is not None:
        if isinstance(fixed, dt.datetime):
            fixed = fixed.date()
        if isinstance(fixed, dt.date):
            return fixed
        if isinstance(fixed, str) and common.valid_date(fixed):
            return dt.date.fromisoformat(fixed)
    try:
        if tz is not None:
            return dt.datetime.now(tz).date()
        return dt.date.today()
    except (OverflowError, OSError, ValueError):
        return dt.date.today()


# ===== 语料清洗与候选筛选 =====

_LOG_LINE_RE = re.compile(
    r'^\s*(?:Traceback \(most recent|File "|(?:[A-Za-z_]\w*)?(?:Error|Exception):|at [\w$.<>]+\(|'
    r'\$ |PS [A-Za-z]:\\|diff --git|@@ |\+\+\+ |--- |\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}|'
    r'\[?(?:INFO|WARN|WARNING|ERROR|DEBUG|TRACE)\]?[: ])', re.M)
_CODEISH_LINE_RE = re.compile(
    r'^\s*(?:import |from .+ import |def |class |function |const |let |var |return |#include|SELECT |'
    r'INSERT |UPDATE |CREATE |<\?xml|<!DOCTYPE|[{}\[\]]\s*$)')
# 通用中文/中英语言特征：只描述语言现象，不绑定任何个人词汇、地名或项目名。
_CONTRAST_STRONG_RE = re.compile(
    r'并不是.{0,12}而是|不是.{1,15}而是|(?:别|不要|少)(?:瞎|乱|胡)(?:编|说|写|猜)|'
    r'瞎编|胡编|乱编|编造|捏造|杜撰|你编的|又编|幻觉|胡说|瞎说|乱说|别糊弄|拆穿|较真|'
    r'立规矩|先说好|说好了|以后都|以后一律|一律|严禁|禁止|不许|不准|不得|凭什么|你确定|确定吗|'
    r'真的吗|证据呢|依据呢|出处呢|来源呢|查无此处|查无此|不存在这|拿出(?:证据|依据)|'
    r'(?:下次|往后|今后)(?:都|必须|不要|别|记得|一定)|没有(?:证据|依据|出处)|'
    r'以后.{0,10}(?:都|一律|统一|必须|不要|别|记得|先|要)|下次.{0,10}(?:都|必须|不要|别|记得|先|要)|'
    r'每次.{0,8}(?:都|必须|不要|别|要)|(?:必须|务必).{0,6}(?:依据|证据|出处|来源|核实|核对|标注|说明)|'
    r'拿(?:证据|依据|出处|来源)(?:来|说话)?|哪来的(?:数据|结论|证据)|谢谢(?:你)?的?(?:指正|纠正|提醒)|'
    r'不接受|不认可|不认同')
_CONTRAST_MILD_RE = re.compile(
    r'不是|而是|反过来|恰恰相反|其实|实际上|说到底|说白了|反而|不对|说错|搞错|弄错|理解错|看错|记错|'
    r'确认一下|核实|查证|验证|来源|出处|证据|依据|规矩|规则|原则|底线|标准|必须|务必|认真|严格|别乱|别瞎|'
    r'要求|统一|核对|说清楚|讲清楚|指正')
_HONESTY_STRONG_RE = re.compile(
    r'我(?:错了|弄错了?|搞错了?|看错了?|记错了?|理解错了?|写错了?|说错了?|算错了?|疏忽了?|没看清|没注意|忘了)|'
    r'是我(?:的错|弄错|搞错|看错|记错|疏忽|没注意|不对|不好)|怪我|认错|检讨|惭愧|抱歉|不好意思|对不起|'
    r'你说得对|你说得有道理|有道理|受教|学到了|长知识|请教|能教教|教教我|怎么学|不太懂|没弄明白|想不通|'
    r'谢谢(?:你)?的?(?:指正|纠正|提醒)|指正|纠正一下|'
    r'原来如此|太棒了|太好了|好耶|太开心|好开心|真开心|超开心|兴奋|激动|惊喜|成就感|幸福|满足感|美滋滋|笑死|乐死|'
    r'终于(?:成功了?|完成了?|跑通了?|通过了?|搞定了?|成了|好了|看到|等到|到了|拿到|学会了|搞出来)|'
    r'成功了|成了[!！~]|成了$|太牛了|厉害了|绝了|大功告成|圆梦')
_HONESTY_MILD_RE = re.compile(
    r'明白|懂了|确实|同意|感谢|谢谢|新手|小白|入门|第一次|刚开始|想学|推荐|建议|你怎么看|想听听|'
    r'喜欢|高兴|开心|快乐|厉害|牛啊|赞|哈哈|终于|真香|上头|舒服|爽|问一下|想问问|有没有(?:推荐|建议)')
_LIFE_STRONG_RE = re.compile(
    r'家人|父母|爸妈|爸爸|妈妈|我爸|我妈|老婆|老公|对象|男朋友|女朋友|伴侣|孩子|儿子|女儿|娃|宝宝|'
    r'爷爷|奶奶|外公|外婆|姥姥|姥爷|哥哥|姐姐|弟弟|妹妹|朋友|同学|同事|室友|邻居|亲戚|表弟|表妹|表哥|表姐|'
    r'睡觉|失眠|睡不着|没睡好|睡不好|补觉|午觉|早睡|晚睡|熬夜|起床|早起|懒觉|午睡|吃饭|早饭|午饭|晚饭|做饭|'
    r'买菜|外卖|零食|面包|饺子|面条|水果|蔬菜|粥|吃饭|'
    r'跑步|慢跑|散步|运动|健身|瑜伽|打球|篮球|羽毛球|乒乓球|游泳|爬山|骑车|骑行|徒步|唱歌|跳舞|'
    r'体检|看病|医院|感冒|发烧|咳嗽|吃药|牙疼|头疼|减肥|'
    r'搬家|打扫|房租|房东|装修|天气|下雨|下大雨|下雪|降温|台风|刮风|太阳|地铁|公交|高铁|火车|飞机|出差|旅行|旅游|度假|'
    r'放假|假期|超市|菜市场|菜场|书店|快递|小区|楼下|猫咪?|狗狗?|宠物|浇花|种菜|钓鱼|摄影|拍照|电影|电影院|'
    r'电视剧|追剧|综艺|动漫|演唱会|吉他|钢琴|画画|水彩|素描|书法|小说|漫画|咖啡|奶茶|烘焙|蛋糕|火锅|烧烤|'
    r'焦虑|崩溃|压力(?:好|很|太|挺|比较|有点)?大|好累|累死|疲惫|难过|伤心|委屈|生气|烦死|好烦|紧张|害怕|孤独|'
    r'想哭|释然|放松|治愈|心情(?:不好|很好|不错|挺好|好|差)|(?<![A-Za-z])emo(?![A-Za-z])')
_LIFE_EN_RE = re.compile(
    r'\b(?:mom|mum|mother|mommy|dad|father|daddy|parents|family|wife|husband|partner|girlfriend|boyfriend|'
    r'son|daughter|kid|kids|child|children|baby|grandma|grandpa|sister|brother|friend|friends|roommate|'
    r'sleep|slept|insomnia|nap|tired|exhausted|breakfast|lunch|dinner|cook|cooking|bake|baking|coffee|tea|'
    r'run|running|jog|walk|walking|gym|workout|yoga|swim|swimming|hike|hiking|cycling|bike|dance|sing|'
    r'movie|cinema|music|concert|show|series|anime|game|gaming|book|books|reading|novel|manga|draw|painting|'
    r'photo|photography|cat|cats|dog|dogs|pet|plants|garden|fishing|weather|rain|raining|sunny|snow|storm|'
    r'weekend|holiday|vacation|travel|trip|flight|train|subway|bus|commute|supermarket|market|mall|bookstore|'
    r'package|neighbor|neighbour|apartment|rent|moving|cleaning|laundry|hospital|doctor|dentist|sick|fever|'
    r'cough|headache|medicine|diet|lose weight|happy|joyful|excited|glad|proud|relieved|relaxed|calm|sad|'
    r'anxious|anxiety|stressed|stress|lonely|angry|upset|cry|crying|tired out|burned out)\b', re.I)
_LIFE_STRONG_EN_RE = _LIFE_EN_RE
_CONTRAST_EN_RE = re.compile(
    r'\b(?:not\s+.{0,20}?\s+but|actually|in fact|to be honest|prove|evidence|source|citation|cite|'
    r'verify|double[- ]check|check again|make (?:things|it) up|don\'t (?:make|guess)|stop guessing|'
    r'you\'re wrong|that\'s wrong|not true|wrong|mistake here|are you sure|really\?|'
    r'set a rule|rule:|from now on|always verify|must (?:cite|verify|check)|show me the source)\b', re.I)
_HONESTY_EN_RE = re.compile(
    r'\b(?:i was wrong|my (?:bad|mistake|fault)|i made a mistake|i misread|i missed that|sorry|apologize|'
    r'thank you|thanks|you\'re right|you are right|good point|fair point|learned something|teach me|'
    r'how do i learn|i don\'t understand|makes sense now|finally (?:works|worked|done|passed)|'
    r'it works|that worked|yes!|awesome|amazing|excited|so happy|feels good|proud of|great job|well done|'
    r'nailed it)\b', re.I)
_PULL_EN_DESIRE_RE = re.compile(
    r'\b(?:again|still want|keep thinking|can\'t stop|can’t stop|back to|tempted|miss(?:ing)?|'
    r'revisit|want to try|one more time|someday|some day)\b', re.I)
_PULL_EN_FOCUS_RE = re.compile(
    r'\b(?:give up|gave up|quit|stop|focus|only one|let go|drop it|move on|settle|cut it out|'
    r'no more|stick to)\b', re.I)
_PULL_EN_START_RE = re.compile(
    r'\b(?:start|restart|start over|try again|begin|plan to|going to|want to|pick up|new project)\b', re.I)
_LIFE_MILD_RE = re.compile(
    r'周末|休息|逛|买|吃|喝|睡|玩|走|花|猫|狗|书|音乐|游戏|照片|风景|家里|回家|路上|阳光|海边|山上|公园|'
    r'心情|情绪|开心|高兴|难受|困|饿|撑|温度')
_TECH_RE = re.compile(
    r'接口|数据库|函数|报错|代码|bug|api|sql|部署|上线|前端|后端|json|python|javascript|typescript|'
    r'git|commit|push|服务器|脚本|组件|框架|算法|重构|测试|调试|模型|prompt|token|依赖|编译|终端|'
    r'命令|目录|文件|项目|需求|版本|分支|合并|运行|参数|返回值', re.I)
_PULL_DESIRE_RE = re.compile(
    r'又想|还想|还是想|想再|想坚持|重新(?:开始|捡|做|学|搞|练|写|拍)|回头(?:做|弄|搞|学)|放不下|舍不得|纠结|犹豫|摇摆|'
    r'忍不住|手痒|心痒|念念不忘|老想着|总想着|开新坑|新方向|另起炉灶|换个方向|换赛道|转向|转而|改成|改用|'
    r'换成|转去|改做|重拾|捡起|又捡起|再试一次|再来一次|重来|捡起来|捡回')
_PULL_FOCUS_RE = re.compile(
    r'不折腾|别折腾|少折腾|不搞了|不做了|不碰了|不学了|不练了|不写了|不拍了|算了|放弃|收手|收心|戒掉|停掉|停一停|'
    r'专注|专心|聚焦|只做|就做|定下来|别再|不想再|不再|脚踏实地|先停|放一放|缓一缓|沉下心|收一收|删掉|砍掉|'
    r'精简|回到正轨|管好自己')
_PULL_START_RE = re.compile(r'想做|想搞|想学|想练|想写|想拍|想开|打算|准备|计划|开始学|开始做|入坑|试试看')

# 短语挖掘的停用碎片与边界虚字（仅通用中文虚词）。
_SPLIT_RE = re.compile(r'[，。！？、；：,.!?;:\s"“”\'‘’（）()\[\]【】《》<>—\-~…]+')
_ZH_RUN_RE = re.compile(r'[\u4e00-\u9fff]{2,}')
_ASCII_WORD_RE = re.compile(r'[a-zA-Z][a-zA-Z0-9_+.#-]{2,15}')
_BAD_EDGE = set('的了呢吧吗啊呀嘛哦哈在和跟与把被对给从向也就都还很更最太真挺这那你我他她它个才只又并而但')
_STOP_PHRASES = frozenset(common.FUNC_WORDS) | frozenset(getattr(common, '_PHRASE_STOP', ())) | frozenset({
    '今天', '明天', '昨天', '时候', '感觉', '觉得', '可以', '应该', '就是', '不是', '什么', '怎么', '这样',
    '那样', '一下', '现在', '已经', '还是', '然后', '但是', '因为', '所以', '如果', '真的', '有点', '东西',
    '事情', '问题', '办法', '看看', '试试', '帮我', '我说', '你说', '这个', '那个', '一个', '这些', '那些',
    '一样', '一直', '一些', '可能', '大概', '主要', '直接', '一下', '起来', '出来', '过去', '回来', '知道',
})


def _looks_like_log_or_code(text):
    if 'Traceback (most recent call last)' in text or '```' in text:
        return True
    if _LOG_LINE_RE.search(text):
        return True
    lines = [line for line in text.splitlines() if line.strip()]
    if len(lines) >= 4 and sum(
            1 for line in lines
            if _CODEISH_LINE_RE.match(line) or (';' in line and '=' in line)) >= 2:
        return True
    if len(text) > 80:
        cjk = len(re.findall(r'[\u4e00-\u9fff]', text))
        if cjk < max(2, len(text) * 0.05) and len(re.findall(r'[{}();=<>_\\/|\[\]]', text)) >= 4:
            return True
    return False


_SUBPARENTHESIS_RE = re.compile(r'子代理|sub-?agent|\b(?:agent|assistant)\s+brief\b', re.I)
_BRIEF_ORDER_RE = re.compile(
    r'严禁|禁止|不得|必须|务必|只允许|不准|不许|不要修改|不要改动|严禁修改|必须核对|核对来源|核实来源|'
    r'输出格式|交付物|任务目标|验收要求|硬性要求|约束条件|边界条件|完成后只返回')
_FORWARDED_RE = re.compile(
    r'(?:以下|下面|这)(?:是|为)?我?(?:转发|转述|引用|粘贴|复制)的?(?:内容|消息|记录|段落|原文)?|'
    r'(?:以下|下面)(?:是|为)(?:他|她|别人|对方|同事|朋友|家人)的?(?:话|消息|原文|回复|内容)|'
    r'^\s*(?:转发|转述|引用)\s*[:：]', re.M)


def _looks_like_agent_brief(text):
    if re.match(r'^\s*(?:你是|你现在是|你作为|作为|角色\s*[:：]|身份\s*[:：]).{0,16}(?:子代理|sub-?agent)',
                text, re.I):
        return True
    if _SUBPARENTHESIS_RE.search(text) and _BRIEF_ORDER_RE.search(text):
        return True
    if re.match(r'^\s*(?:你是|你现在是|你作为|作为|角色\s*[:：]|身份\s*[:：])', text) and \
            len(_BRIEF_ORDER_RE.findall(text)) >= 2:
        return True
    return False


def _looks_forwarded(text):
    return bool(_FORWARDED_RE.search(text))


def _usable_text(row):
    """返回适合展示或抽样的自然口语原话；保留原文空格/换行，避免候选引文被压缩后核验失败。"""
    raw = row.get('msg')
    if not isinstance(raw, str) or not raw.strip():
        return ''
    if common.is_agent_dispatch(raw):
        return ''
    text = common.unwrap_user_message(raw)
    if not text:
        return ''
    compact = re.sub(r'\s+', ' ', common.strip_invisible(text)).strip()
    if not compact or not common.is_clean_utterance(compact):
        return ''
    if _looks_like_log_or_code(compact) or _looks_like_agent_brief(compact) or _looks_forwarded(compact):
        return ''
    if not 3 <= len(compact) <= 180:
        return ''
    return common.strip_invisible(text).strip()


def _hint(policy, row):
    usable = _usable_text(row)
    if usable:
        return _clip(policy, usable, 36)
    raw = row.get('msg')
    text = common.unwrap_user_message(raw) if isinstance(raw, str) else ''
    if not text:
        text = _text(raw)
    text = re.sub(r'\s+', ' ', common.strip_invisible(text)).strip()
    if not text or common.is_agent_dispatch(text) or _looks_like_agent_brief(text) or _looks_forwarded(text):
        return ''
    return _clip(policy, text, 36)


def _context_quote(policy, row):
    text = _usable_text(row)
    if not text:
        return ''
    return _clip(policy, text, 60)


def _stance(text):
    pull = bool(_PULL_DESIRE_RE.search(text) or _PULL_EN_DESIRE_RE.search(text))
    focus = bool(_PULL_FOCUS_RE.search(text) or _PULL_EN_FOCUS_RE.search(text))
    start = bool(_PULL_START_RE.search(text) or _PULL_EN_START_RE.search(text))
    weight = (2 if pull else 0) + (2 if focus else 0) + (1 if start else 0)
    return pull, focus, start, weight


def _topic_overlap(a, b):
    """两条口语是否共享一个像样的中文词块或英文词，用来判断是不是同一主题。"""
    for run in _ZH_RUN_RE.findall(a):
        for i in range(len(run) - 1):
            gram = run[i:i + 2]
            if gram[0] in _BAD_EDGE or gram[-1] in _BAD_EDGE or gram in _STOP_PHRASES:
                continue
            if gram in b:
                return True
    for word in _ASCII_WORD_RE.findall(a):
        word = word.lower()
        if len(word) >= 3 and word not in _STOP_PHRASES and word in b:
            return True
    return False


def _hits_score(text, strong_re, mild_re):
    score = 2 if strong_re.search(text) else 0
    score += min(2, len(mild_re.findall(text)))
    return score


def _life_score(text):
    life = _hits_score(text, _LIFE_STRONG_RE, _LIFE_MILD_RE)
    en_hits = len(_LIFE_EN_RE.findall(text))
    if en_hits:
        life += min(2, en_hits)
    strong = bool(_LIFE_STRONG_RE.search(text) or _LIFE_EN_RE.search(text))
    tech = len(_TECH_RE.findall(text))
    if strong:
        # 工作和生活共存的自然句子（如“和妈妈吃饭时想起代码和接口”）不因技术词被清零。
        if life >= 4:
            return life
        return max(0, life - (0 if tech <= 2 else 1))
    if tech > 1:
        return 0
    return life if life >= 4 else max(0, life - tech)


# ===== 多样抽样与上下文 =====

def _compact_similar(ca, cb):
    if ca == cb:
        return True
    if min(len(ca), len(cb)) >= 8 and (ca in cb or cb in ca):
        return True
    return False


def _select_diverse(pool, limit=MOMENT_LIMIT):
    """按月、会话、工具分散挑选，并去掉重复或高度相似的原话。"""
    ordered = sorted(pool, key=lambda c: (-c['_score'], c['date'], c['msg_id']))
    deduped, seen_ids, seen_exact = [], set(), set()
    for item in ordered:
        mid = item['msg_id']
        if mid in seen_ids:
            continue
        compact = _compact(item['text'])
        if compact in seen_exact:
            continue
        seen_ids.add(mid)
        seen_exact.add(compact)
        item['_compact'] = compact
        deduped.append(item)
    selected = []
    month_n, session_n, tool_n = collections.Counter(), collections.Counter(), collections.Counter()
    remaining = deduped
    while remaining and len(selected) < limit:
        best_index, best_key = None, None
        for i, item in enumerate(remaining):
            adjust = (item['_score']
                      - 1.8 * month_n[item['month']]
                      - 1.2 * session_n[(item['tool'], item['sid'])]
                      - 0.4 * tool_n[item['tool']])
            key = (-adjust, item['date'], item['msg_id'])
            if best_key is None or key < best_key:
                best_key, best_index = key, i
        item = remaining.pop(best_index)
        # 近似重复只在已入选的少量条目里查，避免全库两两比较。
        if any(_compact_similar(item['_compact'], s['_compact']) for s in selected):
            continue
        selected.append(item)
        month_n[item['month']] += 1
        session_n[(item['tool'], item['sid'])] += 1
        tool_n[item['tool']] += 1
    selected.sort(key=lambda c: (c['date'], c['msg_id']))
    return selected


# ===== 主入口 =====

def build_letter_pack(home, *, year=None, date_from=None, date_to=None, as_of=None):
    """只读生成年度朋友长信底料包。"""
    root = Path(home)
    data = root / 'data'
    mode, year_out, win_from, win_to, as_of_day = _normalize_window(year, date_from, date_to, as_of)
    tz = LOCAL_TZ if LOCAL_TZ is not None else common.LOCAL_TZ
    requested_range = {'mode': mode, 'year': year_out, 'from': win_from, 'to': win_to}
    # 当前年份且未显式传 --as-of 时，默认截断到本地今天，不把将来月份算成缺失月。
    cutoff_day = as_of_day
    if mode == 'year' and as_of_day is None and year_out is not None:
        today = _today_local(tz)
        cutoff_day = f'{year_out:04d}-12-31' if today.year > year_out else today.isoformat()
    effective_to = win_to
    if cutoff_day and (effective_to is None or cutoff_day < effective_to):
        effective_to = cutoff_day
    effective_range = {'mode': mode, 'year': year_out, 'from': win_from, 'to': effective_to}

    # Privacy + Sources 负责整场会话排除、去重、别名与系统派单过滤；日期筛选放在其后。
    policy = Privacy(data)
    sources = memory.Sources(root, policy)
    warnings = []
    # 会话卡只用于给缺项目名的可见原话补主题；不读取会话卡里的 AI 总结或用户摘要当原话。
    session_cards = _load_session_cards(data, policy, warnings)
    ingest_summary = _load_ingest_summary(data, policy, warnings)
    # 网页助手补充文档：独立证据等级，只拼生活线索，绝不混入原话统计、候选或逐字引文。
    web_docs, web_skipped = load_web_notes(root, policy)
    for item in web_skipped:
        warnings.append(f"网页助手补充文档 {item.get('file', '')} 未采用：{item.get('reason', '格式不符')}")

    prepared_rows = []
    for row in sources.visible:
        raw_date = row.get('date')
        # 统一口径：优先可信精确 ts 换算本地日期，缺失才退回 date 字段。
        local = common.precise_local_datetime(row, tz)
        d = common.effective_local_date(row, tz)
        if not common.valid_date(d):
            continue
        if win_from and d < win_from:
            continue
        if win_to and d > win_to:
            continue
        if cutoff_day and d > cutoff_day:
            continue
        confidence = _text(row.get('date_confidence'))
        estimated = bool(confidence) and confidence != 'exact'
        if d != raw_date:
            row = dict(row, date=d)
        prepared_rows.append((row, local, estimated))
    prepared_rows.sort(key=lambda triple: (
        common.sortable_timestamp(triple[0], tz),
        _seq_int(triple[0].get('seq')),
        triple[0].get('date') or ''))
    rows = [triple[0] for triple in prepared_rows]
    local_times = [triple[1] for triple in prepared_rows]
    estimated_flags = [triple[2] for triple in prepared_rows]
    estimated_date_count = sum(1 for flag in estimated_flags if flag)

    total_messages = len(rows)
    dates_seen = set()
    tool_messages = collections.Counter()
    tool_dates = collections.defaultdict(set)
    sessions = set()
    monthly_messages = collections.Counter()
    monthly_tools = collections.defaultdict(collections.Counter)
    first_by_date, last_by_date = {}, {}
    weekend_messages = 0
    timestamped_messages = 0
    estimated_count = 0
    late_messages = 0
    late_dates = set()
    early_messages = 0
    early_dates = collections.Counter()
    candidates = []

    for idx, row in enumerate(rows):
        d = row['date']
        if estimated_flags[idx]:
            estimated_count += 1
        dates_seen.add(d)
        first_by_date.setdefault(d, row)
        last_by_date[d] = row
        tool = _row_tool(row)
        tool_messages[tool] += 1
        tool_dates[tool].add(d)
        sid = _row_sid(row)
        if sid:
            sessions.add((tool, sid))
        month = d[:7]
        monthly_messages[month] += 1
        monthly_tools[month][tool] += 1
        weekday = dt.date.fromisoformat(d).weekday()
        if weekday >= 5:
            weekend_messages += 1

        # 小时作息只认带准确时间戳的记录。
        local = local_times[idx]
        if local is not None:
            timestamped_messages += 1
            hour = local.hour
            local_day = local.date().isoformat()
            if hour >= 23 or hour < 2:
                late_messages += 1
                late_dates.add(local_day)
            elif 2 <= hour < 6:
                early_messages += 1
                early_dates[local_day] += 1

        # 口语候选池：只做过滤与基础信息提取，脱敏与上下文留到入选后。
        text = _usable_text(row)
        if text:
            proj = _row_proj(row)
            if proj == '(none)' and sid and session_cards:
                proj = _session_card_proj(session_cards, tool, sid, policy)
            confidence = _text(row.get('date_confidence'))
            estimated = estimated_flags[idx]
            candidates.append({
                'row_idx': idx, 'msg_id': _text(row.get('msg_id')), 'date': d, 'month': month,
                'date_confidence': confidence, 'date_estimated': estimated,
                'date_label': ('约 ' + d) if estimated else d,
                'tool': tool, 'sid': sid, 'proj': proj, 'text': text, 'low': text.casefold(),
            })

    dates_sorted = sorted(dates_seen)
    cov_start = dates_sorted[0] if dates_sorted else None
    cov_end = dates_sorted[-1] if dates_sorted else None
    span_days = ((dt.date.fromisoformat(cov_end) - dt.date.fromisoformat(cov_start)).days + 1
                 if dates_sorted else 0)

    # 连续没有记录的日子（只描述空白，不推断休息或低谷）。
    gaps = []
    for left, right in zip(dates_sorted, dates_sorted[1:]):
        left_day, right_day = dt.date.fromisoformat(left), dt.date.fromisoformat(right)
        gap_days = (right_day - left_day).days - 1
        if gap_days <= 0:
            continue
        gaps.append({
            'start': (left_day + dt.timedelta(days=1)).isoformat(),
            'end': (right_day - dt.timedelta(days=1)).isoformat(),
            'days': gap_days,
            'before_date': left,
            'after_date': right,
            'before_hint': _hint(policy, last_by_date[left]),
            'after_hint': _hint(policy, first_by_date[right]),
        })
    gaps.sort(key=lambda g: (-g['days'], g['start']))
    quiet_gaps = gaps[:3]

    # 缺失月份：有明确年月范围的请求按请求窗口算（受 as_of 截断），否则按实际覆盖起止月份算。
    month_start = month_end = None
    if mode == 'year' and year_out is not None:
        month_start, month_end = f'{year_out:04d}-01', f'{year_out:04d}-12'
    elif win_from or win_to:
        month_start = win_from[:7] if win_from else None
        month_end = win_to[:7] if win_to else None
    if (month_start or month_end) and cutoff_day:
        as_of_month = cutoff_day[:7]
        if month_start and as_of_month < month_start:
            month_start = month_end = None
        elif month_end and as_of_month < month_end:
            month_end = as_of_month
    if month_start is None and month_end is None and mode == 'all' and dates_sorted:
        month_start, month_end = dates_sorted[0][:7], dates_sorted[-1][:7]
    elif month_start is None and month_end is not None and dates_sorted:
        month_start = dates_sorted[0][:7]
    elif month_end is None and month_start is not None and dates_sorted:
        month_end = dates_sorted[-1][:7]
    missing_months = []
    if month_start and month_end and month_start <= month_end:
        active_months = set(monthly_messages)
        y, m = int(month_start[:4]), int(month_start[5:7])
        ey, em = int(month_end[:4]), int(month_end[5:7])
        while (y, m) <= (ey, em):
            ym = f'{y:04d}-{m:02d}'
            if ym not in active_months:
                missing_months.append(ym)
            m += 1
            if m > 12:
                y, m = y + 1, 1

    tools_out = []
    for tool, count in sorted(tool_messages.items(), key=lambda kv: (-kv[1], kv[0])):
        tools_out.append({
            'tool': _clean(policy, tool),
            'messages': count,
            'active_days': len(tool_dates[tool]),
            'share_pct': round(100.0 * count / total_messages, 1) if total_messages else 0.0,
        })

    coverage = {
        'start': cov_start,
        'end': cov_end,
        'span_days': span_days,
        'active_days': len(dates_sorted),
        'total_messages': total_messages,
        'total_sessions': len(sessions),
        'tools': tools_out,
        'missing_months': missing_months,
        'quiet_gaps': quiet_gaps,
        'estimated_date_count': estimated_count,
    }
    if estimated_count:
        coverage['estimated_date_note'] = (
            f'有 {estimated_count} 条记录的日期来自文件修改时间或推断（已标“约 YYYY-MM-DD”），'
            '只能用于大致月份参考，不可用估算日期断言某天转折。')

    # —— 节奏 ——
    monthly_tools_out = []
    for month in sorted(monthly_messages):
        top = sorted(monthly_tools[month].items(), key=lambda kv: (-kv[1], kv[0]))[:3]
        monthly_tools_out.append({
            'month': month,
            'messages': monthly_messages[month],
            'top_tools': [{'tool': _clean(policy, tool), 'messages': n} for tool, n in top],
        })

    total_weekend_days = 0
    total_weekend_keys = set()
    if dates_sorted:
        cursor = dt.date.fromisoformat(cov_start)
        end_day = dt.date.fromisoformat(cov_end)
        while cursor <= end_day:
            if cursor.weekday() >= 5:
                total_weekend_days += 1
                saturday = cursor if cursor.weekday() == 5 else cursor - dt.timedelta(days=1)
                iso = saturday.isocalendar()
                total_weekend_keys.add((iso[0], iso[1]))
            cursor += dt.timedelta(days=1)
    active_weekend_days = 0
    active_weekend_keys = set()
    for d in dates_sorted:
        day = dt.date.fromisoformat(d)
        if day.weekday() >= 5:
            active_weekend_days += 1
            saturday = day if day.weekday() == 5 else day - dt.timedelta(days=1)
            iso = saturday.isocalendar()
            active_weekend_keys.add((iso[0], iso[1]))

    early_top = sorted(early_dates.items(), key=lambda kv: (-kv[1], kv[0]))[:3]
    rhythm = {
        'timezone': _text(tz) if tz is not None else '系统本地时区',
        'timestamped_messages': timestamped_messages,
        'total_messages': total_messages,
        'coverage_pct': round(100.0 * timestamped_messages / total_messages, 1) if total_messages else 0.0,
        'monthly_tools': monthly_tools_out,
        'weekend': {
            'active_weekend_days': active_weekend_days,
            'total_weekend_days': total_weekend_days,
            'active_weekends': len(active_weekend_keys),
            'total_weekends': len(total_weekend_keys),
            'weekend_messages': weekend_messages,
        },
        'night': {
            'late_night': {
                'hours': '23:00-01:59',
                'messages': late_messages,
                'days': len(late_dates),
            },
            'early_morning': {
                'hours': '02:00-05:59',
                'messages': early_messages,
                'days': len(early_dates),
                'top_dates': [{'date': d, 'messages': n} for d, n in early_top],
            },
        },
    }

    phrasing = _build_phrasing(coverage, rhythm)

    # —— 片段候选 ——
    contexts = _build_session_index(rows)
    moments = _build_moments(policy, candidates, rows, contexts)
    used_ids = {item['msg_id'] for items in moments.values() for item in items}
    steady_samples = _build_steady_samples(policy, candidates, rows, contexts, exclude_ids=used_ids)

    # —— 网页助手补充记述（第三方转述，独立于原话统计）——
    web_supplements = _build_web_supplements(policy, web_docs, web_skipped, effective_range=effective_range)
    coverage['web_notes_count'] = web_supplements['count']
    coverage['web_platforms'] = list(web_supplements['platforms'])
    coverage['web_life_summary'] = list(web_supplements['life_summary'])
    coverage['ingest'] = ingest_summary

    # —— 防踩雷底账 ——
    guardrails = _build_guardrails(data, policy, sources, warnings)

    return {
        'range': requested_range,
        'requested_range': requested_range,
        'effective_range': effective_range,
        'as_of': as_of_day,
        'coverage': coverage,
        'rhythm': rhythm,
        'phrasing': phrasing,
        'moments': moments,
        'steady_samples': steady_samples,
        'web_supplements': web_supplements,
        'ingest': ingest_summary,
        'guardrails': guardrails,
    }


# ===== 体感化表达参考 =====

_CN_NUM = '零一二三四五六七八九十'


def _cn_number(n):
    if n == 2:
        return '两'  # 说话时“两个周末 / 两天 / 两个月”更顺口
    if 0 <= n <= 10:
        return _CN_NUM[n]
    if n < 20:
        return '十' + _CN_NUM[n - 10]
    return str(n)


def _ratio_phrase(num, den, unit, tail):
    """把精确分子分母换成好读的说法；调用方负责样本门槛。"""
    if den <= 0 or num <= 0:
        return ''
    if num >= den:
        if unit == '个周末':
            return f'每个周末都能{tail}'
        if unit == '天':
            return f'这段时间里每天都能{tail}'
        return f'这几个月里每个月都能{tail}'
    divisor = math.gcd(num, den)
    small_num, small_den = num // divisor, den // divisor
    if small_den <= 10:
        a, b = _cn_number(small_num), _cn_number(small_den)
        if unit == '个周末':
            return f'差不多每{b}个周末，就有{a}个能{tail}'
        if unit == '天':
            return f'差不多每{b}天里，就有{a}天能{tail}'
        return f'差不多每{b}个月里，就有{a}个月能{tail}'
    pct = max(1, round(100.0 * num / den))
    if unit == '个周末':
        return f'差不多 {pct}% 的周末能{tail}'
    if unit == '天':
        return f'差不多 {pct}% 的日子能{tail}'
    return f'差不多 {pct}% 的月份能{tail}'


def _build_phrasing(coverage, rhythm):
    suggestions = []
    days = coverage.get('span_days') or 0
    active_days = coverage.get('active_days') or 0
    total_messages = coverage.get('total_messages') or 0
    # 样本太薄就不换算比例，避免给人“个位数审计”的错觉。
    if days >= 7 and total_messages >= 15 and active_days >= 3:
        weekend = rhythm['weekend']
        if weekend['total_weekends'] >= 4 and weekend['active_weekends'] > 0:
            text = _ratio_phrase(weekend['active_weekends'], weekend['total_weekends'], '个周末', '翻到你的消息')
            if text:
                suggestions.append({
                    'key': 'weekend',
                    'text': text,
                    'numerator': weekend['active_weekends'],
                    'denominator': weekend['total_weekends'],
                    'basis': f"有消息的周末 / 这段时间的周末总数（{weekend['active_weekends']} / {weekend['total_weekends']}）",
                })
        if days >= 14 and active_days > 0:
            text = _ratio_phrase(active_days, days, '天', '看到你的消息')
            if text:
                suggestions.append({
                    'key': 'active_days',
                    'text': text,
                    'numerator': active_days,
                    'denominator': days,
                    'basis': f'有消息的天数 / 自然跨越天数（{active_days} / {days}）',
                })
        active_months = len(rhythm.get('monthly_tools') or [])
        total_months = active_months + len(coverage.get('missing_months') or [])
        if total_months >= 4 and active_months > 0:
            text = _ratio_phrase(active_months, total_months, '个月', '翻到你的消息')
            if text:
                suggestions.append({
                    'key': 'months',
                    'text': text,
                    'numerator': active_months,
                    'denominator': total_months,
                    'basis': f'有消息的月份 / 统计窗口里的月份（{active_months} / {total_months}）',
                })
        late = rhythm['night']['late_night']
        if late['days'] > 0:
            if late['days'] <= 3:
                text = '熬到后半夜的日子掰着指头数得过来'
            elif days >= 14:
                text = _ratio_phrase(late['days'], days, '天', '聊到后半夜')
            else:
                text = ''
            if text:
                suggestions.append({
                    'key': 'late_night',
                    'text': text,
                    'numerator': late['days'],
                    'denominator': days,
                    'basis': f'深夜 23:00–01:59 有消息的天数 / 自然跨越天数（{late["days"]} / {days}）',
                })
        early = rhythm['night']['early_morning']
        if early['days'] > 0:
            if early['days'] <= 3:
                text = '凌晨还在聊的日子掰着指头数得过来'
            elif days >= 14:
                text = _ratio_phrase(early['days'], days, '天', '聊到凌晨')
            else:
                text = ''
            if text:
                suggestions.append({
                    'key': 'early_morning',
                    'text': text,
                    'numerator': early['days'],
                    'denominator': days,
                    'basis': f'凌晨 02:00–05:59 有消息的天数 / 自然跨越天数（{early["days"]} / {days}）',
                })
        if active_days >= 3 and total_messages > 0:
            average = round(total_messages / active_days, 1)
            suggestions.append({
                'key': 'per_active_day',
                'text': f'有消息的日子里，平均一天聊 {average} 条',
                'numerator': total_messages,
                'denominator': active_days,
                'basis': f'可见消息条数 / 有消息的天数（{total_messages} / {active_days}）',
            })
    return {
        'suggestions': suggestions,
        'disclaimer': [
            '这些说法只是可选的参考，写进信里之前先对照事实和原话。',
            '消息条数只代表你发出去的话有多少条，不能当成工作时长、产出或努力程度。',
            '样本太少的地方不换算比例，直接写看到的具体日子和片段就好。',
        ],
    }


# ===== 片段候选 =====

def _build_session_index(rows):
    """为入选候选补上下文用：同一 (工具, 会话) 内的原话位置。"""
    session_rows = collections.defaultdict(list)
    row_pos = [None] * len(rows)
    for idx, row in enumerate(rows):
        sid = _row_sid(row)
        if not sid:
            continue
        key = (_row_tool(row), sid)
        row_pos[idx] = (key, len(session_rows[key]))
        session_rows[key].append(idx)
    return {'sessions': session_rows, 'row_pos': row_pos}


def _context_for(row_idx, rows, index, policy):
    info = index['row_pos'][row_idx]
    if not info:
        return []
    key, _ = info
    members = index['sessions'].get(key) or []
    if not members:
        return []
    try:
        at = bisect.bisect_left(members, row_idx)
    except TypeError:
        return []
    before, after = [], []
    for pos in range(at - 1, -1, -1):
        if len(before) >= 2:
            break
        quote = _context_quote(policy, rows[members[pos]])
        if not quote:
            continue
        row = rows[members[pos]]
        confidence = _text(row.get('date_confidence'))
        day = common.effective_local_date(row) or _text(row.get('date'))
        before.append({
            'side': 'before',
            'msg_id': _clean(policy, row.get('msg_id')),
            'date': day,
            'date_confidence': confidence,
            'date_label': ('约 ' + day) if confidence and confidence != 'exact' and day else day,
            'quote': quote,
        })
    before.reverse()
    for pos in range(at + 1, len(members)):
        if len(after) >= 2:
            break
        quote = _context_quote(policy, rows[members[pos]])
        if not quote:
            continue
        row = rows[members[pos]]
        confidence = _text(row.get('date_confidence'))
        day = common.effective_local_date(row) or _text(row.get('date'))
        after.append({
            'side': 'after',
            'msg_id': _clean(policy, row.get('msg_id')),
            'date': day,
            'date_confidence': confidence,
            'date_label': ('约 ' + day) if confidence and confidence != 'exact' and day else day,
            'quote': quote,
        })
    return before + after


def _mine_recurring(candidates):
    """跨月重复短语 + 同主题前后说法，生成 recurring_pulls 候选池。"""
    stats = {}
    for pos, cand in enumerate(candidates):
        month = cand['month']
        date = cand['date']
        seen = set()
        for clause in _SPLIT_RE.split(cand['low'][:90]):
            if not clause:
                continue
            for run in _ZH_RUN_RE.findall(clause):
                length = len(run)
                if 2 <= length <= 8 and run[0] not in _BAD_EDGE and run[-1] not in _BAD_EDGE \
                        and run not in _STOP_PHRASES:
                    seen.add(run)
                # 长句里的四字片段噪声大，只给短句生成四字词块。
                lengths = (2, 3, 4) if length <= 10 else (2, 3)
                for n in lengths:
                    if length < n:
                        continue
                    for i in range(length - n + 1):
                        gram = run[i:i + n]
                        if gram[0] in _BAD_EDGE or gram[-1] in _BAD_EDGE or gram in _STOP_PHRASES:
                            continue
                        seen.add(gram)
            for word in _ASCII_WORD_RE.findall(clause):
                word = word.lower()
                if len(word) >= 3 and word not in _STOP_PHRASES:
                    seen.add(word)
        for phrase in seen:
            entry = stats.get(phrase)
            if entry is None:
                stats[phrase] = [1, month, month, pos, pos, date, date]
            else:
                entry[0] += 1
                if month < entry[1]:
                    entry[1], entry[3] = month, pos
                    entry[5] = date
                if month > entry[2]:
                    entry[2], entry[4] = month, pos
                    entry[6] = date

    frequent_cap = max(50, len(candidates) // 4)  # 超过四分之一消息都出现的多半是模板套话，不当主题词
    recurring = []
    for phrase, entry in stats.items():
        count, first_month, last_month = entry[0], entry[1], entry[2]
        if count < 2 or first_month == last_month or count > frequent_cap:
            continue
        month_gap = (int(last_month[:4]) * 12 + int(last_month[5:7])) - (
            int(first_month[:4]) * 12 + int(first_month[5:7]))
        length_bonus = 1.3 if 3 <= len(phrase) <= 6 else 1.0
        score = count * (1 + 0.5 * month_gap) * length_bonus
        recurring.append((score, phrase, count, month_gap))
    recurring.sort(key=lambda x: (-x[0], -len(x[1]), x[1]))
    top_phrases = [item[1] for item in recurring[:24]]

    pool = {}

    def add_candidate(cand, score, clue='', related=None, counterexample=None, overwrite=True):
        existing = pool.get(cand['msg_id'])
        if existing is not None:
            if not overwrite or existing['_score'] >= score:
                if counterexample is not None and existing.get('counterexample') is None:
                    existing['counterexample'] = counterexample
                return
        item = dict(cand)
        item['_score'] = score
        item['clue'] = clue
        item['related'] = related or []
        item['counterexample'] = counterexample
        pool[cand['msg_id']] = item

    def ref_of(cand):
        return cand

    # A. 跨月反复出现的短语（candidates 已按时间顺序排列，无需再排序）。
    for phrase in top_phrases:
        hits = [c for c in candidates if phrase in c['low']]
        if len(hits) < 2:
            continue
        months_seen = sorted({c['month'] for c in hits})
        if len(months_seen) < 2:
            continue
        best = max(hits, key=lambda c: (c['stance_w'], c['date'], c['msg_id']))
        # 选一个不同月份的另一次出现，保证候选能体现“跨月”。
        other = next((c for c in hits if c['month'] != best['month']), None)
        picks = [best] + ([other] if other is not None else [])
        for cand in picks:
            related = []
            chosen_months = {cand['month']}
            for h in hits:
                if h['msg_id'] == cand['msg_id'] or h['date'] == cand['date']:
                    continue
                if len(related) >= 3:
                    break
                if h['month'] not in chosen_months or len(hits) <= 3:
                    related.append(ref_of(h))
                    chosen_months.add(h['month'])
            counter = None
            for h in hits:
                if h['msg_id'] == cand['msg_id'] or h['month'] == cand['month']:
                    continue
                if (cand['pull'] and h['focus']) or (cand['focus'] and h['pull']):
                    counter = ref_of(h)
                    break
            score = 1.5 + cand['stance_w'] + 0.2 * min(len(hits), 5) + 0.3 * max(0, len(months_seen) - 1)
            clue = f'「{phrase}」在 {len(months_seen)} 个月里反复出现（共 {len(hits)} 条）'
            add_candidate(cand, score, clue=clue, related=related, counterexample=counter)

    # B. 同一主题（项目名）跨月出现且带态度线索 / 前后变化。
    proj_groups = collections.defaultdict(list)
    for cand in candidates:
        if cand['proj'] and cand['proj'] != '(none)':
            proj_groups[cand['proj']].append(cand)
    for proj, items in proj_groups.items():
        months = {c['month'] for c in items}
        if len(months) < 2 or len(items) < 3:
            continue
        flagged = [c for c in items if c['stance_w'] > 0]
        if not flagged:
            continue
        flagged.sort(key=lambda c: (-c['stance_w'], c['date'], c['msg_id']))
        picked, picked_months = [], set()
        for cand in flagged:
            if cand['month'] in picked_months and len(picked) >= 1:
                continue
            picked.append(cand)
            picked_months.add(cand['month'])
            if len(picked) >= 3:
                break
        for cand in picked:
            others = sorted((x for x in items if x['msg_id'] != cand['msg_id'] and x['date'] != cand['date']),
                            key=lambda x: (x['date'], x['msg_id']))
            # 只和真正聊到同一话题（有共同词块）的跨月记录配对，避免同一个项目里张冠李戴。
            paired = [x for x in others if x['month'] != cand['month']
                      and _topic_overlap(cand['low'], x['low'])]
            if not paired:
                continue
            related = [ref_of(paired[0])]
            if paired[-1]['msg_id'] != paired[0]['msg_id']:
                related.append(ref_of(paired[-1]))
            counter = None
            for other in paired:
                if (cand['pull'] and other['focus']) or (cand['focus'] and other['pull']):
                    counter = ref_of(other)
                    break
            score = 1.4 + cand['stance_w'] + 0.3 * (len(months) - 1)
            clue = f'同一主题在 {len(months)} 个月里都有记录'
            add_candidate(cand, score, clue=clue, related=related, counterexample=counter,
                          overwrite=False)
    return list(pool.values())


def _export_candidate(policy, item, rows, index, *, include_recurring=False):
    quote = policy.clean(item['text'])
    out = {
        'msg_id': _clean(policy, item['msg_id']),
        'date': item['date'],
        'date_label': item.get('date_label') or item['date'],
        'date_confidence': item.get('date_confidence') or '',
        'date_estimated': bool(item.get('date_estimated')),
        'tool': _clean(policy, item['tool']),
        'sid': _clean(policy, item['sid']),
        'proj': _clean(policy, item['proj']),
        'quote': quote,
        # 保留未经空格压缩的原始引文（已做隐私脱敏），可直接复制回原话核验。
        'quote_raw': quote,
        'context': _context_for(item['row_idx'], rows, index, policy),
    }
    if include_recurring:
        def ref_dict(cand):
            return {
                'msg_id': _clean(policy, cand['msg_id']),
                'date': cand['date'],
                'quote': _clip(policy, cand['text'], 80),
            }
        out['clue'] = _clean(policy, item.get('clue', ''))
        out['related'] = [ref_dict(c) for c in (item.get('related') or [])]
        out['counterexample'] = ref_dict(item['counterexample']) if item.get('counterexample') else None
    return out


def _build_moments(policy, candidates, rows, index):
    pools = {name: [] for name in MOMENTS_GROUPS}

    # 先给每条候选打上通用语言特征分与拉扯线索。
    for cand in candidates:
        text = cand['text']
        pull, focus, start, stance_w = _stance(text)
        cand['pull'], cand['focus'], cand['start'], cand['stance_w'] = pull, focus, start, stance_w

        contrast = _hits_score(text, _CONTRAST_STRONG_RE, _CONTRAST_MILD_RE)
        if _CONTRAST_EN_RE.search(text):
            contrast += 2
        if contrast >= 2:
            item = dict(cand, _score=float(contrast))
            pools['contrast_and_rigor'].append(item)

        honesty = _hits_score(text, _HONESTY_STRONG_RE, _HONESTY_MILD_RE)
        if _HONESTY_EN_RE.search(text):
            honesty += 2
        if honesty >= 2:
            item = dict(cand, _score=float(honesty))
            pools['honesty_and_joy'].append(item)

        life = _life_score(text)
        if life >= 2:
            item = dict(cand, _score=float(life))
            pools['life_glimpses'].append(item)

    pools['recurring_pulls'] = _mine_recurring(candidates)

    result = {}
    for group in MOMENTS_GROUPS:
        selected = _select_diverse(pools.get(group) or [])
        result[group] = [
            _export_candidate(policy, item, rows, index, include_recurring=(group == 'recurring_pulls'))
            for item in selected
        ]
    return result


def _build_steady_samples(policy, candidates, rows, index, *, exclude_ids=(), limit=12):
    """跨月自然抽样：按活跃月份和来源分散抽干净、可核对的真实自然句，不依赖情绪词。"""
    def pool_for(exclude):
        pool = []
        for cand in candidates:
            if cand['msg_id'] in exclude:
                continue
            text = cand['text']
            if not text or len(text) < 3:
                continue
            score = 1.0 + min(len(text), 80) / 80.0
            if re.search(r'[，。！？,.!?;；]', text):
                score += 0.3
            if len(text) >= 12:
                score += 0.2
            pool.append(dict(cand, _score=score))
        return pool

    pool = pool_for(set(exclude_ids))
    if not pool and exclude_ids:
        pool = pool_for(set())
    selected = _select_diverse(pool, limit=limit) if pool else []
    # 抽样也优先全月分布；再保证结果可核对且不重复。
    return [_export_candidate(policy, item, rows, index) for item in selected]


def _load_ingest_summary(data, policy, warnings):
    """只读汇总 ingest_health.json：发现文件数、成功条数、跳过文件与原因、各来源日期范围。"""
    path = Path(data) / 'ingest_health.json'
    if not path.is_file():
        return None
    try:
        report = json.loads(path.read_text(encoding='utf-8-sig'))
    except (OSError, ValueError, RecursionError):
        warnings.append('ingest_health.json 格式不对，已跳过。')
        return None
    if not isinstance(report, dict):
        return None
    result = {}
    for side in ('user', 'ai'):
        checks = report.get(side) if isinstance(report.get(side), dict) else {}
        sources, reasons = [], {}
        files_total = rows_total = skipped_total = 0
        for agent, check in checks.items():
            if not isinstance(check, dict):
                continue
            skip_reasons = {}
            raw_reasons = check.get('skip_reasons')
            if isinstance(raw_reasons, dict):
                for reason, count in raw_reasons.items():
                    if isinstance(reason, str) and isinstance(count, int):
                        skip_reasons[reason] = count
            files_found = check.get('files_found')
            if not isinstance(files_found, int):
                files_found = check.get('files_scanned') if isinstance(check.get('files_scanned'), int) else 0
            rows_read = check.get('rows') if isinstance(check.get('rows'), int) else 0
            skipped = check.get('skipped_files') if isinstance(check.get('skipped_files'), int) else sum(skip_reasons.values())
            files_total += files_found
            rows_total += rows_read
            skipped_total += skipped
            for reason, count in skip_reasons.items():
                reasons[reason] = reasons.get(reason, 0) + count
            sources.append({
                'agent': _clean(policy, str(agent)),
                'files_found': files_found,
                'rows': rows_read,
                'skipped_files': skipped,
                'skip_reasons': {_clean(policy, key): val for key, val in skip_reasons.items()},
                'first_date': _text(check.get('first_date')),
                'last_date': _text(check.get('last_date')),
                'status': _text(check.get('status')),
            })
        result[side] = {
            'files_found': files_total,
            'rows_read': rows_total,
            'skipped_files': skipped_total,
            'skip_reasons': {_clean(policy, key): val for key, val in reasons.items()},
            'sources': sources,
        }
    return result


# ===== 网页助手结构化补充文档（通道 B：第三方转述，绝不冒充原话）=====

WEB_EVIDENCE_LEVEL = '网页助手补充记述（供拼齐生活那一面，引用时须注明来源平台，不可用「」当直采原话）'
_WEB_MARKER_RE = re.compile(
    r'^[ \t]*wordmirror_web_note[ \t]*[:：][ \t]*["\']?1["\']?[ \t]*$', re.M | re.I)
_WEB_FIELD_RE = {
    # 单行严格匹配：空 platform: 不会把下一行 period: 吃进来。
    'platform': re.compile(r'^[ \t]*platform[ \t]*[:：][ \t]*([^\r\n]+?)[ \t]*$', re.M | re.I),
    'period': re.compile(r'^[ \t]*period[ \t]*[:：][ \t]*([^\r\n]+?)[ \t]*$', re.M | re.I),
    'title': re.compile(r'^[ \t]*title[ \t]*[:：][ \t]*([^\r\n]+?)[ \t]*$', re.M | re.I),
}


def _web_section_kind(heading):
    h = heading.casefold()
    if any(key in h for key in ('覆盖', '说明', 'coverage', 'note')):
        return 'coverage'
    if any(key in h for key in ('生活', 'life')):
        return 'life_themes'
    if any(key in h for key in ('工作', 'work')):
        return 'work_themes'
    if any(key in h for key in ('事件', '日期', 'event')):
        return 'events'
    if any(key in h for key in ('短句', '原话', '印象', '说过', 'quote')):
        return 'quotes'
    if any(key in h for key in ('纠结', '反复', '犹豫', '拉扯', 'recurring', 'dilemma')):
        return 'recurring'
    return ''


def _web_items(lines):
    items = []
    for line in lines:
        s = line.strip()
        if not s:
            continue
        s = re.sub(r'^(?:[-*•]|\d+[.、)])\s*', '', s).strip()
        if s:
            items.append(s)
    return items


def _parse_web_note_markdown(text):
    if not _WEB_MARKER_RE.search(text):
        raise ValueError('缺少 wordmirror_web_note: 1 标头')
    doc = {'platform': '', 'period': '', 'title': '', 'coverage': '',
           'life_themes': [], 'work_themes': [], 'events': [], 'quotes': [], 'recurring': []}
    for key, pattern in _WEB_FIELD_RE.items():
        match = pattern.search(text)
        if match:
            doc[key] = match.group(1).strip().strip('"\'')
    sections = collections.defaultdict(list)
    current = None
    for line in text.splitlines():
        heading = re.match(r'^\s*#{1,6}\s*(.+?)\s*$', line)
        if heading:
            current = _web_section_kind(heading.group(1))
            continue
        if current:
            sections[current].append(line)
    doc['coverage'] = ' '.join(_web_items(sections.get('coverage', [])))
    doc['life_themes'] = _web_items(sections.get('life_themes', []))
    doc['work_themes'] = _web_items(sections.get('work_themes', []))
    doc['quotes'] = _web_items(sections.get('quotes', []))
    doc['recurring'] = _web_items(sections.get('recurring', []))
    events = []
    for item in _web_items(sections.get('events', [])):
        date_match = re.search(r'(\d{4}-\d{2}-\d{2})', item)
        day = date_match.group(1) if date_match else ''
        body = item
        if day:
            body = re.sub(r'^\s*' + re.escape(day) + r'\s*[：:、，,\-—]?\s*', '', item)
        if day and not common.valid_date(day):
            day = ''
        events.append({'date': day, 'text': body.strip() or item})
    doc['events'] = events
    return doc


def _web_string_list(value):
    if isinstance(value, str):
        return [value.strip()] if value.strip() else []
    if isinstance(value, list):
        out = []
        for item in value:
            if isinstance(item, str) and item.strip():
                out.append(item.strip())
            elif isinstance(item, dict):
                text = item.get('text') or item.get('summary') or item.get('title') or item.get('quote')
                if isinstance(text, str) and text.strip():
                    out.append(text.strip())
        return out
    return []


def _parse_web_note_json(value):
    if not isinstance(value, dict):
        raise ValueError('JSON 补充文档必须是对象')
    marker = value.get('wordmirror_web_note')
    if str(marker) != '1':
        raise ValueError('缺少 wordmirror_web_note: 1 标头')
    def first_line(key):
        raw = _text(value.get(key)).strip()
        return raw.splitlines()[0].strip() if raw else ''

    doc = {'platform': first_line('platform'),
           'period': first_line('period'),
           'title': first_line('title'),
           'coverage': '', 'life_themes': [], 'work_themes': [],
           'events': [], 'quotes': [], 'recurring': []}
    coverage = value.get('coverage')
    if isinstance(coverage, str):
        doc['coverage'] = coverage.strip()
    elif isinstance(coverage, (dict, list)):
        doc['coverage'] = json.dumps(coverage, ensure_ascii=False)[:800]

    def first_list(*keys):
        for key in keys:
            if key in value:
                return _web_string_list(value.get(key))
        return []

    doc['life_themes'] = first_list('life_themes', 'life_focus', 'life', '生活关注', '生活')
    doc['work_themes'] = first_list('work_themes', 'work_focus', 'work', '工作关注', '工作')
    doc['quotes'] = first_list('quotes', 'user_quotes', 'short_quotes', '短句印象', '原话印象')
    doc['recurring'] = first_list('recurring', 'dilemmas', 'recurring_issues', 'struggles', '反复纠结')
    raw_events = None
    for key in ('events', 'dated_events', '具体事件'):
        if key in value:
            raw_events = value.get(key)
            break
    events = []
    if isinstance(raw_events, list):
        for item in raw_events:
            if isinstance(item, str):
                date_match = re.search(r'(\d{4}-\d{2}-\d{2})', item)
                day = date_match.group(1) if date_match else ''
                body = re.sub(r'^\s*' + re.escape(day) + r'\s*[：:、，,\-—]?\s*', '', item) if day else item
                events.append({'date': day if common.valid_date(day) else '', 'text': body.strip() or item})
            elif isinstance(item, dict):
                day = _text(item.get('date') or item.get('day')).strip()
                body = _text(item.get('text') or item.get('summary') or item.get('event') or item.get('title')).strip()
                if body:
                    events.append({'date': day if common.valid_date(day) else '', 'text': body})
    doc['events'] = events
    return doc


def _web_note_paths(folder):
    root = Path(folder)
    if not root.exists() or root.is_symlink() or not root.is_dir():
        return []
    paths = []
    try:
        resolved_root = root.resolve()
        for path in sorted(root.rglob('*')):
            if path.is_symlink() or not path.is_file():
                continue
            if path.suffix.lower() not in ('.md', '.json', '.txt'):
                continue
            try:
                if not path.resolve().is_relative_to(resolved_root):
                    continue
            except (OSError, ValueError):
                continue
            paths.append(path)
    except OSError:
        return []
    return paths


def _web_data_root(home):
    """网页补充文档只读当前确定的数据根；WORD_MIRROR_HOME 独立目录时不越界。"""
    env = os.environ.get('WORD_MIRROR_HOME')
    return Path(env) if env else Path(home)


def _web_notes_excluded(policy, path=None, folder=None):
    """检查来源排除清单：整类或单个文件被排除时不读正文。"""
    if policy is None:
        return False
    if not policy.allowed({'agent': 'web-notes'}):
        return True
    probes = []
    if folder is not None:
        probe = Path(folder) / '__probe__'
        probes.extend([str(probe), 'imports/web-notes/__probe__'])
    if path is not None:
        relative = 'imports/web-notes/' + Path(path).name
        probes.extend([str(path), relative])
    for candidate in probes:
        if not policy.allowed({'agent': 'web-notes', 'source_file': candidate, 'path': candidate}):
            return True
    return False


def load_web_notes(home, policy=None):
    """读取 <数据根>/imports/web-notes/ 下的结构化补充文档；返回 (docs, skipped)。"""
    root = _web_data_root(home)
    if policy is None:
        policy = Privacy(root / 'data')
    folder = root / 'imports' / 'web-notes'
    # 整类来源/目录被排除时完全不读、不输出。
    if _web_notes_excluded(policy, folder=folder):
        return [], []
    docs, skipped = [], []
    for path in _web_note_paths(folder):
        if _web_notes_excluded(policy, path=path):
            skipped.append({'file': path.name, 'reason': '来源已排除'})
            continue
        try:
            if path.stat().st_size > 2 * 1024 * 1024:
                raise ValueError('文档超过 2 MB 上限')
            text = path.read_text(encoding='utf-8-sig')
            if path.suffix.lower() == '.json':
                try:
                    value = json.loads(text)
                except (ValueError, RecursionError):
                    raise ValueError('JSON 格式损坏') from None
                doc = _parse_web_note_json(value)
            else:
                doc = _parse_web_note_markdown(text)
            doc['file'] = path.name
            docs.append(doc)
        except OSError:
            skipped.append({'file': path.name, 'reason': '文件无法读取'})
        except UnicodeError:
            skipped.append({'file': path.name, 'reason': '编码无法识别'})
        except (ValueError, RecursionError) as exc:
            skipped.append({'file': path.name, 'reason': str(exc)[:80] or '无法读取'})
    return docs, skipped


def _build_web_supplements(policy, docs, skipped, effective_range=None):
    documents, platforms, life_summary, undated_events = [], [], [], []
    rng_from = (effective_range or {}).get('from') if isinstance(effective_range, dict) else None
    rng_to = (effective_range or {}).get('to') if isinstance(effective_range, dict) else None

    def add_unique(target, value):
        if value and value not in target:
            target.append(value)

    for doc in docs:
        platform = _clip(policy, doc.get('platform') or '未注明平台', 40)
        add_unique(platforms, platform)
        life_themes = [_clip(policy, item, 80) for item in (doc.get('life_themes') or []) if _text(item).strip()]
        work_themes = [_clip(policy, item, 80) for item in (doc.get('work_themes') or []) if _text(item).strip()]
        events = []
        for raw_event in doc.get('events') or []:
            if not isinstance(raw_event, dict) or not _text(raw_event.get('text')).strip():
                continue
            day = _clean(policy, _text(raw_event.get('date'))).strip()
            body = _clip(policy, raw_event.get('text'), 160)
            if common.valid_date(day):
                if rng_from and day < rng_from:
                    continue
                if rng_to and day > rng_to:
                    continue
                events.append({'date': day, 'text': body, 'date_confidence': 'exact', 'date_label': day})
            else:
                item = {'date': '', 'text': body, 'date_confidence': 'unknown',
                        'date_label': '日期未注明（无法确定年份）'}
                events.append(item)
                undated_events.append({
                    'file': _clean(policy, _text(doc.get('file'))),
                    'platform': platform,
                    'text': body,
                    'date_label': item['date_label'],
                })
        quotes = [_clip(policy, q, 160) for q in (doc.get('quotes') or []) if _text(q).strip()]
        recurring = [_clip(policy, q, 120) for q in (doc.get('recurring') or []) if _text(q).strip()]
        for item in life_themes:
            add_unique(life_summary, item)
        for event in events:
            if event.get('date') and _life_score(event['text']) >= 2:
                add_unique(life_summary, event['text'])
        documents.append({
            'file': _clean(policy, _text(doc.get('file'))),
            'title': _clip(policy, doc.get('title') or '', 60),
            'platform': platform,
            'period': _clip(policy, doc.get('period') or '', 60),
            'coverage': _clip(policy, doc.get('coverage') or '', 240),
            'life_themes': life_themes,
            'work_themes': work_themes,
            'events': events,
            'quotes': quotes,
            'recurring': recurring,
            'evidence_level': WEB_EVIDENCE_LEVEL,
        })
    skipped_out = []
    for item in skipped:
        if isinstance(item, dict):
            skipped_out.append({
                'file': _clean(policy, _text(item.get('file'))),
                'reason': _clip(policy, item.get('reason') or '格式不符', 120),
            })
    return {
        'evidence_level': WEB_EVIDENCE_LEVEL,
        'evidence_note': '网页助手补充记述由第三方 AI 转述生成，不是逐字用户原话，也没有经过原话逐字核验；'
                         '只能用来拼齐生活那一面，引用时须注明来源平台，不可用「」当直采原话，绝不写入 user_messages.jsonl。',
        'count': len(documents),
        'platforms': platforms,
        'life_summary': life_summary,
        'documents': documents,
        'undated_events': undated_events,
        'undated_count': len(undated_events),
        'skipped': skipped_out,
    }


# ===== 防踩雷底账 =====

def _read_jsonl_tolerant(path, warnings):
    rows, bad = common.read_jsonl(path)
    if bad:
        warnings.append(f'{Path(path).name} 有 {bad} 条记录格式不对，已跳过。')
    return [row for row in rows if isinstance(row, dict)]


def _load_session_cards(data, policy, warnings):
    """读取 sessions.jsonl 只建 (工具, sid 前缀) 的唯一索引；前缀碰撞的会话放弃关联。"""
    path = data / 'sessions.jsonl'
    if not path.is_file():
        return {}
    grouped = collections.defaultdict(list)
    for row in _read_jsonl_tolerant(path, warnings):
        if not policy.allowed(row):
            continue
        prefix = _text(row.get('sid'))
        if not prefix:
            continue
        key = (norm_agent(_text(row.get('agent'))), prefix)
        grouped[key].append(row)
    return {key: rows[0] for key, rows in grouped.items() if len(rows) == 1}


def _session_card_proj(session_cards, tool, sid, policy):
    # build_session_cards.py 把 sid 截成 16 位，只能按 (工具, sid[:16]) 唯一匹配。
    card = session_cards.get((tool, sid[:16]))
    if not card or not policy.allowed(card):
        return '(none)'
    proj = common.topic({'proj': _text(card.get('proj'))})
    return proj if proj and proj != '(none)' else '(none)'


class _Visibility:
    """隐私受限时，只放行能证明来自可见原话的账本条目。"""

    def __init__(self, policy, sources):
        self.policy = policy
        self.sources = sources
        self.restricted = policy.restricted
        self.visible_tools = {_row_tool(row) for row in sources.visible}
        self.texts = set()
        self.by_date = collections.defaultdict(list)
        if self.restricted:
            for row in sources.visible:
                raw = row.get('msg')
                if not isinstance(raw, str):
                    continue
                compact = _compact(raw)
                if compact:
                    self.texts.add(compact)
                    self.by_date[_text(row.get('date'))].append(compact)
                unwrapped = common.unwrap_user_message(raw)
                if unwrapped and unwrapped != raw:
                    compact2 = _compact(unwrapped)
                    if compact2:
                        self.texts.add(compact2)
                        self.by_date[_text(row.get('date'))].append(compact2)

    def proven(self, row, *, allow_ref_text=True):
        if not self.policy.allowed(row):
            return False
        if not self.restricted:
            return True
        evidence = row.get('evidence')
        evidence_list = evidence if isinstance(evidence, list) else ([evidence] if evidence is not None else [])
        for item in evidence_list:
            if isinstance(item, dict) and not self.policy.allowed(item):
                return False
        try:
            refs = [mid for _, mid in memory.iter_references(row)]
        except ValueError:
            return False
        if any(self.sources.error(mid) for mid in refs):
            return False
        if refs:
            return True
        proved = False
        for item in evidence_list:
            if isinstance(item, dict):
                text = item.get('msg') or item.get('quote') or item.get('text')
                if not isinstance(text, str) or _compact(text) not in self.texts:
                    return False
                proved = True
            elif isinstance(item, str):
                if _compact(item) not in self.texts:
                    return False
                proved = True
            else:
                return False
        if proved:
            return True
        if allow_ref_text:
            ref = row.get('ref')
            if isinstance(ref, str) and ref.strip():
                key = ref.strip()
                if not self.sources.error(key):
                    return True
                target = _compact(ref)
                day = _text(row.get('date'))
                if any(target in message for message in self.by_date.get(day, ())):
                    return True
        return False

    def msg_visible(self, mid):
        if not self.restricted:
            return True
        if not isinstance(mid, str) or not mid:
            return False
        return not self.sources.error(mid)


def _proj_label(policy, value):
    text = common.topic({'proj': _text(value)})
    return _clean(policy, '' if text == '(none)' else text)


def _build_guardrails(data, policy, sources, warnings):
    vis = _Visibility(policy, sources)

    # 1) 写回：有效事实与决定 / 被替换旧事实
    wb_rows = _read_jsonl_tolerant(data / 'user_writebacks.jsonl', warnings)
    wb_records = [r for r in wb_rows if isinstance(r.get('id', ''), str)]
    active_wb, replaced_ids = common.active_writebacks(wb_records)
    superseded_by = collections.defaultdict(list)
    for row in wb_records:
        sup = row.get('supersedes')
        for value in sup if isinstance(sup, list) else [sup]:
            if isinstance(value, str) and value:
                superseded_by[value].append(_text(row.get('id')))

    def wb_out(row):
        out = {
            'id': _clean(policy, row.get('id')),
            'date': _clean(policy, row.get('date')),
            'topic': _clean(policy, row.get('topic')),
            'kind': _clean(policy, row.get('kind')),
            'msg': _clean(policy, row.get('msg')),
            'reason': _clean(policy, row.get('reason')),
            'revisit_when': _clean(policy, row.get('revisit_when') or row.get('revisit')),
            'status': _clean(policy, row.get('status')),
            'source': _clean(policy, row.get('source')),
            'reply': _clean(policy, row.get('reply')),
        }
        sup = row.get('supersedes')
        if sup:
            values = sup if isinstance(sup, list) else [sup]
            out['supersedes'] = [_clean(policy, v) for v in values if isinstance(v, str)]
        return out

    active_out = [wb_out(r) for r in active_wb if vis.proven(r)]
    superseded_out = []
    for row in wb_records:
        mid = row.get('id')
        if mid not in replaced_ids or not vis.proven(row):
            continue
        item = wb_out(row)
        item['superseded_by'] = [_clean(policy, x) for x in superseded_by.get(mid, [])]
        superseded_out.append(item)

    # 2) 承诺：未完成 / 已收线 / 已划掉
    promise_rows = _read_jsonl_tolerant(data / 'promises.jsonl', warnings)
    promises = {'open': [], 'closed': [], 'dropped': []}
    for row in promise_rows:
        status = row.get('status')
        if status not in promises:
            continue
        if not vis.proven(row):
            continue
        promises[status].append({
            'id': _clean(policy, row.get('id')),
            'date': _clean(policy, row.get('date')),
            'text': _clean(policy, row.get('text')),
            'status': status,
            'closed_date': _clean(policy, row.get('closed_date')),
            'proj': _proj_label(policy, row.get('proj')),
            'deadline': _clean(policy, row.get('deadline') or row.get('due')),
            'ref': _clean(policy, row.get('ref')),
        })

    # 3) 反差判断：有效（active / confirmed）与已否决（dismissed）
    insights = {'active': [], 'dismissed': []}
    seen_insights = set()
    visible_insight_ids = set()
    for rel in ('profile/insights.jsonl', 'insights.jsonl'):
        for row in _read_jsonl_tolerant(data / rel, warnings):
            fact = row.get('fact') if isinstance(row.get('fact'), str) else row.get('text')
            if not isinstance(fact, str) or not fact.strip():
                continue
            status = row.get('status') or 'active'
            if status not in ('active', 'confirmed', 'dismissed'):
                continue
            key = (row.get('id'), fact, status)
            if key in seen_insights:
                continue
            if not vis.proven(row):
                continue
            seen_insights.add(key)
            item = {
                'id': _clean(policy, row.get('id')),
                'date': _clean(policy, row.get('date')),
                'fact': _clean(policy, fact),
                'status': _clean(policy, status),
                'type': _clean(policy, row.get('type')),
                'question': _clean(policy, row.get('question')),
                'reply': _clean(policy, row.get('user_reply') or row.get('reply')),
            }
            if item['id']:
                visible_insight_ids.add(_text(row.get('id')))
            if status == 'dismissed':
                insights['dismissed'].append(item)
            else:
                insights['active'].append(item)

    # 4) 用户纠错（命令行 / 页面保存的规则）
    corrections = []
    for row in _read_jsonl_tolerant(data / 'profile/corrections.jsonl', warnings):
        if not vis.proven(row):
            continue
        corrections.append({
            'date': _clean(policy, row.get('date')),
            'agent': _clean(policy, row.get('agent')),
            'rule': _clean(policy, row.get('rule')),
            'correction': _clean(policy, row.get('correction')),
            'ref': _clean(policy, row.get('ref')),
        })

    # 5) 网页纠错（desk_overrides.json）
    overrides_out = {
        'tool_edits': [], 'summary_edits': [], 'insight_replies': [], 'recipe_feedback': [],
        'line_statuses': [], 'excluded_results': [], 'split_nodes': [], 'merged_stories': [],
        'shelved_actions': [], 'added_milestones': [],
    }
    overrides_path = data / 'desk_overrides.json'
    rules = {}
    if overrides_path.is_file():
        try:
            loaded = json.loads(overrides_path.read_text(encoding='utf-8-sig'))
            if not isinstance(loaded, dict):
                raise ValueError
            rules = loaded
        except (OSError, ValueError, RecursionError):
            warnings.append('desk_overrides.json 格式不对，已跳过。')
            rules = {}

    def table(name):
        value = rules.get(name)
        return value if isinstance(value, dict) else {}

    for tool, value in table('tool_edits').items():
        if not isinstance(tool, str) or not isinstance(value, dict):
            continue
        if norm_agent(tool) in policy.agents:
            continue
        if vis.restricted and norm_agent(tool) not in vis.visible_tools:
            continue
        overrides_out['tool_edits'].append({
            'tool': _clean(policy, norm_agent(tool)),
            'nickname': _clean(policy, value.get('nickname')),
            'summary': _clean(policy, value.get('summary')),
        })
    for key, value in table('summary_edits').items():
        if not isinstance(value, dict):
            continue
        if vis.restricted:
            continue  # 没有原话引用，受限时无法证明来源可见
        overrides_out['summary_edits'].append({
            'target_id': _clean(policy, key),
            'title': _clean(policy, value.get('title')),
            'summary': _clean(policy, value.get('summary')),
        })
    for key, value in table('insight_replies').items():
        if not isinstance(value, dict):
            continue
        action = value.get('action')
        if action not in ('confirm', 'dismiss', 'note'):
            continue
        if vis.restricted and _text(key) not in visible_insight_ids:
            continue
        overrides_out['insight_replies'].append({
            'target_id': _clean(policy, key),
            'title': _clean(policy, value.get('title')),
            'action': action,
            'note': _clean(policy, value.get('note')),
        })
    for key, value in table('recipe_feedback').items():
        if not isinstance(value, dict) or vis.restricted:
            continue
        status = value.get('status')
        if status not in ('confirmed', 'dismissed'):
            continue
        overrides_out['recipe_feedback'].append({
            'recipe_id': _clean(policy, key),
            'status': status,
            'note': _clean(policy, value.get('note')),
        })
    for key, value in table('line_statuses').items():
        if not isinstance(value, dict) or vis.restricted:
            continue
        overrides_out['line_statuses'].append({
            'title': _clean(policy, key),
            'status': _clean(policy, value.get('status')),
            'date': _clean(policy, value.get('date')),
        })
    for key, value in table('excluded_results').items():
        if not isinstance(value, dict):
            continue
        msg_id = value.get('msg_id')
        check_id = msg_id if isinstance(msg_id, str) and msg_id else key
        if vis.restricted and not vis.msg_visible(check_id):
            continue
        overrides_out['excluded_results'].append({
            'key': _clean(policy, key),
            'msg_id': _clean(policy, msg_id),
            'item_id': _clean(policy, value.get('item_id')),
            'reason': _clean(policy, value.get('reason')),
        })
    for key, value in table('split_nodes').items():
        if not isinstance(value, dict) or not isinstance(key, str):
            continue
        if vis.restricted and not vis.msg_visible(key):
            continue
        overrides_out['split_nodes'].append({
            'msg_id': _clean(policy, key),
            'story_id': _clean(policy, value.get('story_id')),
            'target_story_id': _clean(policy, value.get('target_story_id')),
        })
    for key, value in table('merged_stories').items():
        if not isinstance(key, str) or not isinstance(value, str) or vis.restricted:
            continue
        overrides_out['merged_stories'].append({'from': _clean(policy, key), 'to': _clean(policy, value)})
    for key, value in table('shelved_actions').items():
        if not isinstance(value, dict) or vis.restricted:
            continue
        overrides_out['shelved_actions'].append({
            'idea_id': _clean(policy, key),
            'status': _clean(policy, value.get('status')),
            'bet_id': _clean(policy, value.get('bet_id')),
        })
    for key, value in table('added_milestones').items():
        if not isinstance(value, dict) or vis.restricted:
            continue
        overrides_out['added_milestones'].append({
            'id': _clean(policy, key),
            'line': _clean(policy, value.get('line')),
            'date': _clean(policy, value.get('date')),
            'kind': _clean(policy, value.get('kind')),
            'title': _clean(policy, value.get('title')),
        })

    # 6) 私人信箱已收藏来信中的用户反驳（仅作待核对意见）
    letter_rebuttals = []
    letter_rows = _read_jsonl_tolerant(data / 'letters_inbox.jsonl', warnings)
    for row in letter_rows:
        if row.get('archived') is True:
            continue
        if not _letter_visible(row, policy, sources):
            continue
        title = _clean(policy, row.get('title'))
        letter_date = _clean(policy, row.get('date'))
        letter_id = _clean(policy, row.get('letter_id'))
        rebuttals = row.get('rebuttals')
        if not isinstance(rebuttals, list):
            continue
        for item in rebuttals:
            if not isinstance(item, dict):
                continue
            quote, note = item.get('quote'), item.get('note')
            if not isinstance(quote, str) or not quote.strip() or not isinstance(note, str) or not note.strip():
                continue
            letter_rebuttals.append({
                'letter_id': letter_id,
                'title': title,
                'letter_date': letter_date,
                'quote': _clean(policy, quote),
                'note': _clean(policy, note),
                'created_at': _clean(policy, item.get('created_at')),
                'caveat': '仅作待核对意见，写进信里前先和用户确认。',
            })

    notes = [
        '这里只读汇总已有账本，不会改动任何文件；写长信时用来看哪些话已经被纠正或否定。',
        '有效事实与决定以未被顶替的条目为准，被替换的旧事实不要再用。',
        '私人信箱里的用户反驳仅作待核对意见，写进信里前先和用户确认。',
    ]
    if vis.restricted:
        notes.append('已开启隐私排除：无法证明来自可见原话的账本条目已略去。')
    return {
        'writebacks': {'active': active_out, 'superseded': superseded_out},
        'promises': promises,
        'insights': insights,
        'corrections': corrections,
        'desk_overrides': overrides_out,
        'letter_rebuttals': letter_rebuttals,
        'notes': [_clean(policy, n) for n in notes],
        'warnings': [_clean(policy, w) for w in warnings],
    }


def _letter_visible(row, policy, sources):
    """与 _memory._hidden_letter 同一口径：来源排除、锚点不可见或正文含被排除原话时暂隐。"""
    if not policy.allowed(row):
        return False
    if not policy.restricted:
        return True
    anchors = row.get('anchors')
    if not isinstance(anchors, list):
        return False
    for anchor in anchors:
        if not isinstance(anchor, dict) or not isinstance(anchor.get('msg_id'), str) or not anchor['msg_id']:
            return False
        if sources.error(anchor['msg_id']):
            return False
    parts = []
    for key in ('title', 'body'):
        if isinstance(row.get(key), str):
            parts.append(row[key])
    rebuttals = row.get('rebuttals')
    if isinstance(rebuttals, list):
        for item in rebuttals:
            if isinstance(item, dict):
                for key in ('quote', 'note'):
                    if isinstance(item.get(key), str):
                        parts.append(item[key])
    text = _compact('\n'.join(parts))
    quotes = re.findall(r'[「“"]([^」”"]+)[」”"]', text)
    return not any(message and (message in text or any(q in message for q in quotes))
                   for message in sources.excluded)


# ===== 纯文本摘要 =====

_GROUP_TITLES = {
    'contrast_and_rigor': '反差、较真与立规矩',
    'honesty_and_joy': '认错、求教与开心',
    'life_glimpses': '生活里的烟火气',
    'recurring_pulls': '反复提起与前后拉扯',
}


def format_letter_pack_text(pack):
    """把底料包排版成好读的全大白话文本，方便终端查看或交给写作模型阅读。

    最顶部固定放「数据覆盖与透明说明」和「必须先看的历史更正与禁提清单」，让写信模型第一眼先读。
    """
    if not isinstance(pack, dict):
        return ''
    lines = []
    rng = pack.get('range') if isinstance(pack.get('range'), dict) else {}
    requested = pack.get('requested_range') if isinstance(pack.get('requested_range'), dict) else rng
    effective = pack.get('effective_range') if isinstance(pack.get('effective_range'), dict) else rng
    mode = rng.get('mode')
    if mode == 'year':
        lines.append(f"年度朋友长信底料包（{rng.get('year')} 年）")
    elif mode == 'custom':
        lines.append(f"朋友长信底料包（{rng.get('from') or '最早'} 至 {rng.get('to') or '最新'}）")
    else:
        lines.append('朋友长信底料包（全部可见记录）')

    def range_text(item):
        if item.get('mode') == 'year':
            return f"{item.get('from') or '年份'} 至 {item.get('to') or '年底'}"
        if item.get('mode') == 'custom':
            return f"{item.get('from') or '最早'} 至 {item.get('to') or '最新'}"
        return '全部可见记录（截至 ' + (item.get('to') or '最新') + '）'

    if pack.get('as_of'):
        lines.append(f"统计截至：{pack['as_of']}")
    elif effective.get('to') and effective.get('to') != requested.get('to'):
        lines.append(f"统计截至：{effective.get('to')}（当年默认截断到今天，不把未来月份算作缺失）")
    if effective != requested and effective.get('to'):
        lines.append(f"请求范围：{range_text(requested)}；实际生效：{range_text(effective)}")
    lines.append('')

    # ===== 最顶部一：数据覆盖与透明说明 =====
    cov = pack.get('coverage') if isinstance(pack.get('coverage'), dict) else {}
    lines.append('【数据覆盖与透明说明】')
    lines.append('  【覆盖】')
    if not cov.get('total_messages'):
        lines.append('  这段时间没有可见的用户原话。')
    else:
        lines.append(f"  实际覆盖：{cov.get('start')} 至 {cov.get('end')}，自然跨越 {cov.get('span_days', 0)} 天，"
                     f"其中 {cov.get('active_days', 0)} 天有消息")
        lines.append(f"  可见消息：{cov.get('total_messages', 0)} 条｜会话：{cov.get('total_sessions', 0)} 个")
        tools = cov.get('tools') or []
        if tools:
            tool_text = '；'.join(
                f"{t.get('tool', '')} {t.get('messages', 0)} 条（{t.get('share_pct', 0)}%，活跃 {t.get('active_days', 0)} 天）"
                for t in tools)
            lines.append(f'  工具分布：{tool_text}')
        months = cov.get('missing_months') or []
        if months:
            lines.append('  缺失月份：' + '、'.join(months))
        gaps = cov.get('quiet_gaps') or []
        if gaps:
            lines.append('  连续没有消息的日子（最长 3 段，只描述空白，不做推断）：')
            for gap in gaps:
                lines.append(
                    f"    - {gap.get('start')} 至 {gap.get('end')}（{gap.get('days', 0)} 天）｜"
                    f"之前（{gap.get('before_date')}）：“{gap.get('before_hint', '')}”｜"
                    f"之后（{gap.get('after_date')}）：“{gap.get('after_hint', '')}”")
    if cov.get('estimated_date_count'):
        lines.append(f"  估算日期：{cov.get('estimated_date_count', 0)} 条（日期来自文件修改时间或推断，"
                     '输出里标为“约 YYYY-MM-DD”，只能判断大致月份，不可用估算日期断言某天转折）')
    ingest = cov.get('ingest') if isinstance(cov.get('ingest'), dict) else pack.get('ingest')
    if isinstance(ingest, dict):
        for side, label in (('user', '用户原话'), ('ai', 'AI 回复')):
            info = ingest.get(side)
            if not isinstance(info, dict):
                continue
            reasons = info.get('skip_reasons') or {}
            reason_text = '、'.join(f'{k} {v} 个' for k, v in reasons.items()) or '无'
            lines.append(f"  采集体检（{label}）：发现文件 {info.get('files_found', 0)} 个，"
                         f"成功读取 {info.get('rows_read', 0)} 条，跳过文件 {info.get('skipped_files', 0)} 个"
                         f"（原因：{reason_text}）")
            sources = [src for src in (info.get('sources') or [])
                       if isinstance(src, dict) and (src.get('files_found') or src.get('rows'))]
            if sources:
                parts = []
                for src in sources:
                    date_range = f"{src.get('first_date') or '?'} 至 {src.get('last_date') or '?'}"
                    skip_note = ''
                    if src.get('skipped_files'):
                        skip_reasons = src.get('skip_reasons') or {}
                        skip_note = f"，跳过 {src.get('skipped_files')} 个（{'、'.join(f'{k} {v}' for k, v in skip_reasons.items())}）"
                    parts.append(f"{src.get('agent')}：{src.get('files_found', 0)} 个文件 / {src.get('rows', 0)} 条 / "
                                 f"{date_range}{skip_note}")
                lines.append('    各来源最早到最晚日期：' + '；'.join(parts))
    else:
        lines.append('  采集体检：未找到 ingest_health.json（还没跑过提取，或旧版未生成），以上只反映当前可见语料。')
    lines.append('')

    # ===== 最顶部二：必须先看的历史更正与禁提清单（原防踩雷底账）=====
    guard = pack.get('guardrails') if isinstance(pack.get('guardrails'), dict) else {}
    lines.append('【必须先看的历史更正与禁提清单】')
    lines.append('  写任何句子前先把这一节读完：被顶替的旧事实、已否决的判断、用户纠错和反驳，都不能再当现状写。')
    lines.append('  【防踩雷底账】')
    writebacks = guard.get('writebacks') or {}
    active_wb = writebacks.get('active') or []
    lines.append(f'  有效事实与决定（{len(active_wb)} 条）：')
    for item in active_wb:
        extra = []
        if item.get('kind'):
            extra.append(f"类型 {item['kind']}")
        if item.get('reason'):
            extra.append(f"理由 {item['reason']}")
        if item.get('revisit_when'):
            extra.append(f"重开条件 {item['revisit_when']}")
        suffix = '（' + '；'.join(extra) + '）' if extra else ''
        lines.append(f"    - {item.get('date')}｜{item.get('topic')}｜{item.get('msg')}{suffix}")
    old_wb = writebacks.get('superseded') or []
    lines.append(f'  已被顶替的旧事实（{len(old_wb)} 条，不要再用）：')
    for item in old_wb:
        by = '、'.join(item.get('superseded_by') or [])
        lines.append(f"    - {item.get('date')}｜{item.get('topic')}｜{item.get('msg')}" + (f'（被 {by} 顶替）' if by else ''))
    promises = guard.get('promises') or {}
    for key, label in (('open', '未完成承诺'), ('closed', '已收线承诺'), ('dropped', '已划掉承诺')):
        items = promises.get(key) or []
        lines.append(f'  {label}（{len(items)} 条）：')
        for item in items:
            detail = f"（收线日 {item['closed_date']}）" if item.get('closed_date') else ''
            proj = f"｜{item['proj']}" if item.get('proj') else ''
            lines.append(f"    - {item.get('date')}{proj}｜{item.get('text')}{detail}")
    insights = guard.get('insights') or {}
    lines.append(f"  有效反差判断（{len(insights.get('active') or [])} 条）：")
    for item in insights.get('active') or []:
        reply = f"｜你的回应：{item['reply']}" if item.get('reply') else ''
        lines.append(f"    - {item.get('date')}｜{item.get('fact')}{reply}")
    lines.append(f"  已否决的反差判断（{len(insights.get('dismissed') or [])} 条，不要再这样写）：")
    for item in insights.get('dismissed') or []:
        reply = f"｜你的看法：{item['reply']}" if item.get('reply') else ''
        lines.append(f"    - {item.get('date')}｜{item.get('fact')}{reply}")
    corrections = guard.get('corrections') or []
    lines.append(f'  用户纠错（{len(corrections)} 条）：')
    for item in corrections:
        rule = item.get('rule') or item.get('correction') or ''
        lines.append(f"    - {item.get('date')}｜{rule}")
    overrides = guard.get('desk_overrides') or {}
    override_lines = []
    for item in overrides.get('tool_edits') or []:
        override_lines.append(f"工具说明 {item.get('tool')}：{item.get('nickname')} {item.get('summary')}".strip())
    for item in overrides.get('summary_edits') or []:
        override_lines.append(f"摘要修改：{item.get('title') or item.get('summary')}")
    action_label = {'confirm': '认同', 'dismiss': '划掉', 'note': '补充背景'}
    for item in overrides.get('insight_replies') or []:
        override_lines.append(
            f"{action_label.get(item.get('action'), item.get('action'))}：{item.get('title') or item.get('note')}"
            + (f"（{item.get('note')}）" if item.get('title') and item.get('note') else ''))
    for item in overrides.get('recipe_feedback') or []:
        status = '确认' if item.get('status') == 'confirmed' else '划掉'
        override_lines.append(f"做法{status}" + (f"：{item.get('note')}" if item.get('note') else ''))
    for item in overrides.get('line_statuses') or []:
        override_lines.append(f"主线状态：{item.get('title')} → {item.get('status')}")
    for item in overrides.get('excluded_results') or []:
        override_lines.append(f"不算成果：{item.get('reason') or item.get('item_id') or item.get('msg_id')}")
    for item in overrides.get('split_nodes') or []:
        override_lines.append(f"拆开记录：{item.get('msg_id')}")
    for item in overrides.get('merged_stories') or []:
        override_lines.append(f"合并事项：{item.get('from')} → {item.get('to')}")
    for item in overrides.get('added_milestones') or []:
        override_lines.append(f"补记里程碑：{item.get('date')}｜{item.get('title')}")
    lines.append(f'  网页纠错（{len(override_lines)} 条）：')
    for line in override_lines:
        lines.append(f'    - {line}')
    rebuttals = guard.get('letter_rebuttals') or []
    lines.append(f'  私人信箱里的用户反驳（{len(rebuttals)} 条，仅作待核对意见）：')
    for item in rebuttals:
        lines.append(f"    - {item.get('letter_date')}《{item.get('title')}》：“{item.get('quote')}”"
                     f" → {item.get('note')}")
    for note in guard.get('notes') or []:
        lines.append(f'  说明：{note}')
    for warning in guard.get('warnings') or []:
        lines.append(f'  提醒：{warning}')
    lines.append('')

    # ===== 网页助手补充记述（可信度单独标明，绝不与原话混排）=====
    web = pack.get('web_supplements') if isinstance(pack.get('web_supplements'), dict) else {}
    lines.append('【网页助手补充记述】（第三方 AI 转述，不是逐字原话）')
    lines.append(f"  证据等级：{web.get('evidence_level', WEB_EVIDENCE_LEVEL)}")
    lines.append(f"  {web.get('evidence_note', '只能用来拼齐生活那一面，引用时须注明来源平台，不可用「」当直采原话。')}")
    web_docs = web.get('documents') or []
    if web_docs:
        platforms = '、'.join(web.get('platforms') or []) or '未注明'
        lines.append(f"  补充文档：{web.get('count', len(web_docs))} 份｜平台：{platforms}")
        life = web.get('life_summary') or []
        if life:
            lines.append('  生活线索摘要：' + '；'.join(life))
        for doc in web_docs:
            lines.append(f"  - {doc.get('platform')}｜{doc.get('period') or '未写时间范围'}｜{doc.get('file')}")
            if doc.get('coverage'):
                lines.append(f"    覆盖说明：{doc.get('coverage')}")
            if doc.get('life_themes'):
                lines.append('    生活关注：' + '；'.join(doc.get('life_themes') or []))
            if doc.get('work_themes'):
                lines.append('    工作关注：' + '；'.join(doc.get('work_themes') or []))
            for event in doc.get('events') or []:
                label = event.get('date_label') or event.get('date') or '未写日期'
                lines.append(f"    事件（{label}）：{event.get('text')}")
            if doc.get('quotes'):
                lines.append('    提及的短句印象（转述，不可当直采原话）：“' + '”“'.join(doc.get('quotes') or []) + '”')
            if doc.get('recurring'):
                lines.append('    反复纠结：' + '；'.join(doc.get('recurring') or []))
    else:
        lines.append('  没有读取到网页助手补充文档（<数据根>/imports/web-notes/ 为空或未放有效文档）；只用本地原话也能写信。')
    for skipped in web.get('skipped') or []:
        if isinstance(skipped, dict):
            lines.append(f"  未采用文档：{skipped.get('file', '')}（{skipped.get('reason', '')}）")
        else:
            lines.append(f'  未采用文档：{skipped}')
    lines.append('')

    # ===== 节奏 =====
    rhythm = pack.get('rhythm') if isinstance(pack.get('rhythm'), dict) else {}
    lines.append('【消息节奏】')
    monthly = rhythm.get('monthly_tools') or []
    if monthly:
        lines.append('  按月消息数与前 3 个工具：')
        for entry in monthly:
            top = '、'.join(f"{t.get('tool', '')} {t.get('messages', 0)}" for t in (entry.get('top_tools') or []))
            lines.append(f"    {entry.get('month')}：{entry.get('messages', 0)} 条" + (f'（{top}）' if top else ''))
    else:
        lines.append('  没有按月记录。')
    lines.append(f"  带准确时间戳的消息：{rhythm.get('timestamped_messages', 0)} / {rhythm.get('total_messages', 0)} 条"
                 f"（{rhythm.get('coverage_pct', 0)}%），只有这些参与小时统计（时区：{rhythm.get('timezone', '')}）")
    weekend = rhythm.get('weekend') or {}
    lines.append(f"  周末：有消息的周末 {weekend.get('active_weekends', 0)} / {weekend.get('total_weekends', 0)} 个；"
                 f"有消息的周末天数 {weekend.get('active_weekend_days', 0)} / {weekend.get('total_weekend_days', 0)} 天；"
                 f"周末消息 {weekend.get('weekend_messages', 0)} 条")
    night = rhythm.get('night') or {}
    late = night.get('late_night') or {}
    early = night.get('early_morning') or {}
    lines.append(f"  深夜（23:00–01:59）：{late.get('days', 0)} 天，{late.get('messages', 0)} 条")
    early_text = f"  凌晨（02:00–05:59）：{early.get('days', 0)} 天，{early.get('messages', 0)} 条"
    tops = early.get('top_dates') or []
    if tops:
        early_text += '；最多的日期：' + '、'.join(f"{t.get('date')}（{t.get('messages', 0)} 条）" for t in tops)
    lines.append(early_text)
    lines.append('')

    phrasing = pack.get('phrasing') if isinstance(pack.get('phrasing'), dict) else {}
    lines.append('【可选说法参考】（只是参考，写之前先对照事实和原话）')
    suggestions = phrasing.get('suggestions') or []
    if suggestions:
        for item in suggestions:
            lines.append(f"  - {item.get('text', '')}（{item.get('numerator', 0)} / {item.get('denominator', 0)}；"
                         f"{item.get('basis', '')}）")
    else:
        lines.append('  样本还少，这里不换算比例，直接写看到的具体日子和片段就好。')
    disclaimer = phrasing.get('disclaimer') or []
    if disclaimer:
        lines.append('  口径提醒：')
        for note in disclaimer:
            lines.append(f'  - {note}')
    lines.append('')

    moments = pack.get('moments') if isinstance(pack.get('moments'), dict) else {}
    lines.append('【片段候选】')
    for group in MOMENTS_GROUPS:
        items = moments.get(group) or []
        lines.append(f"  {_GROUP_TITLES[group]}（{len(items)} 条）")
        if not items:
            lines.append('    （这组暂时没有够格的片段）')
            continue
        for item in items:
            label = item.get('date_label') or item.get('date')
            lines.append(f"    - {label}｜{item.get('tool')}｜{item.get('proj')}｜{item.get('msg_id')}")
            lines.append(f"      “{item.get('quote', '')}”")
            contexts = item.get('context') or []
            if contexts:
                parts = []
                for ctx in contexts:
                    label_c = '前' if ctx.get('side') == 'before' else '后'
                    parts.append(f"{label_c}（{ctx.get('date_label') or ctx.get('date')}）：“{ctx.get('quote', '')}”")
                lines.append('      前后：' + '｜'.join(parts))
            if group == 'recurring_pulls':
                if item.get('clue'):
                    lines.append(f"      线索：{item.get('clue')}")
                related = item.get('related') or []
                if related:
                    lines.append('      相关：' + '；'.join(
                        f"{r.get('date')}：“{r.get('quote', '')}”" for r in related))
                counter = item.get('counterexample')
                if counter:
                    lines.append(f"      反例线索：{counter.get('date')}：“{counter.get('quote', '')}”"
                                 f"（{counter.get('msg_id')}）")

    steady = pack.get('steady_samples') or []
    lines.append(f'  【跨月自然抽样】（{len(steady)} 条，按活跃月份和来源分散抽取干净、可核对的真实自然句，不依赖情绪词）')
    if not steady:
        lines.append('    （暂时没有可抽样的干净自然句）')
    for item in steady:
        label = item.get('date_label') or item.get('date')
        lines.append(f"    - {label}｜{item.get('tool')}｜{item.get('proj')}｜{item.get('msg_id')}")
        lines.append(f"      “{item.get('quote', '')}”")
        contexts = item.get('context') or []
        if contexts:
            parts = []
            for ctx in contexts:
                label_c = '前' if ctx.get('side') == 'before' else '后'
                parts.append(f"{label_c}（{ctx.get('date_label') or ctx.get('date')}）：“{ctx.get('quote', '')}”")
            lines.append('      前后：' + '｜'.join(parts))
    lines.append('')
    return '\n'.join(lines).rstrip() + '\n'


def web_prompt_text(data_root=None):
    """开箱即用的网页 AI 提示词；正文不含任何本机绝对路径，保存目录由 CLI 外围提示。"""
    return """你现在在帮我整理一段“网页助手补充记忆”，供我本地的年度长信参考。请只根据我们之间真实发生过的对话来写，不要编造任何没出现过的事、日期、原话或感受；记不清或用料不足的地方，直接写“记不清/无法确认”并留空，宁可少写也不要猜。这是一份第三方转述的补充记述，不是机器逐字核验的原始聊天记录。

请严格按照下面的 Markdown 结构输出完整内容（不要改标题名，不要加别的章节，不要输出代码块围栏），并把我发给你的这段回复完整保存为一份可下载的文件，文件名随意，后缀用 .md（如果你更习惯 JSON，也可以按同样字段输出 wordmirror_web_note=1 的 JSON 对象；纯文本 .txt 也支持）。

---
wordmirror_web_note: 1
platform: <填写你所在的平台名，例如 豆包 / DeepSeek / Gemini / Kimi / 元宝 / Grok / ChatGPT / Claude>
period: <填写这段记忆覆盖的时间范围，例如 2025-01-01 至 2025-12-31；不知道就写 未注明>
---

# 覆盖说明
- 用一两句说明这段记忆来自哪段对话、覆盖什么时间范围、有哪些明显缺口；没有把握就写“无法确认，留空”。

## 生活关注主题
- 我在生活里反复提到的人、事、习惯、兴趣、身体和情绪状态（只写真实出现过的，没有就留空）。

## 工作关注主题
- 我在工作、学习或创作里反复做的项目、关心的主题、使用的工具和产出（只写真实出现过的，没有就留空）。

## 带日期的具体事件
- 2025-01-01：只写有明确日期或能确定日期的事，写清发生了什么，不要补细节。

## 我曾说过的短句印象
- 写你记得我说过的短句或口头禅，尽量保留原词并注明大致日期；不确定原话就标“转述，非原话”，绝不编句子。

## 反复纠结的问题
- 写我反复提起、犹豫、改主意或放不下的问题，注明大致时间，不要替我下结论。

严格约束：
1. 严禁编造任何事件、日期、人物、原话或情绪；没有依据就留空或写“无法确认”。
2. 短句印象只能是模糊回忆，不能伪装成逐字原话；拿不准就写“记不清”。
3. 只输出上面这一份文档正文，不要解释、不要道歉、不要附加分析。
4. 写完后提醒我：把这份文件保存为 .md 或 .json 文件，本地脚本会自动读取；不要手动改 data/user_messages.jsonl。
"""
