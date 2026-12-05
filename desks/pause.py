from desks.journal import active_pause, append_operation, require_seat
from desks.receipts import lookup_operation
from floor.history import mic_is_open
from rounds.lineup import get_turn
from rounds.rules import BusinessError
from timing.clock import acceptance_beat


def accept_pause(db, session_id, turn_id, seat, operation_id):
    require_seat(seat)
    original = lookup_operation(db, session_id, turn_id, operation_id, seat, 'pause')
    if original is not None:
        return original
    get_turn(db, session_id, turn_id)
    if not mic_is_open(db, session_id, turn_id):
        raise BusinessError('mic_closed', 'a new pause requires an open microphone')
    if active_pause(db, session_id, turn_id, seat):
        raise BusinessError('already_paused', 'this seat already has an active pause')
    beat = acceptance_beat(db, session_id)
    return append_operation(db, session_id, turn_id, seat, operation_id, 'pause', beat).receipt()
