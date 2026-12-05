from floor.cutoff import cut_mic
from floor.history import round_actions
from rounds.lineup import get_turn
from rounds.rules import Accepted, BusinessError, require_integer
from standby.store import outstanding_grant
from timing.allowance import tally_allowance
from timing.clock import advance_clock
from timing.coverage import known_beats
from timing.deadline import adjudicate_deadline, commit_timing, read_timing


def _view(session_id, turn_id, timing, opening, cutoff):
    return {
        **timing,
        'session_id': session_id,
        'turn_id': turn_id,
        'mic_open': cutoff is None,
        'opening': opening,
        'cutoff': cutoff,
    }


def _standby_hold(session_id, turn_id, opening):
    return Accepted({
        'session_id': session_id,
        'turn_id': turn_id,
        'opening': opening,
        'mic_open': True,
        'cutoff': None,
        'status': 'standby_outstanding',
    })


def tick(db, session_id, turn_id, beat):
    rule = get_turn(db, session_id, turn_id)
    actions = round_actions(db, session_id, turn_id)
    if not actions:
        raise BusinessError('turn_not_opened', 'timing requires a first opening')
    require_integer(beat, 'beat')
    if outstanding_grant(db, session_id, turn_id) is not None:
        return _standby_hold(session_id, turn_id, actions[0].receipt())
    advance_clock(db, session_id, beat)
    opening = actions[0]
    cutoff = actions[-1] if actions[-1].kind == 'cut' else None
    prior = read_timing(db, session_id, turn_id)
    if prior is not None and prior['status'] == 'final':
        if cutoff is None:
            raise RuntimeError('terminal timing is missing its cutoff action')
        return _view(session_id, turn_id, prior, opening.receipt(), cutoff.receipt())

    through = cutoff.beat if cutoff is not None else beat
    known = known_beats(db, session_id, turn_id, first=opening.beat + 1, through=through) if through > opening.beat else {}
    tally = tally_allowance(rule.quota, opening.beat, through, known)
    decision = adjudicate_deadline(tally)
    timing = commit_timing(db, session_id, turn_id, decision)
    cutoff_receipt = cutoff.receipt() if cutoff is not None else None
    if decision.can_cut and cutoff_receipt is None:
        cutoff_receipt = cut_mic(db, session_id, turn_id, beat, authorized=decision.can_cut)
    return _view(session_id, turn_id, timing, opening.receipt(), cutoff_receipt)
