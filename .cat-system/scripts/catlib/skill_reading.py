"""Narrow technology reading within a route. Never grant execution rights."""
from __future__ import annotations

import fnmatch
from pathlib import Path

from catlib import guard_scope, test_renderers
from catlib.common import Blocked, read_json, require, scope_patterns, sha
from catlib.work import compilation_path, resolve_dir


def _target(wpath, work, stage, ref):
    require(wpath and ref.startswith('@repo:') and '/' in ref, 'target requires @repo:name/path')
    owner, name = ref.split('/', 1)
    root = resolve_dir(wpath, work, owner)
    repo = next(r for r in work['repositories'] if r['name'] == owner[6:])
    require(name and not any(c in name for c in '\\:*?')
            and all(p not in ('', '.', '..', '.git', '.cat-flow', '.cat-system') for p in name.split('/'))
            and (root / name).resolve() == root / name, 'invalid or redirected reading target')
    if stage in ('implementation', 'refactor'):
        allowed = guard_scope.production_allowed(root, repo, name, ())
    else:
        allowed = any(fnmatch.fnmatchcase(name, rule)
                      for rule in scope_patterns(root, repo.get('allowed_paths', [])))
    require(allowed, 'reading target outside declared scope: ' + ref)
    return Path(name).name


def _docker_check(argv):
    if not argv:
        return None
    command = argv[0].replace('\\', '/').rsplit('/', 1)[-1].lower().removesuffix('.exe')
    if command == 'docker-compose' or (command == 'docker' and argv[1:2] == ['compose']):
        return 'docker-compose-patterns'
    if command == 'docker':
        if argv[1:2] == ['build'] or argv[1:3] == ['buildx', 'build']:
            return 'docker-build-strategies'
        # Unknown global options or subcommands must not hide a destructive action.
        return 'docker-destructive-guardrails'
    return None


def select(root, catalogue, work, stage, candidates, *, wpath, targets, focus, check_id):
    allowed = set(candidates)
    require(set(focus) <= allowed, 'requested technology Skill outside current Work/stage')
    reasons = {}
    outside = {}
    pending = []

    def need(skill, reason, *, mismatch=None):
        if skill in allowed:
            reasons.setdefault(skill, set()).add(reason)
        elif mismatch:
            # Report the unmet requirement without reading or enabling an installed copy.
            outside.setdefault(skill, set()).add(reason)
            if mismatch not in pending:
                pending.append(mismatch)

    def technology(name, reason, *, mismatch=None):
        mapped = catalogue['technology_skills'].get(name, [])
        if isinstance(mapped, str):
            need(mapped, reason, mismatch=mismatch)
        elif len(mapped) == 1:
            need(mapped[0], reason, mismatch=mismatch)

    for skill in focus:
        need(skill, 'operation')
    for ref in targets:
        name = _target(wpath, work, stage, ref)
        for skill, patterns in catalogue.get('technology_reading', {}).get('targets', {}).items():
            if any(fnmatch.fnmatchcase(name, pattern) for pattern in patterns):
                need(skill, ref, mismatch='target-outside-candidates')

    conf = work.get('compilation') or {}
    if allowed and wpath and conf.get('binding') and stage in (
            'tests', 'test-review', 'test-preparation', 'red', 'green', 'implementation-conformance',
            'regression'):
        try:
            binding = read_json(Path(compilation_path(wpath, work, conf, 'binding', True)))
            _, renderer = test_renderers.select(root, binding, technologies=work['technologies'])
            need(renderer['skill'], 'renderer')
        except (Blocked, OSError, ValueError):
            # Preparation may precede creation of the binding. Existing gates
            # still require a valid binding before the renderer can execute.
            pending.append('renderer-binding')
    if stage == 'implementation-conformance':
        for field, row in catalogue.get('implementation_profiles', {}).items():
            if conf.get(field):
                for tech in row['technologies']:
                    technology(tech, field)

    checks = [c for c in work.get('checks', []) if c.get('stage') == stage
              and (check_id is None or c.get('id') == check_id)]
    if check_id is not None:
        require(len(checks) == 1, 'choose a declared Check in this stage')
    # A runner-only stage such as suite-run has its own binding, no Skill selection.
    select_checks = catalogue['stages'][stage].get('include_technology_skills', False)
    if select_checks and len(checks) > 1:
        pending.append('check-id')
    elif select_checks and checks:
        check = checks[0]
        argv = check.get('argv', [])
        docker = _docker_check(argv)
        if docker:
            need(docker, check['id'], mismatch='docker-operation-outside-candidates')
            if docker == 'docker-destructive-guardrails' and 'compose' in argv[1:]:
                need('docker-compose-patterns', check['id'], mismatch='docker-operation-outside-candidates')
        if stage == 'implementation-conformance' and check['id'].startswith('browser-'):
            # The check name alone cannot establish the runner.
            technology('Playwright', check['id'])
        if argv[:3] == ['node', 'node_modules/vitest/vitest.mjs', 'run']:
            technology('Vitest', check['id'], mismatch='check-outside-candidates')
    required = []
    for name, why in sorted(reasons.items()):
        path = root / 'skills' / name / 'SKILL.md'
        required.append({'skill': name, 'reasons': sorted(why), 'path': path.relative_to(root).as_posix(),
                         'sha256': sha(path.read_bytes()) if path.is_file() else None})
    return {'adopted': sorted(set(work['technologies'])), 'candidates': sorted(allowed),
            'outside_candidates': [{'skill': name, 'reasons': sorted(why)}
                                   for name, why in sorted(outside.items())],
            'targets': list(targets), 'required': required, 'clarify': pending}
