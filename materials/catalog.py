from materials.cards import make_card_revision, parse_channels, required_text
from materials.frames import parse_side
from materials.reference_samples import ReferenceStore


class Catalog:
    def __init__(self, db):
        self.db = db
        self.references = ReferenceStore(db)

    def create_schema(self):
        self.references.create_schema()
        self.db.executescript('''
            CREATE TABLE IF NOT EXISTS card_revisions (
                card_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                side TEXT NOT NULL,
                c0 INTEGER NOT NULL,
                c1 INTEGER NOT NULL,
                c2 INTEGER NOT NULL,
                sample_id TEXT NOT NULL,
                sample_revision INTEGER NOT NULL,
                PRIMARY KEY (card_id, revision),
                FOREIGN KEY (sample_id, sample_revision)
                    REFERENCES reference_samples (sample_id, revision)
            );
            CREATE TABLE IF NOT EXISTS current_cards (
                card_id TEXT PRIMARY KEY,
                revision INTEGER NOT NULL,
                FOREIGN KEY (card_id, revision) REFERENCES card_revisions (card_id, revision)
            );
        ''')

    def save_card(self, card_id, side, channels, reference, reference_label=None, *, only_missing=False):
        card_id = required_text(card_id, '片号')
        side = parse_side(side)
        color = parse_channels(channels)
        reference = required_text(reference, '参考样标识')
        label = reference if reference_label is None else required_text(reference_label, '参考样名称')
        with self.db:
            self.db.execute('BEGIN IMMEDIATE')
            current = self.db.execute(
                'SELECT revision FROM current_cards WHERE card_id = ?', (card_id,)
            ).fetchone()
            if current is not None and only_missing:
                return None
            revision = 1 if current is None else current[0] + 1
            sample = self.references.record_revision(reference, label)
            card = make_card_revision(card_id, side, revision, color, sample)
            self.db.execute(
                'INSERT INTO card_revisions VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                (card.card_id, card.revision, card.side, *card.channels, sample.sample_id, sample.revision),
            )
            self.db.execute('''
                INSERT INTO current_cards VALUES (?, ?)
                ON CONFLICT (card_id) DO UPDATE SET revision = excluded.revision
            ''', (card_id, revision))
        return card

    def read_revision(self, card_id, revision=None):
        if revision is None:
            current = self.db.execute(
                'SELECT revision FROM current_cards WHERE card_id = ?', (card_id,)
            ).fetchone()
            if current is None:
                raise LookupError(f'未知色片 {card_id}')
            revision = current[0]
        row = self.db.execute('''
            SELECT side, c0, c1, c2, sample_id, sample_revision
            FROM card_revisions WHERE card_id = ? AND revision = ?
        ''', (card_id, revision)).fetchone()
        if row is None:
            raise LookupError(f'无此色卡修订 {card_id}/{revision}')
        sample = self.references.read_revision(row[4], row[5])
        return make_card_revision(card_id, row[0], revision, row[1:4], sample)

    def snapshot(self, card_ids):
        with self.db:
            self.db.execute('BEGIN')
            return {card_id: self.read_revision(card_id) for card_id in sorted(set(card_ids))}
