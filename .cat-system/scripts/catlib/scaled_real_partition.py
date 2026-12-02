"""Exact order cells of positive integer scaling over the existing real carrier."""
import math
import struct
from fractions import Fraction
from catlib import semantic_types as types

MASK=(1<<64)-1
SIGN=1<<63
FIRST=0x0010000000000000
LAST=0xffefffffffffffff

def number(x):
    return type(x) is int or type(x) is float and math.isfinite(x)

def value(k):
    return struct.unpack('>d',struct.pack('>Q',(k^SIGN) if k&SIGN else (k^MASK)))[0]

def first_true(test):
    lo,hi=FIRST,LAST+1
    while lo<hi:
        mid=(lo+hi)//2
        if test(value(mid)):hi=mid
        else:lo=mid+1
    return lo

def cells(domain, comparisons):
    """Exact joint strict/non-strict truth classes, not Effect value classes.

    Integers have exact products; finite binary64 values have monotone native
    rounded products (including overflow tails). Search the ordered bit keys
    for the actual transitions rather than dividing the comparison threshold.
    """
    if domain.get('type')!='real' or not comparisons:return None
    if any(type(k) is not int or not 1<=k<=2**53 or not number(c)
           for k,c in comparisons):return None
    lo,hi=domain.get('min'),domain.get('max')
    if any(x is not None and not number(x) for x in (lo,hi)):return None
    if lo is not None and hi is not None and lo>hi:return None
    atoms=sorted(set(comparisons))
    if len(atoms)>256:return None
    cuts=atoms+[(1,x) for x in (lo,hi) if x is not None]
    integers=set()
    for k,c in cuts:
        q=Fraction(c)/k
        integers.update((math.ceil(q),math.floor(q)+1))
    starts=sorted(integers)
    int_values=[min(0,starts[0]-1)]
    for i,start in enumerate(starts):
        end=starts[i+1]-1 if i+1<len(starts) else None
        int_values.append(max(start,min(0,end)) if end is not None else max(start,0))
    points={FIRST,LAST+1}
    for k,c in cuts:
        points.add(first_true(lambda x,k=k,c=c:k*x>=c))
        points.add(first_true(lambda x,k=k,c=c:k*x>c))
    points=sorted(points)
    float_values=[value(max(a,min(SIGN,b-1))) for a,b in zip(points,points[1:]) if a<b]
    result=[];seen=set()
    for x in [*int_values,*float_values]:
        if not types.contains(domain,x):continue
        signature=tuple((k*x>=c,k*x>c) for k,c in atoms)
        if signature not in seen:
            seen.add(signature);result.append(x)
    return result or None
