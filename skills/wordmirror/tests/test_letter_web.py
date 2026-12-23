"""在隔离的虚构档案上核对本机、离线页和浏览器生成的信笺。"""
import os
import re
from pathlib import Path
from urllib.parse import urlsplit

import pytest

from .test_v2_web_e2e import TABS, seed_report
from .test_v3_reliability import box, dump, jsonl, run, write
from .test_v5_desk import desk_constants, http_request, json_body, running_server


WEB = pytest.mark.skipif(os.getenv('WORDMIRROR_TEST_WEB') != '1', reason='设置 WORDMIRROR_TEST_WEB=1 启用真实浏览器')
DAY = '2025-03-04'
LATER = '2025-05-08'
TITLE = '写给在河边画画的你'
FIRST = '先画  两只小船。'
SECOND = '留一片水面\n让小船慢慢走'
ACROSS = '下一页画桥\n\n留半页给倒影'
CONTEXT = '只在前后文出现的纸鹤'
CLAIM = '你给倒影留了足够的地方。'
PARAGRAPHS = [
    '见字如面。' + FIRST + '\n那时你说「' + FIRST + '」',
    '到春天，你又说「' + SECOND + '」。',
    '你又写下「' + FIRST + '」\n还有「下一页画桥',
    '留半页给倒影」。' + CLAIM,
    '信封背面写着 <em>蓝 & 白</em>。' + '纸' * 80 + '。',
]


def seed_annual(box):
    import _memory
    common = dict(agent='pi', date=DAY, sid='river', proj='river')
    jsonl(box.data / 'user_messages.jsonl', [
        dict(common, role='user', seq=i * 2, msg_id=key, msg=quote)
        for i, (key, quote) in enumerate([('u_boats', FIRST), ('u_water', SECOND), ('u_bridge', ACROSS)])
    ] + [dict(common, date=LATER, role='user', msg_id='u_later', msg=FIRST, date_confidence='inferred')])
    jsonl(box.data / 'ai_messages.jsonl', [dict(common, msg_id='a_crane', role='assistant', seq=1, msg=CONTEXT)])
    notes = box.data.parent / 'imports/web-notes'
    for name in ('河边.md', '记录.JSON', '春天/桥.txt', '不统计.html'):
        write(notes / name, '{"summary":"不要把这段补充文档内容带进页面。"}')
    dump(box.data / 'msg_id_aliases.json', {'u_oldboats': 'u_boats'})
    anchors = [dict(quote=SECOND, msg_id='u_water'), dict(quote=ACROSS, msg_id='u_bridge'),
               dict(quote=FIRST, msg_id='u_oldboats'), dict(quote=SECOND, msg_id='u_water'),
               dict(quote=FIRST, msg_id='u_later')]
    return _memory.save_letter(box.data.parent, TITLE, '2025-12-31',
                               '\n\n'.join(PARAGRAPHS).replace('\n', '\r\n'), anchors, kind='annual')


def test_letter_count_and_export(box):
    import _memory
    import render
    with running_server(box) as srv:
        def get(path):
            return json_body(http_request(srv.port, 'GET', path))

        def check_count(n):
            for path in ('/api/desk', f'/api/desk?from={DAY}&to={DAY}'):
                data = get(path)
                assert data['letter_count'] == n and 'letters' not in data
                assert TITLE not in str(data) and 'letter_id' not in str(data)

        check_count(0)
        saved = seed_annual(box)
        _memory.add_letter_rebuttal(box.data.parent, saved['letter_id'], CLAIM, '还可以再留一点。')
        check_count(1)
        for path in ('/', f'/?from={DAY}&to={DAY}'):
            html = http_request(srv.port, 'GET', path).text
            data, _ = desk_constants(html)
            assert data['letter_count'] == 1 and not data['report']['has_report']
            assert 'letters' not in data and saved['letter_id'] not in html and TITLE not in html
        preview = get('/api/mail-preview')
        assert preview == dict(count=1, title=TITLE, date='2025-12-31')
        assert get('/api/mail-preview?cover=1') == dict(preview, kind='annual', tool_count=1)
        mailbox = get('/api/letters')
        assert mailbox['letter_coverage'] == dict(source_count=1, sources=['Pi'], start=DAY, end=LATER,
                                                  estimated_dates=1, missing_months=1, documents=3)
        for html in (http_request(srv.port, 'GET', '/api/export').text,
                     render.build_desk_page(box.data, standalone=True)[1]):
            data, runtime = desk_constants(html)
            assert data['letter_count'] == 1 and runtime == {'mode': 'static'}
            assert "connect-src 'none'" in html and "script-src-attr 'none'" in html
            assert "script-src 'sha256-" in html and not re.search(r'\sonclick\s*=', html, re.I)
            for hidden in (srv.token, 'X-WM-Token', saved['letter_id'], 'msg_id', 'letter_id', 'rebuttal_id',
                           'u_boats', 'u_oldboats', 'u_later', CONTEXT, '不要把这段补充文档内容带进页面', '河边.md'):
                assert hidden not in html
            assert data['letter_coverage'] == mailbox['letter_coverage']
            assert not re.search(r'''(?:src|href|url\()\s*=?["']?https?://''', html, re.I)
            letter, = data['letters']
            for key in ('title', 'date', 'body'):
                assert letter[key] == mailbox['letters'][0][key]
            assert letter['rebuttals'][0]['note'] == '还可以再留一点。'
            for i, anchor in enumerate(letter['anchors']):
                assert set(anchor) == {'quote', 'resolved', 'tool', 'date', 'date_confidence'}
                assert anchor['date'] == (LATER if i == 4 else DAY) and anchor['tool'] == 'Pi'
                assert anchor['date_confidence'] == ('inferred' if i == 4 else '')
                assert anchor == {k: mailbox['letters'][0]['anchors'][i][k] for k in anchor}
        dump(box.data / 'privacy/exclude.json', {'agents': ['web-notes']})
        assert not get('/api/letters')['letter_coverage'].get('documents')
        dump(box.data / 'privacy/exclude.json', {'agents': ['pi']})
        check_count(0)
        assert get('/api/mail-preview')['title'] == ''
        dump(box.data / 'privacy/exclude.json', {'agents': []})
        check_count(1)
        _memory.set_letter_archived(box.data.parent, saved['letter_id'], True)
        check_count(0)


def check_layout(page, errors):
    assert not errors, errors
    assert page.evaluate('''() => [document.documentElement, ...document.querySelectorAll(
        '#work, #mirror, .post, .post .pen p, dialog[open]')].every(el => el.scrollWidth <= el.clientWidth)''')
    assert not re.search(r'msg_id|letter_id|u_boats|u_oldboats|u_water|u_bridge|undefined', page.locator('body').inner_text())


def check_tools(page, live):
    from playwright.sync_api import expect
    for peeled in (False, True):
        if peeled:
            page.click('#action')
            expect(page.locator('#film')).to_be_hidden()
        bottom = page.locator('.tools').evaluate('e => e.getBoundingClientRect().bottom + scrollY')
        print('本机' if live else '离线', '揭纸后' if peeled else '揭纸前', '底栏下沿', bottom)
        assert 0 < bottom <= 895


@WEB
def test_report_with_letter_strip(box):
    from playwright.sync_api import expect, sync_playwright
    seed_report(box)
    run('render', 'desk')
    with running_server(box) as srv, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=1440, height=900), reduced_motion='reduce')
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        for live in (False, True):
            page.goto(srv.origin if live else (box.html / 'desk.html').as_uri())
            expect(page.locator('.noteStrip')).to_be_visible()
            expect(page.locator('#letterPreview')).to_contain_text('这个月的进展')
            check_tools(page, live)
            page.click('.readLetters')
            expect(page.locator('.post h1')).to_have_text('这个月的进展')
            expect(page.locator('.extraQuote .anchor')).to_have_text('星环手册已经发布了')
            check_layout(page, errors)
        browser.close()


@WEB
@pytest.mark.parametrize('width,height', [(1440, 900), (390, 844)])
def test_letter_web(box, width, height):
    import _memory
    from playwright.sync_api import expect, sync_playwright
    seed_annual(box)
    with running_server(box) as srv, sync_playwright() as pw:
        offline = box.project / 'desk.html'
        write(offline, http_request(srv.port, 'GET', '/api/export').text)
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=width, height=height), reduced_motion='reduce', has_touch=width < 500)
        page.set_default_timeout(6000)
        errors, requests = [], []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.on('console', lambda m: errors.append(m.text) if m.type == 'error' else None)
        page.on('request', lambda r: requests.append(r.url))

        def click(name, role='button'):
            page.get_by_role(role, name=name, exact=True).click()

        for live in (False, True):
            requests.clear()
            page.goto(srv.origin + '/' if live else offline.as_uri())
            expect(page.locator('.noteStrip')).to_be_hidden()
            expect(page.locator('.readLetters')).to_be_in_viewport(ratio=1)
            expect(page.locator('#letterPreview')).to_have_text('2025 年度来信 · ' + TITLE)
            assert not any('/api/letters' in r for r in requests)
            if live:
                page.click('[data-act=range]')
                expect(page.locator('#copyScope')).to_have_text('保存私人工作台副本（含全部预设时段、复盘与可见来信）')
                page.fill('#start', '2002-01-01')
                expect(page.locator('#pendingRange')).to_contain_text('新日期还没应用')
                assert '2002-01-01' not in page.locator('.picker a').get_attribute('href')
                page.keyboard.press('Escape')
            if width == 1440:
                check_tools(page, live)
            check_layout(page, errors)
            click('阅读这封信 →')
            expect(page.locator('#mirror [role=tab]')).to_have_text(TABS)
            expect(page.locator('#mirror [aria-selected=true]')).to_have_text(TABS[5])
            expect(page.locator('.post h1')).to_have_text(TITLE)
            expect(page.locator('.mailTitle')).to_have_text('年度来信')
            expect(page.locator('.mailGuide[open]')).to_have_count(0)
            page.locator('.mailGuide summary').click()
            expect(page.locator('.mailGuide p')).to_be_visible()
            page.locator('.mailGuide summary').click()
            for part in ('1 个月无记录', '1 条日期为估算', '网页补充文档 3 份'):
                expect(page.locator('.archiveLine')).to_contain_text(part)
            paragraphs = page.locator('.post .pen p')
            y = paragraphs.first.evaluate('e => e.getBoundingClientRect().y + scrollY')
            print(width, '本机' if live else '离线', '首段 Y', y)
            assert 0 <= y <= (340 if width == 390 else 445)
            assert paragraphs.all_text_contents() == PARAGRAPHS
            metrics = paragraphs.first.evaluate('''p => {
                const css = getComputedStyle(p), size = parseFloat(css.fontSize);
                return [css.whiteSpace, parseFloat(css.lineHeight) / size, p.clientWidth / size];
            }''')
            assert metrics[0] == 'pre-wrap' and 1.91 <= metrics[1] <= 1.93
            anchors = page.locator('.post .pen p .anchor')
            assert anchors.all_text_contents() == [FIRST, SECOND, FIRST, '下一页画桥', '留半页给倒影']
            assert anchors.evaluate_all('''els => els.slice(0, 3).every(a =>
                a.previousSibling.textContent.endsWith('「') && a.nextSibling.textContent.startsWith('」'))''')
            margins = page.locator('.timeMargin .marginAnchor')
            expect(margins).to_have_count(4)
            assert margins.evaluate_all('els => els.map(e => e.dataset.i)') == ['2', '0', '4', '1']
            if width == 1440:
                assert 34 <= metrics[2] <= 35.1
                expect(margins.first).to_be_visible()
                anchors.first.hover()
                expect(margins.first).to_have_class(re.compile(r'\blit\b'))
                margins.nth(2).hover()
                expect(anchors.nth(2)).to_have_class(re.compile(r'\blit\b'))
                margins.nth(2).click()
                expect(page.locator('.quoteDate time')).to_have_text('约 ' + LATER)
                expect(page.locator('.excerpt mark')).to_have_text(FIRST)
                page.keyboard.press('Escape')
            else:
                expect(margins.first).to_be_hidden()
            click('专注读信')
            expect(page.locator('#mirror [role=tab]')).to_have_count(6)
            expect(page.locator('#mirror .leaves')).to_be_hidden()
            click('显示全部标签')
            expect(page.locator('#mirror .leaves')).to_be_visible()
            page.evaluate('window.print = () => {window.printed = true}')
            click('打印 / 存为 PDF')
            assert page.evaluate('window.printed')
            expect(page.locator('.letterHead')).to_be_hidden()
            page.emulate_media(media='print')
            assert page.evaluate('''() => [...document.querySelectorAll(
                'header, .readonly, #work, #mirror [role=tab], .mailGuide, .mailBar, button'
            )].every(el => getComputedStyle(el).display === 'none')''')
            expect(page.locator('.letterHead')).to_be_visible()
            expect(page.locator('.letterHead')).to_contain_text('言镜 · WORDMIRROR')
            expect(page.locator('.bookFoot')).to_be_visible()
            expect(paragraphs.first).to_be_visible()
            expect(margins.first).to_be_visible()
            expect(margins.nth(2)).to_contain_text('约 05.08 · Pi')
            assert margins.first.bounding_box()['x'] > paragraphs.first.bounding_box()['x'] + paragraphs.first.bounding_box()['width']
            assert page.pdf(prefer_css_page_size=True, print_background=True).startswith(b'%PDF')
            page.emulate_media(media='screen')
            expect(page.locator('#mirror [data-act=share], .post em, .extraQuote')).to_have_count(0)
            expect(page.locator('#mirror')).not_to_contain_text(re.compile('分享图|留念图'))
            check_layout(page, errors)
            anchors.first.focus()
            expect(page.locator('#tip')).to_have_text('Pi · 03.04')
            for index, text in enumerate([FIRST, SECOND, FIRST, ACROSS, ACROSS]):
                if index == 0:
                    page.keyboard.press('Enter')
                else:
                    anchors.nth(index).click()
                dialog = page.get_by_role('dialog', name='当时的原话')
                expect(dialog.locator('.quoteDate b')).to_have_text('Pi')
                expect(dialog.locator('.quoteDate time')).to_have_text('约 ' + LATER if index == 2 else DAY)
                expect(dialog.locator('.excerpt mark')).to_have_text(text)
                if live:
                    expect(dialog.locator('.target mark')).to_have_text(text)
                    expect(dialog).to_contain_text(CONTEXT)
                    expect(dialog).to_contain_text('较早记录缺少精确时间顺序，相邻问答仅供参考')
                    expect(dialog.locator('.context')).to_contain_text('约 ' + LATER)
                    expect(dialog).to_contain_text('当时的你')
                    expect(dialog).to_contain_text('AI 回复')
                else:
                    expect(dialog.locator('[data-act=context], .context')).to_have_count(0)
                    expect(dialog).not_to_contain_text(CONTEXT)
                    expect(dialog).to_contain_text('本机打开可展开完整前后文')
                check_layout(page, errors)
                page.keyboard.press('Escape')
                expect(dialog).to_have_count(0)
            if not live:
                expect(page.locator('.post [data-act=reply], .post [data-act=trash]')).to_have_count(0)
                assert all(urlsplit(r).scheme in ('file', 'data', 'blob') for r in requests), requests
                continue
            click('对这句判断记下我的看法')
            page.select_option('#claim', label=CLAIM)
            expect(page.locator('.claimText')).to_have_text(CLAIM)
            check_layout(page, errors)
            page.fill('#response', '我后来又添了一条鱼。')
            click('划线并保存')
            expect(page.locator('.annotation > p')).to_have_text(CLAIM)
            expect(page.locator('.reply')).to_contain_text('我后来又添了一条鱼。')
            page.emulate_media(media='print')
            expect(page.locator('.annotation > p')).to_have_css('text-decoration-line', 'none')
            expect(page.locator('.annotation')).to_have_css('break-inside', 'avoid')
            page.emulate_media(media='screen')
            click('移出信箱')
            expect(page.locator('.emptyMail .mailGuide[open]')).to_have_count(1)
            for part in ('给我写一封年度长信', '给我写封阶段来信', '绝不写入公开名片'):
                expect(page.locator('.emptyMail')).to_contain_text(part)
            click('行动', 'tab')
            expect(page.locator('.letterStrip')).to_be_hidden()
            expect(page.locator('#letterPreview')).to_be_empty()
            click('撤销')
            expect(page.locator('.readLetters')).to_be_visible()
            click('阅读这封信 →')
            expect(page.locator('.reply')).to_contain_text('我后来又添了一条鱼。')
            letter, = _memory.list_letters(box.data.parent)
            assert letter['rebuttals'][0]['quote'] == CLAIM
            assert all(r.startswith((srv.origin + '/', 'data:', 'blob:')) for r in requests), requests
            check_layout(page, errors)

        # 旧信只有附录时，正文原样保留。离线切换不需要保存内部编号。
        _memory.save_letter(box.data.parent, '春日来信', DAY, '这一回，你只画了桥。', [dict(quote=FIRST, msg_id='u_boats')])
        write(offline, http_request(srv.port, 'GET', '/api/export').text)
        page.goto(offline.as_uri())
        page.locator('.readLetters').focus()
        page.keyboard.press('Enter')
        expect(page.locator('.post h1')).to_be_focused()
        expect(page.locator('.mailTitle')).to_have_text('阶段来信')
        expect(page.locator('.extraQuote .anchor')).to_have_text(FIRST)
        page.click('.mailList summary')
        click(TITLE)
        expect(page.locator('.mailTitle')).to_have_text('年度来信')
        if width == 390:
            assert paragraphs.first.evaluate('e => e.getBoundingClientRect().y + scrollY') <= 340
        click('行动', 'tab')
        click('阅读这封信 →')
        expect(page.locator('.post h1')).to_have_text('春日来信')
        jsonl(box.data / 'user_messages.jsonl', [])
        write(offline, http_request(srv.port, 'GET', '/api/export').text)
        page.goto(offline.as_uri())
        click('阅读这封信 →')
        expect(page.locator('.post')).to_contain_text('有些原话暂时找不到出处')
        expect(page.locator('.post .anchor, .timeMargin')).to_have_count(0)
        check_layout(page, errors)
        page.emulate_media(media='print')
        expect(page.locator('.passage')).to_have_css('display', 'block')
        expect(page.locator('.bookFoot')).not_to_contain_text('蓝线')
        browser.close()


@WEB
def test_letter_four_tools(box):
    """按正文顺序排眉批，覆盖工具数还要算上本机未引用的工具。"""
    import _memory
    from playwright.sync_api import expect, sync_playwright
    moments = [('02-14', 'claude-code', '我想给旧渡口画张地图'), ('04-23', 'codex', '桥下有个修伞的人'),
               ('08-17', 'pi', '留一块空白给涨潮的河'), ('12-06', 'cursor', '今天把第一张寄给了外婆')]
    rows = [dict(agent=agent, sid='boat', proj='渡口手记', date='2026-' + date, role='user',
                 msg_id=f'u_boat{i}', msg=quote, turn_seq=i) for i, (date, agent, quote) in enumerate(moments)]
    jsonl(box.data / 'user_messages.jsonl', rows + [dict(rows[0], msg_id='u_extra', agent='qwen', msg='另一件事')])
    jsonl(box.data / 'ai_messages.jsonl', [dict(rows[1], role='assistant', msg_id='a_umbrella', turn_seq=2,
                                               msg='还记得他坐在桥的哪一边吗？')])
    claim = '你终于画完了那条河。'
    body = '\n\n'.join(['见字如面。',
        '二月十四日，你在对话框里留下一行字，「我想给旧渡口画张地图」。那时你只记得两棵柳树，和一条总也等不来的船。',
        '到了四月，你忽然想起，「桥下有个修伞的人」。第一张图上就这样多了一把撑开的黄伞。',
        '八月的纸上，铅笔在河岸停了下来。你说，「留一块空白给涨潮的河」。',
        '十二月，信箱里有了一句很短的消息。「今天把第一张寄给了外婆」。' + claim])
    letter = _memory.save_letter(box.data.parent, TITLE, '2026-12-31', body,
                                 [dict(quote=r['msg'], msg_id=r['msg_id']) for r in reversed(rows)], kind='annual')
    _memory.add_letter_rebuttal(box.data.parent, letter['letter_id'], claim, '水还在走，明年我想画对岸。')
    with running_server(box) as srv, sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=dict(width=1440, height=900))
        errors = []
        page.on('pageerror', lambda e: errors.append(str(e)))
        page.set_default_timeout(6000)
        page.goto(srv.origin + '/')
        page.click('.readLetters')
        expect(page.locator('.archiveLine')).to_contain_text('5 个工具')
        expect(page.locator('.marginAnchor time')).to_have_text(['02.14 · Claude Code', '04.23 · Codex', '08.17 · Pi', '12.06 · Cursor'])
        page.locator('.post .anchor').nth(1).hover()
        expect(page.locator('.timeMargin .lit')).to_contain_text('桥下有个修伞的人')
        page.locator('.marginAnchor').nth(1).click()
        expect(page.locator('.target mark')).to_have_text(moments[1][2])
        expect(page.locator('.quoteDate b')).to_have_text('Codex')
        expect(page.locator('.quoteDrawer')).not_to_contain_text('仅供参考')
        page.keyboard.press('Escape')
        for boundary, visible in ((1099, False), (1100, True)):
            page.set_viewport_size(dict(width=boundary, height=900))
            assert page.locator('.marginAnchor').first.is_visible() == visible
            check_layout(page, errors)
        page.set_viewport_size(dict(width=794, height=1123))
        page.emulate_media(media='print')
        if folder := os.getenv('WORDMIRROR_TEST_SHOTS'):
            page.screenshot(path=Path(folder) / 'annual-print.png')
        pdf = box.project / 'annual.pdf'
        page.pdf(path=pdf, prefer_css_page_size=True, print_background=True)
        document = pdf.read_bytes()
        assert document.startswith(b'%PDF') and len(document) > 10000
        # 短信连同批注只占一页。页脚一旦被挤到第二页，单查文件头发现不了。
        assert len(re.findall(rb'/Type\s*/Page\b', document)) == 1
        page.emulate_media(media='screen')
        page.set_viewport_size(dict(width=390, height=844))
        y = page.locator('.pen p').first.evaluate('e => e.getBoundingClientRect().y + scrollY')
        print('跨工具信手机首段 Y', y)
        assert 0 <= y <= 340
        check_layout(page, errors)
        browser.close()
