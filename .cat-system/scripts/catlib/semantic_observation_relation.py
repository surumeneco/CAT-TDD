"""Explicit finite, Trigger-local observation domains; not observer authentication."""
from itertools import product
from math import prod
from catlib import semantic_types as typed

TOKEN='@cat:trigger-observation-relation/v1'
PREFIX='observation-relation '
LIMIT=4096


def source_binding(field, trigger, operations, boundaries):
    """Validate the declared observation coordinate, not its actual Provider.

    The Source/Model validator owns preservation of these declarations.
    A value relation need not be a direct copy just to use this binding.
    """
    import json
    from catlib import peer_binding
    def unique(pairs):
        out={}
        for key,value in pairs:
            if key in out:raise ValueError('duplicate observation binding key')
            out[key]=value
        return out
    try:
        if field.get('role')!='observation' or field.get('available_on')!=[trigger]:return None
        origin=field.get('source','');prefix='same-execution-observation '
        if not origin.startswith(prefix):return None
        binding=json.loads(origin[len(prefix):],object_pairs_hook=unique)
        if (type(binding) is not dict or set(binding)!={'trigger','pi','operation','peer','cut','source'}
                or binding['trigger']!=trigger or binding['cut']!='trigger-entry'
                or any(type(v) is not str or not v.strip() for v in binding.values())):return None
        accept=[op for op in operations if op.get('direction')=='accept' and op.get('trigger')==trigger]
        if len(accept)!=1 or accept[0].get('id')!=binding['operation'] or accept[0].get('source_pi')!=binding['pi']:return None
        boundary=[b for b in boundaries if b.get('artifact')==binding['pi']]
        if len(boundary)!=1 or peer_binding.match_operation(boundary[0].get('peers',[boundary[0].get('peer')]),accept[0].get('peer'),binding['peer'])!='static':return None
        return binding
    except (ValueError,TypeError,KeyError,AttributeError):return None


def candidates(documents,process,fields,triggers,confirmed):
    from cat_compile_v2 import Blocked,parse_expr_text,inspect_expr,used_refs
    result={}
    if not confirmed:return result
    for doc in documents:
        if doc['kind']!='domain-spec' or doc['process']!=process or not doc['scope_verified']:continue
        for rule in doc['rules']:
            scope=rule.get('condition','')
            if rule.get('requirement')!=TOKEN or rule.get('verification_contract')!='cat:intrinsic-model/v1' or not scope.startswith(PREFIX):continue
            try:
                trigger,text=scope[len(PREFIX):].split(' ',1)
                if trigger not in triggers:continue
                expr=parse_expr_text(text);refs=used_refs(expr,{})
                if inspect_expr(expr,fields,{})!='boolean':continue
                obs=[k for k in refs if fields[k]['role']=='observation']
                if not obs or any(fields[k]['role'] not in ('state','observation') for k in refs):continue
                if any(trigger not in fields[k].get('available_on',[]) for k in obs):continue
                result.setdefault(trigger,{})[rule['id']]=expr
            except (Blocked,ValueError,TypeError,KeyError):continue
    return result


def dimensions(expressions,fields):
    from cat_compile_v2 import used_refs
    refs=set().union(*(used_refs(e,{}) for e in expressions))
    state=sorted(k for k in refs if fields[k]['role']=='state')
    obs=sorted(refs-set(state))
    sd=[typed.finite_values(fields[k]['domain'],max_values=LIMIT) for k in state]
    od=[typed.finite_values(fields[k]['domain'],max_values=LIMIT) for k in obs]
    if any(not d for d in sd+od) or prod(map(len,sd+od))>LIMIT:return None
    return state,sd,obs,od


def prove(documents,process,fields,triggers,confirmed):
    from cat_compile_v2 import Blocked,eval_expr
    result={}
    for trigger,rows in candidates(documents,process,fields,triggers,confirmed).items():
        try:
            dims=dimensions(rows.values(),fields)
            if dims is None:continue
            state,sd,obs,od=dims
            if all(any(all(eval_expr(expr,dict(zip(state+obs,a+b)),{}) is True for expr in rows.values())
                       for b in product(*od)) for a in product(*sd)):
                result[trigger]=rows
        except (Blocked,ValueError,TypeError,KeyError,ArithmeticError):continue
    return result


def independent_prove(documents,process,fields,triggers,confirmed):
    """Reconstruct the joint relation's projection, not Compiler's receipt."""
    from cat_compile_v2 import Blocked,eval_expr
    result={}
    for trigger,rows in candidates(documents,process,fields,triggers,confirmed).items():
        try:
            dims=dimensions(rows.values(),fields)
            if dims is None:continue
            state,sd,obs,od=dims
            allowed=list(product(*sd));covered=set()
            for cell in product(*(sd+od)):
                env=dict(zip(state+obs,cell))
                if all(eval_expr(expr,env,{}) is True for expr in rows.values()):
                    covered.update(i for i,values in enumerate(allowed) if typed.same(list(values),list(cell[:len(state)])))
            if len(covered)==len(allowed):result[trigger]=rows
        except (Blocked,ValueError,TypeError,KeyError,ArithmeticError):continue
    return result


def equivalent_witnesses(model, fields, rule, env, payload, constraints, allowed, expand):
    """Finite joint observations for one selected rule at fixed input/state.

    Compare complete alternatives as a set, never independent projections.
    Exact post-state and identical frames preserve later transitions. Keep
    structural or unproved coordinates fixed. No choices are read from a
    caller-supplied Model, Vector or driver.
    """
    import json
    from cat_compile_v2 import _bind_member_refs, eval_expr, parse_expr_text
    from catlib.semantic_transition_relation import OBS_TOKEN, OBS_PREFIX
    scopes = []
    proved = set()
    for proof in model.get('intrinsic_rule_proofs', []):
        if proof.get('requirement') != OBS_TOKEN:continue
        spec = json.loads(proof['scope'][len(OBS_PREFIX):])
        if spec.get('trigger') == rule['trigger']:
            proved.update(spec['observations'])
            scopes.append(spec['when'])
    names = sorted(proved.intersection(payload))
    dimensions = [typed.finite_values(fields[k]['domain'], LIMIT) for k in names]
    if not names or not all(dimensions) or prod(map(len, dimensions)) > LIMIT:
        return [payload]
    cuts = []
    for text in scopes:
        when = parse_expr_text(text)
        _bind_member_refs(when,fields)
        cuts.append((when, eval_expr(when,env,{})))
    definitions = {d['id']:d for d in model['definitions']}
    expected = {typed._signature(outcome) for outcome in allowed}
    choices = [payload]
    for values in product(*dimensions):
        change = dict(zip(names,values))
        if all(typed.same(env[k],v) for k,v in change.items()):continue
        trial = {**env, **change}
        if not all(eval_expr(expr,trial,definitions) is True for expr in constraints):continue
        if any(eval_expr(when,trial,{}) is not result for when,result in cuts):continue
        # Closed coverage proves uniqueness. Keep the selected guard and
        # therefore its operation binding and explicit output frame inventory.
        if eval_expr(rule['when'],trial,definitions) is not True:continue
        if {typed._signature(outcome) for outcome in expand(trial)} == expected:
            choices.append({**payload, **change})
    return choices
