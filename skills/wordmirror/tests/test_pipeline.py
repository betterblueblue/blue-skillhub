# -*- coding: utf-8 -*-
"""全管道与渲染回归测试：覆盖去重 → 会话卡 → 指纹统计 → 高信噪比矿脉 → 照见候选 → 渲染 → 严格自检。
全程使用临时 WORD_MIRROR_HOME，绝不碰真实用户数据。"""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPTS = os.path.join(SKILL, 'scripts')


def run_script(name, env, extra_args=None):
    cmd = [sys.executable, os.path.join(SCRIPTS, name)] + (extra_args or [])
    return subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='replace', env=env)


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


class PipelineSmokeTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='wm-pipe-')
        self.data = os.path.join(self.root, 'data')
        self.env = dict(os.environ, WORD_MIRROR_HOME=self.root, PYTHONIOENCODING='utf-8')
        corpus = [
            {'agent': 'codex', 'date': '2026-06-02', 'proj': 'blog', 'sid': 's1', 'msg': '我决定把博客架构彻底重做一遍，说人话别绕弯子'},
            {'agent': 'codex', 'date': '2026-06-02', 'proj': 'blog', 'sid': 's1', 'msg': '我决定把博客架构彻底重做一遍，说人话别绕弯子'},  # 同日重复，应去重
            {'agent': 'codex', 'date': '2026-06-05', 'proj': 'blog', 'sid': 's2', 'msg': '我打算下周把读书笔记整理完，说人话先给结论'},
            {'agent': 'claude-code', 'date': '2026-06-18', 'proj': 'blog', 'sid': 's3', 'msg': '不对，你理解错了，我没让你把评论区删掉，说人话'},
            {'agent': 'claude-code', 'date': '2026-07-10', 'proj': 'blog', 'sid': 's4', 'msg': '还是算了不做了，博客评论区先砍掉，保持纯静态'},
            {'agent': 'claude-code', 'date': '2026-07-22', 'proj': 'app', 'sid': 's5', 'msg': '我觉得这个记账工具先做导出功能最重要，别附和直接说风险'},
            {'agent': 'cursor', 'date': '2026-07-25', 'proj': 'app', 'sid': 's6', 'msg': '字号大一点'},
            {'agent': 'cursor', 'date': '2026-07-26', 'proj': 'app', 'sid': 's6', 'msg': '居中一下'},
        ]
        write_jsonl(os.path.join(self.data, 'corpus_all.jsonl'), corpus)
        write_jsonl(os.path.join(self.data, 'ai_messages.jsonl'), [
            {'agent': 'claude-code', 'date': '2026-06-18', 'proj': 'blog', 'sid': 's3',
             'msg': '从你的提问看，你特别在意先给结论和少废话，我刚才把评论区逻辑误删了。'},
            {'agent': 'codex', 'date': '2026-06-05', 'proj': 'blog', 'sid': 's2',
             'msg': '看得出来你习惯把大改动拆成清晰阶段推进，先给最小验证方案。'},
        ])

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _step(self, script, extra_args=None):
        r = run_script(script, self.env, extra_args=extra_args)
        self.assertEqual(r.returncode, 0, '%s 退出码 %s\nstdout=%s\nstderr=%s' % (
            script, r.returncode, r.stdout[-400:], r.stderr[-400:]))
        return r

    def test_full_mining_pipeline(self):
        self._step('dedup.py')
        with open(os.path.join(self.data, 'corpus_dedup.jsonl'), encoding='utf-8') as f:
            dedup_rows = [json.loads(l) for l in f if l.strip()]
        self.assertEqual(len(dedup_rows), 7)

        self._step('build_session_cards.py')
        self.assertTrue(os.path.exists(os.path.join(self.data, 'sessions.jsonl')))

        self._step('compute_stats.py')
        fp = json.load(open(os.path.join(self.data, 'stats_fingerprint.json'), encoding='utf-8'))
        phrases = [p['phrase'] for p in fp['personal_phrases']]
        self.assertIn('说人话', phrases)  # 跨多日出现 3 次，应自动挖出个人表达指纹

        self._step('distill_materials.py')
        ai_m = json.load(open(os.path.join(self.data, 'materials_ai_mirror.json'), encoding='utf-8'))
        self.assertTrue(ai_m['ai_observations'])
        self.assertTrue(ai_m['ai_corrections'])
        self.assertTrue(os.path.exists(os.path.join(self.data, 'materials_digest.md')))

        self._step('distill_insights.py')
        ins = json.load(open(os.path.join(self.data, 'materials_insights.json'), encoding='utf-8'))
        types = {c['type'] for c in ins}
        self.assertIn('say_do', types)  # 无 promises.jsonl 时也能从语料承诺候选产出 say_do
        self.assertIn('flip', types)    # blog 从重做到砍掉评论区应产出 flip 线索

    def test_render_script_and_strict_self_check(self):
        """验证新版 render.py 解析协议无断层、沉浸页注入 eyes_script.json、以及 self_check --strict 全绿。"""
        self._step('dedup.py')
        self._step('build_session_cards.py')
        self._step('compute_stats.py')
        self._step('distill_materials.py')
        self._step('distill_insights.py')

        prof = os.path.join(self.data, 'profile')
        os.makedirs(prof, exist_ok=True)
        w = lambda name, txt: open(os.path.join(prof, name), 'w', encoding='utf-8').write(txt)

        w('evidence_brief.md', '# 证据底稿\n- 2026-06-02 「我决定把博客架构彻底重做一遍，说人话别绕弯子」\n')
        w('portrait.md', '# 你是谁（v1 · 2026-07-26）\n\n## 一句话\n遇事直给、嫌啰嗦就当场打断的实干派。\n\n## 你干活的脾气\n1. **讨厌迎合**——「我觉得这个记账工具先做导出功能最重要，别附和直接说风险」（2026-07-22）\n')
        w('habits.md', '# 跟你干活的规矩 · v1\n\n## 怎么跟你说话\n1. 先给结论——「我打算下周把读书笔记整理完，说人话先给结论」（2026-06-05）\n')
        w('lines.md', '## 个人博客 · 已经收线\n- 2026-06-02 「我决定把博客架构彻底重做一遍，说人话别绕弯子」\n- 2026-07-10 「还是算了不做了，博客评论区先砍掉，保持纯静态」\n现在的问题是：静态站稳了之后还写不写长文\n\n## 记账工具（还在走）\n- 2026-07-22 「我觉得这个记账工具先做导出功能最重要，别附和直接说风险」\n')
        w('noticed.md', '## 2026-06 ~ 2026-07\n\n**嘴上说先整理笔记，精力全花在了改博客和记账工具上**\n- 2026-06-05 你说「我打算下周把读书笔记整理完，说人话先给结论」\n- 2026-07-22 你说「我觉得这个记账工具先做导出功能最重要，别附和直接说风险」\n这中间隔了一个多月，笔记这事还打算接着做吗？\n')
        w('ai-eyes.md', '## 在这里，你是什么样\n\n### claude-code：用来拍板和较真的搭档\n主要在干：定边界和挑刺。\n怎么说话：长句直给，错了当场喊停。\n代表原话：「不对，你理解错了，我没让你把评论区删掉，说人话」（2026-06-18）\n\n### codex：开局起骨架的帮手\n主要在干：架构重做。\n怎么说话：先抛目标再要求直给。\n代表原话：「我决定把博客架构彻底重做一遍，说人话别绕弯子」（2026-06-02）\n\n## AI 也看错过你\n「从你的提问看，你特别在意先给结论和少废话，我刚才把评论区逻辑误删了。」（2026-06-18，claude-code）\n「不对，你理解错了，我没让你把评论区删掉，说人话」（2026-06-18）\n「看得出来你习惯把大改动拆成清晰阶段推进，先给最小验证方案。」（2026-06-05，codex）\n「我打算下周把读书笔记整理完，说人话先给结论」（2026-06-05）\n')
        w('timeline.md', '## 本期对账\n- 7 月把精力从博客切到了记账工具。\n\n### 折腾博客（2026-06）\n「我决定把博客架构彻底重做一遍，说人话别绕弯子」（2026-06-02）\n\n### 切向记账工具（2026-07）\n「我觉得这个记账工具先做导出功能最重要，别附和直接说风险」（2026-07-22）\n')
        w('note.md', '这两个月你最明显的变化是果断砍枝蔓。\n\n「我决定把博客架构彻底重做一遍，说人话别绕弯子」（2026-06-02）\n「还是算了不做了，博客评论区先砍掉，保持纯静态」（2026-07-10）\n')
        json.dump({
            'group_chat': [
                {'kind': 'sys', 'text': 'Claude Code 邀请 Codex、Cursor 加入了群聊'},
                {'kind': 'ai', 'agent': 'Claude Code', 'text': 'ta 一嫌啰嗦就喊“说人话”', 'fact': '共说过 3 次「说人话」'},
                {'kind': 'me', 'text': '说人话', 'fact': '你的高频口头禅'},
            ],
            'agent_bubbles': {
                'claude-code': [{'d': '2026-07-22', 't': '我觉得这个记账工具先做导出功能最重要，别附和直接说风险'}],
            },
            'mirror_quotes': [
                {'d': '2026-06-02', 't': '我决定把博客架构彻底重做一遍，说人话别绕弯子', 'a': 'codex', 'zone': 'think'},
            ],
            'day_highlights': {
                '2026-07-10': '还是算了不做了，博客评论区先砍掉，保持纯静态',
            },
        }, open(os.path.join(prof, 'eyes_script.json'), 'w', encoding='utf-8'), ensure_ascii=False)

        self._step('render.py', ['all'])
        idx_html = open(os.path.join(self.root, 'products', 'html', 'index.html'), encoding='utf-8').read()
        eyes_html = open(os.path.join(self.root, 'products', 'html', 'ai-eyes.html'), encoding='utf-8').read()

        # 验证关键修复项全部生效
        self.assertIn('回到你说过的话。', idx_html)
        self.assertNotIn('回到我说过的话', idx_html)
        self.assertIn('用来拍板和较真的搭档', idx_html)       # ### 工具名：称呼 被排行条正确提取
        self.assertIn('主要用来', idx_html)                     # 主要在干 字段正确识别
        self.assertIn('在这里怎么说话', idx_html)               # 怎么说话 字段正确识别
        self.assertIn('q-eyebrow', idx_html)                    # noticed.md 引文已卡片化
        self.assertIn('先给最小验证方案', idx_html)              # 同一小节第二组纠错/对照不再静默丢失
        self.assertIn('ta 一嫌啰嗦就喊“说人话”', eyes_html)     # 定制群聊剧本已注入沉浸页

        # 严格模式自检必须退出 0
        self._step('self_check.py', ['--strict'])

    def test_real_world_noise_and_display_name_matching(self):
        """回归真实语料踩出的 3 个坑：粘贴占位符/自动转派过滤、跨工具路径归一化、多词展示名工具匹配。"""
        sys.path.insert(0, SCRIPTS)
        import _common as common
        import extract_all
        import render

        # 1. 粘贴占位符、系统转派消息与 T3 Code 外壳剥离
        self.assertIsNone(extract_all.clean('[Pasted text #1 +42 lines]'))
        self.assertIsNone(extract_all.clean('Delegated task node:xxx [completed]: summary'))
        self.assertEqual(
            extract_all.clean('<t3_code_instructions>rules</t3_code_instructions><user_request>真正的问题</user_request>'),
            '真正的问题',
        )
        self.assertTrue(common.is_paste_or_code('看下这个 [Pasted text #2 +10 lines]'))

        # 2. 盘符编码路径与普通路径归并为同一项目 topic
        self.assertEqual(common.topic({'proj': 'E--agent-blue-skillhub'}), 'blue-skillhub')
        self.assertEqual(common.topic({'proj': r'E:\agent\blue-skillhub'}), 'blue-skillhub')

        # 3. 带空格的展示名（DeepSeek Harness / Claude Code）正确解析到内部 agent id
        self.assertEqual(render._resolve_agent_id('DeepSeek Harness'), 'dsh')
        self.assertEqual(render._resolve_agent_id('Claude Code'), 'claude-code')
        self.assertEqual(render._resolve_agent_id('DSH'), 'dsh')


if __name__ == '__main__':
    unittest.main()
