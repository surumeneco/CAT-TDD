#!/usr/bin/env python3
"""Cross-Process typed composition check, independent from local Process closure.

Explicit bindings take precedence. Unique reciprocal declared operations
can resolve endpoints without a redundant group declaration; field identity
and runtime effects are never inferred from names or domains.
"""
from __future__ import annotations
import argparse
import hashlib
from pathlib import Path
import sys

from catlib import decimal_integer, peer_binding
import cat_compile_v2 as compiler

class CompositionError(ValueError):
    pass

def digest(data):
    return hashlib.sha256(data).hexdigest()

def _load(path):
    return decimal_integer.loads(Path(path).read_bytes())

def _bounds(model):
    out=[]
    for bound in model.get('pi_boundaries',[]):
        peers=bound.get('peers',[bound.get('peer')])
        if (not isinstance(peers,list) or not peers
                or any(not isinstance(x,str) or not x for x in peers)
                or len(set(peers))!=len(peers)
                or bound.get('peer')!=peers[0]):
            raise CompositionError('invalid PI peer specification')
        for peer in peers:
            directions=('send','receive') if bound['direction']=='bidirectional' else (bound['direction'],)
            for direction in directions:
                out.append({'source_process':model['process'],'source_pi':bound['artifact'],
                            'target_process':peer,'direction':direction})
    return out

def _bound(model,pi,peer,direction):
    return any(x['source_pi']==pi and x['target_process'] in (peer,peer_binding.ORIGIN)
               and x['direction']==direction for x in _bounds(model))


def _resolve_pi_comparisons(models, links):
    """Derive static comparison candidates from declared peers and Operations.

    A node includes Process, PI, Operation and direction. Peer context is
    retained in the candidate inventory, not used to guess type compatibility.
    Only a pair unique on both sides of the complete reciprocal inventory
    may be derived without a binding. A preexisting explicit binding need
    not be exclusive. Neither similar IDs nor matching Domains establish
    which fields correspond. Dynamic execution-origin is never made static.
    """
    def endpoint(node):
        return dict(zip(('process','pi','operation','direction'),node))

    inventory={}
    dynamic_inventory={}
    unresolved=[]
    for pid,model in sorted(models.items()):
        for edge in _bounds(model):
            pi,peer,direction=edge['source_pi'],edge['target_process'],edge['direction']
            role={'send':'provide','receive':'accept'}.get(direction)
            if role is None:
                raise CompositionError('unsupported PI boundary direction')
            operations=[op for op in model.get('pi_operations',[])
                        if op.get('source_pi')==pi and op.get('direction')==role]
            for op in operations:
                node=(pid,pi,op['id'],direction)
                if peer==peer_binding.ORIGIN or op.get('peer')==peer_binding.ORIGIN:
                    unresolved.append({'endpoint':endpoint(node),'peer':peer,'reason':'dynamic-peer'})
                    # A runtime-selected counterpart cannot establish uniqueness
                    # of a static pairing for a concrete peer.
                    for concrete in models:
                        if concrete!=pid and _operation(model,op['id'],pi,role,concrete)=='dynamic':
                            dynamic_inventory.setdefault((pid,concrete,direction),set()).add(node)
                elif _operation(model,op['id'],pi,role,peer)=='static':
                    if peer not in models:
                        unresolved.append({'endpoint':endpoint(node),'peer':peer,'reason':'external-peer'})
                    else:
                        inventory.setdefault((pid,peer,direction),set()).add(node)
    # An explicit correspondence may be many-to-many. Only static endpoints
    # appear in the static comparison graph. Validation of links by _link is
    # retained by the caller; this graph cannot certify typed compatibility.
    connections={}
    bound=set()
    for link in links:
        a=(link['source_process'],link['source_pi'],link['source_operation'],'send')
        b=(link['target_process'],link['target_pi'],link['target_operation'],'receive')
        if a not in inventory.get((a[0],b[0],'send'),set()) or b not in inventory.get((b[0],a[0],'receive'),set()):
            continue
        connections[a,b]={'origin':'explicit-binding','field_mapping_status':'declared'}
        bound.update(((a,b[0]),(b,a[0])))
    derived=[]
    for (pid,peer,direction),nodes in sorted(inventory.items()):
        reverse='receive' if direction=='send' else 'send'
        others=inventory.get((peer,pid,reverse),set())
        for node in sorted(nodes):
            if (node,peer) in bound:
                continue
            dynamic=dynamic_inventory.get((pid,peer,direction),set())|dynamic_inventory.get((peer,pid,reverse),set())
            if len(nodes)==len(others)==1 and not dynamic:
                other=next(iter(others))
                a,b=(node,other) if direction=='send' else (other,node)
                # With no fields at either cut there is literally no mapping
                # to declare. Otherwise an explicit inventory is still needed.
                fieldless=not any(f.get('source_pi')==n[1] and f.get('role')==role
                                  for n,role in ((a,'output'),(b,'input'))
                                  for f in models[n[0]].get('fields',[]))
                connections[a,b]={'origin':'unique-reciprocal-operation',
                                  'field_mapping_status':'not-needed' if fieldless else 'required'}
                if fieldless:
                    derived.append({'source_process':a[0],'source_pi':a[1],'source_operation':a[2],
                                    'target_process':b[0],'target_pi':b[1],'target_operation':b[2],
                                    'field_links':[]})
                else:
                    unresolved.append({'endpoint':endpoint(a),'counterpart':endpoint(b),
                                       'peer':b[0],'reason':'field-mapping-required'})
                bound.update(((a,b[0]),(b,a[0])))
            else:
                unresolved.append({'endpoint':endpoint(node),'peer':peer,
                                   'reason':'dynamic-counterpart' if dynamic else 'ambiguous-counterpart' if others else 'missing-counterpart',
                                   'candidates':[endpoint(x) for x in sorted(others|dynamic)]})
    # Connected components of resolved correspondences, not all PIs with
    # the same peer, same direction, name or type. Preserve operation cuts.
    neighbours={}
    for a,b in connections:
        neighbours.setdefault(a,set()).add(b)
        neighbours.setdefault(b,set()).add(a)
    # A shared PI defines a common state space, not peer-specific types.
    # Its single operation per concrete peer can identify the same cut in
    # the static comparison graph if the effective Presence inventories
    # agree. Do not conflate separate operations for one peer or turn a
    # differing declaration into a positive equivalence claim.
    by_pi={}
    for (pid,peer,direction),nodes in inventory.items():
        for node in nodes:
            by_pi.setdefault((pid,node[1],direction),{}).setdefault(peer,set()).add(node)
    shared=[]
    for (pid,pi,direction),peers in sorted(by_pi.items()):
        if len(peers)<2:continue
        if any(len(nodes)!=1 for nodes in peers.values()):
            unresolved.append({'process':pid,'pi':pi,'direction':direction,
                               'reason':'shared-pi-operation-cuts-ambiguous'})
            continue
        nodes=sorted(set().union(*peers.values()))
        role='output' if direction=='send' else 'input'
        fields=[f for f in models[pid].get('fields',[])
                if f.get('source_pi')==pi and f.get('role')==role]
        signatures={tuple(sorted((f['id'],_effective_presence(models[pid],node[2],f))
                                 for f in fields)) for node in nodes}
        if len(signatures)!=1:
            unresolved.append({'process':pid,'pi':pi,'direction':direction,
                               'reason':'shared-pi-peer-presence-equivalence-unproved',
                               'operations':[endpoint(n) for n in nodes]})
            continue
        # Do not invent a corresponding peer PI for a missing connection.
        connected=[n for n in nodes if n in neighbours]
        if len(connected)>1:
            shared.append(connected)
            for n in connected:
                neighbours[n].update(set(connected)-{n})
    groups=[];remaining=set(neighbours)
    while remaining:
        component=set();stack=[min(remaining)]
        while stack:
            node=stack.pop()
            if node in component:continue
            component.add(node);stack.extend(neighbours[node]-component)
        remaining-=component
        groups.append({'providers':[endpoint(n) for n in sorted(component) if n[3]=='send'],
                       'receivers':[endpoint(n) for n in sorted(component) if n[3]=='receive'],
                       'connections':[{'source':endpoint(a),'target':endpoint(b),**connections[a,b]}
                                      for a,b in sorted(connections) if a in component],
                       'shared_pi_operation_cuts':[[endpoint(n) for n in ns] for ns in shared
                                                   if set(ns)<=component],
                       'static_inclusion_status':'not-run'})
    return {'groups':groups,'unresolved':unresolved,'derived_bindings':derived}


def _check_static_pi_group(group,models,links,limit=65536):
    """Check declared state spaces, not selected TCE results or runtime delivery.

    Each mapped field equivalence class is a coordinate of the common space.
    For every provider's full valid tuple, test every receiver's constraints.
    Unrecorded field identities, unknown/oversize domains, nonlocal relations
    and unexplained surplus values remain inconclusive. This bounded proof
    does not establish provenance: the caller reports it as Model-only unless
    the exact Source assembly has independently conformed.
    """
    from itertools import product
    from math import prod
    from cat_compile_v2 import Blocked,eval_expr,used_refs
    from catlib import semantic_types as typed
    from catlib.semantic_named_types import _resolved
    def pending(reason):return {'model_inclusion_status':'inconclusive','reason':reason}
    def node(e):return tuple(e[k] for k in ('process','pi','operation','direction'))
    providers=[node(e) for e in group['providers']]
    receivers=[node(e) for e in group['receivers']]
    endpoint_fields={};constraints={};parent={}
    def find(k):
        while parent[k]!=k:
            parent[k]=parent[parent[k]];k=parent[k]
        return k
    def unite(a,b):
        a,b=find(a),find(b)
        if a!=b:parent[max(a,b)]=min(a,b)
    def counterexample(env):
        return {k:({'$cat_presence':'undefined'} if v is typed.UNDEFINED else v)
                for k,v in env.items() if v is not typed.MISSING}
    try:
        if not providers or not receivers:return pending('empty comparison group')
        for n in providers+receivers:
            pid,pi,op,direction=n;model=models[pid];role='output' if direction=='send' else 'input'
            fields={}
            for f in model.get('fields',[]):
                if f.get('source_pi')!=pi or f.get('role')!=role:continue
                if f['id'] in fields:return pending('duplicate endpoint field')
                typed.validate(f['domain'])
                if not _resolved(f['domain']):return pending('unresolved endpoint Domain')
                fields[f['id']]=f;parent[n,f['id']]=(n,f['id'])
            endpoint_fields[n]=fields
            defs={d['id']:d for d in model.get('definitions',[])}
            scopes=model.get('pi_constraint_scopes')
            if scopes is None and model.get('pi_constraints'):
                return pending('PI constraint owner not recorded')
            exprs=[]
            opposite={f['id'] for f in model.get('fields',[]) if f.get('source_pi')==pi
                      and f.get('role')==('input' if role=='output' else 'output')}
            for scope in scopes or []:
                if scope['source_pi']!=pi:continue
                expr=scope['expr'];refs=used_refs(expr,defs)
                if refs<=set(fields):exprs.append(expr)
                elif not refs<=opposite:return pending('constraint is not local to this direction')
            constraints[n]=(exprs,defs)
        # Exact field identity through explicit links and a shared PI's own
        # declaration. Never infer identity by Domain or unqualified name.
        for cuts in group.get('shared_pi_operation_cuts',[]):
            ns=[node(e) for e in cuts]
            for n in ns[1:]:
                if set(endpoint_fields[ns[0]])!=set(endpoint_fields[n]):return pending('shared PI field inventory differs')
                for f in endpoint_fields[n]:unite((ns[0],f),(n,f))
        bindings={(l['source_process'],l['source_pi'],l['source_operation'],l['target_process'],l['target_pi'],l['target_operation']):l for l in links}
        for c in group['connections']:
            a,b=node(c['source']),node(c['target'])
            if c['field_mapping_status']=='required':return pending('field correspondence is not declared')
            if c['field_mapping_status']=='not-needed':continue
            l=bindings[a[:3]+b[:3]]
            for mapping in l['field_links']:
                unite((a,mapping['source_field']),(b,mapping['target_field']))
        coordinates={n:{f:find((n,f)) for f in fs} for n,fs in endpoint_fields.items()}
        if any(len(set(cs.values()))!=len(cs) for cs in coordinates.values()):
            return pending('field correspondence collapses distinct fields at an endpoint')
        receiving_coords=set().union(*(set(coordinates[n].values()) for n in receivers))
        # Reasons belong to the declaring PI field, not individual links.
        # A correspondence at any validated destination suffices, including
        # another Operation cut of the same PI. A reason never supplies a
        # missing required input or weakens a receiving constraint.
        globally_mapped={(l['source_process'],l['source_pi'],mapping['source_field'])
                         for l in links for mapping in l['field_links']}
        for a in providers:
            for f,row in endpoint_fields[a].items():
                if (_effective_presence(models[a[0]],a[2],row)=='absent'
                        or coordinates[a][f] in receiving_coords
                        or (a[0],a[1],f) in globally_mapped):continue
                reason=row.get('definition_reason')
                if not isinstance(reason,str) or not reason.strip():
                    return pending('unmapped provided field requires definition reason: '+f)
        def nullness_classes(a,f,row):
            """A required nonfinite coordinate read only by null equality.

            Both endpoints must use only nullness of this coordinate; each
            class retains its entire Domain for the receiving inclusion check.
            A witness establishes a real counterexample or nonemptiness only.
            """
            from catlib.semantic_structural_copy import _example
            coordinate=coordinates[a][f]
            observed=False
            for n,cs in coordinates.items():
                matches=[name for name,key in cs.items() if key==coordinate]
                for name in matches:
                    exprs,defs=constraints[n]
                    def allowed(expr):
                        nonlocal observed
                        if name not in used_refs(expr,defs):return True
                        op,args=expr.get('op'),expr.get('args',[])
                        if op in ('and','or','not'):return all(allowed(x) for x in args)
                        if op in ('eq','ne') and (args==[{'ref':name},{'literal':None}]
                                or args==[{'literal':None},{'ref':name}]):
                            observed=True;return True
                        return False
                    if not all(allowed(e) for e in exprs):return None
            if not observed:return None
            domain=row['domain']
            while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
            if domain.get('type')=='nullable':
                inner=domain['of']
                if typed.contains(inner,None):return None
                parts=[{'type':'null'},inner]
            elif not typed.contains(domain,None):
                parts=[domain]
            else:return None
            result=[]
            for part in parts:
                vals=typed.finite_values(part,max_values=1)
                witness=vals[0] if vals else _example(part,empty=True)
                if not typed.contains(part,witness) or not typed.contains(row['domain'],witness):return None
                result.append((witness,part))
            return result

        def structural_fallback(reason):
            # Project only coordinates used by a constraint anywhere in the
            # comparison group. All remaining dimensions are independent;
            # their full Presence/Domain inclusion is a componentwise theorem,
            # not a sample-based proof. Keep a legal concrete witness solely
            # for nonemptiness and counterexamples.
            from catlib.semantic_subtyping import subset
            from catlib.semantic_structural_copy import _example
            constrained=any(exprs for exprs,_ in constraints.values())
            related={coordinates[n][f] for n,(exprs,defs) in constraints.items()
                     for expr in exprs for f in used_refs(expr,defs)}
            presence_states={'required':{'value'},'optional':{'missing','value'},
                             'absent':{'missing'},'undefined':{'undefined'}}
            def marginal_comparisons(excluded):
                comparisons=0
                for a in providers:
                    source_by_coordinate={c:endpoint_fields[a][f] for f,c in coordinates[a].items()}
                    for b in receivers:
                        for f,target_row in endpoint_fields[b].items():
                            coord=coordinates[b][f]
                            if coord in excluded:continue
                            source_row=source_by_coordinate.get(coord)
                            ps=presence_states[_effective_presence(models[a[0]],a[2],source_row)] if source_row is not None else {'missing'}
                            pt=presence_states[_effective_presence(models[b[0]],b[2],target_row)]
                            if not ps<=pt:return None
                            if 'value' in ps and subset(source_row['domain'],target_row['domain']) is not True:return None
                        comparisons+=1
                return comparisons
            comparisons=marginal_comparisons(related)
            if comparisons is None:return pending(reason)
            if not constrained:
                return {'model_inclusion_status':'proved','receiver_comparisons':comparisons,
                        'scope':'declared-structural-state-space-union-to-intersection'}
            # Require a nonempty independent factor. Do not drop even an
            # unmatched source field from the declared provider state.
            witnesses={}
            for a in providers:
                witnesses[a]={}
                for f,row in endpoint_fields[a].items():
                    if coordinates[a][f] in related:continue
                    presence=_effective_presence(models[a[0]],a[2],row)
                    if presence in ('optional','absent'):value=typed.MISSING
                    elif presence=='undefined':value=typed.UNDEFINED
                    elif presence=='required':
                        domain=row['domain']
                        values=typed.finite_values(domain,max_values=1)
                        value=values[0] if values else _example(domain,empty=True)
                    else:return pending('unsupported Presence')
                    if not typed.check_presence(row['domain'],presence,value)[1]:
                        return pending('independent provider factor has no verified witness')
                    witnesses[a][f]=value
            result=finite_check(witnesses)
            if result['model_inclusion_status']!='inconclusive':return result
            # A full marginal inclusion theorem remains valid under a
            # provider restriction. If a receiver has constraints, require
            # each of its conjuncts to be an identical provider conjunct
            # after explicit field correspondence. No TCE/witness narrows
            # a declared Domain, and unsupported implication stays open.
            full=marginal_comparisons(set())
            if full is None:return result
            from cat_compile_v2 import inspect_expr
            from catlib import logical_guard, typed_domain_rule as rules
            from catlib.independent_effect_proof import _index_predicate, _typed_rule_symbolic
            def canonical(expr,n):
                if set(expr)=={'ref'}:
                    ref=expr['ref']
                    return ('coordinate',coordinates[n][ref]) if ref in coordinates[n] else ('local',ref)
                if set(expr)=={'literal'}:return ('literal',decimal_integer.dumps(expr['literal'],sort_keys=True,ensure_ascii=False))
                if set(expr)!={'op','args'}:raise ValueError('unsupported structural constraint identity')
                return (expr['op'],tuple(canonical(a,n) for a in expr['args']))
            def conjuncts(expr):
                if expr.get('op')=='and':
                    for child in expr['args']:yield from conjuncts(child)
                else:yield expr
            scopes={};keys={}
            try:
                for n in providers+receivers:
                    exprs,defs=constraints[n]
                    # Direction-local proof coordinates only; the actual
                    # output/accept cut and stored Source are not rewritten.
                    scope={f:{**row,'role':'input','presence':_effective_presence(models[n[0]],n[2],row)}
                           for f,row in endpoint_fields[n].items()}
                    scopes[n]=scope
                    for expr in exprs:
                        if any(scope[f]['presence']!='required' for f in used_refs(expr,defs)):return result
                        if rules.has_call(expr,defs):
                            if not rules.prove_predicate(expr,scope,defs,_typed_rule_symbolic,inspect_expr):return result
                        elif inspect_expr(expr,scope,defs)!='boolean' or not _index_predicate(expr,scope,{'literal':True}):return result
                    keys[n]=set()
                    for expr in exprs:
                        for atom in conjuncts(expr):
                            # Calls may have different definitions at the two
                            # endpoints; only direct AST identity is admitted.
                            if any(x.get('op')=='call' for x in logical_guard.nodes(atom)):
                                if n in receivers:return result
                                continue
                            keys[n].add(canonical(atom,n))
                if any(not keys[b]<=keys[a] for a in providers for b in receivers):return result
                # Nonemptiness only: independently find a legal provider
                # state satisfying the original constraints. No finite
                # sample supplies the universal inclusion argument.
                for a in providers:
                    names=sorted(scopes[a]);exprs,defs=constraints[a]
                    dims=[[witnesses[a][f]] if f in witnesses[a] else logical_guard.field_candidates(scopes[a][f],exprs,defs)
                          for f in names]
                    if not all(dims):return result
                    from itertools import islice
                    if not any(all(eval_expr(e,env,defs) is True for e in exprs)
                               for values in islice(logical_guard.witness_rows(dims),limit)
                               for env in [dict(zip(names,values))]):return result
            except (Blocked,typed.DomainError,ValueError,KeyError,TypeError,ArithmeticError,RecursionError):return result
            return {'model_inclusion_status':'proved','receiver_comparisons':full,
                    'provider_nonempty_witnesses':len(providers),
                    'scope':'declared-structural-constraint-implication-union-to-intersection'}

        def finite_check(witnesses=None):
            factorized=witnesses is not None
            comparisons=0;states=0;budget_used=0;used_nullness=False
            def fallback(reason):return pending(reason) if factorized else structural_fallback(reason)
            for a in providers:
                model=models[a[0]];fs=endpoint_fields[a];names=sorted(fs);dims=[];abstract_fields=set()
                for f in names:
                    row=fs[f];presence=_effective_presence(model,a[2],row)
                    if presence not in ('required','optional','absent','undefined'):return pending('unsupported Presence')
                    if factorized and f in witnesses[a]:values=[witnesses[a][f]]
                    elif presence=='absent':values=[typed.MISSING]
                    elif presence=='undefined':values=[typed.UNDEFINED]
                    else:
                        values=typed.finite_values(row['domain'],max_values=limit)
                        if values is None:
                            if not factorized:return fallback('nonfinite provider Domain')
                            if presence!='required':return pending('nonfinite constrained Presence')
                            values=nullness_classes(a,f,row)
                            if values is None:return pending('nonfinite provider Domain')
                            abstract_fields.add(f);used_nullness=True
                        if not values:return pending('empty provider Domain')
                        if presence=='optional':values=[typed.MISSING,*values]
                    dims.append(values)
                budget_used+=prod(map(len,dims))*len(receivers)
                if budget_used>limit:
                    return fallback('static state-space comparison capacity exceeded')
                exprs,defs=constraints[a];valid=0
                for values in product(*dims):
                    env={f:(v[0] if f in abstract_fields else v) for f,v in zip(names,values) if v is not typed.MISSING}
                    class_domains={coordinates[a][f]:v[1] for f,v in zip(names,values) if f in abstract_fields}
                    results=[eval_expr(e,env,defs) for e in exprs]
                    if any(type(v) is not bool for v in results):return pending('nonboolean provider constraint')
                    if not all(results):continue
                    valid+=1;states+=1
                    common={coordinates[a][f]:v for f,v in env.items()}
                    for b in receivers:
                        received={f:common[c] for f,c in coordinates[b].items() if c in common}
                        exprs_b,defs_b=constraints[b]
                        compatible=all(typed.check_presence(row['domain'],_effective_presence(models[b[0]],b[2],row),
                                                            received.get(f,typed.MISSING))[1]
                                       for f,row in endpoint_fields[b].items())
                        checks=[eval_expr(e,received,defs_b) for e in exprs_b] if compatible else []
                        if any(type(v) is not bool for v in checks):return pending('nonboolean receiver constraint')
                        if not compatible or not all(checks):
                            result={'model_inclusion_status':'refuted','reason':'declared provider state violates receiving PI',
                                    'source':group_endpoint(a),'target':group_endpoint(b),
                                    'provider_state':counterexample(env),'receiver_state':counterexample(received)}
                            # Factorized witnesses may use an exact carrier not
                            # representable by the existing JSON counterexample.
                            # Never issue an unserializable or approximated receipt.
                            if factorized:
                                try:decimal_integer.dumps(result,allow_nan=False)
                                except (TypeError,ValueError):return pending('factorized counterexample transport unsupported')
                            return result
                        # Checking only the witness is insufficient: every
                        # value in each retained nonfinite class must fit.
                        if class_domains:
                            from catlib.semantic_subtyping import subset
                            for f,row in endpoint_fields[b].items():
                                coord=coordinates[b][f]
                                if coord in class_domains and subset(class_domains[coord],row['domain']) is not True:
                                    return pending('nonfinite nullness class Domain inclusion unproved')
                        comparisons+=1
                if not valid:return pending('no valid declared provider state; cannot certify inconsistent/empty PI')
            return {'model_inclusion_status':'proved',
                    ('provider_projected_states_checked' if factorized else 'provider_states_checked'):states,
                    'receiver_comparisons':comparisons,
                    'scope':('declared-nullness-factorized-state-space-union-to-intersection' if used_nullness else
                             'declared-factorized-state-space-union-to-intersection' if factorized else
                             'declared-finite-state-space-union-to-intersection')}
        return finite_check()
    except (Blocked,typed.DomainError,ValueError,KeyError,TypeError,ArithmeticError,RecursionError):
        return pending('unsupported static PI expression or state space')


def group_endpoint(node):
    return dict(zip(('process','pi','operation','direction'),node))

def _field(model,id_,role,pi):
    entries=[f for f in model.get('fields',[])
             if f.get('id')==id_ and f.get('role')==role and f.get('source_pi')==pi]
    if len(entries)!=1:
        raise CompositionError('missing/ambiguous '+role+' field '+id_+
                               ' owned by PI '+pi+' in '+model['process'])
    return entries[0]

def _operation(model,id_,source_pi,role,peer):
    # Static operations identify one peer; @execution-origin resolves to the
    # initiating Process of each run. Static composition alone cannot prove it.
    matches=[x for x in model.get('pi_operations',[])
             if x.get('id')==id_ and x.get('source_pi')==source_pi
             and x.get('direction')==role]
    boundaries=[b for b in model.get('pi_boundaries',[])
                if b.get('artifact')==source_pi]
    if len(matches)!=1 or len(boundaries)!=1:
        return False
    bound=boundaries[0]
    peers=bound.get('peers',[bound.get('peer')])
    if (not isinstance(peers,list) or not peers or len(peers)!=len(set(peers))
            or bound.get('peer')!=peers[0]):
        return False
    return peer_binding.match_operation(peers,matches[0].get('peer'),peer)

def _effective_presence(model, operation, field):
    """Read the Presence of a field for the *linked* PI Operation.

    A PI-wide Presence is only the default. The compiler keeps explicit
    Operation Presence separately in `operation_presence`, so treating the
    base Field row as the transferred value can accept a missing required
    value (or falsely reject an optional receiver).
    """
    matches=[row for row in model.get('operation_presence', [])
             if row.get('source_pi')==field.get('source_pi')
             and row.get('operation')==operation
             and row.get('field')==field.get('id')]
    if len(matches)>1:
        raise CompositionError('ambiguous operation Presence for '+field['id'])
    return matches[0]['presence'] if matches else field.get('presence','required')


# Re-export for compatibility with existing composition callers/tests.
from catlib.semantic_subtyping import subset as _type_subset


def _link(binding,models,allow_marginal_mismatch=False):
    source=models.get(binding['source_process'])
    target=models.get(binding['target_process'])
    if source is None or target is None:raise CompositionError('binding targets a missing Process')
    a=binding['source_pi'];b=binding['target_pi']
    if not _bound(source,a,target['process'],'send'):
        raise CompositionError('source PI has no declared send boundary')
    if not _bound(target,b,source['process'],'receive'):
        raise CompositionError('target PI has no declared receive boundary')
    source_op=binding.get('source_operation')
    target_op=binding.get('target_operation')
    if source_op is None or target_op is None:
        raise CompositionError('connection must name both source and target operations')
    source_binding=_operation(source,source_op,a,'provide',target['process'])
    if not source_binding:
        raise CompositionError('source operation is not provided by its PI or assigned to peer')
    target_binding=_operation(target,target_op,b,'accept',source['process'])
    if not target_binding:
        raise CompositionError('target operation is not accepted by its PI or assigned to peer')
    fields=binding.get('field_links')
    # An explicit empty inventory is legitimate when the linked Operations
    # transfer no field values (all relevant fields are absent). Do not
    # confuse this with an omitted binding inventory, and do not skip the
    # unmapped source/target Field checks below.
    if not isinstance(fields,list):
        raise CompositionError('connection requires typed field links')
    seen=set();seen_targets=set();checks=[]
    for mapping in fields:
        if not isinstance(mapping,dict) or set(mapping)!={'source_field','target_field'}:
            raise CompositionError('field link must identify both endpoints')
        pair=(mapping['source_field'],mapping['target_field'])
        if pair in seen:raise CompositionError('duplicate field binding')
        if pair[1] in seen_targets:
            raise CompositionError('ambiguous target field binding')
        seen.add(pair);seen_targets.add(pair[1])
        f=_field(source,pair[0],'output',a)
        t=_field(target,pair[1],'input',b)
        f_presence=_effective_presence(source,source_op,f)
        t_presence=_effective_presence(target,target_op,t)
        # Presence is independent of type/nullability: a producer's possible
        # states must be accepted by the consumer, including missing/undefined.
        states={'required':{'value'},'optional':{'missing','value'},
                'absent':{'missing'},'undefined':{'undefined'}}
        if f_presence not in states or t_presence not in states:
            raise CompositionError('unsupported boundary presence')
        presences_ok=states[f_presence].issubset(states[t_presence])
        # Absence-only/undefined-only sources have no value to type-check.
        # Their declared Domains are irrelevant, not mutually incompatible.
        transfers_value='value' in states[f_presence]
        inclusion=_type_subset(f['domain'],t['domain']) if transfers_value else True
        mismatch=inclusion is False or not presences_ok
        if mismatch and not allow_marginal_mismatch:
            raise CompositionError('typed/presence mismatch on '+pair[0]+' -> '+pair[1])
        # A marginal mismatch may be explained by a proven source-bound
        # constraint on the entire PI state space, never by a TCE sample.
        proof='marginal-mismatch' if mismatch else 'matched' if inclusion is True else 'inconclusive'
        checks.append({'source_field':f['id'],'target_field':t['id'],
                       'type':f['domain'],'target_type':t['domain'],
                       'presence':(f_presence,t_presence),'status':proof,
                       'value_domain_proof':('proved' if transfers_value and inclusion is True
                                             else 'not-applicable' if not transfers_value
                                             else 'inconclusive')})
    # A field link is a declared connection, not an implicit projection.
    # An extra required/optional/undefined output cannot be silently omitted
    # merely because every receiver Input is bound or accepts missing.
    seen_sources={source_id for source_id,_ in seen}
    unmapped_source_fields=sorted(f['id'] for f in source.get('fields',[])
        if f.get('role')=='output' and f.get('source_pi')==a
        and _effective_presence(source,source_op,f)!='absent'
        and f.get('id') not in seen_sources)
    # An explicit link inventory with no corresponding producer field supplies
    # missing, not undefined or an invented value. Keep accepted omissions
    # distinct from unresolved links. Operation overrides take precedence.
    unprovided_target_fields=[];unmapped_target_fields=[]
    for f in target.get('fields',[]):
        if f.get('role')!='input' or f.get('source_pi')!=b or f['id'] in seen_targets:
            continue
        presence=_effective_presence(target,target_op,f)
        if presence not in ('required','optional','absent','undefined'):
            raise CompositionError('unsupported boundary presence')
        (unprovided_target_fields if presence in ('optional','absent')
         else unmapped_target_fields).append(f['id'])
    unprovided_target_fields.sort();unmapped_target_fields.sort()
    return {'source_process':source['process'],'target_process':target['process'],
            'source_pi':a,'target_pi':b,'source_operation':source_op,
            'target_operation':target_op,'field_links':checks,
            'unmapped_target_fields':unmapped_target_fields,
            'unprovided_target_fields':unprovided_target_fields,
            'unmapped_source_fields':unmapped_source_fields,
            'operation_peer_binding':{'source':source_binding,'target':target_binding},
            'status':'structurally-matched' if not unmapped_source_fields and not unmapped_target_fields
                    and source_binding=='static' and target_binding=='static'
                    and all(c['status']=='matched' for c in checks) else 'inconclusive',
            'external_effects_verified':False}

def _effect_claim_consistent(model):
    """Require exact declared Effect receipts before accepting local closure.

    This checks internal receipt consistency only, not independent source-to-
    model or implementation conformance. Missing/foreign/extra proof keys are
    not evidence of a locally closed Process.
    """
    rules=model.get('rules',[])
    if not isinstance(rules,list):
        return False
    expected=[]
    for rule in rules:
        if not isinstance(rule,dict) or not isinstance(rule.get('source_artifact'),str) or not isinstance(rule.get('id'),str):
            return False
        outcomes=rule.get('allowed')
        if not isinstance(outcomes,list):
            return False
        for outcome_number,outcome in enumerate(outcomes,1):
            if not isinstance(outcome,dict):
                return False
            writes=outcome.get('write',[])
            if not isinstance(writes,list):
                return False
            for write_number,write in enumerate(writes,1):
                if not isinstance(write,dict) or not isinstance(write.get('target'),str):
                    return False
                expected.append(f"{rule['source_artifact']}#{rule['id']}:{outcome_number}:{write_number}:{write['target']}")
    if len(expected)!=len(set(expected)):
        return False
    proofs=model.get('effect_checks')
    unresolved=model.get('unverified_effect_ids')
    if not expected and proofs is None and unresolved is None:
        return True  # legacy synthetic models with no declared Effects
    return (isinstance(proofs,dict)
            and set(proofs)==set(expected)
            and all(isinstance(proofs[key],dict) and proofs[key].get('result')=='proved'
                    for key in expected)
            and unresolved==[])


def _local_claim_consistent(model):
    """Check local closure receipts for internal contradictions, not Source conformance.

    Full Process Closure and independent Source->Model Conformance must be
    checked separately; this structural composition does not replace them.
    """
    checks=model.get('coverage_checks')
    return (model.get('status')=='confirmed'
            and model.get('coverage_requirement')=='closed'
            and model.get('coverage_claim')=='closed'
            and isinstance(checks,dict) and bool(checks)
            and all(isinstance(v,dict) and v.get('result')=='proved'
                    for v in checks.values())
            and model.get('unverified_rule_ids')==[]
            and _effect_claim_consistent(model)
            and model.get('unresolved_domains')==[]
            and model.get('unresolved_interfaces',[])==[]
            and model.get('presence_unproven')==[])

def _unverified_external_action_effects(model):
    """Find Source-model Action writes, not observed external completions.

    The local Effect proof checks only declared Domain membership; it never
    verifies the external target performed the action. Inspect declared writes
    rather than all Action capabilities, some of which are intentionally unused.
    """
    actions={f.get('id') for f in model.get('fields',[])
             if isinstance(f,dict) and f.get('role')=='action'}
    result=[]
    for rule in model.get('rules',[]):
        if not isinstance(rule,dict):
            continue
        for outcome_index,outcome in enumerate(rule.get('allowed',[]),1):
            if not isinstance(outcome,dict):
                continue
            for write_index,write in enumerate(outcome.get('write',[]),1):
                if isinstance(write,dict) and write.get('target') in actions:
                    result.append(f"{rule.get('source_artifact')}#{rule.get('id')}:{outcome_index}:{write_index}:{write['target']}")
    return sorted(result)


def composition_source_inputs(binding_path):
    """Resolve and hash an optional exact Source assembly for each linked model.

    The manifest and every referenced file must stay within its directory.
    Return paths for independent validation and for formal receipt freshness.
    """
    path=Path(binding_path).resolve(strict=True)
    binding=_load(path)
    assemblies=binding.get('source_assemblies')
    if assemblies is None:return {},{}
    if not isinstance(assemblies,dict) or not assemblies:
        raise CompositionError('source_assemblies must be a nonempty Process map')
    resolved={};hashes={}
    for process,assembly in assemblies.items():
        if not isinstance(assembly,dict) or not {'process','pis','tces'}<=set(assembly)<= {'process','pis','tces','domain_rule','common_rules','domain_specs'}:
            raise CompositionError('invalid composition Source assembly')
        resolved[process]={};hashes[process]={}
        for key,entries in assembly.items():
            singular=key in ('process','domain_rule')
            if singular:entries=[entries]
            if not isinstance(entries,list) or (key in ('pis','tces') and not entries):
                raise CompositionError('invalid composition Source inventory')
            paths=[]
            for i,entry in enumerate(entries):
                if not isinstance(entry,dict) or set(entry)!={'path','sha256'} or not isinstance(entry['path'],str) or Path(entry['path']).is_absolute():
                    raise CompositionError('invalid composition Source path/hash')
                local=path.parent/entry['path'];source=local.resolve(strict=True)
                if not source.is_relative_to(path.parent) or local.is_symlink() or not source.is_file():
                    raise CompositionError('composition Source escapes manifest root')
                observed=digest(source.read_bytes())
                if observed!=entry['sha256']:raise CompositionError('composition Source hash mismatch: '+entry['path'])
                paths.append(source)
                hashes[process][key+':'+str(i)]={'path':str(source),'sha256':observed}
            resolved[process][key]=paths[0] if singular else paths
    return resolved,hashes


def _conform_sources(models,model_files,assemblies,model_hashes,require_local_closure=True):
    from cat_model_conformance import validate
    from cat_compile_v2 import Blocked
    if set(models)!=set(assemblies):raise CompositionError('Source assembly Process inventory mismatch')
    result={}
    for process,entry in assemblies.items():
        try:
            proof=validate(entry['process'],entry['pis'],entry['tces'],model_files[process],
                           entry.get('domain_rule'),entry.get('common_rules',[]),entry.get('domain_specs',[]),
                           reconstructed=models[process] if compiler.is_markdown_model(model_files[process]) else None)
        except (Blocked,ValueError,KeyError,TypeError) as exc:
            raise CompositionError('Source-to-Model conformance failed: '+process) from exc
        if (proof['status']!='passed' or proof['model_sha256']!=model_hashes[process]
                or (require_local_closure and not _local_claim_consistent(models[process]))):
            raise CompositionError('Source-to-Model conformance failed: '+process)
        # Source-to-Model identity and behavioral closure are independent.
        # Retain an honest Draft Model for static PI checks, but require the
        # complete declared PI inventory; never infer absent interfaces.
        model=models[process]
        interfaces=model.get('process_interfaces',[])
        pi_ids=[b['artifact'] for b in model.get('pi_boundaries',[])]
        if len(interfaces)!=len(set(interfaces)) or len(pi_ids)!=len(set(pi_ids)) or set(interfaces)!=set(pi_ids):
            raise CompositionError('incomplete Source PI inventory: '+process)
        result[process]=proof
    return result


def _origin_context(link, bindings, models):
    """Validate a conditional static instantiation, never runtime identity."""
    context=link.get('execution_origin')
    if context is None:return None
    keys={'process','request_source_operation','request_target_operation'}
    if not isinstance(context,dict) or set(context)!=keys or any(not isinstance(v,str) or not v for v in context.values()):
        raise CompositionError('invalid execution-origin context')
    checked=_link(link,models)
    kinds=checked['operation_peer_binding']
    if sorted(kinds.values())!=['dynamic','static']:
        raise CompositionError('execution-origin context requires exactly one dynamic endpoint')
    origin=context['process']
    if kinds['target']=='dynamic':
        if origin!=link['source_process'] or context['request_source_operation']!=link['source_operation'] or context['request_target_operation']!=link['target_operation']:
            raise CompositionError('execution-origin request scope mismatch')
    else:
        if origin!=link['target_process']:
            raise CompositionError('execution-origin response peer mismatch')
        matches=[q for q in bindings if q.get('source_process')==origin and q.get('target_process')==link['source_process']
                 and q.get('source_pi')==link['target_pi'] and q.get('target_pi')==link['source_pi']
                 and q.get('source_operation')==context['request_source_operation'] and q.get('target_operation')==context['request_target_operation'] and q.get('execution_origin')==context]
        if len(matches)!=1:raise CompositionError('execution-origin response lacks unique paired request')
        request=_link(matches[0],models)
        if request['operation_peer_binding']!={'source':'static','target':'dynamic'} or request['unmapped_source_fields'] or request['unmapped_target_fields'] or any(c['status']!='matched' for c in request['field_links']):
            raise CompositionError('execution-origin paired request is not structurally compatible')
        provider=models[link['source_process']]
        ops=provider['pi_operations']
        accepted=[op for op in ops if op['direction']=='accept' and op['source_pi']==link['source_pi'] and op['id']==context['request_target_operation']]
        provided=[op for op in ops if op['direction']=='provide' and op['source_pi']==link['source_pi'] and op['id']==link['source_operation']]
        if len(accepted)!=1 or len(provided)!=1 or not accepted[0].get('trigger') or accepted[0]['trigger']!=provided[0].get('trigger'):
            raise CompositionError('execution-origin response is not at the paired request cut')
        # Multiple accepted operations at the cut do not establish correlation.
        if sum(op['direction']=='accept' and op.get('trigger')==accepted[0]['trigger'] for op in ops)!=1:
            raise CompositionError('execution-origin request cut is ambiguous')
    return dict(context)


def _check_finite_connection(link,models):
    """Preserve the full correlated output tuple, not independent field ranges.

    Only after independently conformed Sources. Check all producer's declared
    finite local outcomes against the receiving Operation's PI constraints.
    No delivery, scheduling, or external Effect claim is made.
    """
    from itertools import product
    from math import prod
    from cat_compile_v2 import (Blocked,eval_expr,used_refs,effect_assignments,_active_pi_constraints,
        _guard_invariant_exprs,_presence_accepted_operation)
    from catlib import semantic_types as typed
    def pending(reason):return {'relation_status':'inconclusive','relation_reason':reason}
    if link['status']!='structurally-matched' and not (link.get('execution_origin_context') and not link['unmapped_source_fields'] and not link['unmapped_target_fields'] and all(c['status']=='matched' for c in link['field_links'])):return pending('connection is not statically and structurally matched')
    source=models[link['source_process']];target=models[link['target_process']]
    sf={f['id']:f for f in source['fields']};tf={f['id']:f for f in target['fields']}
    pairs=[(x['source_field'],x['target_field']) for x in link['field_links']]
    so=next(op for op in source['pi_operations'] if op['id']==link['source_operation'] and op['source_pi']==link['source_pi'])
    to=next(op for op in target['pi_operations'] if op['id']==link['target_operation'] and op['source_pi']==link['target_pi'])
    declared=[row for row in source.get('output_frames',[]) if row['source_pi']==so['source_pi']]
    active={(row['rule'],row['outcome']) for row in declared if row['operation']==so['id']}
    if declared:
        cuts={row['trigger'] for row in declared if row['operation']==so['id']}
        if len(cuts)!=1:return pending('producer lacks a unique explicit outbound cut')
        trigger=next(iter(cuts))
    else:trigger=so.get('trigger')
    if not trigger or not to.get('trigger'):return pending('connection lacks explicit Trigger')
    if not declared:
        providers=[op for op in source['pi_operations'] if op['direction']=='provide' and op.get('trigger')==trigger]
        if len(providers)!=1:return pending('producer Trigger lacks a unique provided Operation')
    if any(_effective_presence(source,so['id'],sf[a])!='required' or _effective_presence(target,to['id'],tf[b])!='required' for a,b in pairs):
        return pending('finite relation v1 requires required linked values')
    output_fields={a for a,b in pairs};input_fields={b for a,b in pairs}
    # The accepted unprovided fields are intentionally absent from received.
    # Presence predicates observe missing; ordinary reads still fail closed.
    input_fields.update(link['unprovided_target_fields'])
    rows=[r for r in source['rules'] if r['trigger']==trigger]
    try:
        source_constraints=[*_active_pi_constraints(source,trigger),*_guard_invariant_exprs(source.get('intrinsic_rule_proofs',[])).values()]
        receiving=_active_pi_constraints(target,to['trigger'])
        if any(not used_refs(c,{})<=input_fields for c in receiving):return pending('receiving constraint reads unbound field')
        refs=set().union(*(used_refs(e,{}) for e in [*source_constraints,*(r['when'] for r in rows)]))
        for r in rows:
            for outcome in r['allowed']:
                for w in outcome['write']:
                    if w['target'] in output_fields:refs.update(used_refs(w['expr'],{}))
        accepted,ambiguous=_presence_accepted_operation(source['pi_operations'],trigger)
        if ambiguous:return pending('producer has ambiguous accepted Operation')
        names=sorted(refs);dims=[]
        for k in names:
            field=sf[k]
            if field['role']!='state' and not (field['role']=='input' and accepted and field.get('source_pi')==accepted['source_pi'] and _effective_presence(source,accepted['id'],field)=='required'):
                return pending('producer depends on unavailable or nonrequired value')
            if field['domain']['type'] not in ('boolean','enum','integer'):return pending('non-finite scalar relation')
            dims.append(typed.finite_values(field['domain']))
        if any(not d for d in dims) or prod(map(len,dims))>65536:return pending('finite relation capacity exceeded')
        count=0
        for values in product(*dims):
            env=dict(zip(names,values))
            if not all(eval_expr(c,env,{}) is True for c in source_constraints):continue
            selected=[r for r in rows if eval_expr(r['when'],env,{}) is True]
            if len(selected)!=1:return pending('producer Guard is not uniquely covered')
            for n,outcome in enumerate(selected[0]['allowed'],1):
                if declared and (selected[0]['id'],n) not in active:continue
                for outputs in effect_assignments(outcome,env,{},output_fields):
                    if set(outputs)!=output_fields:return pending('producer did not emit the entire linked tuple')
                    received={b:outputs[a] for a,b in pairs}
                    if any(not typed.contains(tf[k]['domain'],v) for k,v in received.items()) or any(eval_expr(c,received,{}) is not True for c in receiving):
                        return {'relation_status':'refuted','relation_counterexample':received,
                                'relation_source_rule':selected[0]['id'],
                                'relation_reason':'producer allowed tuple violates receiving Operation relation'}
                    count+=1
        if not count:return pending('no nonempty producer relation')
        return {'relation_status':'proved','relation_scope':('conditional-execution-origin-local-output-to-input-constraint-inclusion' if link.get('execution_origin_context') else 'source-bound-local-output-to-input-constraint-inclusion'),
                'relation_outcomes_checked':count}
    except (Blocked,ValueError,KeyError,TypeError,ArithmeticError):return pending('unsupported finite relation expression')


def _composition_model(path, raw, sha256, hashes, assemblies):
    if not compiler.is_markdown_model(path):
        return decimal_integer.loads(raw)
    candidates = [pid for pid, expected in hashes.items() if expected == sha256]
    if len(candidates) != 1 or candidates[0] not in assemblies:
        raise CompositionError('Markdown needs one matching model_sha256 and source_assemblies entry')
    pid = candidates[0]
    entry = assemblies[pid]
    try:
        model = compiler.load(entry['process'], entry['pis'], entry['tces'],
                              entry.get('domain_rule'), False, entry.get('common_rules', []),
                              entry.get('domain_specs', []), allow_partial=True)
        if model['process'] != pid or compiler.render_model_markdown(model).encode('utf-8') != raw:
            raise CompositionError('Markdown differs from canonical Source rendering: ' + pid)
    except compiler.Blocked as exc:
        raise CompositionError('cannot reconstruct Markdown from Source: ' + pid) from exc
    return model


def compose(model_paths,binding_path=None):
    if len(model_paths)<2:raise CompositionError('composition requires >=2 Processes')
    binding={'schema':'cat-process-bindings/v1','links':[]}
    binding_hash=None
    if binding_path is not None:
        raw=Path(binding_path).read_bytes();binding=decimal_integer.loads(raw)
        binding_hash=digest(raw)
    if (not isinstance(binding, dict) or binding.get('schema')!='cat-process-bindings/v1'
            or not isinstance(binding.get('links'),list) or not isinstance(binding.get('model_sha256',{}),dict)):
        raise CompositionError('invalid composition binding schema')
    assemblies,source_hashes = ({},{}) if binding_path is None else composition_source_inputs(binding_path)
    models={};hashes={};model_files={}
    for path in model_paths:
        raw=Path(path).read_bytes()
        sha256=digest(raw)
        model=_composition_model(path,raw,sha256,binding.get('model_sha256',{}),assemblies)
        pid=model.get('process') if isinstance(model,dict) else None
        if not isinstance(pid,str) or not pid or pid in models:
            raise CompositionError('duplicate or missing Process ID')
        models[pid]=model;hashes[pid]=sha256;model_files[pid]=path
    if binding.get('model_sha256',hashes)!=hashes:
        raise CompositionError('composition model hash mismatch')
    source_conformance={}
    if assemblies:
        if binding.get('model_sha256')!=hashes:
            raise CompositionError('Source-bound composition requires exact model hash inventory')
        source_conformance=_conform_sources(models,model_files,assemblies,hashes,require_local_closure=False)
        if composition_source_inputs(binding_path)[1]!=source_hashes:
            raise CompositionError('composition Source changed during conformance')
    if binding_path is not None and digest(Path(binding_path).read_bytes()) != binding_hash:
        raise CompositionError('composition binding changed during conformance')
    local_conformance={pid for pid in source_conformance if _local_claim_consistent(models[pid])}
    def relation(verified):
        if {verified['source_process'],verified['target_process']}<=local_conformance:
            return _check_finite_connection(verified,models)
        return {'relation_status':'inconclusive','relation_reason':'local behavioral closure not proved'}
    edges=[]
    for model in models.values():edges.extend(_bounds(model))
    unresolved=[];proven=[];seen=set()
    for link in binding['links']:
        if not isinstance(link,dict):
            raise CompositionError('link record required')
        key=(link.get('source_process'),link.get('source_pi'),link.get('target_process'),
             link.get('target_pi'),link.get('source_operation'),link.get('target_operation'))
        if key in seen:raise CompositionError('duplicate connection link')
        seen.add(key)
        verified=_link(link,models,allow_marginal_mismatch=bool(source_conformance))
        if source_conformance:
            context=_origin_context(link,binding['links'],models)
            if context is not None:
                verified['execution_origin_context']=context
                verified['conditional_structure_status']=('proved' if not verified['unmapped_source_fields'] and not verified['unmapped_target_fields'] and all(c['status']=='matched' for c in verified['field_links']) else 'inconclusive')
            verified.update(relation(verified))
        elif link.get('execution_origin') is not None:raise CompositionError('execution-origin context requires independently conformed Sources')
        proven.append(verified)
    resolution=_resolve_pi_comparisons(models,binding['links'])
    for link in resolution['derived_bindings']:
        verified=_link(link,models)
        verified['binding_origin']='unique-reciprocal-operation'
        if source_conformance:
            verified.update(relation(verified))
        proven.append(verified)
    for group in resolution['groups']:
        proof=_check_static_pi_group(group,models,binding['links'])
        group['static_pi_proof']=proof
        group['static_inclusion_status']=(proof['model_inclusion_status'] if source_conformance else 'inconclusive')
        group['static_evidence_scope']='source-bound' if source_conformance else 'model-only'
    # Preserve legacy strict rejection for undeclared or truly incompatible
    # marginals. The only exception is a complete, Source-bound proof of
    # the comparison group, which does not grant a runtime structural pass.
    static_connections=set()
    for group in resolution['groups']:
        if group['static_inclusion_status']!='proved':continue
        for connection in group['connections']:
            a,b=connection['source'],connection['target']
            static_connections.add((a['process'],a['pi'],a['operation'],b['process'],b['pi'],b['operation']))
    for link in proven:
        mismatches=[c for c in link['field_links'] if c['status']=='marginal-mismatch']
        if not mismatches:continue
        key=tuple(link[k] for k in ('source_process','source_pi','source_operation','target_process','target_pi','target_operation'))
        if key not in static_connections:
            c=mismatches[0]
            raise CompositionError('typed/presence mismatch on '+c['source_field']+' -> '+c['target_field'])
        link['static_constraint_inclusion']='proved'

    # Each validated link discharges both the sender's outgoing declaration
    # and the receiver's incoming declaration; neither proves external effects.
    bound_pairs=set()
    pending_pairs=set()
    for x in proven:
        pairs=((x['source_process'],x['source_pi'],x['target_process'],'send'),
               (x['target_process'],x['target_pi'],x['source_process'],'receive'))
        if x['status']=='structurally-matched':
            bound_pairs.update(pairs)
        else:
            pending_pairs.update(pairs)
    peer_edge_pairs={(x['source_process'],x['target_process'],x['direction'])
                     for x in edges}
    for edge in edges:
        key=edge['source_process'],edge['source_pi'],edge['target_process'],edge['direction']
        reverse='receive' if edge['direction']=='send' else 'send'
        reciprocal=(edge['target_process'],edge['source_process'],reverse)
        if edge['target_process']==peer_binding.ORIGIN:
            unresolved.append({**edge,'reason':'dynamic execution-origin requires runtime binding'})
        elif edge['target_process'] not in models:
            unresolved.append({**edge,'reason':'peer outside assembled Process set'})
        elif reciprocal not in peer_edge_pairs:
            unresolved.append({**edge,'reason':'counterpart PI lacks reciprocal boundary'})
        elif key in pending_pairs:
            unresolved.append({**edge,'reason':'PI binding exists but structural proof is inconclusive'})
        elif key not in bound_pairs:
            unresolved.append({**edge,'reason':'PI connection/effect lacks explicit binding'})
    # A single proven operation must not discharge a whole PI when the same
    # PI declares additional operations to the same peer. Keep missing
    # operations separate from an absent boundary or an unproved effect.
    proven_operations=set()
    for link in proven:
        if link['status']!='structurally-matched':
            continue
        proven_operations.add((link['source_process'],link['source_pi'],
                               link['source_operation'],link['target_process'],'send'))
        proven_operations.add((link['target_process'],link['target_pi'],
                               link['target_operation'],link['source_process'],'receive'))
    for process,model in models.items():
        boundaries={b['artifact']:b for b in model.get('pi_boundaries',[])}
        for op in model.get('pi_operations',[]):
            pi=op.get('source_pi')
            if pi not in boundaries:
                continue
            boundary=boundaries[pi]
            declared_peers=boundary.get('peers',[boundary.get('peer')])
            peer=op.get('peer')
            candidates=([peer] if peer is not None else
                        declared_peers[:1] if len(declared_peers)==1 else declared_peers)
            direction='send' if op.get('direction')=='provide' else 'receive'
            for target in candidates:
                edge=(process,pi,target,direction)
                operation=(process,pi,op.get('id'),target,direction)
                if edge in bound_pairs and operation not in proven_operations:
                    unresolved.append({'source_process':process,'source_pi':pi,
                                       'target_process':target,'direction':direction,
                                       'operation':op.get('id'),
                                       'reason':'PI operation lacks explicit binding'})
    unproved_local=[]
    unverified_external_effects=[]
    for p,model in models.items():
        if not _local_claim_consistent(model):
            unproved_local.append(p)
        unverified_external_effects.extend(
            {'process':p,'effect':effect}
            for effect in _unverified_external_action_effects(model))
    # A locally type-correct Action write is not a receipt of external
    # execution, including when no PI links were declared for this assembly.
    static_statuses={g['static_inclusion_status'] for g in resolution['groups']}
    statuses='inconclusive' if (unresolved or unproved_local or unverified_external_effects
                                or any(not x['external_effects_verified'] for x in proven)
                                or static_statuses-{'proved'}) else 'passed'
    reason=('typed connections match where bound; cross-Process effect/interleaving proof still required'
            if statuses=='inconclusive' else 'all declared boundaries and external effects proved')
    if 'refuted' in static_statuses:
        statuses='blocked';reason='declared PI state space violates receiving PI relation'
        if any(x.get('relation_status')=='refuted' for x in proven):
            reason+='; declared output tuple violates receiving PI relation'
    elif any(x.get('relation_status')=='refuted' for x in proven):
        statuses='blocked';reason='declared output tuple violates receiving PI relation'
    if unverified_external_effects:
        reason+='; external Action writes have no independent execution receipt'
    return {'schema':'cat-process-composition/v1','status':statuses,
            'model_sha256':hashes,'binding_sha256':binding_hash,
            'bindings':proven,'unresolved_connections':unresolved,
            'pi_comparison_groups':resolution['groups'],
            'pi_comparison_unresolved':resolution['unresolved'],
            'unproved_local_processes':unproved_local,
            'unverified_external_effects':unverified_external_effects,
            **({'source_conformance':source_conformance,'source_sha256':source_hashes} if source_conformance else {}),
            'reason':reason}

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--model',action='append',required=True)
    p.add_argument('--binding')
    p.add_argument('--output',required=True)
    a=p.parse_args(argv)
    try:
        result=compose(a.model,a.binding)
        path=Path(a.output);path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(decimal_integer.dumps(result,ensure_ascii=False,sort_keys=True,indent=2)+'\n',encoding='utf-8')
        print(decimal_integer.dumps({'status':result['status'],'path':str(path)},ensure_ascii=False))
        return 0
    except (CompositionError,ValueError,OSError,KeyError,TypeError) as exc:
        print(decimal_integer.dumps({'status':'blocked','reason':str(exc)},ensure_ascii=False),file=sys.stderr)
        return 2

if __name__=='__main__':
    raise SystemExit(main())
