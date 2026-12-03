from dataclasses import dataclass


@dataclass(frozen=True)
class ReferenceSample:
    sample_id: str
    revision: int
    label: str


class ReferenceStore:
    def __init__(self, db):
        self.db = db

    def create_schema(self):
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS reference_samples (
                sample_id TEXT NOT NULL,
                revision INTEGER NOT NULL,
                label TEXT NOT NULL,
                PRIMARY KEY (sample_id, revision)
            )
        ''')

    def record_revision(self, sample_id, label):
        # The catalog holds the write transaction across both revisions.
        revision = self.db.execute('''
            SELECT coalesce(max(revision), 0) + 1
            FROM reference_samples WHERE sample_id = ?
        ''', (sample_id,)).fetchone()[0]
        self.db.execute(
            'INSERT INTO reference_samples VALUES (?, ?, ?)',
            (sample_id, revision, label),
        )
        return ReferenceSample(sample_id, revision, label)

    def read_revision(self, sample_id, revision):
        row = self.db.execute('''
            SELECT sample_id, revision, label FROM reference_samples
            WHERE sample_id = ? AND revision = ?
        ''', (sample_id, revision)).fetchone()
        if row is None:
            raise LookupError('无此参考样修订')
        return ReferenceSample(*row)
