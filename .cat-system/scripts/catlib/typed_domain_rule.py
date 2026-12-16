"""Pure, typed DomainRule signatures and compositional proof obligations.

The Compiler and independent Effect auditor supply separate symbolic proofs.
This module shares lexical scope, signature and invocation semantics, not a
positive proof receipt. Definitions are not expanded into other proof bodies.
"""
from contextvars import ContextVar
from catlib import semantic_types as types, semantic_subtyping as subtyping, semantic_standard

SCALARS = frozenset(('integer', 'rational', 'boolean', 'bytes', 'string', 'json', 'instant', 'enum', 'null'))
OPS = frozenset(('add', 'sub', 'mul', 'rational', 'div', 'abs', 'floor', 'mod',
                 'eq', 'ne', 'lt', 'le', 'gt', 'ge', 'and', 'or', 'not',
                 'is-present', 'is-missing', 'is-undefined',
                 'record-get', 'record-value', 'sequence-at', 'length', 'concat',
                 'sequence-slice', 'sequence-concat', 'partition-offsets','sequence-flatten',
                 'bytes-octets','octets-bytes','bytes-equal', 'utf16-all-in', 'utf16-length', 'utf16-prefix', 'utf16-trim',
                 'json-kind-is','json-has-member','json-member-kind-is','json-member-equals','json-keys-equal',
                 'ecma-regex-test','ascii-lower','sequence-append','set-add','set-remove',
                 'filter-by','stable-sort-by','ordered-permutation','if-value')) | semantic_standard.OPS
BINDERS = frozenset(('sum-indices', 'all-indices', 'any-indices', 'min-indices',
                     'max-indices', 'filter-map-indices','fold-sequence','equal-for-all'))


class RuleError(ValueError):
    pass


def require(test, message):
    if not test:
        raise RuleError(message)


def is_typed(definition):
    return any(key in definition for key in ('param_domains', 'result_domain', 'precondition'))


def has_call(expr, definitions):
    return (expr.get('op') == 'call' and is_typed(definitions.get(expr.get('name'), {}))
            or any(has_call(arg, definitions) for arg in expr.get('args', [])))


def check_invocations(process, rule, definitions):
    """Resolve TCE signatures before totality checks or reference collection."""
    def visit(expr, path):
        op, args = expr.get('op'), expr.get('args', [])
        if op == 'call':
            name = expr.get('name')
            require(isinstance(name, str) and name in definitions,
                    f'{path}: unknown DomainRule {name}')
            expected = len(definitions[name]['params'])
            require(len(args) == expected,
                    f'{path}: DomainRule arity mismatch {name}: expected {expected}, got {len(args)}')
            op = name
        for index, arg in enumerate(args, 1):
            visit(arg, f'{path} / {op}[{index}]')

    prefix = f"{process} / {rule['id']}"
    visit(rule['when'], prefix + ' / when')
    for index, outcome in enumerate(rule['allowed'], 1):
        for effect in outcome['write']:
            visit(effect['expr'], f"{prefix} / outcome[{index}] / {effect['target']}")


def parameter_items(text):
    """Split signatures without splitting nested record/sequence Domains."""
    return [] if text in ('', '-', '—', 'none', 'なし') else types._parts(text)


def supported(domain, *, defer_resolution=False):
    """One recursive signature grammar over the existing exact Domain algebra.

    Unresolved names are only syntax at Artifact parsing. Every proof and
    concrete evaluation requires a resolved Source-bound declaration.
    Presence describes the record carrier, never permission to read a member.
    """
    kind = domain.get('type') if isinstance(domain, dict) else None
    def nested(item):
        return supported(item, defer_resolution=defer_resolution)
    if kind in SCALARS:
        return True
    if kind in ('sequence', 'set'):
        return nested(domain.get('element'))
    if kind in ('nullable', 'reference'):
        if kind == 'reference' and not domain.get('resolved'):
            return defer_resolution
        return nested(domain.get('of'))
    if kind == 'union':
        return all(nested(arm) for arm in domain['variants'])
    if kind == 'record':
        if 'name' in domain and not domain.get('resolved'):
            return defer_resolution
        return (isinstance(domain.get('fields'), list)
                and all(nested(member.get('domain')) for member in domain['fields']))
    return False


def _resolved_carrier(domain):
    # Source coordinates need not themselves be admissible Rule signatures.
    # Preserve the original declared shape; each read/operator still needs
    # its own independent totality and inclusion proof.
    from catlib.semantic_named_types import _resolved
    if not isinstance(domain, dict):return False
    try:
        types.validate(domain)
        return _resolved(domain)
    except (types.DomainError, KeyError, TypeError, ValueError):return False


def admitted_domain(domain, *, defer_resolution=False):
    types.validate(domain)
    require(supported(domain, defer_resolution=defer_resolution)
            and (defer_resolution or _resolved_carrier(domain)),
            'typed DomainRule requires a supported resolved exact scalar or structural Domain')
    return domain


def signature(definition, *, defer_resolution=False):
    keys = {'id', 'params', 'body', 'param_domains', 'result_domain'}
    require(set(definition) in (keys, keys | {'precondition'}),
            'invalid typed DomainRule signature')
    names = definition['params']
    domains = definition['param_domains']
    require(type(definition['id']) is str and definition['id'].isidentifier()
            and type(names) is list and all(type(p) is str and p.isidentifier() for p in names)
            and len(set(names)) == len(names) and type(domains) is list
            and len(names) == len(domains), 'invalid typed DomainRule parameters')
    for domain in domains:
        admitted_domain(domain, defer_resolution=defer_resolution)
    if 'precondition' in definition and not (defer_resolution and not all(_resolved_carrier(d) for d in domains)):
        scope = {'param.' + p: d for p, d in zip(names, domains)}
        require(_condition_shape(definition['precondition'], scope),
                'typed DomainRule precondition outside exact comparison fragment')
    return admitted_domain(definition['result_domain'], defer_resolution=defer_resolution)



def resolve_signature(definition, resolve):
    if not is_typed(definition):
        return definition
    resolved = {**definition,
                'param_domains': [resolve(d) for d in definition['param_domains']],
                'result_domain': resolve(definition['result_domain'])}
    signature(resolved)
    return resolved


# Preconditions are explicit restrictions on the Cartesian argument Domain,
# not assumptions about the implementation. Start with total integer
# comparisons (including length of a declared sequence) and conjunctions.
_ORDERS = {'lt': frozenset((-1,)), 'le': frozenset((-1, 0)),
           'eq': frozenset((0,)), 'ne': frozenset((-1, 1)),
           'gt': frozenset((1,)), 'ge': frozenset((0, 1))}


def _condition_term(node, domains):
    if not isinstance(node, dict):
        return False
    if set(node) == {'literal'}:
        return type(node['literal']) is int
    if set(node) == {'ref'}:
        return domains.get(node['ref'], {}).get('type') == 'integer'
    if set(node) == {'op', 'args'} and node['op'] == 'length':
        args = node['args']
        return (isinstance(args, list) and len(args) == 1
                and set(args[0]) == {'ref'}
                and domains.get(args[0]['ref'], {}).get('type') == 'sequence')
    return False


def _required_projection(term, fields):
    """One declared required member of a required direct record.

    Dot notation is input-only; explicit record_get also admits observations.
    This is an unconditional projection, not a narrowing from a Guard.
    """
    if set(term) != {'op', 'args'} or term['op'] not in ('member', 'record-get'):
        return None
    args = term['args']
    if len(args) != 2 or set(args[0]) != {'ref'} or set(args[1]) != {'literal'} or type(args[1]['literal']) is not str:
        return None
    field = fields.get(args[0]['ref'], {})
    roles = ('input',) if term['op'] == 'member' else ('input', 'observation')
    if field.get('role') not in roles or field.get('presence', 'required') != 'required':
        return None
    shape = types.resolved_domain(field['domain'])
    if shape.get('type') != 'record' or not shape.get('resolved'):
        return None
    members = [m for m in shape['fields'] if m['id'] == args[1]['literal'] and m['presence'] == 'required']
    return types.resolved_domain(members[0]['domain']) if len(members) == 1 else None


def _canonical_projection(term, fields):
    if term.get('op') == 'member' and _required_projection(term, fields) is not None:
        return {'op': 'record-get', 'args': term['args']}
    return term


def _lexical_precondition(node, fields):
    from catlib import semantic_lexical
    if types.direct_ecma_regex(node, fields):
        return True
    args = node.get('args', [])
    return (set(node) == {'op', 'args'} and node['op'] == 'ecma-regex-test'
            and len(args) == 3 and _required_projection(args[0], fields) == {'type': 'string'}
            and semantic_lexical.expression_profile(args) is not None)


def _condition_shape(node, domains):
    if not isinstance(node, dict):
        return False
    if set(node) == {'literal'}:
        return node['literal'] is True
    if set(node) != {'op', 'args'} or not isinstance(node['args'], list):
        return False
    args = node['args']
    if node['op'] == 'and':
        return len(args) >= 2 and all(_condition_shape(a, domains) for a in args)
    if node['op']=='ecma-regex-test':
        fields={ref:{'role':'input','presence':'required','domain':domain} for ref,domain in domains.items()}
        return types.direct_ecma_regex(node,fields)
    return (node['op'] in _ORDERS and len(args) == 2
            and all(_condition_term(a, domains) for a in args))


def _conjuncts(node):
    if node.get('op') == 'and':
        for arg in node.get('args', []):
            yield from _conjuncts(arg)
    else:
        yield node


def _effect_premise(guard, readable, definitions, verified, symbolic, inspect, proof_fields, calls, total):
    # Validate a typed Guard without assuming its own truth. Only then
    # project facts of its evaluated true branch onto Source coordinates.
    domains = {ref: field['domain'] for ref, field in readable.items()}
    from catlib import logical_guard
    facts=[atom for atom in _conjuncts(guard or {'literal': True})
           if _condition_shape(atom, domains)]
    facts.extend({'op':'is-present','args':[{'ref':r}]} for r in sorted(logical_guard.present_refs(guard or {},True,readable)))
    facts.extend(_json_member_atoms(guard or {},True,readable))
    if guard is not None:
        def project(node):
            scope, trial, lexical = dict(proof_fields), dict(calls), {}
            try:
                body=_normalize(node, scope, {r:r for r in readable}, definitions,
                                lambda name: require(name in verified, 'unproved typed DomainRule'),
                                symbolic, inspect, trial, lexical_facts=lexical)
                if _contains(body, {'type':'boolean'}, scope, symbolic, inspect):
                    # Commit only a total operand. Invocation preconditions
                    # are still proved at every use in the guarded body.
                    projected = _evaluated_facts(body, True, scope, lexical)
                    projected.extend(truth_facts(node, True, readable, definitions))
                    proof_fields.update(scope)
                    calls.update(trial)
                    total.append(node)
                    facts.extend(projected)
                    return True
            except (ValueError, TypeError, KeyError, IndexError, ArithmeticError, RecursionError):
                pass
            return False
        if not project(guard):
            # A total independent conjunct can still be used if another
            # conjunct lies outside the typed proof fragment (e.g. Presence).
            for atom in _conjuncts(guard):
                if atom is not guard and has_call(atom, definitions):project(atom)
    return {'op': 'and', 'args': facts} if len(facts) > 1 else facts[0] if facts else {'literal': True}



# Complement of a total exact comparison, on the same ordered operands.
_COMPLEMENT = {'lt':'ge', 'le':'gt', 'eq':'ne', 'ne':'eq', 'gt':'le', 'ge':'lt'}


def _json_member_atoms(node,truth,fields):
    from catlib import logical_guard
    return [{'op':'json-has-member' if kind=='value' else 'json-member-kind-is',
             'args':[{'ref':ref},{'literal':key},*([{'literal':kind}] if kind!='value' else [])]}
            for ref,key,kind in sorted(logical_guard.json_member_facts(node,truth,fields))]


def _branch_facts(node, truth, fields, lexical_facts):
    from catlib import logical_guard
    facts = list(_evaluated_facts(node, truth, fields, lexical_facts))
    facts.extend({'op':'is-present','args':[{'ref':ref}]}
                 for ref in sorted(logical_guard.present_refs(node, truth, fields)))
    facts.extend({'op':'is-present','args':[{'op':'record-get','args':[{'ref':ref},{'literal':key}]}]}
                 for ref,key in sorted(logical_guard.present_members(node, truth)))
    return facts


def _evaluated_facts(node, truth, fields, lexical_facts):
    """Extract supported facts from an already evaluated Boolean operand.

    A true conjunction (or false disjunction) supplies every child fact;
    a true disjunction or false conjunction supplies no individual fact.
    The caller must prove the operand total under the preceding premise.
    """
    op = node.get('op')
    args = node.get('args', [])
    if op == 'not' and len(args) == 1:
        return _evaluated_facts(args[0], not truth, fields, lexical_facts)
    if (op == 'and' and truth) or (op == 'or' and not truth):
        return [fact for arg in args for fact in _evaluated_facts(arg, truth, fields, lexical_facts)]
    if set(node) == {'ref'}:
        return lexical_facts.get((node['ref'], truth), [])
    domains = {ref: field['domain'] for ref, field in fields.items()}
    if op in _ORDERS and _condition_shape(node, domains):
        return [node if truth else {'op': _COMPLEMENT[op], 'args': args}]
    # Preserve exact tag/non-null premises established by a total
    # short-circuit comparison of the same projected standard result. This
    # is not an inferred truth of another parser invocation or another
    # possible variant. The caller independently proves totality first.
    if op in ('eq','ne') and len(args)==2:
        for term,constant in (args,args[::-1]):
            if (set(constant)=={'literal'} and (constant['literal'] is None or type(constant['literal']) is str)
                    and term.get('op')=='record-get'):
                return [node if truth else {'op':_COMPLEMENT[op],'args':args}]
    if truth and _lexical_precondition(node, fields):
        return [node]
    return _json_member_atoms(node,truth,fields)


def truth_facts(expr, truth, fields, definitions):
    """Project exact comparison facts of a total, already evaluated Boolean.

    Calls must have been proved at their actual argument coordinates. Follow
    only required truth branches, with lexical parameter substitution, never
    iteration binders or opaque result values. Budget exhaustion loses facts,
    not soundness. This is proof-only; the Source predicate stays unchanged.
    """
    facts=[]
    budget=1024
    def bind(node, env):
        if set(node)=={'literal'}:
            return node
        if set(node)=={'ref'}:
            return env.get(node['ref']) if node['ref'].startswith('param.') else node
        if node.get('op') in ('length','record-get','member','ecma-regex-test','json-has-member','json-member-kind-is','json-keys-equal', *_ORDERS):
            args=[bind(a,env) for a in node.get('args',[])]
            if all(a is not None for a in args):
                return _canonical_projection({'op':node['op'],'args':args},fields)
        return None
    def visit(node, polarity, env, active):
        nonlocal budget
        if budget<=0:return
        budget-=1
        op,args=node.get('op'),node.get('args',[])
        if op=='not' and len(args)==1:
            visit(args[0],not polarity,env,active)
        elif (op=='and' and polarity) or (op=='or' and not polarity):
            for arg in args:visit(arg,polarity,env,active)
        elif op=='call':
            name=node.get('name');definition=definitions.get(name,{})
            if (name in active or not is_typed(definition)
                    or definition.get('result_domain')!={'type':'boolean'}):return
            values=[bind(arg,env) for arg in args]
            if len(values)!=len(definition['params']) or any(v is None for v in values):return
            visit(definition['body'],polarity,
                  dict(zip(('param.'+p for p in definition['params']),values)),active|{name})
        else:
            atom=bind(node,env)
            if atom is not None:
                facts.extend(_evaluated_facts(atom,polarity,fields,{}))
    visit(expr,truth,{},set())
    return facts


def _instantiate(condition, names, values):
    bindings = dict(zip(('param.' + p for p in names), values))
    def visit(node):
        if set(node) == {'ref'}:
            return bindings[node['ref']]
        if set(node) == {'literal'}:
            return node
        return {'op': node['op'], 'args': [visit(a) for a in node['args']]}
    return visit(condition)


def _entails(condition, fields, premise):
    """Sufficient exact comparison implication; never infer from samples.

    Atom identity is type-sensitive. A true comparison on the same ordered
    operands permits only a subset of their three order cases. Declared
    integer bounds and nonnegative sequence lengths also supply facts.
    True integer-literal bounds refine only the identical term, including
    sequence length. No transitive, cross-sequence, or disjunctive inference
    is assumed.
    """
    if condition == {'literal': True}:
        return True
    if condition.get('op') == 'and':
        return all(_entails(a, fields, premise) for a in condition['args'])
    op = condition.get('op')
    if op=='ecma-regex-test':
        return _lexical_precondition(condition,fields) and any(types._signature(a)==types._signature(condition) for a in _conjuncts(premise))
    if op not in _ORDERS:
        return False
    left, right = condition['args']
    ident = types._signature
    for atom in _conjuncts(premise):
        if atom.get('op') not in _ORDERS or len(atom.get('args', [])) != 2:
            continue
        a, b = atom['args']
        allowed = _ORDERS[atom['op']]
        if ident(a) == ident(left) and ident(b) == ident(right):
            if allowed <= _ORDERS[op]:
                return True
        elif ident(b) == ident(left) and ident(a) == ident(right):
            if frozenset(-v for v in allowed) <= _ORDERS[op]:
                return True
    def bounds(node):
        if set(node) == {'literal'} and type(node['literal']) is int:
            return node['literal'], node['literal']
        if set(node) == {'ref'}:
            d = fields.get(node['ref'], {}).get('domain', {})
            if d.get('type') != 'integer':return None, None
            lo, hi = d.get('min'), d.get('max')
        elif node.get('op') == 'length':
            lo, hi = 0, None
        else:return None, None
        # Only facts from the true conjuncts of this premise; the callers
        # establish the readable coordinate and comparison's totality.
        reverse={'lt':'gt','le':'ge','gt':'lt','ge':'le','eq':'eq'}
        for atom in _conjuncts(premise):
            relation=atom.get('op');args=atom.get('args',[])
            if relation not in reverse or len(args)!=2:continue
            a,b=args
            if ident(b)==ident(node):a,b=b,a;relation=reverse[relation]
            if ident(a)!=ident(node) or set(b)!={'literal'} or type(b['literal']) is not int:continue
            n=b['literal']
            if relation in ('ge','gt','eq'):
                v=n+int(relation=='gt');lo=v if lo is None else max(lo,v)
            if relation in ('le','lt','eq'):
                v=n-int(relation=='lt');hi=v if hi is None else min(hi,v)
        return lo,hi
    lo, hi = bounds(left)
    rlo, rhi = bounds(right)
    if (lo is not None and hi is not None and lo>hi or
            rlo is not None and rhi is not None and rlo>rhi):return False
    possible = {-1, 0, 1}
    if lo is not None and rhi is not None:
        if lo >= rhi:possible.discard(-1)
        if lo > rhi:possible.discard(0)
    if hi is not None and rlo is not None:
        if hi <= rlo:possible.discard(1)
        if hi < rlo:possible.discard(0)
    return bool(possible) and possible <= _ORDERS[op]


def _contains(expr, target, fields, symbolic, inspect, guard=None):
    # Notation type checking is shared, but the actual inclusion/totality
    # proof of the normalized expression is supplied independently.
    # Check the expression grammar before attempting containment. Its coarse
    # type tag is not the inclusion relation (e.g. enum ⊆ string, or a record
    # arm ⊆ union). Every positive path still proves the full target Domain.
    from catlib import logical_guard
    fields=logical_guard.present_scope(fields,guard)
    if not logical_guard.guarded_presence_reads(expr,fields):return False
    inspect(expr, fields, {})
    if set(expr) == {'literal'}:
        return types.contains(target, expr['literal'])
    if set(expr) == {'ref'}:
        return (fields[expr['ref']].get('presence','required')=='required' and
                subtyping.subset(fields[expr['ref']]['domain'], target) is True)
    def proves(domain):
        if symbolic(expr, domain, fields, guard or {'literal': True}) is True:
            return True
        # Sufficient structural inclusion: an expression wholly in one
        # target arm also belongs to the union/nullable. Never infer a
        # positive proof merely from a possible result type or a witness.
        kind = domain['type']
        if kind == 'reference':
            return proves(domain['of'])
        if kind == 'nullable':
            return proves(domain['of'])
        if kind == 'union':
            return any(proves(arm) for arm in domain['variants'])
        return False
    return proves(target)


def _fresh(fields, domain, proof_locals=()):
    i = len(fields)
    ref = 'input.__cat_rule_proof_' + str(i)
    while ref in fields:
        i += 1
        ref = 'input.__cat_rule_proof_' + str(i)
    # Pure proof coordinate, never a Source or Model PI field. Required
    # record projections use the established required-input proof fragment.
    fields[ref] = {'id': ref, 'role': 'input', 'presence': 'required', 'domain': domain}
    if proof_locals:
        # Proof-only lifetime, never a Source field or a shared invariant.
        fields[ref]['proof_locals'] = frozenset(proof_locals)
    return ref


def _local_read(expr, fields, bound=frozenset()):
    """Free iteration dependencies, including normalized call results."""
    if set(expr) == {'ref'}:
        ref = expr['ref']
        dependencies = set(fields.get(ref, {}).get('proof_locals', ()))
        if ref.startswith('local.'):
            dependencies.add(ref)
        return bool(dependencies - bound)
    op, args = expr.get('op'), expr.get('args', [])
    from catlib.semantic_collection_relation import projection_split
    if op=='fold-sequence' and len(args)==7:
        names={'local.'+args[i]['literal'] for i in (4,5)}
        return (_local_read(args[0],fields,bound) or _local_read(args[2],fields,bound)
                or _local_read(args[-1],fields,bound|names))
    split = projection_split(expr)
    if split is not None:
        local = 'local.' + args[split]['literal']
        return (any(_local_read(arg, fields, bound) for arg in args[:split])
                or _local_read(args[-1], fields, bound | {local}))
    if op in BINDERS:
        # The source and the sum identity are outside the new local scope.
        local = 'local.' + args[1]['literal']
        split = 3 if op == 'sum-indices' else 2
        return (any(_local_read(arg, fields, bound) for arg in args[:split])
                or any(_local_read(arg, fields, bound | {local}) for arg in args[split:]))
    return any(_local_read(arg, fields, bound) for arg in args)


def _exact_literal(value):
    return (type(value) in (bool, int, str, type(None))
            or type(value) is list and all(_exact_literal(x) for x in value))


def _normalize(expr, fields, refs, definitions, verify, symbolic, inspect, calls,
               local_fields=None, premise=None,
               lexical_facts=None, invariant_premise=None):
    """Normalize proof-only coordinates; preserve the original Source AST.

    Invariant calls share a coordinate only after proving arguments and
    preconditions independently of iteration. A pointwise call, including
    nested calls, uses its actual lexical premises and a private occurrence
    coordinate. Its Domain is a universal overapproximation of each result,
    not a shared value or a witness across different iterations.
    """
    local_fields = local_fields or {}
    premise = premise or {'literal': True}
    lexical_facts = {} if lexical_facts is None else lexical_facts
    invariant_premise = invariant_premise or {'literal': True}

    def normalize(node, scope=refs, locals_=local_fields, guard=premise,
                  invariant=invariant_premise):
        return _normalize(node, fields, scope, definitions, verify, symbolic, inspect,
                          calls, locals_, guard, lexical_facts, invariant)

    if set(expr) == {'literal'}:
        require(_exact_literal(expr['literal']), 'typed DomainRule literal outside exact fragment')
        return expr
    if set(expr) == {'ref'}:
        ref = refs.get(expr['ref'])
        require(ref is not None, 'typed DomainRule unavailable reference: ' + str(expr['ref']))
        return {'ref': ref}
    op = expr.get('op')
    args = expr.get('args')
    require(isinstance(args, list), 'invalid typed DomainRule expression')
    if op == 'call':
        require(set(expr) == {'op', 'name', 'args'}, 'invalid typed DomainRule invocation')
        name = expr['name']
        require(name in definitions and is_typed(definitions[name]),
                'typed DomainRule cannot call an untyped or unknown definition: ' + str(name))
        verify(name)
        definition = definitions[name]
        require(len(args) == len(definition['params']), 'typed DomainRule arity mismatch: ' + name)
        values = [normalize(arg) for arg in args]
        required = (_instantiate(definition['precondition'], definition['params'], values)
                    if 'precondition' in definition else {'literal': True})
        def invocation_proved(scope, guard):
            return (all(_contains(value, target, scope, symbolic, inspect, guard)
                        for value, target in zip(values, definition['param_domains']))
                    and _entails(required, scope, guard))
        # A shared coordinate is licensed only by iteration-independent
        # arguments and premises. A normalized pointwise result retains its
        # free local dependencies, including when used by a further call.
        independent = not any(_local_read(value, fields) for value in values)
        call_premise = invariant_premise if local_fields else premise
        if not (independent and invocation_proved(fields, call_premise)):
            require(local_fields and invocation_proved({**fields, **local_fields}, premise),
                    'typed DomainRule scoped argument Domain or precondition unproved: ' + name)
            return {'ref': _fresh(fields, definition['result_domain'], local_fields)}
        key = (name, types._signature(values))
        if key not in calls:
            calls[key] = _fresh(fields, definition['result_domain'])
        if not local_fields and definition['result_domain'].get('type')=='sequence':
            lexical_facts[calls[key],'sequence'] = expr
        if definition['result_domain']=={'type':'boolean'}:
            call={'op':'call','name':name,'args':values}
            for truth in (True,False):
                lexical_facts[calls[key],truth]=truth_facts(call,truth,fields,definitions)
        return {'ref': calls[key]}
    require(set(expr) == {'op', 'args'}, 'invalid typed DomainRule expression')
    from catlib import semantic_collection_relation as order
    if op=='equal-for-all':
        from catlib import semantic_universal
        # Check the original dependency graph before abstracting any typed
        # call. A pointwise result must not become a constant coefficient.
        newlocals,domain,_=semantic_universal.plan(expr,{**fields,**local_fields},definitions)
        require(not newlocals.keys() & refs.keys(),'typed context binder collision')
        locals_={**local_fields,**newlocals}
        scoped={**refs,**{n:n for n in newlocals}}
        invariant=invariant_premise if local_fields else premise
        bodies=[normalize(x,scoped,locals_,premise,invariant=invariant) for x in args[3:]]
        for body in bodies:
            require(_contains(body,domain,{**fields,**locals_},symbolic,inspect,premise),
                    'observation not total on the declared context Domain')
        return {'op':op,'args':[*args[:3],*bodies]}
    if op=='fold-sequence':
        shape=order.fold_shape(expr,{**fields,**local_fields})
        require(shape is not None,'invalid fold_sequence Domain or binders')
        seq,acc,newlocals=shape
        require(not newlocals.keys() & refs.keys(),'typed fold binder collision')
        source,carrier,seed,state,a,b,step=args
        prefix=[normalize(source),carrier,normalize(seed),state,a,b]
        locals_={**local_fields,**newlocals};scoped={**refs,**{n:n for n in newlocals}}
        invariant=invariant_premise if local_fields else premise
        body=normalize(step,scoped,locals_,premise,invariant=invariant)
        require(_contains(body,acc,{**fields,**locals_},symbolic,inspect,premise),'typed fold step not total and closed')
        return {'op':op,'args':[*prefix,body]}
    split = order.projection_split(expr)
    if split is not None:
        prefix = [normalize(arg) for arg in args[:split]]
        shape = {'op': op, 'args': [*prefix, *args[split:]]}
        binding = order.projection_scope(shape, {**fields, **local_fields},
                         lambda term, domain, scope: _contains(term, domain, scope, symbolic, inspect))
        require(binding is not None, 'unresolved projected ordering Domain')
        _, local, row, key_domain = binding
        require(local not in refs, 'typed ordering projection binder collision')
        scoped = {**refs, local: local}
        locals_ = {**local_fields, local: {'id': local, 'role': 'input', 'presence': 'required', 'domain': row}}
        invariant = invariant_premise if local_fields else premise
        body = normalize(args[-1], scoped, locals_, premise, invariant=invariant)
        require(_contains(body, key_domain, {**fields, **locals_}, symbolic, inspect, premise),
                'typed order key projection totality or Domain inclusion unproved')
        return {'op': op, 'args': [*prefix, *args[split:split+2], body]}
    if op in BINDERS:
        arities = (4, 5) if op == 'sum-indices' else (4,) if op == 'filter-map-indices' else (3,)
        require(len(args) in arities, 'invalid typed DomainRule binder arity')
        source, name = args[:2]
        require(set(name) == {'literal'} and type(name['literal']) is str and name['literal'].isidentifier(),
                'invalid typed DomainRule binder name')
        local = 'local.' + name['literal']
        require(local not in refs and local not in fields, 'typed DomainRule binder collision: ' + local)
        scoped = {**refs, local: local}
        result = [normalize(source), name]
        # This is a proof premise for an actual local iteration, not a
        # promise that the sequence is nonempty at the outer evaluation.
        # The original enclosing binder proof still establishes source
        # totality and (for min/max) nonemptiness independently.
        bound = {'id': local, 'role': 'state', 'presence': 'required',
                 'domain': {'type': 'integer', 'min': 0}}
        locals_ = {**local_fields, local: bound}
        # An invariant call uses only premises already established before
        # the outermost binder; iteration/selection premises stay local.
        invariant = invariant_premise if local_fields else premise
        size = {'op': 'length', 'args': [result[0]]}
        active = {'op': 'and', 'args': [premise,
                  {'op': 'gt', 'args': [size, {'literal': 0}]},
                  {'op': 'lt', 'args': [{'ref': local}, size]}]}
        tail = args[2:]
        if op == 'sum-indices':
            result.append(normalize(tail[0]))
            tail = tail[1:]
        if len(tail) == 2:
            predicate = normalize(tail[0], scoped, locals_, active, invariant=invariant)
            result.append(predicate)
            # Only a proven total selection predicate may narrow the
            # premise of a call that occurs in the selected body.
            require(_contains(predicate, {'type': 'boolean'}, {**fields, **locals_},
                              symbolic, inspect, active),
                    'typed DomainRule binder selection predicate totality unproved')
            active = {'op': 'and', 'args': [active, predicate]}
        result.append(normalize(tail[-1], scoped, locals_, active, invariant=invariant))
        return {'op': op, 'args': result}
    if op == 'member':
        # Only the existing input-only dot projection, on the declared
        # original coordinate, can be normalized to explicit record_get.
        require(_required_projection(expr, fields) is not None,
                'typed DomainRule member requires a declared required PI input member')
        return normalize(_canonical_projection(expr, fields))
    require(op in OPS, 'typed DomainRule expression outside exact fragment: ' + str(op))
    if op=='if-value':
        from catlib import semantic_conditional
        domain=semantic_conditional.shape(expr)
        require(domain is not None,'invalid if_value Domain or arity')
        condition=normalize(args[1])
        scope={**fields,**local_fields}
        require(_contains(condition,{'type':'boolean'},scope,symbolic,inspect,premise),
                'if_value condition is not total and boolean')
        branches=[]
        for truth,branch in zip((True,False),args[2:]):
            active=semantic_conditional.premises(premise,condition,truth)
            facts=_branch_facts(condition,truth,scope,lexical_facts)
            if facts:active={'op':'and','args':[active,*facts]}
            result=normalize(branch,guard=active)
            require(_contains(result,domain,{**fields,**local_fields},symbolic,inspect,active),
                    'if_value branch not total and inside declared Domain')
            branches.append(result)
        return {'op':op,'args':[args[0],condition,*branches]}
    if op in ('and', 'or'):
        active = premise
        normalized = []
        for arg in args:
            value = normalize(arg, guard=active)
            normalized.append(value)
            # A later AND operand is evaluated only when the prefix is true;
            # a later OR operand only when it is false. Derive only supported
            # exact facts of that polarity, after establishing totality of
            # the preceding operand. Do not infer facts from its own result
            # before evaluation, or from just one possible alternative.
            scoped_fields = {**fields, **local_fields}
            facts = _branch_facts(value, op == 'and', scoped_fields, lexical_facts)
            if facts and _contains(value, {'type': 'boolean'}, scoped_fields, symbolic, inspect, active):
                active = {'op': 'and', 'args': [active, *facts]}
        return {'op': op, 'args': normalized}
    if op == 'record-get':
        require(len(args) == 2 and set(args[1]) == {'literal'} and type(args[1]['literal']) is str,
                'typed DomainRule record_get requires a literal member name')
        projection={'op': op, 'args': [normalize(args[0]), args[1]]}
        from catlib import logical_guard
        scope={**fields,**local_fields}
        domain=types.guarded_json_member_domain(projection,logical_guard.present_scope(scope,premise))
        if domain is not None:
            # The proof-only coordinate is licensed only at this evaluated
            # read. An overapproximation of its value is safe, including
            # when the fact came from a previously proved typed predicate.
            require(_contains(projection,domain,scope,symbolic,inspect,premise),
                    'typed JSON member projection not proved at the read')
            # Preserve the same iteration-invariant member coordinate in
            # the binder source and its body, but only if value dependencies
            # AND the read/shape premise are independently invariant. A
            # per-element read or a narrowing licensed only inside the
            # current iteration still has a fresh scoped coordinate.
            if local_fields and (_local_read(projection,fields)
                    or not _contains(projection,domain,fields,symbolic,inspect,invariant_premise)):
                return {'ref':_fresh(fields,domain,local_fields)}
            key=('json-member-projection',types._signature(projection),types._signature(domain))
            if key not in calls:calls[key]=_fresh(fields,domain)
            return {'ref':calls[key]}
        return projection
    if op == 'record-value':
        require(len(args) % 2 == 0 and all(set(key) == {'literal'} and type(key['literal']) is str
                                          for key in args[::2]), 'typed DomainRule record keys must be literal names')
        return {'op': op, 'args': [arg if i % 2 == 0 else normalize(arg) for i, arg in enumerate(args)]}
    return {'op': op, 'args': [normalize(arg) for arg in args]}


def verify_definitions(definitions, symbolic, inspect):
    verified, visiting = set(), set()

    def verify(name):
        if name in verified:
            return
        require(name not in visiting, 'recursive typed DomainRule: ' + name)
        visiting.add(name)
        definition = definitions[name]
        result = signature(definition)
        require(definition['id'] == name, 'typed DomainRule ID mismatch')
        fields = {}
        refs = {'param.' + p: _fresh(fields, d)
                for p, d in zip(definition['params'], definition['param_domains'])}
        premise = {'literal': True}
        if 'precondition' in definition:
            premise = _normalize(definition['precondition'], fields, refs, definitions,
                                 verify, symbolic, inspect, {})
            require(_contains(premise, {'type': 'boolean'}, fields, symbolic, inspect),
                    'typed DomainRule precondition totality unproved: ' + name)
        body = _normalize(definition['body'], fields, refs, definitions, verify,
                          symbolic, inspect, {}, premise=premise)
        require(_contains(body, result, fields, symbolic, inspect, premise),
                'typed DomainRule body totality or result Domain inclusion unproved: ' + name)
        visiting.remove(name)
        verified.add(name)

    for name, definition in definitions.items():
        if is_typed(definition):
            verify(name)
        else:
            require(not has_call(definition['body'], definitions),
                    'legacy DomainRule cannot invoke typed DomainRule in this fragment')
    return verified


def _guarded_containment(expr, target, definitions, verified, symbolic, inspect,
                         proof_fields, refs, calls, total, premise):
    lexical = {}
    body = _normalize(expr, proof_fields, refs, definitions,
                      lambda name: require(name in verified, 'unproved typed DomainRule'),
                      symbolic, inspect, calls, premise=premise, lexical_facts=lexical)
    if _contains(body, target, proof_fields, symbolic, inspect, premise):
        return True
    if not total:
        return False
    from catlib.semantic_sequence_premise import nonempty_on_true
    active = total[0] if len(total)==1 else {'op':'and','args':total}
    extra = []
    for (ref,kind),source in lexical.items():
        if kind=='sequence' and nonempty_on_true(active,source,definitions):
            extra.append({'op':'gt','args':[{'op':'length','args':[{'ref':ref}]},{'literal':0}]})
    return bool(extra) and _contains(body, target, proof_fields, symbolic, inspect,
                                     {'op':'and','args':[premise,*extra]})


def prove_predicate(expr, fields, definitions, symbolic, inspect, *, guard=None, result_binding=None):
    """Total Boolean expression over required typed Source arguments.

    A Guard itself is checked without assumptions. A result predicate may
    receive the separately established active Guard and a lexically bound
    candidate Domain; neither determines a concrete truth value.
    """
    verified = verify_definitions(definitions, symbolic, inspect)
    readable = {ref: field for ref, field in fields.items()
                if field.get('role') in ('input', 'state', 'observation')
                and (field.get('presence', 'required') == 'required' or field.get('role')=='input')
                and _resolved_carrier(field.get('domain'))}
    proof_fields = dict(readable)
    refs = {ref: ref for ref in readable}
    calls, total = {}, []
    premise = _effect_premise(guard, readable, definitions, verified, symbolic, inspect,
                              proof_fields, calls, total)
    if result_binding is not None:
        key, domain = result_binding
        require(key not in fields and _resolved_carrier(domain), 'invalid typed result binder')
        # Map the lexical variable, not its textual occurrences. Nested
        # binders obey the same collision rules as other typed expressions.
        refs[key] = _fresh(proof_fields, domain)
    return _guarded_containment(expr, {'type': 'boolean'}, definitions, verified, symbolic, inspect,
                                 proof_fields, refs, calls, total, premise)


def prove_value(expr, target, fields, definitions, symbolic, inspect, guard=None):
    """Compositional exact value containment under a true Source Guard.

    Required readable arguments only; the restricted comparison premise
    never replaces the independent Guard totality/coverage check.
    """
    verified = verify_definitions(definitions, symbolic, inspect)
    readable = {ref: field for ref, field in fields.items()
                if field.get('role') in ('input', 'state', 'observation')
                and (field.get('presence', 'required') == 'required' or field.get('role')=='input')
                and _resolved_carrier(field.get('domain'))}
    refs = {ref: ref for ref in readable}
    proof_fields = dict(readable)
    calls, total = {}, []
    premise = _effect_premise(guard, readable, definitions, verified, symbolic, inspect,
                              proof_fields, calls, total)
    return _guarded_containment(expr, admitted_domain(target), definitions, verified, symbolic, inspect,
                                 proof_fields, refs, calls, total, premise)


def prove_effect(expr, target, fields, definitions, symbolic, inspect, guard=None):
    require(has_call(expr, definitions), 'typed Effect requires a declared typed DomainRule invocation')
    return prove_value(expr, target, fields, definitions, symbolic, inspect, guard)


# Cache only one pure evaluation, never across Source revisions or
# evaluation frames. Preserve recursive type/value identity and copy results.
_evaluation = ContextVar('cat_typed_rule_evaluation', default=None)


def evaluate(name, args, definitions, evaluator):
    definition = definitions[name]
    result_domain = signature(definition)
    require(len(args) == len(definition['params']) and
            all(types.contains(d, v) for d, v in zip(definition['param_domains'], args)),
            'typed DomainRule concrete argument Domain mismatch: ' + name)
    state = _evaluation.get()
    token = None
    if state is None:
        state = ({}, set())
        token = _evaluation.set(state)
    cache, active = state
    # The JSON Domain has no prescribed nesting limit. The legacy recursive
    # value signature is not an admissible requirement on these parameters.
    cacheable = not any(types._has_domain(d, {'json'}) for d in definition['param_domains'])
    key = (id(definitions), name, types._signature(args)) if cacheable else None
    marker = (id(definitions), name)
    try:
        require(marker not in active, 'recursive typed DomainRule evaluation: ' + name)
        if not cacheable or key not in cache:
            active.add(marker)
            try:
                params = dict(zip(definition['params'], args))
                if 'precondition' in definition:
                    require(evaluator(definition['precondition'], {}, definitions, params) is True,
                            'typed DomainRule concrete precondition false: ' + name)
                value = evaluator(definition['body'], {}, definitions, params)
                require(types.contains(result_domain, value), 'typed DomainRule concrete result Domain mismatch: ' + name)
                if cacheable:cache[key] = value
            finally:
                active.remove(marker)
        return types.copy_value(cache[key] if cacheable else value)
    finally:
        if token is not None:
            _evaluation.reset(token)
