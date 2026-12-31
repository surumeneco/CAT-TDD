#!/usr/bin/env python3
"""CAT×TDD Work runner. Deterministic mechanics; never decides specification semantics.

Commands: init, validate, route, git, compile, run, status, handoff.
All user-selected executable commands are argv arrays (never shell=True).
No network access, PR/merge/deploy action, or automatic normative promotion.
"""
from __future__ import annotations

import argparse
import datetime as dt
import fnmatch
import hashlib
import importlib.util
import os
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path, PurePath

from catlib.common import Blocked, json_bytes, read_json, require, sha, scope_patterns, git_file_names, scope_file_sets
from catlib.markdown import parse_frontmatter
from catlib import test_renderers, junit_evidence, guard_scope, decimal_integer
from catlib.work import RETIRED_EFFECT_FIELDS, ALL_GATES, CONFORMANCE_GATES, EXTERNAL_GATES, ID, STAGES, read_work_markdown, render_work_markdown, validate, work_file
import cat_queue
import cat_room
from catlib.guard_session import Session
import cat_suite_manifest as suite_manifest
from cat_suite_manifest import atomic_write
import cat_compile_v2 as compiler
import cat_test_technology as test_technology
import cat_queue_evidence as queue_evidence
import cat_scope_order
import cat_implementation_obligations as obligation_runtime
import cat_model_conformance as source_model_runtime
import cat_process_composition as composition_runtime

ROOT = Path(__file__).resolve().parent.parent
CATALOG = ROOT / 'config' / 'routing.json'


def resolve_dir(wpath, w, expr):
    if expr == '@package':
        return ROOT
    if expr == '@work':
        return wpath.parent
    if expr.startswith('@repo:'):
        name = expr[6:]
        repo = next((r for r in w['repositories'] if r['name'] == name), None)
        require(repo is not None, f'undeclared repo in cwd: {name}')
        p = Path(repo['path'])
        return (wpath.parent / p).resolve() if not p.is_absolute() else p.resolve()
    raise Blocked(f'unsupported cwd: {expr}')


def under(path, parent):
    try:
        path.resolve().relative_to(parent.resolve())
        return True
    except ValueError:
        return False


def git_cmd(repo, *args):
    p = subprocess.run(['git', '-C', str(repo), *args], text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=15, check=False)
    require(p.returncode == 0, f'git {args[0]} failed: {p.stderr.strip()[:250]}')
    return p.stdout.strip()


def git_snapshot(wpath, w):
    results = []
    for r in w['repositories']:
        repo = resolve_dir(wpath, w, '@repo:' + r['name'])
        item = {'name': r['name'], 'path': str(repo), 'status': 'not-run'}
        if not (repo / '.git').exists():
            item['reason'] = 'Git working tree not available locally; remote API evidence is separate'
            results.append(item)
            continue
        try:
            head = git_cmd(repo, 'rev-parse', 'HEAD')
            branch = git_cmd(repo, 'branch', '--show-current')
            remote = git_cmd(repo, 'remote', '-v').splitlines()
            context = guard_scope.comparison(workspace_root(wpath),wpath,w,r,repo,branch,head)
            changed = guard_scope.diff_names(repo,context['base_commit'])
            staged = guard_scope.diff_names(repo,head,'--cached')
            untracked = git_file_names(repo,'--others','--exclude-standard')
            dirty = guard_scope.diff_names(repo,head) | staged | untracked
            changed.update(dirty)
            allowed = scope_patterns(repo, r.get('allowed_paths', []), changed)
            disallowed = sorted(p for p in changed if not any(fnmatch.fnmatchcase(p, pattern) for pattern in allowed))
            branch_ok = not r.get('branch_pattern') or fnmatch.fnmatchcase(branch, r['branch_pattern'])
            item.update(status='passed' if not disallowed and branch_ok else 'blocked',
                        head=head, branch=branch, **context, changes=sorted(changed),
                        dirty=sorted(dirty), untracked=sorted(untracked),
                        disallowed_changes=disallowed, branch_ok=branch_ok,
                        remote_names=sorted({line.split()[0] for line in remote if line.split()}))
        except (Blocked, subprocess.TimeoutExpired, OSError, ValueError) as exc:
            item.update(status='inconclusive', reason=str(exc))
        results.append(item)
    return results


def infer_flow(w):
    explicit = w.get('flow')
    if explicit:
        return explicit
    return {'confirmed-spec':'spec-implementation','issue':'issue-work','bug':'issue-work',
            'existing-code':'code-to-spec','refactor':'refactor'}.get(w.get('entry'),'issue-work')


def route(w, stage):
    require(stage in STAGES, f'unknown stage: {stage}')
    c = read_json(CATALOG)
    require(c.get('schema') == 'cat-routing/v2', 'routing schema must be cat-routing/v2')
    s = c.get('stages', {}).get(stage)
    require(isinstance(s, dict), f'no routing for stage: {stage}')
    flow = infer_flow(w)
    if flow=='spec-implementation' and stage=='regression':
        s={**s,**s['spec_implementation']}
    executor = s.get('executor')
    require(isinstance(executor, dict) and executor.get('type') and executor.get('id'),
            f'invalid executor for stage: {stage}')
    adopted = c.get('technology_skills', {})
    tech = []
    unknown = []
    for t in sorted(set(w['technologies'])):
        if not s.get('include_technology_skills', False):
            continue
        if t not in adopted:
            unknown.append(t)
        else:
            mapped = adopted[t]
            require(isinstance(mapped, str) or
                    (isinstance(mapped, list) and mapped and all(isinstance(x, str) and x for x in mapped)),
                    f'invalid technology skill mapping: {t}')
            tech.extend([mapped] if isinstance(mapped, str) else mapped)
    items = list(s.get('skills', [])) + tech
    absent = [k for k in items if not (ROOT / 'skills' / k / 'SKILL.md').exists()]
    agents = []
    if executor['type'] == 'agent':
        agents.append(executor['id'])
    for cond in s.get('conditional', {}).values():
        if isinstance(cond, dict) and cond.get('type') == 'agent':
            agents.append(cond.get('id'))
    missing_agents = [a for a in agents if not (ROOT / 'agents' / f'{a}.agent.md').exists()]
    flows = c.get('flows', {})
    require(flow in flows, f'unknown Work flow: {flow}')
    permitted = stage in flows[flow].get('stages', []) or stage in ('git','ci','merge','deployment','real-use','test-review','promotion')
    guard_required = executor.get('type') == 'agent' and bool(s.get('permissions', {}).get('write'))
    on_result = dict(s.get('on_result', {}))
    if flow == 'spec-test-sync' and stage in ('vectors','test-preparation'):
        on_result['passed'] = 'suite-plan'
    # Normative test regeneration is not executable from observations or Drafts.
    spec = w.get('specification') or {}
    normative_blocked = ((flow == 'spec-test-sync' or stage=='test-preparation') and
                         (spec.get('status') != 'confirmed' or not spec.get('decision_ref')))
    return {'stage': stage, 'flow': flow, 'executor': executor, 'guard_required': guard_required,
            'conditional': s.get('conditional', {}), 'permissions': s.get('permissions', {}),
            'agent_edit_policy': c.get('agent_edit_policy'),
            'evidence_policy': s.get('evidence_policy', {}),
            'on_result': on_result, 'skills': sorted(set(items)),
            'unknown_technologies': unknown, 'missing_skills': absent,
            'missing_agents': missing_agents, 'stage_in_flow': permitted,
            'status': 'blocked' if absent or missing_agents or not permitted or normative_blocked else 'ready',
            'adoption_authority': 'project technical documents, not this catalogue'}
def execution_route(w, stage, conditional=None):
    r=route(w,stage)
    if conditional is None:
        return r
    executor=r.get('conditional',{}).get(conditional)
    require(isinstance(executor,dict) and executor.get('type')=='agent' and executor.get('id'),
            f'no conditional Agent for {stage}:{conditional}')
    result=dict(r)
    result['base_executor']=r['executor']
    result['executor']={k:v for k,v in executor.items() if k!='permissions'}
    result['conditional_key']=conditional
    result['permissions']=executor.get('permissions',r['permissions'])
    result['guard_required']=bool(result['permissions'].get('write'))
    result['evidence_policy']={
        'execution_evidence_owner':'none',
        'agent_may_edit_execution_evidence':False,
        'external_facts':'provider-required',
        'interpretation':'review-reference-only',
    }
    return result


def workspace_root(wpath):
    # Standard Work placement is <workspace>/Lifecycle/Works/<state>/<id>/Work.md.
    # Recover that workspace boundary even when the runtime itself is invoked from
    # a source checkout (tests/tools) rather than the installed .cat-system tree.
    resolved=Path(wpath).resolve()
    for ancestor in resolved.parents:
        if ancestor.name=='Lifecycle' and (ancestor/'Works').is_dir():
            return ancestor.parent.resolve()
    installed = ROOT.parent.resolve()
    return installed if under(resolved, installed) else resolved.parent.resolve()


def compilation_location(wpath, w, conf, key):
    expr = conf[key]
    require(isinstance(expr, str) and expr, f'compilation.{key} path required')
    if expr.startswith('@work/'):
        base, rel = wpath.parent.resolve(), expr[len('@work/'):]; boundary = base
    elif expr.startswith('@workspace/'):
        base, rel = workspace_root(wpath), expr[len('@workspace/'):]; boundary = base
    elif expr.startswith('@package/'):
        base, rel = ROOT.resolve(), expr[len('@package/'):]; boundary = base
    elif expr.startswith('@repo:'):
        tail = expr[len('@repo:'):]
        require('/' in tail, f'{key}: @repo path must be @repo:<name>/<relative>')
        name, rel = tail.split('/', 1)
        base = resolve_dir(wpath, w, '@repo:' + name); boundary = base
    else:
        base, rel = wpath.parent.resolve(), expr; boundary = base
    require(not Path(rel).is_absolute() and '..' not in Path(rel).parts, f'{key} escapes allowed compilation boundary')
    p = (base / rel).resolve()
    require(under(p, boundary), f'{key} escapes allowed compilation boundary')
    return p


def compilation_path(wpath, w, conf, key, check):
    p=compilation_location(wpath,w,conf,key)
    require(p.is_file() or (not check and key in ('model', 'vectors', 'queue', 'tests_output', 'obligations')), f'{key} not found: {p}')
    return str(p)


def compilation_tce_paths(wpath, w, conf, check):
    refs = conf.get('tces') or [conf.get('tce')]
    require(isinstance(refs, list) and refs and all(isinstance(x, str) and x for x in refs),
            'compilation.tces must contain one or more paths')
    result = []
    for expr in refs:
        local = dict(conf)
        local['tce'] = expr
        result.append(compilation_path(wpath, w, local, 'tce', check))
    return result


def compilation_paths(wpath, w, conf, plural, singular, check):
    refs=conf.get(plural) or ([conf[singular]] if conf.get(singular) else [])
    require(isinstance(refs,list) and all(isinstance(x,str) and x for x in refs),
            'compilation.'+plural+' must contain paths')
    result=[]
    for ref in refs:
        entry=dict(conf);entry[singular]=ref
        result.append(compilation_path(wpath,w,entry,singular,check))
    return result


def compilation_pi_paths(wpath,w,conf,check):
    paths=compilation_paths(wpath,w,conf,'pis','pi',check)
    require(paths,'at least one compilation PI required')
    return paths


def rule_cli_args(wpath,w,conf,check):
    args=[]
    for plural,singular,option in (('common_rules','common_rule','--common-rule'),
                                   ('domain_specs','domain_spec','--domain-spec')):
        for path in compilation_paths(wpath,w,conf,plural,singular,check):args.extend([option,path])
    return args


def direct_callable_source(wpath,w,binding,output,check=None):
    """Resolve the renderer's direct source against the actual Work scope."""
    if 'direct_callable' not in binding:
        return None
    module=binding.get('driver')
    require(isinstance(module,str) and module.startswith(('./','../'))
            and not any(c in module for c in ('\\\\',':','?','#','*','[',']'))
            and all(module.split('/')) and Path(module).suffix in ('.ts','.tsx','.mts','.cts','.js','.mjs','.cjs'),
            'direct callable requires an exact relative source module path')
    output=Path(output).resolve()
    roots=[(r,resolve_dir(wpath,w,'@repo:'+r['name'])) for r in w['repositories']]
    owners=[(r,root) for r,root in roots if output.is_relative_to(root)]
    require(len(owners)==1,'direct callable generated test must be in one Work repository')
    repo,root=owners[0]
    source=Path(os.path.abspath(output.parent/module))
    require(source.resolve()==source and source.is_relative_to(root)
            and (not source.exists() or source.is_file()),
            'direct callable source escapes or redirects its Work repository')
    relative=source.relative_to(root).as_posix()
    require(any(fnmatch.fnmatchcase(relative,p) for p in scope_patterns(root,repo.get('production_paths',[]),[relative])),
            'direct callable source must be inside Work production scope')
    require(not any(fnmatch.fnmatchcase(relative,p) for p in scope_patterns(root,repo.get('test_paths',[]),[relative])),
            'direct callable source cannot be test support or generated code')
    if check is not None:
        cwd=resolve_dir(wpath,w,check['cwd'])
        require(cwd==root and source.is_file() and
                sum((cwd/name).resolve()==source for name in check.get('input_paths',[]))==1,
                'direct callable production source must be an exact declared Check input')
    return source


def compile_work(wpath, w, kind, check):
    conf = w.get('compilation')
    require(conf is not None, 'no machine-readable compilation declared')
    require(kind in ('model', 'vectors', 'queue', 'tests', 'regression'), 'unknown compilation kind')
    if kind in ('queue','tests','regression'):
        require_test_preparation_finished(wpath,w)
    if kind=='regression':
        require(infer_flow(w)=='spec-implementation' and w['specification']['status']=='confirmed'
                and not conf.get('allow_draft'), 'regression generation requires confirmed spec-implementation Work')
    def loc(key):
        return compilation_path(wpath, w, conf, key, check)
    argv = [sys.executable, str(ROOT / 'scripts/cat_compile_v2.py'), 'tests' if kind=='regression' else kind]
    if kind == 'model':
        process = loc('process')
        pis = compilation_pi_paths(wpath, w, conf, check)
        tces = compilation_tce_paths(wpath, w, conf, check)
        argv += [process, pis[0], *tces]
        for pi in pis[1:]:argv+=['--pi-extra',pi]
    else:
        require(conf.get('model'), 'compilation.model missing')
        if kind == 'vectors':
            argv += [loc('model')]
        else:
            require(conf.get('vectors'), 'compilation.vectors missing')
            argv += [loc('model'), loc('vectors')]
            if kind in ('tests','regression'):
                for key in ('binding', 'queue', 'tests_output'):
                    require(conf.get(key), f'compilation.{key} missing')
                binding_path = loc('binding')
                binding = read_json(binding_path)
                framework, _ = test_renderers.select(ROOT, binding, technologies=w.get('technologies', []))
                direct_callable_source(wpath,w,binding,loc('tests_output'))
                argv += [binding_path, '--queue', loc('queue'), '--framework', framework]
                if kind=='regression':argv.append('--regression')
        process = loc('process')
        pis = compilation_pi_paths(wpath, w, conf, check)
        tces = compilation_tce_paths(wpath, w, conf, check)
        argv += ['--process', process, '--pi', pis[0]]
        for pi in pis[1:]:argv+=['--pi-extra',pi]
        for tce in tces:
            argv += ['--tce', tce]
    if conf.get('domain_rule'):
        argv += ['--domain-rule', loc('domain_rule')]
    argv += rule_cli_args(wpath,w,conf,check)
    if conf.get('allow_partial',True):argv.append('--allow-partial')
    output_key = {'model':'model','vectors':'vectors','queue':'queue','tests':'tests_output','regression':'tests_output'}[kind]
    argv += ['-o', loc(output_key)]
    if conf['allow_draft']:
        argv.append('--allow-draft')
    if check:
        argv.append('--check')
    p = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True, timeout=60, check=False)
    extra={}
    if kind=='regression' and p.returncode==0:
        binding,renderer,_=compiler.resolve_test_renderer(loc('binding'),technologies=w['technologies'])
        vectors=compiler.decimal_integer.loads(Path(loc('vectors')).read_bytes())
        extra={'test_ids':regression_report_ids(work_test_model(wpath,w),vectors,binding,renderer),
               'tests_output':loc('tests_output')}
    return {'command': ['python', 'scripts/cat_compile_v2.py', 'tests' if kind=='regression' else kind, *(['--regression'] if kind=='regression' else []), '...'],
            'exit_code': p.returncode, 'status': 'passed' if p.returncode == 0 else 'blocked',
            'stdout': p.stdout.strip()[-1000:], 'stderr': p.stderr.strip()[-1800:],
            'normative': not conf['allow_draft'], 'check_only': check,**extra}

def selected_implementation_profiles(wpath,w,conf):
    """Select existing bounded checks by the canonical catalogue and Work.

    The Work declares a binding, never an executable module. Unregistered
    inventory alone creates neither a check nor an obligation.
    """
    config=read_json(CATALOG)
    rows=config.get('implementation_profiles')
    require(isinstance(rows,dict) and rows,'invalid implementation profile catalogue')
    adopted=set(w.get('technologies',[]))
    selected=[]
    for field,row in rows.items():
        if not conf.get(field):
            continue
        require(isinstance(row,dict) and isinstance(row.get('technologies'),list)
                and all(isinstance(t,str) and t for t in row['technologies'])
                and isinstance(row.get('script'),str) and type(row.get('constraint')) is bool,
                'invalid implementation profile: '+field)
        technologies=adopted.intersection(row['technologies'])
        require(technologies,field+' has no matching adopted technology')
        script=Path(row['script'])
        if len(script.parts)==4 and script.parts[0]=='skills':
            for technology in technologies:
                skills=config.get('technology_skills',{}).get(technology,[])
                skills=[skills] if isinstance(skills,str) else skills
                require(script.parts[1] in skills,'implementation profile Skill not mapped to adopted technology')
        binding=Path(compilation_path(wpath,w,conf,field,True))
        selected.append((field,row,technologies,binding))
    return selected


def declared_constraint_technologies(wpath, w, conf):
    """Derive obligations from selected profiles, not technology inventory."""
    required = set()
    for _,row,technologies,_ in selected_implementation_profiles(wpath,w,conf):
        if row['constraint']:
            required.update(technologies)
    required.update(test_technology.required_constraints(w,selected_renderer_technology(wpath,w,conf)))
    return required


def selected_renderer_technology(wpath,w,conf):
    if conf.get('binding') and conf.get('tests_output'):
        binding=read_json(Path(compilation_path(wpath,w,conf,'binding',True)))
        _,renderer=test_renderers.select(ROOT,binding,technologies=w.get('technologies',[]))
        return renderer['technology']
    return None


def test_execution_conformance(wpath,w,conf,queue,regression_check=None):
    renderer=selected_renderer_technology(wpath,w,conf)
    required=test_technology.required_constraints(w,renderer)
    if not required:
        return []
    args=(None,None,None,None,None,None)
    if queue and test_technology.queue_constraints(w,renderer):
        output=Path(compilation_path(wpath,w,conf,'tests_output',True)).resolve()
        roots=[resolve_dir(wpath,w,'@repo:'+r['name']) for r in w['repositories']]
        # Select the generated test's declared repository, not the first
        # repository or the number of repositories in the Work.
        matches=[root for root in roots if output.is_relative_to(root)]
        if len(matches)==1:
            args=(matches[0],work_test_model(wpath,w),
                  read_json(compilation_path(wpath,w,conf,'vectors',True)),queue,
                  Path(compilation_path(wpath,w,conf,'binding',True)).resolve(),output)
    return test_technology.inspect(wpath,w,*args,required=required,**({'regression_check':regression_check} if regression_check is not None else {}))


def obligations_work(wpath, w, check=False):
    conf = w.get('compilation')
    require(conf is not None, 'implementation obligations require Compilation inputs')
    require(conf.get('obligations'), 'compilation.obligations missing')
    def loc(key, exists=True):
        return compilation_path(wpath, w, conf, key, exists)
    tces = compilation_tce_paths(wpath, w, conf, True)
    output = loc('obligations', check)
    pis=compilation_pi_paths(wpath,w,conf,True)
    argv = [sys.executable, str(ROOT / 'scripts/cat_implementation_obligations.py'),
            loc('process'), pis[0], *tces]
    for pi in pis[1:]:argv+=['--pi-extra',pi]
    if conf.get('domain_rule'):
        argv += ['--domain-rule', loc('domain_rule')]
    argv += rule_cli_args(wpath,w,conf,True)
    for technology in sorted(declared_constraint_technologies(wpath, w, conf)):
        argv += ['--technology', technology]
    argv += ['-o', output]
    if check:
        argv.append('--check')
    p = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True, timeout=60, check=False)
    return {'command': ['python', 'scripts/cat_implementation_obligations.py', '...'],
            'exit_code': p.returncode, 'status': 'passed' if p.returncode == 0 else 'blocked',
            'stdout': p.stdout.strip()[-1200:], 'stderr': p.stderr.strip()[-1800:],
            'check_only': check, 'output': output}


def load_implementation_profile(row):
    root=ROOT.resolve()
    raw=Path(row['script'])
    require(not raw.is_absolute() and '..' not in raw.parts and raw.suffix=='.py'
            and (len(raw.parts)==2 and raw.parts[0]=='scripts'
                 or len(raw.parts)==4 and raw.parts[0]=='skills' and raw.parts[2]=='scripts'),
            'invalid implementation profile script path')
    path=root/raw
    require(path.resolve()==path,'implementation profile must be a canonical regular file')
    if not path.is_file():
        return None
    # Reuse a loaded canonical module where available; otherwise load only
    # this selected, installed implementation, never a Work-provided path.
    module=sys.modules.get(path.stem)
    if module is None or Path(getattr(module,'__file__','')).resolve()!=path:
        spec=importlib.util.spec_from_file_location('_cat_implementation_'+path.stem,path)
        require(spec is not None and spec.loader is not None,'cannot load implementation profile')
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    require(callable(getattr(module,'inspect_work',None)),
            'selected implementation profile has no inspect_work entrypoint')
    return module


def technology_conformance(wpath, w, conf):
    results = []
    declared_constraint_technologies(wpath,w,conf)
    for field,row,technologies,binding_path in selected_implementation_profiles(wpath,w,conf):
        binding=read_json(binding_path)
        require(isinstance(binding,dict),'implementation profile binding must be an object')
        repo_name=binding.get('repository')
        declared_repo=next((r for r in w['repositories'] if r['name']==repo_name),None)
        require(declared_repo is not None,'implementation profile repository not declared: '+field)
        repo_root=resolve_dir(wpath,w,'@repo:'+repo_name)
        module=load_implementation_profile(row)
        if module is None:
            results.extend({'technology':t,'status':'inconclusive','reason':'selected implementation profile is not installed',
                            'covered_obligation_ids':[]} for t in sorted(technologies))
            continue
        sources={}
        selection=row.get('source_inputs')
        if selection is True or (selection in technologies and conf.get('process')):
            sources={'process':compilation_path(wpath,w,conf,'process',True),
                     'pis':compilation_pi_paths(wpath,w,conf,True)}
        observed=module.inspect_work(wpath,w,repo_root,binding_path,
                    repository=declared_repo,technologies=technologies,sources=sources)
        require(isinstance(observed,list) and all(isinstance(x,dict) and x.get('technology') in technologies
                                                  for x in observed),
                'implementation profile returned evidence outside its selected technology scope')
        for result in observed:
            if 'observed_input_sha256' in result:
                # The selected binding owns the repository, not the returned report.
                result={**result,'observed_input_repository':repo_name}
            results.append(result)
    # Empty result inventory means no selected independent inspector ran.
    # It is not implementation conformance; actual obligations are checked below.
    if not results:
        return {'status': 'passed', 'results': [],
                'reason': 'no explicitly selected independent inspector results'}
    statuses = [x.get('status', 'inconclusive') for x in results]
    if any(x == 'blocked' for x in statuses):
        return {'status': 'blocked', 'results': results, 'reason': 'technology conformance violation'}
    if any(x != 'passed' for x in statuses):
        return {'status': 'inconclusive', 'results': results, 'reason': 'technology conformance evidence incomplete'}
    return {'status': 'passed', 'results': results, 'reason': 'available technology inspectors passed'}


def conformance_context_sha(w,kind=None):
    if kind in ('process-closure','model-conformance'):
        conf=w.get('compilation') or {}
        # Resolved Source/Model paths and bytes belong to input_sha256.
        # Test destinations and production scope are not semantic inputs.
        policy={key:conf[key] for key in ('allow_draft','allow_partial')
                if key in conf}
        retired=sorted(set(conf) & (RETIRED_EFFECT_FIELDS | {'verifier_registry'}))
        return sha(json_bytes({'id':w['id'],'specification':w['specification'],
                               'process_ids':w['scope']['process_ids'],
                               'compilation_policy':policy,'retired_fields':retired}))
    payload = {
        'id': w['id'],
        'flow': infer_flow(w),
        'specification': w['specification'],
        'scope': w['scope'],
        'technologies': w.get('technologies', []),
        'compilation': w.get('compilation'),
        'repositories': w.get('repositories', []),
    }
    if kind=='implementation-conformance':
        # The final implementation Gate consumes these declared commands.
        # Changing a command is not a change to the normative specification.
        payload['checks']=[c for c in w.get('checks',[])
                           if c.get('stage') in ('green','regression','implementation-conformance')]
    return sha(json_bytes(payload))


def conformance_input_hashes(wpath, w, kind):
    conf = w.get('compilation') or {}
    keys = ['process', 'pi', 'domain_rule']
    if kind == 'model-conformance':
        keys.append('model')
    elif kind == 'implementation-conformance':
        keys.extend(['model','vectors','queue','obligations','binding'])
        keys.extend(field for field,_,_,_ in selected_implementation_profiles(wpath,w,conf))
    if kind=='process-closure' and conf.get('composition_binding'):
        keys.append('composition_binding')
    result = {}
    for key in keys:
        if not conf.get(key):
            continue
        path = Path(compilation_path(wpath, w, conf, key, True))
        result[key] = {'path': str(path), 'sha256': sha(path.read_bytes())}
    for plural,singular in (('pis','pi'),('common_rules','common_rule'),('domain_specs','domain_spec')):
        for index, raw in enumerate(compilation_paths(wpath, w, conf, plural, singular, True), 1):
            path=Path(raw)
            result[singular+':'+str(index)]={'path':str(path),'sha256':sha(path.read_bytes())}
    for index, raw in enumerate(compilation_tce_paths(wpath, w, conf, True), 1):
        path = Path(raw)
        result['tce:' + str(index)] = {'path': str(path), 'sha256': sha(path.read_bytes())}
    if kind=='implementation-conformance':
        # Bind the actual independent Gate verdicts consumed by final acceptance.
        for gate in ('process-closure','model-conformance'):
            path=wpath.parent/'.cat-flow'/'conformance'/(gate+'.json')
            if path.is_file():
                require(not path.is_symlink() and path.resolve().is_relative_to(
                    (wpath.parent/'.cat-flow').resolve()),
                    'predecessor Gate evidence outside script-owned root')
                result['predecessor:'+gate]={'path':str(path.resolve()),'sha256':sha(path.read_bytes())}
        for _,row,_,binding_path in selected_implementation_profiles(wpath,w,conf):
            prefix=row.get('receipt_prefix')
            if not prefix:
                continue
            binding=read_json(binding_path)
            check=next((c for c in w.get('checks',[]) if c['id']==binding.get('check') and c['stage']=='implementation-conformance'),None)
            if check:
                for role,relative in (('receipt','evidence/'+check['id']+'.json'),('report','reports/'+check['id']+'.xml')):
                    path=wpath.parent/'.cat-flow'/relative
                    if path.is_file():
                        require(not path.is_symlink() and path.resolve().is_relative_to((wpath.parent/'.cat-flow').resolve()),'runtime check evidence must be regular and in the script-owned root')
                        result[prefix+':'+role]={'path':str(path.resolve()),'sha256':sha(path.read_bytes())}
    if kind=='implementation-conformance':
        for check in w.get('checks',[]):
            if check['stage']!='implementation-conformance':continue
            for role,relative in (('receipt','evidence/'+check['id']+'.json'),('report','reports/'+check['id']+'.xml')):
                path=wpath.parent/'.cat-flow'/relative
                if path.is_file():
                    require(not path.is_symlink() and path.resolve().is_relative_to((wpath.parent/'.cat-flow').resolve()),
                            'implementation Check evidence must be regular and in the script-owned root')
                    result['check:'+check['id']+':'+role]={'path':str(path.resolve()),'sha256':sha(path.read_bytes())}
    if kind=='implementation-conformance' and conf.get('queue'):
        for check in w.get('checks',[]):
            if check['stage']!='regression':continue
            for role,relative in (('receipt','evidence/'+check['id']+'.json'),('report','reports/'+check['id']+'.xml')):
                path=wpath.parent/'.cat-flow'/relative
                if path.is_file():
                    require(not path.is_symlink() and path.resolve().is_relative_to((wpath.parent/'.cat-flow').resolve()),
                            'regression evidence must be regular and in the script-owned root')
                    result['regression:'+check['id']+':'+role]={'path':str(path.resolve()),'sha256':sha(path.read_bytes())}
        if any(c['stage']=='regression' for c in w.get('checks',[])):
            result['regression:work']={'path':str(wpath.resolve()),'sha256':sha(wpath.read_bytes())}
            if conf.get('tests_output'):
                path=compilation_location(wpath,w,conf,'tests_output')
                if path.is_file():
                    result['regression:generated']={'path':str(path),'sha256':sha(path.read_bytes())}
        queue_file=Path(compilation_path(wpath,w,conf,'queue',True))
        queue_data=read_json(queue_file)
        root=wpath.parent/'.cat-flow'/'evidence'
        for item in queue_data.get('items',[]):
            if item.get('status')!='done':continue
            evidence=cat_queue.resolve_evidence(item.get('evidence_ref'), root)
            result['green:'+item['id']]={'path':str(evidence.resolve()),
                                         'sha256':sha(evidence.read_bytes())}
            try:
                report=queue_evidence.report_path(root,read_json(evidence))
                if report.is_file():
                    result['green-report:'+item['id']]={'path':str(report.resolve()),'sha256':sha(report.read_bytes())}
            except (Blocked,OSError,ValueError,TypeError):
                # Invalid or missing reports cannot prove Green; preserve the
                # receipt hash and let the canonical Gate return non-passed.
                pass
    if kind=='process-closure':
        for key in ('composition_binding',):
            if conf.get(key):
                path=Path(compilation_path(wpath,w,conf,key,True))
                result[key]={'path':str(path),'sha256':sha(path.read_bytes())}
        if conf.get('composition_binding'):
            try:
                _,assemblies=composition_runtime.composition_source_inputs(result['composition_binding']['path'])
            except (composition_runtime.CompositionError,ValueError,OSError,KeyError,TypeError) as exc:
                raise Blocked('composition Source input invalid: '+str(exc)) from exc
            for process,entries in assemblies.items():
                for key,entry in entries.items():
                    result['composition_source:'+process+':'+key]=entry
        for i,rel in enumerate(conf.get('composition_models',[]),1):
            entry={**conf,'model':rel}
            path=Path(compilation_path(wpath,w,entry,'model',True))
            result['composition_model:'+str(i)]={'path':str(path),'sha256':sha(path.read_bytes())}
    return result


def _implementation_repository_snapshot(wpath, w):
    """Pin an implementation Gate to both working-tree bytes and Git HEAD.

    Different commits can have the same tracked/untracked file contents. A
    Work receipt against one commit must not be reused after a ref moves to
    another commit, even when that checkout's file tree is unchanged. Write
    guards continue to compare file paths only (via _repo_state).
    """
    state = _repo_state(wpath, w, for_gate=True)
    heads = {}
    for repository in w.get('repositories', []):
        root = resolve_dir(wpath, w, '@repo:' + repository['name'])
        heads[repository['name']] = (git_cmd(root, 'rev-parse', 'HEAD')
                                     if (root / '.git').exists() else 'not-available')
    return {'files': state, 'heads': heads}


def _implementation_repository_fingerprint(wpath,w):
    return sha(json_bytes(_implementation_repository_snapshot(wpath,w)))


def _verification_execution_state(wpath,w,check,state):
    # Preserve legitimate declared output writes without exempting production
    # source or declared inputs from the pre/post comparison.
    cwd=resolve_dir(wpath,w,check['cwd'])
    outputs={(cwd/raw).resolve() for raw in check.get('output_paths',[])}
    files={}
    for repository in w['repositories']:
        name=repository['name'];root=resolve_dir(wpath,w,'@repo:'+name)
        permitted={p.relative_to(root).as_posix() for p in outputs if under(p,root)}
        production = scope_patterns(root, repository.get('production_paths',[]),
                                    set(state['files'][name]) | permitted)
        require(not any(fnmatch.fnmatchcase(p,pattern) for p in permitted
                        for pattern in production),
                'verification outputs cannot include production source')
        files[name]={p:h for p,h in state['files'][name].items() if p not in permitted}
    return {'files':files,'heads':state['heads']}


def conformance_runtime_fingerprint(kind, w):
    """Content identity of common Gate code and applicable technology runtime.

    The catalogue owns technology selection. A technology Skill is not a
    dependency of specification/Model closure; nor is an unadopted technology
    a dependency of implementation acceptance. Retain the common runtime and
    routing conservatively, and include adopted Skills / selected profile
    scripts only for the implementation Gate.
    """
    require(kind in CONFORMANCE_GATES, 'unknown conformance gate')
    scripts = ROOT / 'scripts'
    routing = ROOT / 'config' / 'routing.json'
    require((scripts / 'cat_flow.py').is_file() and routing.is_file(),
            'CAT Gate runtime scripts/routing missing')
    catalogue = read_json(routing)
    by_technology = catalogue.get('technology_skills', {})
    profiles = catalogue.get('implementation_profiles', {})
    adopted = set(w.get('technologies', [])) if kind == 'implementation-conformance' else set()
    all_skills, selected_skills = set(), set()
    for technology, raw in by_technology.items():
        skills = {raw} if isinstance(raw,str) else set(raw)
        all_skills.update(skills)
        if technology in adopted:
            selected_skills.update(skills)
    profile_scripts = set()
    selected_scripts = set()
    conf = w.get('compilation') or {}
    for field, row in profiles.items():
        relative = Path(row['script'])
        profile_scripts.add(relative.as_posix())
        if conf.get(field) and adopted.intersection(row['technologies']):
            selected_scripts.add(relative.as_posix())
    files = [*scripts.rglob('*.py'), *((ROOT / 'skills').rglob('*.py')),
             *scripts.rglob('*.mjs'), *scripts.rglob('*.cjs'), *((ROOT / 'skills').rglob('*.mjs')),
             *scripts.rglob('*.java'), routing]
    inventory = []
    for path in sorted(files, key=lambda x: x.relative_to(ROOT).as_posix()):
        relative = path.relative_to(ROOT)
        name = relative.as_posix()
        # Existing shared scripts remain conservative dependencies. Only the
        # catalogue's technology-specific profiles/Skills are selected here.
        if name in profile_scripts and name not in selected_scripts:
            continue
        if (len(relative.parts)>2 and relative.parts[0]=='skills'
                and relative.parts[1] in all_skills
                and relative.parts[1] not in selected_skills):
            continue
        require(path.is_file() and not path.is_symlink(),
                'CAT Gate runtime file must be regular: ' + str(path))
        inventory.append({'path': name, 'sha256': sha(path.read_bytes())})
    return sha(json_bytes({'schema': 'cat-gate-runtime-inventory/v2',
                           'gate':kind,'files': inventory}))


def conformance_evidence_identity(wpath, w, kind):
    """Identity of the exact inputs to the selected Gate, not its outputs."""
    identity = {
        'context_sha256': conformance_context_sha(w,kind),
        'input_sha256': conformance_input_hashes(wpath, w, kind),
        'runtime_sha256': conformance_runtime_fingerprint(kind,w),
    }
    if kind == 'implementation-conformance':
        identity['repo_state_sha256'] = _implementation_repository_fingerprint(wpath, w)
    return identity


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


def record_conformance_evidence(wpath, w, kind, result, *, expected_identity=None):
    # Re-read Work after execution, rather than hashing its original parsed
    # object again. Compare only this Gate's existing dependency inventory.
    if expected_identity is not None:
        _, current_work = work_file(str(wpath))
        identity = conformance_evidence_identity(wpath, current_work, kind)
        if identity != expected_identity:
            return {'gate':kind,'status':'blocked',
                    'reason':'conformance inputs, context, runtime or repository changed during execution; no new receipt saved'}
    else:
        identity = conformance_evidence_identity(wpath, w, kind)
    if kind == 'implementation-conformance':
        require_current_observed_inputs(wpath,w,result.get('technology_results',[]))
        if ('implementation_checks' in result and
                result['implementation_checks']!=implementation_check_results(wpath,w)):
            return {'gate':kind,'status':'blocked',
                    'reason':'implementation Check evidence changed during evaluation; no new receipt saved'}
    runtime = wpath.parent / '.cat-flow' / 'conformance'
    runtime.mkdir(parents=True, exist_ok=True)
    supporting = result.get('evidence')
    payload = {
        'schema': 'cat-conformance-evidence/v1',
        'work_id': w['id'],
        'gate': kind,
        **identity,
        'verdict': result['status'],
        **({'reason_code': result['reason_code']} if 'reason_code' in result else {}),
        'reason': result.get('reason', ''),
        'supporting_evidence': supporting,
        'source_model_evidence':result.get('source_model_evidence'),
        **({'unverified_domain_rule_ids':result['unverified_domain_rule_ids']}
           if result.get('unverified_domain_rule_ids') else {}),
        'composition_evidence':result.get('composition_evidence'),
    }
    if kind == 'implementation-conformance':
        payload['technology_results'] = result.get('technology_results', [])
        if 'evaluated_obligations' in result:
            evaluated=evaluated_obligation_identity(wpath,result.get('evaluated_obligations_sha256'))
            require(evaluated['path']==str(Path(result['evaluated_obligations']).resolve()),
                    'evaluated implementation obligations path mismatch')
            payload['evaluated_obligations']=evaluated
        if 'tce_test_evidence' in result:
            payload['tce_test_evidence']=result['tce_test_evidence']
        if 'implementation_checks' in result:
            payload['implementation_checks']=result['implementation_checks']
    path = runtime / (kind + '.json')
    path.write_bytes(json_bytes(payload))
    output = dict(result)
    output['supporting_evidence'] = supporting
    output['evidence'] = str(path)
    return output


def conformance_evidence_status(wpath, w, kind):
    path = wpath.parent / '.cat-flow' / 'conformance' / (kind + '.json')
    if not path.is_file():
        return {'status': 'not-run', 'evidence': '', 'reason': 'deterministic conformance evidence missing'}
    try:
        e = read_json(path)
        if e.get('schema') != 'cat-conformance-evidence/v1' or e.get('work_id') != w['id'] or e.get('gate') != kind:
            return {'status': 'stale', 'evidence': str(path), 'reason': 'conformance evidence identity mismatch'}
        if e.get('context_sha256') != conformance_context_sha(w,kind):
            return {'status': 'stale', 'evidence': str(path), 'reason': 'conformance context changed'}
        if e.get('runtime_sha256') != conformance_runtime_fingerprint(kind,w):
            return {'status': 'stale', 'evidence': str(path), 'reason': 'CAT Gate runtime code/routing changed'}
        # A recorded subset is not sufficient: deleting the TCE
        # or any other required inputs must not preserve an old 'passed' verdict.
        # Reconstruct the entire dependency set from the current Work and
        # require both its members and every byte digest to match exactly.
        stored_inputs=e.get('input_sha256')
        if not isinstance(stored_inputs,dict):
            return {'status': 'stale', 'evidence': str(path),
                    'reason': 'conformance input inventory missing'}
        # Legacy reviewer-only Work receipts can be materialized without a
        # Compilation section; they have no discoverable file dependencies.
        # Once a Compilation is declared, require the *complete* live set.
        current_inputs=(conformance_input_hashes(wpath,w,kind)
                        if w.get('compilation') else {})
        if stored_inputs != current_inputs:
            return {'status': 'stale', 'evidence': str(path),
                    'reason': 'conformance input inventory changed'}
        if e.get('verifier_evidence') is not None:
            return {'status':'stale','evidence':str(path),'reason':'retired fixture diagnostic attachment requires regeneration'}
        if kind == 'implementation-conformance':
            if e.get('repo_state_sha256') != _implementation_repository_fingerprint(wpath, w):
                return {'status': 'stale', 'evidence': str(path), 'reason': 'implementation repository state changed'}
            try:
                require_current_observed_inputs(wpath,w,e.get('technology_results',[]))
            except (Blocked,OSError) as exc:
                return {'status':'stale','evidence':str(path),'reason':str(exc)}
            if 'evaluated_obligations' in e or 'tce_test_evidence' in e:
                evaluated=e.get('evaluated_obligations')
                if (not isinstance(evaluated,dict) or
                        evaluated!=evaluated_obligation_identity(wpath,evaluated.get('sha256'))):
                    return {'status':'stale','evidence':str(path),'reason':'evaluated implementation obligations identity changed'}
            # A Check can run under @work, outside the declared product repo.
            # Revalidate its own context, not just the Gate's file inventory.
            if ('implementation_checks' in e or
                    (e.get('verdict')=='passed' and any(c['stage']=='implementation-conformance'
                                                        for c in w.get('checks',[])))):
                if e.get('implementation_checks')!=implementation_check_results(wpath,w):
                    return {'status':'stale','evidence':str(path),'reason':'implementation Check evidence changed'}
            if e.get('effect_correlation_evidence') is not None:
                return {'status':'stale','evidence':str(path),'reason':'retired Effect diagnostic attachment requires regeneration'}
            if 'runtime_boundary_evidence' in e:
                return {'status':'stale','evidence':str(path),'reason':'retired runtime boundary evidence requires regeneration'}
            if e.get('verdict')=='passed' and any(
                    conformance_evidence_status(wpath,w,gate)['status']!='passed'
                    for gate in ('process-closure','model-conformance')):
                return {'status':'stale','evidence':str(path),'reason':'predecessor Gate is not currently passed'}
        return {'status': e.get('verdict', 'inconclusive'), 'evidence': str(path), 'reason': e.get('reason', '')}
    except (OSError, KeyError, Blocked):
        return {'status': 'stale', 'evidence': str(path), 'reason': 'conformance evidence cannot be revalidated'}



def _verdict_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError('ambiguous validator response')
    return fields


def _source_model_passed(check, model_path):
    """Accept only a complete independent verdict for these model bytes."""
    return (isinstance(check, dict)
            and set(check) == {'schema', 'status', 'mismatches', 'source_semantics', 'model_sha256'}
            and check['schema'] == 'cat-model-conformance/v1'
            and check['status'] == 'passed' and check['mismatches'] == []
            and isinstance(check['source_semantics'], list)
            and all(isinstance(key, str) for key in check['source_semantics'])
            and {'triggers', 'fields', 'rules', 'effects'} <= set(check['source_semantics'])
            and check['model_sha256'] == sha(model_path.read_bytes()))


def _gate_error(kind, code, reason):
    return {'gate': kind, 'status': 'blocked', 'reason_code': code, 'reason': reason[-1800:]}


def conformance_work(wpath, w, kind):
    require(kind in CONFORMANCE_GATES, 'unknown conformance gate')
    conf = w.get('compilation')
    require(conf is not None, 'conformance requires Compilation inputs')
    if 'verifier_registry' in conf:
        return {'gate':kind,'status':'blocked','reason':'retired verifier_registry; remove from Work and run fixture diagnostic separately'}
    retired=sorted(RETIRED_EFFECT_FIELDS.intersection(conf))
    if retired:
        return {'gate':kind,'status':'blocked','reason':'retired Effect diagnostic fields: '+', '.join(retired)+'; remove from Work and run diagnostic separately'}
    if kind == 'process-closure':
        if len(w['scope']['process_ids']) != 1:
            if not conf.get('composition_models'):
                return {'gate':kind,'status':'inconclusive',
                        'reason':'cross-Process closure requires explicit model collection and typed bindings'}
            try:
                paths=[]
                for rel in conf['composition_models']:
                    entry={**conf,'model':rel}
                    paths.append(compilation_path(wpath,w,entry,'model',True))
                binding=compilation_path(wpath,w,conf,'composition_binding',True) if conf.get('composition_binding') else None
                composed=composition_runtime.compose(paths,binding)
            except (composition_runtime.CompositionError,Blocked,ValueError,OSError,KeyError,TypeError) as exc:
                return {'gate':kind,'status':'blocked','reason':str(exc)}
            path=wpath.parent/'.cat-flow'/'cache'/'process-composition.json'
            path.parent.mkdir(parents=True,exist_ok=True)
            path.write_bytes(json_bytes(composed))
            return {'gate':kind,'status':'inconclusive' if composed['status']=='passed' else composed['status'],
                    'composition_evidence':str(path),
                    'reason':composed['reason'] if composed['status']=='blocked' else 'typed composition evidence recorded; independent local Model Conformance and interleaving/effect proofs remain required'}
        runtime = wpath.parent / '.cat-flow' / 'cache'
        runtime.mkdir(parents=True, exist_ok=True)
        def loc(key): return compilation_path(wpath, w, conf, key, False)
        try:
            tces = compilation_tce_paths(wpath, w, conf, True)
            pis=compilation_pi_paths(wpath,w,conf,True)
            rules=rule_cli_args(wpath,w,conf,True)
        except Blocked as exc:
            return {'gate':kind,'status':'blocked','reason':str(exc)}
        argv=[sys.executable,str(ROOT/'scripts/cat_compile_v2.py'),'model',loc('process'),pis[0],*tces]
        for pi in pis[1:]:argv+=['--pi-extra',pi]
        argv+=rules
        argv+=['--allow-partial']
        if conf.get('domain_rule'): argv += ['--domain-rule',loc('domain_rule')]
        # Only a newly generated, independently checked Model can establish
        # incomplete coverage. No compiler failure is a proof of uncertainty.
        model_path = runtime / 'process-closure.model.json'
        try:
            with tempfile.TemporaryDirectory(dir=runtime) as out:
                candidate = Path(out) / model_path.name
                p = subprocess.run([*argv, '-o', str(candidate)], cwd=ROOT, text=True,
                                   capture_output=True, timeout=60, check=False)
                if p.returncode or p.stderr or p.stdout:
                    return _gate_error(kind, 'compiler-rejected',
                                       (p.stderr or p.stdout).strip() or 'compiler did not complete')
                model = read_json(candidate)
                candidate.replace(model_path)
        except (Blocked, OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return _gate_error(kind, 'invalid-compiler-response', str(exc))
        # A Compiler's own success is not an independent proof that the
        # TestModel preserves its normative Source. A formally passed
        # Closure must also survive a separately derived Source→Model
        # comparison. The independent validator cannot discharge any
        # still-unverified free-text Rule or real Provider effect.
        try:
            source_check = source_model_runtime.validate(
                loc('process'), pis, tces, model_path,
                loc('domain_rule') if conf.get('domain_rule') else None,
                common_rules=compilation_paths(wpath,w,conf,'common_rules','common_rule',True),
                domain_specs=compilation_paths(wpath,w,conf,'domain_specs','domain_spec',True))
        except (Blocked, OSError, ValueError, KeyError, TypeError) as exc:
            return _gate_error(kind, 'source-model-rejected',
                               'independent Source-to-Model comparison failed: ' + str(exc))
        source_receipt = runtime/'process-closure-source-model.json'
        source_receipt.write_bytes(json_bytes(source_check))
        if not _source_model_passed(source_check, model_path):
            return {'gate':kind,'status':'blocked',
                    'source_model_evidence':str(source_receipt), 'reason_code':'source-model-rejected',
                    'reason':'independent Source-to-Model comparison rejected the generated Model'}
        if (not isinstance(model, dict) or model.get('schema') != compiler.M
                or model.get('status') not in ('draft', 'confirmed')
                or model.get('coverage_requirement') not in ('closed', 'partial')
                or not isinstance(model.get('coverage_checks'), dict)
                or any(not isinstance(item, dict) or item.get('result') not in
                       ('proved', 'unproven', 'conflict', 'uncovered')
                       for item in model['coverage_checks'].values())):
            return _gate_error(kind, 'invalid-model', 'invalid compiler proof inventory')
        if model.get('status')!='confirmed' or model.get('unverified_rule_ids') or model.get('unresolved_domains') or model.get('presence_unproven') or model.get('unresolved_interfaces'):
            return {'gate':kind,'status':'inconclusive','reason_code':'normative-inputs-unproved','evidence':str(model_path),
                    'reason':'model has partial, unverified, unresolved or non-confirmed normative inputs'}
        if model.get('coverage_requirement') != 'closed':
            return {'gate':kind,'status':'inconclusive','reason_code':'partial-coverage','evidence':str(model_path),
                    'reason':'local TCE coverage is partial; assembled Process closure requires additional deterministic or review evidence'}
        if not all(x.get('result') == 'proved' for x in model.get('coverage_checks', {}).values()):
            return {'gate':kind,'status':'inconclusive','reason_code':'coverage-unproved','evidence':str(model_path),
                    'reason':'closed-world declaration exists but closure proof is incomplete'}
        return {'gate':kind,'status':'passed','reason_code':'closure-proved','evidence':str(model_path),
                'source_model_evidence':str(source_receipt),
                **({'unverified_domain_rule_ids':model['unverified_domain_rule_ids']}
                   if model.get('unverified_domain_rule_ids') else {}),
                'reason':'independent Source-to-Model conformance and finite closed-world coverage passed; all applicable model Rules have source-bound intrinsic proofs'}
    if kind == 'model-conformance':
        require(conf.get('model'), 'model-conformance requires Compilation Model')
        def loc(key): return compilation_path(wpath, w, conf, key, True)
        pis=compilation_pi_paths(wpath,w,conf,True)
        argv=[sys.executable,str(ROOT/'scripts/cat_model_conformance.py'),loc('process'),pis[0],loc('model')]
        for pi in pis[1:]:argv+=['--pi-extra',pi]
        argv+=rule_cli_args(wpath,w,conf,True)
        for tce in compilation_tce_paths(wpath, w, conf, True):
            argv += ['--tce', tce]
        if conf.get('domain_rule'): argv += ['--domain-rule',loc('domain_rule')]
        try:
            p = subprocess.run(argv, cwd=ROOT, text=True, capture_output=True, timeout=60, check=False)
            if p.returncode or p.stderr:
                return _gate_error(kind, 'validator-rejected',
                                   (p.stderr or p.stdout).strip() or 'validator did not complete')
            check = decimal_integer.loads(p.stdout, object_pairs_hook=_verdict_fields)
            if not _source_model_passed(check, Path(loc('model'))):
                return _gate_error(kind, 'invalid-validator-response', 'inconsistent Source-to-Model verdict')
        except (OSError, ValueError, subprocess.TimeoutExpired) as exc:
            return _gate_error(kind, 'invalid-validator-response', str(exc))
        return {'gate':kind,'status':'passed','reason_code':'source-model-matched','evidence':p.stdout.strip(),
                'reason':'independent source-to-TestModel semantic inventory matched'}
    tech = technology_conformance(wpath, w, conf)
    # A technology-wide rejection is independently binding, even when no
    # particular semantic obligation was refuted. Preserve the other
    # obligation and TCE verdicts instead of returning before evaluating them.
    technology_blocked=tech['status']=='blocked'
    require(conf.get('obligations'), 'implementation-conformance requires Compilation Obligations')
    obligation_check=obligations_work(wpath,w,check=True)
    if obligation_check['status'] != 'passed':
        return {'gate':kind,'status':'blocked',
                'reason':obligation_check.get('stderr') or 'implementation obligation skeleton is stale or not deterministic'}
    path=compilation_path(wpath,w,conf,'obligations',True)
    skeleton=read_json(Path(path))
    require(skeleton.get('schema')=='cat-implementation-obligations/v1','wrong implementation obligation schema')
    queue=None
    verified_green={}
    history_issue=None
    if conf.get('queue'):
        qpath=Path(compilation_path(wpath,w,conf,'queue',True))
        queue=read_json(qpath)
        if any(x.get('status')=='done' for x in queue.get('items',[])):
            if not (conf.get('model') and conf.get('vectors')):
                history_issue={'status':'inconclusive',
                               'reason':'completed Queue needs exact model/vectors and Green receipts'}
            else:
                try:
                    require(conf.get('binding'), 'canonical Queue Green evidence requires selected test binding')
                    verified_green=queue_evidence.verify(
                        w['id'],qpath,
                        compilation_path(wpath,w,conf,'model',True),
                        compilation_path(wpath,w,conf,'vectors',True),
                        wpath.parent/'.cat-flow'/'evidence',
                        binding_path=compilation_path(wpath,w,conf,'binding',True),
                        technologies=w.get('technologies',[]),
                        model=work_test_model(wpath,w))
                except (Blocked,ValueError,KeyError,OSError,TypeError) as exc:
                    history_issue={'status':'blocked','reason':'Queue Green evidence invalid: '+str(exc)}
            # Invalid execution history cannot erase independent structural
            # or domain evidence. Keep it as its own non-passing result.
    required_constraints = declared_constraint_technologies(wpath,w,conf)
    model_gate=conformance_evidence_status(wpath,w,'model-conformance')
    runtime=wpath.parent/'.cat-flow'/'cache'
    runtime.mkdir(parents=True,exist_ok=True)
    # Execution completion is a separate check from the obligation inventory.
    # A valid receipt for a rule is not evidence that the entire current
    # deterministic selection was executed. Preserve known obligation
    # failures even if the TCE test check is incomplete.
    tce_test_evidence={'status':'not-run','reason':'TDD Queue is missing'}
    if queue is not None:
        queue_items=queue.get('items',[])
        remaining=sum(x.get('status')!='done' for x in queue_items)
        verified_count=sum(len(refs) for refs in verified_green.values())
        tce_test_evidence={'status':'inconclusive','selected':len(queue_items),
                           'verified':verified_count,'remaining':remaining,
                           'reason':'complete canonical selection with verified Green receipts required'}
        if history_issue is not None:
            tce_test_evidence.update(history_issue)
        elif queue_items and not remaining and verified_count==len(queue_items):
            try:
                selection_check=compile_work(wpath,w,'vectors',check=True)
                if selection_check['status']=='passed' and selection_check.get('normative'):
                    regression=final_regression_evidence(wpath,w)
                    tce_test_evidence.update(history_status='passed',regression=regression,
                        status='passed' if regression['status']=='passed' else 'blocked' if regression['status']=='blocked' else 'inconclusive',
                        reason=regression['reason'])
                else:
                    tce_test_evidence.update(status='blocked',reason=selection_check.get('stderr') or 'canonical normative vector selection check failed')
            except (Blocked,ValueError,KeyError,OSError,TypeError,subprocess.TimeoutExpired) as exc:
                tce_test_evidence.update(status='blocked',reason='canonical normative vector selection check failed: '+str(exc))
    regression=tce_test_evidence.get('regression',{})
    regression_check=next((c for c in w.get('checks',[]) if c['id']==regression.get('check_id')),None) if regression.get('status')=='passed' else None
    for result in test_execution_conformance(wpath,w,conf,queue if history_issue is None else None,regression_check):
        # A separate runner result must not erase a proved contradiction.
        tech['results']=[x for x in tech['results'] if x['technology']!=result['technology']
                         or x.get('status')=='blocked']+[result]
    data=obligation_runtime.aggregate(skeleton,queue,tech['results'],model_gate,verified_green=verified_green)
    checks=implementation_check_results(wpath,w)
    attach_domain_check_results(wpath,w,data,checks,model_gate)
    data['tce_test_evidence']=tce_test_evidence
    evaluated=runtime/'implementation-obligations-evaluated.json'
    evaluated_bytes=json_bytes(data)
    evaluated.write_bytes(evaluated_bytes)
    items=data.get('items')
    require(isinstance(items,list) and items,'implementation obligations required')
    allowed_categories={'interface','capability','domain','implementation-constraint'}
    required={'interface','capability','domain'}
    if required_constraints:
        required.add('implementation-constraint')
    categories=set()
    for item in items:
        require(isinstance(item,dict),'obligation must be object')
        require(item.get('category') in allowed_categories,'unknown obligation category')
        require(isinstance(item.get('source_ref'),str) and item['source_ref'],'obligation source_ref required')
        require(isinstance(item.get('method'),str) and item['method'],'obligation verification method required')
        require(isinstance(item.get('limitation'),str) and item['limitation'],'obligation limitation required')
        require(item.get('status') in ('passed','failed','inconclusive','not-run'),'invalid obligation status')
        if item['status'] in ('passed','failed'):
            require(isinstance(item.get('evidence'),str) and item['evidence'],item['status']+' obligation needs evidence')
        if item['status'] in ('inconclusive','not-run'):
            require(isinstance(item.get('reason'),str) and item['reason'],item['status']+' obligation needs reason')
        categories.add(item['category'])
    missing=sorted(required-categories)
    # Declared stage Checks are independently required by this Work, just
    # as status_work reports. A successful Check is not by itself a proof
    # of a particular Interface/Capability/Domain obligation.
    base={'missing_categories':missing,'technology_results':tech['results'],
          'evaluated_obligations':str(evaluated),'evaluated_obligations_sha256':sha(evaluated_bytes),
          'tce_test_evidence':tce_test_evidence,'implementation_checks':checks}
    if any(x['status']=='failed' for x in items):
        return {'gate':kind,'status':'blocked','reason':'one or more implementation obligations failed',**base}
    if technology_blocked:
        return {'gate':kind,'status':'blocked','reason':'technology conformance violation',**base}
    if tce_test_evidence['status']=='blocked':
        return {'gate':kind,'status':'blocked','reason':tce_test_evidence['reason'],**base}
    if any(x['status'] in ('blocked','failed') for x in checks.values()):
        return {'gate':kind,'status':'blocked','reason':'declared implementation-conformance Check failed',**base}
    if any(x['status']!='passed' for x in checks.values()):
        return {'gate':kind,'status':'inconclusive','reason':'current declared implementation-conformance Check evidence required',**base}
    if missing or any(x['status'] in ('inconclusive','not-run') for x in items):
        return {'gate':kind,'status':'inconclusive','reason':'obligations are incomplete or not machine-decidable',**base}
    predecessor=conformance_evidence_status(wpath,w,'process-closure')
    if predecessor.get('status')!='passed' or model_gate.get('status')!='passed':
        return {'gate':kind,'status':'inconclusive',
                'reason':'fresh passed process-closure and model-conformance evidence required',**base}
    if tce_test_evidence['status']!='passed':
        return {'gate':kind,'status':'inconclusive','reason':tce_test_evidence['reason'],**base}
    return {'gate':kind,'status':'passed',
            'reason':'all CAT implementation obligations, predecessor Gates and canonical TCE evidence passed',**base}


def _guard_relative_name(path):
    """Portable relative paths; retain literal backslashes on POSIX."""
    require(isinstance(path, PurePath), 'guard path must be a pathlib value')
    return path.as_posix()


def _declared_check_files(wpath, w, root):
    """Exact Work-declared dependencies, including Git-ignored inputs/outputs."""
    result = set()
    for check in w.get('checks', []):
        cwd = resolve_dir(wpath, w, check['cwd']).resolve()
        for name in check.get('input_paths', []) + check.get('output_paths', []):
            path = cwd / name
            require(not Path(name).is_absolute() and '..' not in Path(name).parts and under(path, cwd),
                    f'check dependency outside cwd: {name}')
            if path.is_relative_to(root):
                result.add(path.relative_to(root).as_posix())
    if wpath.resolve().is_relative_to(root):
        result.add(wpath.resolve().relative_to(root).as_posix())
    return result


def _snapshot_files(root, *, ignored_patterns=(), declared=(), excluded_roots=(), include_declared=False,
                    installed_paths=()):
    """Inventory actual files, not language-specific cache/build directory names.

    Git supplies tracked and non-ignored candidates. Ignored files enter the
    inventory when a declared Work scope or explicit dependency requires them.
    Non-Git roots are conservatively bounded, not silently pruned by name.
    This is change detection within the stated inventory, not an OS sandbox.
    """
    root = Path(root).resolve()
    require(root.is_dir(), f'snapshot root unavailable: {root}')
    excluded = tuple(Path(p).resolve() for p in excluded_roots)

    def outside_inventory(path):
        return any(path.is_relative_to(p) for p in excluded)

    if (root / '.git').exists():
        names = git_file_names(root, '-co', '--exclude-standard')
        if ignored_patterns or installed_paths:
            for name in git_file_names(root, '--others', '--ignored', '--exclude-standard'):
                if any(fnmatch.fnmatchcase(name, pat) for pat in ignored_patterns):
                    names.add(name)
                elif any(fnmatch.fnmatchcase(name, pat) for pat in installed_paths):
                    # Interpreter caches are not installed sources. Tracked
                    # and explicitly declared inputs remain unconditional.
                    if not (name.endswith('.pyc') and '/__pycache__/' in name):
                        names.add(name)
    else:
        names = set()
        def scan_error(exc):
            raise exc
        for directory, dirs, files in os.walk(root, onerror=scan_error, followlinks=False):
            base = Path(directory)
            if outside_inventory(base):
                dirs[:] = []
                continue
            for name in list(dirs):
                path = base / name
                if path == root / '.git' or outside_inventory(path):
                    dirs.remove(name)
                    continue
                require(not path.is_symlink() and path.resolve() == path,
                        f'snapshot refuses linked directory: {path.relative_to(root)}')
            names.update((base / name).relative_to(root).as_posix() for name in files)
            require(len(names) <= 20000, 'non-Git snapshot too large; select a narrower Work root')
    names.update(declared)
    state = {}
    total = 0
    for name in sorted(names):
        path = root / name
        if (outside_inventory(path) and not (include_declared and name in declared)) or path == root / '.git':
            continue
        require(path.is_relative_to(root) and not path.is_symlink() and path.resolve() == path,
                f'snapshot refuses linked or escaped path: {name}')
        if not path.exists():
            continue  # deletion is a difference from an existing baseline
        require(path.is_file(), f'snapshot requires regular file: {name}')
        total += path.stat().st_size
        require(len(state) < 20000 and total <= 256 * 1024 * 1024,
                'snapshot too large; narrow the Work scope or separate the dependency root')
        state[name] = sha(path.read_bytes())
    return state


def _repo_state(wpath,w, *, for_gate=False, extra_paths=(), baseline=None):
    result = {}
    evidence_root = wpath.parent.resolve() / '.cat-flow'
    # Guard owns only its own baseline; Gate receipts must not invalidate
    # themselves when the Work happens to reside inside the bound repository.
    exclusion = evidence_root if for_gate else evidence_root / 'guards'
    for repo in w['repositories']:
        root = resolve_dir(wpath, w, '@repo:' + repo['name']).resolve()
        patterns = set(repo.get('allowed_paths', []) + repo.get('production_paths', []) +
                       repo.get('test_paths', []))
        if extra_paths and evidence_root.is_relative_to(root):
            patterns.add(evidence_root.relative_to(root).as_posix()+'/**')
        patterns = scope_patterns(root, patterns, (baseline or {}).get(repo['name'], {}))
        result[repo['name']] = _snapshot_files(root, ignored_patterns=patterns,
                                              declared=_declared_check_files(wpath,w,root) |
                                                  {p.relative_to(root).as_posix() for p in extra_paths if p.is_relative_to(root)},
                                              excluded_roots=(exclusion,), include_declared=for_gate)
    return result


def _workspace_state(wpath, w, extra_paths=()):
    root = workspace_root(wpath).resolve()
    repo_roots = [resolve_dir(wpath, w, '@repo:' + repo['name']) for repo in w.get('repositories', [])]
    guard_root = wpath.parent.resolve() / '.cat-flow' / 'guards'
    # Lifecycle/Docs/TestModels are existing CAT-owned data scopes, not
    # technology conventions. They may intentionally be ignored by Git.
    patterns=['Lifecycle/**','Docs/**','TestModels/**']
    # Installer destinations can be ignored by Git. A normal Work stage
    # may consume these files but cannot install or replace shared code.
    installed=('.cat-system/**','.github/skills/**','.github/agents/**',
               '.agents/skills/**','.claude/skills/**','.claude/agents/**',
               'AGENTS.md','CLAUDE.md','.github/copilot-instructions.md')
    if extra_paths and guard_root.parent.is_relative_to(root):
        patterns.append(guard_root.parent.relative_to(root).as_posix()+'/**')
    return _snapshot_files(root, ignored_patterns=patterns, installed_paths=installed,
                           declared=_declared_check_files(wpath,w,root) |
                               {p.relative_to(root).as_posix() for p in extra_paths if p.is_relative_to(root)},
                           excluded_roots=(*repo_roots, guard_root, root/'.cat-flow/active-guards.json',
                                           root/'.cat-flow/rooms.lock'))


def _lifecycle_scope_ready(wpath,w):
    root=workspace_root(wpath)
    lifecycle=root/'Lifecycle'/'Works'
    if not lifecycle.is_dir() or not under(wpath,lifecycle):
        require(not (w.get('parent') or w.get('depends_on')),
                'cannot verify deepest-ready scope outside standard Lifecycle/Works placement')
        return {'enforced':False,'ready':True}
    active=[]
    completed=set()
    blocked_ids=set()
    for state in ('New','InProgress','Blocked','Completed','Cancelled'):
        base=lifecycle/state
        if not base.is_dir():
            continue
        for work_dir in sorted(x for x in base.iterdir() if x.is_dir()):
            if state=='Completed':
                completed.add(work_dir.name)
                continue
            if state=='Cancelled':
                continue
            if state=='Blocked':
                blocked_ids.add(work_dir.name)
            candidates=[work_dir/'Work.md',work_dir/'work.json']
            hit=next((x for x in candidates if x.is_file()),None)
            if hit:
                active.append(str(hit))
    require(active,'Lifecycle/Works contains no active Work manifests')
    order=cat_scope_order.build(active,completed)
    ready={x['id'] for x in order['ready'] if x['id'] not in blocked_ids}
    require(w['id'] in ready,
            'Work is not a deepest ready scope; ready='+','.join(sorted(ready)))
    return {'enforced':True,'ready':True,'ready_ids':sorted(ready)}


def _pending_guard(wpath,w,except_stage=None,except_conditional=None):
    folder=wpath.parent/'.cat-flow'/'guards'
    if not folder.is_dir():
        return None
    for path in sorted(folder.glob('*.json')):
        try:
            data=read_json(path)
        except Blocked:
            return {'verdict':'unreadable','path':str(path)}
        if data.get('work_id')!=w['id']:
            continue
        if data.get('stage')==except_stage and data.get('conditional')==except_conditional:
            continue
        if data.get('verdict') not in ('passed',):
            return {'stage':data.get('stage'),'verdict':data.get('verdict','pending'),'path':str(path)}
    return None


def _require_conditional_inconclusive(wpath,w,stage,conditional):
    if conditional is None:
        return
    require(conditional=='inconclusive','conditional Agent invocation is limited to inconclusive results')
    gate='process-closure' if stage=='spec-closure' else stage
    if gate in CONFORMANCE_GATES:
        state=conformance_evidence_status(wpath,w,gate)
        require(state.get('status')=='inconclusive',
                f'{stage} conditional reviewer requires current deterministic inconclusive evidence')
        # Normalize the Work directory (including Windows short-name aliases)
        # before checking the canonical receipt, but reject redirected evidence.
        receipt=wpath.parent.resolve()/'.cat-flow'/'conformance'/(gate+'.json')
        require(receipt.is_file() and receipt.resolve()==receipt
                and Path(state['evidence']).resolve()==receipt,
                'conformance receipt missing or redirected')
        context={'receipt':{'path':str(receipt),'sha256':sha(receipt.read_bytes())}}
        if stage=='implementation-conformance':
            evidence=read_json(receipt)
            evaluated=evidence.get('evaluated_obligations')
            require(isinstance(evaluated,dict) and
                    evaluated==evaluated_obligation_identity(wpath,evaluated.get('sha256')),
                    'implementation reviewer requires current evaluated obligations')
            report=read_json(evaluated['path'])
            items=[item for item in report['items'] if item['status']=='inconclusive']
            require(items,'no inconclusive implementation obligations for reviewer')
            context.update(evaluated_obligations=evaluated,obligations=items,
                           tce_test_evidence=evidence.get('tce_test_evidence'))
        return context
    if stage=='red':
        _verified_red_failure(wpath,w)
        return
    if stage=='git':
        require(any(x.get('status')=='inconclusive' for x in git_snapshot(wpath,w)),
                'git conditional reviewer requires inconclusive Git inspection')
        return
    # Non-normative legacy test-review remains an explicitly selected review path;
    # primary CAT-TDD flows do not include it.
    require(stage=='test-review','conditional reviewer lacks an inconclusive evidence contract for this stage')


def _verified_red_failure(wpath,w):
    """Verify the observed failure, not the semantic judgment of its cause."""
    wpath=Path(wpath).resolve()
    conf=w.get('compilation') or {}
    canonical=None;target=None;context=None
    if conf:
        require(w.get('mode')=='implementation' and w['specification']['status']=='confirmed'
                and w['specification'].get('decision_ref') and not conf.get('allow_draft'),
                'canonical Red requires confirmed non-draft Work')
        for key in ('queue','model','vectors','binding','tests_output'):
            require(conf.get(key),'canonical Red requires compilation.'+key)
        require_test_preparation_finished(wpath,w)
        for kind in ('process-closure','model-conformance'):
            require(conformance_evidence_status(wpath,w,kind)['status']=='passed',
                    'Red requires current '+kind+' evidence')
        target=current_tdd_target(wpath,w)
        _,canonical=current_tdd_generated(wpath,w)
        context=_queue_context(wpath,w)
    evidence_root=wpath.parent/'.cat-flow'/'evidence'
    for check in w.get('checks',[]):
        if check.get('stage')!='red' or check.get('runner')!='junit':
            continue
        if target is not None and check.get('test_ids')!=[target]:
            continue
        if check_evidence_status(wpath,w,check)['status']!='inconclusive':
            continue
        path=evidence_root/(check['id']+'.json')
        try:
            receipt=read_json(path)
            if type(receipt.get('exit_code')) is not int or receipt['exit_code']==0:
                continue
            report=queue_evidence.report_path(evidence_root,receipt)
            if not report.is_file() or sha(report.read_bytes())!=receipt.get('junit_sha256'):
                continue
            all_cases,named=junit_report(report,check['test_ids'])
            if (named!=receipt.get('observed_targets') or not named
                    or any(v!='failed' for v in named.values())
                    or any(v!='passed' for k,v in all_cases.items() if k not in named)):
                continue
            if canonical is not None:
                if any((receipt.get('queue_context') or {}).get(k)!=v for k,v in context.items()):
                    continue
                queue_evidence.verify_generated(receipt,canonical)
            return {'check_id':check['id'],'evidence':str(path),'sha256':sha(path.read_bytes())}
        except (Blocked,OSError,ValueError,KeyError,TypeError,ET.ParseError):
            continue
    raise Blocked('current named Red failure evidence required; semantic cause remains a separate review')


def _completed_tdd_queue(wpath,w):
    conf=w.get('compilation') or {}
    if not (conf.get('queue') and conf.get('binding')):
        return False
    _,queue=cat_queue.load(compilation_path(wpath,w,conf,'queue',True))
    return bool(queue['items']) and all(x['status']=='done' for x in queue['items'])


def _verified_regression_failure(wpath,w):
    # A failed final test may authorize a scoped production correction, but
    # neither a missing report nor an edited Queue can substitute for Red.
    checks=[c for c in w['checks'] if c['stage']=='regression']
    require(len(checks)==1,'one canonical regression Check is required')
    check=checks[0]
    require(check_evidence_status(wpath,w,check)['status']=='blocked',
            'current observed regression failure required for correction')
    context=canonical_regression(wpath,w,check)
    inputs=context['inputs'];root=wpath.parent/'.cat-flow'/'evidence'
    queue_evidence.verify(w['id'],inputs['queue']['path'],inputs['model']['path'],
                          inputs['vectors']['path'],root,binding_path=inputs['binding']['path'],
                          technologies=w['technologies'],model=work_test_model(wpath,w))
    path=root/(check['id']+'.json');receipt=read_json(path)
    require(receipt.get('regression_context')==context and type(receipt.get('exit_code')) is int
            and receipt['exit_code']!=0,'current observed regression failure required for correction')
    report=queue_evidence.report_path(root,receipt)
    require(report.is_file() and sha(report.read_bytes())==receipt.get('junit_sha256'),
            'regression failure report missing or changed')
    all_cases,named=junit_report(report,check['test_ids'])
    failed=sorted(k for k,v in named.items() if v=='failed')
    require(failed and named==receipt.get('observed_targets')
            and all(v in ('passed','failed') for v in named.values())
            and all(v=='passed' for k,v in all_cases.items() if k not in named),
            'regression correction requires an actual selected-vector failure, not runner error/skip')
    return {'check_id':check['id'],'evidence':str(path),'sha256':sha(path.read_bytes()),
            'failed_test_ids':failed}


def _verified_refactor_baseline(wpath,w):
    checks=[x for x in w.get('checks',[]) if x.get('stage')=='refactor-baseline']
    require(checks,'refactor requires at least one declared refactor-baseline check')
    refs=[]
    for check in checks:
        path=wpath.parent/'.cat-flow'/'evidence'/(check['id']+'.json')
        require(path.is_file(),'refactor baseline evidence missing: '+check['id'])
        evidence=read_json(path)
        require(evidence.get('work_id')==w['id'] and evidence.get('check_id')==check['id'],
                'refactor baseline evidence identity mismatch')
        require(evidence.get('stage')=='refactor-baseline' and evidence.get('verdict')=='passed',
                'refactor baseline must be passed')
        current=check_evidence_status(wpath,w,check)
        require(current['status']=='passed',
                'refactor baseline is stale or incomplete: '+current.get('reason',current['status']))
        refs.append({'check_id':check['id'],'evidence':str(path),'context_sha256':evidence['context_sha256']})
    return refs


def _verified_refactor_guard(wpath,w):
    """Consume the finished baseline without accepting a replaced test oracle."""
    guard=read_json(wpath.parent/'.cat-flow/guards/refactor.json')
    manifest=sha(wpath.read_bytes())
    baseline_ids={c['id'] for c in w['checks'] if c['stage']=='refactor-baseline'}
    require(guard.get('schema')=='cat-write-guard/v6'
            and guard.get('work_id')==w['id'] and guard.get('stage')=='refactor'
            and guard.get('conditional') is None and guard.get('verdict')=='passed'
            and guard.get('manifest_sha256')==manifest
            and guard.get('finished_manifest_sha256')==manifest
            and bool(baseline_ids)
            and {b['check_id'] for b in guard.get('refactor_baseline',[])}==baseline_ids,
            'current passed baseline and finished refactor guard required')
    inputs={(resolve_dir(wpath,w,c['cwd'])/raw).resolve()
            for c in w['checks'] if c['stage'] in ('refactor-baseline','regression')
            for raw in c.get('input_paths',[])}
    current=_repo_state(wpath,w,for_gate=True)
    for repo in w['repositories']:
        name=repo['name']; root=resolve_dir(wpath,w,'@repo:'+name)
        before=guard['repo_state'][name]; after=current[name]
        known=set(before)|set(after)
        production=scope_patterns(root, repo.get('production_paths',[]), known)
        tests=scope_patterns(root, repo.get('test_paths',[])+repo.get('test_support_paths',[]), known)
        for path in sorted(known):
            explicit=(root/path) in inputs
            protected=(any(fnmatch.fnmatchcase(path,p) for p in tests)
                       or (explicit and not any(fnmatch.fnmatchcase(path,p) for p in production)))
            require(not protected or before.get(path)==after.get(path),
                    'refactor oracle changed after baseline: '+name+'/'+path)
        inputs={p for p in inputs if not under(p,root)}
    workspace=workspace_root(wpath)
    for path in sorted(inputs):
        if under(path,workspace):
            relative=path.relative_to(workspace).as_posix()
            require(path.is_file() and guard['workspace_state'].get(relative)==sha(path.read_bytes()),
                    'refactor oracle changed after baseline: '+relative)
    return guard


def prepared_connection_hashes(binding,support):
    paths=support | {binding}
    require(all(p.is_file() for p in paths), 'prepared binding/support file missing')
    return {str(p):sha(p.read_bytes()) for p in sorted(paths)}


def require_test_preparation_finished(wpath,w):
    wpath=Path(wpath).resolve()
    path=wpath.parent/'.cat-flow'/'guards'/'test-preparation.json'
    if path.is_file():
        state=read_json(path)
        require(state.get('work_id')==w['id'] and state.get('verdict')=='passed',
                'test preparation guard is pending/blocked')
        binding,support=preparation_paths(wpath,w)
        require(state.get('prepared_connection_sha256')==prepared_connection_hashes(binding,support),
                'test preparation guard is stale: binding/support changed; repeat authorized preparation')


def preparation_paths(wpath,w):
    """Exact, non-normative support ownership; no test/production wildcard writes."""
    conf=w.get('compilation') or {}
    require(w.get('mode')=='implementation' and w['specification']['status']=='confirmed'
            and w['specification'].get('decision_ref') and not conf.get('allow_draft'),
            'test preparation requires confirmed non-draft Work')
    require(conf.get('binding'),'test preparation requires a Work-declared binding destination')
    roots={r['name']:resolve_dir(wpath,w,'@repo:'+r['name']) for r in w['repositories']}
    protected={wpath.resolve()}
    keys=('process','pi','tce','domain_rule','common_rule','domain_spec','model','vectors','queue',
          'tests_output','obligations','composition_binding',
          *read_json(CATALOG).get('implementation_profiles',{}))
    for key in keys:
        if conf.get(key):
            protected.add(compilation_location(wpath,w,conf,key))
    for plural,singular in (('pis','pi'),('tces','tce'),('common_rules','common_rule'),
                            ('domain_specs','domain_spec'),('composition_models','model')):
        for raw in conf.get(plural,[]):
            protected.add(compilation_location(wpath,w,{singular:raw},singular))
    def exact(root,raw):
        require(isinstance(raw,str) and raw and not any(c in raw for c in '*?[]\\\\:')
                and all(x not in ('','.','..','.git','.cat-flow') for x in raw.split('/')),
                'test support requires an exact relative file path: '+str(raw))
        path=root/Path(raw)
        require(path.resolve()==path and (not path.exists() or path.is_file()),
                'linked or non-file test support path: '+raw)
        require(path not in protected,'test support overlaps protected Work input/output: '+raw)
        return path
    support=set()
    for repo in w['repositories']:
        root=roots[repo['name']]
        for raw in repo.get('test_support_paths',[]):
            path=exact(root,raw)
            require(sum(path.is_relative_to(p) for p in roots.values())==1,
                    'ambiguous test support repository')
            require(any(fnmatch.fnmatchcase(raw,p) for p in scope_patterns(root,repo.get('allowed_paths',[]),[raw]))
                    and any(fnmatch.fnmatchcase(raw,p) for p in scope_patterns(root,repo.get('test_paths',[]),[raw]))
                    and not any(fnmatch.fnmatchcase(raw,p) for p in scope_patterns(root,repo.get('production_paths',[]),[raw])),
                    'test support not in declared test-only write scope: '+raw)
            support.add(path)
    raw=conf['binding']
    if raw.startswith('@repo:'):
        name,sep,rel=raw[6:].partition('/')
        require(sep and name in roots,'invalid binding repository')
        binding=exact(roots[name],rel)
    else:
        require(not raw.startswith('@') or raw.startswith('@work/'),
                'binding preparation requires Work or scoped repository destination')
        binding=exact(wpath.parent.resolve(),raw[6:] if raw.startswith('@work/') else raw)
    require(binding.suffix.lower()=='.json' and binding==compilation_location(wpath,w,conf,'binding'),
            'binding must be the exact declared JSON destination')
    if any(binding.is_relative_to(root) for root in roots.values()):
        require(binding in support,'repository binding must be explicitly scoped as test support')
    return binding,support


def preparation_inputs(wpath,w):
    for kind in ('process-closure','model-conformance'):
        gate=conformance_evidence_status(wpath,w,kind)
        require(gate['status']=='passed','test preparation prerequisite '+kind+': '+gate['status'])
    result=compile_work(wpath,w,'vectors',True)
    require(result['status']=='passed','test preparation requires canonical vectors: '+result.get('stderr',''))
    conf=w['compilation']
    if conf.get('queue'):
        path=compilation_location(wpath,w,conf,'queue')
        if path.is_file():
            require(not any(x['status']=='done' for x in read_json(path)['items']),
                    'test preparation cannot rebind accepted Queue history')


def validate_prepared_binding(wpath,w,binding,support):
    preparation_inputs(wpath,w)
    require(all(p.is_file() for p in support | {binding}), 'declared binding/support file missing')
    model=work_test_model(wpath,w)
    vectors=compiler.decimal_integer.loads(Path(compilation_path(wpath,w,w['compilation'],'vectors',True)).read_bytes())
    selected,renderer,_=compiler.resolve_test_renderer(binding,technologies=w['technologies'])
    if w['compilation'].get('tests_output'):
        direct_callable_source(wpath,w,selected,compilation_location(wpath,w,w['compilation'],'tests_output'))
    require(vectors.get('cases'),'test preparation requires selected vectors')
    for case in vectors['cases']:
        compiler.render_selected_tests(model,{**vectors,'cases':[case]},selected,renderer)
    # Renderability is not proof of a real driver connection or a passed Red/Green.


def guard_work(wpath,w,stage,phase,conditional=None,*,edit=None):
    wpath = wpath.parent.resolve() / wpath.name
    root = workspace_root(wpath)
    if wpath.is_relative_to(root/'Lifecycle/Works'):
        with cat_room.workspace_lock(root):
            require(work_file(wpath)[1] == w, 'Work changed before Guard transaction')
            return _guard(wpath,w,stage,phase,conditional,root,True,edit)
    require(phase != 'edit', 'mediated edits require Lifecycle/Works placement')
    return _guard(wpath,w,stage,phase,conditional,root,False,edit)


def _guard_inputs(root,wpath,w):
    refs = [v['uri'] for k in ('normative','evidence') for v in w.get(k,[])]
    refs += w['specification'].get('artifact_refs',[])
    for value in w.get('compilation',{}).values():
        refs.extend(value if isinstance(value,list) else [value])
    inputs = {guard_scope.exact(root,name) for name in w.get('workspace_inputs',[])}
    for ref in refs:
        if isinstance(ref,str) and ref.startswith(('@workspace/', 'Lifecycle/', 'Docs/', 'TestModels/')):
            inputs.add(guard_scope.exact(root,ref.removeprefix('@workspace/')))
    return inputs | {root/name for name in _declared_check_files(wpath,w,root)}


def _guard(wpath,w,stage,phase,conditional,root,managed,edit):
    review_context=None
    if phase=='start':
        review_context=_require_conditional_inconclusive(wpath,w,stage,conditional)
    r=execution_route(w,stage,conditional)
    require(r['status']=='ready', 'cannot guard blocked route')
    require(r.get('guard_required'), 'write guard is only required for writing Agent stages')
    guard_id=stage + (('--'+conditional) if conditional else '')
    guard_root=wpath.parent.resolve()/'.cat-flow'/'guards'
    path=guard_root/(guard_id+'.json')
    require(guard_root.resolve()==guard_root and not path.is_symlink(),
            'guard evidence path must not use symlinks or redirected directories')
    policy=r['agent_edit_policy']
    require(policy and policy.get('default')=='deny-custom-programs','Agent edit contract missing')
    session=Session(root,path,w['id']) if managed else None
    binding,support=(preparation_paths(wpath,w) if stage=='test-preparation' else (None,set()))
    extra=support | ({binding} if binding is not None else set())
    if phase=='start':
        if path.is_file():
            previous=read_json(path)
            require(previous.get('verdict')=='passed',
                    'existing same-stage guard is pending/blocked; cannot replace its baseline')
        pending=_pending_guard(wpath,w,except_stage=stage,except_conditional=conditional)
        require(pending is None, 'previous Agent write guard is not passed: '+str(pending))
        scope=_lifecycle_scope_ready(wpath,w)
        if binding is not None:
            preparation_inputs(wpath,w)
            if binding.is_file():
                # Only an existing recognized renderer binding can be replaced here.
                test_renderers.select(ROOT,read_json(binding),technologies=w['technologies'])
        refactor_baseline=_verified_refactor_baseline(wpath,w) if stage=='refactor' else []
        red_baseline=regression_baseline=None
        if stage=='implementation' and infer_flow(w)=='spec-implementation' and w.get('compilation'):
            if _completed_tdd_queue(wpath,w):
                regression_baseline=_verified_regression_failure(wpath,w)
            else:
                red_baseline=_verified_red_failure(wpath,w)
        git = git_snapshot(wpath,w)
        product = 'repo:production' in r['permissions']['write']
        for repo, row in zip(w['repositories'],git):
            if product or managed or binding:
                require(row['status']=='passed' and row.get('registered') is not False,
                        f'Git scope blocks write (verify registration and paths): {row}')
            if product:
                require(repo.get('production_paths'), 'declare production_paths for '+repo['name'])
        allowed_ws=guard_scope.destinations(root,w,r['permissions'])
        if stage=='intake':
            require(not any((root/name).exists() for name in allowed_ws),
                    'intake requires a new child destination')
        if managed:
            repos = [Path(row['path']) for row in git]
            for repo, entry in zip(repos,w['repositories']):
                cat_room.plain(Path(os.path.abspath(wpath.parent/entry['path'])))
                require(repo != root and repo.is_relative_to(root) and
                        not repo.is_relative_to(root/'Lifecycle') and
                        Path(cat_room.git(repo,'rev-parse','--show-toplevel')) == repo,
                        f'expected a separate workspace checkout: {repo}')
            require(len(set(repos)) == len(repos), 'duplicate worktree')
            writes = {root/name for name in allowed_ws} | extra | set(repos)
            session.reserve(writes,_guard_inputs(root,wpath,w),list(map(str,repos)))
        path.parent.mkdir(parents=True,exist_ok=True)
        payload={'schema':'cat-write-guard/v6','git':git,'workspace_allowed':allowed_ws,
                 'write_mode':'mediated' if managed else 'audit','work_id':w['id'],'stage':stage,
                 'conditional':conditional,
                 'manifest_sha256':sha(wpath.read_bytes()),'repo_state':_repo_state(wpath,w,extra_paths=extra),
                 'workspace_state':_workspace_state(wpath,w,extra_paths=extra),
                 'permissions':r['permissions'],'scope_order':scope,
                 'refactor_baseline':refactor_baseline,'verdict':'pending',
                 **({'review_context':review_context} if review_context is not None else {}),
                 **({'red_baseline':red_baseline} if red_baseline is not None else {}),
                 **({'regression_baseline':regression_baseline} if regression_baseline is not None else {})}
        if managed:
            session.save_guard(payload)
        else:
            atomic_write(path,json_bytes(payload))
        return {'status':'passed','guard':str(path),'stage':stage,'conditional':conditional,
                'write_mode':payload['write_mode'],'workspace_allowed':allowed_ws,'git':git,
                'scope_order':scope,
                **({'review_context':review_context} if review_context is not None else {}),
                **({'regression_baseline':regression_baseline} if regression_baseline is not None else {})}
    require(path.is_file(),'guard baseline missing')
    base=read_json(path);require(base.get('manifest_sha256')==sha(wpath.read_bytes()),'Work changed after guard start')
    require(base.get('schema')=='cat-write-guard/v6','stale Guard: retain evidence and revalidate in an isolated Work')
    require((base['work_id'],base['stage'],base['conditional'],base['permissions'],base['write_mode']) ==
            (w['id'],stage,conditional,r['permissions'],'mediated' if managed else 'audit'),
            'Guard identity or permissions changed')
    current=git_snapshot(wpath,w)
    for old,new in zip(base['git'],current):
        if managed or 'repo:production' in r['permissions']['write'] or binding:
            require((new['status']=='passed' or (phase=='finish' and new['status']=='blocked'))
                    and all(new.get(k)==old.get(k) for k in
                    ('path','name','branch','head','base_commit','handoff_sha256','registered')),
                    f'Git identity or scope changed: {new}')
    if phase == 'edit':
        return session.edit(edit,base,w,binding,support,policy)
    require(phase == 'finish','invalid Guard phase')
    after=_repo_state(wpath,w,extra_paths=extra,baseline=base['repo_state']);violations=[]
    if conditional is not None and (stage in CONFORMANCE_GATES or stage=='spec-closure'):
        try:
            require(base.get('review_context')==_require_conditional_inconclusive(wpath,w,stage,conditional),
                    'conformance review evidence changed')
        except (Blocked,OSError,ValueError,KeyError,TypeError) as exc:
            violations.append({'reason':'conformance review evidence changed: '+str(exc)})
    repo_write='repo:production' in r['permissions'].get('write',[])
    for repo,git_row in zip(w['repositories'],current):
        before=base['repo_state'].get(repo['name'],{});now=after.get(repo['name'],{})
        changed=sorted(k for k in set(before)|set(now) if before.get(k)!=now.get(k))
        checkout=resolve_dir(wpath,w,'@repo:'+repo['name'])
        if managed:
            bad=session.unexpected(checkout,before,now)
        elif binding is not None:
            bad=[p for p in changed if (checkout/p)!=binding and
                 ((checkout/p) not in support or p in before)]
        elif repo_write:
            bad=[p for p in changed if not guard_scope.production_allowed(checkout,repo,p,set(before)|set(now))]
        else:
            bad=changed
        if managed or repo_write or binding:
            bad=sorted(set(bad).union(git_row.get('disallowed_changes',[])))
        if bad: violations.append({'repository':repo['name'],'paths':bad})
    before_ws=base.get('workspace_state',{});now_ws=_workspace_state(wpath,w,extra_paths=extra)
    changed_ws=sorted(k for k in set(before_ws)|set(now_ws) if before_ws.get(k)!=now_ws.get(k))
    allowed_ws=base['workspace_allowed']
    if managed:
        bad_ws=session.unexpected(root,before_ws,now_ws)
    elif binding is not None:
        bad_ws=[p for p in changed_ws if workspace_root(wpath)/p!=binding]
    else:
        bad_ws=[p for p in changed_ws if p not in allowed_ws or (stage=='intake' and p in before_ws)]
    if bad_ws: violations.append({'workspace':str(workspace_root(wpath)),'paths':bad_ws})
    if binding is not None:
        base.pop('prepared_connection_sha256',None)
    if binding is not None and not violations:
        try:
            validate_prepared_binding(wpath,w,binding,support)
            base['prepared_connection_sha256']=prepared_connection_hashes(binding,support)
        except (Blocked,ValueError,OSError,KeyError,TypeError) as exc:
            violations.append({'reason':'test preparation incomplete: '+str(exc)})
    verdict='blocked' if violations else 'passed'
    # A re-check must not erase the previous finish decision or replace the
    # original baseline. Manual correction may change the current verdict,
    # but a claimed approval never exempts a changed path from the guard.
    previous_verdict=base.get('verdict')
    require(previous_verdict in ('pending','passed','blocked'), 'invalid guard verdict')
    if previous_verdict != 'pending':
        history=base.setdefault('finish_history',[])
        require(isinstance(history,list), 'invalid guard finish history')
        history.append({'verdict':previous_verdict,
                        'violations':base.get('violations',[]),
                        'finished_manifest_sha256':base.get('finished_manifest_sha256')})
    base['verdict']=verdict;base['violations']=violations;base['finished_manifest_sha256']=sha(wpath.read_bytes())
    if managed:
        session.save_guard(base)
    else:
        atomic_write(path,json_bytes(base))
    return {'status':verdict,'stage':stage,'conditional':conditional,'violations':violations,
            'workspace_allowed':allowed_ws,'guard':str(path),
            **({'next_stage':'regression' if base.get('regression_baseline') else 'green'}
               if verdict=='passed' and stage=='implementation' and conditional is None else {})}


def queue_state_work(wpath,w,evidence_path):
    conf=w.get('compilation') or {}
    require(conf.get('queue'),'queue-state requires Compilation Queue')
    qpath=Path(compilation_path(wpath,w,conf,'queue',True))
    allowed=wpath.parent/'.cat-flow'/'evidence'
    ref = str(evidence_path)
    receipt_path = cat_queue.resolve_evidence(
        ref if ref.startswith(cat_queue.WORK_EVIDENCE) else str(Path(ref).absolute()), allowed)
    if conf.get('binding'):
        # Refuse an incorrectly named report before mutating a formal Queue.
        target=current_tdd_target(wpath,w)
        receipt=read_json(receipt_path)
        queue_evidence.verify_target(receipt,target,allowed)
        _, expected=current_tdd_generated(wpath,w)
        queue_evidence.verify_generated(receipt,expected)
    result=cat_queue.done_from_green(
        qpath,receipt_path,
        expected_work_id=w['id'],allowed_evidence_root=allowed)
    result.update(queue=str(qpath),
                  next_stage='tests' if result['outcome']=='next-item' else ('regression' if conf.get('binding') else 'implementation-conformance'))
    return result


def handoff_work(wpath,w,stage,conditional=None):
    review_context=_require_conditional_inconclusive(wpath,w,stage,conditional)
    pending=_pending_guard(wpath,w,except_stage=stage,except_conditional=conditional)
    require(pending is None,'cannot hand off while prior Agent guard is pending/blocked: '+str(pending))
    r=execution_route(w,stage,conditional)
    st=status_work(wpath,w)
    guard=None
    if r.get('guard_required') and r.get('status')=='ready':
        guard=guard_work(wpath,w,stage,'start',conditional)
        review_context=guard.get('review_context',review_context)
    conf=w.get('compilation') or {}
    source=[]
    # Use the same plural-over-singular inventory as the compiler. A Work may
    # contain multiple PIs, TCEs and Rules, including no singular alias at all.
    # Preserve each declared reference even when its file cannot be resolved.
    def describe(key,ref):
        entry={**conf,key:ref}
        row={'kind':key,'ref':ref}
        try:
            p=compilation_location(wpath,w,entry,key)
            row['path']=str(p)
            row['sha256']=sha(p.read_bytes())
        except (Blocked,OSError):
            row['status']='missing-or-unresolved'
        source.append(row)
    if conf.get('process'):
        describe('process',conf['process'])
    for plural,singular in (('pis','pi'),('tces','tce'),('common_rules','common_rule'),('domain_specs','domain_spec')):
        refs=conf.get(plural) or ([conf[singular]] if conf.get(singular) else [])
        require(isinstance(refs,list) and all(isinstance(x,str) and x for x in refs),
                'compilation.'+plural+' must contain paths')
        for ref in refs:
            describe(singular,ref)
    for key in ('domain_rule','model','vectors','queue','binding','tests_output','obligations','composition_binding'):
        if conf.get(key):
            describe(key,conf[key])
    for ref in conf.get('composition_models',[]):
        describe('model',ref)
    # Only the declared profiles for adopted technologies may contribute
    # Inspector inputs. Do not require their existence during test preparation.
    adopted=set(w.get('technologies',[]))
    for field,row in read_json(CATALOG).get('implementation_profiles',{}).items():
        if conf.get(field) and adopted.intersection(row['technologies']):
            describe(field,conf[field])
    current=None
    if conf.get('queue'):
        try:
            q=read_json(Path(compilation_path(wpath,w,conf,'queue',True)))
            hit=[x for x in q.get('items',[]) if x.get('status')=='current']
            if len(hit)==1: current=hit[0]
        except (Blocked,OSError): pass
    stale=[{'check':k,**v} for k,v in st['checks'].items()
           if k in st['applicable_checks'] and v['status']=='stale']
    return {'schema':'cat-handoff/v1','work_id':w['id'],'flow':r['flow'],'stage':stage,
            'executor':r['executor'],'permissions':r['permissions'],'source_state':source,
            'agent_edit_policy':r['agent_edit_policy'],
            'current_queue_item':current,'specification':st['specification'],
            'unresolved_decision':w['specification']['status']!='confirmed',
            'evidence_refs':[x['uri'] for x in w['evidence']],
            'stale_inputs':stale,'next_permitted_action':r['executor'] if r['status']=='ready' else None,
            'skills':r['skills'],'unknown_technologies':r['unknown_technologies'],
            'missing_skills':r['missing_skills'],'missing_agents':r['missing_agents'],
            'git':guard['git'] if guard else st['git'],
            'work_path':str(wpath.resolve()),
            'repositories':[{**entry,'path':str(resolve_dir(wpath,w,'@repo:'+entry['name'])),
                             'test_paths':entry.get('test_paths',[]),
                             'test_support_paths':entry.get('test_support_paths',[])}
                            for entry in w['repositories']],
            'checks':[{'id':c['id'],'stage':c['stage'],'cwd':str(resolve_dir(wpath,w,c['cwd'])),
                       'argv':c['argv'],'runner':c['runner'],'test_ids':c.get('test_ids',[]),
                       'input_paths':c.get('input_paths',[]),'output_paths':c.get('output_paths',[]),
                       'timeout_seconds':c.get('timeout_seconds',120)} for c in w['checks']],
            'route_status':r['status'],'conditional_key':conditional,'guard':guard,
            **({'review_context':review_context} if review_context is not None else {})}
# Compatibility name for the shared JUnit XML evidence reader.
junit_report = junit_evidence.report


def suite_summary_snapshot(wpath, w, root, summary):
    """Only a single, untracked executor output can be omitted from Git inputs."""
    name = summary['path']
    require(isinstance(name, str) and name.startswith('.cat-flow/evidence/'),
            'expected a suite report under .cat-flow/evidence/')
    path = suite_manifest.checked_path(root, name)
    manifest = suite_manifest.checked_path(root, summary['manifest'])
    require(manifest.parent == root / '.cat-flow' and manifest.name.startswith('test-suite-manifest.')
            and sha(suite_manifest.encoded(read_json(manifest))) == summary['manifest_sha256']
            and git_cmd(root, 'rev-parse', 'HEAD') == summary['repo_revision'],
            'suite Manifest or HEAD changed')
    message = f'suite report conflicts with {name}, choose a different --report-path'
    require(not path.exists() or (path.is_file() and path.stat().st_nlink == 1), message)
    require(not git_cmd(root, '--literal-pathspecs', 'ls-files', '--', name)
            and not git_cmd(root, '--literal-pathspecs', 'ls-tree', 'HEAD', '--', name), message)
    require(any(fnmatch.fnmatchcase(name, pattern) for repo in w['repositories']
                if resolve_dir(wpath, w, '@repo:' + repo['name']) == root
                for pattern in scope_patterns(root, repo.get('allowed_paths', []), [name])), message)
    protected = {wpath, manifest}
    for check in w['checks']:
        runtime = wpath.parent / '.cat-flow'
        protected.update((runtime / 'evidence' / (check['id'] + '.json'),
                          runtime / 'reports' / (check['id'] + '.xml')))
        cwd = resolve_dir(wpath, w, check['cwd'])
        protected.update(cwd / value for kind in ('input_paths', 'output_paths')
                         for value in check.get(kind, []))
    require(all(not path.is_relative_to(item.resolve()) for item in protected), message)
    return sha(path.read_bytes()) if path.exists() else None


def prepare_suite_summary(wpath, w, root, key, summary):
    previous = suite_summary_snapshot(wpath, w, root, summary)
    if previous is not None:
        # An existing summary is replaceable only alongside its own named receipt.
        stored = read_json(root / summary['path'])
        check = next((c for c in w['checks'] if c['id'] == key and c['stage'] == 'suite-run'), None)
        message = 'unowned suite report at ' + summary['path'] + ', choose a different --report-path'
        require(check and isinstance(stored, dict) and isinstance(stored.get('test_execution'), dict), message)
        receipt = wpath.parent / '.cat-flow/evidence' / (key + '.json')
        require(receipt.is_file() and not receipt.is_symlink() and
                stored['test_execution'].get('work_evidence_sha256') == sha(receipt.read_bytes()), message)
        old = read_json(receipt)
        require(isinstance(old, dict) and isinstance(old.get('suite_summary', {}), dict)
                and old.get('schema') == 'cat-flow-evidence/v1' and old.get('stage') == 'suite-run'
                and old.get('work_id') == w['id'] and old.get('cwd') == str(root)
                and old.get('check_id') == stored['test_execution'].get('check_id') == key
                and old.get('suite_summary', {}).get('path', summary['path']) == summary['path'], message)
    return previous


def verified_suite_summary(wpath, w, check, cwd, receipt, evidence):
    summary = receipt.get('suite_summary')
    if summary is None:
        return None
    require(check['stage'] == 'suite-run' and check['runner'] == 'junit'
            and check['cwd'].startswith('@repo:') and isinstance(summary, dict)
            and isinstance(summary.get('vector_report_ids'), dict)
            and sorted(summary['vector_report_ids'].values()) == sorted(check['test_ids']),
            'invalid suite summary binding')
    suite_summary_snapshot(wpath, w, cwd, summary)
    path = cwd / summary['path']
    expected = {'status': 'test-suite-verified', 'manifest_sha256': summary['manifest_sha256'],
                'repo_revision': summary['repo_revision'], 'vector_report_ids': summary['vector_report_ids'],
                'test_execution': suite_manifest.execution_result(receipt, evidence)}
    require(read_json(path) == expected, 'suite summary differs from current named receipt')
    return path


def _git_context_fingerprint(cwd, evidence_root, ignored_patterns=(), suite_report=None):
    probe = subprocess.run(['git', '-C', str(cwd), 'rev-parse', '--show-toplevel'],
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=False)
    if probe.returncode != 0:
        return None
    root = Path(probe.stdout.decode(errors='replace').strip()).resolve()
    head = subprocess.run(['git', '-C', str(root), 'rev-parse', 'HEAD'], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=False)
    require(head.returncode == 0, 'cannot fingerprint Git HEAD')
    diff = subprocess.run(['git', '-C', str(root), 'diff', '--binary', 'HEAD'], stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, check=False)
    require(diff.returncode == 0, 'cannot fingerprint Git diff')
    def names(*args):
        result = subprocess.run(['git', '-C', str(root), 'ls-files', *args, '-z'],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        require(result.returncode == 0, 'cannot fingerprint Git file inventory')
        return {raw for raw in result.stdout.split(b'\0') if raw}

    # Git diff represents a symlink's target name, not the target's content.
    # A tracked submodule directory likewise cannot be proved by a diff hash.
    for raw in names('--cached'):
        rel = raw.decode(errors='surrogateescape')
        path = root / rel
        require(not path.is_symlink() and path.resolve() == path,
                f'context fingerprint refuses linked tracked path: {rel}')
        require(not path.exists() or path.is_file(),
                f'context fingerprint requires regular tracked file: {rel}')

    candidates = names('--others', '--exclude-standard')
    if ignored_patterns:
        for raw in names('--others', '--ignored', '--exclude-standard'):
            path = root / raw.decode(errors='surrogateescape')
            if path.is_relative_to(cwd) and any(
                    fnmatch.fnmatchcase(path.relative_to(cwd).as_posix(), pattern)
                    for pattern in ignored_patterns):
                candidates.add(raw)
    h = hashlib.sha256(); h.update(head.stdout); h.update(sha(diff.stdout).encode('ascii'))
    for raw in sorted(candidates):
        rel = raw.decode(errors='surrogateescape'); path = root / rel
        if path.is_relative_to(evidence_root) or path == suite_report:
            continue  # only this Work's executor-owned evidence
        require(not path.is_symlink() and path.resolve() == path,
                f'context fingerprint refuses linked path: {rel}')
        require(path.is_file(), f'context fingerprint requires regular file: {rel}')
        h.update(raw); h.update(b'\0'); h.update(sha(path.read_bytes()).encode('ascii'))
    return 'git:' + h.hexdigest()


def context_fingerprint(cwd, *, evidence_root=None, declared_paths=(), ignored_patterns=(), suite_report=None):
    cwd = Path(cwd).resolve()
    evidence_root = Path(evidence_root).absolute() if evidence_root is not None else cwd / '.cat-flow'
    require(not evidence_root.is_symlink(), 'context evidence root must not be a symlink')
    # Match cwd/Git root normalization, including Windows short-path aliases.
    evidence_root = evidence_root.resolve()
    git = _git_context_fingerprint(cwd, evidence_root, ignored_patterns, suite_report)
    h = hashlib.sha256()
    if git is not None:
        h.update(git.encode('ascii'))
        prefix = 'git:v3:'
    else:
        # Work-selected cwd is the conservative non-Git input boundary. No
        # language/build/cache directory name implies that a file is irrelevant.
        # If the bounded scan cannot finish, do not claim current evidence.
        count = total = 0
        def scan_error(exc):
            raise exc
        for directory, dirs, files in os.walk(cwd, onerror=scan_error, followlinks=False):
            base = Path(directory)
            for name in sorted(dirs):
                path = base / name
                if path == evidence_root or name == '.git':
                    dirs.remove(name)
                    continue
                require(not path.is_symlink() and path.resolve() == path,
                        f'context fingerprint refuses linked directory: {path.relative_to(cwd)}')
            dirs.sort()
            for name in sorted(files):
                path = base / name
                if path == evidence_root or name == '.git':
                    continue
                rel = path.relative_to(cwd)
                require(not path.is_symlink() and path.resolve() == path,
                        f'context fingerprint refuses linked file: {rel}')
                require(path.is_file(), f'context fingerprint requires regular file: {rel}')
                count += 1; total += path.stat().st_size
                require(count <= 20000 and total <= 256 * 1024 * 1024,
                        'non-Git command context too large to fingerprint; use a Git worktree or narrower cwd')
                h.update(rel.as_posix().encode('utf-8', errors='surrogateescape')); h.update(b'\0')
                h.update(sha(path.read_bytes()).encode('ascii'))
        prefix = 'tree:v2:'
    # Explicit Work dependencies are relevant even if ignored by Git or located
    # under the executor-owned directory. Missing dependencies cannot preserve
    # a fingerprint from a run where they were present.
    h.update(b'\0declared-paths\0')
    for name in sorted(set(declared_paths)):
        path = cwd / name
        require(under(path, cwd) and not path.is_symlink() and path.resolve() == path,
                f'check dependency outside cwd or linked path: {name}')
        h.update(name.encode('utf-8', errors='surrogateescape')); h.update(b'\0')
        h.update(sha(path.read_bytes()).encode('ascii') if path.is_file() else b'<missing>')
    return prefix + h.hexdigest()


def check_context_fingerprint(wpath, w, check, *, suite_report=None):
    # The declared production/test scope is relevant even when Git ignores
    # those files. Write-only allowance is not itself a Check dependency.
    patterns = ()
    if check['cwd'].startswith('@repo:'):
        repo = next(r for r in w['repositories'] if r['name'] == check['cwd'][6:])
        patterns = scope_patterns(resolve_dir(wpath,w,check['cwd']),
                                  repo.get('production_paths', []) + repo.get('test_paths', []))
    return context_fingerprint(resolve_dir(wpath, w, check['cwd']),
                               evidence_root=wpath.parent / '.cat-flow',
                               declared_paths=check.get('input_paths', []) + check.get('output_paths', []),
                               ignored_patterns=patterns, suite_report=suite_report)


def _queue_context(wpath,w):
    conf=w.get('compilation') or {}
    if not conf.get('queue'):
        return None
    path=Path(compilation_path(wpath,w,conf,'queue',True))
    queue=read_json(path)
    current=[x for x in queue.get('items',[]) if x.get('status')=='current']
    require(len(current)<=1,'Queue may contain at most one current item')
    return {'path':str(path),'sha256':sha(path.read_bytes()),
            'current_item_id':current[0]['id'] if current else None}


def work_test_model(wpath,w):
    conf=w['compilation']
    path=Path(compilation_path(wpath,w,conf,'model',True))
    if not compiler.is_markdown_model(path):
        return read_json(path)
    # Markdown TestModel is a canonical rendering, not an alternate parser.
    # Reconstruct it from exactly the same Source inventory as the Compiler.
    model=compiler.load(compilation_path(wpath,w,conf,'process',True),
                        compilation_pi_paths(wpath,w,conf,True),
                        compilation_tce_paths(wpath,w,conf,True),
                        compilation_path(wpath,w,conf,'domain_rule',True) if conf.get('domain_rule') else None,
                        False, common_rules=compilation_paths(wpath,w,conf,'common_rules','common_rule',True),
                        domain_specs=compilation_paths(wpath,w,conf,'domain_specs','domain_spec',True),
                        allow_partial=conf.get('allow_partial',True))
    require(path.read_bytes()==compiler.render_model_markdown(model).encode('utf-8'),
            'stale TestModel Markdown')
    return model


def current_tdd_target(wpath,w):
    conf=w['compilation']
    _, queue=cat_queue.load(compilation_path(wpath,w,conf,'queue',True))
    item=cat_queue.current(queue)
    require(item is not None, 'named TDD check requires current Queue item')
    model=work_test_model(wpath,w)
    targets=queue_evidence.report_ids(model,[item],compilation_path(wpath,w,conf,'binding',True),w.get('technologies',[]))
    return targets[item['id']]


def current_tdd_generated(wpath,w):
    conf=w['compilation']
    for key in ('vectors','tests_output'):
        require(conf.get(key), 'canonical TDD requires compilation.'+key)
    queue_path=Path(compilation_path(wpath,w,conf,'queue',True))
    model_path=Path(compilation_path(wpath,w,conf,'model',True))
    vectors_path=Path(compilation_path(wpath,w,conf,'vectors',True))
    model=work_test_model(wpath,w)
    vectors=compiler.decimal_integer.loads(vectors_path.read_bytes())
    _,queue=cat_queue.load(queue_path)
    item=compiler.validate_queue(queue,model,vectors,model_path.read_bytes(),vectors_path.read_bytes())
    require(item is not None,'canonical TDD requires current Queue item')
    identity=queue_evidence.generated_identity(model,vectors,item,
               compilation_path(wpath,w,conf,'binding',True),w.get('technologies',[]))
    test=Path(compilation_path(wpath,w,conf,'tests_output',True))
    require(sha(test.read_bytes())==identity['test_sha256'],
            'current generated test differs from canonical Queue vector')
    return test,identity


def regression_inputs(wpath,w):
    conf=w['compilation']
    return {key: {'path':str(path),'sha256':sha(path.read_bytes())}
            for key in ('model','vectors','queue','binding','tests_output')
            for path in (Path(compilation_path(wpath,w,conf,key,True)),)}


def regression_context(wpath,w):
    return {'inputs':regression_inputs(wpath,w),
            'runtime_sha256':conformance_runtime_fingerprint('implementation-conformance',w)}


def regression_report_ids(model,vectors,binding,renderer):
    identities=[x['id'] for x in vectors['cases']]
    targets=getattr(renderer,'selected_report_ids',None)
    require(callable(targets),'selected renderer does not expose full-selection report identities')
    targets=targets(model,binding,identities)
    require(len(targets)==len(identities) and all(isinstance(x,str) and x for x in targets)
            and len(set(targets))==len(targets),'invalid full-selection report identities')
    return targets


def canonical_regression(wpath,w,check,*,selection_verified=False):
    # Validate all-vector generation and the exact declared report targets.
    require(infer_flow(w)=='spec-implementation' and w['specification']['status']=='confirmed'
            and not w['compilation'].get('allow_draft'),'confirmed implementation regression required')
    for gate in ('process-closure','model-conformance'):
        require(conformance_evidence_status(wpath,w,gate)['status']=='passed',
                'regression requires fresh passed '+gate)
    context=regression_context(wpath,w)
    inputs=context['inputs']
    model=work_test_model(wpath,w)
    vectors=compiler.decimal_integer.loads(Path(inputs['vectors']['path']).read_bytes())
    if not selection_verified:
        require(vectors==compiler.selection_vectors(model),'regression vectors differ from canonical selection')
    _,queue=cat_queue.load(inputs['queue']['path'])
    compiler.validate_queue(queue,model,vectors,Path(inputs['model']['path']).read_bytes(),
                            Path(inputs['vectors']['path']).read_bytes())
    require(queue['items'] and all(x['status']=='done' for x in queue['items']),
            'regression requires all Queue items done')
    binding,renderer,_=compiler.resolve_test_renderer(inputs['binding']['path'],technologies=w['technologies'])
    targets=regression_report_ids(model,vectors,binding,renderer)
    require(check['runner']=='junit' and sorted(check.get('test_ids',[]))==sorted(targets),
            'regression Check must name every canonical selected vector exactly once')
    expected=compiler.render_selected_tests(model,vectors,binding,renderer).encode('utf-8')
    test=Path(inputs['tests_output']['path'])
    direct_callable_source(wpath,w,binding,test,check)
    require(inputs['tests_output']['sha256']==sha(expected),
            'regression generated test differs from canonical full selection')
    cwd=resolve_dir(wpath,w,check['cwd'])
    require(check['cwd'].startswith('@repo:') and under(test,cwd)
            and sum((cwd/raw).resolve()==test for raw in check.get('input_paths',[]))==1,
            'canonical regression test must be a declared input in the target repository')
    return context


def final_regression_evidence(wpath,w):
    checks=[c for c in w['checks'] if c['stage']=='regression']
    if not checks:
        return {'status':'not-run','reason':'declare a full-selection regression Check'}
    if len(checks)!=1:
        return {'status':'blocked','reason':'one full-selection regression Check is required'}
    check=checks[0]
    state=check_evidence_status(wpath,w,check)
    if state['status']!='passed':
        return {**state,'check_id':check['id'],'reason':state.get('reason','full-selection regression has not run')}
    try:
        require(_pending_guard(wpath,w) is None,'finish pending Agent guard before final acceptance')
        context=canonical_regression(wpath,w,check,selection_verified=True)
        path=wpath.parent/'.cat-flow'/'evidence'/(check['id']+'.json')
        receipt=read_json(path)
        require(receipt.get('regression_context')==context,'regression receipt does not identify canonical selection')
        return {'status':'passed','check_id':check['id'],
                'reason':'all canonical vectors passed on current implementation',
                'evidence':str(path)}
    except (Blocked,ValueError,KeyError,OSError,TypeError) as exc:
        return {'status':'blocked','check_id':check['id'],'reason':str(exc)}


def implementation_check_source_context(wpath,w):
    # Work identity and cwd freshness alone cannot bind normative inputs
    # stored outside the Check's cwd. Reuse the Model Gate input inventory,
    # without requiring another Gate execution or importing its verdict.
    if not w.get('compilation'):
        return None
    return {'context_sha256':conformance_context_sha(w,'model-conformance'),
            'input_sha256':conformance_input_hashes(wpath,w,'model-conformance')}


def _check_output_snapshot(cwd, name):
    """Detect unchanged prior evidence without deleting user output files."""
    dest=(cwd/name).resolve()
    require(under(dest,cwd),f'check output outside cwd: {name}')
    if not dest.exists():
        return None
    require(dest.is_file(),f'check output is not a file: {name}')
    st=dest.stat()
    return (str(dest),st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns,st.st_ctime_ns,
            sha(dest.read_bytes()))


def begin_named_attempt(runtime, receipt_path, report, work_id, check):
    """Retain one matching receipt/XML pair, never a second source of verdicts."""
    previous = runtime / 'previous'
    require(not previous.is_symlink(), 'linked previous evidence directory')
    saved = (previous / receipt_path.name, previous / report.name)
    if receipt_path.is_file() and report.is_file():
        old_bytes = receipt_path.read_bytes()
        old = compiler.decimal_integer.loads(old_bytes)
        xml = report.read_bytes()
        if (isinstance(old, dict) and old.get('schema') == 'cat-flow-evidence/v1'
                and old.get('work_id') == work_id
                and old.get('stage') == check['stage'] and old.get('check_id') == check['id']
                and old.get('runner') == 'junit' and old.get('verdict') == 'passed'
                and old.get('exit_code') == 0 and old.get('junit_sha256') == sha(xml)
                and old.get('observed_targets')):
            cases, named = junit_report(report, list(old['observed_targets']))
            require(named == old['observed_targets'] and all(v == 'passed' for v in cases.values()),
                    'prior named report disagrees with the receipt')
            atomic_write(saved[1], xml)
            atomic_write(saved[0], old_bytes)
    # Invalidate before removing the XML. Interruption, even with byte-identical
    # new XML, must not leave an active success from the previous invocation.
    atomic_write(receipt_path, json_bytes({'schema': 'cat-check-pending/v1', 'work_id': work_id,
                                           'check_id': check['id'], 'stage': check['stage']}))
    return saved


def command_work(wpath, w, key, execute=False, *, suite_summary=None):
    # Use the same Work identity as work_file(), including Windows path aliases.
    wpath = Path(wpath).resolve()
    require_test_preparation_finished(wpath,w)
    require(execute, 'commands do not run without the explicit --execute switch')
    check = next((c for c in w['checks'] if c['id'] == key), None)
    require(check is not None, f'check id not declared in Work: {key}')
    require(w['mode'] == 'implementation', 'shadow Work cannot execute declared commands; use validate/route/git/compile or an isolated external sandbox')
    if check['stage'] in ('red', 'green'):
        require(w['specification']['status'] == 'confirmed',
                'no TDD gate without declared confirmed specification')
    if check['stage'] in ('red','green') and (w.get('compilation') or {}).get('binding'):
        target=current_tdd_target(wpath,w)
        require(check['runner']=='junit' and check.get('test_ids')==[target],
                'declared TDD check target differs from canonical Queue vector')
    tdd_regression=check['stage']=='regression' and infer_flow(w)=='spec-implementation'
    if check['stage'] in ('refactor-baseline', 'regression') and not tdd_regression:
        require(infer_flow(w) == 'refactor',
                'independent refactor checks require the refactor flow')
    refactor_regression=(check['stage']=='regression' and infer_flow(w)=='refactor'
                         and w['specification']['status']=='confirmed')
    if refactor_regression:
        _verified_refactor_guard(wpath,w)
    regression=None
    if tdd_regression:
        require(route(w,'regression')['status']=='ready','regression stage is not ready')
        require(_pending_guard(wpath,w) is None,'finish pending Agent guard before regression')
        regression=canonical_regression(wpath,w,check)
        before_repo=_verification_execution_state(wpath,w,check,_implementation_repository_snapshot(wpath,w))
    cwd = resolve_dir(wpath, w, check['cwd'])
    require(cwd.is_dir(), f'command cwd unavailable: {cwd}')
    runtime = wpath.parent / '.cat-flow'
    evidence_path=runtime/'evidence'/(key+'.json')
    # A Check ID may be redeclared for the next current item, but its old
    # receipt and XML are still owned by the completed Queue history.
    conf=w.get('compilation') or {}
    if conf.get('queue'):
        qpath=compilation_location(wpath,w,conf,'queue')
        if qpath.is_file():
            _,queue=cat_queue.load(qpath)
            cat_queue.require_unused_evidence(queue,evidence_path,key,runtime/'evidence')
    reports = runtime / 'reports'
    require(not any(p.is_symlink() for p in (runtime, reports, evidence_path.parent, evidence_path)),
            'linked Check output')
    reports.mkdir(parents=True, exist_ok=True)
    report = reports / (key + '.xml')
    require(under(report, runtime) and not report.is_symlink(), 'invalid report path')
    argv = [a.replace('{report}', str(report)) for a in check['argv']]
    if check['runner'] == 'junit':
        require(any('{report}' in x for x in check['argv']), 'JUnit command must include {report}')
    # Hash the Work and explicitly declared inputs before execution.
    manifest_sha = sha(wpath.read_bytes())
    implementation_context=(implementation_check_source_context(wpath,w)
                            if check['stage']=='implementation-conformance' else None)
    implementation_before=None
    implementation_repo_sha=None
    if check['stage']=='implementation-conformance':
        implementation_before=_verification_execution_state(
            wpath,w,check,_implementation_repository_snapshot(wpath,w))
    output_before = ({name:_check_output_snapshot(cwd,name)
                      for name in check.get('output_paths',[])}
                     if check['stage']=='implementation-conformance' else {})
    inputs = {}
    for name in check.get('input_paths', []):
        source = (cwd / name).resolve()
        require(under(source, cwd) and source.is_file(), f'check input not found under cwd: {name}')
        inputs[name] = sha(source.read_bytes())
    queue_context = _queue_context(wpath,w) if check['stage'] in ('red','green') else None
    canonical = None
    if check['stage'] in ('red','green') and (w.get('compilation') or {}).get('binding'):
        test, canonical=current_tdd_generated(wpath,w)
        direct_callable_source(wpath,w,read_json(compilation_path(wpath,w,conf,'binding',True)),test,check)
        matches=[name for name in inputs if (cwd/name).resolve()==test]
        require(len(matches)==1 and inputs[matches[0]]==canonical['test_sha256'],
                'canonical generated test must be a declared Check input')
        queue_context['generated_test']={'input':matches[0],'binding_sha256':canonical['binding_sha256']}
    runner_identity=test_technology.identity(cwd,argv,w.get('technologies',[]))
    env=test_technology.execution_environment(os.environ,runner_identity)
    if check['stage'] in ('red','green','regression','suite-run'):
        # Same installed evaluator for every adopted renderer; never select a
        # product-supplied oracle or depend on the test repository's cwd.
        env['CAT_RESULT_MEMBERSHIP_PYTHON']=sys.executable
        env['CAT_RESULT_MEMBERSHIP_COMPILER']=str(ROOT/'scripts'/'cat_compile_v2.py')
    runner_observation=None
    started = dt.datetime.now(dt.timezone.utc).isoformat()
    outcome = 'inconclusive'
    reason = ''
    if suite_summary is not None:
        require(check['stage'] == 'suite-run' and check['runner'] == 'junit'
                and check['cwd'].startswith('@repo:')
                and sorted(suite_summary['vector_report_ids'].values()) == sorted(check['test_ids']),
                'summary requires its declared suite-run targets')
    saved = ()
    if check['runner'] == 'junit' and check['stage'] in ('green', 'regression'):
        saved = begin_named_attempt(runtime, evidence_path, report, w['id'], check)
    try:
        if check['runner']=='junit' and report.exists():
            report.unlink()  # remove stale report only after preflight succeeds
        p = subprocess.run(argv, cwd=cwd, text=True, errors='replace', capture_output=True,
                           timeout=check.get('timeout_seconds', 120), check=False, env=env)
        runner_observation=test_technology.observation(runner_identity,test_technology.identity(cwd,argv,w.get('technologies',[])),p.stdout,p.stderr,report)
        code = p.returncode
        stdout_hash, stderr_hash = sha(p.stdout.encode()), sha(p.stderr.encode())
        if check['runner'] == 'exit-zero':
            outcome = 'passed' if code == 0 else 'blocked'
            reason = 'exit=0 for configured command' if code == 0 else 'configured command failed'
            named = None
        else:
            require(report.is_file() and not report.is_symlink(), 'JUnit evidence missing from current invocation')
            report_digest = sha(report.read_bytes())
            all_cases, named = junit_report(report, check['test_ids'])
            others = [k for k, v in all_cases.items() if v in ('failed', 'error') and k not in named]
            any_skipped = [k for k, v in all_cases.items() if v == 'skipped']
            if check['stage'] == 'red':
                if code and all(v == 'failed' for v in named.values()) and not others and not any_skipped:
                    outcome = 'inconclusive'
                    reason = 'target Red failure observed; semantic cause review still required'
                else:
                    outcome = 'blocked'
                    reason = 'Red conditions unmet (no target failure / unrelated failures / skipped / exit mismatch)'
            elif code == 0 and all(v == 'passed' for v in named.values()) and not others and not any_skipped:
                outcome = 'passed'
                reason = 'declared JUnit target tests passed (only declared scope)'
            else:
                outcome = 'blocked'
                reason = 'Green/regression conditions unmet'
    except (Blocked, subprocess.TimeoutExpired, OSError, ET.ParseError) as exc:
        outcome = 'inconclusive'
        reason = str(exc)
        code = None
        stdout_hash = stderr_hash = None
        named = None
    # A receipt cannot claim success for an input or Work changed by the invocation.
    # Outputs are separate and may legitimately be created/updated.
    try:
        require(sha(wpath.read_bytes())==manifest_sha,'Work changed during Check execution')
        for name,digest in inputs.items():
            path=(cwd/name).resolve()
            require(under(path,cwd) and path.is_file() and sha(path.read_bytes())==digest,
                    'Check input changed during execution: '+name)
    except (Blocked,OSError) as exc:
        outcome='blocked';reason=str(exc)
    outputs = {}
    refreshed_outputs = []
    for name in check.get('output_paths', []):
        dest = (cwd / name).resolve()
        if under(dest, cwd) and dest.is_file():
            if check['stage']=='implementation-conformance':
                try:
                    snapshot=_check_output_snapshot(cwd,name)
                    require(snapshot is not None, f'declared output missing: {name}')
                    outputs[name]=snapshot[-1]
                    require(snapshot!=output_before[name],f'declared output not refreshed by current implementation Check: {name}')
                    refreshed_outputs.append(name)
                except (Blocked,OSError) as exc:
                    outcome='blocked';reason+=f'; {exc}'
            else:
                outputs[name] = sha(dest.read_bytes())
        else:
            outcome = 'blocked'
            reason += f'; declared output missing: {name}'
    if check['stage']=='implementation-conformance':
        try:
            after_repo=_implementation_repository_snapshot(wpath,w)
            implementation_repo_sha=sha(json_bytes(after_repo))
            require(implementation_before==_verification_execution_state(wpath,w,check,after_repo),
                    'repository changed during implementation Check')
            require(implementation_context==implementation_check_source_context(wpath,w),
                    'implementation Check Source or Model changed during execution')
        except (Blocked,OSError,ValueError,KeyError,TypeError) as exc:
            outcome='blocked';reason=str(exc)
    suite_report = None
    if suite_summary is not None:
        prepare_suite_summary(wpath, w, cwd, key, suite_summary)
        suite_report = cwd / suite_summary['path']
    context_sha = check_context_fingerprint(wpath, w, check, suite_report=suite_report)
    if canonical is not None:
        try:
            _, after=current_tdd_generated(wpath,w)
            live=_queue_context(wpath,w)
            require(after==canonical and all(queue_context[k]==live[k] for k in ('path','sha256','current_item_id')),
                    'canonical TDD inputs changed during execution')
        except (Blocked,ValueError,KeyError,OSError,TypeError) as exc:
            outcome='blocked';reason=str(exc)
    if refactor_regression:
        try:
            _verified_refactor_guard(wpath,w)
        except (Blocked,ValueError,KeyError,OSError,TypeError) as exc:
            outcome='blocked';reason=str(exc)
    regression_repo_sha=None
    if tdd_regression:
        try:
            after_repo=_implementation_repository_snapshot(wpath,w)
            require(before_repo==_verification_execution_state(wpath,w,check,after_repo),
                    'implementation repository changed during regression')
            require(regression==regression_context(wpath,w),'canonical regression inputs changed during execution')
            for gate in ('process-closure','model-conformance'):
                require(conformance_evidence_status(wpath,w,gate)['status']=='passed',
                        'predecessor Gate changed during regression: '+gate)
            regression_repo_sha=sha(json_bytes(after_repo))
        except (Blocked,ValueError,KeyError,OSError,TypeError) as exc:
            outcome='blocked';reason=str(exc)
    evidence = {'schema': 'cat-flow-evidence/v1', 'work_id': w['id'],
                'manifest_sha256': manifest_sha, 'check_id': key,
                'stage': check['stage'], 'runner': check['runner'],
                'cwd': str(cwd), 'argv': argv, 'timestamp_utc': started,
                'exit_code': code, 'stdout_sha256': stdout_hash,
                'stderr_sha256': stderr_hash,
                'input_sha256': inputs, 'output_sha256': outputs, 'context_sha256': context_sha,
                'junit_sha256': sha(report.read_bytes()) if check['runner'] == 'junit' and report.exists() else None,
                'observed_targets': named, 'verdict': outcome, 'reason': reason,
                'queue_context': queue_context, 'semantics_approved': False,
                'test_technology':runner_observation}
    if check['stage']=='implementation-conformance':
        evidence['implementation_source_context']=implementation_context
        evidence['implementation_repository_sha256']=implementation_repo_sha
        evidence['implementation_refreshed_outputs']=sorted(refreshed_outputs)
    if suite_summary is not None:
        evidence['suite_summary'] = suite_summary
    if tdd_regression:
        evidence.update(regression_context=regression,regression_repo_sha256=regression_repo_sha)
    if outcome == 'passed' and check['runner'] == 'junit':
        require(report_digest == evidence['junit_sha256'], 'JUnit report changed during execution')
    atomic_write(evidence_path, json_bytes(evidence))
    if outcome == 'passed':
        for path in saved:
            path.unlink(missing_ok=True)
    return {'evidence': str(evidence_path), **evidence}


def check_evidence_status(wpath,w,check):
    """Freshness of a single declared Check, shared by status and consumers."""
    wpath = Path(wpath).resolve()
    key=check['id']
    result={'stage':check['stage']}
    path=wpath.parent/'.cat-flow'/'evidence'/(key+'.json')
    if not path.is_file():
        return {**result,'status':'not-run'}
    stale_reason=None
    try:
        e=read_json(path)
        cwd=resolve_dir(wpath,w,check['cwd'])
        report=wpath.parent/'.cat-flow'/'reports'/(key+'.xml')
        argv=[a.replace('{report}',str(report)) for a in check['argv']]
        if (e.get('schema')!='cat-flow-evidence/v1' or e.get('work_id')!=w['id']
                or e.get('check_id')!=key or e.get('stage')!=check['stage']
                or e.get('runner')!=check['runner'] or e.get('cwd')!=str(cwd)
                or e.get('argv')!=argv):
            stale_reason='Check execution identity changed after run'
        elif e.get('manifest_sha256')!=sha(wpath.read_bytes()):
            stale_reason='manifest changed after run'
        elif e.get('context_sha256') != check_context_fingerprint(wpath, w, check,
                suite_report=verified_suite_summary(wpath, w, check, cwd, e, path)):
            stale_reason='command context changed after run'
        for path_kind in ('input','output'):
            if stale_reason:
                break
            inventory=e.get(path_kind+'_sha256')
            if not isinstance(inventory,dict) or set(inventory)!=set(check.get(path_kind+'_paths',[])):
                stale_reason=f'{path_kind} inventory changed after run'
                break
            for name,digest in inventory.items():
                source=(cwd/name).resolve()
                if not (under(source,cwd) and source.is_file() and sha(source.read_bytes())==digest):
                    stale_reason=f'{path_kind} changed after run: {name}'
                    break
        if not stale_reason and check['stage']=='implementation-conformance':
            if e.get('implementation_source_context')!=implementation_check_source_context(wpath,w):
                stale_reason='implementation Check Source or Model changed after run'
            elif e.get('implementation_repository_sha256')!=_implementation_repository_fingerprint(wpath,w):
                stale_reason='implementation Check repository identity changed after run'
            elif e.get('test_technology') and (not isinstance(e['test_technology'],dict) or
                    {k:v for k,v in e['test_technology'].items() if k!='browser'}!=
                    test_technology.identity(cwd,argv,w['technologies'])):
                stale_reason='implementation Check runner changed after run'
            elif e.get('verdict')=='passed' and check.get('output_paths') and e.get('implementation_refreshed_outputs')!=sorted(check['output_paths']):
                stale_reason='passing implementation Check lacks current output refresh evidence'
        if not stale_reason and check['runner']=='junit':
            digest=e.get('junit_sha256')
            if digest is None and e.get('verdict')=='passed':
                stale_reason='passing JUnit evidence lacks report identity'
            elif digest is not None and (not report.is_file() or sha(report.read_bytes())!=digest):
                stale_reason='JUnit evidence changed after run'
            elif e.get('verdict')=='passed':
                all_cases,named=junit_report(report,check['test_ids'])
                if (e.get('exit_code')!=0 or named!=e.get('observed_targets')
                        or any(value!='passed' for value in all_cases.values())):
                    stale_reason='JUnit passing receipt does not match named report'
        if not stale_reason and e.get('verdict')=='passed' and e.get('exit_code')!=0:
            stale_reason='passing receipt has nonzero exit'
        if not stale_reason and check['stage']=='regression' and infer_flow(w)=='spec-implementation':
            if (e.get('regression_context')!=regression_context(wpath,w)
                    or e.get('regression_repo_sha256')!=_implementation_repository_fingerprint(wpath,w)):
                stale_reason='canonical regression input or implementation repository changed after run'
    except (OSError,Blocked,ValueError,KeyError,TypeError,ET.ParseError) as exc:
        stale_reason=f'input check failed: {exc}'
    if stale_reason:
        return {**result,'status':'stale','reason':stale_reason}
    return {**result,'status':e['verdict'],'reason':e['reason']}


def evaluate_domain_plan(wpath,w,item,check,receipt,report):
    """Evaluate only the Source-approved verifier, subjects and exhaustive named targets."""
    plan=item['verification_plan']
    repo=next((r for r in w['repositories'] if r['name']==plan['repository']),None)
    require(repo and check['cwd']=='@repo:'+repo['name'],'domain subject repository differs')
    cwd=resolve_dir(wpath,w,check['cwd'])
    subjects=set(plan['subjects'])
    verifier=plan['verifier']
    kind,test=test_technology.command_kind(check['argv'])
    require(kind and test in verifier and not test.startswith('-') and not check.get('output_paths')
            and set(check['input_paths'])==subjects.union(verifier)
            and set(check['test_ids'])==set(plan['targets']),'domain verification scope differs')
    def inventory(key):
        return set().union(*scope_file_sets(cwd,repo.get(key,[])).values())
    production=inventory('production_paths')
    tests=inventory('test_paths')
    for name in subjects.union(verifier):
        path=cwd/name
        require(path.resolve()==path and path.is_relative_to(cwd) and path.is_file()
                and path.relative_to(cwd).as_posix()==name,'noncanonical domain input')
        if name in subjects:
            require(path in production,'domain subject outside production scope')
        else:
            require(path in tests and path not in production and sha(path.read_bytes())==verifier[name],
                    'unapproved domain verifier or dependency')
    data=read_json(receipt)
    cases,named=junit_report(report,plan['targets'])
    require(cases==named==data.get('observed_targets'),'domain report does not cover exactly the approved targets')
    xml=ET.parse(report)
    if kind=='vitest':
        require(all(node.get('classname')==test for node in xml.findall('.//testcase')),
                'domain target belongs to another test module')
    observed=data.get('test_technology') or {}
    require(observed.get('kind')==kind and observed.get('test')==test,'domain runner not established')
    if check in test_technology.independent_checks(w):
        events=observed.get('browser') or {}
        require('playwright' in observed and events.get('launched') and events['launched']==events.get('clean_exit'),
                'browser execution not established')
    if data['verdict']=='passed':
        require(data['exit_code']==0 and set(named.values())=={'passed'},'domain execution did not pass')
        outcome='passed'
    else:
        # A broken runner or an arbitrary exception is not a Rule counterexample.
        failures=xml.findall('.//testcase/failure')
        require(data['verdict']=='blocked' and data['exit_code']==1 and failures and
                set(named.values())<={'failed','passed'} and 'failed' in named.values() and
                all(f.get('type')=='AssertionError' for f in failures),'unproved domain contradiction')
        outcome='failed'
    item.pop('reason',None)
    item.update(status=outcome,evidence='cat:check-all/v1:'+sha(receipt.read_bytes()),
                limitation='only the approved verifier and complete named subject scope')


def attach_domain_check_results(wpath,w,document,checks,model_gate):
    """Evidence-only links stay separate from explicit complete verification contracts."""
    selected={c['id']:c for c in w.get('checks',[]) if c['stage']=='implementation-conformance'}
    for item in document.get('items',[]):
        key=item.get('verification_check_id')
        if item.get('method')!='domain-conformance' or not key:
            continue
        artifact=item['source_ref'].split('#',1)[0]
        result={'check_id':key,'source_ref':item['source_ref'],
                'source_sha256':document['source_sha256'][artifact],
                'status':'not-run'}
        item['domain_check']=result
        if model_gate.get('status')!='passed':
            result['reason']='fresh independent Model conformance required to attribute a Check to this Rule'
            continue
        if key not in selected:
            result['reason']='Source-selected implementation-conformance Check is not declared'
            continue
        check=selected[key]
        result.update(checks[key],runner=check['runner'],test_ids=check.get('test_ids',[]))
        if result['status'] in ('not-run','stale'):
            if 'verification_plan' in item and result['status']=='not-run':
                item.update(status='not-run',reason='approved domain Check has not run')
            continue
        # The containing Gate independently binds these same files and
        # validates the Check's Source/Model/Work/repository dependencies.
        receipt=wpath.parent/'.cat-flow'/'evidence'/(key+'.json')
        require(not receipt.is_symlink() and receipt.resolve().is_relative_to((wpath.parent/'.cat-flow').resolve()),
                'implementation Check evidence must be regular and in the script-owned root')
        raw=receipt.read_bytes()
        result['receipt']={'path':str(receipt.resolve()),'sha256':sha(raw)}
        # An exit-zero Check (or a failed invocation with no JUnit report)
        # must not inherit a previously written XML merely by filename.
        digest=read_json(receipt).get('junit_sha256')
        if check['runner']=='junit' and digest:
            report=wpath.parent/'.cat-flow'/'reports'/(key+'.xml')
            require(not report.is_symlink() and report.resolve().is_relative_to((wpath.parent/'.cat-flow').resolve())
                    and report.is_file() and sha(report.read_bytes())==digest,
                    'implementation Check report changed during attribution')
            result['report']={'path':str(report.resolve()),'sha256':digest}
            if 'verification_plan' in item:
                try:
                    evaluate_domain_plan(wpath,w,item,check,receipt,report)
                except (Blocked,OSError,ValueError,KeyError,TypeError,ET.ParseError) as exc:
                    item['reason']='domain verification incomplete: '+str(exc)


def implementation_check_results(wpath,w):
    return {c['id']:check_evidence_status(wpath,w,c) for c in w.get('checks',[])
            if c['stage']=='implementation-conformance'}


def status_work(wpath, w):
    evidence={c['id']:check_evidence_status(wpath,w,c) for c in w['checks']}
    spec = w['specification']
    declared_gates = {g['id']: {'status': g['status'], 'evidence': g.get('evidence', '')} for g in w.get('gates', [])}
    gate_map = dict(declared_gates)
    review_claims = {}
    for gid in ALL_GATES:
        gate_map.setdefault(gid, {'status': 'not-run', 'evidence': ''})
    for gid in CONFORMANCE_GATES:
        machine = conformance_evidence_status(wpath, w, gid)
        declared = declared_gates.get(gid, {'status': 'not-run', 'evidence': ''})
        # Work.gates is a claim, not authority to revise the script-owned
        # Conformance verdict. In particular, a review:* string is neither
        # resolved evidence nor a source-bound normative decision.
        gate_map[gid] = machine
        if declared['status'] == 'passed' and declared.get('evidence'):
            review_claims[gid] = {
                'status': 'unverified-claim',
                'reference': declared['evidence'],
                'declared_status': declared['status'],
                'machine_status': machine['status'],
                'reason': 'Work-declared evidence is not a verified machine Gate result',
            }
    spec_gate = 'reported-confirmed/unverified' if spec['status'] == 'confirmed' else spec['status']
    flow = infer_flow(w)
    kind = w.get('work_kind')
    stages = read_json(CATALOG)['flows'][flow]['stages']
    # Only the semantic prerequisites of this independent flow are required.
    # Other Gate receipts remain visible, but are not its completion conditions.
    required_machine = (list(CONFORMANCE_GATES) if flow == 'spec-implementation'
                        else ['process-closure','model-conformance'] if flow == 'spec-test-sync'
                        else ['process-closure'] if flow == 'code-to-spec' or
                        (flow == 'issue-work' and kind == 'specification') else [])
    # Preserve the established implementation integration contract. Other
    # flows use their own endpoint and scoped acceptance; a default table
    # of not-run external gates is not a demand for deployment or Red.
    required_external = list(EXTERNAL_GATES) if flow == 'spec-implementation' else []
    required_gates = required_machine + required_external
    requires_spec = bool(required_machine) or flow == 'refactor'
    selected = [c for c in w['checks'] if c['stage'] in stages or c['stage']=='review']
    conf=w.get('compilation') or {}
    history_complete=False
    if flow=='spec-implementation' and conf.get('queue') and conf.get('binding'):
        try:
            history_complete=_completed_tdd_queue(wpath,w)
        except (Blocked,ValueError,KeyError,OSError,TypeError):
            pass
        if history_complete:
            selected=[c for c in selected if c['stage'] not in ('red','green')]
    pending = _pending_guard(wpath,w)
    next_actions = []
    if requires_spec and spec['status'] != 'confirmed':
        next_actions.append('Obtain the applicable normative decision before using specification as oracle')
    for gid in required_machine:
        if gate_map[gid]['status'] != 'passed':
            next_actions.append(f"{gid}: {gate_map[gid]['status']}; current deterministic evidence required")
    for gid in required_external:
        if gate_map[gid]['status'] not in ('passed', 'not-applicable'):
            next_actions.append(f"{gid}: {gate_map[gid]['status']}; external evidence or explicit rationale required")
    if pending is not None:
        next_actions.append('Finish or resolve the pending/blocked Agent guard: '+str(pending))

    # A refactor baseline is a *pre-change* prerequisite consumed by the
    # guard. Its expected staleness after a legitimate edit must not demand
    # a new pre-change run on the changed source.
    refactor_guard = False
    if flow == 'refactor':
        try:
            _verified_refactor_guard(wpath,w)
            refactor_guard=True
        except (OSError,Blocked,ValueError,KeyError,TypeError) as exc:
            refactor_reason=str(exc)
        if refactor_guard:
            selected=[c for c in selected if c['stage']!='refactor-baseline']
        else:
            next_actions.append('refactor: current passed baseline, finished write guard and unchanged oracle required; '+refactor_reason)

    def check_ok(c):
        st=evidence[c['id']]['status']
        return st=='passed' or (flow=='spec-implementation' and c['stage']=='red'
                                and st=='inconclusive' and gate_map['red-review']['status']=='passed')
    for c in selected:
        if not check_ok(c):
            next_actions.append(f"{c['stage']}/{c['id']}: {evidence[c['id']]['status']}; {evidence[c['id']].get('reason', 'execute or review')}")
    missing_check = ('suite-run' if flow=='spec-test-sync' and not any(c['stage']=='suite-run' for c in selected)
                     else 'regression' if (flow=='refactor' or history_complete) and not any(c['stage']=='regression' for c in selected)
                     else None)
    if missing_check:
        next_actions.append('Declare the required '+missing_check+' Check')
    if flow=='spec-implementation' and not selected:
        next_actions.append('Define executable checks for the scoped implementation Work')
    git = git_snapshot(wpath, w)
    git_ok = all(x['status'] == 'passed' and x.get('registered') is not False for x in git)
    for item in git:
        if item.get('registered') is False:
            next_actions.append('Verify Room registration before writing: '+item['name'])
        if item['status']!='passed':
            next_actions.append('Git scope '+item['name']+': '+item['status']+'; '+str(item.get('reason') or item.get('disallowed_changes',[])))
    gates_ok = (all(gate_map[g]['status']=='passed' for g in required_machine) and
                all(gate_map[g]['status'] in ('passed','not-applicable') for g in required_external))
    scoped_ready = (w['mode']=='implementation' and (not requires_spec or spec['status']=='confirmed')
                    and gates_ok and all(check_ok(c) for c in selected) and git_ok
                    and pending is None and missing_check is None
                    and (flow!='refactor' or refactor_guard)
                    and (flow!='spec-implementation' or bool(selected)))
    # status is not the suite-result verifier or a normative/lifecycle
    # authority. In particular a passing named Check does not establish the
    # generated suite's ownership, Manifest, current bytes or selected IDs.
    if flow=='spec-test-sync':
        endpoint='suite-result'
        next_actions.append('Verify synchronization and execution separately with cat_spec_test_sync.py report')
    elif flow=='refactor':
        endpoint='regression'
    elif flow=='spec-implementation':
        endpoint='integration'
    elif flow=='issue-work' and kind in ('implementation','test-maintenance'):
        endpoint=read_json(CATALOG)['flows'][flow]['handoff_by_work_kind'][kind]
        next_actions.append('Complete intake/specification and explicitly hand off to '+endpoint)
    elif flow=='code-to-spec' or kind=='specification':
        endpoint='normative-decision'
        next_actions.append('Verify normative decision and specification acceptance; no production execution required')
    else:
        endpoint='scoped-acceptance'
        next_actions.append('Verify the Work-specific acceptance criteria; no TDD or deployment required')

    overall = ('reported-complete/unverified-external-evidence'
               if scoped_ready and flow=='spec-implementation' else
               'endpoint-required' if scoped_ready else 'not-complete')
    return {'work_id': w['id'], 'entry': w['entry'], 'mode': w['mode'],
            'flow':flow,'endpoint':endpoint,'applicable_gates':required_gates,
            'applicable_checks':[c['id'] for c in selected],
            'specification': spec_gate, 'checks': evidence, 'gates': gate_map,
            'review_claims': review_claims,
            'git': git, 'git_scope_ok':git_ok, 'pending_guard':pending, 'next_actions': next_actions,
            'external_evidence_verification': 'required',
            'independent_unverified_gates': [g for g in required_machine if gate_map[g]['status']!='passed']+
                [g for g in required_external if gate_map[g]['status'] not in ('passed','not-applicable')],
            'overall': overall}


def _emit_json(value, stream):
    # Redirected Windows streams can use a legacy code page. Escape JSON
    # strings there without changing the UTF-8 bytes used for evidence.
    escape = getattr(stream, 'encoding', None) not in (None, 'utf-8', 'utf8')
    print(decimal_integer.dumps(value, ensure_ascii=escape, sort_keys=True, indent=2), file=stream)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='cmd', required=True)
    init = sub.add_parser('init', help='create an unapproved Work scaffold')
    init.add_argument('--id', required=True)
    init.add_argument('-o', '--output', required=True)
    for key in ('validate', 'route', 'git', 'compile', 'obligations', 'conformance', 'guard', 'queue-state', 'run', 'status', 'handoff'):
        p = sub.add_parser(key)
        p.add_argument('--work', required=True)
        if key == 'route':
            p.add_argument('--stage', choices=STAGES, required=True)
        if key == 'compile':
            p.add_argument('--kind', choices=('model', 'vectors', 'queue', 'tests','regression'), required=True)
            p.add_argument('--check', action='store_true')
        if key == 'obligations':
            p.add_argument('--check', action='store_true')
        if key == 'conformance':
            p.add_argument('--kind', choices=CONFORMANCE_GATES, required=True)
        if key == 'guard':
            p.add_argument('--stage', choices=STAGES, required=True)
            p.add_argument('--phase', choices=('start','edit','finish'), required=True)
            p.add_argument('--conditional')
        if key == 'queue-state':
            p.add_argument('--evidence', required=True)
        if key == 'handoff':
            p.add_argument('--stage', choices=STAGES, required=True)
            p.add_argument('--conditional')
        if key == 'run':
            p.add_argument('--id', required=True)
            p.add_argument('--execute', action='store_true', help='explicitly execute the declared command')
    args = parser.parse_args(argv)
    try:
        if args.cmd == 'init':
            require(ID.fullmatch(args.id), 'invalid Work id')
            p = Path(args.output).resolve()
            require(not p.exists(), 'will not overwrite existing Work')
            p.parent.mkdir(parents=True, exist_ok=True)
            if p.suffix.lower() == '.json':
                p.write_bytes(json_bytes({'schema': 'cat-work/v1', 'id': args.id,
                    'entry': 'issue', 'mode': 'shadow', 'issue_ref': 'TO_BE_IDENTIFIED',
                    'project_entry_ref': 'TO_BE_IDENTIFIED',
                    'normative': [{'uri': 'TO_BE_IDENTIFIED'}],
                    'evidence': [{'uri': 'TO_BE_IDENTIFIED'}],
                    'specification': {'status': 'unknown', 'decision_ref': None, 'artifact_refs': []},
                    'scope': {'process_ids': [], 'changed_ids': [], 'preserved_ids': []},
                    'technologies': [], 'repositories': [], 'checks': []}))
            else:
                p.write_text(render_work_markdown(args.id), encoding='utf-8', newline='\n')
            result = {'created': str(p), 'status': 'incomplete-template',
                      'warning': 'placeholder references are NOT verified sources'}
        else:
            p, w = work_file(args.work)
            if args.cmd == 'validate':
                placeholders = []
                for name in ('issue_ref', 'project_entry_ref'):
                    if 'TO_BE_IDENTIFIED' in w[name]:
                        placeholders.append(name)
                placeholders += [f'{n}[{i}]' for n in ('normative', 'evidence') for i, s in enumerate(w[n])
                                 if 'TO_BE_IDENTIFIED' in s['uri']]
                result = {'status': 'blocked' if placeholders else 'passed',
                          'contract_valid': True, 'unresolved_source_placeholders': placeholders,
                          'semantic_approval_verified': False}
            elif args.cmd == 'route':
                result = route(w, args.stage)
            elif args.cmd == 'git':
                result = {'repos': git_snapshot(p, w)}
            elif args.cmd == 'compile':
                result = compile_work(p, w, args.kind, args.check)
            elif args.cmd == 'obligations':
                result = obligations_work(p, w, args.check)
            elif args.cmd == 'conformance':
                before = conformance_evidence_identity(p, w, args.kind)
                result = record_conformance_evidence(p, w, args.kind,
                    conformance_work(p, w, args.kind), expected_identity=before)
            elif args.cmd == 'guard':
                result = guard_work(p, w, args.stage, args.phase, args.conditional,
                                    edit=sys.stdin.buffer.read() if args.phase=='edit' else None)
            elif args.cmd == 'queue-state':
                result = queue_state_work(p, w, args.evidence)
            elif args.cmd == 'run':
                result = command_work(p, w, args.id, args.execute)
            elif args.cmd == 'handoff':
                result = handoff_work(p, w, args.stage, args.conditional)
            else:
                result = status_work(p, w)
        _emit_json(result, sys.stdout)
        if args.cmd == 'validate' and result['status'] != 'passed':
            return 2
        if args.cmd == 'handoff' and result['route_status'] != 'ready':
            return 2
        if args.cmd in ('route', 'compile', 'obligations', 'conformance', 'guard', 'run') and result['status' if args.cmd != 'run' else 'verdict'] not in ('passed', 'ready', 'inconclusive'):
            return 2
        return 0
    except (Blocked, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        _emit_json({'status': 'blocked', 'error': str(exc)}, sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
