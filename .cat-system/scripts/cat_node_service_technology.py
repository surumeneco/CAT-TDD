#!/usr/bin/env python3
"""Optional, bounded runtime evidence for individually adopted technologies.

Reuse the named execution receipt and the existing live PostgreSQL / Nest HTTP
probes. These probe capabilities are not product implementation requirements.
"""
from __future__ import annotations
import json
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlsplit, unquote

from catlib.common import Blocked, require, read_json, sha, scope_file_sets
import cat_test_technology as test_technology

SCHEMA='cat-node-service-technology/v1'
TECHNOLOGIES=('Node','NestJS','PostgreSQL')


def file(repo, rel):
    require(isinstance(rel,str) and rel,'runtime constraint path required')
    repo=Path(repo).resolve()
    p=(repo/rel).resolve()
    require(p.is_relative_to(repo) and p.is_file(),'runtime constraint file missing or outside repository: '+rel)
    return p


def node_engine(version, requirement):
    # Bounded project-engine contract, not a generic semver parser.
    match=re.fullmatch(r'>=(\d+)(?:\.(\d+)(?:\.(\d+))?)?', requirement or '')
    actual=re.fullmatch(r'v(\d+)\.(\d+)\.(\d+)',version or '')
    require(match and actual,'unsupported Node engine constraint')
    return tuple(map(int,actual.groups()))>=tuple(int(x or 0) for x in match.groups())


def disposable_env(database, *, require_http=True):
    require(os.environ.get('HTTP_ACCEPTANCE_DISPOSABLE_DB')=='1' and os.environ.get('NODE_ENV')=='test',
            'live service probe requires explicitly disposable test environment')
    if database is not None or 'DATABASE_URL' in os.environ:
        url=urlsplit(os.environ.get('DATABASE_URL',''))
        require(database is not None and url.scheme in ('postgres','postgresql')
                and url.hostname in ('127.0.0.1','localhost','::1')
                and unquote(url.path.lstrip('/'))==database and not url.query and not url.fragment,
                'live service probe requires the explicitly bound loopback test database')
    for key in ('HTTP_API_URL','HTTP_BASE_URL'):
        if not require_http and key not in os.environ:
            continue
        address=urlsplit(os.environ.get(key,''))
        require(address.scheme=='http' and address.hostname=='127.0.0.1' and address.port is not None
                and address.path in ('','/') and not address.username and not address.password,
                'service test endpoints must be disposable loopback HTTP')


# Probe is authored by the verifier, not supplied by a project binding or an
# arbitrary test receipt. Only a real installed Nest module / pg driver are
# used. No credentials or response body values are emitted into the receipt.
PROBE=r'''
const {createRequire}=require('node:module');
const path=require('node:path');
const spec=JSON.parse(process.argv[1]);
const req=createRequire(path.resolve(spec.package));
(async()=>{
  const out={node:process.version};
  if(spec.postgres){
    const {Client}=req('pg');
    const client=new Client({connectionString:process.env.DATABASE_URL});
    await client.connect();
    try{
      await client.query('BEGIN READ ONLY');
      const r=await client.query("SELECT current_database() AS name, current_setting('server_version_num')::int AS version");
      out.postgres={name:r.rows[0].name,version:r.rows[0].version};
      await client.query('COMMIT');
    }finally{await client.end()}
  }
  if(spec.nest){
    req('reflect-metadata');
    const {NestFactory}=req('@nestjs/core');
    const module=req(path.resolve(spec.nest.module))[spec.nest.export];
    if(typeof module!=='function')throw Error('Nest module export missing');
    const app=await NestFactory.create(module,{logger:false,abortOnError:false});
    try{
      await app.listen(0,'127.0.0.1');
      const address=app.getHttpServer().address();
      if(address.address!=='127.0.0.1'||!Number.isInteger(address.port)||address.port<=0)throw Error('Nest loopback listen not observed');
      out.nest={module:spec.nest.export,loopback:true};
      out.nest_packages={};
      for(const name of ['@nestjs/core','@nestjs/common']) {
        const metaPath=req.resolve(name+'/package.json');
        const meta=req(metaPath);
        out.nest_packages[name]={path:metaPath,name:meta.name,version:meta.version};
      }
    }finally{await app.close()}
  }
  process.stdout.write(JSON.stringify(out));
})().catch(e=>{console.error(e.name);process.exitCode=1});
'''


def _result(technology, reason, **evidence):
    return {'technology':technology,'status':'passed' if evidence else 'inconclusive',
            'reason':reason,'covered_obligation_ids':['implementation-constraint.'+technology.lower()] if evidence else [],
            **evidence}


def _bound_check(wpath, work, repo, binding_path, binding):
    declared=next((r for r in work['repositories'] if r['name']==binding['repository']),None)
    require(declared is not None,'service technology repository mismatch')
    # One existing profile cannot claim production in other repositories.
    # Work need not be rearranged to fit this limited observer.
    require(not any(r.get('production_paths') for r in work['repositories'] if r is not declared),
            'limited profile does not cover other production repositories')
    check=next((x for x in work['checks'] if x['id']==binding['check']),None)
    require(check and check['stage']=='implementation-conformance','runtime check missing')
    kind,test=test_technology.command_kind(check['argv'])
    require(kind in ('node-test','vitest') and test in declared.get('test_paths',[]),
            'runtime check must execute scoped supported test')
    paths={(repo/p).resolve() for p in check.get('input_paths',[])}
    required={binding_path.resolve()}
    for raw, files in scope_file_sets(repo, declared.get('production_paths',[])).items():
        require(files, 'scoped production file missing: '+raw)
        required.update(p.resolve() for p in files)
    require(required<=paths,'runtime check does not bind all scoped production inputs')
    receipt=wpath.parent/'.cat-flow'/'evidence'/(check['id']+'.json')
    observed=test_technology.checked_receipt(wpath,work,repo,check,receipt)
    return paths,observed


def _pinned(repo, paths, raw):
    path=file(repo,raw)
    require(path in paths,'runtime check does not bind relevant configuration/module input: '+raw)
    return path


def _probe(repo, spec):
    run=subprocess.run(['node','-e',PROBE,json.dumps(spec,ensure_ascii=True)],cwd=repo,
                       capture_output=True,text=True,timeout=60,check=False)
    require(run.returncode==0,'live service probe failed')
    return json.loads(run.stdout)


def _database(binding):
    pg=binding.get('postgres')
    require(isinstance(pg,dict) and set(pg)<= {'database','migrations','table','column'},
            'invalid or missing PostgreSQL probe binding')
    database=pg.get('database')
    require(isinstance(database,str) and re.fullmatch(r'[A-Za-z0-9_]+',database),'invalid test database name')
    return database


def _nest_package_versions(repo, paths, manifest_path, observed, names=('@nestjs/core','@nestjs/common')):
    # Reuse known explicit version evidence, but never require npm or a
    # particular installation layout merely because NestJS was selected.
    manifest=read_json(manifest_path)
    declared={**manifest.get('devDependencies',{}),**manifest.get('dependencies',{})}
    lock_path=repo/'package-lock.json'
    lock=read_json(lock_path) if lock_path.is_file() and lock_path.resolve() in paths else None
    versions=[]
    for name in names:
        meta=observed.get(name,{})
        actual=meta.get('version')
        require(meta.get('name')==name and isinstance(actual,str) and actual,'Nest runtime package identity missing')
        path=Path(meta['path']).resolve()
        require(path.is_file(),'Nest runtime package metadata missing')
        current=read_json(path)
        require(current.get('name')==name and current.get('version')==actual,'Nest runtime package identity changed')
        constraint=declared.get(name)
        # If an exact adopted version is declared, it must match regardless
        # of installation method. If a declared range is not pinned by a
        # supported existing lock, do not pretend to validate the range.
        if isinstance(constraint,str):
            if re.fullmatch(r'\d+\.\d+\.\d+(?:[-+][0-9A-Za-z.-]+)?',constraint):
                require(actual==constraint,'adopted Nest runtime version mismatch: '+name)
            else:
                require(lock is not None and path.is_relative_to(repo),'adopted Nest version range not proved by this profile: '+name)
                entry=path.parent.relative_to(repo).as_posix()
                require(lock.get('packages',{}).get(entry,{}).get('version')==actual,
                        'adopted Nest runtime dependency mismatch: '+name)
        versions.append({'package':name,'version':actual,'metadata_sha256':sha(path.read_bytes())})
    return versions



def _route_plan(nest, sources):
    """Map every mandatory accept/provide pair to an explicit HTTP boundary."""
    from cat_compile_v2 import read_artifact
    from catlib import semantic_types, peer_binding
    from catlib.interface_values import legal_tuples, pi_constraint_partition, direct_scalar_domain
    _,process=read_artifact(sources['process'],'process',False)
    pis=[read_artifact(p,'pi',False) for p in sources['pis']]
    docs={meta['id']:pi for meta,pi in pis}
    require(process['closed_world'] and not process['state_fields'] and
            len(docs)==len(pis)==len(process['interfaces']) and set(docs)==set(process['interfaces']),
            'HTTP inspection needs the complete stateless PI inventory')
    triggers={t['id']:t['origin'] for t in process['triggers']}
    routes=nest['routes']
    require(isinstance(routes,list) and routes,'explicit HTTP routes required')
    expected={(name,op['id']) for name,pi in docs.items() for op in pi['operations']}
    required=set()
    plan={}
    for route in routes:
        keys={'method','path','pi','peer','accept','provide','request','response'}
        require(isinstance(route,dict) and keys<=set(route)<=keys|{'required'} and
                type(route.get('required',True)) is bool,'invalid HTTP route binding')
        key=route['method'],route['path']
        require(key[0] in ('POST','PUT','PATCH','DELETE','GET') and
                re.fullmatch(r'/(?:[a-z0-9_-]+(?:/[a-z0-9_-]+)*)?',key[1])
                and key not in plan,'non-literal or duplicate HTTP route')
        name=route['pi']
        pi=docs[name]
        peer=pi['boundary']['peer']
        require(pi['process']==process['process'] and pi['boundary']['direction']=='bidirectional' and
                peer_binding.match_operation([peer],peer,route['peer'])=='static',
                'unresolved HTTP PI or peer')
        operations={o['id']:o for o in pi['operations']}
        accept=operations[route['accept']]
        provide=operations[route['provide']]
        require(accept['direction']=='accept' and provide['direction']=='provide'
                and triggers.get(accept['trigger'])==name
                and provide.get('trigger') in (None,'',accept['trigger']),
                'unresolved request/response operation cut')
        if route.get('required',True):
            required.update((name,route[role]) for role in ('accept','provide'))
        def fields(direction, role, carrier):
            overrides={e['field']:e['presence'] for e in pi['operation_presence']
                       if e['operation']==route[role]}
            result={f['id']:{**f,'presence':overrides.get(f['id'],f['presence'])}
                    for f in pi['fields'] if f['direction']==direction}
            mapping=route[carrier]
            require(isinstance(mapping,dict) and all(k for k in mapping) and
                    len(mapping)==len(result) and set(mapping.values())==set(result)
                    and all(f['presence']!='undefined' and direct_scalar_domain(f['domain'])
                            for f in result.values()),'incomplete or unsupported JSON field mapping')
            return result
        inputs=fields('receive','accept','request')
        outputs=fields('send','provide','response')
        before,after,unresolved=pi_constraint_partition(pi)
        require(not unresolved and (key[0]!='GET' or not inputs),'unsupported HTTP PI constraint or payload')
        ids=list(inputs)
        tuples=legal_tuples(ids,inputs,{},before)
        require(tuples,'legal HTTP input space not proved finite')
        requests=[]
        for values in tuples:
            env=dict(zip(ids,values))
            requests.append({k:env[v] for k,v in route['request'].items()
                             if env[v] is not semantic_types.MISSING})
        plan[key]=(route,requests,outputs,after)
    require(expected==required and all(pi['operations'] for pi in docs.values()),
            'required HTTP operation inventory incomplete')
    return plan


def _response_violations(raw, route, fields, predicates):
    from cat_compile_v2 import inspect_expr, eval_expr
    from catlib import semantic_types
    from catlib.interface_values import ordinary_exact_value
    def unique(pairs):
        require(len(dict(pairs))==len(pairs),'ambiguous JSON object keys')
        return dict(pairs)
    record=json.loads(raw,object_pairs_hook=unique)
    if not isinstance(record,dict):
        return ['not-record']
    require(ordinary_exact_value(record),'inexact HTTP response value')
    mapping=route['response']
    errors=['extra-field'] if set(record)-set(mapping) else []
    env={}
    for key,field in mapping.items():
        declaration=fields[field]
        value=env[field]=record.get(key,semantic_types.MISSING)
        state,valid=semantic_types.check_presence(declaration['domain'],declaration['presence'],value)
        if not valid:
            errors.append(field+':'+state)
    if not errors:
        for expr in predicates:
            require(inspect_expr(expr,fields,{})=='boolean','invalid result predicate')
            verdict=eval_expr(expr,env,{})
            require(type(verdict) is bool,'unresolved result predicate')
            if not verdict:
                errors.append('pi-result-constraint')
    return errors


def _http(repo, paths, package, module, nest, sources, evidence, production):
    plan=_route_plan(nest,sources)
    bootstrap=_pinned(repo,paths,nest['bootstrap'])
    require({module,bootstrap}<=production and bootstrap.suffix in ('.js','.cjs'),
            'HTTP entrypoint must be scoped production code')
    targets=[dict(method=m,path=p,inputs=row[1]) for (m,p),row in plan.items()]
    spec=dict(package=str(package),module=str(module),export=nest['export'],
              bootstrap=str(bootstrap),targets=targets)
    script=Path(__file__).parent/'catlib/nest_http.cjs'
    run=subprocess.run(['node',str(script)],cwd=repo,input=json.dumps(spec),
                       capture_output=True,text=True,encoding='utf-8',timeout=60,check=False)
    lines=[line[9:] for line in run.stdout.splitlines() if line.startswith('CAT_HTTP ')]
    require(run.returncode==0 and len(lines)==1,'unobserved or ambiguous live Nest HTTP application')
    data=json.loads(lines[0])
    loaded={Path(p).resolve() for p in data['loaded']}
    require({module,bootstrap}<=loaded<=paths and production<=loaded,
            'HTTP runtime dependencies or production scope not fully inspected')
    versions=_nest_package_versions(repo,paths,package,data['packages'],
                                    ('@nestjs/core','@nestjs/common','@nestjs/platform-express','express'))
    require(versions[-1]['version'].startswith('4.'),'unsupported Express router version')
    actual={tuple(key) for key in data['actual']}
    missing={key for key,row in plan.items() if row[0].get('required',True)}-actual
    extra=actual-set(plan)
    report=dict(actual=data['actual'],missing=sorted(missing),extra=sorted(extra),
                authenticated_peer=False,exchanges=len(data['responses']),operations=[])
    refuted=set()
    observed=iter(data['responses'])
    if missing or extra:
        refuted.add('interface-set.closed')
    covered={'interface-set.closed'}
    for key,(route,requests,outputs,predicates) in plan.items():
        accept,provide=('interface.'+route[k] for k in ('accept','provide'))
        if key in missing:
            refuted.add(accept)
        if key not in actual:
            continue
        errors=[]
        for _ in requests:
            errors.extend(_response_violations(next(observed,None),route,outputs,predicates))
        report['operations'].append({**{k:route[k] for k in ('method','path','pi','peer','accept','provide')},
                                     'legal_inputs':len(requests),'mismatches':sorted(set(errors))})
        if errors:
            refuted.add(provide)
        covered.update((accept,provide))
    require(next(observed,None) is None,'unbound HTTP exchange')
    result=_result('NestJS','live disposable HTTP boundary; static test peer, no authentication or behavior proof',
                   http=report,packages=versions,observed_input_sha256={
                       path.relative_to(repo).as_posix():sha(path.read_bytes()) for path in loaded},**evidence)
    if refuted:
        result.update(status='blocked',reason='HTTP boundary contradicts explicit PI correspondence',
                      covered_obligation_ids=[],refuted_obligation_ids=sorted(refuted))
    else:
        result['covered_obligation_ids'].extend(sorted(covered))
    return result


def _wiring(repo, nest, paths, production, result):
    """Report only a bounded delegation. The handler needs independent closure evidence."""
    bootstrap,module,handler=(_pinned(repo,paths,nest[key]) for key in ('bootstrap','module','handler'))
    require({bootstrap,module,handler}==production and len(production)==3
            and bootstrap.suffix==module.suffix=='.cjs' and handler.suffix=='.ts',
            'uncovered or unsupported Nest production scope')
    script=Path(__file__).parent/'catlib/nest_wiring.mjs'
    compiler=file(repo,'node_modules/typescript/lib/typescript.js')
    digest=sha(compiler.read_bytes())
    run=subprocess.run(['node',str(script),str(compiler),str(bootstrap),str(module),str(handler),nest['export']],
                       cwd=repo,capture_output=True,encoding='utf-8',timeout=30,check=False)
    require(run.returncode==0 and sha(compiler.read_bytes())==digest,'unresolved Nest application wiring')
    called=json.loads(run.stdout)
    key=handler.relative_to(repo).as_posix()
    result['observed_input_sha256']['node_modules/typescript/lib/typescript.js']=digest
    result['delegated_capabilities']={'module':key,'source_sha256':result['observed_input_sha256'][key],
                                      'symbols':called,'compiler_sha256':digest}


def inspect_work(wpath, work, repo, binding_path, *, repository, technologies, sources):
    return inspect(wpath,work,repo,binding_path,sources=sources)


def inspect(wpath, work, repo, binding_path, *, sources=None):
    selected=[x for x in TECHNOLOGIES if x in work.get('technologies',[])]
    if not selected:return []
    repo=Path(repo).resolve();binding_path=Path(binding_path)
    errors=(Blocked,ValueError,TypeError,KeyError,AttributeError,OSError,ET.ParseError,subprocess.SubprocessError)
    try:
        b=read_json(binding_path)
        require(b.get('schema')==SCHEMA and set(b)<= {'schema','repository','check','package','engine_package','postgres','nest'}
                and all(k in b for k in ('repository','check')),'invalid service technology binding')
        paths,observed=_bound_check(wpath,work,repo,binding_path,b)
        evidence={'test':observed,'binding_sha256':sha(binding_path.read_bytes())}
    except errors as exc:
        return [_result(t,str(exc)) for t in selected]
    results=[]
    for tech in selected:
        try:
            if tech=='Node':
                engine=read_json(_pinned(repo,paths,b.get('engine_package'))).get('engines',{}).get('node')
                require(node_engine(observed.get('node'),engine),'runtime does not satisfy adopted Node engine')
                results.append(_result(tech,'adopted Node engine verified against scoped execution',
                                       runtime={'node':observed['node']},**evidence))
            elif tech=='PostgreSQL':
                database=_database(b)
                package=_pinned(repo,paths,b.get('package'))
                disposable_env(database,require_http=False)
                # pg is the existing read-only observer, not a required
                # product dependency or proof of the product's ORM / SQL.
                value=_probe(repo,{'package':str(package),'postgres':{'database':database}})
                actual=value.get('postgres',{})
                require(actual.get('name')==database and type(actual.get('version')) is int and actual['version']>0,
                        'live PostgreSQL identity differs')
                results.append(_result(tech,'disposable live PostgreSQL observed using read-only probe',
                                       runtime={'postgres':actual},**evidence))
            else:
                n=b.get('nest')
                require(isinstance(n,dict) and {'module','export'}<=set(n)<= {'module','export','health_path','health_fields','bootstrap','routes','handler'},
                        'no compatible opt-in NestJS HTTP probe; other execution boundaries remain unverified')
                require(isinstance(n['export'],str) and re.fullmatch(r'[A-Za-z_$][\w$]*',n['export']), 'invalid Nest module export')
                package=_pinned(repo,paths,b.get('package'))
                module=_pinned(repo,paths,n['module'])
                # A configured DB must be explicitly isolated even when
                # PostgreSQL is not the subject of this Nest probe.
                database=_database(b) if 'DATABASE_URL' in os.environ else None
                disposable_env(database,require_http=False)
                if 'routes' in n or 'bootstrap' in n:
                    require(sources and 'routes' in n and 'bootstrap' in n,'missing HTTP sources or entrypoint')
                    declared=next(r for r in work['repositories'] if r['name']==b['repository'])
                    production=set().union(*scope_file_sets(repo,declared.get('production_paths',[])).values())
                    from cat_flow import implementation_check_source_context
                    receipt=wpath.parent/'.cat-flow'/'evidence'/(b['check']+'.json')
                    identity=implementation_check_source_context(wpath,work)
                    require(identity and read_json(receipt).get('implementation_source_context')==identity,
                            'HTTP check bound to different specification or model')
                    result=_http(repo,paths,package,module,n,sources,evidence,production)
                    if result['status']=='passed' and 'handler' in n and 'TypeScript' in work['technologies']:
                        try:
                            _wiring(repo,n,paths,production,result)
                        except errors as exc:
                            result['unverified_wiring']=str(exc)
                    require(identity==implementation_check_source_context(wpath,work)
                            and (paths,observed)==_bound_check(wpath,work,repo,binding_path,b),
                            'HTTP inputs changed during observation')
                    results.append(result)
                    continue
                value=_probe(repo,{'package':str(package),'nest':{'module':str(module),'export':n['export']}})
                require(value.get('nest')=={'module':n['export'],'loopback':True},'live Nest module/listen not observed')
                packages=_nest_package_versions(repo,paths,package,value.get('nest_packages',{}))
                results.append(_result(tech,'compatible disposable Nest HTTP module startup observed',
                                       runtime={'nest':value['nest']},packages=packages,**evidence))
        except errors as exc:
            results.append(_result(tech,str(exc)))
    return results
