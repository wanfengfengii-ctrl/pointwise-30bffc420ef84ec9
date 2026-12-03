import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class PageOffer:
    page_id: str
    round_id: int
    proof_id: int
    side: str
    edition: int
    baseline: str
    choices: tuple[str, ...]

    @classmethod
    def issued(cls, round_id, proof_id, side, edition, baseline, choices):
        return cls(f'{round_id}-{side}-{edition}', round_id, proof_id, side,
                   edition, baseline, tuple(choices))

    @classmethod
    def from_wire(cls, data):
        return cls(**{**data, 'choices': tuple(data['choices'])})


class PublicationStore:
    def __init__(self, db):
        self.db = db

    def create_schema(self):
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS page_offers (
                page_id TEXT PRIMARY KEY,
                round_id INTEGER NOT NULL REFERENCES rounds (round_id),
                side TEXT NOT NULL,
                edition INTEGER NOT NULL,
                payload TEXT NOT NULL,
                delivered INTEGER NOT NULL DEFAULT 0,
                UNIQUE (round_id, side, edition)
            )
        ''')

    def record_pages(self, pages):
        self.db.executemany('''
            INSERT INTO page_offers (page_id, round_id, side, edition, payload)
            VALUES (?, ?, ?, ?, ?)
        ''', ((page.page_id, page.round_id, page.side, page.edition,
               json.dumps(asdict(page), ensure_ascii=False)) for page in pages))

    def get_page(self, page_id):
        row = self.db.execute('SELECT payload FROM page_offers WHERE page_id = ?', (page_id,)).fetchone()
        if row is None:
            return None
        return PageOffer.from_wire(json.loads(row[0]))

    def current_pages(self, round_id):
        rows = self.db.execute('''
            SELECT payload FROM page_offers WHERE round_id = ? ORDER BY edition
        ''', (round_id,))
        by_side = {}
        for row in rows:
            page = PageOffer.from_wire(json.loads(row[0]))
            by_side[page.side] = page
        return by_side

    def list_undelivered(self, round_id=None):
        rows = self.db.execute('''
            SELECT payload FROM page_offers
            WHERE delivered = 0 AND (? IS NULL OR round_id = ?)
            ORDER BY round_id, edition, side
        ''', (round_id, round_id)).fetchall()
        return tuple(PageOffer.from_wire(json.loads(row[0])) for row in rows)

    def mark_delivered(self, page_id):
        with self.db:
            self.db.execute('UPDATE page_offers SET delivered = 1 WHERE page_id = ?', (page_id,))
