from desks.journal import find_operation
from rounds.rules import BusinessError


def lookup_operation(db, session_id, turn_id, operation_id, seat, action):
    original = find_operation(db, session_id, turn_id, operation_id)
    if original is None:
        return None
    if (original.seat, original.action) != (seat, action):
        raise BusinessError('operation_conflict', 'operation_id already binds another seat or action')
    return original.receipt()


def restore_operation_receipt(db, session_id, turn_id, operation_id):
    original = find_operation(db, session_id, turn_id, operation_id)
    if original is None:
        raise BusinessError('unknown_operation', 'no formal operation with that identity', 404)
    return original.receipt()
