"""白沚科学馆单次测光轮：灯档固定、每轮每通道只实测一次。

判定口径见 LIGHT.md：
- 参照预测 = 参照片通道值 × 灯档增益 // 100；
- 合框先按原公式取名义合色，再逐通道乘增益并向下取整；
- 通道对组合具判定力，当且仅当同一预测读值所对应的全部灯档
  对该组合的冻结目标结论一致。
"""
import json
import sqlite3
from dataclasses import asdict, dataclass

from finish.evidence import FinishConflict, verify_halves
from materials.cards import required_text
from materials.frames import LEFT, RIGHT
from proof.targets import matches_target
from proof.transmission import transmit_color
from teaching.delivery import StationUnavailable, deliver_confirmed_pages
from teaching.publication import PageOffer
from teaching.rounds import RoundOffer


class LightConflict(ValueError):
    """测光轮业务冲突，HTTP 映射 409。"""


MODE_REFERENCE = 'reference'
MODE_ASSEMBLED = 'assembled'
OBJECT_REFERENCE = 'reference'
OBJECT_ASSEMBLED = 'assembled'
STATUS_VALID = 'valid'
STATUS_ANOMALY = 'instrument_anomaly'

MIN_LAMPS = 2
MAX_LAMPS = 4


@dataclass(frozen=True)
class LampGear:
    name: str
    gain: tuple[int, int, int]


@dataclass(frozen=True)
class LightPlan:
    mode: str
    ref_channel: int | None
    asm_channels: dict[tuple[str, str], tuple[int, ...]]


@dataclass(frozen=True)
class LightConfig:
    round_id: int
    mode: str
    ref_channel: int | None
    reference: tuple[int, int, int]
    lamps: tuple[LampGear, ...]

    def lamp(self, name):
        for lamp in self.lamps:
            if lamp.name == name:
                return lamp
        raise LookupError(f'灯档 {name} 不在本轮获准登记中')


@dataclass(frozen=True)
class LightCheck:
    round_id: int
    left_request: str
    right_request: str
    channel: int


@dataclass(frozen=True)
class LightReading:
    request_id: str
    round_id: int
    object: str
    channel: int
    value: int
    left_request: str | None
    right_request: str | None
    status: str
    possible_lamps: tuple[str, ...]
    predictions: dict[str, int]
    params: str | None = None


def as_int(value, field, *, positive=False, maximum=100):
    if isinstance(value, str):
        text = value.strip()
        if not (text.isascii() and text.isdecimal()):
            raise ValueError(f'{field} 须为有效整数')
        value = int(text)
    if type(value) is not int:
        raise ValueError(f'{field} 须为有效整数')
    if positive and value < 1:
        raise ValueError(f'{field} 须为正整数')
    if maximum is not None and not 0 <= value <= maximum:
        raise ValueError(f'{field} 须为 0–{maximum} 的整数')
    return value


def parse_channel_triple(values, label):
    if isinstance(values, str):
        # 兼容 "1,1,100" 形式；常规表单使用三个独立字段。
        values = values.split(',')
    if not isinstance(values, (list, tuple)) or len(values) != 3:
        raise ValueError(f'{label} 须为三个通道整数')
    return tuple(as_int(value, f'{label} 通道 {index}') for index, value in enumerate(values))


def parse_lamps(data):
    """解析 JSON lamps=[{name,gain}] 或表单 lamp0_name/lamp0_c0..lamp3_*。"""
    raw = data.get('lamps')
    lamps = []
    if raw is not None:
        if not isinstance(raw, list) or not MIN_LAMPS <= len(raw) <= MAX_LAMPS:
            raise ValueError(f'候选灯档须登记 {MIN_LAMPS} 至 {MAX_LAMPS} 个')
        for item in raw:
            if not isinstance(item, dict):
                raise ValueError('每个灯档须为含 name 与 gain 的对象')
            name = required_text(item.get('name'), '灯档名称')
            gain = parse_channel_triple(item.get('gain'), f'灯档 {name} 增益')
            lamps.append(LampGear(name, gain))
    else:
        for index in range(MAX_LAMPS):
            raw_name = data.get(f'lamp{index}_name')
            name = raw_name.strip() if isinstance(raw_name, str) else raw_name
            gain_fields = [data.get(f'lamp{index}_c{channel}') for channel in range(3)]
            blank_gain = all(
                value is None or (isinstance(value, str) and not value.strip())
                for value in gain_fields
            )
            if name is None or (isinstance(name, str) and not name):
                if not blank_gain:
                    raise ValueError(f'第 {index + 1} 档只填了增益：灯档须整组填写或整组留空')
                continue
            name = required_text(name, f'第 {index + 1} 档灯档名称')
            if blank_gain:
                raise ValueError(f'灯档 {name} 的三个增益须整组填写')
            gain = parse_channel_triple(gain_fields, f'灯档 {name} 增益')
            lamps.append(LampGear(name, gain))
        if not MIN_LAMPS <= len(lamps) <= MAX_LAMPS:
            raise ValueError(f'候选灯档须登记 {MIN_LAMPS} 至 {MAX_LAMPS} 个，未用档整组留空')
    names = [lamp.name for lamp in lamps]
    if len(set(names)) != len(names):
        raise ValueError('灯档名称在本轮内须唯一且非空')
    return tuple(lamps)


def parse_reference(data):
    if data.get('reference') is not None:
        return parse_channel_triple(data['reference'], '参照片透射值')
    return parse_channel_triple(
        [data.get(f'ref{channel}') for channel in range(3)], '参照片透射值'
    )


def reference_prediction(reference, gain, channel):
    return reference[channel] * gain[channel] // 100


def nominal_color(left_channels, right_channels):
    return transmit_color(left_channels, right_channels)


def gain_applied_color(nominal, gain):
    return tuple(nominal[channel] * gain[channel] // 100 for channel in range(3))


def lamp_conclusion(proof, left_id, right_id, lamp):
    left = proof.card_for(LEFT, left_id).channels
    right = proof.card_for(RIGHT, right_id).channels
    color = gain_applied_color(nominal_color(left, right), lamp.gain)
    return matches_target(color, proof.target), color


def _groups_agree(predictions, conclusions):
    groups = {}
    for name, predicted in predictions.items():
        groups.setdefault(predicted, []).append(name)
    return all(len({conclusions[name] for name in names}) == 1 for names in groups.values())


def reference_channel_judgeable(proof, combo, lamps, reference, channel):
    predictions = {lamp.name: reference_prediction(reference, lamp.gain, channel) for lamp in lamps}
    conclusions = {
        lamp.name: lamp_conclusion(proof, combo[0], combo[1], lamp)[0] for lamp in lamps
    }
    return _groups_agree(predictions, conclusions)


def assembled_predictions(proof, combo, lamps, channel):
    left = proof.card_for(LEFT, combo[0]).channels
    right = proof.card_for(RIGHT, combo[1]).channels
    nominal = nominal_color(left, right)
    return {lamp.name: nominal[channel] * lamp.gain[channel] // 100 for lamp in lamps}


def assembled_channel_judgeable(proof, combo, lamps, channel):
    predictions = assembled_predictions(proof, combo, lamps, channel)
    conclusions = {
        lamp.name: lamp_conclusion(proof, combo[0], combo[1], lamp)[0] for lamp in lamps
    }
    return _groups_agree(predictions, conclusions)


def plan_light_round(proof, left_ids, right_ids, lamps, reference):
    """Choose the adopted mode and approved channel(s).

    Reference mode needs one channel that judges every cartesian combo.
    Assembled mode needs at least one judgeable channel per combo (they may
    differ). Reference is preferred when both are feasible.
    """
    combos = [(left_id, right_id) for left_id in left_ids for right_id in right_ids]
    ref_channels = [
        channel for channel in range(3)
        if all(reference_channel_judgeable(proof, combo, lamps, reference, channel)
               for combo in combos)
    ]
    asm_channels = {}
    for combo in combos:
        asm_channels[combo] = tuple(
            channel for channel in range(3)
            if assembled_channel_judgeable(proof, combo, lamps, channel)
        )
    if ref_channels:
        return LightPlan(MODE_REFERENCE, min(ref_channels), asm_channels)
    if all(asm_channels[combo] for combo in combos):
        return LightPlan(MODE_ASSEMBLED, None, asm_channels)
    blocked = [f'{left}/{right}' for (left, right), channels in asm_channels.items() if not channels]
    detail = []
    if not ref_channels:
        detail.append('装前参照没有对全部组合同具判定力的通道')
    if blocked:
        detail.append('装后合框以下组合无具判定力通道：' + '、'.join(blocked))
    raise LightConflict('两种测光方式均无解（' + '；'.join(detail)
                       + '）；不得删减初选后代开，本轮不发页')


class LightRoundStore:
    def __init__(self, db):
        self.db = db

    def create_schema(self):
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS light_rounds (
                round_id INTEGER PRIMARY KEY REFERENCES rounds (round_id),
                mode TEXT NOT NULL CHECK (mode IN ('reference', 'assembled')),
                ref_channel INTEGER CHECK (ref_channel IS NULL OR ref_channel BETWEEN 0 AND 2),
                reference TEXT NOT NULL,
                lamps TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS light_checks (
                round_id INTEGER NOT NULL REFERENCES rounds (round_id),
                left_request TEXT NOT NULL,
                right_request TEXT NOT NULL,
                channel INTEGER NOT NULL CHECK (channel BETWEEN 0 AND 2),
                checked_at TEXT NOT NULL DEFAULT (datetime('now')),
                PRIMARY KEY (round_id, left_request, right_request)
            );
            CREATE TABLE IF NOT EXISTS light_readings (
                request_id TEXT PRIMARY KEY,
                round_id INTEGER NOT NULL REFERENCES rounds (round_id),
                object TEXT NOT NULL CHECK (object IN ('reference', 'assembled')),
                channel INTEGER NOT NULL CHECK (channel BETWEEN 0 AND 2),
                value INTEGER NOT NULL CHECK (value BETWEEN 0 AND 100),
                left_request TEXT,
                right_request TEXT,
                status TEXT NOT NULL CHECK (status IN ('valid', 'instrument_anomaly')),
                possible_lamps TEXT NOT NULL,
                predictions TEXT NOT NULL,
                params TEXT NOT NULL,
                UNIQUE (round_id)
            );
        ''')

    def create_round(self, rounds, proof, left_ids, right_ids, plan, lamps, reference):
        """Insert the ordinary round/pages and the frozen light configuration
        in one transaction. Feasibility was settled before any write."""
        with self.db:
            round_id = self.db.execute(
                'INSERT INTO rounds (proof_id) VALUES (?)', (proof.proof_id,)
            ).lastrowid
            left_page = PageOffer.issued(
                round_id, proof.proof_id, LEFT, 1, proof.left_baseline, sorted(left_ids)
            )
            right_page = PageOffer.issued(
                round_id, proof.proof_id, RIGHT, 1, proof.right_baseline, sorted(right_ids)
            )
            rounds.publication.record_pages((left_page, right_page))
            self.db.execute(
                'INSERT INTO light_rounds (round_id, mode, ref_channel, reference, lamps) '
                'VALUES (?, ?, ?, ?, ?)',
                (round_id, plan.mode, plan.ref_channel,
                 json.dumps(list(reference), ensure_ascii=False),
                 json.dumps([asdict(lamp) for lamp in lamps], ensure_ascii=False)),
            )
        return RoundOffer(round_id, proof.proof_id, left_page, right_page)

    def get_config(self, round_id):
        row = self.db.execute(
            'SELECT mode, ref_channel, reference, lamps FROM light_rounds WHERE round_id = ?',
            (round_id,),
        ).fetchone()
        if row is None:
            return None
        lamps = tuple(
            LampGear(item['name'], tuple(item['gain']))
            for item in json.loads(row[3])
        )
        return LightConfig(round_id, row[0], row[1], tuple(json.loads(row[2])), lamps)

    def save_check(self, round_id, left_request, right_request, channel):
        with self.db:
            self.db.execute('''
                INSERT INTO light_checks (round_id, left_request, right_request, channel)
                VALUES (?, ?, ?, ?)
                ON CONFLICT (round_id, left_request, right_request)
                DO UPDATE SET channel = excluded.channel, checked_at = datetime('now')
            ''', (round_id, left_request, right_request, channel))

    def get_check(self, round_id):
        row = self.db.execute('''
            SELECT round_id, left_request, right_request, channel
            FROM light_checks WHERE round_id = ? ORDER BY checked_at DESC LIMIT 1
        ''', (round_id,)).fetchone()
        return LightCheck(*row) if row is not None else None

    @staticmethod
    def _reading_from_row(row):
        (request_id, round_id, obj, channel, value, left_request, right_request,
         status, possible, predictions, params) = row
        return LightReading(
            request_id, round_id, obj, channel, value, left_request, right_request,
            status, tuple(json.loads(possible)), json.loads(predictions), params,
        )

    def get_reading(self, request_id):
        row = self.db.execute('SELECT * FROM light_readings WHERE request_id = ?',
                              (request_id,)).fetchone()
        return self._reading_from_row(row) if row is not None else None

    def get_round_reading(self, round_id):
        row = self.db.execute('SELECT * FROM light_readings WHERE round_id = ?',
                              (round_id,)).fetchone()
        return self._reading_from_row(row) if row is not None else None

    def save_reading(self, reading, params):
        with self.db:
            try:
                self.db.execute('''
                    INSERT INTO light_readings
                        (request_id, round_id, object, channel, value, left_request,
                         right_request, status, possible_lamps, predictions, params)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ''', (reading.request_id, reading.round_id, reading.object, reading.channel,
                      reading.value, reading.left_request, reading.right_request,
                      reading.status, json.dumps(list(reading.possible_lamps), ensure_ascii=False),
                      json.dumps(reading.predictions, ensure_ascii=False, sort_keys=True),
                      params))
            except sqlite3.IntegrityError as error:
                raise LightConflict('本轮已有读数或读数请求号已被占用') from error
        return reading


def reading_wire(reading):
    return {
        'request_id': reading.request_id,
        'round_id': reading.round_id,
        'object': reading.object,
        'channel': reading.channel,
        'value': reading.value,
        'left_request': reading.left_request,
        'right_request': reading.right_request,
        'status': reading.status,
        'possible_lamps': list(reading.possible_lamps),
        'predictions': reading.predictions,
    }


def open_light_round(rounds, lights, data):
    proof_id = as_int(data.get('proof_id'), '校样号', positive=True, maximum=None)
    proof, left_ids, right_ids = rounds.prepare_open(
        proof_id, data.get('left'), data.get('right')
    )
    lamps = parse_lamps(data)
    reference = parse_reference(data)
    plan = plan_light_round(proof, left_ids, right_ids, lamps, reference)
    offer = lights.create_round(rounds, proof, left_ids, right_ids, plan, lamps, reference)
    return offer, lights.get_config(offer.round_id), plan


def verify_assembled_pair(rounds, client, round_id, left_request, right_request):
    offer = rounds.get_round(round_id)
    proof = rounds.proofs.read_proof(offer.proof_id)
    halves = verify_halves(offer, proof, rounds.publication, client,
                           left_request, right_request)
    return offer, proof, halves


def check_assembled(rounds, lights, client, round_id, data):
    config = lights.get_config(round_id)
    if config is None:
        raise LookupError('无此测光轮')
    if config.mode != MODE_ASSEMBLED:
        raise LightConflict('装前参照轮的可测对象与通道已在轮次页给出，无需核验两执')
    left_request = required_text(data.get('left_request'), '左台原请求号')
    right_request = required_text(data.get('right_request'), '右台原请求号')
    _offer, proof, halves = verify_assembled_pair(
        rounds, client, round_id, left_request, right_request
    )
    combo = (halves.left_card.card_id, halves.right_card.card_id)
    good = [
        channel for channel in range(3)
        if assembled_channel_judgeable(proof, combo, config.lamps, channel)
    ]
    if not good:
        raise LightConflict('该实际组合在本轮灯档下没有具判定力的通道')
    channel = min(good)
    lights.save_check(round_id, left_request, right_request, channel)
    return {
        'round_id': round_id,
        'object': OBJECT_ASSEMBLED,
        'channel': channel,
        'left_request': left_request,
        'right_request': right_request,
    }


def _canonical_params(round_id, obj, channel, value, left_request, right_request):
    return json.dumps(
        {'round_id': round_id, 'object': obj, 'channel': channel, 'value': value,
         'left_request': left_request, 'right_request': right_request},
        ensure_ascii=False, sort_keys=True,
    )


def submit_reading(rounds, lights, client, round_id, data):
    config = lights.get_config(round_id)
    if config is None:
        raise LookupError('无此测光轮')
    body_round = as_int(data.get('round_id'), '轮号', positive=True, maximum=None)
    if body_round != round_id:
        raise LightConflict('读数表单的轮号与入口轮次不一致')
    request_id = required_text(data.get('request_id'), '读数请求号')
    obj = required_text(data.get('object'), '测光对象')
    if obj not in (OBJECT_REFERENCE, OBJECT_ASSEMBLED):
        raise ValueError('测光对象须为 reference 或 assembled')
    channel = as_int(data.get('channel'), '通道')
    if channel not in (0, 1, 2):
        raise ValueError('通道编号须为 0、1、2')
    value = as_int(data.get('value'), '读数')
    left_request = data.get('left_request')
    right_request = data.get('right_request')
    left_request = required_text(left_request, '左台原请求号') if left_request not in (None, '') else None
    right_request = required_text(right_request, '右台原请求号') if right_request not in (None, '') else None

    params = _canonical_params(round_id, obj, channel, value, left_request, right_request)
    existing = lights.get_reading(request_id)
    if existing is not None:
        if existing.round_id != round_id:
            raise LightConflict('该读数请求号已在另一轮次受理，禁止串轮复用')
        if existing.params != params:
            raise LightConflict('同读数请求号已按不同参数受理；改参须换新读数请求号')
        return existing, True

    if lights.get_round_reading(round_id) is not None:
        raise LightConflict('本轮已收过唯一一次实测读数，不能改读或再次测光')

    if config.mode == MODE_REFERENCE:
        if obj != OBJECT_REFERENCE:
            raise LightConflict('装前参照轮只收参照对象的实读')
        if channel != config.ref_channel:
            raise LightConflict(f'参照轮只获准通道 {config.ref_channel} 的实读，错通道拒绝')
        predictions = {
            lamp.name: reference_prediction(config.reference, lamp.gain, channel)
            for lamp in config.lamps
        }
    else:
        if obj != OBJECT_ASSEMBLED:
            raise LightConflict('装后合框轮只收合框对象的实读')
        if left_request is None or right_request is None:
            raise LightConflict('合框实读须提交对应的 left_request 与 right_request')
        _offer, proof, halves = verify_assembled_pair(
            rounds, client, round_id, left_request, right_request
        )
        good = [
            c for c in range(3)
            if assembled_channel_judgeable(
                proof, (halves.left_card.card_id, halves.right_card.card_id),
                config.lamps, channel,
            )
        ]
        if channel not in good:
            raise LightConflict('实读通道对该实际组合不具判定力，错通道或未核两执拒绝')
        nominal = nominal_color(halves.left_card.channels, halves.right_card.channels)
        predictions = {
            lamp.name: nominal[channel] * lamp.gain[channel] // 100
            for lamp in config.lamps
        }

    possible = tuple(name for name in (lamp.name for lamp in config.lamps)
                     if predictions[name] == value)
    status = STATUS_VALID if possible else STATUS_ANOMALY
    reading = LightReading(
        request_id=request_id, round_id=round_id, object=obj, channel=channel, value=value,
        left_request=left_request, right_request=right_request, status=status,
        possible_lamps=possible, predictions=predictions,
    )
    lights.save_reading(reading, params)
    return reading, False


def finish_light_round(rounds, lights, records, client, round_id, data):
    config = lights.get_config(round_id)
    if config is None:
        raise LookupError('无此测光轮')
    reading = lights.get_round_reading(round_id)
    if reading is None:
        raise LightConflict('本轮尚未收测光实读，欠读不能签课')
    if reading.status == STATUS_ANOMALY or not reading.possible_lamps:
        raise LightConflict('无相符灯档，留仪表异常：本轮不能再测或签课')
    left_request = data.get('left_request')
    right_request = data.get('right_request')
    if not isinstance(left_request, str) or not left_request.strip():
        raise FinishConflict('缺少左台原请求号')
    if not isinstance(right_request, str) or not right_request.strip():
        raise FinishConflict('缺少右台原请求号')
    left_request = left_request.strip()
    right_request = right_request.strip()

    offer, proof, halves = verify_assembled_pair(
        rounds, client, round_id, left_request, right_request
    )

    if reading.object == OBJECT_REFERENCE:
        predictions = {
            lamp.name: reference_prediction(config.reference, lamp.gain, reading.channel)
            for lamp in config.lamps
        }
    else:
        nominal = nominal_color(halves.left_card.channels, halves.right_card.channels)
        predictions = {
            lamp.name: nominal[reading.channel] * lamp.gain[reading.channel] // 100
            for lamp in config.lamps
        }
    matched = [lamp.name for lamp in config.lamps if predictions[lamp.name] == reading.value]
    if not matched:
        # 登记时已判定为异常并封死；这里再核一次，避免任何路径绕过。
        raise LightConflict('实读与全部灯档预测不符，仪表异常，不能签课')

    colors = {}
    conclusions = {}
    for name in matched:
        lamp = config.lamp(name)
        color = lamp_conclusion(
            proof, halves.left_card.card_id, halves.right_card.card_id, lamp
        )[1]
        colors[name] = list(color)
        conclusions[name] = matches_target(color, proof.target)
    if len(set(conclusions.values())) != 1:
        raise LightConflict('相符灯档对本次实装的达标结论不一致，不能签课')
    meets_target = next(iter(conclusions.values()))

    wire = {
        'kind': 'light',
        'round_id': round_id,
        'proof_id': offer.proof_id,
        'left_receipt': asdict(halves.left_receipt),
        'right_receipt': asdict(halves.right_receipt),
        'light': {
            'mode': config.mode,
            'object': reading.object,
            'channel': reading.channel,
            'reading': reading_wire(reading),
            'possible_lamps': matched,
            'colors': colors,
            'conclusions': conclusions,
            'meets_target': meets_target,
        },
    }
    return records.seal_light(wire)


def deliver_light_aware(rounds, lights, client, round_id=None):
    """Deliver undelivered pages, holding back reference-light rounds whose
    single valid reference reading has not been collected."""
    delivered = []
    blocked_routes = set()
    for page in rounds.publication.list_undelivered(round_id):
        route = (page.round_id, page.side)
        if route in blocked_routes:
            continue
        config = lights.get_config(page.round_id)
        if config is not None and config.mode == MODE_REFERENCE:
            reading = lights.get_round_reading(page.round_id)
            if reading is None or reading.status != STATUS_VALID:
                continue
        try:
            client.deliver_page(page)
        except StationUnavailable:
            blocked_routes.add(route)
            continue
        rounds.publication.mark_delivered(page.page_id)
        delivered.append(page.page_id)
    return tuple(delivered)


def deliver_round(rounds, lights, client, round_id):
    """Explicit deliver entry with the reference reading gate enforced."""
    config = lights.get_config(round_id)
    if config is not None and config.mode == MODE_REFERENCE:
        reading = lights.get_round_reading(round_id)
        if reading is None:
            raise LightConflict('参照测光轮尚待实测：先收有效参照读数，才能发出正式双页')
        if reading.status != STATUS_VALID:
            raise LightConflict('参照读数为仪表异常，本轮不能发页')
    return deliver_confirmed_pages(rounds.publication, client, round_id)
