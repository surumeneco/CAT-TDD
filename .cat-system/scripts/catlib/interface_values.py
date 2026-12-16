"""Exact values and operation-scoped finite inputs shared by boundary inspectors."""

from copy import deepcopy
import itertools

from cat_compile_v2 import (_bind_member_refs, _presence_cases, eval_expr,
                            inspect_expr, require, used_refs)
from catlib import semantic_types


def direct_scalar_domain(domain):
    kind = domain.get('type')
    if kind == 'nullable':
        return direct_scalar_domain(domain['of'])
    if kind == 'union':
        return all(direct_scalar_domain(d) for d in domain['variants'])
    if kind == 'reference':
        return domain.get('resolved') is True and direct_scalar_domain(domain['of'])
    if kind == 'sequence':
        return direct_scalar_domain(domain['element'])
    if kind == 'record':
        return domain.get('resolved') is True and all(direct_scalar_domain(f['domain']) for f in domain['fields'])
    return kind in ('boolean', 'string', 'integer', 'real', 'enum', 'null')


def ordinary_exact_value(value):
    # No implicit conversion of JS carrier-specific objects, Unicode strings,
    # or rounded numbers. Exact constructed records/arrays compose recursively.
    if type(value) is str:
        return value.isascii()
    if type(value) is list:
        return all(ordinary_exact_value(v) for v in value)
    if type(value) is dict:
        return all(k.isascii() and ordinary_exact_value(v) for k,v in value.items())
    return value is None or type(value) is bool or type(value) is int and abs(value)<=9007199254740991


def pi_constraint_partition(pi):
    """Respect the existing PI ownership and input/result cut separation."""
    fields={f['id']:f for f in pi.get('fields',[])}
    receive={k for k,f in fields.items() if f['direction']=='receive'}
    send={k for k,f in fields.items() if f['direction']=='send'}
    inputs,results=[],[]
    unresolved=False
    for expr in deepcopy(pi.get('constraints',[])):
        try:
            _bind_member_refs(expr,fields)
            refs=used_refs(expr,{})
            if refs<=receive:
                inputs.append(expr)
            elif refs<=send:
                results.append(expr)
            else:
                unresolved=True
        except (ValueError,KeyError,TypeError,ArithmeticError):
            unresolved=True
    return inputs,results,unresolved


def legal_tuples(field_ids, fields, overrides, predicates, limit=128):
    """Return every legal PI input, or None if completeness cannot be proved."""
    dimensions=[]
    capacity=1
    try:
        for field in field_ids:
            declaration=fields[field]
            presence=overrides.get(field,declaration['presence'])
            values=_presence_cases(declaration['domain'],presence,limit)
            if not values or not all(v is semantic_types.MISSING or v is semantic_types.UNDEFINED
                                     or ordinary_exact_value(v) for v in values):
                return None
            capacity*=len(values)
            if capacity>limit:
                return None
            dimensions.append(values)
        scoped={k:{**f,'presence':overrides.get(k,f['presence'])} for k,f in fields.items()}
        for expr in predicates:
            _bind_member_refs(expr,scoped)
            require(used_refs(expr,{})<=set(scoped) and inspect_expr(expr,scoped,{})=='boolean',
                    'input-only PI constraint required')
        result=[]
        for values in itertools.product(*dimensions):
            env=dict(zip(field_ids,values))
            verdicts=[eval_expr(expr,env,{}) for expr in predicates]
            require(all(type(v) is bool for v in verdicts),'PI constraint must evaluate to boolean')
            if all(verdicts):
                result.append(list(values))
        return result or None
    except (ValueError,KeyError,TypeError,ArithmeticError):
        return None
