from floor.history import round_actions
from floor.receipts import floor_event
from timing.deadline import read_timing


def resolve_provenance(db, session_id, turn_id):
    timing = read_timing(db, session_id, turn_id)
    if timing is None or timing['business_end_beat'] is None:
        return None
    actions = round_actions(db, session_id, turn_id)
    if tuple(action.kind for action in actions) != ('open', 'cut'):
        return None
    opening, cutoff = (
        floor_event(db, session_id, turn_id, action.action_id) for action in actions
    )
    end = timing['business_end_beat']
    if not opening['beat'] < end <= cutoff['beat'] or opening['ordinal'] >= cutoff['ordinal']:
        raise RuntimeError('round attribution conflicts with actual action provenance')
    return {
        'timing': timing,
        'opening': opening,
        'cutoff': cutoff,
        'business_end_beat': end,
        'actual_cut_beat': cutoff['beat'],
    }
