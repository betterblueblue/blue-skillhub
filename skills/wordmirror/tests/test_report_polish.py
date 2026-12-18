"""只用临时目录里的模拟报告，核对点题、原话、事项和记忆卡。"""
import os
import re

import pytest

from .test_v3_reliability import box, dump, jsonl, rows, run
from .test_v2_web_e2e import day, seed_report


TITLE = '你把复核交给了工具，这周打算自己盯哪件？'
CHAT = ('工具', '资料', '可以', '按你选的纸张来吧', '你先试印一页吧', '那就用浅色封面吧',
        '你看哪张合适', '你先校稿吧', '先休息了，明早再看', '还有几处配色想调整',
        '更想试试横版', '现在画的是封面', '想通过样张看看效果')
NOISE_PROJECTS = (*CHAT, 'demo-note', 'sample-draft')


def sample(box):
    report = seed_report(box)
    parts = report['sections']
    quote = f'- {day(6)} 你说「我想做星环手册」（antigravity，u_demo0001）'
    parts['note'] = f'# 给现在的你\n\n**{TITLE}**\n{quote}\n先做一版。\n还要再印吗？'
    parts['noticed'] = f'**页数变了**\n{quote}\n- {day(4)} 你说「星环手册改用单页展示」(pi, u_two)\n改成了一页。'
    parts['portrait'] += ('\n## 跟你合作最顺的方式\n（规矩的详细版在《跟你合作的规矩》。）\n'
                          f'- 方向你拍板，专业归 AI——「我想做星环手册」（{day(6)}，pi，u_one）。')
    parts['habits'] += ('\n## 说话规矩\n'
                        f'- 讨论架构别直接改代码——「我想做星环手册」（{day(6)}, codex, u_one)。\n'
                        f'- “说人话”是硬要求，不是建议——「我想做星环手册」（{day(6)}，pi、u_one）。')
    parts['ai_eyes'] = f'## 在这里，你是什么样\n### Codex：画图\n代表原话：「我想做星环手册」（{day(6)}, codex, u_one)'
    text = (f'四月你说「我想做星环手册」（{day(6)}，codex，u_one）；三个月后你换了一句：'
            f'「星环手册改用单页展示」（{day(4)}，pi，u_two）。')
    parts['timeline'] = ('## 本期对账\n已经试印了一页。\n' + ''.join(
        f'### 阶段{i}（{day(10-i)[:7]}）\n画第{i}张。\n' for i in range(1, 11)) +
        f'## 以前的你，后来的你\n{text}\n## 原来这两句话有关\n{text}')
    dump(box.data / 'report_evidence.json', report)
    return text.replace('，u_one', '').replace('，u_two', '')


def test_report_prose_and_cards(box):
    import _memory
    import render
    text = sample(box)
    home = box.data.parent
    report = render.report_view(home)
    note = report['note']
    assert note['title'] == TITLE and note['body'] == '先做一版。' and note['question'] == '还要再印吗？'
    assert note['quotes'] == [dict(date=day(6), tool='antigravity', text='我想做星环手册')]
    assert render._note('# 给现在的你\n第一句。第二句。')['title'] == '第一句。'
    assert render._note('# 给现在的你\n第一句。第二句。')['body'] == '第二句。'
    assert render._without_ids('甲（u_one）乙（pi、u_two）') == '甲乙（pi）'
    item, = report['noticed']
    assert item['commentary'] == '改成了一页。' and len(item['quotes']) == 2
    assert report['ai_eyes']['cards'][0]['quotes'][0]['tool'] == 'codex'
    for key in ('before_after', 'linked'):
        item, = report['timeline'][key]
        assert item['commentary'] == text and len(item['quotes']) == 2
    scenes = _memory.get_memory_view(home)['scenes']
    for scene, expected in [('general', '专业归 AI。'), ('coding', '别直接改代码。'), ('writing', '不是建议。')]:
        content = '\n'.join(card['text'] for card in scenes[scene])
        assert expected in content and not re.search(r'详细版在|——。|u_\w+', content)


def test_report_window_and_noise(box):
    import _desk
    import _chronicle
    report = seed_report(box)
    home = box.data.parent
    assert all(_desk.bad_title(t) for t in CHAT)
    assert not _desk._short('不重写架构') and not _desk._short('暂时不重构页面')
    report['sections']['lines'] += (f'\n## 制图练习 · 还在走\n- {day(1)} 正在练手绘图\n'
                                    f'## 展板制作 · 已经收线\n- {day(80)} 整理资料\n- {day(5)} 展板已完成')
    report['claims'].append(dict(section='lines', text='整理星空底图', date=day(1), tool='pi',
                                 claim_id='c-002', msg_ids=['u_new']))
    dump(box.data / 'report_evidence.json', report)
    jsonl(box.data / 'promises.jsonl', [dict(status='open', date=day(2), text='寄出新样书'),
                                        dict(status='open', date=day(110), text='过期样书')])
    path = box.data / 'user_messages.jsonl'
    data = rows(path) + [dict(msg_id='u_new', date=day(1), msg='底图已经做好', agent='pi')]
    for i, title in enumerate((*NOISE_PROJECTS, '星盘设计')):
        for j, msg in enumerate(('想做设计草稿', '已经画好了，正在上色')):
            data.append(dict(msg_id=f'noise-{i}-{j}', date=day(1+j), agent='pi', msg=msg, proj=title))
    jsonl(path, data)
    view = _desk.build_desk_data(home, '90d', include_offline_snapshots=True)
    def cards(v):
        return {o['title']: o for k in ('shipped_objects', 'unshipped_objects', 'overflow_objects') for o in v[k]}
    all_items = cards(view)
    assert {'星环手册', '制图练习', '展板制作', '整理星空底图', '寄出新样书', '星盘设计'} <= all_items.keys()
    assert all_items['展板制作']['kind'] == 'shipped' and all_items['展板制作']['prep_count'] == 1
    assert all_items['制图练习']['progress_count'] == 1 and not all_items['制图练习']['sources']
    assert '过期样书' not in all_items and '过期样书' in cards(view['offline_snapshots']['all'])
    assert cards(view['offline_snapshots']['7d'])['展板制作']['prep_count'] == 0
    old = cards(_desk.build_desk_data(home, date_from=day(80), date_to=day(75)))
    assert old['展板制作']['kind'] == 'unshipped' and '星环手册' not in old
    assert '星环手册' not in cards(_desk.build_desk_data(home, date_from=day(1), date_to=day(0)))
    stories = _chronicle.get_chronicle_view(home)['stories']
    assert stories[0]['source'] == 'report'
    assert not set(NOISE_PROJECTS) & (all_items.keys() | {s['title'] for s in stories})


@pytest.mark.skipif(os.getenv('WORDMIRROR_TEST_WEB') != '1', reason='设置 WORDMIRROR_TEST_WEB=1 启用真实浏览器')
def test_polished_page(box):
    from playwright.sync_api import sync_playwright, expect
    text = sample(box)
    run('render', 'desk')
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(reduced_motion='reduce')
        page.goto((box.html / 'desk.html').as_uri())
        expect(page.locator('.noteStrip span')).to_have_text(TITLE)
        page.locator('.noteStrip button').click()
        expect(page.locator('.notebook [role=tabpanel] h2')).to_have_text(TITLE)
        page.keyboard.press('Escape')
        page.locator('#action').click()
        expect(page.locator('.shelf:not(.unfinished) .piece b').first).to_have_text('星环手册')
        page.locator('[data-act=memory]').first.click()
        for tab, expected in [('编程偏好', '讨论架构别直接改代码。'), ('写作风格', '不是建议。')]:
            page.get_by_role('tab', name=tab).click()
            expect(page.locator('#memory [role=tabpanel]')).to_contain_text(expected)
            assert not re.search(r'——。|u_\w+', page.locator('#memory').inner_text())
        page.keyboard.press('Escape')
        page.get_by_role('tab', name='复盘', exact=True).click()
        page.get_by_role('button', name='这几个月时间轴').click()
        expect(page.locator('.months .event')).to_have_count(10)
        for title in ('本期对账', '已经试印了一页。', '画第10张。', text):
            expect(page.locator('.months')).to_contain_text(title)
        assert page.locator('.months').evaluate('el => getComputedStyle(el).display !== "none" && el.scrollWidth <= el.clientWidth')
        browser.close()
