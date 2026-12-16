"""Local Guard proof over total predicate atoms and concrete Domain witnesses.

The Boolean universe overapproximates realizable truth assignments. Witness
search is deliberately incomplete and must never supply a universal proof.
"""
import itertools
import json
from fractions import Fraction
from catlib import semantic_types as types
from catlib import semantic_json_instant as json_time

METHOD = 'total-predicate-logic/v1'
LIMIT = 65536


def witness_rows(dimensions):
    """Deterministic finite search order, not a complete Domain partition.

    Keep the existing order for small palettes. For a larger product grow
    every coordinate's prefix together. Each shell enumerates disjoint
    blocks by the first coordinate outside the previous prefix.
    """
    import math
    if math.prod(map(len,dimensions)) <= LIMIT:
        yield from itertools.product(*dimensions)
        return
    previous=0
    width=1
    while previous<max(map(len,dimensions),default=0):
        for index,dimension in enumerate(dimensions):
            if len(dimension)<=previous:continue
            parts=[d[:previous] if i<index else d[previous:width] if i==index else d[:width]
                   for i,d in enumerate(dimensions)]
            yield from itertools.product(*parts)
        previous=width
        width*=2


def nodes(expr):
    yield expr
    for child in expr.get('args', []):
        yield from nodes(child)


def _json_kind_examples():
    return [None,False,0,'',[],{}]


def _json_member_examples(predicates):
    """Complete quotient for the supported scalar literal equalities and kind tests.

    All exact number literals are integers, which denote JSON numbers (not
    booleans). One fresh integer and one fresh string represent all remaining
    numbers/strings respectively. Both booleans and null are fully represented.
    Array/object content is immaterial to these predicates.
    """
    literals=[n['args'][2]['literal'] for n in predicates
              if n.get('op')=='json-member-equals' and len(n.get('args',[]))==3
              and set(n['args'][2])=={'literal'}
              and type(n['args'][2]['literal']) in (type(None),bool,int,str)]
    numbers={v for v in literals if type(v) is int}
    strings={v for v in literals if type(v) is str}
    number=0
    while number in numbers:number+=1
    string=''
    while string in strings:string+='x'
    return [None,False,True,number,string,[],{},*sorted(numbers),*sorted(strings)]


def _nested_json_witnesses(clauses, definitions):
    """Compose concrete JSON shapes along source-bound projection/call paths.

    These are bounded search hints only. They do not refine the Domain,
    discharge a Guard, or establish that any candidate is reachable.
    """
    hints={}
    remaining=4096
    def path(node, bindings):
        if set(node)=={'ref'}:
            ref=node['ref']
            return bindings.get(ref) if ref.startswith('param.') else (ref,)
        args=node.get('args',[])
        if (node.get('op')=='record-get' and len(args)==2 and set(args[1])=={'literal'}
                and type(args[1]['literal']) is str):
            parent=path(args[0],bindings)
            if parent is not None and len(parent)<9:return (*parent,args[1]['literal'])
        return None
    def walk(node, bindings, active):
        nonlocal remaining
        if remaining<=0:return
        remaining-=1
        op,args=node.get('op'),node.get('args',[])
        if op in json_time.JSON_SHAPE_OPERATORS and args:
            owner=path(args[0],bindings)
            if owner is not None:hints.setdefault(owner,[]).append(node)
        for arg in args:walk(arg,bindings,active)
        name=node.get('name') if op=='call' else None
        if name in definitions and name not in active:
            d=definitions[name]
            bound={'param.'+p:path(a,bindings) for p,a in zip(d['params'],args)}
            if any(v is not None for v in bound.values()):
                walk(d['body'],bound,active|{name})
                if 'precondition' in d:walk(d['precondition'],bound,active|{name})
    for clause in clauses:walk(clause,{},set())
    nested=[p for p in hints if len(p)>1]
    if not nested:return []
    children={}
    for p in nested:
        for i in range(1,len(p)):children.setdefault(p[:i],set()).add(p[i])
    kind_example=dict(zip(('null','boolean','number','string','array','object'),_json_kind_examples()))
    def objects(owner):
        members={}
        groups=[]
        for node in hints.get(owner,[]):
            op,args=node['op'],node['args']
            if op=='json-keys-equal' and len(args)==2 and json_time.literal_key_set(args[1].get('literal')):
                group=tuple(sorted(args[1]['literal']));groups.append(group)
                for key in group:members.setdefault(key,[])
            elif op in ('json-has-member','json-member-kind-is','json-member-equals') and len(args)>=2 and type(args[1].get('literal')) is str:
                values=members.setdefault(args[1]['literal'],[])
                if op=='json-member-kind-is' and len(args)==3 and type(args[2].get('literal')) is str and args[2]['literal'] in kind_example:
                    values.append(kind_example[args[2]['literal']])
                if op=='json-member-equals' and len(args)==3 and 'literal' in args[2]:values.append(args[2]['literal'])
        for key in sorted(children.get(owner,())):
            members[key]=objects((*owner,key))[:32]+members.get(key,[])
        groups.extend([tuple(sorted(members)),*((key,) for key in sorted(members))])
        rows=[]
        for group in dict.fromkeys(groups):
            options=[(members[k]+[None,'',False,0,[],{}])[:40] for k in group]
            # Vary all children together before bounded Cartesian expansion.
            rows.extend(dict(zip(group,(v[min(i,len(v)-1)] for v in options)))
                        for i in range(min(32,max(map(len,options),default=1))))
            rows.extend(dict(zip(group,v)) for v in itertools.islice(itertools.product(*options),32))
            if len(rows)>=256:break
        unique={}
        for row in rows:unique.setdefault(types._signature(row),row)
        return list(unique.values())[:256]
    return list(itertools.islice((v for root in sorted({p[:1] for p in nested}) for v in objects(root)),256))


def candidates(domain, clauses, definitions=None):
    """Finite search palette only: every value is checked against its Domain."""
    # Inspect each reachable definition once for concrete search candidates.
    # This does not inline a definition in the logical proof or assume that
    # different calls have related truth values.
    clauses=list(clauses)
    definitions=definitions or {}
    nested_json=_nested_json_witnesses(clauses,definitions)
    seen=set()
    for clause in clauses:
        for node in nodes(clause):
            name=node.get('name') if node.get('op')=='call' else None
            if name in definitions and name not in seen:
                seen.add(name)
                definition=definitions[name]
                clauses.append(definition['body'])
                if 'precondition' in definition:clauses.append(definition['precondition'])
    constants = [n['literal'] for c in clauses for n in nodes(c)
                 if 'literal' in n and type(n['literal']) is int]
    from catlib import semantic_radix as radix
    from catlib import semantic_lexical
    lexical=[]
    unit_sets=[]
    view_shapes={}
    view_examples=[]
    for clause in clauses:
        for n in nodes(clause):
            if n.get('op')=='json-view' and len(view_shapes)<32:
                from catlib import semantic_standard
                args=n.get('args',[])
                if semantic_standard.signature('json-view',args) is not None:
                    text=args[0]['literal']
                    view_shapes.setdefault(text,types.parse(text))
            if n.get('op') in ('eq','ne') and len(n.get('args',[]))==2:
                lexical.extend(a['literal'] for a in n['args'] if type(a.get('literal')) is str)
            if n.get('op')=='utf16-all-in' and len(n.get('args',[]))==2 and types.utf16_alphabet(n['args'][1].get('literal')):
                unit_sets.append(n['args'][1]['literal'])
            if n.get('op')=='utf16-trim' and len(n.get('args',[]))==3:
                unit_sets.extend(a['literal'] for a in n['args'][1:] if types.utf16_alphabet(a.get('literal')))
            if n.get('op')=='ecma-regex-test':
                p=semantic_lexical.expression_profile(n.get('args',[]))
                if p is not None:lexical.extend(semantic_lexical.witnesses(p))
            if n.get('op')=='radix-match':
                p=radix.profile('radix-match',n.get('args',[]))
                if p is not None:lexical.extend((radix.encode(p,0),radix.encode(p,radix.maximum(p))))
    # Prioritize candidates from literal member comparisons and proved lexical
    # call bodies. Member names are search hints only: they do not assert
    # equality of distinct carriers or participate in the universal proof.
    preferred={}
    def member_key(term):
        args=term.get('args',[])
        if term.get('op') in ('member','record-get') and len(args)==2 and set(args[1])=={'literal'} and type(args[1]['literal']) is str:
            return args[1]['literal']
        return None
    for clause in clauses:
        for n in nodes(clause):
            args=n.get('args',[])
            if n.get('op') in ('eq','ne') and len(args)==2:
                for term,other in (args,args[::-1]):
                    key=member_key(term)
                    if key is not None and set(other)=={'literal'}:
                        preferred.setdefault(key,[]).append(other['literal'])
            if n.get('op')=='call' and len(args)==1:
                key=member_key(args[0]);definition=definitions.get(n.get('name'),{})
                body=definition.get('body',{});condition=definition.get('precondition',body)
                if key is not None and condition.get('op')=='ecma-regex-test':
                    grammar=semantic_lexical.expression_profile(condition.get('args',[]))
                    if grammar is not None:
                        values=semantic_lexical.witnesses(grammar)
                        preferred.setdefault(key,[]).extend(values)
                        if body.get('op')=='ascii-lower':
                            preferred[key].extend(semantic_lexical.ascii_lower(v) for v in values)
    def record_member_palette(f, depth):
        values=palette(f['domain'],depth)
        if f['id'] in preferred:
            ordered=[v for v in [*preferred[f['id']],*values] if types.contains(f['domain'],v)]
            seen=set();values=[]
            for v in ordered:
                sig=types._signature(v)
                if sig not in seen:seen.add(sig);values.append(v)
        if f['domain'].get('type')=='json':
            predicates=[n for c in clauses for n in nodes(c)
                        if n.get('op') in ('json-member-kind-is','json-member-equals')
                        and len(n.get('args',[]))==3 and n['args'][1].get('literal')==f['id']]
            # Literal values are witnesses only, and membership is checked.
            if predicates:
                examples=_json_member_examples(predicates)
                literals=[n['args'][2]['literal'] for n in predicates if n['op']=='json-member-equals']
                values=[v for v in [*literals,*examples,*values] if types.contains(f['domain'],v)]
        return values

    def populated_score(value):
        # Prefer a small concrete value with no empty nested collections.
        # This is a search ordering only; it supplies no universal facts.
        if isinstance(value,list):
            if not value:return (1,0)
            scores=[populated_score(v) for v in value]
            return (sum(x for x,_ in scores),len(value)+sum(y for _,y in scores))
        if isinstance(value,dict):
            scores=[populated_score(v) for v in value.values()]
            return (sum(x for x,_ in scores),sum(y for _,y in scores))
        return (0,0)

    def palette(d, depth=0):
        if depth > 8:
            return []
        t = d['type']
        if t == 'reference':
            return palette(d['of'], depth+1) if d.get('resolved') else []
        if t == 'integer':
            raw = [0, 1, -1, d.get('min'), d.get('max')]
            raw += [n+k for n in constants[:32] for k in (0, 1, -1)]
        elif t == 'rational':
            raw = [Fraction(n) for n in [0, 1, -1, *constants[:32]]]
        elif t == 'real':
            raw = [0, 1, -1, d.get('min'), d.get('max'), *constants[:32]]
        elif t == 'json':
            # Existential witnesses only. All requested top-level keys get a
            # legal missing/present witness, plus bounded combinations.
            predicates=[n for c in clauses for n in nodes(c) if n.get('op') in ('json-has-member','json-member-kind-is','json-member-equals')
                        and len(n.get('args',[])) >= 2 and type(n['args'][1].get('literal')) is str]
            exact_sets=[n['args'][1]['literal'] for c in clauses for n in nodes(c)
                        if n.get('op')=='json-keys-equal' and len(n.get('args',[]))==2
                        and json_time.literal_key_set(n['args'][1].get('literal'))]
            keys=sorted({n['args'][1]['literal'] for n in predicates}|{k for group in exact_sets for k in group})
            examples=_json_member_examples(predicates)
            raw=[*_json_kind_examples(),*view_examples,*nested_json]
            raw.extend({k:v} for k in keys for v in examples)
            strings=palette({'type':'string'},depth+1)
            raw.extend({k:v} for k in keys for v in strings)
            if exact_sets:
                fresh=''
                while fresh in keys:fresh+='x'
                for group in exact_sets:
                    # Exact and extra-key witnesses, including an empty
                    # declared key set. Values are search hints, not proof.
                    for value in examples:
                        row=dict.fromkeys(group,value)
                        raw.extend((row,{**row,fresh:None}))
            if keys:
                raw.append(dict.fromkeys(keys,None))
                absent=object()
                raw.extend({k:v for k,v in zip(keys,vs) if v is not absent}
                           for vs in itertools.islice(itertools.product([absent,*examples],repeat=len(keys)),256))
        elif t == 'instant':
            raw = [json_time.InstantValue(Fraction(n)) for n in (0, 1, -1)]
        elif t == 'set':
            # Every in-domain element is a legal singleton; no ordering or
            # completeness assumption is made about the Set's carrier.
            raw = [[], *([v] for v in palette(d['element'],depth+1))]
        elif t == 'sequence':
            elements = palette(d['element'], depth+1)[:12]
            raw = [[]]
            # Keep different lengths and structurally diverse witnesses near
            # the front: a parent record deliberately limits each child palette.
            # Search limits do not restrict the declared sequence Domain.
            if elements:
                for length in range(1, 5):
                    raw.append([elements[0]]*length)
                    if length>1 and len(elements)>=length:
                        raw.append(elements[:length])
            element_domain=d['element']
            while element_domain.get('type')=='reference' and element_domain.get('resolved'):
                element_domain=element_domain['of']
            if element_domain.get('type')=='record':
                # Preserve the length strata above, then expose alternative
                # single rows before larger windows consume the budget.
                raw.extend([v] for v in elements[1:5])
            if elements and element_domain.get('type')=='integer':
                # Both orientations expose nontrivial ordered scalar pairs.
                for v in elements[1:5]:
                    raw.extend(([elements[0],v],[v,elements[0]]))
            # Windows of distinct values expose alternative content at the
            # same length, including disjoint witnesses for two collections.
            # This is only a finite existential search palette.
            for offset in range(1, min(8,len(elements)-2)):
                raw.append(elements[offset:offset+3])
            for length in range(1, 5):
                raw.extend([v]*length for v in elements)
                # Diverse tuples, including permutations of a shared palette.
                raw.extend(map(list, itertools.islice(itertools.product(elements[:4], repeat=length), 32)))
        elif t == 'record' and d.get('resolved'):
            keys = [f['id'] for f in d['fields'] if f['presence'] == 'required']
            if any(f['presence'] == 'undefined' for f in d['fields']):
                return []
            required=[f for f in d['fields'] if f['presence']=='required']
            def child_limit(domain):
                while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
                return 16 if domain.get('type')=='sequence' else 8
            palettes = [record_member_palette(f, depth+1) for f in required]
            parts = [p[:child_limit(f['domain'])] for f,p in zip(required,palettes)]
            raw = []
            if all(parts):
                base = [part[0] for part in parts]
                raw.append(dict(zip(keys, base)))
                populated=[min(p,key=populated_score) for p in palettes]
                if not types.same(base,populated):raw.append(dict(zip(keys,populated)))
                for j in range(1, max(map(len, parts), default=0)):
                    for i, part in enumerate(parts):
                        if j < len(part):
                            row = list(base); row[i] = part[j]
                            raw.append(dict(zip(keys, row)))
                # Correlated choices across required members are needed for
                # concrete reachability; a fixed lexicographic prefix can
                # exhaust its budget before both collections vary.
                for j in range(1,max(map(len,parts),default=0)):
                    raw.append(dict(zip(keys,[part[min(j,len(part)-1)] for part in parts])))
                import math
                # Fully explore small record combinations (not the input
                # Domain); preserve the bounded prefix for larger palettes.
                count=math.prod(map(len,parts))
                if count<=4096:
                    indices=itertools.product(*(range(len(part)) for part in parts))
                    for row in sorted(indices,key=lambda v:(sum(v),max(v,default=0),v)):
                        raw.append(dict(zip(keys,[part[j] for part,j in zip(parts,row)])))
                else:
                    raw.extend(dict(zip(keys,row)) for row in itertools.islice(itertools.product(*parts),256))
            # Optional member absence and actual legal present witnesses are
            # distinct. Only used for existential search, not truth coverage.
            base_rows=list(raw)
            for f in d['fields']:
                if f['presence']=='optional':
                    for row in base_rows[:16]:
                        for value in record_member_palette(f,depth+1)[:16 if f['domain'].get('type')=='json' else 4]:
                            raw.append({**row,f['id']:value})
        elif t == 'union':
            raw = [v for child in d['variants'] for v in palette(child, depth+1)]
        elif t == 'nullable':
            raw = [None, *palette(d['of'], depth+1)]
        elif t == 'string':
            raw = ['', *lexical, '0', 'a']
            if unit_sets:
                # Real nonempty witnesses for blank-like predicates, plus
                # length-boundary witnesses. Search limits are not Domain limits.
                valid=[''.join(chr(v) for v in dict.fromkeys(units) if not 0xd800<=v<=0xdfff)
                       for units in unit_sets]
                raw=[*(s for s in valid if 0<len(s)<=4096),'\u0085','\u001c','\u180e','\u200b',*raw]
            if unit_sets or any(n.get('op')=='utf16-length' for c in clauses for n in nodes(c)):
                # Witnesses for the actual UTF-16 cut, never a universal partition.
                lengths=sorted({n+k for n in constants[:32] for k in (-1,0,1) if 0<=n+k<=4096})
                raw.extend('a'*length for length in lengths)

        elif t == 'bytes':
            raw = [[], [0], [1]]
        else:
            raw = types.finite_values(d, max_values=128) or []
        out=[];seen=set()
        for value in raw:
            if not types.contains(d,value):continue
            # Same signature contract as types.same; avoid quadratic
            # duplicate work on bounded multi-coordinate candidate palettes.
            signature=types._signature(value)
            if signature not in seen:
                seen.add(signature);out.append(value)
        return out
    try:
        # Construct hints once, before enabling them in the JSON palette.
        # A view may itself contain JSON leaves. They must not recursively
        # request further views. No hit is assumed until the original Guard
        # has evaluated successfully on a legal concrete input.
        if view_shapes and types._has_domain(domain,{'json'}):
            examples=[palette(shape)[:32] for shape in view_shapes.values()]
            view_examples.extend(itertools.islice(
                (x for row in itertools.zip_longest(*examples,fillvalue=types.MISSING)
                 for x in row if x is not types.MISSING),256))
        return palette(domain)
    except (ValueError, TypeError, KeyError, RecursionError):
        return []


def evaluated_facts(expr, truth, atom):
    """Facts common to every alternative of an established Boolean polarity."""
    op,args=expr.get('op'),expr.get('args',[])
    if op=='not' and len(args)==1:return evaluated_facts(args[0],not truth,atom)
    if op in ('and','or') and args:
        facts=[evaluated_facts(a,truth,atom) for a in args]
        return set().union(*facts) if (op=='and')==truth else set.intersection(*facts)
    return atom(expr,truth)


def present_refs(expr, truth, fields):
    """Optional input coordinates known present after an evaluated Boolean."""
    def atom(node,polarity):
        op,args=node.get('op'),node.get('args',[])
        if ((op=='is-present' and polarity) or (op=='is-missing' and not polarity)) and len(args)==1 and set(args[0])=={'ref'}:
            ref=args[0]['ref']; f=fields.get(ref,{})
            if f.get('role')=='input' and f.get('presence')=='optional':return {ref}
        return set()
    return evaluated_facts(expr,truth,atom)


def present_members(expr, truth):
    """Only direct member tests common to every path of this polarity."""
    def atom(node, polarity):
        args=node.get('args', [])
        if polarity and node.get('op')=='is-present' and len(args)==1 and args[0].get('op')=='record-get':
            parts=args[0].get('args', [])
            if len(parts)==2 and set(parts[0])=={'ref'} and set(parts[1])=={'literal'} and type(parts[1]['literal']) is str:
                return {(parts[0]['ref'],parts[1]['literal'])}
        return set()
    return evaluated_facts(expr,truth,atom)


def json_member_facts(expr, truth, fields):
    """Kind evidence for the exact raw JSON coordinate/member, not a closed record."""
    def atom(node,polarity):
        op,args=node.get('op'),node.get('args',[])
        if polarity and op=='json-keys-equal' and len(args)==2 and set(args[0])=={'ref'} and set(args[1])=={'literal'} and json_time.literal_key_set(args[1]['literal']):
            f=fields.get(args[0]['ref'],{})
            if f.get('role') in ('input','observation') and f.get('domain',{}).get('type')=='json':
                return {(args[0]['ref'],key,'value') for key in args[1]['literal']}
            return set()
        if not polarity or op not in ('json-has-member','json-member-kind-is') or len(args)!=(3 if op=='json-member-kind-is' else 2):return set()
        if set(args[0])!={'ref'} or set(args[1])!={'literal'} or type(args[1]['literal']) is not str:return set()
        f=fields.get(args[0]['ref'],{})
        if f.get('role') not in ('input','observation') or f.get('domain',{}).get('type')!='json':return set()
        if op=='json-member-kind-is' and (set(args[2])!={'literal'} or args[2]['literal'] not in json_time.JSON_KINDS):return set()
        return {(args[0]['ref'],args[1]['literal'],args[2]['literal'] if op=='json-member-kind-is' else 'value')}
    return evaluated_facts(expr,truth,atom)


def _literal_projection_path(term,fields):
    path=[];cursor=term
    while cursor.get('op')=='record-get':
        parts=cursor.get('args',[])
        if len(parts)!=2 or set(parts[1])!={'literal'} or type(parts[1]['literal']) is not str:return None
        path.append(parts[1]['literal']);cursor=parts[0]
    if path and set(cursor)=={'ref'} and cursor['ref'] in fields:
        return cursor['ref'],tuple(reversed(path))
    return None


def nonnull_projection_facts(expr, truth, fields):
    """Exact literal member paths established nonnull by an evaluated predicate."""
    def atom(node,polarity):
        op,args=node.get('op'),node.get('args',[])
        if not ((op=='ne' and polarity) or (op=='eq' and not polarity)) or len(args)!=2:return set()
        for term,constant in (args,args[::-1]):
            if constant=={'literal':None}:
                path=_literal_projection_path(term,fields)
                if path is not None:return {path}
        return set()
    return evaluated_facts(expr,truth,atom)


def projection_known_nonnull(term,fields):
    path=_literal_projection_path(term,fields)
    return path is not None and path[1] in fields[path[0]].get('_proof_nonnull_projections',())


def present_scope(fields, premise, truth=True):
    present=present_refs(premise or {},truth,fields)
    members=json_member_facts(premise or {},truth,fields)
    nonnull=nonnull_projection_facts(premise or {},truth,fields)
    if not present and not members and not nonnull:return fields
    scope={**fields,**{ref:{**fields[ref],'presence':'required'} for ref in present}}
    for ref,key,kind in sorted(members):
        f=scope[ref];facts=set(f.get('_proof_json_members',()))
        facts.add((key,kind));scope[ref]={**f,'_proof_json_members':tuple(sorted(facts))}
    for ref,path in sorted(nonnull):
        f=scope[ref];facts=set(f.get('_proof_nonnull_projections',()))
        facts.add(path);scope[ref]={**f,'_proof_nonnull_projections':tuple(sorted(facts))}
    return scope


def guarded_presence_reads(expr,fields):
    """Admission inventory for abstraction: all actual reads have Presence.

    Separate from typing/totality. Direct Presence tests inspect states;
    ordinary call arguments and member parents are still value reads.
    """
    if set(expr)=={'ref'}:
        return fields.get(expr['ref'],{}).get('presence','required')=='required'
    op,args=expr.get('op'),expr.get('args',[])
    if op in ('is-present','is-missing','is-undefined') and len(args)==1 and set(args[0])=={'ref'}:
        return fields.get(args[0]['ref'],{}).get('role')=='input'
    if op=='if-value' and len(args)==4:
        return (guarded_presence_reads(args[1],fields)
                and guarded_presence_reads(args[2],present_scope(fields,args[1],True))
                and guarded_presence_reads(args[3],present_scope(fields,args[1],False)))
    if op in ('and','or'):
        scope=fields
        for arg in args:
            if not guarded_presence_reads(arg,scope):return False
            scope=present_scope(scope,arg,op=='and')
        return True
    return all(guarded_presence_reads(a,fields) for a in args)


def presence_only(name, clauses):
    """Conservative direct Presence-use inventory; never assume opaque calls."""
    def check(node):
        if node.get('op')=='call':return False
        if node.get('op') in ('is-missing','is-present','is-undefined') and node.get('args')==[{'ref':name}]:return True
        return node.get('ref')!=name and all(check(a) for a in node.get('args',[]))
    return all(check(c) for c in clauses)


def field_candidates(field, clauses, definitions=None):
    """Legal concrete values for the exact admitted Presence states."""
    pr=field.get('presence','required')
    if pr=='required':return candidates(field['domain'],clauses,definitions)
    if pr=='absent':return [types.MISSING]
    if pr=='undefined':return [types.UNDEFINED]
    if pr=='optional':
        values=candidates(field['domain'],clauses,definitions)
        return [types.MISSING,*(values[:1] if field.get('id') and presence_only(field['id'],clauses) else values)] if values else []
    return []


def direct_presence_predicate(expr,fields):
    args=expr.get('args',[])
    return (expr.get('op') in ('is-missing','is-present','is-undefined') and len(args)==1
            and set(args[0])=={'ref'} and fields.get(args[0]['ref'],{}).get('role')=='input')


def direct_nullable_comparison(expr,fields):
    args=expr.get('args',[])
    if expr.get('op') not in ('eq','ne') or len(args)!=2:return False
    for term,constant in (args,args[::-1]):
        if set(term)!={'ref'} or constant!={'literal':None}:continue
        f=fields.get(term['ref'],{})
        d=f.get('domain',{})
        if f.get('role') in ('input','state','observation') and f.get('presence','required')=='required' and d.get('type')=='nullable':return True
    return False


def _presence_atom_profiles(atoms,fields):
    grouped={}
    for key,i in atoms.items():
        expr=json.loads(key)
        if direct_presence_predicate(expr,fields):
            name=expr['args'][0]['ref'];grouped.setdefault(name,[]).append((i,expr['op']))
    profiles=[]
    for name,tests in grouped.items():
        pr=fields[name].get('presence','required')
        kinds={'required':['is-present'],'optional':['is-missing','is-present'],
               'absent':['is-missing'],'undefined':['is-undefined']}.get(pr)
        if kinds is not None:
            profiles.append(([i for i,_ in tests],{tuple(op==kind for _,op in tests) for kind in kinds}))
    return profiles


def _finite_atom_profiles(atoms,fields):
    """Exact profiles for independent finite scalar coordinates.

    Restrict only atoms which read one resolved, required direct scalar or
    required member and compare it to a literal. Correlations with other
    coordinates/opaque atoms remain overapproximated.
    """
    def resolve(d):
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
        return d
    def domain(term):
        if set(term)=={'ref'}:
            f=fields.get(term['ref'],{})
            if f.get('presence','required')!='required':return None
            return resolve(f.get('domain',{}))
        tag=types.direct_record_tag_domain(term,fields)
        if tag is not None:return tag
        if term.get('op')!='member':return None
        args=term.get('args',[])
        if len(args)!=2 or set(args[0])!={'ref'} or set(args[1])!={'literal'}:return None
        parent=fields.get(args[0]['ref'],{})
        if parent.get('role')!='input' or parent.get('presence','required')!='required':return None
        shape=resolve(parent.get('domain',{}))
        if shape.get('type')!='record' or not shape.get('resolved'):return None
        matches=[m for m in shape['fields'] if m['id']==args[1]['literal'] and m['presence']=='required']
        return resolve(matches[0]['domain']) if len(matches)==1 else None
    groups={}
    for key,index in atoms.items():
        node=json.loads(key);op,args=node.get('op'),node.get('args',[])
        if op not in ('eq','ne') or len(args)!=2:continue
        for term,constant in (args,args[::-1]):
            if set(constant)!={'literal'} or type(constant['literal']) not in (str,int,float,bool,type(None)):continue
            d=domain(term)
            if not d or d.get('type') not in ('enum','boolean','integer'):continue
            vals=types.finite_values(d,max_values=128)
            if not vals or any(type(v) not in (str,int,float,bool,type(None)) for v in vals):continue
            coordinate=json.dumps(term,sort_keys=True,separators=(',',':'),ensure_ascii=False)
            group=groups.setdefault(coordinate,(vals,[]))
            group[1].append((index,op,constant['literal']))
            break
    profiles=[]
    for values,comparisons in groups.values():
        indices=[i for i,_,_ in comparisons]
        possible={tuple((type(v) is type(c) and types.same(v,c))==(op=='eq')
                        for _,op,c in comparisons) for v in values}
        profiles.append((indices,possible))
    # Correlate literal string comparisons of required finite members of
    # the *same* tagged record. Each arm supplies its own member domain;
    # unavailable or nonfinite projections retain every Boolean assignment.
    # In a short-circuited total clause these undefined atoms are immaterial.
    tagged={}
    for key,index in atoms.items():
        node=json.loads(key);op,args=node.get('op'),node.get('args',[])
        if op not in ('eq','ne') or len(args)!=2:continue
        for term,constant in (args,args[::-1]):
            if set(constant)!={'literal'} or type(constant['literal']) is not str:continue
            operands=term.get('args',[])
            if term.get('op')!='record-get' or len(operands)!=2:continue
            base,member=operands
            if set(base)!={'ref'} or set(member)!={'literal'} or type(member['literal']) is not str:continue
            field=fields.get(base['ref'],{})
            if field.get('role') not in ('input','observation') or field.get('presence','required')!='required':continue
            shape=resolve(field.get('domain',{}))
            if not types.tagged_record_discriminators(shape):continue
            tagged.setdefault(base['ref'],(shape,[]))[1].append((index,member['literal'],op,constant['literal']))
            break
    for shape,comparisons in tagged.values():
        if len(comparisons)>16:continue
        indices=[i for i,_,_,_ in comparisons];possible=set()
        for variant in shape['variants']:
            members={f['id']:f for f in resolve(variant)['fields']}
            by_member={}
            for j,(_,member,op,literal) in enumerate(comparisons):
                by_member.setdefault(member,[]).append((j,op,literal))
            parts=[]
            for member,tests in by_member.items():
                f=members.get(member,{})
                d=resolve(f.get('domain',{}))
                if f.get('presence')=='required' and d.get('type')=='enum' and all(type(v) is str for v in d['values']):
                    choices={tuple(types.same(v,literal)==(op=='eq') for _,op,literal in tests) for v in d['values']}
                else:choices=itertools.product((False,True),repeat=len(tests))
                parts.append([tuple((j,value) for (j,_,_),value in zip(tests,choice)) for choice in choices])
            for choice in itertools.product(*parts):
                row=[False]*len(indices)
                for part in choice:
                    for j,value in part:row[j]=value
                possible.add(tuple(row))
        profiles.append((indices,possible))
    return profiles


def _length_comparison(node):
    """One exact comparison of length with an integer literal."""
    op, args = node.get('op'), node.get('args', [])
    reverse = {'eq':'eq','ne':'ne','lt':'gt','le':'ge','gt':'lt','ge':'le'}
    if op not in reverse or len(args) != 2:return None
    left, right = args
    if set(left) == {'literal'}:
        left, right = right, left
        op = reverse[op]
    if (set(left) != {'op','args'} or left['op'] != 'length' or len(left['args']) != 1
            or set(right) != {'literal'} or type(right['literal']) is not int):return None
    return left['args'][0], op, right['literal']


def _length_atom_profiles(atoms, fields, definitions, total):
    """Unbounded nonnegative lengths, plus proved typed conjunct implications.

    Only unconditionally total atoms are correlated. A true total typed
    predicate implies a length comparison explicitly conjoined in its body,
    on the identical substituted carrier. False supplies no information.
    """
    from catlib import typed_domain_rule as rules
    import operator
    compare = {'eq':operator.eq,'ne':operator.ne,'lt':operator.lt,
               'le':operator.le,'gt':operator.gt,'ge':operator.ge}
    def identity(node):return json.dumps(node,sort_keys=True,separators=(',',':'),ensure_ascii=False)
    def cells(tests):
        # Every nonnegative integer lies in a cell with the same comparison
        # truth values as one of these representatives. No length cap.
        return {0,*(max(0,n+d) for _,_,n in tests for d in (-1,0,1))}
    groups={};calls=[]
    for key,index in atoms.items():
        node=json.loads(key);item=_length_comparison(node)
        if item is not None and total(node,fields,{'literal':True}):
            source,op,n=item
            groups.setdefault(identity(source),[]).append((index,op,n))
        elif node.get('op')=='call':calls.append((index,node))
    profiles=[]
    for tests in groups.values():
        profiles.append(([i for i,_,_ in tests],{tuple(compare[op](v,n) for _,op,n in tests) for v in cells(tests)}))
    for index,call in calls:
        definition=definitions.get(call.get('name'),{})
        if (not rules.is_typed(definition) or 'precondition' in definition
                or definition.get('result_domain')!={'type':'boolean'}):continue
        names=definition['params'];args=call.get('args',[])
        if len(names)!=len(args):continue
        bindings=dict(zip(('param.'+name for name in names),args))
        proved=False
        for conjunct in rules._conjuncts(definition['body']):
            item=_length_comparison(conjunct)
            if item is None:continue
            source,op,n=item
            if set(source)!={'ref'} or source['ref'] not in bindings:continue
            tests=groups.get(identity(bindings[source['ref']]))
            if not tests:continue
            if not proved:
                if not total(call,fields,{'literal':True}):break
                proved=True
            possible=set()
            for v in cells([*tests,(index,op,n)]):
                row=tuple(compare[o](v,k) for _,o,k in tests)
                possible.add((False,*row))
                if compare[op](v,n):possible.add((True,*row))
            profiles.append(([index,*[i for i,_,_ in tests]],possible))
    return profiles


def _json_atom_profiles(atoms, fields):
    """Exact shape quotient, not a sample of arbitrary JSON values.

    For one required JSON coordinate and a literal key, the complete partition
    is six root kinds (object only for json-object), with object refined into
    absent or one of six member kinds, refined by each compared scalar literal
    and a residual number/string class. Other members, size and nesting cannot
    change these predicates. Per-key profiles share root atoms; leaving
    cross-key correlations otherwise unconstrained is sound.
    """
    grouped = {}
    for key,index in atoms.items():
        node=json.loads(key)
        # Totality and guarded reads are established before abstraction.
        # An optional coordinate's evaluated shape atoms see a present
        # carrier; at a missing cut they are skipped and may take any
        # consistent hypothetical present-carrier profile.
        args=node.get('args',[])
        ref=args[0].get('ref') if args else None
        f=fields.get(ref,{})
        scope=({**fields,ref:{**f,'presence':'required'}} if f.get('role')=='input' and f.get('presence')=='optional' else fields)
        if not types.direct_json_shape(node,scope):continue
        grouped.setdefault(ref,[]).append((index,node))
    profiles=[]
    for ref, entries in grouped.items():
        roots=[(i,n) for i,n in entries if n['op']=='json-kind-is']
        exact=[(i,n) for i,n in entries if n['op']=='json-keys-equal']
        by_key={}
        for i,n in entries:
            if n['op'] not in ('json-kind-is','json-keys-equal'):
                by_key.setdefault(n['args'][1]['literal'],[]).append((i,n))
        sets={frozenset(n['args'][1]['literal']) for _,n in exact}
        fresh=''
        mentioned=set(by_key).union(*sets)
        while fresh in mentioned:fresh+='x'
        for key,members in (by_key.items() if by_key else [(None,[])]):
            # All other object key sets are indistinguishable to the exact
            # equality predicates; use a fresh key outside every literal set.
            # Within each class, the one observed member is absent/present
            # with its full existing kind/scalar-literal quotient.
            cells=_json_kind_examples() if fields[ref]['domain'].get('root')=='value' else [{}]
            if not exact:
                if key is not None:cells.extend({key:v} for v in _json_member_examples([n for _,n in members]))
            else:
                for keys in [*sets,frozenset((fresh,))]:
                    base=dict.fromkeys(keys,None)
                    cells.append(base)
                    if key is not None and (key in keys or keys==frozenset((fresh,))):
                        cells.extend({**base,key:v} for v in _json_member_examples([n for _,n in members]))
            selected=roots+exact+members
            possible={tuple(json_time.json_shape_predicate(n['op'],[v,*[a['literal'] for a in n['args'][1:]]])
                            for _,n in selected) for v in cells}
            profiles.append(([i for i,_ in selected],possible))
    return profiles


def _definition_partition(clauses, constraint_count, definitions, *, fields=None, total=None):
    """Exact structural identity of pure calls and their expanded expressions.

    The caller must already have independently proved every complete clause
    total, including the argument Domains and partial call preconditions.
    This proof-only graph preserves binder scope and operand order. It neither
    rewrites Source nor evaluates a call outside its declared precondition.
    """
    from catlib import typed_domain_rule as rules
    table, graph, expanded = {}, [], {}
    def intern(key):
        if key not in table:
            table[key]=len(graph);graph.append(key)
        return table[key]
    def key(node, parameters, locals_, depth, active):
        if set(node)=={'literal'}:
            return intern(('literal',json.dumps(node['literal'],sort_keys=True,separators=(',',':'),ensure_ascii=False)))
        if set(node)=={'ref'}:
            ref=node['ref']
            if ref.startswith('param.'):
                return parameters[ref]
            if ref.startswith('local.'):
                return locals_[ref]
            return intern(('ref',ref))
        op,args=node.get('op'),node.get('args',[])
        if op=='call':
            name=node['name'];definition=definitions.get(name,{})
            if not rules.is_typed(definition):raise ValueError('untyped expansion')
            rules.signature(definition)
            if name in active or len(args)!=len(definition['params']):raise ValueError('invalid expansion')
            values=tuple(key(a,parameters,locals_,depth,active) for a in args)
            invocation=(name,values,depth)
            if invocation not in expanded:
                bound=dict(zip(('param.'+p for p in definition['params']),values))
                expanded[invocation]=key(definition['body'],bound,{},depth,active|{name})
            return expanded[invocation]
        if set(node)!={'op','args'}:raise ValueError('unsupported expansion node')
        from catlib.semantic_collection_relation import projection_split
        split=projection_split(node)
        if split is not None:
            name=args[split];local='local.'+name['literal']
            if local in locals_:raise ValueError('binder collision')
            outer=tuple(key(a,parameters,locals_,depth,active) for a in args[:split])
            carrier_key=key(args[split+1],parameters,locals_,depth,active)
            scoped={**locals_,local:intern(('bound',depth))}
            projected=key(args[-1],parameters,scoped,depth+1,active)
            if op=='ordered-permutation':
                candidate,source,_,keys=outer
                if graph[candidate]==('projected-order','stable-sort-by',depth,(source,keys),carrier_key,projected):
                    return intern(('literal','true'))
            return intern(('projected-order',op,depth,outer,carrier_key,projected))
        if op=='fold-sequence':
            source,carrier,seed,state,a,b,body=args
            names=['local.'+a['literal'],'local.'+b['literal']]
            if names[0]==names[1] or any(n in locals_ for n in names):raise ValueError('fold binder collision')
            outer=tuple(key(n,parameters,locals_,depth,active) for n in (source,carrier,seed,state))
            scoped={**locals_,**{n:intern(('bound',depth,i)) for i,n in enumerate(names)}}
            return intern(('fold-sequence',depth,outer,key(body,parameters,scoped,depth+1,active)))
        if op in rules.BINDERS:
            source,name=args[:2];local='local.'+name['literal']
            if local in locals_:raise ValueError('binder collision')
            outer=[key(source,parameters,locals_,depth,active)]
            tail=args[2:]
            if op=='sum-indices':
                outer.append(key(tail[0],parameters,locals_,depth,active));tail=tail[1:]
            scoped={**locals_,local:intern(('bound',depth))}
            inner=tuple(key(a,parameters,scoped,depth+1,active) for a in tail)
            # Retain the binder level even if the body never reads its index.
            # A substituted argument is scoped where it was evaluated, not
            # captured by a binder introduced inside the called definition.
            return intern(('binder',op,depth,tuple(outer),inner))
        operands=tuple(key(a,parameters,locals_,depth,active) for a in args)
        # A total stable sort is an ordered permutation of the same input.
        # The graph preserves lexical identity even across typed definitions;
        # the callers prove argument Domains and totality before this theorem.
        if op=='ordered-permutation' and len(operands)==4:
            candidate,source,carrier,keys=operands
            if graph[candidate]==('op','stable-sort-by',(source,keys)):
                return intern(('literal','true'))
        return intern(('op',op,operands))
    roots=[key(c,{}, {},0,frozenset()) for c in clauses]
    atoms={}
    def formula(i):
        node=graph[i]
        if node in (('literal','true'),('literal','false')):return ('constant',node[1]=='true')
        if node[0]=='op' and node[1] in ('and','or','not'):
            return (node[1],tuple(formula(x) for x in node[2]))
        if i not in atoms:atoms[i]=len(atoms)
        return ('atom',atoms[i])
    forms=[formula(r) for r in roots]
    # Apply existing Source-coordinate profiles to the same truth assignment
    # as exact expansion. A raw predicate may expand to a compound formula,
    # so keep its formula rather than inventing a second independent atom.
    profiles=[];raw_forms=[]
    if fields is not None and total is not None:
        raw_atoms={}
        def collect(node):
            if node.get('op') in ('and','or','not'):
                for child in node['args']:collect(child)
            elif not (set(node)=={'literal'} and type(node['literal']) is bool):
                identity=json.dumps(node,sort_keys=True,separators=(',',':'),ensure_ascii=False)
                if identity not in raw_atoms:
                    raw_atoms[identity]=len(raw_forms)
                    raw_forms.append(formula(key(node,{}, {},0,frozenset())))
        for clause in clauses:collect(clause)
        profiles=(_finite_atom_profiles(raw_atoms,fields)+_json_atom_profiles(raw_atoms,fields)
                  +_length_atom_profiles(raw_atoms,fields,definitions,total))
    if len(atoms)>16:return None
    def truth(f,row):
        op,arg=f
        if op=='constant':return arg
        if op=='atom':return row[arg]
        if op=='not':return not truth(arg[0],row)
        if op=='and':return all(truth(x,row) for x in arg)
        return any(truth(x,row) for x in arg)
    for row in itertools.product((False,True),repeat=len(atoms)):
        if any(tuple(truth(raw_forms[i],row) for i in indices) not in possible for indices,possible in profiles):continue
        if all(truth(f,row) for f in forms[:constraint_count]) and sum(truth(f,row) for f in forms[constraint_count:])!=1:
            return None
    return len(atoms)


def prove(fields, constraints, rules, definitions, total, evaluate, blocked):
    """Return a receipt only for total predicates with sufficient real evidence.

    Caller independently reconstructs fields/constraints/rules and supplies its
    own typed totality checker. No Compiler receipt is an input to this proof.
    """
    clauses = [*constraints, *(r['when'] for r in rules)]
    # Totality and same-cut Presence of every evaluated value read are
    # independent admission obligations. A skipped atom is not evaluated.
    if any(f.get('role') not in ('input','state','observation') for f in fields.values()):return None
    if not all(guarded_presence_reads(c,fields) for c in clauses):return None
    def identity(node):
        return json.dumps(node, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    def boolean_children(node):
        return node.get('args',[]) if node.get('op') in ('not','and','or') else []
    counts={}
    def count(node):
        key=identity(node)
        counts[key]=counts.get(key,0)+1
        for child in boolean_children(node):count(child)
    for clause in clauses:count(clause)
    def abstraction(mode):
        atoms={}
        def formula(node):
            if set(node)=={'literal'} and type(node['literal']) is bool:
                return ('constant',node['literal'])
            op,args=node.get('op'),node.get('args',[])
            # Compose the existing unrestricted string-reference equality
            # fragment with other total predicates. Do not extend the admitted
            # proof domain to formatted strings, arithmetic or transformations.
            if (op=='ne' and len(args)==2 and
                    all(types.required_direct_string(a,fields) for a in args)):
                return ('not',(formula({'op':'eq','args':args}),))
            # Required integer or exact instant operands have complementary
            # order comparisons. No relation between different coordinates is assumed.
            if (op in ('ge','gt') and len(args)==2 and (types.direct_instant_order(node,fields) or types.direct_utf16_length_order(node,fields) or all(set(a)=={'ref'}
                    and fields.get(a['ref'],{}).get('domain',{}).get('type')=='integer' for a in args))):
                return ('not',(formula({'op':'lt' if op=='ge' else 'le','args':args}),))
            key=identity(node)
            if op in ('not','and','or'):
                if mode=='legacy':
                    expand=all(total(a,fields,{'literal':True}) for a in args)
                else:
                    # Every complete clause has already been proved total.
                    # For a concrete legal environment, give every evaluated
                    # atom its actual Boolean value and every unevaluated,
                    # potentially undefined atom an arbitrary Boolean value.
                    # Short circuit makes the latter irrelevant to the
                    # complete clause. Identical ASTs share the same value.
                    # Coarse mode additionally forgets correlations inside
                    # repeated compound predicates to limit the atom budget.
                    expand=not (mode=='shared' and op!='not' and counts[key]>1)
                if expand:return (op,tuple(formula(a) for a in args))
            if key not in atoms:atoms[key]=len(atoms)
            return ('atom',atoms[key])
        return atoms,[formula(c) for c in clauses]
    def truth(f, values):
        op, arg = f
        if op == 'constant': return arg
        if op == 'atom': return values[arg]
        if op == 'not': return not truth(arg[0], values)
        if op == 'and': return all(truth(x, values) for x in arg)
        return any(truth(x, values) for x in arg)
    try:
        if not rules or not all(total(c, fields, {'literal': True}) for c in clauses):
            return None
        selected=None
        closed=False
        for mode in ('legacy','shared','expanded'):
            atoms,forms=abstraction(mode)
            if len(atoms)>16:continue
            if selected is None:selected=atoms
            finite_profiles=(_finite_atom_profiles(atoms,fields)+_presence_atom_profiles(atoms,fields)+_json_atom_profiles(atoms,fields)
                             +_length_atom_profiles(atoms,fields,definitions,total))
            exact=True
            for row in itertools.product((False,True),repeat=len(atoms)):
                if any(tuple(row[i] for i in indices) not in possible for indices,possible in finite_profiles):continue
                if all(truth(f,row) for f in forms[:len(constraints)]) and sum(truth(f,row) for f in forms[len(constraints):])!=1:
                    exact=False;break
            if exact:
                selected=atoms;closed=True;break
        atom_count=None
        if not closed:
            try:atom_count=_definition_partition(clauses,len(constraints),definitions,fields=fields,total=total)
            except (ValueError, TypeError, KeyError, RecursionError):pass
            closed=atom_count is not None
        if selected is None and not closed:return None
        if atom_count is None:atom_count=len(selected)
        names = sorted(fields)
        dimensions = [field_candidates(fields[n], clauses, definitions) for n in names]
        if not all(dimensions): return None
        visited = set()
        gaps, overlaps = [], []
        # This is existential search, not another finite partition.
        for row in itertools.islice(witness_rows(dimensions), LIMIT):
            env = dict(zip(names, row))
            if not all(evaluate(c, env, definitions) for c in constraints): continue
            hit = [r['id'] for r in rules if evaluate(r['when'], env, definitions)]
            visited.update(hit)
            if not hit and len(gaps) < 1: gaps.append(env)
            if len(hit) > 1 and len(overlaps) < 1: overlaps.append({'state':env, 'rules':hit})
            if visited == {r['id'] for r in rules} and (closed or gaps or overlaps): break
        # Missing witnesses are not proof of unreachability. Only emit exact
        # positive reachability receipts or verified concrete violations.
        if visited != {r['id'] for r in rules}: return None
        if not closed and not (gaps or overlaps): return None
        if closed and (gaps or overlaps): return None
        def transport(value):
            if value is types.MISSING:return {'$cat_presence':'missing'}
            if value is types.UNDEFINED:return {'$cat_presence':'undefined'}
            if type(value) is Fraction: return types.encode_rational(value)
            if type(value) is json_time.InstantValue: return json_time.encode_instant_transport(value)
            if isinstance(value, dict): return {k:transport(v) for k,v in value.items()}
            if isinstance(value, list): return [transport(v) for v in value]
            return value
        return {'result':'conflict' if overlaps else 'uncovered' if gaps else 'proved',
                'guard_refs':names, 'unreachable_rules':[], 'uncovered':transport(gaps), 'overlaps':transport(overlaps),
                'uncovered_count':None, 'overlap_count':None, 'proof_method':METHOD,
                'partition_fields':names, 'abstract_state_count':2**atom_count,
                'proof_scope':'local-total-predicate-logic-and-concrete-reachability-not-effect-or-implementation'}
    except (blocked, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return None
