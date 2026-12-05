from dataclasses import asdict, dataclass

from desks.evidence import DeskEvidence
from rounds.rules import BusinessError


@dataclass(frozen=True)
class BeatEvidence:
    fact_id: int
    session_id: str
    turn_id: str
    seat: str
    beat: int
    paused: bool
    operation_id: str | None
    operation_ordinal: int | None
    accepted_beat: int | None

    @classmethod
    def from_delivery(cls, evidence):
        operation = evidence.operation
        return cls(
            evidence.fact_id, evidence.session_id, evidence.turn_id, evidence.seat,
            evidence.beat, evidence.paused,
            operation.operation_id if operation is not None else None,
            operation.ordinal if operation is not None else None,
            operation.accepted_beat if operation is not None else None,
        )


def create_coverage_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS delivered_facts (
            fact_id INTEGER NOT NULL UNIQUE,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            seat TEXT NOT NULL CHECK (seat IN ('judge', 'host')),
            beat INTEGER NOT NULL CHECK (beat > 0),
            paused INTEGER NOT NULL CHECK (paused IN (0, 1)),
            operation_id TEXT,
            operation_ordinal INTEGER,
            accepted_beat INTEGER,
            PRIMARY KEY (session_id, turn_id, beat, seat),
            FOREIGN KEY (session_id, turn_id) REFERENCES turn_rules(session_id, turn_id)
        )
    ''')


def _from_row(row):
    fact_id, session_id, turn_id, seat, beat, paused, operation, ordinal, accepted = row
    return BeatEvidence(fact_id, session_id, turn_id, seat, beat, bool(paused), operation, ordinal, accepted)


def receive_evidence(db, evidence: DeskEvidence):
    item = BeatEvidence.from_delivery(evidence)
    db.execute('''
        INSERT INTO delivered_facts
            (fact_id, session_id, turn_id, seat, beat, paused,
             operation_id, operation_ordinal, accepted_beat)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (session_id, turn_id, beat, seat) DO NOTHING
    ''', (
        item.fact_id, item.session_id, item.turn_id, item.seat, item.beat, int(item.paused),
        item.operation_id, item.operation_ordinal, item.accepted_beat,
    ))
    row = db.execute('''
        SELECT fact_id, session_id, turn_id, seat, beat, paused,
               operation_id, operation_ordinal, accepted_beat
        FROM delivered_facts WHERE session_id = ? AND turn_id = ? AND beat = ? AND seat = ?
    ''', (item.session_id, item.turn_id, item.beat, item.seat)).fetchone()
    original = _from_row(row)
    if original != item:
        raise BusinessError('fact_conflict', 'a different fact is already recorded for this seat and beat')
    return asdict(original)


def known_beats(db, session_id, turn_id, *, first, through):
    rows = db.execute('''
        SELECT fact_id, session_id, turn_id, seat, beat, paused,
               operation_id, operation_ordinal, accepted_beat
        FROM delivered_facts
        WHERE session_id = ? AND turn_id = ? AND beat BETWEEN ? AND ?
        ORDER BY beat, seat
    ''', (session_id, turn_id, first, through))
    known = {}
    for row in rows:
        evidence = _from_row(row)
        known.setdefault(evidence.beat, {})[evidence.seat] = evidence
    return known
