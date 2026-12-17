"""本地隐私检查与短句筛选。"""
import json
import re
from pathlib import Path

from _registry import norm_agent


def ensure_layers_templates(data_dir, skill_dir):
    folder = Path(data_dir) / 'layers'
    folder.mkdir(parents=True, exist_ok=True)
    for name in ('public.md', 'redact_list.json'):
        target = folder / name
        if not target.exists():
            data = (Path(skill_dir) / 'assets/layers' / name).read_bytes()
            try:
                with target.open('xb') as stream:
                    stream.write(data)
            except FileExistsError:
                pass


def _terms(values):
    if isinstance(values, dict):
        for group in values.values():
            if isinstance(group, (dict, list)):
                yield from _terms(group)
    elif isinstance(values, (list, tuple, set)):
        for word in values:
            if isinstance(word, str) and word.strip():
                yield word.strip()


class RedactionError(ValueError):
    pass


def load_redact_list(data_dir):
    words = []

    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if key in ('$comment', '底线规则') and isinstance(item, str):
                    continue
                collect(item)
        elif isinstance(value, list):
            for item in value:
                collect(item)
        elif isinstance(value, str) and value.strip() and '\0' not in value:
            value.encode('utf-8')
            words.append(value.strip())
        else:
            raise ValueError

    def unique(pairs):
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)

    for name in ('layers/redact_list.json', 'privacy/redact.txt'):
        path = Path(data_dir) / name
        try:
            try:
                path.lstat()
            except FileNotFoundError:
                continue
            text = path.read_text(encoding='utf-8-sig')
            if '\0' in text:
                raise ValueError
            if name.endswith('.json'):
                data = json.loads(text, object_pairs_hook=unique)
                if not isinstance(data, (dict, list)):
                    raise ValueError
                collect(data)
            else:
                words.extend(s for s in map(str.strip, text.splitlines()) if s and not s.startswith('#'))
        except (OSError, ValueError, RecursionError):
            raise RedactionError(f'脱敏清单 {name} 损坏或无法读取，请修复后重试。') from None
    return list(dict.fromkeys(words))


_MACHINE_FIELDS = frozenset('''id bet_id freeze_id claim_id target_claim_id op_id theme_id msg_id sid status mode kind
    icon outcome source_type date deadline until settled_at created_at generated_at range overdue due ok error_code
    left_id right_id archiveUrl eyesUrl exportUrl token role seq highlight theme updated_at wake_date quote_date
    data_latest_date date_label from to emphasis _scope letter_id rebuttal_id card_id story_id idea_id
    resolved_msg_id saved_at signature correction_sig'''.split())
HIDDEN_REPORT = '已启用来源排除，旧报告内容已暂隐，重新生成后展示'


def normalize_path(value):
    return re.sub(r'/+', '/', str(value or '').strip().casefold().replace('\\', '/')).strip('/')


class Privacy:
    def __init__(self, data_dir, warnings=None):
        self.words = load_redact_list(data_dir)
        self.warnings = warnings if warnings is not None else []
        self.blocked_sessions = set()
        path = Path(data_dir) / 'privacy/exclude.json'
        rules = json.loads(path.read_text(encoding='utf-8-sig')) if path.exists() else {}
        if not isinstance(rules, dict):
            raise ValueError('请检查隐私排除清单，应按目录或工具名列出。')
        for field in ('agents', 'dirs'):
            values = rules.get(field, rules.get('exclude_' + field, []))
            if not isinstance(values, list) or any(not isinstance(x, str) for x in values):
                raise ValueError('隐私排除清单里每一项都要写成文字。')
            if field == 'agents':
                self.agents = {norm_agent(x) for x in values if x.strip()}
            else:
                self.dirs = {normalize_path(x) for x in values if x.strip()}
                self.words.extend(x for x in values if x.strip())
        self.restricted = bool(self.agents or self.dirs)
        self.changed_at = path.stat().st_mtime_ns if self.restricted else 0

    def index_sessions(self, rows):
        # 有些回复没记项目名。只要用户原话来自排除目录，就不展示同一工具下的整场会话。
        if self.dirs:
            for row in rows:
                if row.get('sid') and not self.allowed(row):
                    self.blocked_sessions.add((norm_agent(str(row.get('agent') or '')), str(row['sid'])))

    def allowed(self, row):
        if self.agents and any(norm_agent(str(row.get(k) or '')) in self.agents for k in ('agent', 'source')):
            return False
        if self.dirs:
            if self.blocked_sessions and (norm_agent(str(row.get('agent') or '')), str(row.get('sid'))) in self.blocked_sessions:
                return False
            for k in ('proj', 'cwd', 'project', 'dir', 'path', 'source_file'):
                name = normalize_path(row.get(k))
                if name and any('/' + d + '/' in '/' + name + '/' or
                                '-' + d.replace('/', '-').replace(':', '-') + '-' in '-' + name + '-'
                                for d in self.dirs):
                    return False
        return True

    def report(self, path, visible=()):
        if not path.is_file():
            return ''
        text = path.read_text(encoding='utf-8-sig', errors='replace')
        if not text.strip() or not self.restricted:
            return text
        # 修改时间只能排除旧版，不能证明来源。新报告里的引文也必须能在可见原话里找到。
        normalized = normalize_path(text)
        quotes = re.findall(r'「([^」]+)」', text)
        if (path.stat().st_mtime_ns <= self.changed_at or not quotes or
                any(q not in visible for q in quotes) or
                any(d.rsplit('/', 1)[-1] in normalized for d in self.dirs) or
                any(a.replace('-', '') in re.sub(r'[\s_-]', '', normalized) for a in self.agents)):
            if HIDDEN_REPORT not in self.warnings:
                self.warnings.append(HIDDEN_REPORT)
            return HIDDEN_REPORT
        return text

    def clean(self, data):
        if isinstance(data, str):
            return redact_text(data, self.words)
        if isinstance(data, dict):
            return {k: v if k in _MACHINE_FIELDS and not isinstance(v, (dict, list, tuple)) else self.clean(v)
                    for k, v in data.items()}
        if isinstance(data, (list, tuple)):
            return [self.clean(v) for v in data if not isinstance(v, dict) or self.allowed(v)]
        return data


_PATTERNS = [re.compile(pattern, re.I) for pattern in (
    r'''(?:[a-z]:[\\/]+users[\\/]+|/(?:Users|home)/)[^\r\n<>"'，。；,;]+''',
    r'(?<![a-z0-9])(?:sk-|gh[pousr]_|github_pat_|AIza)[a-z0-9_.-]+',
    r'[a-z0-9._%+-]{1,64}@[a-z0-9.-]+\.[a-z]{2,}',
    r'(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)',
)]


def _hits(text, redact_list):
    for pattern in _PATTERNS:
        yield from pattern.finditer(text)
    for word in _terms(redact_list):
        yield from re.finditer(re.escape(word), text, re.I)


def scan_privacy(text, redact_list=None):
    return [m.group() for m in _hits(text, redact_list)]


def redact_text(text, redact_list=None):
    # 先合并重叠区间，避免替换短词后漏掉长词的尾部。
    parts, end = [], 0
    for start, stop in sorted(m.span() for m in _hits(text, redact_list)):
        if start >= end:
            parts.extend((text[end:start], '[已脱敏]'))
        end = max(end, stop)
    return ''.join(parts) + text[end:]


def _count(value):
    if isinstance(value, (set, list, tuple)):
        return len(set(filter(None, value)))
    return value if isinstance(value, int) else 0


def filter_safe_phrases(phrase_stats, redact_list=None, min_count=3, min_sessions=2, min_days=2):
    """仅返回短句，不带可能含隐私的原文示例。"""
    if isinstance(phrase_stats, dict):
        phrase_stats = (dict(stats, phrase=p) for p, stats in phrase_stats.items() if isinstance(stats, dict))
    safe = []
    for row in phrase_stats:
        if not isinstance(row, dict):
            continue
        phrase = row.get('phrase')
        if not isinstance(phrase, str) or not phrase.strip() or _count(row.get('count')) < max(2, min_count):
            continue
        if _count(row.get('sessions', row.get('sids'))) < min_sessions and _count(row.get('days')) < min_days:
            continue
        if not scan_privacy(phrase, redact_list):
            safe.append(phrase)
    return safe
