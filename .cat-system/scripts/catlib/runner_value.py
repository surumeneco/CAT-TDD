"""Lossless runner data transport, independent of product/runner semantics.

The existing vector wire value is carried recursively; the compiler remains
responsible for decoding its Domain-specific semantic values.
"""
import math
import re
import struct

from catlib import decimal_integer

VERSION = 'cat-exact-values/v2'


def encode(value):
    if value is None:
        return ['null']
    if type(value) is bool:
        return ['boolean', value]
    if type(value) is int:
        return ['integer', decimal_integer.format_int(value)]
    if type(value) is float and math.isfinite(value):
        return ['binary64', struct.pack('>d', value).hex()]
    if type(value) is str:
        return ['string', [ord(c) for c in value]]
    if type(value) is list:
        return ['array', [encode(v) for v in value]]
    if type(value) is dict and all(type(k) is str for k in value):
        return ['record', [[encode(k)[1], encode(v)] for k,v in sorted(value.items())]]
    raise ValueError('unsupported exact runner value')


def _string(points):
    if type(points) is not list or not all(type(p) is int and 0 <= p <= 0x10ffff for p in points):
        raise ValueError('invalid exact runner code points')
    return ''.join(chr(p) for p in points)


def decode(node):
    if type(node) is not list or not node or type(node[0]) is not str:
        raise ValueError('invalid exact runner value')
    if node == ['null']:
        return None
    if len(node) != 2:
        raise ValueError('invalid exact runner value arity')
    kind, value = node
    if kind == 'boolean' and type(value) is bool:
        return value
    if kind == 'integer' and type(value) is str and re.fullmatch(r'0|-?[1-9][0-9]*', value):
        return decimal_integer.parse(value)
    if kind == 'binary64' and type(value) is str and re.fullmatch(r'[0-9a-f]{16}', value):
        number = struct.unpack('>d', bytes.fromhex(value))[0]
        if math.isfinite(number):
            return number
    if kind == 'string':
        return _string(value)
    if kind == 'array' and type(value) is list:
        return [decode(v) for v in value]
    if kind == 'record' and type(value) is list:
        result = {}
        for pair in value:
            if type(pair) is not list or len(pair) != 2:
                raise ValueError('invalid exact runner record entry')
            key = _string(pair[0])
            if key in result:
                raise ValueError('duplicate exact runner record key')
            result[key] = decode(pair[1])
        return result
    raise ValueError('invalid exact runner value payload')
