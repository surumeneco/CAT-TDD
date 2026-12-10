"""Exact zero-offset existence lemma for finite sequence result relations.

Only algebra on already typed, total expressions is shared. Callers must
independently prove witness containment, predicate totality on the whole
carrier, target inclusion and that the quantified source is nonempty.
The original predicate (not this sufficient witness) is the allowed set.
"""
from catlib.semantic_types import same


def op(name, *args):
    return {'op': name, 'args': list(args)}


def nonempty(source, index_zero_valid):
    """A total concatenation is nonempty if one constituent is nonempty.

    A total half-open slice [x,x+1) contains exactly one element. The
    caller has established strict slice bounds before this lemma is used.
    """
    args = source.get('args', [])
    if source.get('op') == 'sequence-concat' and len(args) >= 2:
        if any(nonempty(a, index_zero_valid) for a in args):
            return True
    if source.get('op') == 'sequence-slice' and len(args) == 3:
        start, end = args[1:]
        if same(end, op('add', start, {'literal': 1})):
            return True
    return index_zero_valid(source)


def zero_offset_source(predicate, key, witness):
    """Return the sequence for which offset zero establishes this relation.

    Recognize an explicit length match and existential rotation over a
    finite sequence. The universal body must contain a valid result index
    check and one or more equalities of the same element/projection on both
    sides. No arbitrary extra predicate is discarded. This lemma does not
    require or assert that *only* rotations are permitted by another source.
    """
    if witness.get('op') != 'record-value':
        return None
    parts = witness.get('args', [])
    if len(parts) % 2 or any(set(k) != {'literal'} or type(k['literal']) is not str for k in parts[::2]):
        return None
    values = {k['literal']: v for k, v in zip(parts[::2], parts[1::2])}
    if len(values) * 2 != len(parts):
        return None
    outer = predicate.get('args', [])
    if predicate.get('op') != 'and' or len(outer) != 2:
        return None
    match, exists = outer
    if match.get('op') != 'eq' or len(match.get('args', [])) != 2:
        return None
    length_r, length_s = match['args']
    if length_r.get('op') != 'length' or len(length_r.get('args', [])) != 1:
        return None
    result = length_r['args'][0]
    args = result.get('args', [])
    if result.get('op') != 'record-get' or len(args) != 2 or not same(args[0], {'ref': key}):
        return None
    member = args[1].get('literal')
    if type(member) is not str or member not in values:
        return None
    source = values[member]
    if not same(length_s, op('length', source)):
        return None
    if exists.get('op') != 'any-indices' or len(exists.get('args', [])) != 3:
        return None
    owner, offset, body = exists['args']
    if not same(owner, source) or set(offset) != {'literal'} or type(offset['literal']) is not str:
        return None
    # The existing index scope checker has ruled out collisions and capture.
    k = {'ref': 'local.' + offset['literal']}
    if body.get('op') == 'and' and len(body.get('args', [])) == 2 and same(body['args'][0], match):
        body = body['args'][1]
    if body.get('op') != 'all-indices' or len(body.get('args', [])) != 3:
        return None
    owner, index, conditions = body['args']
    if not same(owner, source) or set(index) != {'literal'} or type(index['literal']) is not str:
        return None
    i = {'ref': 'local.' + index['literal']}
    if same(i,k) or same(i,{'ref':key}) or same(k,{'ref':key}):
        return None
    terms = conditions.get('args', [])
    if conditions.get('op') != 'and' or len(terms) < 2 or not same(terms[0], op('lt',i,length_r)):
        return None
    left = op('sequence-at',result,i)
    right = op('sequence-at',source,op('mod',op('add',k,i),length_s))
    def same_projection(a,b):
        if same(a,left) and same(b,right):
            return True
        if a.get('op') != 'record-get' or b.get('op') != 'record-get':
            return False
        if len(a.get('args', [])) != 2 or len(b.get('args', [])) != 2:
            return False
        return (same(a['args'][1],b['args'][1]) and
                same_projection(a['args'][0],b['args'][0]))
    for term in terms[1:]:
        if term.get('op') != 'eq' or len(term.get('args', [])) != 2 or not same_projection(*term['args']):
            return None
    return source
