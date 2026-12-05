from rounds.rules import BusinessError, require_integer


def create_clock_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS session_clock (
            session_id TEXT PRIMARY KEY REFERENCES sessions(session_id),
            beat INTEGER NOT NULL CHECK (beat >= 0),
            sealed INTEGER NOT NULL CHECK (sealed IN (0, 1))
        )
    ''')


def _clock(db, session_id):
    row = db.execute('SELECT beat, sealed FROM session_clock WHERE session_id = ?', (session_id,)).fetchone()
    if row is None:
        return 0, True
    return row[0], bool(row[1])


def current_beat(db, session_id):
    beat, _ = _clock(db, session_id)
    return beat


def sealed_through(db, session_id):
    beat, sealed = _clock(db, session_id)
    return beat if sealed else beat - 1


def acceptance_beat(db, session_id):
    beat, sealed = _clock(db, session_id)
    if sealed:
        raise BusinessError('sealed_beat', 'new desk operations require an open beat boundary')
    return beat


def advance_clock(db, session_id, beat, *, seal=True):
    require_integer(beat, 'beat')
    if type(seal) is not bool:
        raise BusinessError('invalid_seal', 'seal must be a boolean', 422)
    previous, sealed = _clock(db, session_id)
    if beat < previous:
        raise BusinessError('clock_reversed', 'the session clock cannot go backwards')
    next_sealed = seal or (beat == previous and sealed)
    if (beat, next_sealed) != (previous, sealed):
        db.execute('''
            INSERT INTO session_clock (session_id, beat, sealed) VALUES (?, ?, ?)
            ON CONFLICT (session_id) DO UPDATE SET beat = excluded.beat, sealed = excluded.sealed
        ''', (session_id, beat, int(next_sealed)))
    return {'session_id': session_id, 'beat': beat, 'sealed_through': beat if next_sealed else beat - 1}
