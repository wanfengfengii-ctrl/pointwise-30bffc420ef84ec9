import json
from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class MountReceipt:
    receipt_id: str
    request_id: str
    round_id: int
    proof_id: int
    side: str
    page_id: str
    card_id: str


def matches_original_request(receipt, command):
    return (receipt.request_id, receipt.round_id, receipt.page_id, receipt.card_id) == (
        command.request_id, command.round_id, command.page_id, command.card_id
    )


class ReceiptStore:
    def __init__(self, db):
        self.db = db

    def create_schema(self):
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS mount_receipts (
                request_id TEXT PRIMARY KEY REFERENCES mounts (request_id),
                round_id INTEGER NOT NULL UNIQUE REFERENCES mounts (round_id),
                payload TEXT NOT NULL
            )
        ''')

    def save_receipt(self, receipt):
        self.db.execute('INSERT INTO mount_receipts VALUES (?, ?, ?)',
                        (receipt.request_id, receipt.round_id, json.dumps(asdict(receipt), ensure_ascii=False)))

    def get_receipt(self, request_id):
        row = self.db.execute('SELECT payload FROM mount_receipts WHERE request_id = ?',
                              (request_id,)).fetchone()
        return MountReceipt(**json.loads(row[0])) if row is not None else None
