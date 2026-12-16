"""Exact collection result relations, not implementation algorithms.

Pure selection and ordering of resolved record collections. The legacy
intrinsic profile remains bounded; typed expressions additionally support
explicit lexicographic order and the set of all ordered permutations.
No external observation, collation, tie-break or business predicate is guessed.
"""
from __future__ import annotations
import json
from catlib import semantic_types as typed, semantic_structural_copy as copy_relation, semantic_subtyping

TOKEN='@cat:collection-relation/v1'
PREFIX='collection-relation '
OPERATORS=('filter-by','stable-sort-by')
PURE_OPERATORS=OPERATORS+('ordered-permutation',)


def _unwrap(domain):
    while domain.get('type')=='reference' and domain.get('resolved'):
        domain=domain['of']
    return domain


def _key_spec(keys):
    """An explicit ordered list of (member, direction, null policy) triples."""
    if (type(keys) is not list or not keys or len(keys)%3
            or any(type(x) is not str or not x for x in keys)):
        raise ValueError('ordering requires explicit key triples')
    spec=list(zip(keys[::3],keys[1::3],keys[2::3]))
    if (len({k for k,_,_ in spec})!=len(spec) or any(
            direction not in ('asc','desc') or nulls not in ('required','first','last')
            for _,direction,nulls in spec)):
        raise ValueError('invalid ordering key, direction or null policy')
    return spec


def _sequence_domain(node,fields,projection_proof=None):
    from catlib import typed_domain_rule
    if set(node)=={'ref'}:
        f=fields.get(node['ref'],{})
        if f.get('role') not in ('input','state','observation') or f.get('presence','required')!='required':return None
        d=f['domain']
    elif node.get('op')=='stable-sort-by':
        d=operator_domain(node,fields,projection_proof)
    else:return None
    if d is None or not typed_domain_rule.supported(d):return None
    typed.validate(d)
    return d if _unwrap(d).get('type')=='sequence' else None


def _ordered_domain(domain,keys):
    if domain is None:return False
    return _ordered_record(_unwrap(domain)['element'],keys)


def _ordered_record(record,keys):
    record=_unwrap(record)
    if record.get('type')!='record' or not record.get('resolved'):return False
    members={m['id']:m for m in record['fields'] if m['presence']=='required'}
    for key,_,nulls in _key_spec(keys):
        if key not in members:return False
        d=_unwrap(members[key]['domain'])
        if d['type']=='nullable':
            if nulls=='required':return False
            d=_unwrap(d['of'])
        elif nulls!='required':return False
        if d['type'] not in ('integer','instant') and not (
                d['type']=='sequence' and _unwrap(d['element'])['type']=='integer'):return False
    return True


def _equality_total(domain):
    """Only admit row Domains with unambiguous total typed equality.

    A union with pairwise distinct physical carrier families is disjoint;
    overlapping alternatives are not assigned an invented equality rule.
    """
    d=_unwrap(domain);kind=d['type']
    if kind in ('integer','boolean','string','instant','json','rational','null','bytes','enum'):return True
    if kind=='nullable':return _equality_total(d['of'])
    if kind in ('sequence','set'):return _equality_total(d['element'])
    if kind=='record':return d.get('resolved') is True and all(_equality_total(f['domain']) for f in d['fields'])
    if kind=='union':
        def families(arm):
            arm=_unwrap(arm);t=arm['type']
            if t=='nullable':return families(arm['of'])|{'NoneType'}
            if t=='union':return set().union(*(families(a) for a in arm['variants']))
            if t=='enum':return {type(v).__name__ for v in arm['values']}
            if t=='json':return {'NoneType','bool','int','float','str','list','dict','Decimal'}
            if t=='bytes':return {'bytes','bytearray','list'}
            return {{'integer':'int','boolean':'bool','string':'str','null':'NoneType',
                     'sequence':'list','set':'list','record':'dict','instant':'InstantValue',
                     'rational':'Fraction'}.get(t,t)}
        seen=set()
        for a in d['variants']:
            f=families(a)
            if seen&f or not _equality_total(a):return False
            seen.update(f)
        return True
    return False


def _ordered_permutation_domain(expr,fields,projection_proof=None):
    args=expr['args']
    if len(args)!=4 or set(args[2])!={'literal'} or set(args[3])!={'literal'}:return None
    if type(args[2]['literal']) is not str:return None
    declared=typed.parse(args[2]['literal']);typed.validate(declared)
    if declared.get('type')!='sequence' or not _equality_total(declared):return None
    left,right=(_sequence_domain(a,fields,projection_proof) for a in args[:2])
    if (left is None or right is None or not _ordered_domain(declared,args[3]['literal'])
            or semantic_subtyping.subset(left,declared) is not True
            or semantic_subtyping.subset(right,declared) is not True):return None
    return {'type':'boolean'}


def _order_value(value):
    from catlib.semantic_json_instant import InstantValue
    return (type(value) in (int,InstantValue) or
            type(value) is list and all(type(v) is int for v in value))


def _compare_rows(a,b,spec):
    for key,direction,nulls in spec:
        x,y=a[key],b[key]
        if x is None or y is None:
            if nulls=='required':raise ValueError('null at a required ordering key')
            if x is y:continue
            return (-1 if x is None else 1)*(1 if nulls=='first' else -1)
        if type(x) is not type(y) or not _order_value(x) or not _order_value(y):
            raise ValueError('ordering requires exact integer, instant or integer-sequence values')
        if x==y:continue
        return (-1 if x<y else 1)*(1 if direction=='asc' else -1)
    return 0


def fold_shape(expr,fields):
    """Finite recurrence: exact sequence and accumulator Domains, two locals."""
    if expr.get('op')!='fold-sequence' or len(expr.get('args',[]))!=7:return None
    source,carrier,seed,state,a,b,body=expr['args']
    if any(set(n)!={'literal'} or type(n['literal']) is not str for n in (carrier,state,a,b)):return None
    from catlib import typed_domain_rule
    seq=typed.parse(carrier['literal']);acc=typed.parse(state['literal'])
    if seq.get('type')!='sequence' or not all(typed_domain_rule.supported(d) for d in (seq,acc)):return None
    typed_domain_rule.admitted_domain(seq);typed_domain_rule.admitted_domain(acc)
    if not all(n['literal'].isidentifier() for n in (a,b)):return None
    names=['local.'+a['literal'],'local.'+b['literal']]
    if names[0]==names[1] or any(name in fields for name in names):return None
    locals_={name:{'id':name,'role':'input','presence':'required','domain':d}
             for name,d in zip(names,(acc,seq['element']))}
    return seq,acc,locals_


def fold_proved(expr,target,fields,guard,contains):
    shape=fold_shape(expr,fields)
    if shape is None:return False
    seq,acc,locals_=shape;source,_,seed,_,_,_,body=expr['args']
    # Induction: every input element has the declared Domain, the seed is
    # in the state Domain, and every step is total and closed on the full
    # Cartesian state x element Domain. No fixed number of iterations.
    return (semantic_subtyping.subset(acc,target) is True
            and contains(source,seq,fields,guard) and contains(seed,acc,fields,guard)
            and contains(body,acc,{**fields,**locals_},guard))


def projection_split(expr):
    """Extended order operands bind one original element, not its index."""
    op,args=expr.get('op'),expr.get('args',[])
    if op=='stable-sort-by' and len(args)==5:return 2
    if op=='ordered-permutation' and len(args)==7:return 4
    return None


def projection_scope(expr,fields,projection_proof=None):
    """Resolve the original element and explicitly ordered key-record Domain."""
    split=projection_split(expr)
    if split is None:return None
    args=expr['args'];name,carrier,_=args[split:];keys=args[split-1]
    if (set(name)!={'literal'} or type(name['literal']) is not str or not name['literal'].isidentifier()
            or set(carrier)!={'literal'} or type(carrier['literal']) is not str or set(keys)!={'literal'}):return None
    local='local.'+name['literal']
    if local in fields:return None
    key_domain=typed.parse(carrier['literal']);typed.validate(key_domain)
    if not _ordered_record(key_domain,keys['literal']):return None
    if split==2:
        source=_sequence_domain(args[0],fields,projection_proof)
        if source is None:return None
        result=source;row=_unwrap(source)['element']
    else:
        if set(args[2])!={'literal'} or type(args[2]['literal']) is not str:return None
        declared=typed.parse(args[2]['literal']);typed.validate(declared)
        if declared.get('type')!='sequence' or not _equality_total(declared):return None
        left,right=(_sequence_domain(a,fields,projection_proof) for a in args[:2])
        if (left is None or right is None or semantic_subtyping.subset(left,declared) is not True
                or semantic_subtyping.subset(right,declared) is not True):return None
        result={'type':'boolean'};row=declared['element']
    return result,local,row,key_domain


def operator_domain(expr,fields,projection_proof=None):
    """Return the exact result Domain for this total pure expression, or None."""
    try:
        op=expr['op'];args=expr['args']
        if op not in PURE_OPERATORS or set(expr)!={'op','args'}:return None
        if projection_split(expr) is not None:
            binding=projection_scope(expr,fields,projection_proof)
            if binding is None or projection_proof is None:return None
            result,local,row,key_domain=binding
            scoped={**fields,local:{'id':local,'role':'input','presence':'required','domain':row}}
            return result if projection_proof(args[-1],key_domain,scoped) else None
        if op=='ordered-permutation':return _ordered_permutation_domain(expr,fields,projection_proof)
        if op=='stable-sort-by' and len(args)==2:
            if set(args[1])!={'literal'}:return None
            d=_sequence_domain(args[0],fields,projection_proof)
            return d if _ordered_domain(d,args[1]['literal']) else None
        if len(args)!=3:return None
        if set(args[0])!={'ref'} or set(args[1])!={'literal'}:return None
        if set(args[2])!={'literal'} and not (op=='filter-by' and set(args[2])=={'ref'}):return None
        f=fields[args[0]['ref']]
        # A declared acquired collection can supply the same pure literal
        # selection relation. Actual Trigger availability and the explicit
        # observation witness scope are checked by their existing owners.
        acquired=(f['role']=='observation' and op=='filter-by' and set(args[2])=={'literal'}
                  and f.get('presence','required')=='required')
        if f['role'] not in ('input','state') and not acquired:return None
        # Filtering retains whole elements. It only reads the selected key;
        # non-key payloads need a resolved carrier, not the legacy copy profile.
        if not copy_relation._supported_value(f['domain']):
            from catlib.typed_domain_rule import _resolved_carrier
            if op!='filter-by' or not _resolved_carrier(f['domain']):return None
        collection=_unwrap(f['domain'])
        if collection['type'] not in ('sequence','set') or (op=='stable-sort-by' and collection['type']!='sequence'):return None
        record=_unwrap(collection['element'])
        if record['type']!='record' or not record.get('resolved'):return None
        key=args[1]['literal'];selector=args[2]
        if type(key) is not str:return None
        members=[m for m in record['fields'] if m['id']==key and m['presence']=='required']
        if len(members)!=1:return None
        domain=_unwrap(members[0]['domain'])
        if op=='filter-by':
            if domain['type'] not in ('boolean','integer','string','enum','null'):return None
            if 'literal' in selector:
                if not typed.contains(domain,selector['literal']):return None
            else:
                comparison=fields[selector['ref']]
                if (comparison['role'] not in ('input','state') or not copy_relation._supported(comparison['domain'])
                        or semantic_subtyping.subset(comparison['domain'],members[0]['domain']) is not True):return None
        elif domain['type']!='integer' or selector['literal'] not in ('asc','desc'):return None
        return f['domain']
    except (KeyError,TypeError,ValueError,AttributeError):return None


def _same_multiset(element,candidate,source):
    # Match original values, not just keys; duplicates are meaningful.
    unmatched=list(source)
    for row in candidate:
        i=next((i for i,other in enumerate(unmatched) if typed.same_in_domain(element,row,other)),None)
        if i is None:return False
        unmatched.pop(i)
    return not unmatched


def evaluate_projected(op,values,key_carrier,projection):
    """One projection over original elements for witness and membership."""
    from functools import cmp_to_key
    key_domain=typed.parse(key_carrier);typed.validate(key_domain)
    keys=values[-1];spec=_key_spec(keys)
    if not _ordered_record(key_domain,keys):raise ValueError('invalid projected ordering key Domain')
    def key(row):
        projected=projection(row)
        if not typed.contains(key_domain,projected):raise ValueError('projected ordering key outside declared Domain')
        return projected
    if op=='stable-sort-by':
        collection=values[0]
        if type(collection) is not list:raise ValueError('ordering requires a sequence')
        decorated=[(row,key(row)) for row in collection]
        return [row for row,_ in sorted(decorated,key=cmp_to_key(lambda a,b:_compare_rows(a[1],b[1],spec)))]
    if op!='ordered-permutation':raise ValueError('invalid projected ordering operator')
    candidate,source,carrier,_=values
    d=typed.parse(carrier);typed.validate(d)
    if d.get('type')!='sequence' or not _equality_total(d):raise ValueError('invalid projected permutation Domain')
    if not typed.contains(d,candidate) or not typed.contains(d,source) or len(candidate)!=len(source):return False
    projected=[key(row) for row in candidate]
    if any(_compare_rows(a,b,spec)>0 for a,b in zip(projected,projected[1:])):return False
    return _same_multiset(d['element'],candidate,source)


def evaluate(op,values):
    if op=='ordered-permutation':
        candidate,source,carrier,keys=values
        d=typed.parse(carrier);typed.validate(d);spec=_key_spec(keys)
        if d.get('type')!='sequence' or not _ordered_domain(d,keys) or not _equality_total(d):raise ValueError('invalid ordered permutation Domain')
        if not typed.contains(d,candidate) or not typed.contains(d,source) or len(candidate)!=len(source):return False
        if any(_compare_rows(a,b,spec)>0 for a,b in zip(candidate,candidate[1:])):return False
        return _same_multiset(d['element'],candidate,source)
    if op=='stable-sort-by' and len(values)==2:
        from functools import cmp_to_key
        collection,keys=values;spec=_key_spec(keys)
        if type(collection) is not list or any(type(x) is not dict for x in collection):raise ValueError('ordering requires a record sequence')
        # Validate every key, including singleton sequences where sorting
        # would otherwise never invoke a comparator.
        for row in collection:
            for key,_,nulls in spec:
                if key not in row:raise ValueError('missing ordering member')
                value=row[key]
                if (value is None and nulls=='required' or value is not None and not _order_value(value)):
                    raise ValueError('invalid ordering member value')
        return sorted(collection,key=cmp_to_key(lambda a,b:_compare_rows(a,b,spec)))
    collection,key,value=values
    if type(collection) is not list or type(key) is not str or any(type(x) is not dict or key not in x for x in collection):
        raise ValueError('invalid collection relation operands')
    if op=='filter-by':return [x for x in collection if typed.same(x[key],value)]
    if value not in ('asc','desc') or any(type(x[key]) is not int for x in collection):
        raise ValueError('stable sort requires an integer key and explicit direction')
    return sorted(collection,key=lambda x:x[key],reverse=value=='desc')


def resolve(scope,fields,pi_docs,invariants=()):
    from cat_compile_v2 import parse_expr_text, Blocked
    try:
        if not isinstance(scope,str) or not scope.startswith(PREFIX):return None
        spec=json.loads(scope[len(PREFIX):],object_pairs_hook=copy_relation._unique)
        relation=parse_expr_text(spec['relation'])
        if relation.get('op')!='eq' or len(relation['args'])!=2:return None
        post,expression=relation['args']
        if set(expression)=={'ref'}:post,expression=expression,post
        if set(post)!={'ref'} or not post['ref'].startswith('after.'):return None
        target=post['ref'][6:]
        if spec['fields']!=[target] or expression.get('op') not in OPERATORS or len(expression.get('args',[]))!=3 or operator_domain(expression,fields) is None:return None
        source=expression['args'][0]['ref']
        # Reuse only static Scope/type resolution, never a copy certificate.
        same_scope={**spec,'relation':f'after.{target} == {source}'}
        bound=copy_relation.resolve(copy_relation.PREFIX+json.dumps(same_scope),fields,pi_docs,invariants)
        if bound is None or bound[1]!={target:source}:return None
        selector=expression['args'][2]
        if 'ref' in selector:
            comparison=fields[selector['ref']]
            if comparison['role']=='input':
                if comparison.get('source_pi')!=spec['pi']:return None
                pi=next(pi for _,fm,pi in pi_docs if fm['id']==spec['pi'])
                overrides=[x['presence'] for x in pi.get('operation_presence',[]) if x['operation']==spec['operation'] and x['field']==selector['ref']]
                if len(overrides)>1 or (overrides[0] if overrides else comparison.get('presence','required'))!='required':return None
        return bound[0],target,expression
    except (Blocked,ValueError,TypeError,KeyError,AttributeError,StopIteration):return None


def prove(scope,fields,pi_docs,rules,checks,invariants=()):
    binding=resolve(scope,fields,pi_docs,invariants)
    if binding is None:return False
    trigger,target,expected=binding
    rows=[r for r in rules if r['trigger']==trigger]
    if len(rows)!=1 or rows[0]['when']!={'literal':True} or not rows[0]['allowed']:return False
    row=rows[0]
    for n,out in enumerate(row['allowed'],1):
        writes=[(i,w) for i,w in enumerate(out['write'],1) if w['target']==target]
        if len(writes)!=1:return False
        i,w=writes[0];key=f"{row['source_artifact']}#{row['id']}:{n}:{i}:{target}"
        if w['expr']!=expected or checks.get(key,{}).get('result')!='proved':return False
    return True


def verify(scope,fields,pi_docs,tces,checks,rejected,invariants=()):
    binding=resolve(scope,fields,pi_docs,invariants)
    if binding is None:return False
    trigger,target,expected=binding
    rows=[(fm['id'],row) for _,fm,tce in tces for row in tce['rules'] if row['trigger']==trigger]
    if len(rows)!=1:return False
    source,row=rows[0]
    if row['when']!={'literal':True} or not row['allowed']:return False
    for n,out in enumerate(row['allowed'],1):
        projection={}
        for i,w in enumerate(out['write'],1):
            if w['target']!=target:continue
            key=f"{source}#{row['id']}:{n}:{i}:{target}"
            if target in projection or key in rejected or checks.get(key,{}).get('result')!='proved':return False
            projection[target]=w['expr']
        if projection!={target:expected}:return False
    return True


def _row_example(element,variant):
    # One structural witness suffices. Do not enumerate optional members or
    # bounded combinations of an unrelated, possibly deeply nested payload.
    value=copy_relation._example(element,variant,empty=not copy_relation._supported_value(element))
    if not typed.contains(element,value):raise ValueError('no concrete collection element witness')
    return value


def example(domain,expr,fields=None,selection=None):
    """Discriminating finite test witness; never the proof of all lengths."""
    from copy import deepcopy
    collection=_unwrap(domain);element=collection['element'];record=_unwrap(element)
    key=expr['args'][1]['literal'];selector=expr['args'][2]
    value=selector['literal'] if 'literal' in selector else (selection[0] if selection is not None else copy_relation._example(fields[selector['ref']]['domain'],0))
    a,b=(_row_example(element,i) for i in (0,1))
    if expr['op']=='filter-by':
        # Include a selected row, a contrasting row when possible, and a
        # second selected row. Duplicates are meaningful for sequences.
        a[key]=value
        member=next(m['domain'] for m in record['fields'] if m['id']==key)
        options=[copy_relation._example(member,i) for i in (0,1)]
        different=next((v for v in options if not typed.same(v,value)),value)
        b[key]=different;c=_row_example(element,1);c[key]=value
        items=[a,b,c,deepcopy(a)] if collection['type']=='sequence' else [a,b,c]
    else:
        if a[key]==b[key]:items=[a,b,deepcopy(a)]
        else:
            low,high=(a,b) if a[key]<b[key] else (b,a)
            tie=deepcopy(high);tie[key]=low[key]
            items=[high,low,tie,deepcopy(low)] if value=='asc' else [low,high,tie,deepcopy(high)]
    if collection['type']=='set':
        unique=[]
        for x in items:
            if not any(typed.same_in_domain(element,x,y) for y in unique):unique.append(x)
        items=unique
    if not typed.contains(domain,items):raise ValueError('invalid collection witness')
    return items


def dynamic_expressions(model,rule,fields):
    """Only proved direct dynamic filters in the unconditional, unconstrained cut.

    A selected test case is not a proof. Other guards/constraints retain the
    existing selection path; they are not overridden by synthesized cases.
    """
    if (rule['when']!={'literal':True} or model.get('coverage_requirement')!='closed'
            or model.get('coverage_checks',{}).get(rule['trigger'],{}).get('result')!='proved'
            or model.get('pi_constraints') or model.get('pi_constraint_scopes')
            or model.get('state_invariants') or model.get('intrinsic_rule_proofs') and any(
                p.get('requirement')!='@cat:collection-relation/v1' for p in model['intrinsic_rule_proofs'])
            or any(f['role']=='observation' for f in fields.values())):
        return []
    result=[]
    for n,outcome in enumerate(rule['allowed'],1):
        for i,write in enumerate(outcome['write'],1):
            expr=write['expr'];target=write['target']
            if (expr.get('op')!='filter-by' or operator_domain(expr,fields) is None
                    or 'ref' not in expr['args'][2]):continue
            check=model.get('effect_checks',{}).get(f"{rule['source_artifact']}#{rule['id']}:{n}:{i}:{target}",{})
            if check.get('result')=='proved' and expr not in result:result.append(expr)
    return result


def contrast_values(domain,expr,fields):
    """Bounded test inputs covering distinct selections and collection shapes."""
    from copy import deepcopy
    key=expr['args'][1]['literal'];selector=expr['args'][2]['ref']
    d=fields[selector]['domain'];values=[]
    for i in (0,1):
        v=copy_relation._example(d,i)
        if typed.contains(d,v) and not any(typed.same(v,x) for x in values):values.append(v)
    if not values:return []
    first=values[0];items=example(domain,expr,fields,[first])
    if len(values)>1:
        # Include a member for the second actual selector even when its
        # narrower Domain differs from the member Domain's own examples.
        row=_row_example(_unwrap(domain)['element'],1);row[key]=values[1]
        if not any(typed.same(x[key],values[1]) for x in items):
            items.append(row)
    full=[deepcopy(x) for x in items if typed.same(x[key],first)]
    none=[deepcopy(x) for x in items if not typed.same(x[key],first)]
    pairs=[(items,v) for v in values]+[([],first),(full,first)]
    if none:pairs.append((none,first))
    result=[]
    for rows,v in pairs:
        if typed.contains(domain,rows) and not any(typed.same(rows,r) and typed.same(v,k) for r,k in result):result.append((rows,v))
    return result
