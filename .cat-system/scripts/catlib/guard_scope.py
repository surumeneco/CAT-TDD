"""Resolve Work-owned destinations and a stable, Work-bound Git comparison."""
import fnmatch
from pathlib import Path, PureWindowsPath
import re

import cat_room
from catlib.common import require, read_json, scope_patterns, sha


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
