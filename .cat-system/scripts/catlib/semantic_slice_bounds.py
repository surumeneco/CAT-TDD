"""Sufficient strict half-open slice bounds, independent of sequence contents.

Callers separately establish the source and both bound expressions are total
and correctly typed. This pure implication kernel does not infer from a sample.
"""
def slice_in_range(source,start,end,guard,minimum):
    zero={'literal':0}
    length={'op':'length','args':[source]}
    def literal(node):
        return node['literal'] if set(node)=={'literal'} and type(node['literal']) is int else None
    def implies(a,b,premise):
        if a==b:return True
        x,y=literal(a),literal(b)
        if x is not None and y is not None:return x<=y
        if x is not None:
            low=minimum(b)
            if type(low) is int and x<=low:return True
        op,args=premise.get('op'),premise.get('args',[])
        if op=='and':return any(implies(a,b,t) for t in args)
        if op=='or':return bool(args) and all(implies(a,b,t) for t in args)
        if len(args)!=2:return False
        if op in ('lt','le','eq') and args==[a,b]:return True
        if op in ('gt','ge','eq') and args==[b,a]:return True
        return False
    return all(implies(a,b,guard or {}) for a,b in ((zero,start),(start,end),(end,length)))
