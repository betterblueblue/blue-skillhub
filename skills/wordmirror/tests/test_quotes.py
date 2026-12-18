# -*- coding: utf-8 -*-
"""严格引文可追溯性回归测试：覆盖直接匹配、±1天时区容差、日期错误拦截、省略号篡改拦截、
多种前缀格式（含“你说”和空格）、AI 来源校验、以及 eyes_script.json 剧本校验。"""
import json
import os
import shutil
import sys
import tempfile
import unittest

SKILL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(SKILL, 'scripts'))

import check_quotes


def write_jsonl(path, rows):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'w', encoding='utf-8') as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + '\n')


class QuotesTest(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix='wm-quote-')
        data = os.path.join(self.root, 'data')
        write_jsonl(os.path.join(data, 'corpus_dedup.jsonl'), [
            {'agent': 'codex', 'date': '2026-07-02', 'proj': 'a', 'sid': 's', 'msg': '我决定把整个项目彻底重做一遍'},
        ])
        write_jsonl(os.path.join(data, 'ai_messages.jsonl'), [
            {'agent': 'codex', 'date': '2026-08-01', 'proj': 'a', 'sid': 's', 'msg': '从你的提问看，你这周更看重架构清晰'},
        ])
        self.data = data
        self.products = os.path.join(self.root, 'products')
        os.makedirs(self.products, exist_ok=True)

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _write_report(self, text, name='portrait.md'):
        p = os.path.join(self.data, 'profile', name)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(text)
        return p

    def test_all_valid_formats_pass(self):
        self._write_report(
            '「我决定把整个项目彻底重做一遍」（2026-07-02）\n'
            '- 2026-07-02「我决定把整个项目彻底重做一遍」\n'
            '- 2026-07-02 「我决定把整个项目彻底重做一遍」\n'
            '- 2026-07-02 你说「我决定把整个项目彻底重做一遍」\n'
            '「从你的提问看，你这周更看重架构清晰」（2026-08-01，codex）\n'
        )
        stats = {}
        v = check_quotes.check_quotes(self.data, self.products, stats=stats)
        self.assertEqual(v, [])
        self.assertEqual(stats['checked'], 5)
        self.assertEqual(stats['verified'], 5)

    def test_fabricated_prefix_with_ni_shuo_is_caught(self):
        """修复旧漏检：`- YYYY-MM-DD 你说「编造句」` 必须被捕获。"""
        self._write_report('- 2026-07-02 你说「这句完全是我瞎编出来的」\n', name='noticed.md')
        v = check_quotes.check_quotes(self.data, self.products)
        self.assertEqual(len(v), 1)
        self.assertIn('未在用户语料中找到', v[0][3])

    def test_date_mismatch_is_flagged_and_strict_zero_tolerance(self):
        """strict_date=True（--strict）日期零容差，差 1 天就拦；非严格模式允许 ±1 天时区容差。"""
        self._write_report('「我决定把整个项目彻底重做一遍」（2026-07-03）\n')
        # 严格模式：差 1 天直接报错
        stats_strict = {}
        v_strict = check_quotes.check_quotes(self.data, self.products, stats=stats_strict, strict_date=True)
        self.assertEqual(len(v_strict), 1)
        self.assertEqual(stats_strict['date_mismatch'], 1)

        # 非严格模式：差 1 天放行
        self.assertEqual(check_quotes.check_quotes(self.data, self.products, strict_date=False), [])

        # 差 38 天：无论严格与否都报错
        self._write_report('「我决定把整个项目彻底重做一遍」（2026-08-09）\n')
        stats = {}
        v = check_quotes.check_quotes(self.data, self.products, stats=stats, strict_date=False)
        self.assertEqual(len(v), 1)
        self.assertEqual(stats['date_mismatch'], 1)
        self.assertIn('日期', v[0][3])

    def test_eyes_script_agent_attribution_and_ledgers_checked(self):
        """校验 eyes_script 气泡的工具归属、promises.jsonl ref 与 insights.jsonl evidence。"""
        p = os.path.join(self.data, 'profile', 'eyes_script.json')
        os.makedirs(os.path.dirname(p), exist_ok=True)
        json.dump({
            'agent_bubbles': {
                'cursor': [{'d': '2026-07-02', 't': '我决定把整个项目彻底重做一遍'}],  # 原话属 codex，不属 cursor
            },
        }, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        write_jsonl(os.path.join(self.data, 'promises.jsonl'), [
            {'date': '2026-07-02', 'text': '重做项目', 'status': 'open', 'ref': '这句承诺原话是编造的'},
        ])
        write_jsonl(os.path.join(self.data, 'profile', 'insights.jsonl'), [
            {'id': 'gap-1', 'type': 'say_do', 'fact': '测试', 'status': 'active',
             'evidence': [{'date': '2026-07-02', 'msg': '这句跨期照见证据也是编造的', 'src': 'corpus'}]},
        ])
        stats = {}
        v = check_quotes.check_quotes(self.data, self.products, stats=stats, strict_date=True)
        self.assertEqual(len(v), 3)
        self.assertEqual(stats['agent_mismatch'], 1)

    def test_truncated_quote_requires_all_fragments_in_order(self):
        """真省略号截断通过；前半真 + 后半编必须拦截。"""
        self._write_report('「我决定把整个…彻底重做一遍」（2026-07-02）\n')
        self.assertEqual(check_quotes.check_quotes(self.data, self.products), [])

        self._write_report('「我决定把整个…明天准备去爬山」（2026-07-02）\n')
        v = check_quotes.check_quotes(self.data, self.products)
        self.assertEqual(len(v), 1)

    def test_eyes_script_quotes_are_checked(self):
        """沉浸页剧本 eyes_script.json 中的编造气泡会被拦截。"""
        p = os.path.join(self.data, 'profile', 'eyes_script.json')
        os.makedirs(os.path.dirname(p), exist_ok=True)
        json.dump({
            'agent_bubbles': {
                'codex': [
                    {'d': '2026-07-02', 't': '我决定把整个项目彻底重做一遍'},
                    {'d': '2026-07-02', 't': '这句气泡是剧本硬编的'},
                ]
            },
            'day_highlights': {
                '2026-07-02': '我决定把整个项目彻底重做一遍',
            },
        }, open(p, 'w', encoding='utf-8'), ensure_ascii=False)
        v = check_quotes.check_quotes(self.data, self.products)
        self.assertEqual(len(v), 1)
        self.assertIn('agent_bubbles.codex', str(v[0][1]))

    def test_ai_quote_without_tool_is_checked_against_user(self):
        self._write_report('「从你的提问看，你这周更看重架构清晰」（2026-08-01）\n')
        v = check_quotes.check_quotes(self.data, self.products)
        self.assertEqual(len(v), 1)

    def test_initialization_is_not_a_tool_but_ref_and_date_are_checked(self):
        path = os.path.join(self.data, 'promises.jsonl')
        row = dict(agent='initialization', date='2026-07-02', ref='我决定把整个项目彻底重做一遍', status='open')
        write_jsonl(path, [row])
        self.assertEqual(check_quotes.check_quotes(self.data, self.products), [])
        write_jsonl(path, [dict(row, date='2026-07-05'), dict(row, ref='这是虚构的承诺原话')])
        self.assertEqual(len(check_quotes.check_quotes(self.data, self.products)), 2)

    def test_plain_text_not_flagged(self):
        self._write_report('你最近在忙一个项目，决定把 "重做" 这件事提上日程。\n')
        self.assertEqual(check_quotes.check_quotes(self.data, self.products), [])


if __name__ == '__main__':
    unittest.main()
