from dataclasses import asdict, dataclass

from rounds.rules import BusinessError


SEATS = ('judge', 'host')


@dataclass(frozen=True)
class DeskOperation:
    session_id: str
    turn_id: str
    seat: str
    operation_id: str
    action: str
    ordinal: int
    accepted_beat: int

    @property
    def paused(self):
        return self.action == 'pause'

    def receipt(self):
        return {**asdict(self), 'paused': self.paused}


def require_seat(seat):
    if seat not in SEATS:
        raise BusinessError('invalid_seat', 'seat must be judge or host', 422)


def create_desk_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS desk_operations (
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            seat TEXT NOT NULL CHECK (seat IN ('judge', 'host')),
            operation_id TEXT NOT NULL,
            action TEXT NOT NULL CHECK (action IN ('pause', 'resume')),
            ordinal INTEGER NOT NULL CHECK (ordinal > 0),
            accepted_beat INTEGER NOT NULL CHECK (accepted_beat >= 0),
            PRIMARY KEY (session_id, turn_id, operation_id),
            UNIQUE (session_id, turn_id, seat, ordinal),
            FOREIGN KEY (session_id, turn_id) REFERENCES turn_rules(session_id, turn_id)
        )
    ''')
    db.execute('''
        CREATE INDEX IF NOT EXISTS desk_operations_by_beat
        ON desk_operations (session_id, turn_id, seat, accepted_beat, ordinal)
    ''')


def append_operation(db, session_id, turn_id, seat, operation_id, action, accepted_beat):
    ordinal, = db.execute('''
        SELECT COALESCE(MAX(ordinal), 0) + 1 FROM desk_operations
        WHERE session_id = ? AND turn_id = ? AND seat = ?
    ''', (session_id, turn_id, seat)).fetchone()
    operation = DeskOperation(session_id, turn_id, seat, operation_id, action, ordinal, accepted_beat)
    db.execute('''
        INSERT INTO desk_operations
            (session_id, turn_id, seat, operation_id, action, ordinal, accepted_beat)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    ''', (session_id, turn_id, seat, operation_id, action, ordinal, accepted_beat))
    return operation


def find_operation(db, session_id, turn_id, operation_id):
    row = db.execute('''
        SELECT session_id, turn_id, seat, operation_id, action, ordinal, accepted_beat
        FROM desk_operations WHERE session_id = ? AND turn_id = ? AND operation_id = ?
    ''', (session_id, turn_id, operation_id)).fetchone()
    return DeskOperation(*row) if row is not None else None


def seat_operations(db, session_id, turn_id, seat, *, through):
    rows = db.execute('''
        SELECT session_id, turn_id, seat, operation_id, action, ordinal, accepted_beat
        FROM desk_operations
        WHERE session_id = ? AND turn_id = ? AND seat = ? AND accepted_beat <= ?
        ORDER BY accepted_beat, ordinal
    ''', (session_id, turn_id, seat, through))
    return tuple(DeskOperation(*row) for row in rows)


def active_pause(db, session_id, turn_id, seat):
    row = db.execute('''
        SELECT action FROM desk_operations
        WHERE session_id = ? AND turn_id = ? AND seat = ?
        ORDER BY ordinal DESC LIMIT 1
    ''', (session_id, turn_id, seat)).fetchone()
    return row is not None and row[0] == 'pause'
