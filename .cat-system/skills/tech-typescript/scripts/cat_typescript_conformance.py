#!/usr/bin/env python3
"""Bounded TypeScript source inspection and non-normative candidates for CAT.

Lexical export/API matches do not establish semantic Interface or actual
observation/effect identity. Only an existing bounded analysis may contribute
capability-closure evidence for its explicit scope.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import subprocess
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[3]
# Native harness Skills use the canonical CAT runtime in the same checkout.
if PACKAGE.name in ('.github', '.agents', '.claude'):
    PACKAGE = PACKAGE.parent / '.cat-system'
sys.path.insert(0, str(PACKAGE / 'scripts'))
from cat_compile_v2 import Blocked, read_artifact, inspect_expr, eval_expr
from catlib.interface_values import (direct_scalar_domain, legal_tuples,
                                     ordinary_exact_value, pi_constraint_partition)
from catlib import semantic_types, runner_value, peer_binding


KNOWN_CAPABILITIES = {
    'environment': (
        re.compile(r'\bprocess\.env\b'),
        re.compile(r'\bDeno\.env\b'),
    ),
    'network': (
        re.compile(r'\bfetch\s*\('),
        re.compile(r'\baxios\b'),
        re.compile(r'''(?:from\s+|require\s*\(\s*)['"](?:node:)?https?['"]'''),
        re.compile(r'\bhttps?\.(?:request|get)\s*\('),
    ),
    'filesystem': (
        re.compile(r'''(?:from\s+|require\s*\(\s*)['"](?:node:)?fs(?:/promises)?['"]'''),
        re.compile(r'\b(?:readFile|writeFile|appendFile|readdir|mkdir|unlink)\s*\('),
    ),
    'clock': (
        re.compile(r'\bDate\.now\s*\('),
        re.compile(r'\bnew\s+Date\s*\('),
    ),
    'random': (
        re.compile(r'\bMath\.random\s*\('),
        re.compile(r'\bcrypto\.(?:randomUUID|randomBytes|getRandomValues)\s*\('),
    ),
    'timer': (
        re.compile(r'\bset(?:Timeout|Interval)\s*\('),
    ),
}

EXPORT_DECL = re.compile(
    r'(?m)^\s*export\s+(?:default\s+)?(?:async\s+)?'
    r'(?:function|class|const|let|var|interface|type|enum)\s+([A-Za-z_$][\w$]*)'
)
EXPORT_LIST = re.compile(r'(?m)^\s*export\s*\{([^}]+)\}')
EXPORT_STAR = re.compile(r'(?m)^\s*export\s*\*')


def require(test, message):
    if not test:
        raise Blocked(message)


def safe_rel(value, where):
    p = Path(value)
    require(not p.is_absolute() and '..' not in p.parts, where + ' must stay under repository')
    return value


def files_for(repo: Path, globs):
    result = set()
    for pattern in globs:
        safe_rel(pattern, 'source_glob')
        for path in repo.glob(pattern):
            if path.is_file() and not path.is_relative_to(repo / '.git'):
                resolved = path.resolve()
                require(resolved.is_relative_to(repo) and resolved == path,
                        "linked or escaped source path: " + str(path))
                result.add(resolved)
    return sorted(result)


def exports_from(path: Path):
    text = path.read_text(encoding='utf-8-sig')
    exports = set(EXPORT_DECL.findall(text))
    for match in EXPORT_LIST.finditer(text):
        for raw in match.group(1).split(','):
            item = raw.strip()
            if not item or item.startswith('type '):
                item = item[5:].strip() if item.startswith('type ') else item
            if not item:
                continue
            if ' as ' in item:
                exports.add(item.split(' as ', 1)[1].strip())
            else:
                exports.add(item.split()[0].strip())
    wildcard = bool(EXPORT_STAR.search(text))
    return exports, wildcard


# This is a deliberately closed *subset* of TypeScript, not a lexer for
# arbitrary TypeScript. Every non-trivia character must be consumed by its
# grammar. No calls, member access, imports, statements other than return,
# computed keys, object parameters, default values, or ambient names exist
# in the grammar. A successful parse proves only the absence of additional
# capability use in these module bodies, not the callers or the build system.
PURE_CONTRACT = 'primitive-pure-functions/v1'
TYPED_DATA_CONTRACT = 'typed-data-functions/v1'
PURE_TOKEN = re.compile(
    r"(?P<trivia>[ \t\r\n\f\v]+|//[^\r\n\u2028\u2029]*|/\*[\s\S]*?\*/)"
    r"|(?P<word>[A-Za-z_$][A-Za-z0-9_$]*)"
    r"|(?P<string>'[A-Za-z0-9_ -]*'|\"[A-Za-z0-9_ -]*\")"
    r"|(?P<number>0|[1-9][0-9]*)"
    r"|(?P<operator>===|!==|&&|\|\||[(){}:;,?!|])"
)
PURE_IDENTIFIER = re.compile(r'[A-Za-z_$][A-Za-z0-9_$]*\Z')
PURE_RESERVED = set('export function return const as true false null undefined boolean string number '
                    'await yield this super class new import default let var enum implements interface '
                    'public private protected static package arguments eval'.split())


class UnsupportedPureSource(ValueError):
    pass


class PrimitivePureModule:
    """Exhaustive recognition of the explicit pure-source grammar."""
    def __init__(self, source):
        if len(source) > 65536:
            raise UnsupportedPureSource('source exceeds pure grammar bound')
        self.tokens = []
        at = 0
        while at < len(source):
            match = PURE_TOKEN.match(source, at)
            if not match:
                raise UnsupportedPureSource('unsupported token at character ' + str(at))
            if match.lastgroup != 'trivia':
                self.tokens.append((match.group(), match.lastgroup))
            at = match.end()
        if len(self.tokens) > 4096:
            raise UnsupportedPureSource('source exceeds pure token bound')
        self.pos = 0
        self.parameters = set()

    def peek(self):
        return self.tokens[self.pos][0] if self.pos < len(self.tokens) else None

    def take(self, expected=None):
        if self.pos == len(self.tokens) or (expected is not None and self.peek() != expected):
            raise UnsupportedPureSource('expected ' + str(expected) + ' at token ' + str(self.pos))
        token = self.tokens[self.pos]
        self.pos += 1
        return token

    def maybe(self, token):
        if self.peek() == token:
            self.take(token)
            return True
        return False

    def identifier(self):
        name, kind = self.take()
        if kind != 'word' or not PURE_IDENTIFIER.fullmatch(name) or name in PURE_RESERVED:
            raise UnsupportedPureSource('unsupported identifier: ' + name)
        return name

    def primitive_type(self):
        value, kind = self.take()
        if value in ('boolean', 'string', 'number'):
            return
        if kind != 'string':
            raise UnsupportedPureSource('only primitive parameters/return types or string literal unions are supported')
        while self.maybe('|'):
            if self.take()[1] != 'string':
                raise UnsupportedPureSource('only string literals in the union are supported')

    def atom(self):
        if self.maybe('('):
            self.expression()
            self.take(')')
        elif self.maybe('{'):
            names = set()
            if self.peek() != '}':
                while True:
                    name = self.identifier()
                    if name == '__proto__' or name in names:
                        raise UnsupportedPureSource('unsupported object key: ' + name)
                    names.add(name)
                    self.take(':')
                    self.expression()
                    if not self.maybe(',') or self.peek() == '}':
                        break
            self.take('}')
            if self.maybe('as'):
                self.take('const')
        else:
            value, kind = self.take()
            if not (kind in ('string', 'number') or value in ('true', 'false') or value in self.parameters):
                raise UnsupportedPureSource('undeclared value or unsupported expression: ' + value)

    def unary(self):
        while self.maybe('!'):
            pass
        self.atom()

    def equality(self):
        self.unary()
        while self.peek() in ('===', '!=='):
            self.take()
            self.unary()

    def conjunction(self):
        self.equality()
        while self.maybe('&&'):
            self.equality()

    def expression(self):
        self.conjunction()
        while self.maybe('||'):
            self.conjunction()
        if self.maybe('?'):
            self.expression()
            self.take(':')
            self.expression()

    def module(self):
        names = set()
        while self.peek() is not None:
            self.take('export')
            self.take('function')
            name = self.identifier()
            if name in names:
                raise UnsupportedPureSource('duplicate function: ' + name)
            names.add(name)
            self.parameters = set()
            self.take('(')
            if self.peek() != ')':
                while True:
                    param = self.identifier()
                    if param in self.parameters:
                        raise UnsupportedPureSource('duplicate parameter: ' + param)
                    self.parameters.add(param)
                    self.take(':')
                    self.primitive_type()
                    if not self.maybe(','):
                        break
            self.take(')')
            if self.maybe(':'):
                self.primitive_type()
            self.take('{')
            self.take('return')
            self.expression()
            self.take(';')
            self.take('}')
        if not names:
            raise UnsupportedPureSource('no public functions')
        return names


def primitive_capability_analysis(repo, binding, sources, entrypoints, process):
    report = {'contract': PURE_CONTRACT, 'status': 'inconclusive',
              'scope': 'explicit public TypeScript source modules; excludes callers, loader and build transforms'}
    try:
        if process.get('closed_world') is not True or process.get('observations') or process.get('actions'):
            raise UnsupportedPureSource('requires a closed Process with no declared additional observations/actions')
        if binding.get('capabilities'):
            raise UnsupportedPureSource('requires no external capability bindings')
        paths = [Path(p).as_posix() for p in binding.get('source_globs', [])]
        observed_paths = {p.relative_to(repo).as_posix() for p in sources}
        if (len(paths) != len(set(paths)) or set(paths) != observed_paths or
                {Path(p).as_posix() for p in entrypoints} != observed_paths):
            raise UnsupportedPureSource('requires exact source files equal to public entrypoints')
        names = set()
        hashes = {}
        candidates = []
        for path in sources:
            data = path.read_bytes()
            found = PrimitivePureModule(data.decode('utf-8-sig')).module()
            if names & found:
                raise UnsupportedPureSource('duplicate public symbol across modules')
            names.update(found)
            relative=path.relative_to(repo).as_posix()
            hashes[relative] = hashlib.sha256(data).hexdigest()
            candidates.extend({'symbol':name,'path':relative} for name in sorted(found))
        # Absence of external capability use is independent of PI mapping.
        report.update(status='passed', source_sha256=hashes, public_symbols=sorted(names),
                      export_candidates=candidates, analyzed_source_files=sorted(hashes))
    except (UnsupportedPureSource, UnicodeError, RecursionError) as exc:
        report['reason'] = str(exc) or 'unsupported grammar depth'
    return report


def compiler_source_analysis(repo, sources, *, discovery_only=False, flow_inputs=None):
    """Run the existing installed TypeScript compiler; candidates never pass a CAT obligation."""
    checker = Path(__file__).resolve().with_name('cat_typed_data_capabilities.mjs')
    require(flow_inputs is None or discovery_only,'finite callable inputs require discovery mode')
    argv = ['node', str(checker), str(repo), *(['--discover'] if discovery_only else []),
            *(['--flow-inputs'] if flow_inputs is not None else []), *map(str, sources)]
    result = subprocess.run(argv, cwd=repo, input=json.dumps(flow_inputs) if flow_inputs is not None else None,
                            capture_output=True, encoding='utf-8', timeout=45, check=False)
    payload = json.loads(result.stdout)
    discovery = payload.get('source_discovery')
    if discovery is not None:
        hashes = discovery.get('source_sha256', {})
        actual = {p.relative_to(repo).as_posix() for p in sources}
        if (discovery.get('status') != 'candidate'
                or set(discovery.get('source_files', [])) != actual
                or not actual.issubset(hashes)
                or any(not (repo / name).resolve().is_relative_to(repo)
                       or hashlib.sha256((repo / name).read_bytes()).hexdigest() != value
                       for name,value in hashes.items())):
            raise UnsupportedPureSource('TypeScript discovery source evidence missing or changed')
    return result.returncode, payload


def typed_data_capability_analysis(repo, binding, sources, entrypoints, process):
    report = {'contract': TYPED_DATA_CONTRACT, 'status': 'inconclusive',
              'scope': 'typed data arguments and standard intrinsics; excludes callers and build transforms'}
    try:
        if process.get('closed_world') is not True or process.get('observations') or process.get('actions') or binding.get('capabilities'):
            raise UnsupportedPureSource('requires a closed Process with no additional capabilities')
        paths = [Path(p).as_posix() for p in binding.get('source_globs', [])]
        actual = {p.relative_to(repo).as_posix() for p in sources}
        if len(paths) != len(set(paths)) or set(paths) != actual or {Path(p).as_posix() for p in entrypoints} != actual:
            raise UnsupportedPureSource('requires exact source files equal to public entrypoints')
        code, payload = compiler_source_analysis(repo, sources)
        if payload.get('source_discovery') is not None:
            report['source_discovery'] = payload['source_discovery']
        if code != 0 or payload.get('status') != 'passed':
            raise UnsupportedPureSource(payload.get('reason', 'typed data inspector did not pass'))
        hashes = payload.get('source_sha256', {})
        analyzed = set(payload.get('analyzed_source_files', []))
        if not actual.issubset(analyzed) or not analyzed.issubset(hashes):
            raise UnsupportedPureSource('typed data runtime source analysis inventory missing')
        if not actual.issubset(hashes) or any((repo / name).resolve().is_relative_to(repo) is False or
              hashlib.sha256((repo / name).read_bytes()).hexdigest() != digest for name,digest in hashes.items()):
            raise UnsupportedPureSource('typed data source evidence missing or changed')
        report.update(payload)
    except (UnsupportedPureSource, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        report['reason'] = str(exc) or 'typed data inspector unavailable'
    return report


def finite_callable_inputs(binding, process, pi_docs, interface_symbols):
    """Exact legal tuples for explicitly mapped ordinary input boundaries.

    Do not use TS annotations, sampled tests, projected arguments or
    stateful trigger's possibly infeasible combinations. For a single PI,
    the canonical input-only constraints restrict the exact finite product.
    """
    raw=binding.get('input_parameter_fields',{})
    require(isinstance(raw,dict),'input_parameter_fields must be an object')
    if raw:
        require(binding.get('capability_analysis')==TYPED_DATA_CONTRACT,
                'input_parameter_fields requires the typed-data profile')
    result={}
    for symbol, entry in raw.items():
        require(symbol in interface_symbols and isinstance(entry,dict)
                and set(entry)=={'operation','fields'} and isinstance(entry['operation'],str)
                and isinstance(entry['fields'],list),
                'input_parameter_fields requires a mapped callable, accept operation and argument correspondence')
        try:
            field_ids=runner_value.argument_field_ids(entry['fields'])
        except ValueError as exc:
            raise Blocked(str(exc)) from exc
        accept=entry['operation']
        owners=[(pif,pi) for pif,pi in pi_docs if any(o['id']==accept and o['direction']=='accept'
                                                      for o in pi.get('operations',[]))]
        require(len(owners)==1,'input_parameter_fields requires a unique accept operation: '+accept)
        pif,pi=owners[0]
        require(any(o['id']==interface_symbols[symbol] for o in pi.get('operations',[])),
                'input_parameter_fields must bind the same PI as its callable')
        fields={f['id']:f for f in pi.get('fields',[]) if f['direction']=='receive'}
        require(set(field_ids)==set(fields),
                'input_parameter_fields must map every owning PI receive field exactly once')
        overrides={e['field']:e['presence'] for e in pi.get('operation_presence',[]) if e['operation']==accept}
        # Only a stateless, unique accepted trigger is covered. A cross-PI
        # or output-dependent constraint is not an input admissibility proof.
        triggers=process.get('triggers',[])
        accepts=[o for o in pi.get('operations',[]) if o['direction']=='accept']
        if (process.get('state_fields') or len(triggers)!=1 or len(accepts)!=1
                or accepts[0]['trigger']!=triggers[0]['id']):
            continue
        constraints,_,unresolved=pi_constraint_partition(pi)
        if unresolved:
            continue
        if constraints and (len(pi_docs)!=1 or set(process.get('interfaces',[]))!={pif['id']}):
            continue
        # A positional argument cannot be omitted like a record leaf.
        if any(overrides.get(k,fields[k]['presence']) in ('optional','absent')
               for k in field_ids if k in entry['fields']):
            continue
        tuples=legal_tuples(field_ids,fields,overrides,constraints)
        if tuples:
            # Interpret the existing CAT wire marker only at the Source
            # argument leaves with undefined Presence, never by spelling
            # alone inside an ordinary record value.
            undefined_paths=[]
            def collect_paths(node,path):
                if isinstance(node,str):
                    if overrides.get(node,fields[node]['presence'])=='undefined':
                        undefined_paths.append(path)
                else:
                    for key,child in node.items():
                        collect_paths(child,[*path,key])
            for index,node in enumerate(entry['fields']):
                collect_paths(node,[index])
            result[symbol]={'undefined_paths':undefined_paths,
                'cases':[runner_value.pack_arguments(entry['fields'],
                {k:({'$cat_presence':'undefined'} if v is semantic_types.UNDEFINED else v)
                 for k,v in zip(field_ids,values) if v is not semantic_types.MISSING})
                for values in tuples]}
    return result


def inspect(repo, binding_path, process_path, pi_path, pi_extras=()):
    repo = Path(repo).resolve()
    binding_path = Path(binding_path).resolve()
    require(repo.is_dir(), 'repository root missing')
    require(binding_path.is_file(), 'TypeScript conformance binding missing')
    binding = json.loads(binding_path.read_text(encoding='utf-8'))
    require(binding.get('schema') == 'cat-typescript-conformance-binding/v1', 'wrong TypeScript conformance binding schema')

    _, process = read_artifact(process_path, 'process', False)
    pi_docs=[read_artifact(path,'pi',False) for path in (pi_path,*pi_extras)]
    observations = {x['id'] for x in process.get('observations', [])}
    actions = {x['id'] for x in process.get('actions', [])}
    capability_refs = observations | actions
    operations = {x['id'] for _,pi in pi_docs for x in pi.get('operations', [])}
    require(len(operations)==sum(len(pi.get('operations',[])) for _,pi in pi_docs),
            'duplicate PI operation across implementation boundary')

    source_globs = binding.get('source_globs', ['src/**/*.ts', 'src/**/*.tsx'])
    require(isinstance(source_globs, list) and source_globs and all(isinstance(x, str) and x for x in source_globs),
            'source_globs must be a nonempty string array')
    sources = files_for(repo, source_globs)
    require(sources, 'no TypeScript source matched conformance binding')

    capabilities = binding.get('capabilities', {})
    require(isinstance(capabilities, dict) and all(isinstance(k, str) and isinstance(v, str) and v for k, v in capabilities.items()),
            'capabilities must map class to semantic ID')
    violations = []
    checks = []
    diagnostics = []
    # An exact identity is a concrete correspondence to the already declared
    # semantic capability, not a new CAT Source field or a class-name guess.
    identities = {}
    for kind, semantic_ref in sorted(capabilities.items()):
        exact_role = ('observation' if kind in ('clock:Date.now','random:Math.random')
                      or kind.startswith(('network-response:http://','network-response:https://'))
                      else 'action' if kind.startswith(('network:http://','network:https://'))
                      else None)
        if exact_role:
            allowed = observations if exact_role=='observation' else actions
            if semantic_ref not in allowed:
                violations.append({'kind':'binding','item':kind,
                                   'reason':'exact capability identity maps to the wrong or undeclared role: '+semantic_ref})
            else:
                identities[kind]=semantic_ref
        if semantic_ref not in capability_refs:
            violations.append({'kind': 'binding', 'item': kind, 'reason': 'capability maps to undeclared observation/action: ' + semantic_ref})
        if kind not in KNOWN_CAPABILITIES and kind not in identities:
            diagnostics.append({'kind': 'binding', 'item': kind, 'reason': 'no lexical candidate pattern for capability class'})

    detected = {}
    for path in sources:
        text = path.read_text(encoding='utf-8-sig')
        rel = str(path.relative_to(repo))
        for kind, patterns in KNOWN_CAPABILITIES.items():
            if any(pattern.search(text) for pattern in patterns):
                detected.setdefault(kind, []).append(rel)
    for kind, paths in sorted(detected.items()):
        ref = capabilities.get(kind)
        checks.append({'kind': 'capability', 'item': kind, 'semantic_ref': ref, 'paths': paths,
                       'status': 'candidate', 'reason': 'lexical API match; actual observation/effect not established'})

    entrypoints = binding.get('public_entrypoints', [])
    require(isinstance(entrypoints, list) and all(isinstance(x, str) and x for x in entrypoints),
            'public_entrypoints must be a string array')
    interface_symbols = binding.get('interface_symbols', {})
    require(isinstance(interface_symbols, dict) and all(isinstance(k, str) and isinstance(v, str) and v for k, v in interface_symbols.items()),
            'interface_symbols must map exported symbol to PI operation ID')
    for symbol, ref in interface_symbols.items():
        if ref not in operations:
            violations.append({'kind': 'binding', 'item': symbol,
                               'reason': 'public symbol maps to undeclared PI operation: ' + ref})

    return_fields = binding.get('return_record_fields', {})
    require(isinstance(return_fields, dict), 'return_record_fields must map symbols to complete provided PI field mappings')
    mapped_records = {}
    record_constraints = {}
    carriers=binding.get('return_record_carriers',{})
    require(isinstance(carriers,dict) and set(carriers)<=set(return_fields)
            and all(v=='standard-response-json' for v in carriers.values()),
            'return_record_carriers requires mapped return records and a supported actual carrier')
    if return_fields:
        require(binding.get('capability_analysis') == TYPED_DATA_CONTRACT,
                'return_record_fields requires the typed-data profile')
        for symbol, mapping in return_fields.items():
            require(symbol in interface_symbols and isinstance(mapping, dict) and
                    all(isinstance(k, str) and isinstance(v, str) and v for k, v in mapping.items()),
                    'return_record_fields requires an existing callable mapping and field IDs')
            op = interface_symbols[symbol]
            owners = [(pif, pi) for pif, pi in pi_docs if any(
                o['id'] == op and o['direction'] == 'provide' for o in pi.get('operations', []))]
            require(len(owners) == 1, 'return_record_fields requires a unique provide operation: ' + op)
            pif, pi = owners[0]
            fields = {f['id']: f for f in pi.get('fields', []) if f['direction'] == 'send'}
            require(set(mapping.values()) == set(fields) and len(mapping) == len(fields),
                    'return_record_fields must map every owning PI send field exactly once: ' + op)
            overrides = {e['field']: e['presence'] for e in pi.get('operation_presence', [])
                         if e['operation'] == op}
            mapped_records[symbol] = (pif['id'], op, mapping, fields, overrides)
            record_constraints[symbol]=pi_constraint_partition(pi)

    public_paths={Path(p).as_posix() for p in entrypoints}
    flow_inputs=finite_callable_inputs(binding,process,pi_docs,interface_symbols)
    for entry in flow_inputs.values():
        entry['entrypoint_modules']=sorted(public_paths)
    observed_exports = set()
    wildcard_exports = []
    for raw in entrypoints:
        rel = safe_rel(raw, 'public_entrypoint')
        path = (repo / rel).resolve()
        require(path.is_file() and path.is_relative_to(repo), 'public entrypoint missing or outside repository: ' + rel)
        require(path in sources, "public entrypoint not included in inspected source: " + rel)
        found, wildcard = exports_from(path)
        observed_exports |= found
        if wildcard:
            wildcard_exports.append(rel)
    for symbol in sorted(observed_exports):
        checks.append({'kind': 'interface', 'item': symbol,
                       'semantic_ref': interface_symbols.get(symbol), 'status': 'candidate',
                       'reason': 'lexical export match; actual Process Interface not established'})
    observed_operations = {interface_symbols[symbol] for symbol in observed_exports
                           if symbol in interface_symbols}
    missing_ops = sorted(operations - observed_operations)
    missing_symbols = sorted(set(interface_symbols) - observed_exports)
    incomplete = ['actual Interface correspondence and individual observation/effect identity are not proved by lexical candidates']
    if wildcard_exports:
        incomplete.append('wildcard exports require non-lexical boundary inspection: ' + ', '.join(wildcard_exports))
    if missing_ops:
        incomplete.append('PI operations without lexical symbol candidate: ' + ', '.join(missing_ops))
    if missing_symbols:
        incomplete.append('bound symbol absent from lexical candidates: ' + ', '.join(missing_symbols))
    if operations and not entrypoints:
        incomplete.append('public_entrypoints not declared')

    analysis = None
    if 'capability_analysis' in binding:
        require(binding['capability_analysis'] in (PURE_CONTRACT, TYPED_DATA_CONTRACT), 'unknown capability analysis contract')
        if not violations:
            analyzer = primitive_capability_analysis if binding['capability_analysis'] == PURE_CONTRACT else typed_data_capability_analysis
            # The bounded parser/AST owns this proof. A comment, type export
            # or API spelling cannot veto or discharge the analysis.
            analysis = analyzer(repo, binding, sources, entrypoints, process)
        else:
            analysis = {'contract': binding['capability_analysis'], 'status': 'inconclusive',
                        'reason': 'invalid semantic mapping declaration'}
    # Selected TypeScript Inspector only. Do not impose an installed compiler,
    # npm lock or new binding on other flows or technologies. For existing
    # npm-backed TS projects, reuse the same compiler for general candidates
    # even when the narrow pure-function proof is not selected/applicable.
    discovery = (analysis or {}).pop('source_discovery', None)
    # When an actual project config exists, bounded proof discovery used
    # different compiler options and cannot stand in for project resolution.
    has_project_config=any((parent/'tsconfig.json').is_file()
                           for source in sources for parent in source.parents
                           if parent.is_relative_to(repo))
    if ((discovery is None or has_project_config or flow_inputs) and not violations
            and (repo/'node_modules/typescript/package.json').is_file()
            and (repo/'package-lock.json').is_file()):
        try:
            _, payload = compiler_source_analysis(repo, sources, discovery_only=True,flow_inputs=flow_inputs or None)
            discovery = payload.get('source_discovery') or {
                'status':'inconclusive','reason':payload.get('reason','source discovery unavailable')}
        except (UnsupportedPureSource,OSError,ValueError,KeyError,TypeError,subprocess.SubprocessError) as exc:
            discovery = {'status':'inconclusive','reason':str(exc)}
    # Reuse the validated explicit raw PI correspondences and the actual
    # compiler's callable identity for connection preparation. This is a
    # candidate even when the actual output is wrong or incomplete (Red).
    # No return value, outcome, test result or coverage is needed to bind it.
    connections=[]
    if not violations and isinstance(discovery,dict) and discovery.get('status')=='candidate':
        roots=discovery.get('exports',[])
        for symbol, entry in binding.get('input_parameter_fields',{}).items():
            if symbol not in mapped_records:
                continue
            matches=[e for e in roots if e['symbol']==symbol and e['module'] in public_paths]
            if len(matches)!=1:
                continue
            root=matches[0]
            if (not root.get('function_id') or root.get('fixed_arity')!=len(entry['fields'])
                    or root.get('module') not in discovery.get('source_sha256',{})):
                continue
            # Reuse exact resolved carrier evidence; never infer a carrier
            # from its type annotation or silently treat a Response as a record.
            records=[record for row in (discovery.get('complete_callable_flows',[])
                                       +discovery.get('finite_callable_flows',[]))
                     if row.get('function_id')==root['function_id']
                     and row.get('symbol')==symbol and row.get('module')==root['module']
                     for record in row.get('return_records',[])]
            carrier=carriers.get(symbol)
            if (carrier and not records) or any(record.get('carrier')!=carrier for record in records):
                continue
            owner,provide,mapping,_,_=mapped_records[symbol]
            connections.append({'process':process['process'],'pi':owner,'accept_operation':entry['operation'],
                'provide_operation':provide,'module':root['module'],'symbol':symbol,
                'function_id':root['function_id'],'parameters':entry['fields'],'return_fields':mapping,
                **({'return_carrier':carrier} if carrier else {})})
    # The explicit callable/scope correspondence is common to the bounded
    # refutations. Each contradiction has its own normative premise: a closed
    # observation set, a closed action set, or the mapped PI return record.
    # A declaration in one category cannot suppress a proof in another.
    # A complete exact output record may establish containment at an explicitly
    # mapped provide boundary. Other interface and capability meanings remain
    # independent; a language export is not itself an interface.
    covered=set()
    record_coverage={}
    record_proofs=[]
    capability_proofs=[]
    if (not violations and binding.get('capability_analysis')==TYPED_DATA_CONTRACT
            and process.get('closed_world') is True
            and isinstance(discovery,dict) and discovery.get('status')=='candidate'):
        actual={p.relative_to(repo).as_posix() for p in sources}
        declared=[Path(p).as_posix() for p in source_globs]
        if (len(declared)==len(set(declared)) and set(declared)==actual
                and public_paths and public_paths<=actual):
            # Inspect all selected runtime exports, even in helper modules,
            # as an upper bound. Only declared entrypoint correspondence
            # can provide individual PI/observation/actuation evidence.
            # Reuse the same successful value flows for the empty capability
            # set. Every exported runtime root must be inspected; no candidate,
            # unknown path, or partially analyzed module can complete the set.
            roots=discovery.get('exports',[])
            flows=discovery.get('complete_callable_flows',[])
            def root_key(row):
                return (row.get('module'),row.get('symbol'),row.get('function_id'))
            root_ids={root_key(e) for e in roots}
            public_roots=[e for e in roots if e['module'] in public_paths]
            public_root_ids={root_key(e) for e in public_roots}
            # Validate exact argument tuples and callable identity independently
            # before using any finite evaluation as an obligation proof.
            finite={}
            for f in discovery.get('finite_callable_flows',[]):
                symbol=f.get('symbol')
                candidate=flow_inputs.get(symbol,{})
                candidates=candidate.get('cases',[])
                if (root_key(f) in public_root_ids and sum(e['symbol']==symbol for e in public_roots)==1
                        and f.get('input_undefined_paths',[])==candidate.get('undefined_paths',[])
                        and sum(semantic_types.same(f.get('input_values'),v) for v in candidates)==1):
                    finite.setdefault(symbol,[]).append(f)
            complete_finite={symbol for symbol,rows in finite.items()
                             if len(rows)==len(flow_inputs[symbol]['cases']) and all(
                                 sum(semantic_types.same(row['input_values'],v) for row in rows)==1
                                 for v in flow_inputs[symbol]['cases'])}
            finite_rows=[row for symbol,rows in finite.items() for row in rows
                         if sum(semantic_types.same(row['input_values'],v['input_values']) for v in rows)==1]
            # Finite PI tuples do not prove that an actual JS caller rejects
            # out-of-domain values. Only the unconstrained ordinary-data
            # analysis may complete the capability set; legal tuples support
            # local refutation and provided-field containment.
            # The conservative ordinary-input path set is an independent
            # sufficient upper bound for closure only. Its paths need not
            # be feasible; never add them to individual refutation/coverage.
            closure_flows=flows+discovery.get('possible_callable_flows',[])
            flow_ids={root_key(f) for f in closure_flows}
            complete_roots=(bool(roots) and all(e.get('function_id') for e in roots)
                            and len(root_ids)==len(roots)==len(flow_ids)==len(closure_flows)
                            and root_ids==flow_ids)
            capability_declarations={cap['id']:cap for cap in
                                     process.get('observations',[])+process.get('actions',[])}
            def mapped_root(flow):
                return (root_key(flow) in public_root_ids
                        and flow['symbol'] in interface_symbols
                        and sum(e['symbol']==flow['symbol'] for e in public_roots)==1)
            for declared, key, entries, method, kind, reason in (
                    (observations, 'direct_return_flows', 'observations', 'direct-return-identity/v1', 'observation',
                     'declared callable depends on an external observation; closed Process declares none'),
                    (actions, 'direct_action_calls', 'actions', 'direct-network-invocation/v1', 'action',
                     'declared callable directly invokes an external destination; closed Process declares none')):
                for flow in discovery.get(key,[])+[
                        {**row,'method':'resolved-control-dependency/v1' if row.get('control_dependency') else method}
                        for row in finite_rows if row[entries]]:
                    if not mapped_root(flow) or flow.get('method') not in (method,'resolved-control-dependency/v1'):
                        continue
                    for used in flow[entries]:
                        proof={'module':flow['module'],'symbol':flow['symbol'],'function_id':flow['function_id'],
                               'method':flow['method'],**used,
                               **{k:flow[k] for k in ('input_values','input_undefined_paths') if k in flow}}
                        if not declared:
                            violations.append({'kind':kind,'item':used['capability'],
                                'semantic_ref':interface_symbols[flow['symbol']], 'reason':reason,
                                'proof':proof})
                            continue
                        semantic_ref=identities.get(used.get('identity'))
                        if semantic_ref in declared:
                            declaration=capability_declarations[semantic_ref]
                            covered.add('capability.'+semantic_ref)
                            capability_proofs.append({**proof,'semantic_ref':semantic_ref,'role':kind,
                                'declared_identity':declaration['source' if kind=='observation' else 'target']})
                        # An unbound actual identity may denote a semantic
                        # capability by another representation. Do not infer
                        # a contradiction, nor count it as covered.
            def accounted(flow):
                if flow.get('external_result_observed') or flow.get('unresolved_external_control'):
                    return False
                for entries,declared in (('observations',observations),('actions',actions)):
                    if any((flow['module'] in public_paths and not mapped_root(flow))
                           or identities.get(used.get('identity')) not in declared
                           for used in flow[entries]):
                        return False
                return True
            # Only complete unconstrained exact flows or conservative
            # all-path bounds can close actual usage. Finite legal rows
            # alone cannot exclude other inputs or an external result.
            if (complete_roots and set(identities.values())==capability_refs
                    and all(accounted(f) for f in closure_flows)
                    and (not analysis or analysis.get('status')!='passed')):
                analysis={'contract':TYPED_DATA_CONTRACT,'status':'passed',
                          'proof_method':('conservative-ordinary-paths/v1' if len(closure_flows)!=len(flows)
                                          else 'complete-direct-callable-flows/v1'),
                          'scope':'all selected runtime callable roots, ordinary data and unmodified standard intrinsics',
                          'source_sha256':discovery['source_sha256'],
                          'analyzed_source_files':sorted(actual),'compiler':discovery['compiler'],
                          'export_candidates':[{'symbol':e['symbol'],'path':e['module'],
                                                'line':e['declaration']['line'],'column':e['declaration']['column']}
                                               for e in roots]}
            # A literal record can refute only the explicitly mapped provide
            # operation. Never infer a PI from a language export, DTO, or
            # projected test result, or infer general interface coverage.
            # Every exact input partition contributes its full set of
            # return alternatives. Positive coverage requires every record
            # in every complete partition; a single contradiction is local.
            records=[]
            expected_records={}
            incomplete_records=set()
            for row in [f for f in flows if f['symbol'] not in flow_inputs]+finite_rows:
                if not mapped_root(row):continue
                symbol=row['symbol']
                alternatives=row.get('return_records',[])
                if not alternatives or not row.get('return_records_complete'):
                    incomplete_records.add(symbol)
                expected_records[symbol]=expected_records.get(symbol,0)+len(alternatives)
                records.extend({**row,**record,'method':'direct-return-record/v1'}
                               for record in alternatives)
            for record in records:
                symbol = record['symbol']
                if (symbol not in mapped_records or record['method'] != 'direct-return-record/v1'
                        or not mapped_root(record)):
                    continue
                matching = [e for e in public_roots if e['symbol'] == symbol]
                if (record['module'] not in actual or len(matching) != 1 or
                        matching[0].get('function_id') != record['function_id'] or
                        matching[0]['module'] != record['module']):
                    continue
                pi_id, op, mapping, fields, overrides = mapped_records[symbol]
                if record.get('carrier')!=carriers.get(symbol):
                    incomplete_records.add(symbol)
                    continue
                input_predicates,result_predicates,unresolved=record_constraints[symbol]
                # A constrained input requires evidence of a legal execution.
                # Do not use the unrestricted fallback for an empty or unproved partition.
                if input_predicates and 'input_values' not in record:
                    incomplete_records.add(symbol)
                    continue
                returned = {f['key']: f for f in record['fields']}
                # Presence and value containment share the same exact facts
                # for positive and negative decisions. Unknown values are not
                # accepted from TypeScript annotations or samples.
                complete = set(returned) <= set(mapping)
                def refute(key, mismatch, field=None, predicate=None):
                    proof = {'method': record['method'], 'module': record['module'],
                             'symbol': symbol, 'function_id': record['function_id'], 'site': record['site'],
                             'pi': pi_id, 'operation': op, 'key': key, 'mismatch': mismatch,
                             **{k:record[k] for k in ('input_values','input_undefined_paths','control_branch','carrier','carrier_site') if k in record}}
                    if field is not None:
                        proof['field'] = field
                    if predicate is not None:
                        proof['predicate'] = predicate
                    violations.append({'kind': 'interface', 'item': key, 'semantic_ref': op,
                                       'reason': 'direct unprojected return record contradicts provided PI: ' + mismatch,
                                       'proof': proof})
                for key in sorted(set(returned) - set(mapping)):
                    refute(key, 'extra-field')
                for key, field in sorted(mapping.items()):
                    declaration = fields[field]
                    presence = overrides.get(field, declaration['presence'])
                    if key not in returned:
                        if presence in ('required', 'undefined'):
                            complete=False
                            refute(key, 'missing-field', field)
                    elif presence == 'absent':
                        complete=False
                        refute(key, 'forbidden-field', field)
                    elif 'value' in returned[key] and direct_scalar_domain(declaration['domain']):
                        value = returned[key]['value']
                        if not ordinary_exact_value(value):
                            complete=False
                            continue
                        try:
                            state, valid = semantic_types.check_presence(declaration['domain'], presence, value)
                        except semantic_types.DomainError:
                            complete=False
                            continue
                        if not valid:
                            complete=False
                            refute(key, state if presence != 'undefined' else 'forbidden-value', field)
                    else:
                        complete=False
                # Individual fields are not the whole PI state space. Check
                # all result-only predicates against the same exact raw record.
                # Mixed/unresolved cuts cannot be silently interpreted as a
                # synchronous request/response relation.
                if complete and result_predicates:
                    scoped={k:{**f,'presence':overrides.get(k,f['presence'])}
                            for k,f in fields.items()}
                    env={field:returned[key]['value'] if key in returned else semantic_types.MISSING
                         for key,field in mapping.items()}
                    for index,expr in enumerate(result_predicates,1):
                        try:
                            require(inspect_expr(expr,scoped,{})=='boolean','PI result predicate must be boolean')
                            verdict=eval_expr(expr,env,{})
                            require(type(verdict) is bool,'PI result predicate must evaluate to boolean')
                        except (ValueError,KeyError,TypeError,ArithmeticError):
                            complete=False
                            continue
                        if not verdict:
                            complete=False
                            refute('result-constraint:'+str(index),'pi-result-constraint',predicate=expr)
                if unresolved:
                    complete=False
                # Positive coverage requires complete declared callable scope;
                # a second candidate with no proved boundary cannot stand in
                # for the mapped operation. Negative evidence remains local.
                if complete and set(interface_symbols)=={e['symbol'] for e in public_roots}:
                    counts=record_coverage.setdefault(op,{})
                    counts[symbol]=counts.get(symbol,0)+1
                    record_proofs.append({'method':record['method'],'module':record['module'],
                                          'symbol':symbol,'function_id':record['function_id'],
                                          'site':record['site'],'pi':pi_id,'operation':op,
                                          'fields':record['fields'],
                                          **{k:record[k] for k in ('input_values','input_undefined_paths','control_branch','carrier','carrier_site') if k in record}})
            for op,counts in record_coverage.items():
                symbols={s for s,target in interface_symbols.items() if target==op}
                if (set(counts)==symbols and all(
                        s not in incomplete_records and counts[s]==expected_records.get(s,0) and
                        (s not in flow_inputs or s in complete_finite) for s in symbols)):
                    covered.add('interface.'+op)
    if violations:
        covered.clear()
    if not violations and analysis and analysis['status'] == 'passed':
        covered.add('capability.closed-set')
    # Existing exact pure-module profiles prove their bounded capability set,
    # not PI field types, operation semantics, or actual peer correspondence.
    # No lexical match can yield individual interface/capability coverage.
    status = 'blocked' if violations else ('passed' if covered else 'inconclusive')
    return {
        'schema': 'cat-typescript-conformance-evidence/v1',
        'status': status,
        'violations': violations,
        'incomplete': incomplete,
        'checks': checks,
        'diagnostics': diagnostics,
        'detected_capabilities': detected,
        'source_files': [str(x.relative_to(repo)) for x in sources],
        'public_exports': sorted(observed_exports),
        'covered_obligation_ids': sorted(covered),
        'interface_record_proofs': [p for p in record_proofs if 'interface.'+p['operation'] in covered],
        'capability_identity_proofs': [p for p in capability_proofs if 'capability.'+p['semantic_ref'] in covered],
        # Only the actual bounded contradiction above can refute closure;
        # lexical candidates and malformed bindings do not prove a violation.
        'refuted_obligation_ids': sorted({
            'capability.closed-set' if v['kind'] in ('observation', 'action') else 'interface.' + v['semantic_ref']
            for v in violations if v.get('proof', {}).get('method') in
            ('direct-return-identity/v1', 'direct-network-invocation/v1', 'direct-return-record/v1',
             'resolved-control-dependency/v1')}),
        **({'capability_analysis': analysis} if analysis is not None else {}),
        **({'source_discovery': discovery} if discovery is not None else {}),
        **({'raw_callable_connections':connections} if connections else {}),
    }


def module_surface(payload, binding, sources, repository):
    """One explicitly selected stateless module. Actual delivery needs the runner too."""
    boundary=binding['module_boundary']
    if not isinstance(boundary,dict) or set(boundary)!={'entry','peer'}:
        return
    entry=boundary['entry']
    if (not isinstance(entry,str) or binding.get('public_entrypoints')!=[entry]
            or binding.get('capability_analysis')!=TYPED_DATA_CONTRACT
            or len(sources['pis'])!=1 or len(binding.get('interface_symbols',{}))!=1):
        return
    _,process=read_artifact(sources['process'],'process',False)
    owner,pi=read_artifact(sources['pis'][0],'pi',False)
    peer=pi['boundary']['peer']
    if (not process['closed_world'] or process['state_fields'] or process['interfaces']!=[owner['id']]
            or len(process['triggers'])!=1 or process['triggers'][0]['origin']!=owner['id']
            or pi['process']!=process['process'] or pi['boundary']['direction']!='bidirectional'
            or peer_binding.match_operation([peer],peer,boundary['peer'])!='static'):
        return
    symbol,provide=next(iter(binding['interface_symbols'].items()))
    discovery=payload['source_discovery']
    roots=[e for e in discovery['exports'] if e['module']==entry]
    # A module is the whole declared external surface only by explicit opt-in.
    # Helper modules do not become API. Do not count type-only declarations.
    if not roots or not all(e.get('function_id') for e in roots):
        return
    if {e['symbol'] for e in roots}!={symbol}:
        payload['refuted_obligation_ids']=sorted(set(payload['refuted_obligation_ids'])|{'interface-set.closed'})
        payload['violations'].append({'kind':'module-export-set','entry':entry,
                                      'actual':sorted(e['symbol'] for e in roots),'expected':[symbol]})
        payload['status']='blocked'
        return
    connections=payload.get('raw_callable_connections',[])
    if len(connections)!=1 or payload['status']!='passed':
        return
    connection=connections[0]
    accept=connection['accept_operation']
    trigger=process['triggers'][0]['id']
    if (connection['module']!=entry or connection['symbol']!=symbol or 'return_carrier' in connection
            or len(pi['operations'])!=2 or any(op.get('trigger') not in (None,trigger) for op in pi['operations'])
            or {op['id'] for op in pi['operations']}!={accept,provide}
            or not {'interface.'+provide,'capability.closed-set'}<=set(payload['covered_obligation_ids'])):
        return
    inputs=finite_callable_inputs(binding,process,[(owner,pi)],binding['interface_symbols']).get(symbol)
    if not inputs or inputs['undefined_paths']:
        return
    payload['module_surface']={'repository':repository['name'],'peer':peer,
        'source_sha256':discovery['source_sha256'][entry],'cases':inputs['cases'],**connection}


def inspect_work(wpath, work, repo, binding_path, *, repository, technologies, sources):
    # Preserve the existing inspector and its independent CLI boundary.
    from catlib.common import require as work_require, scope_file_sets, sha
    repo=Path(repo).resolve()
    binding=json.loads(Path(binding_path).read_text(encoding='utf-8'))
    work_require(binding.get('schema')=='cat-typescript-conformance-binding/v1',
            'wrong TypeScript conformance binding schema')
    # Work selectors are permissions over actual files, not literal names of
    # the inspector's selectors. Reuse the Guard inventory, including ignored
    # matching files. Empty selectors and linked files cannot close the scope.
    def inventory():
        sets=scope_file_sets(repo,repository.get('production_paths',[]))
        files=set().union(*sets.values()) if sets else set()
        complete=bool(sets) and all(sets.values()) and all(p.resolve()==p for p in files)
        return {p.relative_to(repo).as_posix() for p in files},complete
    production,inventory_complete=inventory()
    other_scope=any(r['name']!=repository['name'] and
                    (r.get('production_paths') or r.get('allowed_paths'))
                    for r in work.get('repositories',[]))
    if binding.get('capability_analysis')==TYPED_DATA_CONTRACT:
        selected={p.relative_to(repo).as_posix()
                  for p in files_for(repo,binding.get('source_globs',['src/**/*.ts','src/**/*.tsx']))}
        work_require(bool(selected) and selected<=production,
                     'typed data proof requires inspected files inside Work production scope')
    pis=sources['pis']
    argv=[sys.executable,str(Path(__file__).resolve()),'--repo',str(repo),
          '--binding',str(binding_path),'--process',sources['process'],'--pi',pis[0]]
    for pi in pis[1:]:
        argv+=['--pi-extra',pi]
    p=subprocess.run(argv,cwd=PACKAGE,text=True,capture_output=True,timeout=60,check=False)
    payload=None
    raw=(p.stdout or p.stderr).strip()
    if raw:
        try:
            payload=json.loads(raw)
        except ValueError:
            payload={'status':'inconclusive','error':raw[-1600:]}
    if not isinstance(payload,dict):
        payload={'status':'inconclusive','error':'technology inspector produced no structured result'}
    # A scope change while the inspector ran invalidates the positive proof.
    # Hashes are also checked by the common Gate; check the inventory here.
    current,current_complete=inventory()
    scope_complete=inventory_complete and current_complete and production==current and not other_scope
    def covers_scope(inspected,hashes,*,exact=False):
        return (scope_complete and isinstance(hashes,dict) and
                (production==inspected if exact else production<=inspected) and
                inspected<=set(hashes) and
                all((repo/path).is_file() and sha((repo/path).read_bytes())==hashes[path]
                    for path in inspected))
    if 'capability.closed-set' in payload.get('covered_obligation_ids',[]):
        # A local proof is useful, but it is not evidence for production
        # files or repositories outside its inspected inventory. Both existing
        # bounded profiles distinguish runtime analysis from hashed type
        # dependencies: hashing an imported type file does not inspect its
        # runtime declarations or independently reachable entrypoints.
        proof=payload.get('capability_analysis',{})
        hashes=proof.get('source_sha256',{})
        analyzed=set(proof.get('analyzed_source_files',[]))
        complete=covers_scope(analyzed,hashes)
        if not complete:
            # A local closure can discharge a proved delegation, never the
            # whole Work in isolation. Bind every remaining production byte.
            discovery=payload.get('source_discovery',{})
            if (scope_complete and len(analyzed)==1 and analyzed<production
                    and proof.get('status')=='passed' and proof.get('contract')==TYPED_DATA_CONTRACT
                    and set(discovery.get('source_files',[]))==analyzed and analyzed<=set(hashes)
                    and proof.get('compiler',{}).get('sha256') and all(
                        hashes[path]==discovery['source_sha256'].get(path)==sha((repo/path).read_bytes())
                        for path in analyzed)
                    and discovery.get('exports') and all(e.get('function_id') for e in discovery['exports'])):
                module=next(iter(analyzed))
                payload['local_capabilities']={
                    'module':module,'source_sha256':hashes[module],
                    'symbols':sorted(e['symbol'] for e in discovery['exports']),
                    'compiler_sha256':proof['compiler']['sha256']}
                payload['production_sha256']={p:sha((repo/p).read_bytes()) for p in sorted(production)}
            payload['covered_obligation_ids']=[x for x in payload['covered_obligation_ids']
                                              if x!='capability.closed-set']
            if payload['status']=='passed' and not payload['covered_obligation_ids']:
                payload['status']='inconclusive'
            payload.setdefault('incomplete',[]).append(
                'bounded capability proof does not cover the declared Work production scope')
    if payload.get('interface_record_proofs') or payload.get('capability_identity_proofs'):
        discovery=payload.get('source_discovery',{})
        inspected=set(discovery.get('source_files',[]))
        complete=covers_scope(inspected,discovery.get('source_sha256',{}),exact=True)
        if not complete:
            removed=({'interface.'+p['operation'] for p in payload.get('interface_record_proofs',[])}
                     | {'capability.'+p['semantic_ref'] for p in payload.get('capability_identity_proofs',[])})
            payload['covered_obligation_ids']=[x for x in payload['covered_obligation_ids'] if x not in removed]
            payload['interface_record_proofs']=[]
            payload['capability_identity_proofs']=[]
            if payload['status']=='passed' and not payload['covered_obligation_ids']:
                payload['status']='inconclusive'
            payload.setdefault('incomplete',[]).append('interface/capability identity proof does not cover the declared Work production scope')
    if 'module_boundary' in binding:
        discovery=payload.get('source_discovery',{})
        if (discovery.get('status')=='candidate' and
                covers_scope(set(discovery['source_files']),discovery['source_sha256'],exact=True)):
            module_surface(payload,binding,sources,repository)
    # Export already measured dependency hashes to the common Gate. Both
    # bounded proof and actual-project discovery may contribute; disagreement
    # is an input change, not an invitation to replace the older digest.
    observed={}
    for evidence in (payload.get('capability_analysis'),payload.get('source_discovery')):
        if not isinstance(evidence,dict):
            continue
        inputs=dict(evidence.get('source_sha256',{}))
        if evidence.get('compiler',{}).get('sha256'):
            inputs['node_modules/typescript/lib/typescript.js']=evidence['compiler']['sha256']
        for path,digest in inputs.items():
            work_require(path not in observed or observed[path]==digest,
                         'TypeScript observed input changed between analyses: '+path)
            observed[path]=digest
    if observed:
        payload['observed_input_sha256']=observed
    return [{'technology':'TypeScript',**payload}]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--repo', required=True)
    ap.add_argument('--binding', required=True)
    ap.add_argument('--process', required=True)
    ap.add_argument('--pi', required=True)
    ap.add_argument('--pi-extra', action='append', default=[])
    args = ap.parse_args(argv)
    try:
        result = inspect(args.repo, args.binding, args.process, args.pi,args.pi_extra)
        print(json.dumps(result, ensure_ascii=True, sort_keys=True))
        return 0 if result['status'] == 'passed' else (3 if result['status'] == 'inconclusive' else 2)
    except (Blocked, OSError, ValueError, KeyError, json.JSONDecodeError) as exc:
        print(json.dumps({'status': 'blocked', 'error': str(exc)}, ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
