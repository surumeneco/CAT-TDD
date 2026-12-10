"""Pure AST projections for the admitted tagged result PI predicate fragment.

This module has no Source owner, operation, outcome, guard or proof inventory.
The Compiler and independent Source audit separately establish those premises.
Projection does not alter the original expression or narrow a declared Domain.
"""
from catlib import semantic_radix as radix
from catlib.semantic_numeric_range import numeric


def selector(expr):
    """Return (output ID, tag key, selected tag, body) or no fragment."""
    if expr.get('op')!='or' or len(expr.get('args',[]))!=2:return None
    tag_test,body=expr['args']
    if tag_test.get('op')!='ne' or len(tag_test.get('args',[]))!=2:return None
    tag,lit=tag_test['args']
    if set(tag)=={'literal'}:tag,lit=lit,tag
    if tag.get('op')!='record-get' or len(tag.get('args',[]))!=2:return None
    ref,key=tag['args']
    if set(ref)!={'ref'} or set(key)!={'literal'} or type(key['literal']) is not str:return None
    if set(lit)!={'literal'} or type(lit['literal']) is not str:return None
    return ref['ref'],key['literal'],lit['literal'],body


def _record_member(value,key):
    if value is None or value.get('op')!='record-value':return None
    args=value.get('args',[])
    matches=[v for k,v in zip(args[::2],args[1::2]) if k=={'literal':key}]
    return matches[0] if len(matches)==1 else None


def atoms(predicate,value):
    """Derive projected unary constraints, only on constructed result values.

    An empty list means a *literal* nonselected tag (short circuit). The
    caller must separately prove original write totality and union inclusion.
    A missing projection or unsupported body returns None, never success.
    """
    info=selector(predicate)
    if info is None:return None
    ref,key,tag,body=info
    actual=_record_member(value,key)
    if actual is None or set(actual)!={'literal'} or type(actual['literal']) is not str:return None
    if actual['literal']!=tag:return []
    def project(node):
        if node=={'ref':ref}:return value
        if node.get('op')!='record-get' or len(node.get('args',[]))!=2:return None
        source,k=node['args']
        if set(k)!={'literal'} or type(k['literal']) is not str:return None
        return _record_member(project(source),k['literal'])
    def collect(node):
        op,args=node.get('op'),node.get('args',[])
        if op=='and' and args:
            parts=[collect(a) for a in args]
            return [x for p in parts for x in p] if all(p is not None for p in parts) else None
        if op in ('eq','ne','lt','le','gt','ge') and len(args)==2:
            term,limit=args
            if set(term)=={'literal'}:
                term,limit=limit,term
                op={'lt':'gt','le':'ge','gt':'lt','ge':'le','eq':'eq','ne':'ne'}[op]
            if set(limit)!={'literal'} or not numeric(limit['literal']):return None
            projected=project(term)
            return [('numeric',projected,op,limit['literal'])] if projected is not None else None
        if op=='radix-match':
            profile=radix.profile(op,args)
            if profile is None:return None
            projected=project(args[0])
            return [('radix',projected,profile)] if projected is not None else None
        return None
    return collect(body)


def numeric_inclusion(domain,op,limit):
    """Check the entire conservative closed numeric interval, not a witness."""
    if not domain or domain.get('type') not in ('integer','real'):return False
    lo,hi=domain.get('min'),domain.get('max')
    if not numeric(lo) or not numeric(hi) or lo>hi:return False
    if op=='lt':return hi<limit
    if op=='le':return hi<=limit
    if op=='gt':return lo>limit
    if op=='ge':return lo>=limit
    if op=='eq':return lo==hi==limit
    if op=='ne':return hi<limit or lo>limit
    return False


def encoded_grammar_inclusion(expr,expected):
    """Structural grammar containment only; caller proves encode totality."""
    profile=radix.profile('radix-encode',expr.get('args',[])) if expr.get('op')=='radix-encode' else None
    return (profile is not None and profile[2:]==expected[2:]
            and set(profile[0])<=set(expected[1]))
