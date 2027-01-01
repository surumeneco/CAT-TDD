"""Resolve Work-owned destinations and a stable, Work-bound Git comparison."""
import fnmatch
import os
from pathlib import Path, PurePath, PureWindowsPath
import re

import cat_room
from catlib.common import require, read_json, scope_patterns, sha, git_file_names
from catlib.work import resolve_dir, under, workspace_root


def exact(root, name):
    """Canonical portable spelling only. Never follow links or alternate streams."""
    require(isinstance(name, str) and name and '\\' not in name and ':' not in name
            and not PureWindowsPath(name).drive and not name.startswith('/')
            and all(p not in ('', '.', '..') and not p.endswith(('.', ' '))
                    and p.lower() not in ('.git', '.cat-flow') and not PureWindowsPath(p).is_reserved()
                    for p in name.split('/')), f'invalid edit path: {name}')
    path = cat_room.plain(root / name)
    require(not path.exists() or (path.is_file() and path.stat().st_nlink == 1),
            f'expected an unlinked file: {name}')
    return path


def comparison(root, wp, work, entry, repo, branch, head):
    """Do not infer a transfer from a moved branch or the current checkout."""
    ref = entry.get('base_ref')
    registered = None
    if repo.parent.parent == root and re.fullmatch('Room[1-9][0-9]*', repo.parent.name, re.I):
        origin = root / 'Room0' / repo.name
        rows = cat_room.registrations(origin)
        admin = cat_room.admin_dir(origin, repo, branch, rows)
        if not (admin / 'cat-room.json').exists():
            # Legacy checkouts are observable, but never admitted for writing.
            return dict(base_ref=ref, base_commit=cat_room.git(repo,'rev-parse','--verify',
                        '--end-of-options',(ref or 'HEAD')+'^{commit}'), registered=False)
        registered = True
        owner = cat_room.read_owner(admin / 'cat-room.json')
        require(owner['work'] == work['id'] and owner['repo'] == entry['name']
                and owner['branch'] == branch and rows[repo]['HEAD'] == head
                and (not ref or ref == owner['base']), f'Room ownership changed: {repo}')
        ref = owner['base']
        base = owner.get('base_commit')
        require(base, 'unbound Room base: verify original SHA and reacquire before writing')
    else:
        # Outside a numbered Room, reuse the first Guard's resolved baseline.
        # Never turn a later HEAD or an advanced ref into an implicit transfer.
        pins = set()
        for path in (wp.parent.resolve()/'.cat-flow/guards').glob('*.json'):
            previous = read_json(cat_room.plain(path))
            if previous.get('work_id') != work['id']:
                continue
            for row in previous.get('git', []):
                if row['name'] == entry['name'] and row.get('base_commit'):
                    require(row['base_ref'] == ref and Path(row['path']) == repo,
                            'Work base or worktree changed; verify the original comparison point')
                    pins.add(row.get('original_base',row['base_commit']))
        require(len(pins) <= 1, 'conflicting Git baselines for this Work')
        base = pins.pop() if pins else cat_room.git(repo, 'rev-parse', '--verify',
                                                   '--end-of-options', (ref or 'HEAD') + '^{commit}')
    require(isinstance(base, str) and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', base),
            'invalid base commit')
    result = dict(base_ref=ref, base_commit=base, registered=registered)
    if entry.get('handoff_ref') is not None:
        path = exact(root, entry['handoff_ref'])
        require(path.is_relative_to(root/'Docs/Decisions'), 'expected a protected handoff decision')
        decision = read_json(path)
        require(isinstance(decision, dict) and decision.get('approved') is True
                and decision.get('repo') == entry['name'] and decision.get('work') == work['id']
                and decision.get('base') == base and isinstance(decision.get('commit'), str)
                and re.fullmatch('[0-9a-f]{40}|[0-9a-f]{64}', decision['commit']),
                'unverified handoff decision for this Work and base')
        cat_room.git(repo, 'merge-base', '--is-ancestor', base, decision['commit'])
        result.update(original_base=base, base_commit=decision['commit'],
                      handoff_sha256=sha(path.read_bytes()))
    cat_room.git(repo, 'merge-base', '--is-ancestor', result['base_commit'], head)
    return result


def diff_names(repo, base, *flags):
    # Keep both sides of moves, whitespace, newlines and non-ASCII names.
    return {p for p in cat_room.git(repo, 'diff', '--no-renames', '--name-only', '-z',
                                    *flags, base, '--').split('\0') if p}


AREAS = {
    'CAT/Draft': ('Lifecycle/CAT/Draft',),
    'CAT/Candidates': ('Lifecycle/CAT/Candidates',),
    'Review': ('Lifecycle/CAT/Reviews', 'Lifecycle/TDD/Results', 'Lifecycle/Reviews'),
    'REF/Scopes': ('Lifecycle/REF/Scopes',),
    'Lifecycle/Tasks': ('Lifecycle/Tasks/New',),
    'Lifecycle/Works': ('Lifecycle/Works/New',),
}


def destinations(root, work, permissions):
    areas = [area for token in permissions['write'] for area in AREAS.get(token, ())]
    if not areas:
        return []
    names = work.get('workspace_outputs')
    if names is None:
        names = [area + '/' + work['id'] + '.md' for area in areas if not area.endswith('/New')]
    allowed = []
    for name in names:
        target = exact(root, name)
        for area in areas:
            if not name.startswith(area + '/'):
                continue
            require(not any(c in name for c in '*?['), 'expected exact workspace_outputs')
            if area.endswith('/New'):
                rel = target.relative_to(root / area)
                kind = 'Work' if '/Works/' in area else 'Task'
                require(len(rel.parts) == 2 and rel.name in (kind+'.md',kind.lower()+'.json')
                        and rel.parts[0] != work['id'], 'expected a new child manifest')
            else:
                require(target.suffix == '.md', f'expected Markdown artifact: {name}')
            allowed.append(name)
    require(allowed, 'declare workspace_outputs for this stage (new child manifests for intake)')
    return sorted(set(allowed))


def production_allowed(root, entry, name, known):
    def matches(*keys):
        patterns = [p for k in keys for p in entry.get(k, [])]
        return any(fnmatch.fnmatchcase(name, pat) for pat in scope_patterns(root, patterns, known))
    return (not any(part.lower() in ('.git','.cat-flow','.cat-system') for part in Path(name).parts)
            and matches('allowed_paths') and matches('production_paths')
            and not matches('test_paths','test_support_paths'))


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
