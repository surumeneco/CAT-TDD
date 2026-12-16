"""Explicit JSON/instant carriers and codecs; no application admission policy.

Candidate runtime extension. JSON membership, equality and codecs are iterative;
the finite-tree domain has no chosen recursion-depth or binary64 restriction.
Instant values are exact rationals; external wire binding stays explicit.
"""
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
import math
import re


class BindingError(ValueError):
    pass


def json_contains(value, object_root=False):
    if object_root and type(value) is not dict:
        return False
    active = set()
    stack = [(False, value)]
    while stack:
        leaving, current = stack.pop()
        kind = type(current)
        if leaving:
            active.remove(id(current))
        elif current is None or kind in (str, bool, int):
            continue
        elif kind is float:
            if not math.isfinite(current):
                return False
        elif kind is Decimal:
            if not current.is_finite():
                return False
        elif kind in (dict, list):
            if id(current) in active:
                return False
            if kind is dict and any(type(key) is not str for key in current):
                return False
            active.add(id(current))
            stack.append((True, current))
            stack.extend((False, item) for item in (current.values() if kind is dict else current))
        else:
            return False
    return True


# JSON kind is distinct from Python equality (bool is not number) and from
# missing/undefined, which are not JSON values. Predicate inputs are complete
# in-domain trees; no partial read or fallback value is introduced.
JSON_SHAPE_OPERATORS = frozenset(('json-kind-is', 'json-has-member', 'json-member-kind-is', 'json-member-equals', 'json-keys-equal'))
JSON_KINDS = ('null', 'boolean', 'number', 'string', 'array', 'object')


def _json_kind(value):
    if value is None: return 'null'
    return {bool:'boolean', int:'number', float:'number', Decimal:'number',
            str:'string', list:'array', dict:'object'}[type(value)]


def literal_key_set(value):
    return (type(value) is list and all(type(k) is str for k in value)
            and len(set(value)) == len(value))


def json_shape_predicate(op, values):
    if op == 'json-keys-equal':
        if len(values) != 2 or not json_contains(values[0]) or not literal_key_set(values[1]):
            raise BindingError('JSON key-set equality requires a JSON value and distinct literal string keys')
        return type(values[0]) is dict and set(values[0]) == set(values[1])
    arity = 3 if op in ('json-member-kind-is','json-member-equals') else 2
    if (op not in JSON_SHAPE_OPERATORS or len(values) != arity
            or not json_contains(values[0]) or type(values[1]) is not str
            or (op in ('json-kind-is','json-member-kind-is') and values[-1] not in JSON_KINDS)
            or (op == 'json-member-equals' and type(values[-1]) not in (type(None),bool,int,str))):
        raise BindingError('invalid JSON shape predicate')
    value = values[0]
    if op == 'json-kind-is':
        return _json_kind(value) == values[1]
    present = type(value) is dict and values[1] in value
    if op == 'json-has-member':
        return present
    if op == 'json-member-equals':
        return present and json_equal(value[values[1]],values[2])
    return present and _json_kind(value[values[1]]) == values[2]


def _number(value):
    # A float is already a decoded value. This does not recover its input token.
    return Decimal(str(value)) if type(value) is float else Decimal(value)


def json_equal(left, right):
    if not json_contains(left) or not json_contains(right):
        raise BindingError('JSON comparison requires finite JSON trees')
    stack = [(left, right)]
    while stack:
        a, b = stack.pop()
        ta, tb = type(a), type(b)
        if ta in (int, float, Decimal) and tb in (int, float, Decimal):
            if _number(a) != _number(b):
                return False
        elif ta is not tb:
            return False
        elif ta is dict:
            if a.keys() != b.keys():
                return False
            stack.extend((a[key], b[key]) for key in a)
        elif ta is list:
            if len(a) != len(b):
                return False
            stack.extend(zip(a, b))
        elif a != b:
            return False
    return True


def json_loads_exact(text, *, unique_syntax=False):
    """JSON text decoder with exact numeric tokens and an iterative grammar.

    Duplicate object keys follow the last-member behavior of JSONB. This is a
    codec fact, not a new application permission for duplicate/unknown keys.
    """
    if type(text) is not str:
        raise BindingError('JSON text must be a string')

    def reject_constant(value):
        raise BindingError('non-finite JSON constant: ' + value)

    decoder = json.JSONDecoder(parse_int=Decimal, parse_float=Decimal,
                               parse_constant=reject_constant)
    stack = []
    result = None
    root_set = False
    root_syntax = None
    index = 0

    def whitespace(position):
        while position < len(text) and text[position] in ' \t\r\n':
            position += 1
        return position

    def attach(value, syntax=None):
        nonlocal result, root_set, root_syntax
        if not stack:
            if root_set:
                raise BindingError('multiple JSON roots')
            result, root_set, root_syntax = value, True, syntax
        else:
            frame = stack[-1]
            if frame['kind'] == 'array':
                frame['value'].append(value)
                if unique_syntax:frame['syntax']['children'].append(syntax)
            else:
                if unique_syntax:
                    if frame['key'] in frame['value']:raise BindingError('duplicate JSON object key')
                    frame['syntax']['children'].append({'kind':'field','path':[frame['key']],
                                                        'separator':"':'",'value':syntax})
                frame['value'][frame['key']] = value
            frame['state'] = 'comma'

    try:
        while True:
            index = whitespace(index)
            if not stack and root_set:
                if index != len(text):
                    raise BindingError('trailing JSON content')
                return (result,root_syntax) if unique_syntax else result
            if index >= len(text):
                raise BindingError('incomplete JSON text')
            char = text[index]
            if stack:
                frame = stack[-1]
                state = frame['state']
                if state == 'comma':
                    close = ']' if frame['kind'] == 'array' else '}'
                    if char == close:
                        stack.pop(); index += 1; continue
                    if char != ',':
                        raise BindingError('expected JSON comma or closing delimiter')
                    frame['state'] = 'value' if frame['kind'] == 'array' else 'key'
                    index += 1; continue
                if state in ('first-key', 'key'):
                    if state == 'first-key' and char == '}':
                        stack.pop(); index += 1; continue
                    if char != '"':
                        raise BindingError('JSON object key must be a string')
                    key, index = decoder.raw_decode(text, index)
                    frame['key'], frame['state'] = key, 'colon'
                    continue
                if state == 'colon':
                    if char != ':':
                        raise BindingError('expected JSON colon')
                    frame['state'] = 'value'; index += 1; continue
                if state == 'first-value' and char == ']':
                    stack.pop(); index += 1; continue
            if char in '[{':
                value = [] if char == '[' else {}
                syntax={'kind':'array' if char=='[' else 'object','children':[]} if unique_syntax else None
                attach(value,syntax)
                stack.append({'kind': 'array' if char == '[' else 'object', 'value': value,
                              'state': 'first-value' if char == '[' else 'first-key','syntax':syntax})
                index += 1
            else:
                start=index
                value, index = decoder.raw_decode(text, index)
                if not json_contains(value) or type(value) in (list, dict):
                    raise BindingError('invalid JSON scalar')
                attach(value,{'kind':'scalar','text':text[start:index]} if unique_syntax else None)
    except (json.JSONDecodeError, InvalidOperation, OverflowError) as exc:
        raise BindingError('invalid JSON text: ' + str(exc)) from exc


def json_dumps_exact(value):
    if not json_contains(value):
        raise BindingError('JSON encoding requires a finite JSON tree')
    output = []
    stack = [('value', value)]
    while stack:
        kind, item = stack.pop()
        if kind == 'raw':
            output.append(item)
        elif item is None:
            output.append('null')
        elif type(item) is bool:
            output.append('true' if item else 'false')
        elif type(item) is str:
            output.append(json.dumps(item, ensure_ascii=True))
        elif type(item) in (int, Decimal):
            output.append(str(Decimal(item)))
        elif type(item) is float:
            output.append(json.dumps(item, allow_nan=False))
        elif type(item) is list:
            output.append('['); stack.append(('raw', ']'))
            for i in range(len(item)-1, -1, -1):
                stack.append(('value', item[i]))
                if i:
                    stack.append(('raw', ','))
        else:
            output.append('{'); stack.append(('raw', '}'))
            keys = sorted(item)
            for i in range(len(keys)-1, -1, -1):
                key = keys[i]
                stack.append(('value', item[key]))
                stack.append(('raw', ':'))
                stack.append(('raw', json.dumps(key, ensure_ascii=True)))
                if i:
                    stack.append(('raw', ','))
    return ''.join(output)


@dataclass(frozen=True, order=True)
class InstantValue:
    seconds: Fraction

    def __post_init__(self):
        if type(self.seconds) is not Fraction:
            raise BindingError('instant carrier requires an exact Fraction')


_OFFSET = re.compile(r'([0-9]{4})-([0-9]{2})-([0-9]{2})T([0-9]{2}):([0-9]{2}):([0-9]{2})(?:\.([0-9]+))?(Z|[+-][0-9]{2}:[0-9]{2})\Z')
_EPOCH_ORDINAL = date(1970, 1, 1).toordinal()


def decode_offset_datetime(text):
    """Explicit example binding: years 0001..9999, known offset, no leap second.

    The abstract InstantValue domain is not restricted to this codec's syntax or
    year range. The RFC 3339 -00:00 convention is outside this known-offset
    binding; it is not a claim that the abstract instant is invalid. Callers
    must choose an owner binding; raw strings are not values
    of the instant domain and this does not change any product API acceptance.
    """
    match = _OFFSET.fullmatch(text) if type(text) is str else None
    if match is None:
        raise BindingError('explicit offset datetime binding required')
    year, month, day, hour, minute, second = map(int, match.groups()[:6])
    fraction, zone = match.groups()[6:]
    if zone == '-00:00':
        raise BindingError('unknown local offset is not a known UTC offset')
    if hour > 23 or minute > 59 or second > 59:
        raise BindingError('unsupported datetime clock value')
    try:
        ordinal = date(year, month, day).toordinal()
    except ValueError as exc:
        raise BindingError('unsupported datetime calendar value') from exc
    offset = 0
    if zone != 'Z':
        zh, zm = map(int, zone[1:].split(':'))
        if zh > 23 or zm > 59:
            raise BindingError('invalid UTC offset')
        offset = (zh*3600 + zm*60) * (1 if zone[0] == '+' else -1)
    whole = (ordinal-_EPOCH_ORDINAL)*86400 + hour*3600 + minute*60 + second-offset
    return InstantValue(Fraction(whole) + (Fraction(Decimal('0.'+fraction)) if fraction else 0))


def decode_aware_datetime(value):
    if type(value) is not datetime or value.utcoffset() is None:
        raise BindingError('aware datetime binding required')
    offset = value.utcoffset()
    seconds = ((value.toordinal()-_EPOCH_ORDINAL)*86400 + value.hour*3600 + value.minute*60 + value.second
               - offset.days*86400 - offset.seconds)
    return InstantValue(Fraction(seconds) + Fraction(value.microsecond-offset.microseconds, 1000000))


def encode_instant_transport(value):
    if type(value) is not InstantValue:
        raise BindingError('instant carrier required')
    return {'$cat_instant': {'n': str(Decimal(value.seconds.numerator)), 'd': str(Decimal(value.seconds.denominator))}}


def decode_instant_transport(value):
    if type(value) is not dict or set(value) != {'$cat_instant'}:
        raise BindingError('invalid typed instant transport')
    pair = value['$cat_instant']
    if (type(pair) is not dict or set(pair) != {'n', 'd'} or type(pair['n']) is not str or type(pair['d']) is not str
            or not re.fullmatch(r'0|-?[1-9][0-9]*', pair['n']) or not re.fullmatch(r'[1-9][0-9]*', pair['d'])):
        raise BindingError('invalid exact instant fraction')
    return InstantValue(Fraction(int(Decimal(pair['n'])), int(Decimal(pair['d']))))


# Exact tagged JSON tree for CAT vector/driver interchange, not a product API
# representation. Every node is tagged, so user keys and scalar strings cannot
# collide with transport markers. Numeric tokens are never parsed as binary64.
_JSON_NUMBER = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?\Z')


def encode_json_transport(value):
    if not json_contains(value):
        raise BindingError('JSON transport requires a finite JSON tree')
    def encode(v):
        kind=type(v)
        if v is None:return ['null']
        if kind is bool:return ['boolean',v]
        if kind is str:return ['string',v]
        if kind in (int,float,Decimal):return ['number',str(_number(v))]
        if kind is list:return ['array',[encode(item) for item in v]]
        return ['object',[[key,encode(v[key])] for key in sorted(v)]]
    return {'$cat_json':encode(value)}


def decode_json_transport(value):
    if type(value) is not dict or set(value)!={'$cat_json'}:
        raise BindingError('explicit tagged JSON transport required')
    def decode(node):
        if type(node) is not list or not node or type(node[0]) is not str:
            raise BindingError('invalid JSON transport node')
        tag=node[0]
        if tag=='null' and len(node)==1:return None
        if len(node)!=2:raise BindingError('invalid JSON transport node arity')
        item=node[1]
        if tag=='boolean' and type(item) is bool:return item
        if tag=='string' and type(item) is str:return item
        if tag=='number' and type(item) is str and _JSON_NUMBER.fullmatch(item):
            try:return Decimal(item)
            except InvalidOperation as exc:raise BindingError('invalid JSON number') from exc
        if tag=='array' and type(item) is list:return [decode(x) for x in item]
        if tag=='object' and type(item) is list:
            result={}
            for entry in item:
                if type(entry) is not list or len(entry)!=2 or type(entry[0]) is not str or entry[0] in result:
                    raise BindingError('invalid or duplicate JSON object member')
                result[entry[0]]=decode(entry[1])
            return result
        raise BindingError('invalid JSON transport node kind/value')
    result=decode(value['$cat_json'])
    if not json_contains(result):raise BindingError('invalid decoded JSON value')
    return result
