from dataclasses import dataclass


MAX_SQLITE_INTEGER = (1 << 63) - 1


class BusinessError(ValueError):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code = code
        self.status = status


class Accepted:
    """Payload answered with HTTP 202: the request is on hold, not settled."""

    def __init__(self, payload):
        self.payload = payload


def require_text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise BusinessError('invalid_text', f'{field} must be a nonempty string', 422)
    try:
        value.encode('utf-8')
    except UnicodeEncodeError as error:
        raise BusinessError('invalid_text', f'{field} must be valid UTF-8', 422) from error
    return value


def require_integer(value, field, *, minimum=0):
    if type(value) is not int or not minimum <= value <= MAX_SQLITE_INTEGER:
        raise BusinessError('invalid_integer', f'{field} must be an integer in range', 422)
    return value


@dataclass(frozen=True)
class TurnRule:
    turn_id: str
    speaker: str
    quota: int
    position: int


def validate_rules(turns):
    if not isinstance(turns, list) or not turns:
        raise BusinessError('invalid_rules', 'turns must be a nonempty array', 422)
    rules = []
    seen = set()
    for position, turn in enumerate(turns, start=1):
        if not isinstance(turn, dict) or turn.keys() != {'turn_id', 'speaker', 'quota'}:
            raise BusinessError('invalid_rule', 'each turn needs turn_id, speaker and quota', 422)
        turn_id = require_text(turn['turn_id'], 'turn_id')
        speaker = require_text(turn['speaker'], 'speaker')
        quota = require_integer(turn['quota'], 'quota', minimum=1)
        if turn_id in seen:
            raise BusinessError('duplicate_turn', f'duplicate turn {turn_id}', 422)
        seen.add(turn_id)
        rules.append(TurnRule(turn_id, speaker, quota, position))
    return tuple(rules)
