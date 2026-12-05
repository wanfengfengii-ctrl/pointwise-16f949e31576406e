from floor.history import round_actions
from rounds.lineup import previous_turn
from rounds.rules import BusinessError


def require_openable_turn(db, session_id, rule):
    if round_actions(db, session_id, rule.turn_id):
        raise BusinessError('already_opened', 'this turn already has a first opening')
    previous = previous_turn(db, session_id, rule)
    if previous is None:
        return
    actions = round_actions(db, session_id, previous.turn_id)
    if not actions:
        raise BusinessError('wrong_turn', 'the previous turn has not opened')
    if actions[-1].kind != 'cut':
        raise BusinessError('previous_mic_open', 'the previous microphone is still open')
