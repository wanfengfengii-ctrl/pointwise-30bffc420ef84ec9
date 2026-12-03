import argparse
import json
import secrets
import sqlite3
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass
from hmac import compare_digest
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from urllib.parse import parse_qs, unquote, urlsplit

from bench.changeover import ChangeInquiry, create_settlement_schema, settle_left_change
from bench.forms import handle_bench_page, handle_mount_post, handle_receipt_get
from bench.mounts import MountConflict, MountStore
from bench.options import OptionStore, ReceivedPage
from finish.evidence import FinishConflict
from finish.pages import handle_finish_post
from finish.records import RecordStore
from finish.service import FinishService
from materials.bootstrap import initialize_catalog
from materials.catalog import Catalog
from materials.frames import LEFT, RIGHT, parse_side
from proof.editions import ProofStore
from teaching.delivery import StationClient, StationUnavailable
from teaching.light import LightConflict, LightRoundStore, deliver_light_aware, deliver_round
from teaching.light_pages import (
    handle_light_check_post,
    handle_light_finish_post,
    handle_light_reading_post,
    handle_light_round_post,
    handle_record_get,
    round_get,
)
from teaching.pages import handle_change_post, handle_round_post, render_home
from teaching.rounds import RoundConflict, RoundStore


@dataclass(frozen=True)
class ServiceConfig:
    data_dir: Path
    station_urls: dict[str, str]
    station_key: str


@contextmanager
def _database(path):
    with closing(sqlite3.connect(path, timeout=5)) as db:
        db.execute('PRAGMA foreign_keys = ON')
        yield db


def _number(value, field, *, positive=False):
    if isinstance(value, str):
        value = value.strip()
        if value.isascii() and value.isdecimal():
            value = int(value)
    if type(value) is not int or (positive and not 1 <= value <= 2**63 - 1):
        raise ValueError(f'{field} 须为有效整数')
    return value


def _series(data, key, form_names):
    if key in data:
        return data[key]
    return [_number(data.get(name), name) for name in form_names]


def _summary(status, title, payload):
    contents = escape(json.dumps(payload, ensure_ascii=False, indent=2))
    return status, payload, f'<h1>{escape(title)}</h1><pre>{contents}</pre><p><a href="/">返回导教台</a></p>'


def _document(body):
    return f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>白沚科学馆</title><style>
    body {{font: 1rem/1.6 system-ui,sans-serif; margin: 0; background: #f2f6f4; color: #142d29}}
    main {{max-width: 58rem; margin: auto; padding: 1.5rem}}
    section {{padding: 1rem 1.2rem; margin: 1rem 0; background: #fff; border: 1px solid #b9cec6; border-radius: .6rem}}
    h1,h2 {{line-height: 1.2}} form {{display: flex; flex-wrap: wrap; align-items: end; gap: .8rem; margin: .6rem 0}}
    label {{display: grid; gap: .3rem}} input,select,button {{font: inherit; padding: .35rem .65rem}}
    input[type=number] {{width: 7rem}} button {{background: #205749; border: 1px solid #205749; border-radius: .3rem; color: white}}
    a {{color: #205749}} pre {{overflow: auto; background: #fff; padding: 1rem}}
    table {{border-collapse: collapse}} th,td {{border: 1px solid #b9cec6; padding: .35rem .6rem}}
    .status {{padding: .4rem .7rem; border-left: .25rem solid #a26618}}
    </style><main>{body}</main></html>'''


class _Handler(BaseHTTPRequestHandler):
    def _read_body(self):
        length = _number(self.headers.get('Content-Length', '0'), '请求长度')
        if not 0 <= length <= 65536:
            raise ValueError('请求长度超出范围')
        raw = self.rfile.read(length).decode('utf-8')
        if not raw:
            return {}
        content_type = self.headers.get_content_type()
        if content_type == 'application/json':
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise ValueError('JSON 请求须为对象')
            return data
        if content_type != 'application/x-www-form-urlencoded':
            raise ValueError('须提交 JSON 或 HTML 表单')
        fields = parse_qs(raw, keep_blank_values=True, strict_parsing=True, errors='strict')
        if any(len(values) != 1 for values in fields.values()):
            raise ValueError('表单字段重复')
        return {key: values[0] for key, values in fields.items()}

    def _respond(self):
        parts = [unquote(part) for part in urlsplit(self.path).path.split('/') if part]
        headers = self.headers
        internal = parts[:1] == ['internal']
        wants_json = (internal or 'application/json' in headers.get('Accept', '')
                      or headers.get_content_type() == 'application/json')
        try:
            if internal and not compare_digest(headers.get('X-Station-Key', '').encode(),
                                               self.server.station_key.encode()):
                status, payload, body = self._error(403, '站间请求未通过核验')
            else:
                data = self._read_body() if self.command == 'POST' else {}
                status, payload, body = self.server.dispatch(self.command, parts, data)
        except (RoundConflict, MountConflict, FinishConflict, LightConflict) as error:
            status, payload, body = self._error(409, str(error))
        except LookupError as error:
            # Missing internal fields are a malformed payload, not a missing receipt.
            if isinstance(error, KeyError):
                status, payload, body = self._error(400, f'缺少字段 {error.args[0]}')
            else:
                status, payload, body = self._error(404, str(error))
        except ValueError as error:
            status, payload, body = self._error(400, str(error))
        except StationUnavailable as error:
            status, payload, body = self._error(503, str(error))
        if wants_json:
            content_type = 'application/json; charset=utf-8'
            content = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        else:
            content_type = 'text/html; charset=utf-8'
            content = _document(body).encode('utf-8')
        try:
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(content)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(content)
        except (BrokenPipeError, ConnectionResetError):
            return

    def _error(self, status, message):
        return status, {'error': message}, f'<h1>{escape(message)}</h1>'

    do_GET = _respond
    do_POST = _respond


class _LabServer(ThreadingHTTPServer):
    def __init__(self, address, dispatch, key):
        self.dispatch = dispatch
        self.station_key = key
        super().__init__(address, _Handler)


def _teaching_stores(db):
    catalog = Catalog(db)
    proofs = ProofStore(db, catalog)
    return catalog, proofs, RoundStore(db, proofs), RecordStore(db)


def create_teaching_server(config, address=('127.0.0.1', 8040)):
    config.data_dir.mkdir(parents=True, exist_ok=True)
    path = config.data_dir / 'teaching.sqlite3'
    client = StationClient(config.station_urls, config.station_key)
    with _database(path) as db:
        initialize_catalog(db)
        _, proofs, rounds, records = _teaching_stores(db)
        proofs.create_schema()
        rounds.create_schema()
        records.create_schema()
        lights = LightRoundStore(db)
        lights.create_schema()
        deliver_light_aware(rounds, lights, client)

    def dispatch(method, parts, data):
        with _database(path) as db:
            catalog, proofs, rounds, records = _teaching_stores(db)
            lights = LightRoundStore(db)
            finish = FinishService(rounds, client, records)
            match method, parts:
                case 'GET', []:
                    return 200, {'stations': config.station_urls}, render_home()
                case 'POST', ['cards']:
                    card = catalog.save_card(
                        data.get('card_id'), data.get('side'), _series(data, 'channels', ('c0', 'c1', 'c2')),
                        data.get('reference'), data.get('reference_label') if data.get('reference_label') != '' else None,
                    )
                    return _summary(201, '馆方色卡修订已保存', asdict(card))
                case 'GET', ['cards', card_id]:
                    return _summary(200, '现行色卡', asdict(catalog.read_revision(card_id)))
                case 'GET', ['cards', card_id, 'revisions', revision]:
                    card = catalog.read_revision(card_id, _number(revision, '修订号', positive=True))
                    return _summary(200, '历史色卡', asdict(card))
                case 'POST', ['proofs']:
                    target = data.get('target') if 'target' in data else [
                        [_number(data.get(f'lo{index}'), '目标下界'), _number(data.get(f'hi{index}'), '目标上界')]
                        for index in range(3)
                    ]
                    proof = proofs.create_proof(data.get('left'), data.get('right'), data.get('left_baseline'),
                                                data.get('right_baseline'), target)
                    return _summary(201, '校样已冻结', proof.to_wire())
                case 'GET', ['proofs', proof_id]:
                    proof = proofs.read_proof(_number(proof_id, '校样号', positive=True))
                    return _summary(200, '冻结校样', proof.to_wire())
                case 'POST', ['rounds']:
                    data['proof_id'] = _number(data.get('proof_id'), '校样号', positive=True)
                    return handle_round_post(rounds, client, data)
                case 'POST', ['light-rounds']:
                    return handle_light_round_post(rounds, lights, records, client, data)
                case 'GET', ['rounds', round_id]:
                    rid = _number(round_id, '轮号', positive=True)
                    return round_get(rounds, lights, records, client.urls, rid)
                case 'POST', ['rounds', round_id, 'deliver']:
                    rid = _number(round_id, '轮号', positive=True)
                    rounds.get_round(rid)
                    deliver_round(rounds, lights, client, rid)
                    return round_get(rounds, lights, records, client.urls, rid)
                case 'POST', ['rounds', round_id, 'change']:
                    rid = _number(round_id, '轮号', positive=True)
                    if lights.get_config(rid) is not None:
                        raise RoundConflict('测光轮沿用原装片，禁止普通右侧增选')
                    return handle_change_post(rounds, client, rid, data)
                case 'POST', ['rounds', round_id, 'light-check']:
                    rid = _number(round_id, '轮号', positive=True)
                    return handle_light_check_post(rounds, lights, records, client, rid, data)
                case 'POST', ['rounds', round_id, 'light-reading']:
                    rid = _number(round_id, '轮号', positive=True)
                    return handle_light_reading_post(rounds, lights, records, client, rid, data)
                case 'POST', ['rounds', round_id, 'finish']:
                    rid = _number(round_id, '轮号', positive=True)
                    if lights.get_config(rid) is not None:
                        return handle_light_finish_post(rounds, lights, records, client, rid, data)
                    return handle_finish_post(finish, rid, data)
                case 'GET', ['records', record_id]:
                    rid = _number(record_id, '单号', positive=True)
                    return handle_record_get(finish, rid)
        raise LookupError('无此导教通道')

    return _LabServer(address, dispatch, config.station_key)


def create_bench_server(config, side, address=None):
    side = parse_side(side)
    if address is None:
        address = ('127.0.0.1', 8041 if side == LEFT else 8042)
    config.data_dir.mkdir(parents=True, exist_ok=True)
    path = config.data_dir / f'{side}.sqlite3'
    with _database(path) as db:
        options = OptionStore(db, side)
        options.create_schema()
        MountStore(db, options).create_schema()
        if side == LEFT:
            create_settlement_schema(db)

    def dispatch(method, parts, data):
        with _database(path) as db:
            options = OptionStore(db, side)
            mounts = MountStore(db, options)
            match method, parts:
                case 'GET', []:
                    return 200, {'side': side}, f'<h1>{side} 工位</h1><p>请从导教轮次页打开本站表单。</p>'
                case 'POST', ['internal', 'pages']:
                    try:
                        page = options.install_page(ReceivedPage.from_wire(data))
                    except TypeError as error:
                        raise ValueError('正式页载荷无效') from error
                    return 200, asdict(page), ''
                case 'POST', ['internal', 'change'] if side == LEFT:
                    try:
                        inquiry = ChangeInquiry.from_wire(data)
                    except TypeError as error:
                        raise ValueError('换样核定载荷无效') from error
                    settlement = settle_left_change(db, options, mounts, inquiry)
                    return 200, asdict(settlement), ''
                case 'GET', ['internal', 'receipts', request_id]:
                    return handle_receipt_get(mounts.receipts, request_id)
                case 'GET', ['bench', selected, 'rounds', round_id] if selected == side:
                    return handle_bench_page(options, mounts, _number(round_id, '轮号', positive=True))
                case 'POST', ['bench', selected, 'mount'] if selected == side:
                    data['round_id'] = _number(data.get('round_id'), '轮号', positive=True)
                    return handle_mount_post(mounts, data)
                case 'GET', ['bench', selected, 'receipts', request_id] if selected == side:
                    return handle_receipt_get(mounts.receipts, request_id)
        raise LookupError('无此工位通道')

    return _LabServer(address, dispatch, config.station_key)


def main(argv=None):
    parser = argparse.ArgumentParser(description='白沚科学馆透色实验 HTTP 服务')
    parser.add_argument('role', choices=('all', 'teaching', LEFT, RIGHT), nargs='?', default='all')
    parser.add_argument('--data', type=Path, default=Path('lab-data'))
    parser.add_argument('--station-key')
    parser.add_argument('--teaching-port', type=int, default=8040)
    parser.add_argument('--left-port', type=int, default=8041)
    parser.add_argument('--right-port', type=int, default=8042)
    args = parser.parse_args(argv)
    if args.role != 'all' and not args.station_key:
        parser.error('分别运行时须为各角色提供相同的 --station-key')
    ports = {LEFT: args.left_port, RIGHT: args.right_port}
    config = ServiceConfig(args.data, {side: f'http://127.0.0.1:{port}' for side, port in ports.items()},
                           args.station_key or secrets.token_hex(24))
    benches = []
    primary = None
    try:
        if args.role == 'all':
            for side, port in ports.items():
                server = create_bench_server(config, side, ('127.0.0.1', port))
                thread = Thread(target=server.serve_forever, daemon=True)
                thread.start()
                benches.append((server, thread))
        if args.role in ('all', 'teaching'):
            primary = create_teaching_server(config, ('127.0.0.1', args.teaching_port))
        else:
            primary = create_bench_server(config, args.role, ('127.0.0.1', ports[args.role]))
        print(f'{args.role} · http://127.0.0.1:{primary.server_port}/', flush=True)
        primary.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if primary is not None:
            primary.server_close()
        for server, thread in reversed(benches):
            server.shutdown()
            server.server_close()
            thread.join()


if __name__ == '__main__':
    main()
