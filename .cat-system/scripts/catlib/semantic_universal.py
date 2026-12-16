"""Extensional equality on an explicit CAT context Domain.

Finite factors are exhaustive. On each numeric cell a polynomial of degree
at most d in an axis vanishes identically iff it vanishes at d+1 distinct
points (or at *all* points of a smaller finite cell). Applying this fact one
axis at a time is an identity decision, not a sample of typical contexts.
"""
from fractions import Fraction
from itertools import product
from math import prod
from catlib import semantic_types as types, semantic_subtyping as subtyping
from catlib.semantic_collection_relation import _equality_total

_LIMIT = 4096


def _require(ok):
    if not ok:
        raise ValueError('equal_for_all requires a closed, exact observation profile')


def _points(domain, cuts, degree):
    """One disjoint partition shared by the two observations."""
    n = degree+1
    _require(n<=_LIMIT)
    if domain['type']=='rational':
        prev = None
        for cut in sorted(cuts):
            start = prev if prev is not None else cut-1
            for i in range(1,n+1):
                yield start+Fraction(i,n+1)*(cut-start)
            yield Fraction(cut)
            prev=cut
        for i in range(1,n+1):
            yield Fraction((prev or 0)+i)
    else:
        lo,hi=domain.get('min'),domain.get('max')
        for cut in sorted(cuts):
            if lo is not None and cut<lo or hi is not None and cut>hi:
                continue
            yield from range(max(cut-n,lo) if lo is not None else cut-n,cut+1)
            lo=cut+1
        if lo is None:
            lo=hi-n+1 if hi is not None else 0
        yield from range(lo,min(lo+n,hi+1) if hi is not None else lo+n)


def _grid(domain, key, pair, definitions):
    finite=types.finite_values(domain,_LIMIT)
    if finite is not None:
        _require(finite)
        return finite
    record=domain['type']=='record'
    if record:
        _require(all(f['presence']=='required' for f in domain['fields']))
        axes={f['id']:f['domain'] for f in domain['fields']}
    else:
        axes={None:domain}
    fixed={k:types.finite_values(d,_LIMIT) for k,d in axes.items()}
    varying=[k for k in axes if fixed[k] is None]
    _require(all(axes[k]['type'] in ('integer','rational') for k in varying))
    cuts={k:set() for k in varying}
    zero=(0,)*len(varying)
    whole=object()
    budget=8192

    def axis(k):
        _require(k in axes)
        return tuple(int(k==x) for x in varying)

    def maximum(degrees):
        return tuple(max(row) for row in zip(*degrees)) if degrees else zero

    def degree(node, env):
        nonlocal budget
        budget-=1
        _require(budget>=0)
        if 'literal' in node:
            return zero
        if 'ref' in node:
            return env.get(node['ref'],zero)
        op,args=node['op'],node['args']
        degrees=[degree(x,env) for x in args]
        if all(d==zero for d in degrees):
            return zero
        if op=='call':
            rule=definitions[node['name']]
            _require('param_domains' in rule)
            return degree(rule['body'],dict(zip(('param.'+p for p in rule['params']),degrees,strict=True)))
        if op=='record-get' and degrees[0] is whole:
            return axis(args[1]['literal'])
        _require(whole not in degrees)
        if op in ('add','sub'):
            return maximum(degrees)
        if op=='mul':
            return tuple(sum(row) for row in zip(*degrees))
        if op=='rational' and degrees[1]==zero:
            return degrees[0]
        if op=='if-value' and degrees[1]==zero:
            return maximum(degrees[2:])
        if op in ('lt','le','gt','ge','eq','ne'):
            for x,y in (args,args[::-1]):
                # Only a direct axis and an exact literal cut. In particular,
                # the degree of an expression does not identify its roots.
                if type(y.get('literal')) is not int:
                    continue
                if not record and x=={'ref':key} and key in env:
                    cuts[None].add(y['literal'])
                    return zero
                if (record and x.get('op')=='record-get' and x['args'][0]=={'ref':key}
                        and key in env and x['args'][1].get('literal') in cuts):
                    cuts[x['args'][1]['literal']].add(y['literal'])
                    return zero
        raise ValueError('equal_for_all observation outside exact piecewise polynomial fragment')

    bounds=[degree(t,{key:whole if record else axis(None)}) for t in pair]
    _require(whole not in bounds)
    for k,d in zip(varying,maximum(bounds)):
        points=[]
        for x in _points(axes[k],cuts[k],d):
            points.append(x)
            _require(len(points)<=_LIMIT)
        fixed[k]=points
    _require(0<prod(len(v) for v in fixed.values())<=_LIMIT)
    if record:
        return [dict(zip(axes,row)) for row in product(*fixed.values())]
    return fixed[None]


def plan(expr, fields, definitions):
    from catlib.typed_domain_rule import admitted_domain
    args=expr.get('args',[])
    _require(expr.get('op')=='equal-for-all' and len(args)==5)
    _require(all(set(a)=={'literal'} and type(a['literal']) is str for a in args[:3]))
    context,name,observation=[a['literal'] for a in args[:3]]
    key='local.'+name
    _require(name.isidentifier() and key not in fields)
    domain=admitted_domain(types.parse(context))
    result=admitted_domain(types.parse(observation))
    _require(_equality_total(result))
    grid=_grid(domain,key,args[3:],definitions)
    return {key:{'id':key,'role':'input','domain':domain,'presence':'required'}},result,grid


def proved(expr,target,fields,guard,contains):
    if subtyping.subset({'type':'boolean'},target) is not True:
        return False
    local,result,_=plan(expr,fields,{})
    return all(contains(body,result,{**fields,**local},guard) for body in expr['args'][3:])


def evaluate(expr,env,definitions,evaluate_body):
    local,result,grid=plan(expr,env,definitions)
    key=next(iter(local))
    for context in grid:
        scoped={**env,key:context}
        a,b=(evaluate_body(body,scoped) for body in expr['args'][3:])
        _require(types.contains(result,a) and types.contains(result,b))
        if not types.same_in_domain(result,a,b):
            return False
    return True
