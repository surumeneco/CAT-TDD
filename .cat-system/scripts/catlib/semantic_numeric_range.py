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
