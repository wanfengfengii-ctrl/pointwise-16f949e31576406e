from dataclasses import asdict

from rounds.rules import BusinessError, TurnRule, require_text, validate_rules


def create_session_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS sessions (
            session_id TEXT PRIMARY KEY
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS turn_rules (
            session_id TEXT NOT NULL REFERENCES sessions(session_id),
            turn_id TEXT NOT NULL,
            speaker TEXT NOT NULL,
            quota INTEGER NOT NULL CHECK (quota > 0),
            position INTEGER NOT NULL CHECK (position > 0),
            PRIMARY KEY (session_id, turn_id),
            UNIQUE (session_id, position)
        )
    ''')


def read_session(db, session_id):
    if db.execute('SELECT 1 FROM sessions WHERE session_id = ?', (session_id,)).fetchone() is None:
        raise BusinessError('unknown_session', 'session is not registered', 404)
    rows = db.execute('''
        SELECT turn_id, speaker, quota, position FROM turn_rules
        WHERE session_id = ? ORDER BY position
    ''', (session_id,))
    return tuple(TurnRule(*row) for row in rows)


def register_session(db, session_id, turns):
    require_text(session_id, 'session_id')
    rules = validate_rules(turns)
    result = db.execute('''
        INSERT INTO sessions (session_id) VALUES (?)
        ON CONFLICT (session_id) DO NOTHING
    ''', (session_id,))
    if result.rowcount:
        db.executemany('''
            INSERT INTO turn_rules (session_id, turn_id, speaker, quota, position)
            VALUES (?, ?, ?, ?, ?)
        ''', [(session_id, rule.turn_id, rule.speaker, rule.quota, rule.position) for rule in rules])
    registered = read_session(db, session_id)
    if registered != rules:
        raise BusinessError('rules_conflict', 'session already has different rules')
    return {'session_id': session_id, 'turns': [asdict(rule) for rule in registered]}
