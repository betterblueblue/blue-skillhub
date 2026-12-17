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


def check_file(html):
    data, runtime = desk_constants(html)
    assert runtime == {'mode': 'static'}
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
    assert len(data['search_samples']) <= 200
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
        page.fill('#query', '星环手册已经发布')
        expect(page.locator('#hits mark')).to_have_text('星环手册已经发布')
        button('展开当时前后文')
        expect(page.locator('.context .target mark')).to_have_text('星环手册已经发布了')
        page.keyboard.press('Escape')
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
