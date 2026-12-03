import json
from dataclasses import asdict, dataclass

from materials.frames import parse_side


@dataclass(frozen=True)
class ReceivedPage:
    page_id: str
    round_id: int
    proof_id: int
    side: str
    edition: int
    baseline: str
    choices: tuple[str, ...]

    @classmethod
    def from_wire(cls, data):
        if not isinstance(data.get('choices'), (list, tuple)) or not all(
            isinstance(choice, str) and choice for choice in data['choices']
        ):
            raise ValueError('正式页选择无效')
        return cls(**{**data, 'choices': tuple(data['choices'])})


class OptionStore:
    def __init__(self, db, side):
        self.db = db
        self.side = parse_side(side)

    def create_schema(self):
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS received_pages (
                page_id TEXT PRIMARY KEY,
                round_id INTEGER NOT NULL,
                edition INTEGER NOT NULL,
                payload TEXT NOT NULL,
                UNIQUE (round_id, edition)
            );
            CREATE TABLE IF NOT EXISTS page_choices (
                page_id TEXT NOT NULL REFERENCES received_pages (page_id),
                card_id TEXT NOT NULL,
                live INTEGER NOT NULL CHECK (live IN (0, 1)),
                PRIMARY KEY (page_id, card_id)
            );
        ''')

    def install_page(self, page):
        ids = (page.round_id, page.proof_id, page.edition)
        if any(type(value) is not int or value < 1 for value in ids):
            raise ValueError('正式页编号无效')
        if page.side != self.side or page.page_id != f'{page.round_id}-{self.side}-{page.edition}':
            raise ValueError('正式页不属于本站')
        if page.baseline not in page.choices or len(page.choices) != len(set(page.choices)):
            raise ValueError('正式页缺基准片或含重复选择')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            old = self.get_page(page.round_id, page.page_id)
            if old is not None:
                if page != old:
                    raise ValueError('同页号的正式载荷发生变化')
                return old
            previous = self.get_page(page.round_id)
            if previous is None:
                if page.edition != 1:
                    raise ValueError('初始正式页尚未到站')
            elif (page.edition != previous.edition + 1 or page.proof_id != previous.proof_id
                  or page.baseline != previous.baseline or not set(previous.choices) <= set(page.choices)):
                raise ValueError('新页与本站已领页出处不一致')
            self.db.execute('INSERT INTO received_pages VALUES (?, ?, ?, ?)',
                            (page.page_id, page.round_id, page.edition,
                             json.dumps(asdict(page), ensure_ascii=False)))
            self.db.executemany('INSERT INTO page_choices VALUES (?, ?, 1)',
                                ((page.page_id, choice) for choice in page.choices))
        return page

    def get_page(self, round_id, page_id=None):
        row = self.db.execute('''
            SELECT payload FROM received_pages
            WHERE round_id = ? AND (? IS NULL OR page_id = ?)
            ORDER BY edition DESC LIMIT 1
        ''', (round_id, page_id, page_id)).fetchone()
        return ReceivedPage.from_wire(json.loads(row[0])) if row is not None else None

    def can_select(self, round_id, page_id, card_id):
        row = self.db.execute('''
            SELECT choice.live FROM page_choices AS choice
            JOIN received_pages AS page ON page.page_id = choice.page_id
            WHERE page.round_id = ? AND page.page_id = ? AND choice.card_id = ?
        ''', (round_id, page_id, card_id)).fetchone()
        return row is not None and row[0] == 1

    def list_live_choices(self, round_id, page_id=None):
        rows = self.db.execute('''
            SELECT DISTINCT choice.card_id FROM page_choices AS choice
            JOIN received_pages AS page ON page.page_id = choice.page_id
            WHERE page.round_id = ? AND (? IS NULL OR page.page_id = ?) AND choice.live = 1
            ORDER BY choice.card_id
        ''', (round_id, page_id, page_id))
        return tuple(row[0] for row in rows)

    def withdraw_choices(self, round_id, card_ids):
        # Called while the station holds the same write lock as mount_card.
        page = self.get_page(round_id)
        if page is None or page.baseline in card_ids:
            raise ValueError('收回须归属已领页并保留基准片')
        withdrawn = tuple(sorted(set(card_ids) & set(self.list_live_choices(round_id))))
        self.db.executemany('''
            UPDATE page_choices SET live = 0 WHERE card_id = ?
            AND page_id IN (SELECT page_id FROM received_pages WHERE round_id = ?)
        ''', ((card_id, round_id) for card_id in withdrawn))
        return withdrawn
