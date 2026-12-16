#!/usr/bin/env python3
"""Check adopted TypeScript/Vue compiler constraints, not PI or capability semantics.

No project-selected executable commands or success receipts are accepted. Run the
installed compiler against the named project configuration, and independently
require every scoped source to appear in the compiler's actual file inventory.
"""
from __future__ import annotations

import hashlib
import fnmatch
import os
import re
import json
import subprocess
from pathlib import Path

from catlib.common import Blocked, require, scope_file_sets, scope_patterns

SCHEMA = 'cat-project-typecheck/v1'
TS_SUFFIXES = {'.ts', '.tsx', '.mts', '.cts'}
COMPILERS = {'tsc': ('typescript', 'bin/tsc'),
             'vue-tsc': ('vue-tsc', 'bin/vue-tsc.js')}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def relative_file(repo, raw):
    require(isinstance(raw, str) and raw, 'typecheck path must be a nonempty string')
    path = Path(raw)
    require(not path.is_absolute() and '..' not in path.parts, 'typecheck path escapes repository')
    resolved = (repo / path).resolve()
    require(resolved.is_relative_to(repo) and resolved.is_file(), 'typecheck file missing or outside repository: '+raw)
    return resolved


def load_binding(repo, path):
    doc = json.loads(path.read_text(encoding='utf-8'))
    require(isinstance(doc, dict) and doc.get('schema') == SCHEMA, 'invalid project typecheck binding schema')
    require(set(doc) == {'schema', 'repository', 'projects'}, 'unexpected project typecheck binding fields')
    require(isinstance(doc['repository'], str) and doc['repository'], 'typecheck repository required')
    entries = doc['projects']
    require(isinstance(entries, list) and entries, 'typecheck projects required')
    configs = []
    for entry in entries:
        require(isinstance(entry, dict) and set(entry) == {'config', 'compiler'}, 'invalid project typecheck entry')
        require(entry['compiler'] in COMPILERS, 'unsupported typecheck compiler')
        config = relative_file(repo, entry['config'])
        require(config.suffix == '.json', 'typecheck project config must be JSON/JSONC')
        configs.append((config, entry['compiler']))
    require(len({c for c, _ in configs}) == len(configs), 'duplicate typecheck config')
    return doc, configs


def historical_removals(repo, production_paths, repository):
    """Bind an absent literal source to a committed, authorized deletion.

    A pinned Work base and actual HEAD distinguish a removed source from a
    typo or an uncommitted missing file. The Work write scope stays intact.
    """
    base_ref=(repository or {}).get('base_ref')
    candidates=[raw for raw in production_paths if Path(raw).suffix in TS_SUFFIXES | {'.vue'}
                and not (repo/raw).is_file()]
    if not candidates or not base_ref or not (repo/'.git').exists():
        return set(), {}

    def git(*args):
        run=subprocess.run(['git','-C',str(repo),'--literal-pathspecs',*args],
                           stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=15,check=False)
        require(run.returncode==0,'cannot verify typecheck source history: '+args[0])
        return run.stdout

    base=git('rev-parse','--verify','--end-of-options',base_ref+'^{commit}').decode('ascii').strip()
    entries={}
    for row in git('ls-tree','-r','-z',base,'--',*candidates).split(b'\0'):
        if not row:continue
        meta,path=row.split(b'\t',1);name=os.fsdecode(path)
        if name in candidates:entries[name]=meta.split(b' ')
    known=set(entries)
    # Even a mutable base identifies old literals, but only an immutable
    # base identity can justify an omission in a fresh Gate receipt.
    if not known or not re.fullmatch(r'[0-9a-f]{40}',base_ref) or base_ref!=base:
        return known, {}
    head=git('rev-parse','HEAD').decode('ascii').strip()
    git('merge-base','--is-ancestor',base,head)
    deleted={os.fsdecode(x) for x in git('diff','--no-renames','--diff-filter=D',
                '--name-only','-z',base,head,'--',*sorted(known)).split(b'\0') if x}
    allowed=scope_patterns(repo,repository.get('allowed_paths',[]),known)
    paths={}
    for raw in sorted(deleted & known):
        path=repo/raw;mode,kind,oid=entries[raw]
        if (mode not in (b'100644',b'100755') or kind!=b'blob' or path.exists()
                or path.is_symlink() or path.resolve()!=path
                or not any(fnmatch.fnmatchcase(raw,pattern) for pattern in allowed)):
            continue
        paths[raw]=oid.decode('ascii')
    return known, ({'base_commit':base,'head_commit':head,'paths':paths} if paths else {})


def production_source_inventory(repo, production_paths, *, repository=None):
    """Derive current compiler inputs without narrowing historical scope."""
    scope_patterns(repo,production_paths)  # validate before any Git lookup
    known,removed=historical_removals(repo,production_paths,repository)
    found=set()
    for raw, files in scope_file_sets(repo, production_paths, known).items():
        if Path(raw).suffix in TS_SUFFIXES | {'.vue'} and not files:
            require(raw in removed.get('paths',{}),'scoped production source missing: '+raw)
        for p in files:
            if p.suffix in TS_SUFFIXES | {'.vue'}:
                p=p.resolve()
                require(p.is_relative_to(repo),'production source outside repository')
                found.add(p)
    return found,removed


def production_sources(repo, production_paths):
    """Derive scope from Work, not a conveniently smaller binding file list."""
    return production_source_inventory(repo,production_paths)[0]


def compiler_command(repo, name, lock):
    package, bin_path = COMPILERS[name]
    module = 'node_modules/'+package
    meta = relative_file(repo, module+'/package.json')
    info = json.loads(meta.read_text(encoding='utf-8'))
    version = lock.get('packages', {}).get(module, {}).get('version')
    require(info.get('name') == package and isinstance(version, str) and info.get('version') == version,
            'installed compiler does not match npm lockfile: '+package)
    if name == 'vue-tsc':
        for dependency in ('typescript', 'vue'):
            dep = 'node_modules/'+dependency
            package_info = json.loads(relative_file(repo, dep+'/package.json').read_text(encoding='utf-8'))
            expected = lock.get('packages', {}).get(dep, {}).get('version')
            require(package_info.get('name') == dependency and isinstance(expected, str)
                    and package_info.get('version') == expected, 'installed dependency does not match lockfile: '+dependency)
    executable = relative_file(repo, module+'/'+bin_path)
    return ['node', str(executable)], {'package': package, 'version': version,
            'entrypoint': executable.relative_to(repo).as_posix(), 'entrypoint_sha256': digest(executable),
            'package_json_sha256': digest(meta)}


def run_project(repo, config, name, required, lock):
    cmd, compiler = compiler_command(repo, name, lock)
    # Fail closed on explicit per-file opt-outs; a listed file is not
    # necessarily type checked if the source has opted out of diagnostics.
    for path in required:
        text = path.read_text(encoding="utf-8-sig")
        require("@ts-nocheck" not in text and "@vue-skip" not in text,
                "scoped source contains typecheck opt-out: " + path.relative_to(repo).as_posix())
    config_hash = digest(config)
    source_hashes = {p.relative_to(repo).as_posix(): digest(p) for p in sorted(required)}
    base = cmd+['--project', str(config), '--noEmit', '--pretty', 'false']
    show = subprocess.run(base+['--showConfig'], cwd=repo, capture_output=True, text=True, encoding='utf-8', timeout=90, check=False)
    require(show.returncode == 0, 'cannot resolve compiler project configuration: '+(show.stdout+show.stderr)[-1000:])
    effective = json.loads(show.stdout)
    options = effective.get('compilerOptions', {})
    require(options.get('noCheck') is not True and options.get('noEmit') is True,
            'compiler project disables type checking or noEmit')
    # Match the existing strict project contract; explicit opt-outs are not a strict check.
    require(options.get('strict') is True and all(options.get(k) is not False for k in (
        'noImplicitAny', 'strictNullChecks', 'strictFunctionTypes', 'strictBindCallApply',
        'strictPropertyInitialization', 'noImplicitThis', 'useUnknownInCatchVariables', 'alwaysStrict')),
        'compiler project does not enable strict TypeScript checking')
    if name == 'vue-tsc':
        require(effective.get('vueCompilerOptions', {}).get('skipTemplateCodegen') is not True,
                'Vue template type checking is disabled')
    run = subprocess.run(base+['--listFiles'], cwd=repo, capture_output=True, text=True, encoding='utf-8', timeout=180, check=False)
    result = {'config': config.relative_to(repo).as_posix(), 'config_sha256': config_hash,
              'compiler': compiler, 'command': base+['--listFiles'], 'exit_code': run.returncode,
              'effective_config_sha256': hashlib.sha256(show.stdout.encode()).hexdigest(),
              'stdout_sha256': hashlib.sha256(run.stdout.encode()).hexdigest(),
              'stderr_sha256': hashlib.sha256(run.stderr.encode()).hexdigest(),
              'source_sha256': source_hashes}
    if run.returncode != 0:
        result.update(status='blocked', reason='compiler rejected project', diagnostics=(run.stdout+run.stderr)[:2000])
        return result, set()
    # Do not use the config's claimed `include` patterns as proof of inclusion.
    # Only exact real filenames printed by the successful compiler are admitted.
    observed = set()
    inputs = {config.relative_to(repo).as_posix(): config_hash, **source_hashes}
    if compiler:
        inputs[compiler['entrypoint']] = compiler['entrypoint_sha256']
        inputs['node_modules/'+compiler['package']+'/package.json'] = compiler['package_json_sha256']
    for line in run.stdout.splitlines():
        candidate = Path(line.strip())
        if candidate.is_absolute() and candidate.is_file():
            actual = candidate.resolve()
            # The compiler may report the same repository through an equivalent
            # root spelling (e.g. a Windows short path). Preserve the relative
            # entry, including any in-repository symlink, for freshness checks.
            root = repo if candidate.is_relative_to(repo) else next(
                (parent for parent in candidate.parents if parent.resolve() == repo), None)
            require(root is not None and actual.is_relative_to(repo),
                    'compiler-listed input outside bound repository')
            observed.add(actual)
            relative = candidate.relative_to(root).as_posix()
            value = digest(candidate)
            require(relative not in inputs or inputs[relative] == value,
                    'typecheck input changed during compiler execution: '+relative)
            inputs[relative] = value
    # Reuse the common Gate's observed-input freshness contract. Listing a
    # file is not evidence of runtime/semantic coverage, nor an inventory of
    # every unreported compiler input (e.g. inherited configuration).
    result['observed_input_sha256'] = inputs
    missing = required-observed
    require(config_hash == digest(config) and source_hashes == {p.relative_to(repo).as_posix(): digest(p) for p in sorted(required)},
            'typecheck inputs changed during compiler execution')
    result['observed_sources'] = sorted(p.relative_to(repo).as_posix() for p in required & observed)
    if missing:
        result.update(status='inconclusive', reason='compiler inventory omitted scoped sources',
                      missing_sources=sorted(p.relative_to(repo).as_posix() for p in missing))
    else:
        result['status'] = 'passed'
    return result, required & observed


def inspect_work(wpath, work, repo, binding_path, *, repository, technologies, sources):
    # The bounded compiler profile covers a single production repository.
    require(not any(r.get('production_paths') for r in work['repositories'] if r is not repository),
            'project typecheck v1 requires all production scope in the bound repository')
    return inspect(repo,binding_path,repository.get('production_paths',[]),technologies,repository=repository)


def inspect(repo, binding_path, production_paths, technologies, *, repository=None):
    repo = Path(repo).resolve()
    declared = set(technologies) & {'TypeScript', 'Vue'}
    if not declared:
        return []
    reports = []
    by_tech = {t: set() for t in declared}
    try:
        _, configs = load_binding(repo, Path(binding_path))
        lock_path = relative_file(repo, 'package-lock.json')
        lock_bytes = lock_path.read_bytes()
        lock = json.loads(lock_bytes)
        inputs = {'package-lock.json': hashlib.sha256(lock_bytes).hexdigest()}
        scope,removed = production_source_inventory(repo,production_paths,repository=repository)
        required = {'TypeScript': scope, 'Vue': {p for p in scope if p.suffix == '.vue'}}
        for config, name in configs:
            selected = {p for p in scope if p.is_relative_to(config.parent)
                        and (p.suffix != '.vue' or name == 'vue-tsc')}
            if not selected:
                continue
            report, observed = run_project(repo, config, name, selected, lock)
            reports.append(report)
            for relative, value in report.get('observed_input_sha256', {}).items():
                require(relative not in inputs or inputs[relative] == value,
                        'typecheck input changed between project checks: '+relative)
                inputs[relative] = value
            if report['status'] != 'blocked':
                if 'TypeScript' in declared:
                    by_tech['TypeScript'].update(observed)
                if 'Vue' in declared and name == 'vue-tsc':
                    by_tech['Vue'].update(p for p in observed if p.suffix == '.vue')
        require((scope,removed)==production_source_inventory(repo,production_paths,repository=repository),
                'typecheck source inventory changed during compiler execution')
        results = []
        for tech in sorted(declared):
            missing = required[tech]-by_tech[tech]
            bad = any(x['status']=='blocked' for x in reports)
            ok = bool(required[tech]) and not missing and not bad
            results.append({'technology': tech, 'status': 'blocked' if bad else ('passed' if ok else 'inconclusive'),
                            'constraint_contract': SCHEMA, 'package_lock_sha256': inputs['package-lock.json'],
                            'observed_input_sha256': inputs,
                            'reason': 'adopted strict compiler and scoped source coverage verified' if ok else
                                      'compiler rejected project' if bad else 'scoped sources not fully checked',
                            'missing_sources': sorted(p.relative_to(repo).as_posix() for p in missing),
                            'project_checks': reports,
                            **({'removed_sources':removed} if removed else {}),
                            'covered_obligation_ids': ['implementation-constraint.'+tech.lower()] if ok else [],
                            'limitation': 'compiler diagnostics and scoped input coverage only; not PI, capability, runtime behavior or arbitrary style constraints'})
        return results
    except (Blocked, OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired) as exc:
        return [{'technology': t, 'status': 'inconclusive', 'constraint_contract': SCHEMA,
                 'reason': str(exc), 'project_checks': reports, 'covered_obligation_ids': []} for t in sorted(declared)]
