"""Sufficient strict half-open slice bounds, independent of sequence contents.

Callers separately establish the source and both bound expressions are total
and correctly typed. This pure implication kernel does not infer from a sample.
"""
from catlib import semantic_types as typed


def _offset(term):
    """Normalize only exact integer translations of an opaque term."""
    if set(term)=={'literal'} and type(term['literal']) is int:
        return None,term['literal']
    op,args=term.get('op'),term.get('args',[])
    if op=='add' and len(args)>=2:
        parts=[_offset(a) for a in args]
        bases=[base for base,_ in parts if base is not None]
        if len(bases)<=1:return (bases[0] if bases else None),sum(k for _,k in parts)
    if op=='sub' and len(args)==2:
        a,k=_offset(args[0]);b,m=_offset(args[1])
        if b is None:return a,k-m
    return term,0


def slice_in_range(source,start,end,guard,minimum):
    zero={'literal':0}
    length={'op':'length','args':[source]}
    def same(a,b):return typed.same(a,b)
    def implies(a,b,premise):
        left,lo=_offset(a);right,hi=_offset(b)
        if same(left,right):return lo<=hi
        if left is None:
            low=minimum(right)
            if type(low) is int and lo<=low+hi:return True
        op,args=premise.get('op'),premise.get('args',[])
        if op=='and':return any(implies(a,b,t) for t in args)
        if op=='or':return bool(args) and all(implies(a,b,t) for t in args)
        if op=='not' and len(args)==1:
            child=args[0]
            reverse={'lt':'ge','le':'gt','gt':'le','ge':'lt'}
            if child.get('op') in reverse and len(child.get('args',[]))==2:
                return implies(a,b,{'op':reverse[child['op']],'args':child['args']})
        if len(args)!=2:return False
        # Only use a true comparison of the very same integer bases.
        # Strict integer x<y means x<=y-1, not a real-number rounding.
        pairs=[]
        if op in ('lt','le','eq'):pairs.append((args[0],args[1],op=='lt'))
        if op in ('gt','ge','eq'):pairs.append((args[1],args[0],op=='gt'))
        for x,y,strict in pairs:
            u,p=_offset(x);v,q=_offset(y)
            if same(u,left) and same(v,right) and q-p-int(strict)<=hi-lo:
                return True
        return False
    return all(implies(a,b,guard or {}) for a,b in ((zero,start),(start,end),(end,length)))
