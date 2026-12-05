import json
from dataclasses import asdict, dataclass

from records.provenance import resolve_provenance


@dataclass(frozen=True)
class RoundReport:
    session_id: str
    turn_id: str
    speaker: str
    position: int
    quota: int
    business_end_beat: int
    actual_cut_beat: int
    opening: dict
    cutoff: dict
    timing: dict
    status: str = 'final'


def create_report_schema(db):
    db.execute('''
        CREATE TABLE IF NOT EXISTS round_reports (
            session_id TEXT NOT NULL,
            turn_id TEXT NOT NULL,
            payload TEXT NOT NULL,
            PRIMARY KEY (session_id, turn_id),
            FOREIGN KEY (session_id, turn_id) REFERENCES turn_rules(session_id, turn_id)
        )
    ''')


def stored_round_report(db, session_id, turn_id):
    row = db.execute('''
        SELECT payload FROM round_reports WHERE session_id = ? AND turn_id = ?
    ''', (session_id, turn_id)).fetchone()
    return json.loads(row[0]) if row is not None else None


def report_ready(db, session_id, turn_id):
    return (
        stored_round_report(db, session_id, turn_id) is not None
        or resolve_provenance(db, session_id, turn_id) is not None
    )


def freeze_round_report(db, session_id, rule):
    existing = stored_round_report(db, session_id, rule.turn_id)
    if existing is not None:
        return existing
    provenance = resolve_provenance(db, session_id, rule.turn_id)
    if provenance is None:
        return None
    report = asdict(RoundReport(
        session_id, rule.turn_id, rule.speaker, rule.position, rule.quota, **provenance,
    ))
    db.execute('''
        INSERT INTO round_reports (session_id, turn_id, payload) VALUES (?, ?, ?)
    ''', (session_id, rule.turn_id, json.dumps(report, ensure_ascii=False, separators=(',', ':'))))
    return report
