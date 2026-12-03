from dataclasses import dataclass

from bench.receipts import MountReceipt, ReceiptStore, matches_original_request


class MountConflict(ValueError):
    pass


@dataclass(frozen=True)
class MountCommand:
    round_id: int
    page_id: str
    card_id: str
    request_id: str


@dataclass(frozen=True)
class MountedCard:
    round_id: int
    proof_id: int
    page_id: str
    card_id: str
    request_id: str


class MountStore:
    def __init__(self, db, options):
        self.db = db
        self.options = options
        self.receipts = ReceiptStore(db)

    def create_schema(self):
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS mounts (
                round_id INTEGER PRIMARY KEY,
                proof_id INTEGER NOT NULL,
                page_id TEXT NOT NULL REFERENCES received_pages (page_id),
                card_id TEXT NOT NULL,
                request_id TEXT NOT NULL UNIQUE
            )
        ''')
        self.receipts.create_schema()

    def mount_card(self, command):
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            receipt = self.receipts.get_receipt(command.request_id)
            if receipt is not None:
                if not matches_original_request(receipt, command):
                    raise MountConflict('不可办：原请求号对应的轮、页或片不同')
                return receipt
            page = self.options.get_page(command.round_id, command.page_id)
            if page is None:
                raise MountConflict('不可办：本站未领该页')
            if self.get_mount(command.round_id) is not None:
                raise MountConflict('不可办：本站本轮已装片')
            if not self.options.can_select(command.round_id, command.page_id, command.card_id):
                raise MountConflict('不可办：该页的这个选项当前不可装')
            self.db.execute('INSERT INTO mounts VALUES (?, ?, ?, ?, ?)',
                            (command.round_id, page.proof_id, page.page_id, command.card_id, command.request_id))
            receipt = MountReceipt(f'{command.round_id}-{page.side}-receipt', command.request_id,
                                   command.round_id, page.proof_id, page.side, page.page_id, command.card_id)
            self.receipts.save_receipt(receipt)
        return receipt

    def get_mount(self, round_id):
        row = self.db.execute('''
            SELECT round_id, proof_id, page_id, card_id, request_id FROM mounts WHERE round_id = ?
        ''', (round_id,)).fetchone()
        return MountedCard(*row) if row is not None else None
