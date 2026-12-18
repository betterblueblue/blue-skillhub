"""只在临时目录中启动真实 wm open，同时检查本机和离线双态页。"""
import datetime as dt
import os
import re
import subprocess
import sys
from contextlib import contextmanager
from urllib.parse import urlsplit

import pytest

from .test_v3_reliability import SCRIPTS, box, dump, jsonl, rows, run, write
from .test_v5_desk import desk_constants, running_server, http_request

TABS = ['来龙去脉', '观点变化', '有效做法', '搁置想法', 'AI 视角', '阶段来信']
OLD = '干活 照镜 完整事脉 今昔对答 成功配方 想法坟场 群聊剧场 镜中来信 开新坑 查旧账 落盘 收口 闭环 snapshot msg_id'.split() + ['蓝 2']


def day(n):
    return (dt.date.today() - dt.timedelta(days=n)).isoformat()


def seed(box):
    import _memory
    notes = []
    for project, start, texts in [
        ('orbit', 6, ['我想做星环手册', '星环手册卡住了', '星环手册改用单页展示', '星环手册已经做出了样稿', '星环手册已经发布了']),
        ('forest', 108, ['想做一本树木图册', '树木图册先放着', '树木图册还没进展']),
        ('notes', 3, ['我打算整理资料，编写新笔记', '新笔记正在推进了']),
    ]:
        for i, text in enumerate(texts):
            notes.append(dict(date=day(start-i), agent=['codex', 'cursor', 'pi', 'claude-code'][i % 4],
                              msg=text, msg_id=f'{project}-{i}', proj=project, sid=project, seq=i, role='user'))
    jsonl(box.data / 'user_messages.jsonl', notes)
    write(box.data / 'privacy/redact.txt', '虚构星砂')
    write(box.data / 'layers/public.md', '- 欢迎交流绘图方法。')
    write(box.data / 'layers/private.md', '- 只在私人卡出现。')
    dump(box.profile / 'eyes_script.json', {'group_chat': [dict(agent='codex', text='虚构星砂，先用一页试试。',
                                                               safe_share_text='只用一页试试，虚构星砂。')]})
    _memory.save_letter(box.data.parent, '这个月的进展', day(0), '你说：星环手册已经发布了。你更喜欢一页的版本。',
                        [dict(quote='星环手册已经发布了', msg_id='orbit-4')])


def seed_report(box):
    seed(box)
    first, next_day, last = day(6), day(4), day(2)
    intro = f'- {first} 你说「我想做星环手册」\n- {next_day} 你说「星环手册改用单页展示」'
    finish = f'「星环手册已经发布了」（{last}）'
    start = day(108)
    sections = dict(
        note=f'# 一本手册，最后只剩一页\n{intro}\n你保留了最想画的那一张。 c-001 u_sample\n还想补哪颗星？',
        portrait='## 一句话\n你把星空画进了一张纸。\n## 基本情况\n你在整理图册。\n'
                 f'## 你的脾气与红线\n不要替你加页。{finish}\n## 跟你合作最顺的方式\n先看一页样稿。\n'
                 '## 这版改了上一版什么\n上回把单页记成了整本。',
        habits=f'## 怎么跟你说话\n1. **别先印整本**——「星环手册改用单页展示」（{next_day}）\n'
               '## 你常说的词\n|常说词|次数（跨天数）|信号|\n|---|---|---|\n|星环手册|5 次 / 5 天|准备改稿|\n'
               '## 跟你搭伙的节奏\n每次只看一张图。',
        lines=f'## 星环手册 · 已经收线\n{intro}\n- {day(3)} 开始试印样稿\n- {last} 「星环手册已经发布了」\n'
              f'现在的问题是：还要再版吗？\n## 树木图册 · 没了下文\n- {start} 「想做一本树木图册」',
        noticed=f'**从一本书到一张纸**\n{intro}\n这次改了页数。你想保留哪部分？',
        timeline=f'## 本期对账\n这次印了单页。\n### 画树（{start[:7]} ~ {day(40)[:7]}）\n先画了树。\n'
                 f'### 画星（{day(1)[:7]}）\n{finish}\n## 以前的你，后来的你\n{intro}\n你还想印几本？\n'
                 f'## 原来这两句话有关\n- {first} 「我想做星环手册」\n{finish}\n你改了哪一步？',
        ai_eyes='## 在这里，你是什么样\n### Codex：陪你画星星的人\n主要在干：画图\n怎么说话：一句一件事\n'
                f'代表原话：{finish}\n### Pi：你的校对搭档\n一起看样稿。\n## 换了 AI，你也换了一种说法\n{intro}\n'
                f'## 不同 AI 都看见了这一点\n你会先画一张图。\n## AI 这样看你\n「你喜欢星星」（{last}，Pi）\n'
                f'## AI 也看错过你\n「你要印一本书」（{next_day}，Pi）\n「星环手册改用单页展示」（{next_day}）\n'
                '## 现在，AI 应该这样认识你\n先问你想印几页。',
    )
    report = dict(version=2, updated_at=day(0), sections=sections,
                  claims=[dict(claim_id='c-001', section='lines', text='星环手册', tool='Codex', date=first,
                               msg_ids=['orbit-0', 'orbit-2', 'orbit-4'])],
                  ai_perspectives=dict(tool_profiles=[], dialogues=[
                      dict(speaker='Codex' if i % 2 else 'Pi', text=f'第 {i + 1} 句，先试一页。',
                           msg_ids=['orbit-2'], safe_share_text='先试一页。') for i in range(12)]))
    dump(box.data / 'report_evidence.json', report)
    jsonl(box.data / 'promises.jsonl', [dict(status='open', date=start, text='寄出星图', proj='星空',
                                           ref='想做一本树木图册')])
    jsonl(box.profile / 'insights.jsonl', [dict(status='active', fact='从卡住到发布', question='哪一步帮到了你？',
                                               evidence=[dict(date=day(5), quote='星环手册卡住了'),
                                                         dict(date=last, quote='星环手册已经发布了')])])
    return report


def check_file(html):
    data, runtime = desk_constants(html)
    assert runtime == {'mode': 'static'}
    assert 'search_samples' not in data
    assert 'data-act="search"' not in html and '搜原话' not in html
    assert all(term not in html for term in OLD + ['X-WM-Token', '虚构星砂', 'user_messages.jsonl', '"token"'])
    assert "connect-src 'none'" in html and "script-src-attr 'none'" in html
    assert not re.search(r'''(?:src|href|url\()\s*=?["']?https?://''', html, re.I)
    assert set(data['periods']) >= {'7d', 'month', '90d', 'year', 'all'}
    assert set(data['chronicle']) >= {'stories', 'recipes', 'viewpoint_shifts', 'shelved_ideas'}
    assert set(data['memory']['scenes']) == {'general', 'coding', 'writing', 'public'}
    assert '私人卡' not in str(data['memory']['scenes']['public'])
    return data


def test_assembly_and_export(box):
    seed(box)
    import _chronicle
    home = box.data.parent
    # 私人卡会先遮掉类似路径的斜杠，改用保留原文的事项总结测组装器。
    story = next(s for s in _chronicle.get_chronicle_view(home)['stories'] if s['title'] == 'orbit')
    _chronicle.apply_correction(home, dict(action='edit_summary', op_id='escape', story_id=story['story_id'],
                                           summary='</script><script>window.injected=true</script> {{SCRIPT}} &'))
    run('render', 'all')
    page = (box.html / 'desk.html').read_text(encoding='utf-8')
    assert page.count('</script>') == 1 and r'\u003c/script\u003e' in page and '{{SCRIPT}}' in page
    data = check_file(page)
    assert all(data['chronicle'][k] for k in ('stories', 'recipes', 'viewpoint_shifts', 'shelved_ideas'))
    assert '已脱敏' in data['perspectives']['dialogues'][0]['safe_share_text']
    assert len(data['letters']) == 1
    out = box.project / 'copy.html'
    run('render', 'desk', '--standalone', '--output', out)
    check_file(out.read_text(encoding='utf-8'))
    with running_server(box) as srv:
        result = http_request(srv.port, 'GET', f'/api/export?from={day(5)}&to={day(1)}')
        assert result.status == 200 and srv.token not in result.text
        assert check_file(result.text)['range'] == 'custom'


def test_empty_and_bounded_offline_page(box):
    run('render', 'desk')
    target = box.html / 'desk.html'
    data = check_file(target.read_text(encoding='utf-8'))
    assert not data['chronicle']['stories'] and not data['letters']
    jsonl(box.data / 'user_messages.jsonl', [dict(msg=f'第{i}份星图资料', date=day(1), agent='pi',
                                                  proj='orbit', msg_id=f'row-{i}') for i in range(500)])
    run('render', 'desk')
    data = check_file(target.read_text(encoding='utf-8'))
    assert len(data['chronicle']['stories'][0]['nodes']) == 20
    assert '第207份星图资料' not in str(data)


@contextmanager
def opened(box):
    with subprocess.Popen([sys.executable, str(SCRIPTS / 'wm.py'), 'open', '--no-browser'],
                          cwd=box.project, stdout=subprocess.PIPE, encoding='utf-8') as proc:
        try:
            line = proc.stdout.readline()
            match = re.search(r'http://127\.0\.0\.1:\d+/', line)
            assert match, line
            yield match[0]
        finally:
            proc.terminate()
            proc.wait(timeout=10)


@pytest.mark.skipif(os.getenv('WORDMIRROR_TEST_WEB') != '1', reason='设置 WORDMIRROR_TEST_WEB=1 启用真实浏览器')
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_web(box, width, height):
    from playwright.sync_api import sync_playwright, expect
    seed(box)
    with opened(box) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width': width, 'height': height},
                                reduced_motion='reduce' if width < 500 else 'no-preference')
        page.set_default_timeout(6000)
        errors, requests = [], []
        page.on('console', lambda m: errors.append(m.text))
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('request', lambda r: requests.append(r.url))

        def act(key):
            page.locator(f'[data-act="{key}"]').first.click()

        def button(name):
            page.get_by_role('button', name=name, exact=True).first.click()

        def tab(name):
            page.get_by_role('tab', name=name, exact=True).click()

        def layout():
            assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
            assert page.evaluate('getComputedStyle(document.documentElement).getPropertyValue("--blue").trim().toLowerCase()') == '#1440db'
            assert not errors, errors

        def preview():
            with page.expect_event('download') as event:
                button('生成分享图')
                img = page.locator('dialog[open] img.preview')
                expect(img).to_be_visible()
                assert img.evaluate('async img=>{await img.decode();return img.naturalWidth>600 && img.naturalHeight>img.naturalWidth}')
                assert '虚构星砂' not in img.get_attribute('alt') and '只用一页' in img.get_attribute('alt')
                button('确认没问题，保存 PNG')
            assert event.value.path().read_bytes().startswith(b'\x89PNG')
            page.keyboard.press('Escape')

        page.goto(url)
        layout()
        assert not (box.data / 'chronicle_state.json').exists()
        act('range')
        page.fill('#start', day(1))
        page.fill('#end', day(5))
        button('应用日期区间')
        expect(page.locator('.notice')).to_contain_text('开始日期不能晚于结束日期')
        page.fill('#start', day(5))
        page.fill('#end', day(1))
        button('应用日期区间')
        expect(page.locator('#num')).to_have_text('6')
        assert any('/api/desk?from=' in r and '&to=' in r for r in requests)
        page.click('#action')
        piece = page.locator('.shelf:not(.unfinished) .piece').first
        piece.click()
        button('展开前后文')
        expect(page.locator('.context .target mark')).to_be_visible()
        button('修改总结')
        page.fill('#summary', '先试单页')
        button('记住更正')
        expect(piece).to_contain_text('先试单页')
        button('撤销')
        expect(piece).not_to_contain_text('先试单页')
        piece.click()
        button('移出结果')
        expect(page.locator('#num')).to_have_text('0')
        page.reload()
        page.click('#action')
        expect(page.locator('#film')).to_be_hidden()
        expect(page.locator('#num')).to_have_text('0')
        assert not piece.count()
        layout()
        # 恢复完成事项后，做法页才有正反两组经历。
        import _chronicle
        rules = _chronicle.load_overrides(box.data)
        _chronicle.undo_correction(box.data.parent, rules['ops'][-1]['op_id'])
        page.reload()
        page.keyboard.press('/')
        expect(page.locator('dialog[open], [data-act=search]')).to_have_count(0)
        expect(page.locator('header')).not_to_contain_text('搜原话')
        act('memory')
        for name in ['通用习惯', '编程偏好', '写作风格', '公开名片']:
            tab(name)
            if name == '编程偏好':
                act('addMemory')
                page.fill('#entry', '先测一例')
                button('保存修改')
                expect(page.locator('.memory')).to_contain_text('先测一例')
                act('cut')
                expect(page.locator('.memory .crossed')).to_have_count(1)
        expect(page.locator('.lock')).to_contain_text('独立只读名片')
        expect(page.locator('.memory input')).to_be_disabled()
        assert not page.locator('#memory [data-act=edit]').count()
        button('复制所选内容')
        expect(page.locator('.md')).to_contain_text('欢迎交流绘图方法')
        assert '私人卡' not in page.locator('.md').inner_text()
        page.keyboard.press('Escape')
        page.keyboard.press('Escape')
        tab('复盘')
        expect(page.locator('#mirror [role=tab]')).to_have_text(TABS)
        button('orbit')
        expect(page.locator('.step')).to_have_text(['起念', '停滞', '转折', '推进', '完成'])
        button('看原话')
        expect(page.locator('.context mark')).to_be_visible()
        page.keyboard.press('Escape')
        button('移出此事')
        expect(page.locator('.step')).to_have_count(4)
        button('撤销')
        expect(page.locator('.step')).to_have_count(5)
        layout()
        tab('观点变化')
        expect(page.locator('.turnpoint')).to_be_visible()
        button('看前后文')
        expect(page.locator('.target')).to_be_visible()
        page.keyboard.press('Escape')
        layout()
        tab('有效做法')
        button('这条不准')
        expect(page.locator('.rule .crossed')).to_have_count(1)
        button('确认有效')
        expect(page.locator('.rule .state').first).to_have_attribute('aria-pressed', 'true')
        act('jump')
        expect(page.locator('.chron h1')).to_have_text('orbit')
        tab('搁置想法')
        button('转入当前计划')
        page.fill('#step', '画一棵树')
        page.fill('#proof', '写出树木名称')
        button('确认加入当前计划')
        expect(page.locator('.grave .seal')).to_have_text('已重拾')
        tab('行动')
        expect(page.locator('[data-act=plans] em')).to_have_text('1')
        assert rows(box.data / 'bets.jsonl')[0]['first_ship'] == '画一棵树'
        tab('复盘')
        tab('AI 视角')
        expect(page.locator('.avatar').first).to_be_visible()
        layout()
        preview()
        tab('阶段来信')
        act('anchor')
        expect(page.locator('.target mark')).to_have_text('星环手册已经发布了')
        page.keyboard.press('Escape')
        button('对这句判断记下我的看法')
        page.fill('#response', '只在这次试验中成立。')
        button('划线并保存')
        expect(page.locator('.reply')).to_contain_text('只在这次试验中成立。')
        button('移出信箱')
        expect(page.locator('.post')).to_have_count(0)
        button('撤销')
        expect(page.locator('.post')).to_have_count(1)
        assert not (box.data / 'chronicle_state.json').exists()
        act('sync')
        button('立即同步变动')
        expect(page.locator('#feedback')).to_contain_text('未变动')
        assert (box.data / 'chronicle_state.json').is_file()
        page.keyboard.press('Escape')
        layout()
        assert all(r.startswith((url, 'data:', 'blob:')) for r in requests), requests
        html = page.request.get(url+'api/export').text()
        assert page.evaluate('DESK_RUNTIME.headers["X-WM-Token"]') not in html
        check_file(html)
        offline = box.project / 'desk.html'
        write(offline, html)
        requests.clear()
        page.goto(offline.as_uri())
        act('range')
        button('全部')
        page.click('#action')
        expect(page.locator('#film')).to_be_hidden()
        act('memory')
        tab('公开名片')
        button('下载打码文本')
        with page.expect_download() as event:
            button('确认下载 .md')
        text = event.value.path().read_text(encoding='utf-8')
        assert '欢迎交流绘图方法' in text and '私人卡' not in text
        page.keyboard.press('Escape')
        page.keyboard.press('Escape')
        tab('复盘')
        for name in TABS:
            tab(name)
            expect(page.locator('#mirror [role=tabpanel]')).not_to_be_empty()
            layout()
            if name == 'AI 视角':
                preview()
        assert all(urlsplit(r).scheme in ('file', 'data', 'blob') for r in requests), requests
        assert not errors
        browser.close()


@pytest.mark.skipif(os.getenv('WORDMIRROR_TEST_WEB') != '1', reason='设置 WORDMIRROR_TEST_WEB=1 启用真实浏览器')
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_report_web(box, width, height):
    from playwright.sync_api import sync_playwright, expect
    report = seed_report(box)
    run('render', 'desk')
    offline = box.html / 'desk.html'
    assert check_file(offline.read_text(encoding='utf-8'))['report']['has_report']
    with opened(box) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport={'width': width, 'height': height}, reduced_motion='reduce')
        page.set_default_timeout(6000)
        errors, requests = [], []
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('request', lambda r: requests.append(r.url))

        def click(name, role='button'):
            page.get_by_role(role, name=name, exact=True).first.click()

        def check(selector, *parts):
            target = page.locator(selector)
            for text in parts:
                expect(target).to_contain_text(text)
            assert target.evaluate('el => el.scrollWidth <= el.clientWidth'), selector
            assert page.evaluate('document.documentElement.scrollWidth <= document.documentElement.clientWidth')
            assert not re.search(r'\b(?:u_\w+|c-\d+)\b|https?://|undefined|\[object Object\]', page.locator('body').inner_text())
            assert not errors, errors

        for live in (False, True):
            requests.clear()
            page.goto(url if live else offline.as_uri())
            check('.noteStrip', '一本手册，最后只剩一页')
            assert page.evaluate('''() => {
                const clip = document.querySelector('.binder').getBoundingClientRect();
                const note = document.querySelector('.noteStrip').getBoundingClientRect();
                return note.right < clip.left || note.top >= clip.bottom ||
                  document.querySelector('.noteStrip button').getBoundingClientRect().top >= clip.bottom;
            }''')
            if width == 1440:
                for selector in ('#film', '#action', '.tools'):
                    bounds = page.locator(selector).bounding_box()
                    assert bounds['y'] > 0 and bounds['y'] + bounds['height'] <= height, (selector, bounds)
            click('读短笺 · 看画像')
            check('dialog[open]', '还想补哪颗星？', day(6), '我想做星环手册')
            page.keyboard.press('ArrowRight')
            check('dialog[open]', '你把星空画进了一张纸', '不要替你加页', '上回把单页记成了整本')
            click('说话算数', 'tab')
            check('dialog[open]', '寄出星图', '星空', day(108))
            page.keyboard.press('Escape')
            click('复盘', 'tab')
            expect(page.locator('#mirror [role=tab]')).to_have_text(TABS)
            check('#mirror', '主线', '现在的问题是：还要再版吗？', '开始试印样稿', day(6))
            click('画像与短笺')
            check('dialog[open]', '一本手册，最后只剩一页')
            page.keyboard.press('Escape')
            click('这几个月时间轴')
            check('#mirror', '本期对账', '这次印了单页', '画树', '画星', day(108)[:7])
            click('核心主线')
            if live:
                click('修改总结')
                page.fill('#summary', '试印完了')
                click('记住更正')
                check('.chron', '试印完了')
                click('撤销')
                expect(page.locator('.chron')).not_to_contain_text('试印完了')
            click('观点变化', 'tab')
            check('#mirror', '从一本书到一张纸', '你想保留哪部分？', '从卡住到发布', '以前的你', '原来这两句话有关')
            click('有效做法', 'tab')
            check('#mirror', '别先印整本', day(4), '5 次 / 5 天', '准备改稿', '每次只看一张图')
            click('搁置想法', 'tab')
            check('#mirror', '树木图册', '寄出星图')
            click('AI 视角', 'tab')
            check('#mirror', '陪你画星星的人', '一句一件事', '换了 AI', '观察不是定论', '你要印一本书', '先问你想印几页')
            check('.correction', day(4), '星环手册改用单页展示')
            click('展开全部')
            expect(page.locator('.speech')).to_have_count(12)
            click('阶段来信', 'tab')
            check('#mirror', '这个月的进展', '你更喜欢一页的版本')
            if live:
                report['sections']['note'] = '# 新短笺\n刚寄出了样稿。'
                dump(box.data / 'report_evidence.json', report)
                page.locator('[data-act=sync]').click()
                click('立即同步变动')
                expect(page.locator('#feedback')).to_contain_text('未变动')
                page.keyboard.press('Escape')
                click('行动', 'tab')
                check('.noteStrip', '新短笺')
                assert requests.count(url + 'api/report') == 2, requests
                assert all(r.startswith((url, 'data:', 'blob:')) for r in requests), requests
            else:
                assert all(urlsplit(r).scheme in ('file', 'data', 'blob') for r in requests), requests
            assert not errors, errors
        browser.close()


@pytest.mark.skipif(os.getenv('WORDMIRROR_TEST_WEB') != '1', reason='设置 WORDMIRROR_TEST_WEB=1 启用真实浏览器')
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_live_edits_and_offline_copy(box, width, height):
    from playwright.sync_api import sync_playwright, expect
    from .test_report_milestones import golden
    golden(box)
    jsonl(box.data / 'promises.jsonl', [dict(date=day(130), text='寄出校样', status='open')])
    with opened(box) as url, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=width, height=height), reduced_motion='reduce')
        page.set_default_timeout(6000)
        requests, errors, writes = [], [], []
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('pageerror', lambda e: errors.append(str(e)))

        def capture(req):
            requests.append(req.url)
            if req.method == 'POST':
                writes.append((urlsplit(req.url).path, req.post_data_json))

        page.on('request', capture)

        def layout():
            assert not errors, errors
            assert page.evaluate('''() => [document.documentElement, ...document.querySelectorAll(
                'dialog[open], .amend, .tally, .faces, .candidate')].every(e => e.scrollWidth <= e.clientWidth)''')
            assert not re.search(r'\b(?:u_[\w-]+|m-\d+|op_id|target_id|undefined)\b', page.locator('body').inner_text())

        def click(name, role='button'):
            page.get_by_role(role, name=name, exact=True).first.click()

        def tab(name):
            click(name, 'tab')

        def save_form():
            layout()
            click('保存')
            expect(page.locator('.amend')).to_have_count(0)
            expect(page.locator('#toast')).to_contain_text('已保存')

        def public():
            page.click('[data-act=memory]')
            tab('公开名片')
            expect(page.locator('#memory')).to_contain_text('请先看样稿。')
            expect(page.locator('[data-act=draftCard]')).to_have_count(0)
            layout()
            page.keyboard.press('Escape')

        def check_saved(offline=False):
            page.click('#action')
            done = page.locator('.shelf:not(.unfinished) .piece')
            for name in ('星轨手册', '山川图册'):
                expect(done.filter(has_text=name)).to_contain_text('做成 1 件')
            done.filter(has_text='山川图册').click()
            expect(page.locator('.results')).to_contain_text('寄出彩色图样')
            if offline:
                expect(page.locator('.lineTools')).to_have_count(0)
            layout()
            page.keyboard.press('Escape')
            public()
            tab('复盘')
            click('星轨手册')
            expect(page.locator('.chron aside')).to_contain_text('已完成')
            click('山川图册')
            expect(page.locator('.events')).to_contain_text('寄出彩色图样')
            tab('观点变化')
            expect(page.locator('.marginNote')).to_contain_text('那天换了纸。')
            if offline:
                expect(page.locator('.responses')).to_have_count(0)
            tab('AI 视角')
            expect(page.locator('.faces').first).to_contain_text('配色搭档')
            expect(page.locator('.faces').first).to_contain_text('帮你挑纸张和颜色。')
            if offline:
                expect(page.locator('.pencil')).to_have_count(0)
            layout()
            tab('行动')

        page.goto(url)
        for name, key in [('近 7 天', '7d'), ('近 30 天', '30d'), ('本月', 'month'),
                          ('今年', 'year'), ('全部', 'all'), ('近 90 天', '90d')]:
            page.click('[data-act=range]')
            click(name)
            page.wait_for_function('key => view.range === key', arg=key)
            page.click('#action')
            expect(page.locator('#film')).to_be_hidden()
            assert page.evaluate('''() => document.querySelectorAll('.piece').length === objects().length &&
                document.querySelector('#num').textContent === String(view.headline.shipped_count)''')
            layout()
        page.click('[data-act=plans]')
        expect(page.locator('dialog[open]')).to_contain_text('还没办完的承诺')
        page.locator('.candidate').filter(has_text='星轨手册').get_by_role('button').click()
        expect(page.locator('#task')).to_have_value('星轨手册')
        page.fill('#proof', '拿到试印稿')
        click('确认加入当前计划')
        expect(page.locator('[data-act=plans] em')).to_have_text('1')
        page.click('[data-act=holds]')
        expect(page.locator('dialog[open]')).to_contain_text('花园设计')
        page.locator('.candidate').filter(has_text='寄出校样').get_by_role('button').click()
        expect(page.locator('#holdTitle')).to_have_value('寄出校样')
        click('确认加入暂缓清单')
        expect(page.locator('[data-act=holds] em')).to_have_text('1')
        tab('复盘')
        expect(page.locator('#mirror [role=tab]')).to_have_text(TABS)
        tab('AI 视角')
        click('改称呼')
        expect(page.locator('.amend input').first).to_have_value('旧称呼')
        page.get_by_label('称呼（最多 12 字）').fill('配色搭档')
        page.get_by_label('一句话简介').fill('帮你挑纸张和颜色。')
        page.get_by_label('记为规矩，以后别再写反').check()
        save_form()
        expect(page.locator('.faces').first).to_contain_text('配色搭档')
        tab('行动')
        page.locator('.unfinished .piece').filter(has_text='星轨手册').click()
        expect(page.locator('.results')).to_contain_text('封面已排好')
        expect(page.locator('dialog[open] .source').first).to_be_visible()
        click('改状态')
        page.get_by_label('主线状态').select_option('已完成')
        save_form()
        expect(page.locator('.shelf:not(.unfinished)')).to_contain_text('星轨手册')
        tab('复盘')
        click('山川图册')
        click('补记一条结果')
        page.get_by_label('你做成了什么？').fill('寄出彩色图样')
        save_form()
        expect(page.locator('.events')).to_contain_text('寄出彩色图样')
        tab('观点变化')
        click('说得对')
        expect(page.locator('.marginNote')).to_contain_text('说得对')
        click('不准，划掉')
        page.get_by_label('记住别再这样写').check()
        click('确认划掉')
        expect(page.locator('#mirror')).to_contain_text('暂时没有找到')
        click('撤销')
        expect(page.locator('.finding')).to_contain_text('改变了想法')
        expect(page.locator('.marginNote')).to_contain_text('说得对')
        assert writes[-1][0] == '/api/report/undo' and writes[-1][1]['target_op_id'] == writes[-2][1]['op_id']
        assert len(rows(box.profile / 'corrections.jsonl')) == 1
        click('补一句')
        page.get_by_label('补上当时的情况').fill('那天换了纸。')
        save_form()
        tab('行动')
        page.click('[data-act=memory]')
        tab('公开名片')
        click('生成去隐私草稿')
        draft = page.locator('#publicText')
        expect(draft).to_have_value(re.compile('先说结论'))
        assert not (box.data / 'layers/public.md').exists()
        draft.fill('- 请先看样稿。')
        layout()
        click('确认保存到公开名片')
        expect(page.locator('.memory').first).to_contain_text('请先看样稿。')
        page.keyboard.press('Escape')
        page.reload()
        check_saved()
        page.locator('[data-act=sync]').click()
        click('立即同步变动')
        expect(page.locator('#feedback')).to_contain_text('未变动')
        page.keyboard.press('Escape')
        page.reload()
        check_saved()
        page.click('[data-act=range]')
        page.fill('#start', day(30))
        page.fill('#end', day(0))
        click('应用日期区间')
        page.wait_for_function("() => view.range === 'custom'")
        page.click('[data-act=range]')
        offline = box.project / 'current.html'
        with page.expect_download() as downloaded:
            click('导出当前区间的离线版', 'link')
        downloaded.value.save_as(offline)
        html = offline.read_text(encoding='utf-8')
        assert page.evaluate('DESK_RUNTIME.headers["X-WM-Token"]') not in html
        assert check_file(html)['range'] == 'custom'
        assert all(r.startswith((url, 'data:', 'blob:')) for r in requests), requests
        assert len(set(body['op_id'] for _, body in writes)) == len(writes)
        requests.clear()
        page.goto(offline.as_uri())
        check_saved(offline=True)
        assert all(urlsplit(r).scheme in ('file', 'data', 'blob') for r in requests), requests
        assert not errors, errors
        browser.close()
