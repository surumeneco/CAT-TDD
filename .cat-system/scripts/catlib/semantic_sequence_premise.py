"""Necessary length bounds of a *total* typed Guard on one pure sequence.

No concrete witnesses or external values are consumed. This is a sufficient
proof only. Each disjunct must entail the bound. An existential index is a
fresh symbol, never a choice shared by two existential occurrences.
"""
from itertools import count
from catlib import semantic_types as types

_INDEX = {'any-indices', 'all-indices', 'filter-map-indices', 'min-indices', 'max-indices'}
_ATOMIC = {'literal', 'ref', 'symbol', 'index'}
_DUAL = {'gt':'le', 'lt':'ge', 'ge':'lt', 'le':'gt', 'eq':'ne', 'ne':'eq'}
_REVERSE = {'gt':'lt', 'lt':'gt', 'ge':'le', 'le':'ge', 'eq':'eq', 'ne':'ne'}
_ZERO = ('literal', ('int',0))


class _Limit(Exception):
    pass


def _replace(term, old, new, depth=0):
    """Close a local name or open the outermost binder, capture-free."""
    if term[0] in _ATOMIC:
        if term == (old or ('index',depth)):
            return new or ('index',depth)
        return term
    return (term[0], *(_replace(x, old, new, depth + int(term[0] in _INDEX and i>0))
                       for i,x in enumerate(term[1:])))


def _terms(definitions, serial):
    # Count substituted argument sizes as well as body nodes. A diamond
    # of pure aliases must not generate an unbounded expanded proof.
    budget = 262144

    def visit(node, env):
        nonlocal budget
        budget -= 1
        if budget < 0:
            raise _Limit
        if 'literal' in node:
            return ('literal', types._signature(node['literal']))
        if 'ref' in node:
            ref = node['ref']
            if ref in env:
                val = env[ref]
                budget -= size(val)
                return val
            if ref.startswith(('local.', 'param.')):
                raise _Limit
            return ('ref',ref)
        op, args = node['op'], node['args']
        if op == 'call':
            rule = definitions[node['name']]
            if 'param_domains' not in rule:
                raise _Limit
            actual = {'param.'+key:visit(arg,env) for key,arg in zip(rule['params'],args,strict=True)}
            return visit(rule['body'],actual)
        if op in _INDEX:
            source = visit(args[0],env)
            name = 'local.'+args[1]['literal']
            symbol = ('symbol',next(serial))
            scope = {**env, name:symbol}
            return (op,source,*(_replace(visit(a,scope),symbol,None) for a in args[2:]))
        if op in ('fold-sequence','sum-indices','set-add','equal-for-all'):
            raise _Limit
        return (op,*(visit(a,env) for a in args))

    def size(term):
        return 1 if term[0] in _ATOMIC else 1+sum(size(t) for t in term[1:])

    return visit


def _bound(target, atoms, witnesses):
    positive = {source for source,_ in witnesses}
    equal = []
    labels = {}
    for term in atoms:
        op = term[0]
        if op not in _DUAL:
            continue
        _,a,b = term
        if a[0]=='literal':
            a,b,op = b,a,_REVERSE[op]
        # Distinct literal string tags of one evaluated projection are
        # mutually exclusive. No inference from unchecked record shape.
        if op=='eq' and b[0]=='literal' and b[1][0]=='str' and a[0]=='record-get':
            if labels.setdefault(a,b)!=b:
                return True
        if a[0]!='length':
            continue
        if op=='eq' and b[0]=='length':
            equal.append((a[1],b[1]))
        elif b[0]=='literal' and b[1][0]=='int':
            n = b[1][1]
            if ((op=='gt' and n>=0) or (op in ('eq','ge') and n>0) or (op=='ne' and n==0)):
                positive.add(a[1])
    while True:
        old = len(positive)
        for a,b in equal:
            if a in positive or b in positive:
                positive.update((a,b))
        if old == len(positive):
            break

    def holds(predicate):
        if predicate[0]=='and':
            return all(holds(x) for x in predicate[1:])
        return predicate in atoms or predicate==('literal',('bool',True))

    def nonempty(seq):
        if seq in positive:
            return True
        if seq[0]=='filter-map-indices':
            return any(source==seq[1] and holds(_replace(seq[2],None,w)) for source,w in witnesses)
        if seq[0]=='sequence-concat':
            if any(nonempty(s) for s in seq[1:]):
                return True
            # A ++ [b in B where len(A)==0] contains a value whenever
            # B does, irrespective of which of the two cases is active.
            if len(seq)==3 and seq[2][0]=='filter-map-indices':
                first,second = seq[1:]
                return second[2]==('eq',('length',first),_ZERO) and nonempty(second[1])
        return False
    return nonempty(target)


def nonempty_on_true(guard, sequence, definitions):
    serial = count()
    convert = _terms(definitions,serial)
    paths = 512

    def mentions_length(t):
        if t[0]=='length':
            return True
        return t[0] not in _ATOMIC and any(mentions_length(x) for x in t[1:])

    def prove(pending, atoms, witnesses, choices):
        nonlocal paths
        paths -= 1
        if paths<0:
            raise _Limit
        while pending:
            term,truth = pending.pop()
            op = term[0]
            if op=='not':
                pending.append((term[1],not truth))
            elif (op=='and' and truth) or (op=='or' and not truth):
                pending.extend((t,truth) for t in term[1:])
            elif op=='or' and truth:
                choices.append(term[1:])
            elif op=='any-indices' and truth:
                symbol = ('symbol',next(serial))
                witnesses.append((term[1],symbol))
                pending.append((_replace(term[2],None,symbol),True))
            elif truth:
                atoms.add(term)
            elif op in _DUAL:
                atoms.add((_DUAL[op],*term[1:]))
        if _bound(target,atoms,witnesses):
            return True
        if not choices:
            return False
        # Consider length-bearing splits first. A false conjunction
        # supplies no positive operand. Unanalysed alternatives stay open.
        split = next((i for i in reversed(range(len(choices)))
                      if any(mentions_length(t) for t in choices[i])), -1)
        options = choices.pop(split)
        return all(prove([(t,True)],atoms.copy(),witnesses.copy(),choices.copy()) for t in options)

    try:
        target = convert(sequence,{})
        return prove([(convert(guard,{}),True)],set(),[],[])
    except (_Limit, RecursionError, ValueError, KeyError, TypeError, IndexError):
        return False
