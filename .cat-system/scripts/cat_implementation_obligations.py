#!/usr/bin/env python3
"""Generate traceable implementation-conformance obligations from confirmed CAT semantics."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from cat_compile_v2 import Blocked, load, read_artifact
from catlib import semantic_transition_relation, semantic_rules, semantic_types
from catlib.work import ID, resolve_dir, under
from catlib.common import require, sha


def item(identifier, category, source_ref, method):
    return {
        'id': identifier,
        'category': category,
        'source_ref': source_ref,
        'method': method,
        'status': 'not-run',
        'reason': 'verification evidence not collected',
        'limitation': 'verification has not yet established this obligation',
    }


def generate(process_path, pi_path, tce_paths, domain_path=None, technologies=(),
             common_rules=(), domain_specs=()):
    # Do not skip declared normative inputs, and never infer closed coverage
    # from a partially specified or open-world Process.
    model = load(process_path, pi_path, tce_paths, domain_path,
                 common_rules=common_rules, domain_specs=domain_specs,
                 allow_draft=False, allow_partial=True)
    pf, process = read_artifact(process_path, 'process', False)
    pi_paths=list(pi_path) if isinstance(pi_path,(list,tuple)) else [pi_path]
    pi_docs=[read_artifact(path, 'pi', False) for path in pi_paths]
    obligations = []
    # Alternative frames are source-to-model correspondence metadata.
    # They are NOT independent runtime reachability obligations.
    model_outcome_frames = []

    for pif,pi in pi_docs:
        operations = pi.get('operations', [])
        if operations:
            for op in operations:
                obligations.append(item(
                    'interface.' + op['id'], 'interface',
                    pif['id'] + '#' + op['id'],
                    'technology-inspector:public-interface',
                ))
        else:
            obligations.append(item(
                'interface.boundary.' + pif['id'], 'interface',
                pif['id'], 'technology-inspector:public-interface',
            ))

    # Individual interface obligations establish required boundaries, not
    # the absence of undeclared ones. This Process-wide obligation is not
    # a language export inventory or an independent connection test.
    obligations.append(item(
        'interface-set.closed', 'interface', pf['id'],
        'technology-inspector:interface-closed-set',
    ))

    capabilities = list(process.get('observations', [])) + list(process.get('actions', []))
    for cap in capabilities:
        obligations.append(item(
            'capability.' + cap['id'],
            'capability',
            pf['id'] + '#' + cap['id'],
            'technology-inspector:capability',
        ))
    obligations.append(item(
        'capability.closed-set',
        'capability',
        pf['id'],
        'technology-inspector:capability-closed-set',
    ))

    for rule in model['rules']:
        source = rule.get('source_artifact') or pf['id']
        # TCE behavior and allowed-set membership belong to the canonical
        # selected-vector execution evidence, not a second implementation
        # obligation. Preserve the Source-to-Model frame correspondence.
        for n, _ in enumerate(rule['allowed'], 1):
            model_outcome_frames.append({
                'rule_id': rule['id'],
                'outcome': n,
                'source_ref': source + '#' + rule['id'] + ':outcome:' + str(n),
                'semantic_role': 'source-to-model-frame-correspondence',
            })

    # These rules have meaning independent of TCE tests; preserve each as a
    # first-class implementation obligation with source attribution.
    for rule in model.get('rule_obligations',[]):
        # An explicit source-bound exclusion is a verified lack of obligation
        # for this Process, not an outstanding runtime Rule check. Keep the
        # original Rule and its evidence in TestModel; do not silently discard
        # it from the normative inventory.
        if rule.get('verification_status')=='not-applicable':
            continue
        obligations.append(item(
            'normative-rule.' + rule['id'], 'domain',
            rule['source_artifact']+'#'+rule['id'],
            'domain-conformance' if rule.get('responsibility')=='domain-conformance' else 'source-bound-rule',
        ))
        if rule.get('responsibility')=='domain-conformance':
            obligations[-1]['responsibility']='domain-conformance'
            # A Source-selected Check identifies execution evidence, not
            # a semantic proof of an arbitrary free-text requirement.
            selector=rule.get('verification_contract','')
            if selector.startswith('cat:check/') and ID.fullmatch(selector[len('cat:check/'):]):
                obligations[-1]['verification_check_id']=selector[len('cat:check/'):]
            plan=semantic_rules.domain_check_contract(selector)
            if plan:
                obligations[-1].update(verification_check_id=plan['id'],verification_plan=plan)

    # DomainRule definitions are expressions in the Source/Model relation,
    # not required runtime functions. The existing semantic-map obligation
    # covers their correspondence; TCE-derived tests own observed behavior.
    # Independent normative CommonRule/DomainSpec obligations above remain.
    obligations.append(item(
        'domain.semantic-map',
        'domain',
        pf['id'],
        'model-conformance',
    ))

    techs = sorted(set(technologies))
    if techs:
        for tech in techs:
            safe = ''.join(ch if ch.isalnum() else '-' for ch in tech).strip('-').lower()
            obligations.append(item(
                'implementation-constraint.' + (safe or 'technology'),
                'implementation-constraint',
                'technology:' + tech,
                'technology-skill:' + tech,
            ))

    identifiers=[x['id'] for x in obligations]
    if len(identifiers)!=len(set(identifiers)):
        raise Blocked('duplicate implementation obligation ID')
    source_records = model.get('source_records', [])
    return {
        'schema': 'cat-implementation-obligations/v1',
        'process': model['process'],
        'source_sha256': {x['id']: x['sha256'] for x in source_records},
        'model_semantic_authority': model.get('semantic_authority'),
        'model_status': model.get('status'),
        'unresolved_rule_ids': sorted(set(model.get('unverified_rule_ids',[]))
                                      | set(model.get('unverified_domain_rule_ids',[]))),
        # A source-bound Model proof is not a runtime implementation effect.
        'unresolved_effect_ids': model.get('unverified_effect_ids',[]),
        # Script-owned, source-digest-bound structural proofs. Observed runner
        # assertions are separate evidence and cannot self-promote free text.
        'intrinsic_rule_proofs': model.get('intrinsic_rule_proofs',[]),
        'model_outcome_frames': model_outcome_frames,
        'items': obligations,
    }



def compose_module_evidence(results):
    """Require the same fully inspected callable and actual complete legal input cut."""
    def single(key,technology):
        matches=[row[key] for row in results if row.get('status')=='passed'
                 and row.get('technology')==technology and key in row]
        return matches[0] if len(matches)==1 else None
    surface=single('module_surface','TypeScript')
    observed=single('direct_execution','Vitest')
    if not surface or not observed:
        return
    keys=('repository','process','pi','accept_operation','provide_operation','module',
          'source_sha256','symbol','parameters','return_fields')
    if not all(k in surface and k in observed and surface[k]==observed[k] for k in keys):
        return
    expected=surface.get('cases')
    actual=observed.get('cases')
    if (expected and actual and all(any(semantic_types.same(a,b) for b in right)
            for left,right in ((expected,actual),(actual,expected)) for a in left)):
        return {'interface.'+surface['accept_operation'],'interface-set.closed'}


def complete_delegation(results):
    """Check an exact closed dependency across two partial scopes on the same revision."""
    for outer in results:
        delegated=outer.get('delegated_capabilities')
        if (not delegated or outer.get('status')!='passed' or outer.get('technology')!='NestJS'
                or not outer.get('observed_input_repository') or 'interface-set.closed' not in outer.get('covered_obligation_ids',[])):
            continue
        for inner in results:
            if (inner.get('technology')=='TypeScript' and inner.get('local_capabilities')==delegated
                    and inner.get('status') in ('passed','inconclusive')
                    and inner.get('observed_input_repository')==outer['observed_input_repository']
                    and inner.get('production_sha256') and all(outer['observed_input_sha256'].get(p)==digest
                        for p,digest in inner['production_sha256'].items())):
                return True
    return False


def aggregate(document, queue=None, technology_results=(), model_conformance=None,
              rule_verification=None, verified_green=None):
    """Evaluate non-TCE obligations. The legacy rule_verification argument is ignored: fixture assertions are diagnostics only."""
    result=json.loads(json.dumps(document))
    items=result.get('items',[])
    # The caller must verify model/vectors hashes, pre-transition Queue SHA and
    # the script-owned Green receipt before passing this evidence map.
    done_by_rule=verified_green or {}
    tech=list(technology_results or [])
    tech_pass=bool(tech) and all(x.get('status')=='passed' for x in tech)
    model_pass=bool(model_conformance and model_conformance.get('status')=='passed')
    composed={k:'module_surface + direct_execution' for k in (compose_module_evidence(tech) or ())} if model_pass else {}
    if model_pass and complete_delegation(tech):
        composed['capability.closed-set']='delegated_capabilities + local_capabilities'
    model_evidence=(model_conformance or {}).get('evidence','')
    for ob in items:
        method=ob.get('method','')
        source=ob.get('source_ref','')
        evidence=[]
        limitation=''
        if method=='normative-rule-verifier':
            ob.update(status='inconclusive',reason='retired verifier obligation requires skeleton regeneration')
            ob.pop('evidence',None)
            limitation='legacy fixture evidence is not a normative proof'
        elif method=='domain-conformance':
            ob.update(status='inconclusive',reason='explicit domain-conformance requires source-bound evidence of the declared actual subject')
            ob.pop('evidence',None)
            limitation='fixture assertions and Model structure cannot establish actual domain conformance'
        elif method=='source-bound-rule':
            source_artifact,rid=(source.split('#',1)+[''])[:2]
            source_hash=result.get('source_sha256',{}).get(source_artifact)
            proofs=[p for p in result.get('intrinsic_rule_proofs',[])
                    if p.get('rule_id')==rid
                    and p.get('source_artifact')==source_artifact
                    and p.get('source_sha256')==source_hash
                    and p.get('proof_method')=='cat:intrinsic-model/v1'
                    and p.get('verification_contract')=='cat:intrinsic-model/v1'
                    and (p.get('scope')=='assembled-process'
                         or (p.get('requirement')=='@cat:declared-outcome-output-presence/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('fresh-output ')
                             and len(p['scope'].split(' '))==5
                             and all(p['scope'].split(' ')))
                         or (p.get('requirement')=='@cat:all-trigger-state-equality-preservation/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('initial-state-equality ')
                             and len(p['scope'].split(' '))==3
                             and all(p['scope'].split(' ')))
                         or (p.get('requirement')=='@cat:finite-state-guard-invariant/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('initial-state-relation '))
                         or semantic_transition_relation.matches(p.get('requirement'),p.get('scope'))
                         or (p.get('requirement')=='@cat:trigger-observation-relation/v1'
                             and isinstance(p.get('scope'),str)
                             and p['scope'].startswith('observation-relation ')))
                    and p.get('status')=='passed']
            if (model_pass and source_hash and len(proofs)==1
                  and ob.get('responsibility')!='domain-conformance'):
                ob.update(status='passed',evidence='cat:intrinsic-model/v1:'+rid)
                ob.pop('reason',None)
                limitation='source-bound model predicate only; no external implementation effect is proved'
            else:
                ob.update(status='inconclusive',reason='missing or non-passing source-bound model proof')
                ob.pop('evidence',None)
                limitation='arbitrary fixture/runner evidence cannot establish the normative predicate'
        elif method in ('generated-test','generated-test-allowed-set'):
            # Historical reports only. Current skeleton generation never
            # emits these methods, and the final Gate rechecks that skeleton.
            rule=source.split('#',1)[1] if '#' in source else ''
            evidence=done_by_rule.get(rule,[])
            if evidence and (method=='generated-test' or model_pass):
                proof=';'.join(sorted(set(evidence)))
                if method=='generated-test-allowed-set':
                    proof+=';'+(model_evidence or 'model-conformance')
                ob.update(status='passed',evidence=proof)
                ob.pop('reason',None)
                limitation=('observed output was a member of the declared allowed set for a selected vector; '
                            'neither every alternative being reached nor all executions is proved'
                            if method=='generated-test-allowed-set' else
                            'finite deterministic selected-vector evidence; not a general proof over all executions')
            else:
                detail=('independent source-to-model conformance and a verified selected-vector Green required'
                        if method=='generated-test-allowed-set' else
                        'no completed Queue evidence for referenced TestModel rule')
                ob.update(status='inconclusive',reason=detail)
                ob.pop('evidence',None)
                limitation='absence of an outcome observation is not a proof of impossibility or a reachability requirement'
        elif method=='generated-test-frame':
            # Historical v1 skeletons must not self-upgrade each alternative
            # to a separate observed/reachable outcome on rule-level Green.
            ob.update(status='inconclusive',
                      reason='legacy per-outcome invariant cannot be discharged by rule-level Green')
            ob.pop('evidence',None)
            limitation='alternative frame source mapping belongs to Model Conformance; occurrence was not established'
        elif method.startswith('technology-inspector:'):
            # A global inspector success is not proof that this particular
            # interface/capability was inspected. Require explicit coverage.
            refuted=[x for x in tech if x.get('status')=='blocked'
                     and ob['id'] in x.get('refuted_obligation_ids',[])]
            matched=[x for x in tech if x.get('status')=='passed'
                     and ob['id'] in x.get('covered_obligation_ids',[])]
            if refuted:
                ob.update(status='failed',evidence=';'.join(
                    'technology-inspector:'+x.get('technology','unknown')+':refuted:'+ob['id']
                    for x in refuted))
                ob.pop('reason',None)
                limitation='explicit bounded contradiction of this obligation; detailed proof in technology results'
            elif ob['id'] in composed:
                ob.update(status='passed',evidence=composed[ob['id']])
                ob.pop('reason',None)
                limitation=('explicit delegation and complete inspected application scope only'
                            if ob['category']=='capability' else
                            'explicit module boundary, static test peer and exhaustive finite direct calls only')
            elif matched:
                ob.update(status='passed',evidence=';'.join('technology-inspector:'+x.get('technology','unknown')
                                                         for x in matched))
                ob.pop('reason',None)
                limitation='proof is limited to the explicitly named inspector obligation and current source state'
            else:
                ob.update(status='inconclusive',reason='technology inspection did not cover this specific obligation')
                ob.pop('evidence',None)
                limitation='generic inspector success does not establish the public interface/capability'
        elif method=='model-conformance':
            if model_pass:
                ob.update(status='passed',evidence=model_evidence or 'model-conformance')
                ob.pop('reason',None)
                limitation='proves semantic mapping/domain relation, not arbitrary runtime implementation behavior'
            else:
                ob.update(status='inconclusive',reason='model-conformance evidence is absent or non-passing')
                ob.pop('evidence',None)
                limitation='semantic mapping cannot substitute for implementation evidence'
        elif method=='deterministic-domain-verifier':
            # Historical skeletons are not upgraded to passed. The current
            # Gate independently requires regeneration of the skeleton.
            ob.update(status='inconclusive',reason='legacy per-definition obligation requires skeleton regeneration')
            ob.pop('evidence',None)
            limitation='DomainRule expression correspondence belongs to Model Conformance; TCE owns observed behavior'
        elif method=='integration-contract':
            # Legacy skeletons are never promoted by historical evidence.
            ob.update(status='inconclusive',reason='retired boundary obligation requires skeleton regeneration')
            ob.pop('evidence',None)
            limitation='PI consistency, implementation interfaces/capabilities and TCE behavior own the respective checks'
        elif method.startswith('technology-skill:'):
            tech_name=method.split(':',1)[1]
            # An Inspector may only have checked PI symbols/capabilities. A
            # globally passing result does not also prove technology rules.
            matched=[x for x in tech if x.get('technology')==tech_name
                     and x.get('status')=='passed'
                     and ob['id'] in x.get('covered_obligation_ids',[])]
            if matched:
                ob.update(status='passed',evidence='technology-inspector:'+tech_name)
                ob.pop('reason',None)
                limitation='bounded to the explicitly covered implementation constraint'
            else:
                ob.update(status='inconclusive',reason='no passing deterministic inspector explicitly covered this technology constraint')
                ob.pop('evidence',None)
                limitation='a technology Inspector pass on another obligation does not prove this constraint'
        else:
            ob.update(status='inconclusive',reason='verification method has no deterministic aggregator')
            ob.pop('evidence',None)
            limitation='requires an explicit deterministic verifier or conditional reviewer'
        ob['limitation']=limitation
    result['evaluation']='deterministic-aggregate/v1'
    return result

def evaluated_obligation_identity(wpath, digest):
    # Only the canonical Aggregator output, not an arbitrary submitted report.
    path = wpath.parent.resolve()/'.cat-flow'/'cache'/'implementation-obligations-evaluated.json'
    require(path.is_file() and path.resolve()==path and sha(path.read_bytes())==digest,
            'evaluated implementation obligations missing or changed')
    return {'path':str(path),'sha256':digest}


def require_current_observed_inputs(wpath, w, results):
    """Revalidate actual hashed profile inputs, including ignored dependencies.

    Profiles supply existing observations only; the common Gate neither
    discovers technology dependencies nor treats their hashes as coverage.
    """
    require(isinstance(results,list),'invalid implementation technology results')
    for result in results:
        require(isinstance(result,dict),'invalid implementation technology result')
        if 'observed_input_sha256' not in result:
            continue
        name=result.get('observed_input_repository')
        require(isinstance(name,str) and name,'observed input repository missing')
        root=resolve_dir(wpath,w,'@repo:'+name)
        inputs=result['observed_input_sha256']
        require(isinstance(inputs,dict) and inputs,'invalid observed input inventory')
        for relative,digest in inputs.items():
            require(isinstance(relative,str) and relative and isinstance(digest,str)
                    and len(digest)==64,'invalid observed input identity')
            raw=Path(relative);path=root/raw
            require(not raw.is_absolute() and '..' not in raw.parts and under(path,root)
                    and path.is_file() and sha(path.read_bytes())==digest,
                    'observed implementation input missing or changed: '+name+':'+relative)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('process')
    ap.add_argument('pi')
    ap.add_argument('tce', nargs='+')
    ap.add_argument('--domain-rule')
    ap.add_argument('--pi-extra', action='append', default=[])
    ap.add_argument('--common-rule', action='append', default=[])
    ap.add_argument('--domain-spec', action='append', default=[])
    ap.add_argument('--technology', action='append', default=[], help='explicit required technology constraint, not adopted inventory')
    ap.add_argument('-o', '--output', required=True)
    ap.add_argument('--check', action='store_true')
    args = ap.parse_args(argv)
    try:
        result = generate(args.process, [args.pi,*args.pi_extra], args.tce, args.domain_rule,
                          args.technology,args.common_rule,args.domain_spec)
        content = json.dumps(result, ensure_ascii=False, sort_keys=True, indent=2) + '\n'
        path = Path(args.output)
        if args.check:
            if not path.is_file() or path.read_text(encoding='utf-8') != content:
                raise Blocked('implementation obligations differ or are missing')
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding='utf-8')
        print(json.dumps({'status': 'passed', 'output': str(path), 'items': len(result['items'])},
                         ensure_ascii=False, sort_keys=True))
        return 0
    except (Blocked, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=False), file=__import__('sys').stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
