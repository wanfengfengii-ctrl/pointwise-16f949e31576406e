from dataclasses import dataclass

from desks.journal import DeskOperation, find_operation, require_seat, seat_operations
from floor.history import round_actions
from rounds.lineup import get_turn
from rounds.rules import BusinessError, require_integer
from timing.clock import sealed_through


@dataclass(frozen=True)
class DeskEvidence:
    fact_id: int
    session_id: str
    turn_id: str
    seat: str
    beat: int
    operation: DeskOperation | None

    @property
    def paused(self):
        return self.operation is not None and self.operation.paused

    def package(self):
        return {
            'delivery': {
                'fact_id': self.fact_id,
                'session_id': self.session_id,
                'turn_id': self.turn_id,
                'seat': self.seat,
                'beat': self.beat,
            },
            'paused': self.paused,
            'operation': self.operation.receipt() if self.operation is not None else None,
        }


def create_evidence_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS desk_facts (
            fact_id INTEGER PRIMARY KEY,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            seat TEXT NOT NULL CHECK (seat IN ('judge', 'host')),
            beat INTEGER NOT NULL CHECK (beat > 0),
            operation_id TEXT,
            UNIQUE (session_id, turn_id, seat, beat),
            FOREIGN KEY (session_id, turn_id) REFERENCES turn_rules(session_id, turn_id),
            FOREIGN KEY (session_id, turn_id, operation_id)
                REFERENCES desk_operations(session_id, turn_id, operation_id)
        )
    ''')


def _find_fact(db, session_id, turn_id, seat, beat):
    return db.execute('''
        SELECT fact_id, operation_id FROM desk_facts
        WHERE session_id = ? AND turn_id = ? AND seat = ? AND beat = ?
    ''', (session_id, turn_id, seat, beat)).fetchone()


def _made_fact(db, session_id, turn_id, seat, beat, row):
    fact_id, operation_id = row
    operation = None
    if operation_id is not None:
        operation = find_operation(db, session_id, turn_id, operation_id)
        if operation is None or operation.seat != seat or operation.accepted_beat > beat:
            raise RuntimeError('issued fact has inconsistent desk provenance')
    return DeskEvidence(fact_id, session_id, turn_id, seat, beat, operation)


def hand_back_facts(db, session_id, turn_id, seat, beat):
    require_seat(seat)
    require_integer(beat, 'beat')
    get_turn(db, session_id, turn_id)
    actions = round_actions(db, session_id, turn_id)
    if not actions or beat <= actions[0].beat:
        raise BusinessError('outside_turn', 'evidence requires a beat after opening')
    if actions[-1].kind == 'cut' and beat > actions[-1].beat:
        raise BusinessError('outside_turn', 'evidence beat is after actual cutoff')
    if beat > sealed_through(db, session_id):
        raise BusinessError('unsealed_beat', 'the seat can still accept operations for this beat')

    existing = _find_fact(db, session_id, turn_id, seat, beat)
    if existing is not None:
        return _made_fact(db, session_id, turn_id, seat, beat, existing)

    operations = seat_operations(db, session_id, turn_id, seat, through=beat)
    operation = operations[-1] if operations else None
    operation_id = operation.operation_id if operation is not None else None
    cursor = db.execute('''
        INSERT INTO desk_facts (session_id, turn_id, seat, beat, operation_id)
        VALUES (?, ?, ?, ?, ?)
    ''', (session_id, turn_id, seat, beat, operation_id))
    return DeskEvidence(cursor.lastrowid, session_id, turn_id, seat, beat, operation)


def resolve_delivery(db, session_id, turn_id, seat, beat, fact_id):
    require_seat(seat)
    require_integer(beat, 'beat')
    require_integer(fact_id, 'fact_id', minimum=1)
    row = _find_fact(db, session_id, turn_id, seat, beat)
    if row is None or row[0] != fact_id:
        raise BusinessError('unknown_fact', 'no issued fact matches the delivery identity', 404)
    return _made_fact(db, session_id, turn_id, seat, beat, row)
