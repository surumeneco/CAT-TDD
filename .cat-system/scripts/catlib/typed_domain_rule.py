"""Pure, typed DomainRule signatures and compositional proof obligations.

The Compiler and independent Effect auditor supply separate symbolic proofs.
This module shares lexical scope, signature and invocation semantics, not a
positive proof receipt. Definitions are not expanded into other proof bodies.
"""
from contextvars import ContextVar
from catlib import semantic_types as types, semantic_subtyping as subtyping

SCALARS = frozenset(('integer', 'rational', 'boolean'))
OPS = frozenset(('add', 'sub', 'mul', 'rational', 'div', 'abs', 'floor', 'mod',
                 'eq', 'ne', 'lt', 'le', 'gt', 'ge', 'and', 'or', 'not'))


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


def scalar(domain):
    require(isinstance(domain, dict) and domain.get('type') in SCALARS,
            'typed DomainRule scalar fragment requires exact integer, rational or boolean Domain')
    types.validate(domain)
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
        scalar(domain)
    return scalar(definition['result_domain'])


def _contains(expr, target, fields, symbolic, inspect):
    # Notation type checking is shared, but the actual inclusion/totality
    # proof of the normalized expression is supplied independently.
    if inspect(expr, fields, {}) != target['type']:
        return False
    if set(expr) == {'literal'}:
        return types.contains(target, expr['literal'])
    if set(expr) == {'ref'}:
        return subtyping.subset(fields[expr['ref']]['domain'], target) is True
    return symbolic(expr, target, fields, {'literal': True}) is True


def _fresh(fields, domain):
    i = len(fields)
    ref = 'state.__cat_rule_proof_' + str(i)
    while ref in fields:
        i += 1
        ref = 'state.__cat_rule_proof_' + str(i)
    fields[ref] = {'id': ref, 'role': 'state', 'presence': 'required', 'domain': domain}
    return ref


def _normalize(expr, fields, refs, definitions, verify, symbolic, inspect):
    """Replace proved calls with fresh proof-only result coordinates.

    Each occurrence may independently vary over its declared result Domain.
    This intentionally loses correlations rather than assuming a result.
    """
    if set(expr) == {'literal'}:
        require(type(expr['literal']) in (bool, int), 'typed DomainRule literal outside exact scalar fragment')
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
        for arg, target in zip(args, definition['param_domains']):
            value = _normalize(arg, fields, refs, definitions, verify, symbolic, inspect)
            require(_contains(value, target, fields, symbolic, inspect),
                    'typed DomainRule argument Domain inclusion unproved: ' + name)
        return {'ref': _fresh(fields, definition['result_domain'])}
    require(set(expr) == {'op', 'args'} and op in OPS,
            'typed DomainRule expression outside exact scalar fragment: ' + str(op))
    return {'op': op, 'args': [_normalize(arg, fields, refs, definitions, verify, symbolic, inspect)
                              for arg in args]}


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
        body = _normalize(definition['body'], fields, refs, definitions, verify, symbolic, inspect)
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


def prove_effect(expr, target, fields, definitions, symbolic, inspect):
    """Direct typed Effect call; no assumptions from unproved Guards.

    Only required scalar reads are currently admitted, including when a caller
    would be able to prove a narrower domain by an unsupported Guard fragment.
    """
    verified = verify_definitions(definitions, symbolic, inspect)
    require(expr.get('op') == 'call' and expr.get('name') in verified,
            'typed DomainRule initially requires a direct Effect invocation')
    readable = {ref: field for ref, field in fields.items()
                if field.get('role') in ('input', 'state', 'observation')
                and field.get('presence', 'required') == 'required'
                and field.get('domain', {}).get('type') in SCALARS}
    refs = {ref: ref for ref in readable}
    proof_fields = dict(readable)
    body = _normalize(expr, proof_fields, refs, definitions,
                      lambda name: require(name in verified, 'unproved typed DomainRule'),
                      symbolic, inspect)
    return _contains(body, scalar(target), proof_fields, symbolic, inspect)


# Cache only one pure scalar evaluation, never across Source revisions or
# evaluation frames. Include Python scalar kind (bool != int).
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
    key = (id(definitions), name, tuple((type(value), value) for value in args))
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
        return cache[key]
    finally:
        if token is not None:
            _evaluation.reset(token)
