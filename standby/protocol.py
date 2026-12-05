import hashlib
import hmac
import json
import os

from rounds.rules import BusinessError, require_integer, require_text


def desk_role():
    return os.environ.get('STANDBY_ROLE')


def require_role(*roles):
    role = desk_role()
    if role not in roles:
        raise BusinessError('standby_role', 'this desk is not deployed for the requested standby duty')
    return role


def canonical(payload):
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def _shared_key():
    key = os.environ.get('STANDBY_SHARED_KEY')
    if not key:
        raise BusinessError('standby_unconfigured', 'STANDBY_SHARED_KEY is not deployed on this desk')
    return key.encode('utf-8')


def _signature(payload):
    return hmac.new(_shared_key(), canonical(payload).encode('utf-8'), hashlib.sha256).hexdigest()


def sign_envelope(kind, fields):
    payload = {'kind': kind, **fields}
    return {'payload': payload, 'signature': _signature(payload)}


def open_envelope(envelope, kind, field):
    if (not isinstance(envelope, dict) or set(envelope.keys()) != {'payload', 'signature'}
            or not isinstance(envelope['payload'], dict)
            or not isinstance(envelope['signature'], str)):
        raise BusinessError('invalid_envelope', f'{field} must be a signed payload envelope', 422)
    payload = envelope['payload']
    if not hmac.compare_digest(_signature(payload), envelope['signature']):
        raise BusinessError('standby_signature', f'{field} does not carry the shared signature')
    if payload.get('kind') != kind:
        raise BusinessError('standby_envelope_kind', f'{field} is not a {kind} envelope')
    return payload


FACT_FIELDS = ('fact_id', 'session_id', 'turn_id', 'seat', 'beat', 'paused',
               'operation_id', 'operation_ordinal', 'accepted_beat')
ACTION_FIELDS = ('session_id', 'turn_id', 'action_id', 'kind', 'beat', 'ordinal')


def check_fact_payload(fact, field='fact'):
    if not isinstance(fact, dict) or set(fact.keys()) - {'kind'} != set(FACT_FIELDS):
        raise BusinessError('invalid_fact', f'{field} must be a complete signed fact', 422)
    require_integer(fact['fact_id'], 'fact_id', minimum=1)
    require_text(fact['session_id'], 'session_id')
    require_text(fact['turn_id'], 'turn_id')
    if fact['seat'] not in ('judge', 'host'):
        raise BusinessError('invalid_seat', 'seat must be judge or host', 422)
    require_integer(fact['beat'], 'beat', minimum=1)
    if type(fact['paused']) is not bool:
        raise BusinessError('invalid_fact', 'paused must be a boolean', 422)
    if fact['operation_id'] is not None:
        require_text(fact['operation_id'], 'operation_id')
    for key, minimum in (('operation_ordinal', 1), ('accepted_beat', 0)):
        if fact[key] is not None:
            require_integer(fact[key], key, minimum=minimum)
    return fact


def check_action_receipt(action, kind, field):
    if not isinstance(action, dict) or set(action.keys()) != set(ACTION_FIELDS):
        raise BusinessError('invalid_action_receipt', f'{field} must be a complete mic action receipt', 422)
    require_text(action['session_id'], 'session_id')
    require_text(action['turn_id'], 'turn_id')
    require_text(action['action_id'], 'action_id')
    if action['kind'] != kind:
        raise BusinessError('invalid_action_receipt', f'{field} must be a {kind} action', 422)
    require_integer(action['beat'], 'beat')
    require_integer(action['ordinal'], 'ordinal', minimum=1)
    return action


def check_handoff_payload(payload):
    expected = {'kind', 'grant_id', 'session_id', 'turn_id', 'quota', 'opening',
                'grant_beat', 'sealed_through', 'facts'}
    if set(payload.keys()) != expected:
        raise BusinessError('invalid_handoff', 'handoff payload is incomplete', 422)
    require_text(payload['grant_id'], 'grant_id')
    require_text(payload['session_id'], 'session_id')
    require_text(payload['turn_id'], 'turn_id')
    require_integer(payload['quota'], 'quota', minimum=1)
    check_action_receipt(payload['opening'], 'open', 'opening')
    require_integer(payload['grant_beat'], 'grant_beat')
    require_integer(payload['sealed_through'], 'sealed_through')
    if not isinstance(payload['facts'], list):
        raise BusinessError('invalid_handoff', 'facts must be an array', 422)
    for fact in payload['facts']:
        check_fact_payload(fact)
    return payload


def check_outcome_payload(payload):
    expected = {'kind', 'grant_id', 'session_id', 'turn_id', 'phase', 'cutoff', 'facts'}
    if set(payload.keys()) != expected:
        raise BusinessError('invalid_outcome', 'outcome payload is incomplete', 422)
    require_text(payload['grant_id'], 'grant_id')
    require_text(payload['session_id'], 'session_id')
    require_text(payload['turn_id'], 'turn_id')
    if payload['phase'] not in ('cut', 'returned'):
        raise BusinessError('invalid_outcome', 'phase must be cut or returned', 422)
    if not isinstance(payload['facts'], list):
        raise BusinessError('invalid_outcome', 'facts must be an array', 422)
    for fact in payload['facts']:
        check_fact_payload(fact)
    if payload['phase'] == 'cut':
        check_action_receipt(payload['cutoff'], 'cut', 'cutoff')
    elif payload['cutoff'] is not None:
        raise BusinessError('invalid_outcome', 'a returned outcome carries no cutoff', 422)
    return payload
