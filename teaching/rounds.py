from dataclasses import dataclass

from materials.frames import LEFT, RIGHT
from proof.editions import parse_choices
from proof.pairing import all_pairs_compatible
from teaching.publication import PageOffer, PublicationStore


class RoundConflict(ValueError):
    pass


@dataclass(frozen=True)
class RoundOffer:
    round_id: int
    proof_id: int
    left: PageOffer
    right: PageOffer


@dataclass(frozen=True)
class ChangeDecision:
    round_id: int
    change_id: str
    candidate: str
    status: str
    reason: str


class RoundStore:
    def __init__(self, db, proofs):
        self.db = db
        self.proofs = proofs
        self.publication = PublicationStore(db)

    def create_schema(self):
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS rounds (
                round_id INTEGER PRIMARY KEY,
                proof_id INTEGER NOT NULL REFERENCES proofs (proof_id)
            );
            CREATE TABLE IF NOT EXISTS round_changes (
                round_id INTEGER PRIMARY KEY REFERENCES rounds (round_id),
                change_id TEXT NOT NULL UNIQUE,
                candidate TEXT NOT NULL,
                status TEXT NOT NULL CHECK (status IN ('pending', 'rejected', 'opened')),
                reason TEXT NOT NULL
            );
        ''')
        self.publication.create_schema()

    def prepare_open(self, proof_id, left, right):
        """Validate the ordinary initial selection against the frozen proof.

        Light rounds reuse the same normal primary selection rules; the
        feasibility plan is computed between prepare and issue so an
        unsolvable light round leaves no round or page behind.
        """
        proof = self.proofs.read_proof(proof_id)
        left_ids, right_ids = parse_choices(left), parse_choices(right)
        for side, ids, baseline in ((LEFT, left_ids, proof.left_baseline),
                                    (RIGHT, right_ids, proof.right_baseline)):
            if baseline not in ids or not set(ids) <= {card.card_id for card in proof.cards_for(side)}:
                raise RoundConflict(f'{side} 初选须属于本站校样且包含基准片')
        if not all_pairs_compatible(proof.pairs, left_ids, right_ids):
            raise RoundConflict('初选中存在不能合框的组合')
        return proof, left_ids, right_ids

    def issue_round(self, proof, left_ids, right_ids):
        with self.db:
            round_id = self.db.execute('INSERT INTO rounds (proof_id) VALUES (?)', (proof.proof_id,)).lastrowid
            left_page = PageOffer.issued(round_id, proof.proof_id, LEFT, 1, proof.left_baseline, sorted(left_ids))
            right_page = PageOffer.issued(round_id, proof.proof_id, RIGHT, 1, proof.right_baseline, sorted(right_ids))
            self.publication.record_pages((left_page, right_page))
        return RoundOffer(round_id, proof.proof_id, left_page, right_page)

    def open_round(self, proof_id, left, right):
        proof, left_ids, right_ids = self.prepare_open(proof_id, left, right)
        return self.issue_round(proof, left_ids, right_ids)

    def get_round(self, round_id):
        row = self.db.execute('SELECT proof_id FROM rounds WHERE round_id = ?', (round_id,)).fetchone()
        if row is None:
            raise LookupError('无此轮次')
        pages = self.publication.current_pages(round_id)
        return RoundOffer(round_id, row[0], pages[LEFT], pages[RIGHT])

    def get_change(self, round_id):
        row = self.db.execute('''
            SELECT round_id, change_id, candidate, status, reason
            FROM round_changes WHERE round_id = ?
        ''', (round_id,)).fetchone()
        return ChangeDecision(*row) if row is not None else None

    def read_view(self, round_id):
        with self.db:
            self.db.execute('BEGIN')
            return (self.get_round(round_id), self.get_change(round_id),
                    self.publication.list_undelivered(round_id))

    def save_change_state(self, round_id, candidate, status, reason, page=None):
        if (status == 'opened') != (page is not None):
            raise ValueError('正式开放结局须与新正式页一同保存')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            current = self.get_change(round_id)
            if current is None:
                if status != 'pending':
                    raise RoundConflict('换样办理尚未登记')
                decision = ChangeDecision(round_id, f'{round_id}-right-change', candidate, status, reason)
                self.db.execute('INSERT INTO round_changes VALUES (?, ?, ?, ?, ?)',
                                (round_id, decision.change_id, candidate, status, reason))
                return decision
            if current.candidate != candidate:
                raise RoundConflict('本轮已登记另一右侧增选')
            if current.status != 'pending' or status == 'pending':
                return current
            if page is not None:
                self.publication.record_pages((page,))
            self.db.execute('UPDATE round_changes SET status = ?, reason = ? WHERE round_id = ?',
                            (status, reason, round_id))
            return ChangeDecision(round_id, current.change_id, candidate, status, reason)
