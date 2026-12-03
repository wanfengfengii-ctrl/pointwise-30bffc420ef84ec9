import json
import socket
import sqlite3
import unittest
from contextlib import closing
from dataclasses import dataclass
from html.parser import HTMLParser
from http.client import RemoteDisconnected
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock, Thread
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from teaching.server import ServiceConfig, create_bench_server, create_teaching_server


TARGET = [[42, 65], [49, 64], [63, 86]]
BIND = ('127.0.0.1', 0)


@dataclass
class Reply:
    status: int
    body: bytes

    def json(self):
        return json.loads(self.body)

    def text(self):
        return self.body.decode('utf-8')


def _request(url, fields=None, *, accept='application/json', form=False):
    headers = {'Accept': accept}
    payload = None
    if fields is not None:
        headers['Content-Type'] = 'application/x-www-form-urlencoded' if form else 'application/json'
        payload = (urlencode(fields) if form else json.dumps(fields, ensure_ascii=False)).encode('utf-8')
    request = Request(url, data=payload, headers=headers)
    try:
        with urlopen(request, timeout=5) as response:
            return Reply(response.status, response.read())
    except HTTPError as error:
        with error:
            return Reply(error.code, error.read())


class _Running:
    def __init__(self, server):
        self.server = server
        self.url = f'http://127.0.0.1:{server.server_port}'
        self.thread = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.02}, daemon=True)
        self.thread.start()

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()


class _WireHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _disconnect(self):
        self.close_connection = True
        self.connection.shutdown(socket.SHUT_RDWR)

    def _forward(self):
        wire = self.server.wire
        with wire.lock:
            mode = wire.one_shot.pop(self.path, None)
            offline = wire.offline
            target = wire.target
        if offline or mode == 'before':
            self._disconnect()
            return
        payload = self.rfile.read(int(self.headers.get('Content-Length', '0'))) if self.command == 'POST' else None
        headers = {key: self.headers[key] for key in ('Content-Type', 'Accept', 'X-Station-Key') if key in self.headers}
        request = Request(target + self.path, data=payload, headers=headers, method=self.command)
        try:
            upstream = urlopen(request, timeout=4)
        except HTTPError as error:
            upstream = error
        with upstream:
            status = upstream.code
            content_type = upstream.headers['Content-Type']
            data = upstream.read()
        if mode == 'after':
            # The real station response was received after its handler committed.
            self._disconnect()
            return
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    do_GET = _forward
    do_POST = _forward


class Wire:
    def __init__(self, target):
        self.target = target
        self.lock = Lock()
        self.one_shot = {}
        self.offline = False
        proxy = ThreadingHTTPServer(BIND, _WireHandler)
        proxy.wire = self
        self.running = _Running(proxy)
        self.url = self.running.url

    def drop(self, path, when):
        with self.lock:
            self.one_shot[path] = when

    def set_offline(self, offline):
        with self.lock:
            self.offline = offline

    def retarget(self, target):
        with self.lock:
            self.target = target

    def close(self):
        self.running.close()


class _FormParser(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.forms = []
        self.active = None
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'form':
            self.active = values.get('action'), {}, []
        elif self.active and tag == 'input' and 'name' in values:
            self.active[1][values['name']] = values.get('value', '')
        elif self.active and tag == 'option' and 'value' in values:
            self.active[2].append(values['value'])

    def handle_endtag(self, tag):
        if tag == 'form' and self.active:
            self.forms.append(self.active)
            self.active = None


@dataclass
class BenchForm:
    side: str
    action: str
    fields: dict[str, str]
    choices: tuple[str, ...]


class Lab:
    def __init__(self):
        self.temp = TemporaryDirectory(prefix='baizhi-lab-')
        self.path = Path(self.temp.name)
        self.nodes = {}
        self.wires = {}
        try:
            self._start()
        except BaseException:
            self.close()
            raise

    def _start(self):
        key = 'local-fixture-station-key'
        early = ServiceConfig(self.path, {}, key)
        for side in ('left', 'right'):
            self.nodes[side] = _Running(create_bench_server(early, side, BIND))
            target = self.nodes[side].url
            if side in self.wires:
                self.wires[side].retarget(target)
            else:
                self.wires[side] = Wire(target)
        urls = {side: wire.url for side, wire in self.wires.items()}
        self.nodes['teaching'] = _Running(create_teaching_server(ServiceConfig(self.path, urls, key), BIND))

    def _stop(self):
        for service in ('teaching', 'right', 'left'):
            node = self.nodes.pop(service, None)
            if node is not None:
                node.close()

    def close(self):
        self._stop()
        for wire in self.wires.values():
            wire.close()
        self.temp.cleanup()

    def restart(self):
        self._stop()
        self._start()

    def call(self, service, path, data=None, *, html=False, form=False, wire=False):
        base = self.wires[service].url if wire else self.nodes[service].url
        return _request(base + path, data, accept='text/html' if html else 'application/json', form=form)

    def proof(self, **changes):
        data = {'left': ['L0', 'L1'], 'right': ['R0', 'R1', 'R2'],
                'left_baseline': 'L0', 'right_baseline': 'R0', 'target': TARGET}
        return self.call('teaching', '/proofs', {**data, **changes})

    def open_round(self, proof_id, left=('L0', 'L1'), right=('R0', 'R1')):
        return self.call('teaching', '/rounds', {'proof_id': proof_id, 'left': left, 'right': right})

    def form(self, side, rid):
        path = f'/bench/{side}/rounds/{rid}'
        response = self.call(side, path, html=True)
        if response.status != 200:
            raise AssertionError((path, response.status, response.text()))
        action = f'/bench/{side}/mount'
        for url, fields, choices in _FormParser(response.text()).forms:
            if url == action:
                return BenchForm(side, url, fields, tuple(choices))
        raise AssertionError(f'未找到 {action} 装片表单')

    def submit(self, form, card, request_id, *, wire=False):
        fields = {**form.fields, 'card_id': card, 'request_id': request_id}
        return self.call(form.side, form.action, fields, form=True, wire=wire)

    def submit_without_reply(self, form, card, request_id):
        self.wires[form.side].drop(form.action, 'after')
        try:
            result = self.submit(form, card, request_id, wire=True)
        except RemoteDisconnected:
            return
        raise AssertionError(f'本次浏览器应未收到响应，实际为 HTTP {result.status}')

    def change(self, rid, candidate='R2', *, html=False):
        return self.call('teaching', f'/rounds/{rid}/change', {'candidate': candidate}, html=html, form=True)

    def finish(self, rid, left_request, right_request):
        return self.call('teaching', f'/rounds/{rid}/finish',
                         {'left_request': left_request, 'right_request': right_request}, form=True)

    def count(self, service, table):
        allowed = {'proofs', 'rounds', 'page_offers', 'mounts', 'mount_receipts', 'finished_samples',
                   'reference_samples', 'card_revisions', 'station_settlements',
                   'light_rounds', 'light_readings', 'light_checks'}
        if table not in allowed:
            raise ValueError('未知检查表')
        with closing(sqlite3.connect(self.path / f'{service}.sqlite3')) as db:
            return db.execute(f'SELECT count(*) FROM {table}').fetchone()[0]


class LabCase(unittest.TestCase):
    def setUp(self):
        self.lab = Lab()
        self.addCleanup(self.lab.close)

    def result(self, reply, expected_status):
        self.assertEqual(reply.status, expected_status, reply.text())
        return reply.json()

    def sample_round(self):
        proof = self.result(self.lab.proof(), 201)
        return self.result(self.lab.open_round(proof['proof_id']), 201)

    def mount(self, side, rid, card, request_id):
        return self.result(self.lab.submit(self.lab.form(side, rid), card, request_id), 200)
