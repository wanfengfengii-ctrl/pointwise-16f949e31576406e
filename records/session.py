import json

from records.round_report import freeze_round_report, report_ready
from rounds.lineup import ordered_turns
from rounds.rules import BusinessError


def create_book_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS session_books (
            session_id TEXT PRIMARY KEY REFERENCES sessions(session_id)
        )
    ''')
    db.execute('''
        CREATE TABLE IF NOT EXISTS session_book_turns (
            session_id TEXT NOT NULL REFERENCES session_books(session_id),
            position INTEGER NOT NULL CHECK (position > 0),
            turn_id TEXT NOT NULL,
            PRIMARY KEY (session_id, position),
            UNIQUE (session_id, turn_id),
            FOREIGN KEY (session_id, turn_id) REFERENCES round_reports(session_id, turn_id)
        )
    ''')


def stored_session_book(db, session_id):
    if db.execute('SELECT 1 FROM session_books WHERE session_id = ?', (session_id,)).fetchone() is None:
        return None
    rows = db.execute('''
        SELECT report.payload
        FROM session_book_turns AS entry
        JOIN round_reports AS report
          ON report.session_id = entry.session_id AND report.turn_id = entry.turn_id
        WHERE entry.session_id = ? ORDER BY entry.position
    ''', (session_id,))
    return {'session_id': session_id, 'status': 'closed', 'rounds': [json.loads(row[0]) for row in rows]}


def close_session(db, session_id):
    existing = stored_session_book(db, session_id)
    if existing is not None:
        return existing
    rules = ordered_turns(db, session_id)
    for rule in rules:
        if not report_ready(db, session_id, rule.turn_id):
            raise BusinessError('unfinished_turn', f'turn {rule.turn_id} lacks a formal final report')
    for rule in rules:
        freeze_round_report(db, session_id, rule)
    db.execute('INSERT INTO session_books (session_id) VALUES (?)', (session_id,))
    db.executemany('''
        INSERT INTO session_book_turns (session_id, position, turn_id) VALUES (?, ?, ?)
    ''', [(session_id, rule.position, rule.turn_id) for rule in rules])
    return stored_session_book(db, session_id)
