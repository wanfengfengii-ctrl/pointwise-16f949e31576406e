from floor.opening import open_mic
from floor.receipts import floor_event
from rounds.advance import require_openable_turn
from rounds.lineup import get_turn
from rounds.rules import BusinessError, require_text
from timing.clock import current_beat


def create_opening_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS open_requests (
            session_id TEXT NOT NULL,
            request_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            action_id TEXT NOT NULL REFERENCES mic_actions(action_id),
            quota INTEGER NOT NULL CHECK (quota > 0),
            PRIMARY KEY (session_id, request_id),
            UNIQUE (session_id, turn_id),
            FOREIGN KEY (session_id, turn_id) REFERENCES turn_rules(session_id, turn_id)
        )
    ''')


def get_opening_receipt(db, session_id, request_id):
    row = db.execute('''
        SELECT turn_id, action_id, quota FROM open_requests
        WHERE session_id = ? AND request_id = ?
    ''', (session_id, request_id)).fetchone()
    if row is None:
        return None
    turn_id, action_id, quota = row
    opening = floor_event(db, session_id, turn_id, action_id)
    return {
        'session_id': session_id,
        'turn_id': turn_id,
        'request_id': request_id,
        'status': 'opened',
        'quota': quota,
        'opening': opening,
    }


def open_round(db, session_id, turn_id, request_id):
    require_text(request_id, 'request_id')
    original = get_opening_receipt(db, session_id, request_id)
    if original is not None:
        if original['turn_id'] != turn_id:
            raise BusinessError('opening_conflict', 'request_id belongs to a different turn')
        return original

    turn = get_turn(db, session_id, turn_id)
    require_openable_turn(db, session_id, turn)
    opening = open_mic(db, session_id, turn_id, current_beat(db, session_id))
    db.execute('''
        INSERT INTO open_requests (session_id, request_id, turn_id, action_id, quota)
        VALUES (?, ?, ?, ?, ?)
    ''', (session_id, request_id, turn_id, opening['action_id'], turn.quota))
    return get_opening_receipt(db, session_id, request_id)
