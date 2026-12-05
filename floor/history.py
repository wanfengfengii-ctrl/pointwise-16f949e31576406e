from dataclasses import asdict, dataclass


@dataclass(frozen=True)
class MicAction:
    session_id: str
    turn_id: str
    action_id: str
    kind: str
    beat: int
    ordinal: int

    def receipt(self):
        return asdict(self)


def create_floor_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS mic_actions (
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            action_id TEXT NOT NULL UNIQUE,
            kind TEXT NOT NULL CHECK (kind IN ('open', 'cut')),
            beat INTEGER NOT NULL CHECK (beat >= 0),
            ordinal INTEGER PRIMARY KEY,
            UNIQUE (session_id, turn_id, kind),
            FOREIGN KEY (session_id, turn_id) REFERENCES turn_rules(session_id, turn_id)
        )
    ''')


def write_action(db, session_id, turn_id, kind, beat):
    ordinal, = db.execute('SELECT COALESCE(MAX(ordinal), 0) + 1 FROM mic_actions').fetchone()
    action_id = f'mic-{ordinal}'
    db.execute('''
        INSERT INTO mic_actions (session_id, turn_id, action_id, kind, beat, ordinal)
        VALUES (?, ?, ?, ?, ?, ?)
    ''', (session_id, turn_id, action_id, kind, beat, ordinal))
    return MicAction(session_id, turn_id, action_id, kind, beat, ordinal)


def find_action(db, action_id):
    row = db.execute('''
        SELECT session_id, turn_id, action_id, kind, beat, ordinal
        FROM mic_actions WHERE action_id = ?
    ''', (action_id,)).fetchone()
    return MicAction(*row) if row is not None else None


def round_actions(db, session_id, turn_id):
    rows = db.execute('''
        SELECT session_id, turn_id, action_id, kind, beat, ordinal
        FROM mic_actions WHERE session_id = ? AND turn_id = ? ORDER BY ordinal
    ''', (session_id, turn_id))
    return tuple(MicAction(*row) for row in rows)


def mic_is_open(db, session_id, turn_id):
    actions = round_actions(db, session_id, turn_id)
    return bool(actions) and actions[-1].kind == 'open'
