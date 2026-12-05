from floor.history import find_action, round_actions
from rounds.rules import BusinessError


def floor_event(db, session_id, turn_id, action_id):
    action = find_action(db, action_id)
    if action is None or (action.session_id, action.turn_id) != (session_id, turn_id):
        raise BusinessError('unknown_mic_action', 'no actual action in this turn has that identity', 404)
    return action.receipt()


def first_action_receipt(db, session_id, turn_id, kind):
    for action in round_actions(db, session_id, turn_id):
        if action.kind == kind:
            return action.receipt()
    return None
