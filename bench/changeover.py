import json
from dataclasses import asdict, dataclass

from bench.receipts import MountReceipt
from materials.frames import LEFT


@dataclass(frozen=True)
class ChangeInquiry:
    round_id: int
    proof_id: int
    page_id: str
    change_id: str
    candidate: str
    conflicts: tuple[str, ...]

    @classmethod
    def from_wire(cls, data):
        return cls(**{**data, 'conflicts': tuple(data['conflicts'])})


@dataclass(frozen=True)
class StationSettlement:
    inquiry: ChangeInquiry
    mounted: MountReceipt | None
    live_choices: tuple[str, ...]
    withdrawn: tuple[str, ...]

    @classmethod
    def from_wire(cls, data):
        actual = data['mounted']
        return cls(ChangeInquiry.from_wire(data['inquiry']),
                   MountReceipt(**actual) if actual is not None else None,
                   tuple(data['live_choices']), tuple(data['withdrawn']))


def create_settlement_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS station_settlements (
            change_id TEXT PRIMARY KEY,
            round_id INTEGER NOT NULL UNIQUE,
            payload TEXT NOT NULL
        )
    ''')


def read_station_settlement(db, change_id):
    row = db.execute('SELECT payload FROM station_settlements WHERE change_id = ?', (change_id,)).fetchone()
    return StationSettlement.from_wire(json.loads(row[0])) if row is not None else None


def settle_left_change(db, options, mounts, inquiry):
    with db:
        db.execute('BEGIN IMMEDIATE')
        saved = read_station_settlement(db, inquiry.change_id)
        if saved is not None:
            if saved.inquiry != inquiry:
                raise ValueError('换样原办理的参数不同')
            return saved
        page = options.get_page(inquiry.round_id, inquiry.page_id)
        if page is None or page.side != LEFT or page.proof_id != inquiry.proof_id:
            raise ValueError('换样待核页与本站出处不符')
        if (inquiry.change_id != f'{page.round_id}-right-change' or not inquiry.candidate
                or not set(inquiry.conflicts) <= set(page.choices) - {page.baseline}):
            raise ValueError('换样标识或冲突选项不属于本站原页')
        actual = mounts.get_mount(page.round_id)
        if actual is None:
            withdrawn = options.withdraw_choices(page.round_id, inquiry.conflicts)
            settlement = StationSettlement(inquiry, None, options.list_live_choices(page.round_id), withdrawn)
        else:
            receipt = mounts.receipts.get_receipt(actual.request_id)
            if receipt is None:
                raise RuntimeError('实装缺少同事务原执')
            settlement = StationSettlement(inquiry, receipt, (), ())
        db.execute('INSERT INTO station_settlements VALUES (?, ?, ?)',
                   (inquiry.change_id, inquiry.round_id, json.dumps(asdict(settlement), ensure_ascii=False)))
    return settlement
