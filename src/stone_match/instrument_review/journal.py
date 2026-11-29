from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import os
import sqlite3

from ..slab_receipts.service import canonical, signature
from ..shade_book.records import Missing, WriteConflict


@dataclass(frozen=True)
class Decision:
    sequence: int
    fingerprint: str
    zone: str
    created: str
    operator: str
    previous: str | None
    result: dict

    def brief(self):
        cells = [cell for cells in self.result['segments'] for cell in cells]
        return {'sequence': self.sequence, 'fingerprint': self.fingerprint, 'zone': self.zone,
                'created': self.created, 'operator': self.operator, 'previous': self.previous,
                'resumed': sum(cell['status'] == '恢复' for cell in cells),
                'remeasure': sum(cell['status'] == '复测' for cell in cells)}


def default_location():
    return Path(os.environ.get('APP_STATE', '.state')) / 'determinations.sqlite3'


class Journal:
    """Append-only store of issued determinations. Late evidence can only extend the chain."""

    def __init__(self, location=None):
        self.path = Path(location) if location else default_location()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.transaction(write=True) as db:
            db.execute('''CREATE TABLE IF NOT EXISTS determinations (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                fingerprint TEXT NOT NULL UNIQUE,
                zone TEXT NOT NULL,
                created TEXT NOT NULL,
                operator TEXT NOT NULL,
                previous TEXT,
                result TEXT NOT NULL)''')

    @contextmanager
    def transaction(self, write=False):
        connection = sqlite3.connect(self.path, timeout=12, isolation_level=None)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute('BEGIN IMMEDIATE' if write else 'BEGIN')
            yield connection
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def load(row):
        if row is None:
            return None
        result = json.loads(row['result'])
        if row['fingerprint'] != signature(result):
            raise WriteConflict('存档内容完整性校验失败')
        return Decision(row['seq'], row['fingerprint'], row['zone'], row['created'],
                        row['operator'], row['previous'], result)

    def commit(self, determination, operator):
        if not isinstance(operator, str) or not operator.strip() or len(operator.strip()) > 40:
            raise ValueError('签发人须为 1–40 个字符')
        fingerprint = determination.fingerprint
        with self.transaction(write=True) as db:
            prior = self.load(db.execute('SELECT * FROM determinations WHERE fingerprint=?',
                                         (fingerprint,)).fetchone())
            if prior:
                return prior, False
            latest = db.execute('SELECT fingerprint FROM determinations WHERE zone=? '
                                'ORDER BY seq DESC LIMIT 1', (determination.zone,)).fetchone()
            previous = latest['fingerprint'] if latest else None
            db.execute('INSERT INTO determinations(fingerprint,zone,created,operator,previous,result) '
                       'VALUES(?,?,?,?,?,?)',
                       (fingerprint, determination.zone, datetime.now(timezone.utc).isoformat(),
                        operator.strip(), previous, canonical(determination.view())))
            return self.load(db.execute('SELECT * FROM determinations WHERE fingerprint=?',
                                        (fingerprint,)).fetchone()), True

    def active(self, zone):
        with self.transaction() as db:
            return self.load(db.execute('SELECT * FROM determinations WHERE zone=? '
                                        'ORDER BY seq DESC LIMIT 1', (zone,)).fetchone())

    def actives(self):
        with self.transaction() as db:
            rows = db.execute('''SELECT d.* FROM determinations d
                                 JOIN (SELECT zone, MAX(seq) AS top FROM determinations GROUP BY zone) head
                                 ON head.zone = d.zone AND head.top = d.seq''').fetchall()
            return {row['zone']: self.load(row) for row in rows}

    def history(self, zone=None, after=0, count=20):
        if type(after) is not int or after < 0 or type(count) is not int or not 1 <= count <= 100:
            raise ValueError('历史页游标或范围无效')
        with self.transaction() as db:
            if zone is None:
                rows = db.execute('SELECT * FROM determinations WHERE seq>? ORDER BY seq LIMIT ?',
                                  (after, count)).fetchall()
            else:
                rows = db.execute('SELECT * FROM determinations WHERE zone=? AND seq>? '
                                  'ORDER BY seq LIMIT ?', (zone, after, count)).fetchall()
            return [self.load(row) for row in rows]

    def lookup(self, fingerprint):
        with self.transaction() as db:
            row = self.load(db.execute('SELECT * FROM determinations WHERE fingerprint=?',
                                       (fingerprint,)).fetchone())
            if row is None:
                raise Missing('找不到这次复机判定')
            return row
