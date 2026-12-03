import json
from dataclasses import asdict, dataclass

from finish.assembly import AssemblyResult


@dataclass(frozen=True)
class FinishedSample:
    record_id: int
    assembly: AssemblyResult


class RecordStore:
    def __init__(self, db):
        self.db = db

    def create_schema(self):
        self.db.execute('''
            CREATE TABLE IF NOT EXISTS finished_samples (
                record_id INTEGER PRIMARY KEY,
                round_id INTEGER NOT NULL UNIQUE REFERENCES rounds (round_id),
                frozen TEXT NOT NULL
            )
        ''')

    def seal(self, assembly):
        payload = json.dumps(asdict(assembly), ensure_ascii=False)
        with self.db:
            self.db.execute('''
                INSERT INTO finished_samples (round_id, frozen) VALUES (?, ?)
                ON CONFLICT (round_id) DO NOTHING
            ''', (assembly.round_id, payload))
            record_id = self.db.execute('SELECT record_id FROM finished_samples WHERE round_id = ?',
                                        (assembly.round_id,)).fetchone()[0]
        return self.read_record(record_id)

    def read_record(self, record_id):
        row = self.db.execute('SELECT frozen FROM finished_samples WHERE record_id = ?', (record_id,)).fetchone()
        if row is None:
            raise LookupError('无此结课单')
        return FinishedSample(record_id, AssemblyResult.from_wire(json.loads(row[0])))
