#!/usr/bin/env python3
"""Allocate and release numbered Git worktrees for a Lifecycle Work."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
from copy import deepcopy
import fnmatch
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from catlib.common import Blocked, json_bytes, read_json, require
from catlib.work import work_file, _split_md_row


def git(repo, *args):
    run = subprocess.run(['git', '-C', str(repo), *args], capture_output=True, timeout=60)
    if run.returncode == 1 and args[:2] == ('merge-base', '--is-ancestor'):
        raise Blocked(f'{args[2]} is not retained by {args[3]} in {repo}')
    require(run.returncode == 0, f'git {args[0]} at {repo}: {os.fsdecode(run.stderr).strip()[:400]}')
    return os.fsdecode(run.stdout).rstrip('\r\n')


def plain(path):
    """Never follow a redirected Room or Lifecycle directory."""
    require(path.resolve() == path and not path.is_symlink(), f'indirect path: {path}')
    return path


@contextmanager
def workspace_lock(root):
    # Stable inode, process-owned lock. A crash must not leave a stale lease.
    folder = plain(root / '.cat-flow')
    folder.mkdir(exist_ok=True)
    with plain(folder / 'rooms.lock').open('a+b') as handle:
        if os.name == 'nt':
            import msvcrt
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def registrations(origin):
    rows = {}
    for block in git(origin, 'worktree', 'list', '--porcelain', '-z').split('\0\0'):
        if not block:
            continue
        row = {}
        for field in block.split('\0'):
            key, _, value = field.partition(' ')
            row[key] = value
        rows[Path(row['worktree'])] = row
    require(origin in rows, f'missing Room0 registration: {origin}')
    return rows


def work_paths(root, wp, work, repo, releasing):
    """Include reserved paths even when their checkout has gone missing."""
    used = {}
    for state in ('New', 'InProgress', 'Blocked', 'Completed', 'Cancelled'):
        parent = plain(root / 'Lifecycle/Works' / state)
        if not parent.exists():
            continue
        for folder in parent.iterdir():
            if not plain(folder).is_dir():
                continue
            files = [plain(p) for p in folder.iterdir() if p.name.lower() in ('work.md', 'work.json')]
            if not files:
                continue
            require(len(files) == 1, f'ambiguous Work: {folder}')
            other = files[0]
            data = work if other == wp else work_file(other)[1]
            require(other == wp or data['id'] != work['id'], f'duplicate Work id: {other}')
            if releasing and other != wp:
                reason = evidence_blocker(other, data, None, releasing)
                require(not reason, reason)
            for entry in data['repositories']:
                if other != wp or entry['name'] != repo:
                    used[(folder / entry['path']).resolve()] = other
    return used


def referenced(target, used):
    return next((wp for path, wp in used.items()
                 if path.is_relative_to(target) or target.is_relative_to(path)), None)


def free_path(root, name, registrations, used, wp):
    # Prefer existing Rooms, including one shared with other repositories.
    require(not any(root.is_relative_to(p) for p in used), 'Work claims the whole workspace')
    preferred = {p.parent for p, owner in used.items() if owner == wp}
    numbers = (int(p.name[4:]) for p in root.iterdir()
               if re.fullmatch(r'Room[1-9][0-9]*', p.name))
    for n in sorted(numbers, key=lambda n: (root / f'Room{n}' not in preferred, n)):
        room = root / f'Room{n}'
        if room.is_dir() and room.resolve() == room:
            path = room / name
            if not os.path.lexists(path) and path not in registrations and not referenced(path, used):
                return path
    number = 1
    while True:
        path = root / f'Room{number}' / name
        if not os.path.lexists(path.parent) and path not in registrations and not referenced(path, used):
            return path
        number += 1


def markdown_path(raw, index, path):
    # Keep comments, layout, other rows, quoting, BOM and line endings intact.
    lines = raw.decode('utf-8').splitlines(keepends=True)
    start = next(i for i, line in enumerate(lines)
                 if line.rstrip() in ('## Repositories', '## リポジトリ'))
    rows = [i for i in range(start + 1, len(lines)) if lines[i].lstrip().startswith('|')]
    header = _split_md_row(lines[rows[0]])
    column = next(i for i, key in enumerate(header) if key in ('Path', 'path', 'パス'))
    pos = rows[index + 2]
    cells = re.split(r'(?<!\\)\|', lines[pos])
    slot = cells[column + 1]
    cells[column + 1] = slot.replace(slot.strip(), path.replace('|', r'\|'), 1)
    lines[pos] = '|'.join(cells)
    return ''.join(lines).encode('utf-8')


def replace_work(wp, raw, content, expected):
    with tempfile.NamedTemporaryFile(dir=wp.parent, suffix=wp.suffix, delete=False) as tmp:
        candidate = Path(tmp.name)
    try:
        candidate.write_bytes(content)
        require(work_file(candidate)[1] == expected, 'Work round trip changed other fields')
        candidate.chmod(wp.stat().st_mode)
        require(wp.read_bytes() == raw, f'Work changed during Room operation: {wp}')
        os.replace(candidate, wp)
    finally:
        candidate.unlink(missing_ok=True)


def publish(wp, raw, work, entry, new_path):
    updated = deepcopy(work)
    index = work['repositories'].index(entry)
    updated['repositories'][index]['path'] = new_path
    content = (json_bytes(updated) if wp.suffix.lower() == '.json'
               else markdown_path(raw, index, new_path))
    replace_work(wp, raw, content, updated)
    return content


def evidence_blocker(wp, work, entry, path):
    # Changing a Work invalidates receipts bound to the exact manifest.
    # Check declarations as well as observations stored by the runtime.
    # Other Works have their own aliases and hashes. Only physical references
    # to this particular checkout block release across Work boundaries.
    repo = '@repo:' + entry['name'] if entry else None
    relative = os.path.normcase(str(path.relative_to(path.parent.parent))).replace('\\', '/')

    def depends(value, bind_alias=True):
        if isinstance(value, str):
            normal = os.path.normcase(value).replace('\\', '/')
            return ((bind_alias and repo and (value == repo or value.startswith(repo + '/'))) or
                    ('/' + relative + '/') in ('/' + normal + '/'))
        if isinstance(value, dict):
            return ((entry and 'manifest_sha256' in value) or
                    any(depends(v, bind_alias) for v in value.values()))
        if isinstance(value, list):
            return any(depends(v, bind_alias) for v in value)
        return False

    # Check cwd and compiler destinations follow the Work by design.
    # Recorded observations and explicit evidence must keep their identity.
    for key, value in work.items():
        if key != 'repositories' and depends(value, key not in ('checks', 'compilation')):
            return f'{key} depends on {path} in {wp}'
    runtime = plain(wp.parent / '.cat-flow')
    if runtime.exists():
        for src in runtime.rglob('*.json'):
            data = read_json(plain(src))
            if depends(data) or (entry and src.parent.name == 'guards' and
                                 (not isinstance(data, dict) or data.get('verdict') != 'passed')):
                return f'path, manifest or unfinished guard required by {src}'
    return None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='action', required=True)
    for action in ('acquire', 'status', 'release'):
        sub = subs.add_parser(action)
        sub.add_argument('--work', required=True, type=Path)
        sub.add_argument('--repo', required=True)
        if action == 'acquire':
            sub.add_argument('--branch', required=True)
            sub.add_argument('--base')
        else:
            sub.add_argument('--saved-ref')
    args = parser.parse_args(argv)
    try:
        wp = Path(os.path.abspath(args.work))
        require(len(wp.parents) >= 5 and wp.name.lower() in ('work.md', 'work.json')
                and wp.parents[2].name == 'Works' and wp.parents[3].name == 'Lifecycle',
                'expected Lifecycle/Works/<state>/<id>/Work.md or work.json')
        root = wp.parents[4]
        plain(wp)
        with workspace_lock(root):
            result = manage(root, wp, args)
        print(json.dumps({'status': 'passed', **result}))
        return 0
    except (Blocked, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({'status': 'blocked', 'work': str(args.work), 'repo': args.repo,
                          'error': str(exc)}), file=sys.stderr)
        return 2


def admin_dir(origin, target, branch, rows):
    """Bind an allocation to Git's actual worktree, never just a reused path."""
    row = rows.get(target)
    require(row and row.get('branch') == 'refs/heads/' + branch and
            not {'prunable', 'locked'} & row.keys(), f'busy or mismatched registration: {target}')
    require(plain(target / '.git').is_file(), f'not a linked worktree: {target}')
    admin = plain(Path(git(target, 'rev-parse', '--absolute-git-dir')))
    require(admin.parent == origin / '.git/worktrees' and
            Path(plain(admin / 'gitdir').read_text(encoding='utf-8').rstrip('\r\n')) == target / '.git' and
            Path(git(target, 'rev-parse', '--show-toplevel')) == target and
            git(target, 'symbolic-ref', 'HEAD') == row['branch'],
            f'worktree or branch changed: {target}')
    return admin


def read_owner(marker):
    owner = read_json(plain(marker))
    require(isinstance(owner, dict) and all(isinstance(owner.get(key), str) and owner[key]
            for key in ('work', 'repo', 'branch', 'base', 'original')), f'invalid ownership: {marker}')
    return owner


def pending_checkout(origin, work_id, name, rows):
    """Recover a Git registration left across an interrupted Work write."""
    found = None
    folder = plain(origin / '.git/worktrees')
    for marker in folder.glob('*/cat-room.json'):
        owner = read_owner(marker)
        if owner['work'] != work_id or owner['repo'] != name:
            continue
        target = Path(plain(marker.parent / 'gitdir').read_text(encoding='utf-8').rstrip('\r\n')).parent
        require(found is None and admin_dir(origin, target, owner['branch'], rows) == marker.parent,
                f'ambiguous ownership: {marker}')
        found = target
    return found


def acquire(root, wp, raw, work, entry, path, origin, rows, used, args):
    branch = args.branch
    pattern = entry.get('branch_pattern') or '*'
    require(not branch.startswith('-') and git(origin, 'check-ref-format', '--branch', branch) == branch
            and isinstance(pattern, str) and fnmatch.fnmatchcase(branch, pattern),
            'invalid branch or outside Work branch pattern')
    base = args.base or entry.get('base_ref')
    require(isinstance(base, str) and base, 'specify --base or declare the Work base ref')
    require(not entry.get('base_ref') or entry['base_ref'] == base,
            'Room base must match Work base_ref')
    matches = [p for p, row in rows.items() if row.get('branch') == 'refs/heads/' + branch]
    require(len(matches) <= 1, 'multiple Git registrations for branch')
    target = matches[0] if matches else free_path(root, origin.name, rows, used, wp)
    require(target.parent.parent == root and target.name == origin.name
            and re.fullmatch(r'Room[1-9][0-9]*', target.parent.name)
            and path in (origin, target), f'Work or branch already allocated elsewhere: {target}')
    plain(target)
    other = referenced(target, used)
    require(not other, f'occupied by {other}: {target}')
    if path == origin:
        reason = evidence_blocker(wp, work, entry, origin)
        require(not reason, reason)
    if not matches:
        require(path == origin, f'Work has a missing or different registration: {path}')
        start = git(origin, 'rev-parse', '--verify', '--end-of-options', base + '^{commit}')
        existing = git(origin, 'branch', '--list', '--format=%(refname)', branch)
        if existing:
            require(existing == 'refs/heads/' + branch, 'ambiguous branch')
            git(origin, 'merge-base', '--is-ancestor', start, existing)
        target.parent.mkdir(exist_ok=True)
        require(not os.path.lexists(target), f'occupied: {target}')
        try:
            if existing:
                git(origin, 'worktree', 'add', '--no-guess-remote', str(target), branch)
            else:
                git(origin, 'worktree', 'add', '-b', branch, str(target), start)
        except (Blocked, OSError, subprocess.TimeoutExpired):
            if not any(target.parent.iterdir()) and target not in registrations(origin):
                target.parent.rmdir()
            raise
        rows = registrations(origin)
    admin = admin_dir(origin, target, branch, rows)
    marker = plain(admin / 'cat-room.json')
    # This ownership check lives only as long as the Git registration. In
    # particular an interrupted manifest write can be resumed, not reallocated.
    if not matches:
        with marker.open('xb') as handle:
            handle.write(json_bytes(dict(work=work['id'], repo=args.repo, branch=branch,
                                         base=base, base_commit=start, original=entry['path'])))
    owner = read_owner(marker)
    require(owner['work'] == work['id'] and owner['repo'] == args.repo
            and owner['branch'] == branch and owner['base'] == base,
            f'different Work, ref or repository owns {target}')
    if path == origin:
        require(owner['original'] == entry['path'], 'original Work path changed')
        publish(wp, raw, work, entry, Path(os.path.relpath(target, wp.parent)).as_posix())
    return {'path': str(target), 'branch': branch, 'head': rows[target]['HEAD'],
            'base_commit': owner.get('base_commit'),
            'created': not matches}


def release_check(wp, work, entry, target, origin, rows, used, saved_ref):
    require(wp.parents[1].name in ('Completed', 'Cancelled'), 'Work is not terminal')
    other = referenced(target, used)
    require(not other, f'still in use by {other}')
    row = rows.get(target)
    require(row and row.get('branch', '').startswith('refs/heads/'), 'unregistered or detached checkout')
    branch = row['branch'][len('refs/heads/'):]
    admin = admin_dir(origin, target, branch, rows)
    owner = read_owner(admin / 'cat-room.json')
    require(owner['work'] == work['id'] and owner['repo'] == entry['name'] and
            owner['branch'] == branch and (wp.parent / owner['original']).resolve() == origin,
            'worktree ownership changed')
    require(not any((admin / name).exists() for name in (
        'MERGE_HEAD', 'CHERRY_PICK_HEAD', 'REVERT_HEAD', 'rebase-merge', 'rebase-apply',
        'sequencer', 'BISECT_START', 'index.lock')), 'Git operation in progress')
    reason = evidence_blocker(wp, work, entry, target)
    require(not reason, reason)
    head = git(target, 'rev-parse', 'HEAD')
    require(head == row['HEAD'] == git(origin, 'rev-parse', '--verify', row['branch']),
            'HEAD is not retained on the expected branch')
    if saved_ref:
        saved = git(origin, 'rev-parse', '--verify', '--end-of-options', saved_ref + '^{commit}')
        git(origin, 'merge-base', '--is-ancestor', head, saved)
    require(all(item.startswith('H ') for item in git(target, 'ls-files', '-v', '-z').split('\0') if item),
            'unverified, skip-worktree or assume-unchanged files')
    require_clean(target)
    return owner['original']


def require_clean(target):
    require(not git(target, 'status', '--porcelain=v1', '--untracked-files=all', '--ignored',
                    '--ignore-submodules=none'), f'tracked, untracked or ignored changes: {target}')


def manage(root, wp, args):
    raw = wp.read_bytes()
    _, work = work_file(wp)
    entry = next((r for r in work['repositories'] if r['name'] == args.repo), None)
    require(entry, 'repository not declared in Work')
    path = plain(Path(os.path.abspath(wp.parent / entry['path'])))
    require(path.parent.parent == root and re.fullmatch(r'Room(?:0|[1-9][0-9]*)', path.parent.name),
            f'expected Room0/<repo> or a numbered worktree: {path}')
    origin = plain(root / 'Room0' / path.name)
    require(plain(origin / '.git').is_dir(), f'not a Room0 Git repository: {origin}')
    require(Path(git(origin, 'rev-parse', '--absolute-git-dir')) == origin / '.git',
            'unexpected Git directory')
    rows = registrations(origin)
    if path == origin:
        pending = pending_checkout(origin, work['id'], args.repo, rows)
        if pending:
            require(pending.parent.parent == root and pending.name == origin.name and
                    re.fullmatch(r'Room[1-9][0-9]*', pending.parent.name),
                    f'unexpected checkout: {pending}')
            if args.action == 'acquire':
                require(rows[pending]['branch'] == 'refs/heads/' + args.branch,
                        f'resume the existing registration first: {pending}')
            else:
                path = pending
    result = dict(work_id=work['id'], repo=args.repo, path=str(path), state=wp.parents[1].name)
    if args.action == 'acquire':
        require(result['state'] in ('New', 'InProgress'), 'Work is not active')
        used = work_paths(root, wp, work, args.repo, None)
        return {**result, **acquire(root, wp, raw, work, entry, path, origin, rows, used, args)}
    if path == origin:
        return dict(result, allocated=False, releasable=False)
    row = rows.get(path, {})
    result.update(allocated=True, branch=row.get('branch', '').removeprefix('refs/heads/'),
                  head=row.get('HEAD'))
    try:
        used = work_paths(root, wp, work, args.repo, path)
        original = release_check(wp, work, entry, path, origin, rows, used, args.saved_ref)
    except Blocked as exc:
        if args.action == 'status':
            return dict(result, releasable=False, reason=str(exc))
        raise
    if args.action == 'status':
        return dict(result, releasable=True)
    # Test and publish the restored path while the checkout still exists.
    # A refused Git removal must not overwrite a concurrent manifest edit.
    restored = publish(wp, raw, work, entry, original)
    try:
        require(registrations(origin).get(path) == row, f'registration changed before release: {path}')
        require_clean(path)
        git(origin, 'worktree', 'remove', str(path))
    except (Blocked, OSError, subprocess.TimeoutExpired):
        if os.path.lexists(path):
            replace_work(wp, restored, raw, work)
        raise
    require(not os.path.lexists(path) and path not in registrations(origin),
            f'worktree removal incomplete: {path}')
    if not any(path.parent.iterdir()):
        path.parent.rmdir()
    return dict(result, allocated=False, released=True)


if __name__ == '__main__':
    raise SystemExit(main())
