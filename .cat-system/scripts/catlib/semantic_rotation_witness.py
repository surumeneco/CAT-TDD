"""Exact zero-offset existence lemma for finite sequence result relations.

Only algebra on already typed, total expressions is shared. Callers must
independently prove witness containment, predicate totality on the whole
carrier, target inclusion and that the quantified source is nonempty.
The original predicate (not this sufficient witness) is the allowed set.
"""
from catlib import semantic_types as types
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


def rotation_pattern(predicate, key, witness):
    """Return the source, result member and compared element projection paths.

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
    def projection(a,b):
        if same(a,left) and same(b,right):
            return ()
        if a.get('op') != 'record-get' or b.get('op') != 'record-get':
            return None
        if len(a.get('args', [])) != 2 or len(b.get('args', [])) != 2:
            return None
        name=a['args'][1]
        if set(name)!={'literal'} or type(name['literal']) is not str or not same(name,b['args'][1]):
            return None
        parent=projection(a['args'][0],b['args'][0])
        return None if parent is None else (*parent,name['literal'])
    paths=[]
    for term in terms[1:]:
        if term.get('op') != 'eq' or len(term.get('args', [])) != 2:
            return None
        path=projection(*term['args'])
        if path is None:return None
        paths.append(path)
    return source, member, tuple(paths)


def zero_offset_source(predicate, key, witness):
    pattern=rotation_pattern(predicate,key,witness)
    return None if pattern is None else pattern[0]


def _exact_value_shape(domain):
    # The equality proof uses exact typed structural equality. Do not
    # derive identity from numeric coercion, special carrier equality,
    # optional fields or unresolved/union member representations.
    kind=domain.get('type')
    if kind in ('integer','boolean','string'):return True
    if kind=='enum':return all(type(v) in (int,bool,str) for v in domain['values'])
    if kind=='sequence':return _exact_value_shape(domain['element'])
    if kind=='record':return (domain.get('resolved') is True and all(
        f['presence']=='required' and _exact_value_shape(f['domain']) for f in domain['fields']))
    return False


def _complete_projection(domain, paths):
    if () in paths:return _exact_value_shape(domain)
    if domain.get('type')!='record' or domain.get('resolved') is not True:return False
    return all(f['presence']=='required' and _complete_projection(f['domain'],
                tuple(p[1:] for p in paths if p and p[0]==f['id'])) for f in domain['fields'])


def concrete_values(carrier, pattern, sequence, limit):
    """Exact finite alternatives for a concrete rotation relation, or None.

    The caller proves the relation on the whole input Domain. For the
    selected concrete source, length and a single shared cyclic offset
    determine every result element iff equality covers its entire shape.
    Every other carrier member must have a fully enumerable finite Domain.
    The witness is not used to fix any unconstrained member. The capacity
    limit applies only to this concrete vector expansion, not Source.
    """
    import itertools
    _,member,paths=pattern
    if carrier.get('type')!='record' or not carrier.get('resolved') or type(sequence) is not list or not sequence:
        return None
    fields={f['id']:f for f in carrier['fields']}
    selected=fields.get(member,{})
    domain=selected.get('domain',{})
    if selected.get('presence')!='required' or domain.get('type')!='sequence' or not _complete_projection(domain['element'],paths):
        return None
    names=[];dimensions=[];count=len(sequence)
    if count>limit:return None
    for name,f in fields.items():
        if name==member:continue
        if f['presence']!='required' or not _exact_value_shape(f['domain']):return None
        values=types.finite_values(f['domain'],limit//count)
        if not values:return None
        count*=len(values);names.append(name);dimensions.append(values)
    result=[];seen=set()
    for offset in range(len(sequence)):
        rotated=sequence[offset:]+sequence[:offset]
        for values in itertools.product(*dimensions):
            candidate={**dict(zip(names,values)),member:rotated}
            if not types.contains(carrier,candidate):return None
            signature=types._signature(candidate)
            if signature not in seen:
                seen.add(signature);result.append(candidate)
    return result
