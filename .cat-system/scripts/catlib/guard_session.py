"""Short, locked transactions for Lifecycle writes by a trusted host.

The host keeps the workspace read-only to Agents. It binds the Work and
stage outside the edit request. No subprocess, shell or user program is
accepted here. Each active Guard remembers only the final digest of exact
paths changed through this broker since its own snapshot.
"""
import json
from pathlib import Path

import cat_room
from cat_suite_manifest import atomic_write
from catlib.common import json_bytes, read_json, require, sha, Blocked
from catlib.guard_scope import exact, production_allowed


def fingerprint(path):
    cat_room.plain(path)
    if not path.exists():
        return None
    require(path.is_file() and path.stat().st_nlink == 1, f'invalid Guard input: {path}')
    return sha(path.read_bytes())


def overlaps(left, right):
    return any(a.is_relative_to(b) or b.is_relative_to(a) for a in left for b in right)


class Session:
    """Use only while holding workspace_lock; never hold it across Agent calls."""
    def __init__(self, root, path, work_id):
        self.root = root
        self.path = path
        self.key = path.relative_to(root).as_posix()
        self.work_id = work_id
        self.index = cat_room.plain(root / '.cat-flow/active-guards.json')
        self.active = read_json(self.index) if self.index.exists() else {}
        require(isinstance(self.active, dict), 'invalid Guard registry')
        for key, entry in self.active.items():
            require(fingerprint(root/key) == entry['guard_hash'],
                    f'Guard changed or moved during execution: {key}')

    def reserve(self, writes, reads, repos):
        require(self.key not in self.active, 'Guard already active')
        writes = set(writes)
        reads = set(reads)
        for other in self.active.values():
            previous = set(map(Path, other['writes']))
            inputs = set(map(Path, other['reads']))
            require(other['work'] != self.work_id and not overlaps(writes, previous | inputs)
                    and not overlaps(reads, previous), f"write conflict with {other['work']}")
        self.active[self.key] = dict(work=self.work_id, writes=sorted(map(str,writes)),
                                     reads=sorted(map(str,reads)), changes={}, repos=repos)

    def current(self):
        entry = self.active.get(self.key)
        require(entry and entry['work'] == self.work_id, 'missing or mismatched active Guard')
        return entry

    def record(self, path, before, after):
        name = path.relative_to(self.root).as_posix()
        for key, entry in self.active.items():
            if path == self.root/key:
                continue
            # A numbered checkout is absent from the parent Git inventory.
            # Its owning Guard verifies the edit against that checkout.
            if key != self.key and (self.root/'.git').exists() and any(
                    path.is_relative_to(Path(p)) for p in self.current()['repos']):
                continue
            changes = entry['changes']
            if name in changes:
                require(changes[name]['after'] == before, f'unattributed change: {name}')
                changes[name]['after'] = after
            else:
                changes[name] = dict(before=before, after=after)

    def save_guard(self, payload):
        data = json_bytes(payload)
        digest = sha(data)
        self.record(self.path, fingerprint(self.path), digest)
        self.current()['guard_hash'] = digest
        if payload['verdict'] == 'passed':
            del self.active[self.key]
        atomic_write(self.path, data)
        atomic_write(self.index, json_bytes(self.active))

    def unexpected(self, root, before, after):
        # Both ends must agree, including any intervening unmediated change.
        changes = self.current()['changes']
        bad = []
        known = set(before) | set(after)
        for name in changes:
            path = self.root/name
            if path.is_relative_to(root):
                if root == self.root and any(path.is_relative_to(Path(repo)) for repo in self.current()['repos']):
                    continue
                known.add(path.relative_to(root).as_posix())
        for name in sorted(known):
            path = root/name
            event = changes.get(path.relative_to(self.root).as_posix())
            if event:
                if (before.get(name), after.get(name)) != (event['before'],event['after']):
                    bad.append(name)
            elif before.get(name) != after.get(name):
                bad.append(name)
        return bad

    def edit(self, raw, base, work, binding, support, policy):
        require(base['verdict'] == 'pending', 'edits require a pending Guard')
        try:
            request = json.loads(raw)
        except (ValueError, UnicodeError) as exc:
            raise Blocked('expected one JSON edit') from exc
        require(isinstance(request,dict) and set(request) in ({'path','text'},{'path','find','replace'}),
                'expected text edit or literal replacement; commands are forbidden')
        name, text = request['path'], request.get('text')
        require(text is None or isinstance(text,str),'expected UTF-8 text or null')
        dest = exact(self.root, name)
        active = self.current()
        prior = base['workspace_state'].get(name)
        permitted = name in base['workspace_allowed']
        for repo, row in zip(work['repositories'],base['git']):
            root = Path(row['path'])
            if dest.is_relative_to(root):
                rel = dest.relative_to(root).as_posix()
                state = base['repo_state'][repo['name']]
                prior = state.get(rel)
                permitted = ('repo:production' in base['permissions']['write'] and
                             production_allowed(root,repo,rel,state))
                break
        if binding is not None:
            permitted = dest == binding or (dest in support and prior is None)
        require(permitted, f"{self.work_id}/{base['stage']}: write not permitted: {name}")
        if base['stage'] == 'intake':
            require(prior is None and text is not None, 'intake can only create child manifests')
        before = fingerprint(dest)
        require(before == active['changes'].get(name,{}).get('after',prior),
                f'unattributed change before edit: {name}')
        if 'find' in request:
            require(base['stage'] in policy['mechanical_edit_stages'] and not base['conditional']
                    and not name.startswith('Lifecycle/CAT/Reviews/')
                    and (name.startswith(('Lifecycle/CAT/Draft/','Lifecycle/CAT/Candidates/'))
                         or 'repo:production' in base['permissions']['write']),
                    'mechanical replacements require an owned artifact or production path')
            old, new = request['find'],request['replace']
            require(before and isinstance(old,str) and old and isinstance(new,str),
                    'literal replacement needs an existing file and a nonempty search string')
            text = dest.read_bytes().decode('utf-8')
            require(old in text,'replacement target not found')
            text = text.replace(old,new)
        data = text.encode('utf-8') if text is not None else None
        after = sha(data) if data is not None else None
        self.record(dest,before,after)
        if data is None:
            require(before is not None,'nothing to delete')
            dest.unlink()
        else:
            mode = dest.stat().st_mode if before else None
            atomic_write(dest,data)
            if mode is not None:
                dest.chmod(mode)
        atomic_write(self.index, json_bytes(self.active))
        return dict(status='passed', work_id=self.work_id,stage=base['stage'],
                    path=name, before=before, after=after)
