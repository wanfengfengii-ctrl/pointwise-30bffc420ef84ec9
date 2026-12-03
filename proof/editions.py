import json
from dataclasses import asdict, dataclass

from materials.cards import CardRevision, required_text
from materials.frames import LEFT, RIGHT, require_frame_side
from proof.pairing import CompatiblePair, build_pairs, require_baseline_coverage
from proof.targets import ColorTarget, parse_target


@dataclass(frozen=True)
class FrozenProof:
    proof_id: int
    left_baseline: str
    right_baseline: str
    left_cards: tuple[CardRevision, ...]
    right_cards: tuple[CardRevision, ...]
    target: ColorTarget
    pairs: tuple[CompatiblePair, ...]

    def cards_for(self, side):
        if side == LEFT:
            return self.left_cards
        if side == RIGHT:
            return self.right_cards
        raise ValueError('未知半框侧别')

    def card_for(self, side, card_id):
        for card in self.cards_for(side):
            if card.card_id == card_id:
                return card
        raise LookupError(f'色片 {card_id} 不在该侧冻结校样中')

    def to_wire(self):
        data = asdict(self)
        data['target'] = [[band.lower, band.upper] for band in self.target.bands]
        return data


def parse_choices(values):
    if isinstance(values, str):
        values = values.split(',')
    if not isinstance(values, (list, tuple)) or not values:
        raise ValueError('须填写本站候选片号')
    card_ids = tuple(required_text(value, '候选片号') for value in values)
    if len(card_ids) != len(set(card_ids)):
        raise ValueError('候选片号重复')
    return card_ids


class ProofStore:
    def __init__(self, db, catalog):
        self.db = db
        self.catalog = catalog

    def create_schema(self):
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS proofs (
                proof_id INTEGER PRIMARY KEY,
                frozen TEXT NOT NULL
            )
        ''')

    def create_proof(self, left, right, left_baseline, right_baseline, target):
        left_ids, right_ids = parse_choices(left), parse_choices(right)
        left_baseline = required_text(left_baseline, '左基准片号')
        right_baseline = required_text(right_baseline, '右基准片号')
        target = parse_target(target)
        try:
            snapshot = self.catalog.snapshot((*left_ids, *right_ids))
        except LookupError as error:
            raise ValueError(str(error)) from error
        left_cards = tuple(require_frame_side(snapshot[key], LEFT) for key in sorted(left_ids))
        right_cards = tuple(require_frame_side(snapshot[key], RIGHT) for key in sorted(right_ids))
        pairs = build_pairs(left_cards, right_cards, target)
        require_baseline_coverage(pairs, left_ids, right_ids, left_baseline, right_baseline)
        frozen = FrozenProof(0, left_baseline, right_baseline, left_cards, right_cards, target, pairs)
        data = frozen.to_wire()
        del data['proof_id']
        with self.db:
            proof_id = self.db.execute(
                'INSERT INTO proofs (frozen) VALUES (?)', (json.dumps(data, ensure_ascii=False),)
            ).lastrowid
        return FrozenProof(proof_id, left_baseline, right_baseline, left_cards, right_cards, target, pairs)

    def read_proof(self, proof_id):
        row = self.db.execute('SELECT frozen FROM proofs WHERE proof_id = ?', (proof_id,)).fetchone()
        if row is None:
            raise LookupError('无此校样')
        data = json.loads(row[0])
        return FrozenProof(
            proof_id, data['left_baseline'], data['right_baseline'],
            tuple(CardRevision.from_frozen(card) for card in data['left_cards']),
            tuple(CardRevision.from_frozen(card) for card in data['right_cards']),
            parse_target(data['target']),
            tuple(CompatiblePair(pair['left_id'], pair['right_id'], tuple(pair['color']))
                  for pair in data['pairs']),
        )
