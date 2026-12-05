from rounds.registration import read_session
from rounds.rules import BusinessError


def ordered_turns(db, session_id):
    return read_session(db, session_id)


def get_turn(db, session_id, turn_id):
    for rule in ordered_turns(db, session_id):
        if rule.turn_id == turn_id:
            return rule
    raise BusinessError('unknown_turn', 'turn is absent from the registered lineup', 404)


def previous_turn(db, session_id, rule):
    if rule.position == 1:
        return None
    return ordered_turns(db, session_id)[rule.position - 2]
