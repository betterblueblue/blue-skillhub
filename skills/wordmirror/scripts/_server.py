"""只在本机打开工作台，不提供目录浏览或任意文件下载。"""
import hmac
import json
import re
import secrets
import socket
import threading
import webbrowser
from weakref import WeakValueDictionary
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from socketserver import TCPServer
from urllib.parse import parse_qs, urlsplit

import _antiloop as actions
import _common as common
import _desk as desk
import _chronicle as chronicle
import _memory as memory
import render
from _privacy import RedactionError


_MAX_BODY = 64 * 1024
_REPORT_POSTS = {'/api/report/tool': 'tool_edit', '/api/report/line': 'line_status',
                 '/api/report/noticed': 'insight_reply', '/api/report/undo': 'undo'}
_ISOLATED = ('/api/public/save', '/api/public/draft')
_CSP = render.CSP + "; frame-ancestors 'none'"


_locks = WeakValueDictionary()
_lock_guard = threading.Lock()


_DESK_FILES = (memory.LETTERS, 'corpus_dedup.jsonl', 'corpus_all.jsonl', 'user_messages.jsonl', 'msg_id_aliases.json',
               chronicle.OVERRIDES, chronicle.STATE, 'ai_messages.jsonl', 'stats_agents.json', 'themes.json',
               'theme_links.jsonl', actions.BETS, actions.FREEZES, 'promises.jsonl', 'user_writebacks.jsonl',
               'profile/lines.md', 'profile/note.md', 'profile/insights.jsonl', 'profile/ai-eyes.md',
               'profile/corrections.jsonl', 'profile/portrait.md', 'profile/habits.md', 'profile/noticed.md', 'profile/timeline.md',
               'privacy/exclude.json', 'privacy/redact.txt', 'layers/redact_list.json',
               'freezes.jsonl', 'insights.jsonl', 'layers/public.md', memory.REPORT, 'eyes_script.json', 'profile/eyes_script.json')


def _fingerprint(paths):
    stamps = []
    for path in paths:
        try:
            stat = path.stat()
        except FileNotFoundError:
            stamps.append((False, 0, 0))
        else:
            stamps.append((True, stat.st_mtime_ns, stat.st_size, stat.st_ino))
    return desk._day(), tuple(stamps)


class _Server(ThreadingHTTPServer):
    request_queue_size = 64
    desk_cache = None
    window_cache = None
    prepared_stamp = None

    def prepared(self, stamp):
        if self.prepared_stamp != stamp:
            self.prepared_stamp = stamp
            self.messages = {}
            self.views = {}
        return self.messages

    def review_payload(self, name):
        for _ in range(2):
            stamp = _fingerprint(self.desk_paths)
            prepared = self.prepared(stamp)
            if name in self.views:
                return self.views[name]
            if name == 'report':
                view = prepared['report'].view if prepared else render.report_view(self.data_dir.parent)
            elif name == 'chronicle':
                view = dict(chronicle.get_chronicle_view(self.data_dir.parent, preloaded=prepared),
                            report=self.review_payload('report'))
            else:
                view = memory.get_ai_perspectives_view(self.data_dir.parent, preloaded=prepared or None)
            if stamp == _fingerprint(self.desk_paths):
                self.views[name] = view
                return view
        raise OSError('本地记录正在更新，请稍后再试。')

    def window_payload(self, period, date_from, date_to):
        # 任意日期只缓存最近一次，避免每次选日期都多留一份完整工作台。
        key = (period, date_from, date_to)
        for _ in range(2):
            stamp = _fingerprint(self.desk_paths)
            if self.window_cache and self.window_cache[:2] == (stamp, key):
                return self.window_cache[2]
            payload = desk.build_desk_data(self.data_dir.parent, period, self.project_dir,
                                           date_from=date_from, date_to=date_to, preloaded=self.prepared(stamp))
            payload['letter_count'] = memory.count_visible_letters(self.data_dir.parent)
            if stamp == _fingerprint(self.desk_paths):
                self.window_cache = stamp, key, payload
                return payload
        raise OSError('本地记录正在更新，请稍后再试。')

    def desk_payload(self, period, export=False):
        # 调用时持有 data_lock。外部程序也可能同时更新文件，读完要再核对一次。
        period = period if period in desk.WINDOWS else '30d'
        stamp = _fingerprint(self.desk_paths)
        if self.desk_cache is None or stamp != self.desk_cache[0]:
            self.desk_cache = None
            for _ in range(2):
                data = desk.build_desk_data(self.data_dir.parent, period, self.project_dir, include_offline_snapshots=True,
                                            preloaded=self.prepared(stamp))
                data['letter_count'] = memory.count_visible_letters(self.data_dir.parent)
                current = _fingerprint(self.desk_paths)
                if current == stamp:
                    break
                stamp = current
            else:
                raise OSError('本地记录正在更新，请稍后再试。')
            self.views['report'] = data['report']
            snapshots = data.pop('offline_snapshots')
            fields = next(view.keys() for view in snapshots.values() if view)
            snapshots[period] = {k: data[k] for k in fields}
            views = {key: dict(data, **view, offline_snapshots={}) for key, view in snapshots.items()}
            self.desk_cache = (stamp, views, snapshots)
        _, views, snapshots = self.desk_cache
        if export:
            return dict(views[period], offline_snapshots={**snapshots, period: None})
        return views[period]

    def desk_page(self, period, export, params):
        custom = {'from', 'to'} & params.keys()
        return render.build_desk_page(self.data_dir, period, self.project_dir, live=not export,
                                      payload=None if custom else self.desk_payload(period, export),
                                      date_from=params.get('from'), date_to=params.get('to'),
                                      standalone=export, token='' if export else self.token)

    def server_bind(self):
        # 不用 HTTPServer 默认的主机名反查，避免向本机以外的 DNS 服务发请求。
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address
        self.hosts = {f'{host}:{self.server_port}' for host in ('127.0.0.1', 'localhost')}
        self.origins = {'http://' + host for host in self.hosts}


def _post(path, data, project, fields):
    if path == '/api/memory' and (str(fields.get('scene')).strip().lower() == 'public' or
                                  str(fields.get('card_id')).strip().startswith('public-')):
        raise memory.PublicReadOnly('公开名片只读，请在 public.md 中修改。')
    if 'op_id' not in fields or path in ('/api/gate', '/api/gate/check'):
        return _execute(path, data, project, fields)
    op = memory._text(fields['op_id'], '操作编号')
    signature = chronicle._sig([path, fields])
    ledger = data / 'desk_operations.json'
    with common.file_lock(ledger, timeout=30):
        policy = desk.Privacy(data)
        ops = memory._json(ledger) if ledger.exists() else {}
        if not isinstance(ops, dict):
            raise ValueError('请检查操作记录。')
        if op in ops:
            entry = ops[op]
            if entry['signature'] != signature:
                raise ValueError('这个操作编号已用于其他内容。')
            # 有来源的记录每次重新核对，不能从旧响应中取回已排除的内容。
            if path in ('/api/letters', '/api/memory'):
                current = _execute(path, data, project, fields)
                if policy.restricted:
                    return current
            return policy.clean(entry['result'])
        result = _execute(path, data, project, fields)
        if result is not None:
            ops[op] = dict(signature=signature, result=result)
            common.atomic_write_json(ledger, ops)
        return result


def _execute(path, data, project, fields):
    if path == '/api/memory':
        return memory.apply_memory_action(data.parent, fields)
    if path == '/api/letters':
        return memory.apply_letter_action(data.parent, fields)
    policy = desk.Privacy(data)

    def text(name, default=''):
        value = fields.get(name, default)
        if not isinstance(value, str):
            raise ValueError('请检查表单里的文字。')
        return value.strip()

    if path in ('/api/gate', '/api/gate/check'):
        keywords = fields.get('keywords', '')
        if not isinstance(keywords, str) and not (isinstance(keywords, list) and all(isinstance(k, str) for k in keywords)):
            raise ValueError('请用逗号分开关键词。')
        return actions.build_gate_pack(data, text('idea'), keywords, fields.get('months', 12), project)
    common.assert_not_in_skill_dir(data)
    if path == '/api/sync':
        return chronicle.sync_chronicle(data.parent, full=bool(fields.get('full')))
    if path in _REPORT_POSTS:
        action = _REPORT_POSTS[path]
        if action == 'line_status' and ('line' in fields or fields.get('action') == 'milestone_add'):
            action = 'milestone_add'
        if action == 'insight_reply':
            fields = dict(fields, reply=fields.get('action'))
        elif fields.get('action', action) != action:
            raise ValueError('请选择与页面相符的操作。')
        return chronicle.apply_correction(data.parent, dict(fields, action=action))
    if path == '/api/correction':
        return chronicle.apply_correction(data.parent, fields)
    if path in ('/api/freeze', '/api/bet'):
        action = text('action', 'add')
        if action not in (('add', 'status') if path.endswith('freeze') else ('add', 'settle')):
            raise ValueError('请选择有效的操作。')
        path += '/' + action
    if path == '/api/freeze/add':
        row = actions.add_freeze(data, text('title'), text('mode', 'pause'), text('until'),
                                 text('reason'), text('theme'), text('note'))
    elif path == '/api/freeze/status':
        row = actions.update_freeze_status(data, text('id', text('item_id')), text('status', text('target_status')),
                                           text('reason'))
    elif path == '/api/bet/add':
        row = actions.add_bet(data, text('title'), text('deadline'), text('win_criteria', text('win')),
                              text('stop_criteria', text('stop')), text('first_ship'), text('theme'))
    elif path == '/api/bet/settle':
        row = actions.settle_bet(data, text('id', text('bet_id')), text('outcome'), text('result'),
                                 text('settled_at') or None)
    elif path == '/api/claim/refute':
        return desk.refute_claim(data, text('claim_id', text('id')), text('source_type', 'insight'),
                                 text('evidence_title'), text('reason'), text('offline_fact'), op_id=text('op_id'))
    elif path == '/api/writeback/add':
        return desk.add_offline_writeback(data, text('msg'), text('topic'), text('date') or None, text('ref'), text('op_id'))
    else:
        return None
    return policy.clean(row)


class _Handler(BaseHTTPRequestHandler):
    timeout = 10

    def log_message(self, *args):
        # 地址里有搜索词和会话编号，不在终端打印请求记录。
        pass

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.send_header('Content-Security-Policy', _CSP.replace("'self'", "'none'") if getattr(self, '_export', False) else _CSP)
        self.send_header('Cross-Origin-Resource-Policy', 'same-origin')
        self.send_header('Cross-Origin-Opener-Policy', 'same-origin')
        self.send_header('X-Frame-Options', 'DENY')
        super().end_headers()

    def _send(self, content, status=200, *, html=False, download=False):
        if not html:
            content = json.dumps(content, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
        raw = content.encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', ('text/html' if html else 'application/json') + '; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        if download:
            self._export = True
            self.send_header('Content-Disposition', 'attachment; filename="desk.html"')
        self.end_headers()
        self.wfile.write(raw)

    def _error(self, status, message):
        self._send({'ok': False, 'error': message}, status)
        if self.command == 'POST' and not getattr(self, '_received', False):
            # 拒绝请求后，先发完响应再丢弃在途内容，避免 Windows 直接断开连接而丢失错误提示。
            try:
                self.connection.shutdown(socket.SHUT_WR)
                self.connection.settimeout(0.2)
                self.rfile.read(_MAX_BODY + 1)
            except OSError:
                pass

    def _allowed(self):
        hosts = self.headers.get_all('Host', [])
        if len(hosts) != 1 or hosts[0] not in self.server.hosts:
            return False
        if self.command != 'POST' and self.path.partition('?')[0] != '/api/public/draft':
            return True
        tokens = self.headers.get_all('X-WM-Token', [])
        if len(tokens) != 1 or not hmac.compare_digest(tokens[0].encode('latin1'), self.server.token.encode('ascii')):
            return False
        for name in ('Origin', 'Referer'):
            values = self.headers.get_all(name, [])
            if not values:
                continue
            if len(values) != 1:
                return False
            value = values[0]
            origins = self.server.origins
            if self.path.partition('?')[0] in (*_REPORT_POSTS, *_ISOLATED):
                origins = {'http://' + hosts[0]}
            if value not in origins and not (name == 'Referer' and any(
                    value.startswith(origin + '/') for origin in origins)):
                return False
        return True

    def _get(self, path, params):
        data, project = self.server.data_dir, self.server.project_dir
        period = params.get('range', '30d')
        if path == '/api/public/draft':
            return self._send(dict(public_draft=memory.public_draft(data.parent)))
        if path == '/favicon.ico':
            return self._send('', 204, html=True)
        # 公开名片走独立读取器，不读取私人清单。缓存命中也必须先检查清单。
        if path not in ('/api/memory', '/api/memory/export') or params.get('scene') != 'public':
            desk.Privacy(data)
        if path in ('/', '/desk.html', '/api/export'):
            export = path == '/api/export'
            page = self.server.desk_page(params.get('window', params.get('range', '90d')), export, params)
            return self._send(page[1], html=True, download=export)
        if path == '/api/memory':
            return self._send(memory.get_memory_view(data.parent, params.get('scene')))
        if path == '/api/memory/export':
            scene = params.get('scene', '')
            markdown = memory.export_memory_markdown(data.parent, scene)
            return self._send(dict(markdown=markdown, filename=f'wordmirror-{scene}.md'))
        if path == '/api/mail-preview':
            letters = memory.list_letters(data.parent)
            latest = letters[0] if letters else {}
            preview = dict(count=len(letters), title=latest.get('title', ''), date=latest.get('date', ''))
            if params.get('cover') == '1':
                tools = {a['tool'] for a in latest.get('anchors', []) if a.get('resolved') and a.get('tool')}
                preview.update(kind=latest.get('kind', ''), tool_count=len(tools))
            return self._send(preview)
        if path == '/api/letters':
            # 与离线副本共用信件、原话日期精度及网页补充文档的可见范围。
            return self._send(render.letter_view(data.parent, params.get('include_archived') == '1'))
        if path == '/api/report':
            return self._send(self.server.review_payload('report'))
        if path == '/api/perspectives':
            return self._send(self.server.review_payload('perspectives'))
        if path == '/api/chronicle':
            return self._send(self.server.review_payload('chronicle'))
        if path == '/api/desk':
            if {'from', 'to'} & params.keys():
                try:
                    payload = self.server.window_payload(params.get('window', period), params.get('from'), params.get('to'))
                except ValueError as exc:
                    if str(exc) in ('开始日期不能晚于结束日期', '请用 YYYY-MM-DD 填写有效的开始日期和结束日期。'):
                        return self._error(400, str(exc))
                    raise
                return self._send(payload)
            return self._send(self.server.desk_payload(params.get('window', period)))
        warnings = []
        if path == '/api/search':
            rows = desk.search_corpus(data, params.get('q', ''), params.get('agent', ''), params.get('limit', 40),
                                      warnings=warnings)
            return self._send(dict(results=rows, meta=dict(warnings=warnings)))
        if path in ('/api/context', '/api/ctx'):
            rows = desk.fetch_context(data, params.get('sid', ''), params.get('date', ''), params.get('agent', ''),
                                      params.get('msg_id', ''), params.get('around', 10), warnings=warnings)
            note = next((r['note'] for r in rows if r.get('note')), '')
            return self._send(dict(messages=rows, note=note, order_uncertain=any(r.get('order_uncertain') is True for r in rows),
                                   meta=dict(warnings=warnings)))
        self._error(404, '找不到这个页面。')

    def _submit(self, path):
        lengths = self.headers.get_all('Content-Length', [])
        if 'Transfer-Encoding' in self.headers or len(lengths) != 1 or not re.fullmatch('[0-9]+', lengths[0]):
            return self._error(400, '请提供准确的内容长度。')
        length = int(lengths[0])
        if length > _MAX_BODY:
            return self._error(413, '一次最多提交 64 KB 的内容。')
        raw = self.rfile.read(length)
        self._received = True
        try:
            fields = json.loads(raw.decode('utf-8'))
            if len(raw) != length or not isinstance(fields, dict):
                raise ValueError
            # 不让无效的 Unicode 或非有限数字进入记录。
            json.dumps(fields, ensure_ascii=False, allow_nan=False).encode('utf-8')
        except (ValueError, RecursionError):
            return self._error(400, '请提交有效的 JSON 对象。')
        with self.server.data_lock:
            if path == '/api/public/save':
                # 名片请求不经过私人操作账本，也不读取脱敏清单。
                op = memory._text(fields.get('op_id'), '操作编号')
                signature = chronicle._sig(fields)
                if self.server.public_ops.get(op, signature) != signature:
                    raise ValueError('这个操作编号已用于其他内容。')
                result = memory.save_public_draft(self.server.data_dir.parent, fields.get('text'),
                                                  confirmed=fields.get('confirmed'), op_id=op)
                self.server.public_ops[op] = signature
            else:
                result = _post(path, self.server.data_dir, self.server.project_dir, fields)
                if path == '/api/letters':
                    result['letter_count'] = memory.count_visible_letters(self.server.data_dir.parent)
            if result is not None and path not in ('/api/gate', '/api/gate/check'):
                self.server.desk_cache = self.server.window_cache = self.server.prepared_stamp = None
        if result is None:
            return self._error(404, '找不到这个操作。')
        self._send(dict(result, ok=True))

    def _handle(self):
        if not self._allowed():
            return self._error(403, '只接受本机工作台的请求，请重新打开页面。')
        try:
            url = urlsplit(self.path)
            if url.scheme or url.netloc:
                return self._error(403, '请通过本机地址访问工作台。')
            if self.command == 'POST':
                return self._submit(url.path)
            params = parse_qs(url.query, max_num_fields=10, keep_blank_values=url.path == '/api/desk')
            with self.server.data_lock:
                self._get(url.path, {k: v[0] for k, v in params.items()})
        except ConnectionError:
            pass
        except TimeoutError:
            self._error(408, '等待时间过长，请稍后再试。')
        except RedactionError as exc:
            self._error(500, str(exc))
        except memory.PublicReadOnly as exc:
            self._error(403, str(exc))
        except (TypeError, ValueError, OverflowError, RecursionError) as exc:
            message = str(exc)
            form_error = (self.path.partition('?')[0] in (*_REPORT_POSTS, *_ISOLATED) and
                          re.fullmatch(r'[\u4e00-\u9fff，、。 0-9]{1,60}。', message))
            if not form_error and message not in ('这个操作编号已用于其他内容。', '没有找到这件事，请刷新后再试。', '来信来源已排除或无法核实，已暂隐。'):
                message = '请检查提交的内容、日期和本地记录格式。'
            self._error(400, message)
        except OSError:
            self._error(500, '无法读写本地记录，请检查目录和文件权限。')

    do_GET = do_POST = _handle


def create_server(data_dir, port=0, project_dir=None):
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError('端口要填 0 到 65535 之间的整数。')
    server = _Server(('127.0.0.1', port), _Handler)
    server.token = secrets.token_hex(32)
    server.data_dir = Path(data_dir).absolute()
    server.public_ops = {}
    with _lock_guard:
        server.data_lock = _locks.setdefault(server.data_dir.resolve(), threading.RLock())
    server.project_dir = Path(project_dir).resolve() if project_dir else None
    server.desk_paths = [server.data_dir / name for name in _DESK_FILES]
    if server.project_dir and not common.is_inside_skill_dir(server.project_dir):
        server.desk_paths.append(server.project_dir / '.wordmirror/promises.jsonl')
    return server


def serve(data_dir, port=0, open_browser=True, project_dir=None):
    with create_server(data_dir, port, project_dir) as server:
        url = f'http://127.0.0.1:{server.server_port}/'
        print(f'言镜行动复盘：{url}  按 Ctrl+C 关闭。', flush=True)
        if open_browser:
            webbrowser.open(url)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
