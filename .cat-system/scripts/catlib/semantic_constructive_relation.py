"""Common constructive relation proof over exact, source-bound expressions.

The caller supplies its own value/predicate containment proof. The witness is
used only to establish existence, never to restrict the allowed result set.
"""
from catlib import typed_domain_rule as rules, semantic_types as types, logical_guard


def includes(carrier, key, predicate, target, guard, narrow, fields, definitions):
    """After totality/existence, prove inclusion of all predicate-allowed values.

    Use the caller's conservative Guard-domain inference, never the witness
    or a restriction imposed by the destination itself.
    """
    from catlib import semantic_subtyping as subtyping
    if subtyping.subset(carrier, target) is True:
        return True
    active = {'op': 'and', 'args': [guard or {'literal': True}, predicate]}
    # The preceding constructive proof established totality of both the
    # Guard and predicate. Recover exact facts across typed Boolean calls.
    scope={ref:f for ref,f in fields.items() if f.get('role') in ('input','state','observation')
           and f.get('presence','required')=='required'}
    scope[key]={'role':'input','presence':'required','domain':carrier}
    facts=rules.truth_facts(active,True,scope,definitions)
    active={'op':'and','args':[active,*facts]}
    # Propagate bounds across true exact integer comparisons. Each step
    # implies a bound on the same Source coordinate, independent of any
    # witness. Limit the rounds to the finite coordinate inventory.
    domains={ref:f['domain'] for ref,f in scope.items() if f['domain'].get('type')=='integer'}
    edges=[]
    for fact in facts:
        op,args=fact.get('op'),fact.get('args',[])
        if op not in ('eq','lt','le','gt','ge') or len(args)!=2:continue
        a,b=args
        if set(a)!={'ref'} or set(b)!={'ref'} or a['ref'] not in domains or b['ref'] not in domains:continue
        if op in ('le','lt','eq'):edges.append((a['ref'],b['ref'],int(op=='lt')))
        if op in ('ge','gt','eq'):edges.append((b['ref'],a['ref'],int(op=='gt')))
    bounds={ref:dict(narrow(d,active,ref)) for ref,d in domains.items()}
    for _ in range(len(bounds)):
        previous={r:dict(d) for r,d in bounds.items()}
        for a,b,strict in edges:
            # a + strict <= b
            lo=previous[a].get('min');hi=previous[b].get('max')
            if lo is not None:
                value=lo+strict
                bounds[b]['min']=max(bounds[b].get('min',value),value)
            if hi is not None:
                value=hi-strict
                bounds[a]['max']=min(bounds[a].get('max',value),value)
        if any(d.get('min',float('-inf'))>d.get('max',float('inf')) for d in bounds.values()):return False
        if previous==bounds:break
    # Reuse the independent caller's ordinary bound inference for the
    # derived facts, rather than substituting the destination Domain.
    for ref,d in bounds.items():
        for bound,op in (('min','ge'),('max','le')):
            if bound in d:
                active['args'].append({'op':op,'args':[{'ref':ref},{'literal':d[bound]}]})
    return subtyping.subset(narrow(carrier, active, key), target) is True


def prove(carrier, key, predicate, witness, fields, definitions, guard,
          symbolic, inspect, evaluate, refs, blocked):
    guard = guard or {'literal': True}
    try:
        rules.admitted_domain(carrier)
        names = (refs(predicate, definitions) - {key}) | refs(witness, definitions) | refs(guard, definitions)
        # All substituted coordinates must denote ordinary exact, available
        # values. No proof is obtained from an absent or candidate-local witness.
        if key in names or not names <= fields.keys():
            return False
        readable = {name: fields[name] for name in names}
        if any(field.get('role') not in ('input', 'state', 'observation')
               or field.get('presence', 'required') != 'required'
               or not rules.supported(field['domain']) for field in readable.values()):
            return False
        if not rules.prove_value(witness, carrier, readable, definitions, symbolic, inspect, guard):
            return False
        # Prove totality on EVERY candidate, not just on the witness.
        if not rules.prove_predicate(predicate, readable, definitions, symbolic, inspect,
                                     guard=guard, result_binding=(key, carrier)):
            return False
        if not rules.prove_predicate(guard, readable, definitions, symbolic, inspect):
            return False
        if not refs(witness, definitions) and not (refs(predicate, definitions) - {key}):
            value = evaluate(witness, {}, definitions)
            return types.contains(carrier, value) and evaluate(predicate, {key: value}, definitions) is True

        # This proof uses substitution only in the extensional exact fragment.
        # Legacy set-insertion equality has a syntax-sensitive evaluator; do
        # not silently change its meaning by replacing a result coordinate.
        seen = set()
        def extensional(node):
            args = node.get('args', [])
            if node.get('op') in ('eq', 'ne') and any(a.get('op') == 'set-add' for a in args):
                return False
            if node.get('op') == 'call':
                name = node['name']
                if name not in seen:
                    seen.add(name)
                    if not rules.is_typed(definitions[name]) or not extensional(definitions[name]['body']):
                        return False
            return all(extensional(a) for a in args)
        if not all(extensional(n) for n in (predicate, witness, guard)):
            return False
        def substitute(node):
            if node == {'ref': key}:
                return witness
            return {**node, 'args': [substitute(a) for a in node['args']]} if 'args' in node else node
        from catlib.semantic_collection_relation import projection_split
        def contains_binder(node):
            return (node.get('op') in rules.BINDERS or projection_split(node) is not None
                    or any(contains_binder(a) for a in node.get('args',[])))
        def reduce_projections(node):
            # Do not cross lexical binders. The witness and original
            # predicate were proved total in their respective scopes.
            # Outside a binder, record construction followed by a named
            # read is exact; the selected expression is re-proved below.
            if node.get('op') in rules.BINDERS or projection_split(node) is not None:
                return node
            if 'args' not in node:return node
            node={**node,'args':[reduce_projections(a) for a in node['args']]}
            if node.get('op')!='record-get' or len(node['args'])!=2:return node
            base,key=node['args']
            if (base.get('op')!='record-value' or contains_binder(base)
                    or set(key)!={'literal'} or type(key['literal']) is not str):return node
            pairs=base.get('args',[])
            if len(pairs)%2 or any(set(k)!={'literal'} or type(k['literal']) is not str for k in pairs[::2]):return node
            names=[k['literal'] for k in pairs[::2]]
            if len(names)!=len(set(names)) or key['literal'] not in names:return node
            return pairs[2*names.index(key['literal'])+1]
        substituted = reduce_projections(substitute(predicate))
        # The typed lexical proof rejects binder collisions after substitution
        # and rechecks all calls and totality at the actual Guard premise.
        if not rules.prove_predicate(substituted, readable, definitions, symbolic, inspect, guard=guard):
            return False
        # Expand only binder-free typed calls for this equality/existence
        # proof, after invocation preconditions and totality have been checked.
        # Calls containing local binders retain their ordinary opaque proof
        # coordinates; never substitute through another lexical binder.
        budget=1024
        def instantiate(node,bindings):
            nonlocal budget
            budget-=1
            if budget<0:return None
            if set(node)=={'literal'}:return node
            if set(node)=={'ref'}:return bindings.get(node['ref'])
            from catlib.semantic_collection_relation import projection_split
            if node.get('op') in rules.BINDERS or projection_split(node) is not None:return None
            values=[instantiate(a,bindings) for a in node.get('args',[])]
            if any(a is None for a in values):return None
            return {**node,'args':values}

        def simplify(node):
            nonlocal budget
            if node.get('op')=='call' and budget>0:
                definition=definitions[node['name']]
                body=instantiate(definition['body'],dict(zip(
                    ('param.'+p for p in definition['params']),node['args'])))
                if body is not None and extensional(body):return simplify(body)
            from catlib import semantic_standard
            def normalize(term):
                return semantic_standard.normalize_total_expression(reduce_projections(term),guard,lambda obj:
                    rules.prove_value(obj,types.parse('json-object'),readable,definitions,symbolic,inspect,guard))
            node=normalize(node)
            op, args = node.get('op'), node.get('args', [])
            if op in ('and', 'or', 'not'):
                return {**node, 'args': [simplify(a) for a in args]}
            if op in ('eq','ne','lt','le','gt','ge','bytes-equal','exact-equal','same-multiset'):
                args=[normalize(a) for a in args]
                node={**node,'args':args}
            if op in ('eq', 'ne', 'lt', 'le', 'gt', 'ge', 'bytes-equal') and len(args) == 2 and types._signature(args[0]) == types._signature(args[1]):
                # Reflexivity of a total exact comparison at one coordinate.
                return {'literal': op in ('eq', 'le', 'ge', 'bytes-equal')}
            if op=='equal-for-all' and len(args)==5:
                # Both observations have already been checked on the full
                # context Domain, before and after witness substitution.
                if types._signature(args[3])==types._signature(args[4]):return {'literal':True}
            if op in ('exact-equal','same-multiset') and len(args)==3:
                # Reflexivity after a documented standard round-trip law.
                if types._signature(args[1])==types._signature(args[2]):return {'literal':True}
            if not refs(node, definitions):
                try:
                    value = evaluate(node, {}, definitions)
                    if type(value) is bool:
                        return {'literal': value}
                except (blocked, ValueError, TypeError, KeyError, IndexError, ArithmeticError):
                    pass  # A short-circuited atom may be undefined.
            return node
        conclusion = simplify(substituted)
        if conclusion == {'literal': True}:
            return True
        # Reuse the exact logical partition; no concrete representative is
        # used as universal evidence. Guard false short-circuits the consequent.
        clause = {'op': 'and', 'args': [guard, conclusion]}
        return logical_guard._definition_partition([guard, clause], 1, definitions,
                    fields=readable, total=lambda expr, scope, premise:
                        rules.prove_predicate(expr, scope, definitions, symbolic, inspect, guard=premise)) is not None
    except (blocked, types.DomainError, ValueError, TypeError, KeyError, IndexError, ArithmeticError, RecursionError):
        return False
