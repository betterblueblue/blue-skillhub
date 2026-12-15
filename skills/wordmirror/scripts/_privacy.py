"""本地隐私检查与短句筛选。"""
import json
import re
from pathlib import Path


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


def load_redact_list(data_dir):
    try:
        data = json.loads((Path(data_dir) / 'layers/redact_list.json').read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        return []
    return list(dict.fromkeys(_terms(data)))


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
