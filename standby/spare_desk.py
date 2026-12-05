from rounds.rules import Accepted, BusinessError, require_integer
from standby.protocol import (
    FACT_FIELDS, check_fact_payload, check_handoff_payload, open_envelope, require_role,
    sign_envelope,
)
from standby.store import (
    get_grant, insert_grant, list_received_facts, remember_received_fact, settle_grant,
)
from timing.allowance import tally_allowance
from timing.coverage import BeatEvidence
from timing.deadline import adjudicate_deadline

# The paired desks mint mic actions from disjoint ordinal ranges so a standby
# cut can join the main floor record without disturbing its original identity.
STANDBY_ORDINAL_BASE = 1 << 40


def _handoff_of(grant):
    return check_handoff_payload(open_envelope(grant['handoff'], 'standby_handoff', 'handoff'))


def _require_grant(db, grant_id):
    grant = get_grant(db, grant_id)
    if grant is None:
        raise BusinessError('unknown_grant', 'no standby grant with that identity', 404)
    return grant


def install_grant(db, grant_id, handoff):
    require_role('standby')
    payload = check_handoff_payload(open_envelope(handoff, 'standby_handoff', 'handoff'))
    if payload['grant_id'] != grant_id:
        raise BusinessError('grant_conflict', 'handoff belongs to a different grant')
    existing = get_grant(db, grant_id)
    if existing is not None:
        if existing['handoff'] != handoff:
            raise BusinessError('grant_conflict', 'a different handoff is already installed')
        if existing['phase'] != 'active':
            raise BusinessError('grant_settled', 'a settled grant cannot be installed again')
        return {'grant_id': grant_id}
    insert_grant(db, grant_id, payload['session_id'], payload['turn_id'], handoff, 'active')
    return {'grant_id': grant_id}


def accept_fact(db, grant_id, fact):
    require_role('standby')
    grant = _require_grant(db, grant_id)
    if grant['phase'] != 'active':
        raise BusinessError('grant_settled', 'a settled grant cannot receive facts')
    payload = check_fact_payload(open_envelope(fact, 'standby_fact', 'fact'))
    payload = {key: payload[key] for key in FACT_FIELDS}
    handoff = _handoff_of(grant)
    if (payload['session_id'], payload['turn_id']) != (handoff['session_id'], handoff['turn_id']):
        raise BusinessError('standby_fact_conflict', 'fact belongs to another session or turn')
    if payload['beat'] > handoff['sealed_through'] or payload['beat'] <= handoff['opening']['beat']:
        raise BusinessError('standby_fact_conflict', 'fact beat is outside the takeover boundary')
    remember_received_fact(db, grant_id, payload)
    return {'grant_id': grant_id}


def _known_beats(db, grant_id, handoff):
    known = {}
    for fact in (*handoff['facts'], *list_received_facts(db, grant_id)):
        known.setdefault(fact['beat'], {})[fact['seat']] = BeatEvidence(**fact)
    return known


def _outcome(db, grant, handoff, phase, cutoff):
    return sign_envelope('standby_outcome', {
        'grant_id': grant['grant_id'],
        'session_id': handoff['session_id'],
        'turn_id': handoff['turn_id'],
        'phase': phase,
        'cutoff': cutoff,
        'facts': list_received_facts(db, grant['grant_id']),
    })


def spare_tick(db, grant_id, beat):
    require_role('standby')
    require_integer(beat, 'beat')
    grant = _require_grant(db, grant_id)
    if grant['phase'] == 'returned':
        raise BusinessError('grant_settled', 'this grant was returned without a cut')
    if grant['phase'] == 'cut':
        cutoff = grant['cutoff']
        if cutoff['beat'] != beat:
            raise BusinessError('grant_conflict', 'the original cut already settled this grant')
        return {'phase': 'cut', 'cutoff': cutoff, 'outcome': grant['outcome']}
    handoff = _handoff_of(grant)
    opening = handoff['opening']
    if beat < handoff['grant_beat'] or beat <= opening['beat']:
        raise BusinessError('grant_beat', 'the actual beat must not precede the takeover beat')
    known = _known_beats(db, grant_id, handoff)
    decision = adjudicate_deadline(tally_allowance(handoff['quota'], opening['beat'], beat, known))
    if not decision.can_cut:
        return Accepted({'grant_id': grant_id, 'phase': 'active', 'cutoff': None})
    ordinal = STANDBY_ORDINAL_BASE + opening['ordinal']
    cutoff = {
        'session_id': handoff['session_id'],
        'turn_id': handoff['turn_id'],
        'action_id': f'mic-{ordinal}',
        'kind': 'cut',
        'beat': beat,
        'ordinal': ordinal,
    }
    outcome = _outcome(db, grant, handoff, 'cut', cutoff)
    settle_grant(db, grant_id, 'cut', outcome, cutoff)
    return {'phase': 'cut', 'cutoff': cutoff, 'outcome': outcome}


def return_grant(db, grant_id):
    require_role('standby')
    grant = _require_grant(db, grant_id)
    if grant['phase'] == 'cut':
        return {'phase': 'cut', 'cutoff': grant['cutoff'], 'outcome': grant['outcome']}
    if grant['phase'] == 'returned':
        return {'phase': 'returned', 'cutoff': None, 'outcome': grant['outcome']}
    handoff = _handoff_of(grant)
    outcome = _outcome(db, grant, handoff, 'returned', None)
    settle_grant(db, grant_id, 'returned', outcome)
    return {'phase': 'returned', 'cutoff': None, 'outcome': outcome}
