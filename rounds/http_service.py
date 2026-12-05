import argparse
import json
import sqlite3
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from desks.evidence import create_evidence_schema, hand_back_facts, resolve_delivery
from desks.journal import create_desk_schema
from desks.pause import accept_pause
from desks.receipts import restore_operation_receipt
from desks.resume import accept_resume
from floor.history import create_floor_schema, round_actions
from floor.receipts import floor_event
from records.lookup import round_report
from records.round_report import create_report_schema
from records.session import close_session, create_book_schema
from rounds.lineup import get_turn
from rounds.opening import create_opening_schema, open_round
from rounds.registration import create_session_schema, read_session, register_session
from rounds.rules import Accepted, BusinessError, require_text
from standby.main_desk import issue_grant, reconcile_grant, sign_out_fact
from standby.spare_desk import accept_fact, install_grant, return_grant, spare_tick
from standby.store import create_standby_schema, grant_phase
from timing.clock import advance_clock, create_clock_schema
from timing.coverage import create_coverage_schema, receive_evidence
from timing.deadline import create_timing_schema
from timing.reconcile import tick


def _connection(database):
    db = sqlite3.connect(database, timeout=5)
    db.execute('PRAGMA foreign_keys = ON')
    return db


def initialize_database(database):
    with closing(_connection(database)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        for create in (
            create_session_schema, create_clock_schema, create_floor_schema,
            create_opening_schema, create_desk_schema, create_evidence_schema,
            create_coverage_schema, create_timing_schema, create_report_schema, create_book_schema,
            create_standby_schema,
        ):
            create(db)


def _set_clock(db, session_id, beat, seal):
    read_session(db, session_id)
    return advance_clock(db, session_id, beat, seal=seal)


def _pause_action(db, session_id, turn_id, seat, action, operation_id):
    if action == 'pause':
        return accept_pause(db, session_id, turn_id, seat, operation_id)
    if action == 'resume':
        return accept_resume(db, session_id, turn_id, seat, operation_id)
    raise BusinessError('invalid_action', 'action must be pause or resume', 422)


def _hand_back(db, session_id, turn_id, seat, beat):
    return hand_back_facts(db, session_id, turn_id, seat, beat).package()


def _deliver(db, session_id, turn_id, seat, beat, fact_id):
    evidence = resolve_delivery(db, session_id, turn_id, seat, beat, fact_id)
    return receive_evidence(db, evidence)


def _history(db, session_id, turn_id):
    get_turn(db, session_id, turn_id)
    return {'actions': [action.receipt() for action in round_actions(db, session_id, turn_id)]}


_ROUND = {'session_id', 'turn_id'}
_FACT = _ROUND | {'seat', 'beat'}
_POST = {
    '/register_session': ({'session_id', 'turns'}, register_session),
    '/open_round': (_ROUND | {'request_id'}, open_round),
    '/clock': ({'session_id', 'beat', 'seal'}, _set_clock),
    '/pause_action': (_ROUND | {'seat', 'action', 'operation_id'}, _pause_action),
    '/hand_back_facts': (_FACT, _hand_back),
    '/receive_evidence': (_FACT | {'fact_id'}, _deliver),
    '/tick': (_ROUND | {'beat'}, tick),
    '/close_session': ({'session_id'}, close_session),
    '/standby_grants': (_ROUND | {'grant_id'}, issue_grant),
    '/standby_install': ({'grant_id', 'handoff'}, install_grant),
    '/standby_fact': (_FACT | {'fact_id'}, sign_out_fact),
    '/standby_facts': ({'grant_id', 'fact'}, accept_fact),
    '/standby_tick': ({'grant_id', 'beat'}, spare_tick),
    '/standby_return': ({'grant_id'}, return_grant),
    '/standby_reconcile': ({'grant_id', 'outcome'}, reconcile_grant),
}
_GET = {
    '/desk_operation': (_ROUND | {'operation_id'}, restore_operation_receipt),
    '/floor_event': (_ROUND | {'action_id'}, floor_event),
    '/floor_history': (_ROUND, _history),
    '/round_report': (_ROUND, round_report),
    '/standby_grants': ({'grant_id'}, grant_phase),
}
_TEXT = _ROUND | {'request_id', 'seat', 'action', 'operation_id', 'action_id', 'grant_id'}


def _query_fields(query):
    try:
        pairs = parse_qsl(query, keep_blank_values=True, strict_parsing=True, errors='strict')
    except ValueError as error:
        raise BusinessError('invalid_query', 'malformed query parameters', 400) from error
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise BusinessError('invalid_query', 'duplicate query parameter', 400)
    return fields


def dispatch(db, method, target, body=None):
    try:
        url = urlsplit(target)
    except ValueError as error:
        raise BusinessError('invalid_path', 'malformed request target', 400) from error
    if url.scheme or url.netloc or url.fragment:
        raise BusinessError('invalid_path', 'an origin-relative path is required', 400)
    routing = _GET if method == 'GET' else _POST if method == 'POST' else {}
    route = routing.get(url.path)
    if route is None:
        if url.path in _GET or url.path in _POST:
            raise BusinessError('invalid_method', 'method not allowed for this path', 405)
        raise BusinessError('unknown_path', 'unknown HTTP path', 404)
    fields, handler = route
    if method == 'GET':
        values = _query_fields(url.query)
    else:
        if url.query:
            raise BusinessError('invalid_query', 'POST fields belong in the JSON object', 400)
        values = body
    if not isinstance(values, dict) or values.keys() != fields:
        raise BusinessError('invalid_fields', 'expected fields: ' + ', '.join(sorted(fields)), 422)
    for field in sorted(_TEXT & fields):
        require_text(values[field], field)

    # Every public request owns a complete transaction, including lazy report snapshots.
    with db:
        db.execute('BEGIN IMMEDIATE')
        return handler(db, **values)


def _unique_object(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError('duplicate object member')
    return result


def _invalid_constant(value):
    raise ValueError(f'invalid JSON number {value}')


class _Handler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def _json_body(self):
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size <= 0:
                raise ValueError('empty body')
            raw = self.rfile.read(size)
            if len(raw) != size:
                raise ValueError('truncated body')
            return json.loads(raw.decode('utf-8'), object_pairs_hook=_unique_object, parse_constant=_invalid_constant)
        except (ValueError, RecursionError) as error:
            raise BusinessError('invalid_json', 'a complete UTF-8 JSON body is required', 400) from error

    def _reply(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _handle(self):
        try:
            body = self._json_body() if self.command == 'POST' else None
            with closing(_connection(self.server.database)) as db:
                result = dispatch(db, self.command, self.path, body)
        except BusinessError as error:
            self._reply(error.status, {'error': {'code': error.code, 'message': str(error)}})
            return
        if isinstance(result, Accepted):
            self._reply(202, result.payload)
            return
        self._reply(200, result)

    do_GET = _handle
    do_POST = _handle


class _LocalServer(ThreadingHTTPServer):
    def __init__(self, database, port):
        self.database = database
        super().__init__(('127.0.0.1', port), _Handler)


def serve(database, port=0):
    initialize_database(database)
    return _LocalServer(database, port)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Run the debate timing service on loopback')
    parser.add_argument('--db', type=Path, required=True)
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--session-file', type=Path)
    args = parser.parse_args(argv)
    if not 0 <= args.port <= 65535:
        parser.error('port must be between 0 and 65535')
    try:
        with serve(args.db, args.port) as server:
            if args.session_file is not None:
                seed = json.loads(args.session_file.read_text(encoding='utf-8'), object_pairs_hook=_unique_object)
                with closing(_connection(args.db)) as db:
                    dispatch(db, 'POST', '/register_session', seed)
            print(f'Listening on 127.0.0.1:{server.server_port}', flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                return 0
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.exit(2, f'{parser.prog}: {error}\n')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
