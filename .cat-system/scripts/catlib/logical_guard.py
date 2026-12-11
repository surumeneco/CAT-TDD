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


def candidates(domain, clauses, definitions=None):
    """Finite search palette only: every value is checked against its Domain."""
    # Inspect each reachable definition once for concrete search candidates.
    # This does not inline a definition in the logical proof or assume that
    # different calls have related truth values.
    clauses=list(clauses)
    definitions=definitions or {}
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
    for clause in clauses:
        for n in nodes(clause):
            if n.get('op') in ('eq','ne') and len(n.get('args',[]))==2:
                lexical.extend(a['literal'] for a in n['args'] if type(a.get('literal')) is str)
            if n.get('op')=='utf16-all-in' and len(n.get('args',[]))==2 and types.utf16_alphabet(n['args'][1].get('literal')):
                unit_sets.append(n['args'][1]['literal'])
            if n.get('op')=='ecma-regex-test':
                p=semantic_lexical.expression_profile(n.get('args',[]))
                if p is not None:lexical.extend(semantic_lexical.witnesses(p))
            if n.get('op')=='radix-match':
                p=radix.profile('radix-match',n.get('args',[]))
                if p is not None:lexical.extend((radix.encode(p,0),radix.encode(p,radix.maximum(p))))
    def record_member_palette(f, depth):
        values=palette(f['domain'],depth)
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
            keys=sorted({n['args'][1]['literal'] for n in predicates})
            examples=_json_member_examples(predicates)
            raw=_json_kind_examples()
            raw.extend({k:v} for k in keys for v in examples)
            if keys:
                raw.append(dict.fromkeys(keys,None))
                absent=object()
                raw.extend({k:v for k,v in zip(keys,vs) if v is not absent}
                           for vs in itertools.islice(itertools.product([absent,*examples],repeat=len(keys)),256))
        elif t == 'instant':
            raw = [json_time.InstantValue(Fraction(n)) for n in (0, 1, -1)]
        elif t == 'set' and d['element'].get('type') in ('integer','string'):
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
            parts = [record_member_palette(f, depth+1)[:child_limit(f['domain'])] for f in required]
            raw = []
            if all(parts):
                base = [part[0] for part in parts]
                raw.append(dict(zip(keys, base)))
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
                # The literal length cut is UTF-16; these BMP witnesses have
                # precisely the requested length. Keep the palette bounded.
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
        return palette(domain)
    except (ValueError, TypeError, KeyError, RecursionError):
        return []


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
        if not types.direct_json_shape(node,fields):continue
        grouped.setdefault(node['args'][0]['ref'],[]).append((index,node))
    profiles=[]
    for ref, entries in grouped.items():
        roots=[(i,n) for i,n in entries if n['op']=='json-kind-is']
        by_key={}
        for i,n in entries:
            if n['op']!='json-kind-is':by_key.setdefault(n['args'][1]['literal'],[]).append((i,n))
        for key,members in (by_key.items() if by_key else [(None,[])]):
            # Closed JSON-compatible record carriers are objects. The JSON
            # object quotient overapproximates their declared member domains
            # and Presence; never narrow it using an unproved correlation.
            cells=_json_kind_examples() if fields[ref]['domain'].get('root')=='value' else [{}]
            if key is not None:cells.extend({key:v} for v in _json_member_examples([n for _,n in members]))
            selected=roots+members
            possible={tuple(json_time.json_shape_predicate(n['op'],[v,*[a['literal'] for a in n['args'][1:]]])
                            for _,n in selected) for v in cells}
            profiles.append(([i for i,_ in selected],possible))
    return profiles


def prove(fields, constraints, rules, definitions, total, evaluate, blocked):
    """Return a receipt only for total predicates with sufficient real evidence.

    Caller independently reconstructs fields/constraints/rules and supplies its
    own typed totality checker. No Compiler receipt is an input to this proof.
    """
    clauses = [*constraints, *(r['when'] for r in rules)]
    from catlib import typed_domain_rule
    if not any(n.get('op') in ('all-indices', 'any-indices', 'sum-indices', 'min-indices', 'max-indices', 'bytes-equal', 'radix-match', 'set-add')
               or types.direct_ecma_regex(n,fields) or types.direct_instant_order(n,fields) or types.direct_json_shape(n,fields) or types.direct_utf16_all_in(n,fields) or types.direct_record_tag_comparison(n,fields)
               or (n.get('op')=='call' and typed_domain_rule.is_typed(definitions.get(n.get('name'),{})))
               for c in clauses for n in nodes(c)):
        return None
    if any(f.get('presence', 'required') != 'required' or f.get('role') not in ('input', 'state', 'observation')
           for f in fields.values()):
        return None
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
            finite_profiles=_finite_atom_profiles(atoms,fields)+_json_atom_profiles(atoms,fields)
            exact=True
            for row in itertools.product((False,True),repeat=len(atoms)):
                if any(tuple(row[i] for i in indices) not in possible for indices,possible in finite_profiles):continue
                if all(truth(f,row) for f in forms[:len(constraints)]) and sum(truth(f,row) for f in forms[len(constraints):])!=1:
                    exact=False;break
            if exact:
                selected=atoms;closed=True;break
        if selected is None:return None
        atoms=selected
        names = sorted(fields)
        dimensions = [candidates(fields[n]['domain'], clauses, definitions) for n in names]
        if not all(dimensions): return None
        visited = set()
        gaps, overlaps = [], []
        # This is existential search, not another finite partition.
        for row in itertools.islice(itertools.product(*dimensions), LIMIT):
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
            if type(value) is Fraction: return types.encode_rational(value)
            if type(value) is json_time.InstantValue: return json_time.encode_instant_transport(value)
            if isinstance(value, dict): return {k:transport(v) for k,v in value.items()}
            if isinstance(value, list): return [transport(v) for v in value]
            return value
        return {'result':'conflict' if overlaps else 'uncovered' if gaps else 'proved',
                'guard_refs':names, 'unreachable_rules':[], 'uncovered':transport(gaps), 'overlaps':transport(overlaps),
                'uncovered_count':None, 'overlap_count':None, 'proof_method':METHOD,
                'partition_fields':names, 'abstract_state_count':2**len(atoms),
                'proof_scope':'local-total-predicate-logic-and-concrete-reachability-not-effect-or-implementation'}
    except (blocked, ValueError, TypeError, KeyError, RecursionError, OverflowError):
        return None
