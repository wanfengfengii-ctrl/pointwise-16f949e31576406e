from floor.history import write_action
from floor.receipts import first_action_receipt
from rounds.rules import BusinessError


def cut_mic(db, session_id, turn_id, beat, *, authorized):
    if not authorized:
        raise BusinessError('cut_not_authorized', 'cutoff requires proven exhaustion')
    original = first_action_receipt(db, session_id, turn_id, 'cut')
    if original is not None:
        return original
    opening = first_action_receipt(db, session_id, turn_id, 'open')
    if opening is None or beat <= opening['beat']:
        raise BusinessError('cut_not_open', 'cutoff requires a previously opened microphone')
    return write_action(db, session_id, turn_id, 'cut', beat).receipt()
