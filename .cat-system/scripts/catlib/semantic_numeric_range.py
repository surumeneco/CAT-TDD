"""Conservative interval primitives for the existing integer/real semantics.

This module knows no Source, Fields or Guards. Compiler and independent
Source audit each derive their own leaf domains and true-Guard bounds.
Intervals are exact Fractions; a mixed/native floating operation includes
both the exact mathematical interval and its binary64-rounded endpoints.
Only bounded operands and results within the exact-integer conversion
range are admitted for floating arithmetic. The bound limits proof, not
specification or implementation values.
"""
from fractions import Fraction
import math

SAFE=2**53


def numeric(value):
    return type(value) is int or type(value) is float and math.isfinite(value)


def interval(kind,lo,hi):
    if kind not in ('integer','real') or not numeric(lo) or not numeric(hi) or lo>hi:return None
    if kind=='integer' and (type(lo) is not int or type(hi) is not int):return None
    return kind,Fraction(lo),Fraction(hi)


def combine(op,terms):
    if any(t is None for t in terms):return None
    if op in ('floor','abs') and len(terms)==1:
        kind,a,b=terms[0]
        if op=='floor':return 'integer',Fraction(math.floor(a)),Fraction(math.floor(b))
        return kind,(Fraction(0) if a<=0<=b else min(abs(a),abs(b))),max(abs(a),abs(b))
    if op not in ('add','sub','mul','div') or len(terms)!=2:return None
    (ka,a,b),(kb,c,d)=terms
    kind='integer' if ka==kb=='integer' and op!='div' else 'real'
    if kind=='real' and max(abs(x) for x in (a,b,c,d))>SAFE:return None
    if op=='add':lo,hi=a+c,b+d
    elif op=='sub':lo,hi=a-d,b-c
    elif op=='mul':
        endpoints=(a*c,a*d,b*c,b*d);lo,hi=min(endpoints),max(endpoints)
    else:
        if c<=0<=d:return None
        endpoints=(a/c,a/d,b/c,b/d);lo,hi=min(endpoints),max(endpoints)
    if kind=='real':
        # Correctly rounded binary64 is monotone; include the rounded extrema
        # and the exact endpoints (integer-only paths of a real Domain).
        if max(abs(lo),abs(hi))>SAFE:return None
        lo=min(lo,Fraction(float(lo)));hi=max(hi,Fraction(float(hi)))
    return kind,lo,hi


def as_domain(result):
    if result is None:return None
    kind,lo,hi=result
    def endpoint(x,lower):
        if x.denominator==1:return x.numerator
        y=float(x)
        if not math.isfinite(y):raise ValueError('nonfinite interval')
        if (lower and Fraction(y)>x) or (not lower and Fraction(y)<x):
            y=math.nextafter(y,-math.inf if lower else math.inf)
        return y
    try:return {'type':kind,'min':endpoint(lo,True),'max':endpoint(hi,False)}
    except (ValueError,OverflowError):return None


def subdivide_integer(expr, leaves, target, budget=16384):
    """Prove a bounded integer result by covering the entire real input box.

    Each repeated readable AST leaf has one shared interval per sub-box.
    Closed child boxes cover the parent exactly, including the split point.
    No sample, arithmetic reassociation or new numeric semantics is used.
    A limit or any unproved operation yields no proof.
    """
    from collections import Counter
    import json
    if target.get('type')!='integer':return None
    low,high=target.get('min'),target.get('max')
    if type(low) is not int or type(high) is not int:return None
    key=lambda n:json.dumps(n,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    counts=Counter()
    box={}
    def compile_node(node):
        if set(node)=={'literal'}:
            x=node['literal']
            v=interval('integer' if type(x) is int else 'real',x,x)
            return ('constant',v) if v is not None else None
        op,args=node.get('op'),node.get('args',[])
        if set(node)=={'ref'} or op in ('member','record-get'):
            k=key(node)
            v=leaves.get(k)
            if v is None:return None
            box[k]=v;counts[k]+=1
            return ('leaf',k)
        if op not in ('add','sub','mul','div','floor','abs'):return None
        if op=='div' and (len(args)!=2 or set(args[1])!={'literal'}):return None
        children=[compile_node(a) for a in args]
        if any(a is None for a in children):return None
        return (op,tuple(children))
    tree=compile_node(expr)
    if tree is None:return None
    widths={k:v[2]-v[1] for k,v in box.items()}
    repeated=[k for k in counts if counts[k]>1 and box[k][0]=='real' and widths[k]>0]
    if not repeated:return None
    def evaluate(root,region):
        memo={}
        def unit_scaled(term,base):
            # Native rounded multiplication by a value in [0,1] cannot
            # exceed a nonnegative representable base. Integer-only paths
            # are exact; combine already requires safe mixed operands.
            if term==base:return True
            op,children=term
            if op!='mul' or len(children)!=2:return False
            for i in (0,1):
                if children[i]==base:
                    factor=visit(children[1-i])
                    if factor is not None and 0<=factor[1]<=factor[2]<=1:return True
            return False
        def complement(term):
            op,children=term
            if op!='sub' or len(children)!=2:return None
            base,part=children
            a,b=visit(base),visit(part)
            if (a is None or b is None or a[1]<0 or b[1]<0
                    or max(a[2],b[2])>SAFE or not unit_scaled(part,base)):
                return None
            return base,part,a
        def tighten(n,result):
            if result is None:return None
            op,children=n
            if op=='sub':
                relation=complement(n)
                if relation is not None:
                    return result[0],max(result[1],Fraction(0)),min(result[2],relation[2][2])
            if op=='add' and len(children)==2:
                for i in (0,1):
                    remainder,component=children[i],children[1-i]
                    relation=complement(remainder)
                    if relation is None:continue
                    _,part,base=relation
                    component_range=visit(component)
                    if (component_range is None or component_range[1]<0
                            or not unit_scaled(component,part)):continue
                    upper=base[2]
                    if result[0]=='real':
                        # Let r=RN(base-part), q<=part. The exact sum of
                        # the computed operands q+r is <= base+ulp(base_max).
                        # Include the final addition's rounded extrema too.
                        # No reassociation of the evaluated expression occurs.
                        error=Fraction(math.ulp(float(upper)))
                        bound=combine('add',[('real',Fraction(0),upper),
                                             ('real',Fraction(0),error)])
                        if bound is None:continue
                        upper=bound[2]
                    return result[0],max(result[1],Fraction(0)),min(result[2],upper)
            return result
        def visit(n):
            if n not in memo:
                op,payload=n
                memo[n]=(payload if op=='constant' else region[payload] if op=='leaf'
                         else tighten(n,combine(op,[visit(c) for c in payload])))
            return memo[n]
        return visit(root)
    pending=[(box,0)]
    minimum=maximum=None
    while pending and budget>0:
        region,depth=pending.pop();budget-=1
        out=evaluate(tree,region)
        if out is None or out[0]!='integer':return None
        _,a,b=out
        if a>=low and b<=high:
            minimum=a if minimum is None else min(minimum,a)
            maximum=b if maximum is None else max(maximum,b)
            continue
        if a>high or b<low or depth>=32:return None
        split=max(repeated,key=lambda k:(region[k][2]-region[k][1])/widths[k])
        kind,x,y=region[split];mid=(x+y)/2
        if mid==x or mid==y:return None
        pending.extend([({**region,split:(kind,x,mid)},depth+1),
                        ({**region,split:(kind,mid,y)},depth+1)])
    if pending or minimum is None:return None
    return 'integer',minimum,maximum


def ordered_integer_difference(left,right,divisor=None):
    """Range of a-b, or a/d-b/d, when two bounded integers satisfy a>b.

    The caller proves the strict comparison and identical operand identity.
    For native division preserve both rounded quotients and subtraction, not
    the algebraically reassociated (a-b)/d. For each feasible b, monotonicity
    makes max(a_min,b+1) and a_max the extrema in a. The global upper
    extremum occurs at a_max,b_min; scan only the bounded b lattice for the
    lower extremum. This is a complete one-dimensional extremum argument.
    """
    if left is None or right is None or left[0]!='integer' or right[0]!='integer':
        return None
    _,al,ah=left;_,bl,bh=right
    if any(v.denominator!=1 for v in (al,ah,bl,bh)):return None
    al,ah,bl,bh=map(int,(al,ah,bl,bh))
    bh=min(bh,ah-1)
    if bl>bh:return None
    if divisor is None:
        return interval('integer',max(1,al-bh),ah-bl)
    if (type(divisor) is not int or not 1<=divisor<=SAFE
            or max(map(abs,(al,ah,bl,bh)))>SAFE or bh-bl+1>4096):
        return None
    lower=min(max(al,b+1)/divisor-b/divisor for b in range(bl,bh+1))
    upper=ah/divisor-bl/divisor
    return interval('real',lower,upper)


def ordered_integer_quotient(bounds, orders, numerator, denominator, scale):
    """Bound k*(x-y)/(a-b) given b<=x,y<=a and a>b.

    Inputs are independently validated bounded integer coordinates, and
    (lower, upper, strict) order facts. This primitive knows no Source AST.
    Integer differences and scaling are exact; the only rounding is division.
    """
    if type(scale) is not int or not 1<=scale<=SAFE:return None
    keys=tuple(bounds)
    if any(v is None or v[0]!='integer' or max(abs(v[1]),abs(v[2]))>SAFE for v in bounds.values()):return None
    x,y=numerator;a,b=denominator
    # -1: unknown, 0: <=, 1: <. Composition preserves strictness.
    relation={(i,j):(1 if bounds[i][2]<bounds[j][1] else 0 if i==j or bounds[i][2]<=bounds[j][1] else -1) for i in keys for j in keys}
    for i,j,strict in orders:
        if i in bounds and j in bounds:relation[i,j]=max(relation[i,j],int(strict))
    for k in keys:
        for i in keys:
            for j in keys:
                if relation[i,k]>=0 and relation[k,j]>=0:
                    relation[i,j]=max(relation[i,j],relation[i,k],relation[k,j])
    if any(relation[k,k]>0 for k in keys):return None
    if relation[b,a]!=1 or any(relation[i,j]<0 for i,j in ((b,x),(b,y),(x,a),(y,a))):return None
    dmax=bounds[a][2]-bounds[b][1]
    if dmax<1 or dmax*scale>SAFE:return None
    # Strict integer inequality implies a gap of at least one; bound the
    # closest-to-zero result using the largest possible positive divisor.
    lo=Fraction(scale,dmax) if relation[y,x]==1 else Fraction(0) if relation[y,x]==0 else Fraction(-scale)
    hi=-Fraction(scale,dmax) if relation[x,y]==1 else Fraction(0) if relation[x,y]==0 else Fraction(scale)
    if lo>hi:return None
    return 'real',min(lo,Fraction(float(lo))),max(hi,Fraction(float(hi)))
