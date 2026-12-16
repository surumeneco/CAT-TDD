"""Typed, short-circuit conditional values; no implicit branch coercion."""
from catlib import semantic_types as types, semantic_subtyping as subtyping


def shape(expr):
    args=expr.get('args',[])
    if expr.get('op')!='if-value' or len(args)!=4:return None
    if set(args[0])!={'literal'} or type(args[0]['literal']) is not str:return None
    from catlib import typed_domain_rule
    return typed_domain_rule.admitted_domain(types.parse(args[0]['literal']))


def premises(guard,condition,truth):
    """In the selected branch, the already-evaluated condition has this polarity."""
    if not truth:
        complements={'eq':'ne','ne':'eq','lt':'ge','le':'gt','gt':'le','ge':'lt'}
        if condition.get('op') in complements and len(condition.get('args',[]))==2:
            condition={'op':complements[condition['op']],'args':condition['args']}
        elif condition.get('op')=='not' and len(condition.get('args',[]))==1:
            condition=condition['args'][0]
        else:condition={'op':'not','args':[condition]}
    return {'op':'and','args':[guard or {'literal':True},condition]}


def proved(expr,target,fields,guard,contains):
    domain=shape(expr)
    if domain is None or subtyping.subset(domain,target) is not True:return False
    _,condition,yes,no=expr['args']
    return (contains(condition,{'type':'boolean'},fields,guard)
            and contains(yes,domain,fields,premises(guard,condition,True))
            and contains(no,domain,fields,premises(guard,condition,False)))
