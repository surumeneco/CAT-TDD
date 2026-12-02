"""Pure, typed DomainRule signatures and compositional proof obligations.

The Compiler and independent Effect auditor supply separate symbolic proofs.
This module shares lexical scope, signature and invocation semantics, not a
positive proof receipt. Definitions are not expanded into other proof bodies.
"""
from contextvars import ContextVar
from copy import deepcopy
from catlib import semantic_types as types, semantic_subtyping as subtyping

SCALARS = frozenset(('integer', 'rational', 'boolean'))
OPS = frozenset(('add', 'sub', 'mul', 'rational', 'div', 'abs', 'floor', 'mod',
                 'eq', 'ne', 'lt', 'le', 'gt', 'ge', 'and', 'or', 'not',
                 'record-get', 'record-value', 'sequence-at', 'length',
                 'sequence-slice', 'sequence-concat', 'partition-offsets','sequence-flatten'))
BINDERS = frozenset(('sum-indices', 'all-indices', 'any-indices', 'min-indices',
                     'max-indices', 'filter-map-indices'))


class RuleError(ValueError):
    pass


def require(test, message):
    if not test:
        raise RuleError(message)


def is_typed(definition):
    return 'param_domains' in definition or 'result_domain' in definition


def has_call(expr, definitions):
    return (expr.get('op') == 'call' and is_typed(definitions.get(expr.get('name'), {}))
            or any(has_call(arg, definitions) for arg in expr.get('args', [])))


def parameter_items(text):
    """Split signatures without splitting nested record/sequence Domains."""
    return [] if text in ('', '-', '—', 'none', 'なし') else types._parts(text)


def supported(domain):
    kind = domain.get('type') if isinstance(domain, dict) else None
    if kind in SCALARS:
        return True
    if kind == 'sequence':
        return supported(domain.get('element'))
    if kind == 'record':
        return (domain.get('resolved') is True and 'name' not in domain
                and isinstance(domain.get('fields'), list)
                and all(member.get('presence') == 'required' and supported(member.get('domain'))
                        for member in domain['fields']))
    return False


def admitted_domain(domain):
    types.validate(domain)
    require(supported(domain), 'typed DomainRule requires exact scalar or required structural Domain')
    return domain


def signature(definition):
    require(set(definition) == {'id', 'params', 'body', 'param_domains', 'result_domain'},
            'invalid typed DomainRule signature')
    names = definition['params']
    domains = definition['param_domains']
    require(type(definition['id']) is str and definition['id'].isidentifier()
            and type(names) is list and all(type(p) is str and p.isidentifier() for p in names)
            and len(set(names)) == len(names) and type(domains) is list
            and len(names) == len(domains), 'invalid typed DomainRule parameters')
    for domain in domains:
        admitted_domain(domain)
    return admitted_domain(definition['result_domain'])


def _contains(expr, target, fields, symbolic, inspect, guard=None):
    # Notation type checking is shared, but the actual inclusion/totality
    # proof of the normalized expression is supplied independently.
    if inspect(expr, fields, {}) != target['type']:
        return False
    if set(expr) == {'literal'}:
        return types.contains(target, expr['literal'])
    if set(expr) == {'ref'}:
        return subtyping.subset(fields[expr['ref']]['domain'], target) is True
    return symbolic(expr, target, fields, guard or {'literal': True}) is True


def _fresh(fields, domain):
    i = len(fields)
    ref = 'input.__cat_rule_proof_' + str(i)
    while ref in fields:
        i += 1
        ref = 'input.__cat_rule_proof_' + str(i)
    # Pure proof coordinate, never a Source or Model PI field. Required
    # record projections use the established required-input proof fragment.
    fields[ref] = {'id': ref, 'role': 'input', 'presence': 'required', 'domain': domain}
    return ref


def _local_read(expr):
    return (expr.get('ref', '').startswith('local.')
            or any(_local_read(arg) for arg in expr.get('args', [])))


def _exact_literal(value):
    return (type(value) in (bool, int)
            or type(value) is list and all(_exact_literal(x) for x in value))


def _normalize(expr, fields, refs, definitions, verify, symbolic, inspect, calls,
               local_fields=None, premise=None, direct_body=False):
    """Normalize proof-only coordinates; preserve the original Source AST.

    Invariant calls share a coordinate. A direct binder-body invocation is
    instead proved pointwise under its own index premises; its result
    coordinate is private to that body occurrence and is never shared with
    a different expression or used as a witness of its value.
    """
    local_fields = local_fields or {}
    premise = premise or {'literal': True}

    def normalize(node, scope=refs, locals_=local_fields, guard=premise, body=False):
        return _normalize(node, fields, scope, definitions, verify, symbolic, inspect,
                          calls, locals_, guard, body)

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
        if direct_body:
            # Only a whole binder body is abstracted here. The enclosing
            # proof checks every selected element / summand / predicate
            # against its Domain, never compares values across iterations.
            for value, target in zip(values, definition['param_domains']):
                require(_contains(value, target, {**fields, **local_fields}, symbolic, inspect, premise),
                        'typed DomainRule scoped argument Domain inclusion unproved: ' + name)
            return {'ref': _fresh(fields, definition['result_domain'])}
        for value, target in zip(values, definition['param_domains']):
            require(not _local_read(value), 'typed DomainRule local-dependent invocation unproved: ' + name)
            require(_contains(value, target, fields, symbolic, inspect),
                    'typed DomainRule argument Domain inclusion unproved: ' + name)
        key = (name, types._signature(values))
        if key not in calls:
            calls[key] = _fresh(fields, definition['result_domain'])
        return {'ref': calls[key]}
    require(set(expr) == {'op', 'args'}, 'invalid typed DomainRule expression')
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
        size = {'op': 'length', 'args': [result[0]]}
        active = {'op': 'and', 'args': [premise,
                  {'op': 'gt', 'args': [size, {'literal': 0}]},
                  {'op': 'lt', 'args': [{'ref': local}, size]}]}
        tail = args[2:]
        if op == 'sum-indices':
            result.append(normalize(tail[0]))
            tail = tail[1:]
        if len(tail) == 2:
            predicate = normalize(tail[0], scoped, locals_, active)
            result.append(predicate)
            # Only a proven total selection predicate may narrow the
            # premise of a call that occurs in the selected body.
            require(_contains(predicate, {'type': 'boolean'}, {**fields, **locals_},
                              symbolic, inspect, active),
                    'typed DomainRule binder selection predicate totality unproved')
            active = {'op': 'and', 'args': [active, predicate]}
        result.append(normalize(tail[-1], scoped, locals_, active, body=True))
        return {'op': op, 'args': result}
    require(op in OPS, 'typed DomainRule expression outside exact fragment: ' + str(op))
    if op == 'record-get':
        require(len(args) == 2 and set(args[1]) == {'literal'} and type(args[1]['literal']) is str,
                'typed DomainRule record_get requires a literal member name')
        return {'op': op, 'args': [normalize(args[0]), args[1]]}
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
        body = _normalize(definition['body'], fields, refs, definitions, verify, symbolic, inspect, {})
        require(_contains(body, result, fields, symbolic, inspect),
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


def prove_predicate(expr, fields, definitions, symbolic, inspect):
    """Total Boolean expression over required typed Source arguments.

    This proves totality only, not a truth value, coverage, or reachability.
    Guard calls currently require argument validity without any Guard
    assumption. Coverage must evaluate the original AST, not this abstraction.
    """
    verified = verify_definitions(definitions, symbolic, inspect)
    readable = {ref: field for ref, field in fields.items()
                if field.get('role') in ('input', 'state', 'observation')
                and field.get('presence', 'required') == 'required'
                and supported(field.get('domain'))}
    proof_fields = dict(readable)
    body = _normalize(expr, proof_fields, {ref: ref for ref in readable}, definitions,
                      lambda name: require(name in verified, 'unproved typed DomainRule'),
                      symbolic, inspect, {})
    return _contains(body, {'type': 'boolean'}, proof_fields, symbolic, inspect)


def prove_effect(expr, target, fields, definitions, symbolic, inspect):
    """Direct typed Effect call; no assumptions from unproved Guards.

    Only required supported Domain reads are currently admitted, including when a caller
    would be able to prove a narrower domain by an unsupported Guard fragment.
    """
    verified = verify_definitions(definitions, symbolic, inspect)
    require(expr.get('op') == 'call' and expr.get('name') in verified,
            'typed DomainRule initially requires a direct Effect invocation')
    readable = {ref: field for ref, field in fields.items()
                if field.get('role') in ('input', 'state', 'observation')
                and field.get('presence', 'required') == 'required'
                and supported(field.get('domain'))}
    refs = {ref: ref for ref in readable}
    proof_fields = dict(readable)
    body = _normalize(expr, proof_fields, refs, definitions,
                      lambda name: require(name in verified, 'unproved typed DomainRule'),
                      symbolic, inspect, {})
    return _contains(body, admitted_domain(target), proof_fields, symbolic, inspect)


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
    key = (id(definitions), name, types._signature(args))
    marker = (id(definitions), name)
    try:
        require(marker not in active, 'recursive typed DomainRule evaluation: ' + name)
        if key not in cache:
            active.add(marker)
            try:
                value = evaluator(definition['body'], {}, definitions, dict(zip(definition['params'], args)))
                require(types.contains(result_domain, value), 'typed DomainRule concrete result Domain mismatch: ' + name)
                cache[key] = value
            finally:
                active.remove(marker)
        return deepcopy(cache[key])
    finally:
        if token is not None:
            _evaluation.reset(token)
