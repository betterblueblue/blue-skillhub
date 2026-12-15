"""探测本机工具的会话存档。"""
import os
from _registry import AGENT_PATTERNS, detect_all_agents

HOME = os.path.expanduser('~')


def detect():
    report = []
    for agent, cfg in detect_all_agents(HOME).items():
        files = cfg['files']
        report.append((agent, len(files), sum(p.stat().st_size for p in files), cfg['kind'], cfg['how']))
    return report


if __name__ == '__main__':
    print('wm init · 探测你机器上的 agent 存档')
    print('=' * 62)
    n_ok = 0
    for agent, n, size, kind, how in detect():
        if n > 0:
            n_ok += 1
            size_h = '%.1f MB' % (size / 1048576) if size >= 1048576 else '%d KB' % (size // 1024)
            print(' ✓ %-13s %4d 个文件  %8s   (%s)' % (agent, n, size_h, how))
        else:
            note = '没找到，跳过' if kind != 'none' else '本机无正文，跳过'
            print(' - %-13s %s' % (agent, note))
    print('=' * 62)
    print('可采集 agent: %d 个。' % n_ok)
