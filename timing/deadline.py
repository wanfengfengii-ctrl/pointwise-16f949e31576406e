import json
from dataclasses import dataclass

from timing.allowance import AllowanceTally


@dataclass(frozen=True)
class DeadlineDecision:
    tally: AllowanceTally
    status: str
    business_end_beat: int | None

    @property
    def can_cut(self):
        return self.tally.proven_end_beat is not None

    def payload(self):
        tally = self.tally
        return {
            'quota': tally.quota,
            'status': self.status,
            'beats': [{'beat': beat, 'kind': kind} for beat, kind in tally.beats],
            'through_beat': tally.through_beat,
            'charged': tally.charged,
            'possible_charged': tally.possible_charged,
            'possible_end_beat': tally.possible_end_beat,
            'proven_end_beat': tally.proven_end_beat,
            'business_end_beat': self.business_end_beat,
        }


def create_timing_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS turn_timing (
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (session_id, turn_id),
            FOREIGN KEY (session_id, turn_id) REFERENCES turn_rules(session_id, turn_id)
        )
    ''')


def adjudicate_deadline(tally):
    earliest = tally.possible_end_beat
    latest = tally.proven_end_beat
    if latest is not None and earliest == latest:
        return DeadlineDecision(tally, 'final', latest)
    if latest is not None:
        return DeadlineDecision(tally, 'exhausted_pending', None)
    if earliest is not None:
        return DeadlineDecision(tally, 'pending', None)
    return DeadlineDecision(tally, 'running', None)


def commit_timing(db, session_id, turn_id, decision):
    payload = decision.payload()
    db.execute('''
        INSERT INTO turn_timing (session_id, turn_id, payload) VALUES (?, ?, ?)
        ON CONFLICT (session_id, turn_id) DO UPDATE SET payload = excluded.payload
        WHERE turn_timing.payload <> excluded.payload
    ''', (session_id, turn_id, json.dumps(payload, separators=(',', ':'))))
    return payload


def read_timing(db, session_id, turn_id):
    row = db.execute('''
        SELECT payload FROM turn_timing WHERE session_id = ? AND turn_id = ?
    ''', (session_id, turn_id)).fetchone()
    return json.loads(row[0]) if row is not None else None
