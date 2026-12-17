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
import render


_MAX_BODY = 64 * 1024
_CSP = ("default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; "
        "img-src data:; connect-src 'self'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")


_locks = WeakValueDictionary()
_lock_guard = threading.Lock()


_DESK_FILES = ('corpus_dedup.jsonl', 'ai_messages.jsonl', 'stats_agents.json', 'themes.json',
               'theme_links.jsonl', actions.BETS, actions.FREEZES, 'promises.jsonl', 'user_writebacks.jsonl',
               'profile/lines.md', 'profile/note.md', 'profile/insights.jsonl', 'profile/ai-eyes.md',
               'privacy/exclude.json', 'privacy/redact.txt', 'layers/redact_list.json')


def _fingerprint(paths):
    stamps = []
    for path in paths:
        try:
            stat = path.stat()
        except FileNotFoundError:
            stamps.append((False, 0, 0))
        else:
            stamps.append((True, stat.st_mtime_ns, stat.st_size))
    return desk._day(), tuple(stamps)


class _Server(ThreadingHTTPServer):
    request_queue_size = 64
    desk_cache = None

    def desk_payload(self, period, export=False):
        # 调用时持有 data_lock。外部程序也可能同时更新文件，读完要再核对一次。
        period = period if period in desk.RANGES else '30d'
        stamp = _fingerprint(self.desk_paths)
        if self.desk_cache is None or stamp != self.desk_cache[0]:
            self.desk_cache = None
            for _ in range(2):
                data = desk.build_desk_payload(self.data_dir, period, self.project_dir, include_offline_snapshots=True)
                current = _fingerprint(self.desk_paths)
                if current == stamp:
                    break
                stamp = current
            else:
                raise OSError('本地记录正在更新，请稍后再试。')
            snapshots = data.pop('offline_snapshots')
            fields = next(view.keys() for view in snapshots.values() if view)
            snapshots[period] = {k: data[k] for k in fields}
            views = {key: dict(data, **view, offline_snapshots={}) for key, view in snapshots.items()}
            self.desk_cache = (stamp, views, snapshots)
        _, views, snapshots = self.desk_cache
        if export:
            return dict(views[period], offline_snapshots={**snapshots, period: None})
        return views[period]

    def desk_page(self, period, export):
        payload = self.desk_payload(period, export)
        token = desk._page_payload.set((self.data_dir, self.project_dir, payload['range'], export, payload))
        try:
            return render.build_desk_page(self.data_dir, payload['range'], self.project_dir, live=not export,
                                          standalone=export, token='' if export else self.token)
        finally:
            desk._page_payload.reset(token)

    def server_bind(self):
        # 不用 HTTPServer 默认的主机名反查，避免向本机以外的 DNS 服务发请求。
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address
        self.hosts = {f'{host}:{self.server_port}' for host in ('127.0.0.1', 'localhost')}
        self.origins = {'http://' + host for host in self.hosts}


def _post(path, data, project, fields):
    policy = desk.Privacy(data)

    def text(name, default=''):
        value = fields.get(name, default)
        if not isinstance(value, str):
            raise ValueError('请检查表单里的文字。')
        return value.strip()

    if path == '/api/gate/check':
        keywords = fields.get('keywords', '')
        if not isinstance(keywords, str) and not (isinstance(keywords, list) and all(isinstance(k, str) for k in keywords)):
            raise ValueError('请用逗号分开关键词。')
        return actions.build_gate_pack(data, text('idea'), keywords, fields.get('months', 12), project)
    common.assert_not_in_skill_dir(data)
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
        return desk.add_offline_writeback(data, text('msg'), text('topic'), text('date') or None, text('ref'))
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
        self.send_header('Content-Security-Policy', _CSP)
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
        if self.command != 'POST':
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
            if value not in self.server.origins and not (name == 'Referer' and any(
                    value.startswith(origin + '/') for origin in self.server.origins)):
                return False
        return True

    def _get(self, path, params):
        data, project = self.server.data_dir, self.server.project_dir
        period = params.get('range', '30d')
        if path == '/favicon.ico':
            return self._send('', 204, html=True)
        if path in ('/', '/desk.html', '/api/export'):
            export = path == '/api/export'
            page = self.server.desk_page(period, export)
            if not page:
                return self._error(503, '工作台模板还没准备好，请检查 assets/templates/press_desk.html。')
            return self._send(page[1], html=True, download=export)
        if path in ('/archive', '/eyes', '/index.html', '/ai-eyes.html'):
            eyes = path in ('/eyes', '/ai-eyes.html')
            file = data.parent / 'products/html' / ('ai-eyes.html' if eyes else 'index.html')
            policy = desk.Privacy(data)
            if file.is_file() and not (policy.agents or policy.dirs):
                content = file.read_text(encoding='utf-8')
            else:
                page = render.build_archive_page(data, project, eyes, policy)
                content = page[1] if page else '<!doctype html><meta charset="utf-8"><p>还没有可展示的对话。</p>'
            return self._send(policy.clean(content), html=True)
        if path == '/api/desk':
            return self._send(self.server.desk_payload(period))
        warnings = []
        if path == '/api/search':
            rows = desk.search_corpus(data, params.get('q', ''), params.get('agent', ''), params.get('limit', 40),
                                      warnings=warnings)
            return self._send(dict(results=rows, meta=dict(warnings=warnings)))
        if path == '/api/ctx':
            rows = desk.fetch_context(data, params.get('sid', ''), params.get('date', ''), params.get('agent', ''),
                                      params.get('msg_id', ''), params.get('around', 10), warnings=warnings)
            note = next((r['note'] for r in rows if r.get('note')), '')
            return self._send(dict(messages=rows, note=note, meta=dict(warnings=warnings)))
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
            result = _post(path, self.server.data_dir, self.server.project_dir, fields)
            if result is not None and path != '/api/gate/check':
                self.server.desk_cache = None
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
            params = parse_qs(url.query, max_num_fields=10)
            with self.server.data_lock:
                self._get(url.path, {k: v[0] for k, v in params.items()})
        except ConnectionError:
            pass
        except TimeoutError:
            self._error(408, '等待时间过长，请稍后再试。')
        except (TypeError, ValueError, OverflowError):
            self._error(400, '请检查提交的内容、日期和本地记录格式。')
        except OSError:
            self._error(500, '无法读写本地记录，请检查目录和文件权限。')

    do_GET = do_POST = _handle


def create_server(data_dir, port=0, project_dir=None):
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError('端口要填 0 到 65535 之间的整数。')
    server = _Server(('127.0.0.1', port), _Handler)
    server.token = secrets.token_hex(32)
    server.data_dir = Path(data_dir).resolve()
    with _lock_guard:
        server.data_lock = _locks.setdefault(server.data_dir, threading.RLock())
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
