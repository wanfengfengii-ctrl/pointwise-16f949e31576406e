import json

from rounds.rules import BusinessError
from standby.protocol import canonical, require_role


def create_standby_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS standby_grants (
            grant_id TEXT PRIMARY KEY,
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            handoff TEXT NOT NULL,
            phase TEXT NOT NULL CHECK (phase IN ('outstanding', 'active', 'returned', 'cut')),
            outcome TEXT,
            cutoff TEXT
        )
    ''')
    db.execute('''
        CREATE UNIQUE INDEX IF NOT EXISTS standby_grants_by_round
        ON standby_grants (session_id, turn_id)
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS standby_received_facts (
            grant_id TEXT NOT NULL REFERENCES standby_grants(grant_id),
            seat TEXT NOT NULL CHECK (seat IN ('judge', 'host')),
            beat INTEGER NOT NULL CHECK (beat > 0),
            fact TEXT NOT NULL,
            PRIMARY KEY (grant_id, seat, beat)
        )
    ''')


def _decode(row):
    if row is None:
        return None
    grant_id, session_id, turn_id, handoff, phase, outcome, cutoff = row
    return {
        'grant_id': grant_id,
        'session_id': session_id,
        'turn_id': turn_id,
        'handoff': json.loads(handoff),
        'phase': phase,
        'outcome': json.loads(outcome) if outcome is not None else None,
        'cutoff': json.loads(cutoff) if cutoff is not None else None,
    }


def _find_grant(db, where, params):
    row = db.execute(f'''
        SELECT grant_id, session_id, turn_id, handoff, phase, outcome, cutoff
        FROM standby_grants WHERE {where}
    ''', params).fetchone()
    return _decode(row)


def get_grant(db, grant_id):
    return _find_grant(db, 'grant_id = ?', (grant_id,))


def get_round_grant(db, session_id, turn_id):
    return _find_grant(db, 'session_id = ? AND turn_id = ?', (session_id, turn_id))


def outstanding_grant(db, session_id, turn_id):
    return _find_grant(
        db, "session_id = ? AND turn_id = ? AND phase = 'outstanding'", (session_id, turn_id))


def insert_grant(db, grant_id, session_id, turn_id, handoff, phase):
    db.execute('''
        INSERT INTO standby_grants (grant_id, session_id, turn_id, handoff, phase)
        VALUES (?, ?, ?, ?, ?)
    ''', (grant_id, session_id, turn_id, canonical(handoff), phase))


def settle_grant(db, grant_id, phase, outcome, cutoff=None):
    db.execute('''
        UPDATE standby_grants SET phase = ?, outcome = ?, cutoff = ? WHERE grant_id = ?
    ''', (phase, canonical(outcome),
          canonical(cutoff) if cutoff is not None else None, grant_id))


def list_received_facts(db, grant_id):
    rows = db.execute('''
        SELECT fact FROM standby_received_facts WHERE grant_id = ? ORDER BY beat, seat
    ''', (grant_id,))
    return [json.loads(row[0]) for row in rows]


def remember_received_fact(db, grant_id, fact):
    db.execute('''
        INSERT INTO standby_received_facts (grant_id, seat, beat, fact) VALUES (?, ?, ?, ?)
        ON CONFLICT (grant_id, seat, beat) DO NOTHING
    ''', (grant_id, fact['seat'], fact['beat'], canonical(fact)))
    row = db.execute('''
        SELECT fact FROM standby_received_facts WHERE grant_id = ? AND seat = ? AND beat = ?
    ''', (grant_id, fact['seat'], fact['beat'])).fetchone()
    if json.loads(row[0]) != fact:
        raise BusinessError(
            'standby_fact_conflict', 'a different fact is already received for this seat and beat')


def grant_phase(db, grant_id):
    require_role('main', 'standby')
    grant = get_grant(db, grant_id)
    if grant is None:
        raise BusinessError('unknown_grant', 'no standby grant with that identity', 404)
    return {'grant_id': grant_id, 'phase': grant['phase'], 'cutoff': grant['cutoff']}
