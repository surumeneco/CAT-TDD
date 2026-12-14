"""Exact truth partition for unrestricted strings tested against constants.

The witness for the remaining class is chosen outside all mentioned literals.
Because every allowed predicate observes the value only via equality or
inequality with those literals, all remaining strings have the same truth
profile. This is not a finite enumeration of the string Domain and does not
prove the effect of arbitrary string transformations or external operations.
"""
from __future__ import annotations

MAX_PARTITION_VALUES=65536


def _reads(node, field):
    if not isinstance(node, dict):
        return False
    return node.get('ref') == field or any(
        _reads(child, field) for child in node.get('args', []))


def _constants(node, field, allow_presence=False):
    if not isinstance(node, dict):
        return None
    if node.get('op') == 'call':
        # Named functions may inspect a field through a hidden body.
        return None
    if not _reads(node, field):
        return []
    op, args = node.get('op'), node.get('args')
    if allow_presence and op in ('is-present','is-missing','is-undefined') and args==[{'ref':field}]:
        return []
    if op in ('eq', 'ne') and isinstance(args, list) and len(args) == 2:
        for left, right in ((args[0], args[1]), (args[1], args[0])):
            if (isinstance(left, dict) and set(left) == {'ref'}
                    and left['ref'] == field and isinstance(right, dict)
                    and set(right) == {'literal'}
                    and type(right['literal']) is str):
                return [right['literal']]
        return None
    if op in ('and', 'or', 'not') and isinstance(args, list):
        if (op == 'not' and len(args) != 1) or (op != 'not' and len(args) < 2):
            return None
        found = []
        for arg in args:
            nested = _constants(arg, field, allow_presence)
            if nested is None:
                return None
            found.extend(nested)
        return found
    return None


def string_partition_values(domain, field, predicates, allow_unused=False, allow_presence=False):
    """Give concrete representatives of exact eq/ne truth classes, or None.

    Only the unrestricted string Domain is eligible. Aliases, formatted
    strings, functions, cross-field comparisons, non-equality predicates and
    transforms remain outside this small proof fragment.
    """
    if not isinstance(domain, dict) or domain != {'type': 'string'}:
        return None
    found = []
    for predicate in predicates:
        literals = _constants(predicate, field, allow_presence)
        if literals is None:
            return None
        found.extend(literals)
    if not found and not allow_unused:
        return None
    constants = set(found)
    if len(constants) >= MAX_PARTITION_VALUES:
        return None
    other = ''
    while other in constants:
        other += '\x00'
    return [*sorted(constants), other]


def single_radix_partition_values(domain, field, predicates):
    """Exact two cells for one declared radix grammar, no other value use."""
    from catlib import semantic_radix as radix
    if domain!={'type':'string'}:return None
    profiles=[]
    def inspect(node):
        if node.get('op')=='call':return False
        if not _reads(node,field):return True
        op,args=node.get('op'),node.get('args',[])
        if op in ('and','or','not'):return all(inspect(a) for a in args)
        if op=='radix-match' and args and args[0]=={'ref':field}:
            p=radix.profile(op,args)
            if p is not None:profiles.append(p);return True
        return False
    if not all(inspect(c) for c in predicates) or not profiles or any(p!=profiles[0] for p in profiles):return None
    # Width is positive, so the empty string is outside the grammar.
    return ['',radix.encode(profiles[0],0)]


def reference_palette(names,predicates,extra_literals=(),require_pair=True):
    """Complete equality classes of up to five unrestricted string variables.

    All mentioned constants are fixed. N fresh distinct strings suffice for
    every equality pattern of N variables; no transform or hidden call allowed.
    This may also cover before/after variables and explicit copy/literal writes.
    """
    group=set(names)
    if not 1<=len(group)<=5:return None
    constants=set(extra_literals);paired=False
    def has_call(node):return node.get('op')=='call' or any(has_call(a) for a in node.get('args',[]))
    def inspect(node):
        nonlocal paired
        if not any(_reads(node,k) for k in group):return True
        args=node.get('args',[])
        if node.get('op') in ('and','or','not'):return all(inspect(a) for a in args)
        if node.get('op') not in ('eq','ne') or len(args)!=2:return False
        a,b=args
        if set(a)==set(b)=={'ref'} and {a['ref'],b['ref']}<=group:
            paired |= a['ref']!=b['ref'];return True
        for ref,lit in ((a,b),(b,a)):
            if set(ref)=={'ref'} and ref['ref'] in group and set(lit)=={'literal'} and type(lit['literal']) is str:
                constants.add(lit['literal']);return True
        return False
    if any(has_call(p) or not inspect(p) for p in predicates) or require_pair and not paired:return None
    fresh=[];value=''
    while len(fresh)<len(group):
        if value not in constants:fresh.append(value)
        value+='\x00'
    return [*sorted(constants),*fresh]


def nullable_null_partition(domain, field, predicates):
    """Exact null/non-null classes for a required nullable value.

    A concrete, legal non-null representative is required; no content-sensitive
    predicate or opaque call may observe the collapsed value class.
    """
    if domain.get('type')!='nullable':return None
    def check(node):
        if node.get('op')=='call':return False
        if not _reads(node,field):
            return all(check(a) for a in node.get('args',[]))
        args=node.get('args',[])
        if node.get('op') in ('eq','ne') and len(args)==2:
            return args in ([{'ref':field},{'literal':None}],[{'literal':None},{'ref':field}])
        if node.get('op') in ('and','or','not'):return all(check(a) for a in args)
        return False
    if not any(_reads(p,field) for p in predicates) or not all(check(p) for p in predicates):return None
    from catlib import semantic_types as typed
    from catlib.semantic_structural_copy import _example
    try:
        witness=_example(domain['of'],empty=True)
        if witness is None or not typed.contains(domain['of'],witness):return None
    except (ValueError,TypeError,KeyError,IndexError,RecursionError):return None
    return [None,witness]


def nullable_reference_cells(domains, predicates, presence):
    """Exact equality truth cells for connected required scalar references.

    A component containing nullable<T> has a fixed null class and at most N
    fresh nonnull classes (N = number of references), in addition to all
    literal constants. T must be an identical unrestricted string or integer
    interval for every member. No ordering, arithmetic, calls, optional
    Presence, or type coercion is admitted. Independent components are
    partitioned separately; the usual combination budget still applies.
    """
    def base(domain):
        d=domain.get('of',{}) if domain.get('type')=='nullable' else domain
        if d=={'type':'string'}:return d
        if d.get('type')=='integer' and set(d)<={'type','min','max'}:return d
        return None
    candidates={n:base(d) for n,d in domains.items() if presence.get(n,'required')=='required' and base(d) is not None}
    graph={n:set() for n in candidates}; constants={n:set() for n in candidates}; invalid=set()
    def visit(node):
        op=node.get('op'); args=node.get('args',[])
        if op=='call':return False
        if op in ('and','or','not'):return all(visit(a) for a in args)
        refs={n for n in candidates if _reads(node,n)}
        if not refs:return True
        if op not in ('eq','ne') or len(args)!=2:
            invalid.update(refs);return True
        a,b=args
        if set(a)==set(b)=={'ref'} and a['ref'] in candidates and b['ref'] in candidates and candidates[a['ref']]==candidates[b['ref']]:
            x,y=a['ref'],b['ref'];graph[x].add(y);graph[y].add(x);return True
        for ref,lit in ((a,b),(b,a)):
            if set(ref)=={'ref'} and ref['ref'] in candidates and set(lit)=={'literal'}:
                n=ref['ref'];value=lit['literal'];kind=candidates[n]['type']
                if value is None:return True
                if type(value) is (str if kind=='string' else int):
                    constants[n].add(value);return True
        invalid.update(refs);return True
    if not all(visit(p) for p in predicates):return {}
    remaining=set(candidates);result={}
    while remaining:
        todo=[min(remaining)];group=set()
        while todo:
            n=todo.pop()
            if n in group:continue
            group.add(n);todo.extend(graph[n]-group)
        remaining-=group
        if len(group)>5 or group&invalid or not any(domains[n].get('type')=='nullable' for n in group):continue
        # Preserve the existing null-only string profile for singleton fields.
        if len(group)==1 and not constants[next(iter(group))]:continue
        d=candidates[min(group)];fixed=set().union(*(constants[n] for n in group))
        if d['type']=='string':
            fresh=[];v=''
            while len(fresh)<len(group):
                if v not in fixed:fresh.append(v)
                v+='\x00'
        else:
            lo,hi=d.get('min'),d.get('max')
            fixed={v for v in fixed if (lo is None or v>=lo) and (hi is None or v<=hi)}
            v=lo if lo is not None else hi if hi is not None else 0
            step=-1 if lo is None and hi is not None else 1
            fresh=[]
            while len(fresh)<len(group) and (lo is None or v>=lo) and (hi is None or v<=hi):
                if v not in fixed:fresh.append(v)
                v+=step
        palette=sorted(fixed)+fresh
        if not palette or len(palette)>MAX_PARTITION_VALUES:continue
        for n in group:result[n]=([None]+palette if domains[n].get('type')=='nullable' else palette[:])
    return result
