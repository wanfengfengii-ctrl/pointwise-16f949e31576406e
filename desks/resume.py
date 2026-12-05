from desks.journal import active_pause, append_operation, require_seat
from desks.receipts import lookup_operation
from floor.history import mic_is_open
from rounds.lineup import get_turn
from rounds.rules import BusinessError
from timing.clock import acceptance_beat


def accept_resume(db, session_id, turn_id, seat, operation_id):
    require_seat(seat)
    original = lookup_operation(db, session_id, turn_id, operation_id, seat, 'resume')
    if original is not None:
        return original
    get_turn(db, session_id, turn_id)
    if not mic_is_open(db, session_id, turn_id):
        raise BusinessError('mic_closed', 'a new resume requires an open microphone')
    if not active_pause(db, session_id, turn_id, seat):
        raise BusinessError('no_active_pause', 'this seat has no active pause to resume')
    beat = acceptance_beat(db, session_id)
    return append_operation(db, session_id, turn_id, seat, operation_id, 'resume', beat).receipt()
