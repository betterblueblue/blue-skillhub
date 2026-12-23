"""探测本机工具的会话存档。"""
import importlib.util
import os
import sys
from _registry import AGENT_PATTERNS, EXPORT_AGENTS, WEB_NOTES_AGENT, detect_all_agents

HOME = os.path.expanduser('~')

_OPTIONAL_SOURCES = set(EXPORT_AGENTS) | {WEB_NOTES_AGENT}


def _missing_deps(agent, files):
    """返回影响该来源提取的可选依赖缺失提示。"""
    needs_zstd = AGENT_PATTERNS.get(agent, {}).get('kind') == 'zstd' or any(
        str(p).lower().endswith(('.zst', '.zstd')) for p in files)
    if needs_zstd and importlib.util.find_spec('zstandard') is None:
        return '缺少可选依赖 zstandard，相关压缩会话文件会被跳过（其余来源不受影响）'
    return ''


def detect():
    report = []
    for agent, cfg in detect_all_agents(HOME).items():
        files = cfg['files']
        report.append((agent, len(files), sum(p.stat().st_size for p in files), cfg['kind'], cfg['how']))
    return report


if __name__ == '__main__':
    print('wm init · 探测你机器上的 agent 存档')
    print('=' * 70)
    n_ok = 0
    dep_hints = []
    for agent, n, size, kind, how in detect():
        label = agent
        if n > 0:
            n_ok += 1
            size_h = '%.1f MB' % (size / 1048576) if size >= 1048576 else '%d KB' % (size // 1024)
            if agent == WEB_NOTES_AGENT:
                extra = '   [可选：写信补充，不写入原话]'
            elif agent in _OPTIONAL_SOURCES:
                extra = '   [可选：网页官方导出]'
            else:
                extra = ''
            print(' ✓ %-15s %4d 个文件  %8s   (%s)%s' % (label, n, size_h, how, extra))
            hint = _missing_deps(agent, [])
            if hint:
                dep_hints.append('提示：%s —— %s' % (agent, hint))
        else:
            optional = '可选来源，未放置文件，跳过' if agent in _OPTIONAL_SOURCES else (
                '没找到，跳过' if kind != 'none' else '本机无正文，跳过')
            print(' - %-15s %s' % (label, optional))
    print('=' * 70)
    for hint in dict.fromkeys(dep_hints):
        print(hint)
    if importlib.util.find_spec('zstandard') is None:
        zstd_sources = [a for a, cfg in AGENT_PATTERNS.items() if cfg.get('kind') == 'zstd']
        if zstd_sources:
            print('依赖提示：未安装可选包 zstandard，%s 及 .zst 压缩会话会跳过并写入采集体检，不影响其他来源。'
                  % '、'.join(zstd_sources))
    print('可采集 agent: %d 个。' % n_ok)
    print('可选来源说明：chatgpt-export / claude-export 读取 <数据根>/imports/exports/ 或 imports/ 根目录的官方导出 ZIP/JSON；'
          'web-notes 读取 <数据根>/imports/web-notes/ 的结构化补充文档，只作写信参考，绝不写入原话。')
