from floor.history import write_action
from floor.receipts import first_action_receipt


def open_mic(db, session_id, turn_id, beat):
    original = first_action_receipt(db, session_id, turn_id, 'open')
    if original is not None:
        return original
    return write_action(db, session_id, turn_id, 'open', beat).receipt()
