import sqlite3
from dataclasses import asdict

from desks.evidence import resolve_delivery
from floor.history import round_actions
from rounds.lineup import get_turn
from rounds.rules import BusinessError
from standby.protocol import (
    check_outcome_payload, open_envelope, require_role, sign_envelope,
)
from standby.store import get_grant, get_round_grant, insert_grant, settle_grant
from timing.allowance import tally_allowance
from timing.clock import advance_clock, current_beat, sealed_through
from timing.coverage import BeatEvidence, known_beats, receive_evidence
from timing.deadline import adjudicate_deadline, commit_timing


def _received_facts(db, session_id, turn_id, through):
    facts = []
    if through >= 1:
        known = known_beats(db, session_id, turn_id, first=1, through=through)
        for beat in sorted(known):
            for seat in sorted(known[beat]):
                facts.append(asdict(known[beat][seat]))
    return facts


def issue_grant(db, session_id, turn_id, grant_id):
    require_role('main')
    rule = get_turn(db, session_id, turn_id)
    existing = get_grant(db, grant_id)
    if existing is not None:
        if (existing['session_id'], existing['turn_id']) != (session_id, turn_id):
            raise BusinessError('grant_conflict', 'grant_id already binds another round')
        return {'grant_id': grant_id, 'handoff': existing['handoff']}
    if get_round_grant(db, session_id, turn_id) is not None:
        raise BusinessError('grant_conflict', 'this round already ran a standby takeover')
    actions = round_actions(db, session_id, turn_id)
    if not actions:
        raise BusinessError('grant_not_open', 'standby takeover requires an opened round')
    if actions[-1].kind == 'cut':
        raise BusinessError('grant_already_cut', 'standby takeover requires an uncut microphone')
    boundary = sealed_through(db, session_id)
    handoff = sign_envelope('standby_handoff', {
        'grant_id': grant_id,
        'session_id': session_id,
        'turn_id': turn_id,
        'quota': rule.quota,
        'opening': actions[0].receipt(),
        'grant_beat': current_beat(db, session_id),
        'sealed_through': boundary,
        'facts': _received_facts(db, session_id, turn_id, boundary),
    })
    insert_grant(db, grant_id, session_id, turn_id, handoff, 'outstanding')
    return {'grant_id': grant_id, 'handoff': handoff}


def sign_out_fact(db, session_id, turn_id, seat, beat, fact_id):
    require_role('main')
    evidence = resolve_delivery(db, session_id, turn_id, seat, beat, fact_id)
    return {'fact': sign_envelope('standby_fact', asdict(BeatEvidence.from_delivery(evidence)))}


def _import_fact(db, grant, handoff, fact):
    if (fact['session_id'], fact['turn_id']) != (grant['session_id'], grant['turn_id']):
        raise BusinessError('standby_fact_conflict', 'outcome fact belongs to another round')
    if fact['beat'] > handoff['sealed_through']:
        raise BusinessError('standby_fact_conflict', 'outcome fact is beyond the takeover boundary')
    try:
        evidence = resolve_delivery(
            db, fact['session_id'], fact['turn_id'], fact['seat'], fact['beat'], fact['fact_id'])
    except BusinessError as error:
        raise BusinessError(
            'standby_fact_conflict', 'outcome fact was never issued by this desk') from error
    if asdict(BeatEvidence.from_delivery(evidence)) != fact:
        raise BusinessError('standby_fact_conflict', 'outcome fact conflicts with the issued original')
    receive_evidence(db, evidence)


def _record_cut(db, grant, handoff, cutoff):
    opening = handoff['opening']
    if (cutoff['session_id'], cutoff['turn_id']) != (grant['session_id'], grant['turn_id']):
        raise BusinessError('standby_cutoff_conflict', 'cutoff belongs to another round')
    if cutoff['beat'] <= opening['beat'] or cutoff['beat'] < handoff['grant_beat']:
        raise BusinessError('standby_cutoff_conflict', 'cutoff beat precedes the takeover position')
    if cutoff['ordinal'] <= opening['ordinal']:
        raise BusinessError('standby_cutoff_conflict', 'cutoff ordinal does not follow the opening')
    try:
        db.execute('''
            INSERT INTO mic_actions (session_id, turn_id, action_id, kind, beat, ordinal)
            VALUES (?, ?, ?, 'cut', ?, ?)
        ''', (grant['session_id'], grant['turn_id'], cutoff['action_id'],
              cutoff['beat'], cutoff['ordinal']))
    except sqlite3.IntegrityError as error:
        raise BusinessError(
            'standby_cutoff_conflict', 'cutoff action conflicts with the floor record') from error
    if current_beat(db, grant['session_id']) < cutoff['beat']:
        advance_clock(db, grant['session_id'], cutoff['beat'], seal=True)


def _commit_timing(db, grant, cutoff):
    rule = get_turn(db, grant['session_id'], grant['turn_id'])
    opening = round_actions(db, grant['session_id'], grant['turn_id'])[0]
    through = cutoff['beat']
    known = known_beats(db, grant['session_id'], grant['turn_id'],
                        first=opening.beat + 1, through=through) if through > opening.beat else {}
    decision = adjudicate_deadline(tally_allowance(rule.quota, opening.beat, through, known))
    commit_timing(db, grant['session_id'], grant['turn_id'], decision)


def reconcile_grant(db, grant_id, outcome):
    require_role('main')
    grant = get_grant(db, grant_id)
    if grant is None:
        raise BusinessError('unknown_grant', 'no standby grant with that identity', 404)
    payload = check_outcome_payload(open_envelope(outcome, 'standby_outcome', 'outcome'))
    if grant['phase'] != 'outstanding':
        if grant['outcome'] != outcome:
            raise BusinessError('grant_conflict', 'grant already reconciled with a different outcome')
        return {'phase': grant['phase'], 'cutoff': grant['cutoff']}
    handoff = open_envelope(grant['handoff'], 'standby_handoff', 'handoff')
    if (payload['grant_id'], payload['session_id'], payload['turn_id']) != (
            grant_id, grant['session_id'], grant['turn_id']):
        raise BusinessError('grant_conflict', 'outcome belongs to a different grant')
    for fact in payload['facts']:
        _import_fact(db, grant, handoff, fact)
    if payload['phase'] == 'cut':
        cutoff = payload['cutoff']
        _record_cut(db, grant, handoff, cutoff)
        _commit_timing(db, grant, cutoff)
        settle_grant(db, grant_id, 'cut', outcome, cutoff)
        return {'phase': 'cut', 'cutoff': cutoff}
    settle_grant(db, grant_id, 'returned', outcome)
    return {'phase': 'returned', 'cutoff': None}
