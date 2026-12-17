"""Exercise Room allocation against real Git repositories and Lifecycle Works."""
from contextlib import redirect_stderr
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / '.cat-system/scripts'
sys.path.insert(0, str(SCRIPTS))
from catlib.work import render_work_markdown, work_file


def git(directory, *args):
    return subprocess.check_output(['git', '-C', str(directory), *args], text=True).strip()


@unittest.skipUnless(shutil.which('git'), 'Git CLI is required')
class RoomFixture(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve() / 'CAT workspace'
        self.works = self.root / 'Lifecycle/Works'
        self.origin = self.repo('app')
        self.work = self.manifest('one')

    def repo(self, name):
        path = self.root / 'Room0' / name
        path.mkdir(parents=True)
        git(path, 'init', '-q', '-b', 'base')
        git(path, 'config', 'user.name', 'Test')
        git(path, 'config', 'user.email', 'test@example.invalid')
        (path / 'source').write_text('base')
        (path / '.gitignore').write_text('cache/\n')
        git(path, 'add', '.')
        git(path, 'commit', '-qm', 'initial')
        return path

    def manifest(self, name, repos=('app',), state='InProgress', markdown=False):
        path = self.works / state / name / 'Work.md'
        path.parent.mkdir(parents=True)
        body = render_work_markdown(name).replace('TO_BE_IDENTIFIED', 'test')
        rows = ''.join(f'| {repo} | ../../../../Room0/{repo} | base | topic/* | source | — | — | — |\n'
                       for repo in repos)
        body = body.replace('\n\n## Checks', '\n' + rows + '\n## Checks')
        path.write_text(body, encoding='utf-8')
        if not markdown:
            _, data = work_file(path)
            path.unlink()
            path = path.with_name('work.json')
            path.write_text(json.dumps(data), encoding='utf-8')
        return path

    def finish(self, work, state='Completed'):
        dest = self.works / state / work.parent.name
        dest.parent.mkdir(exist_ok=True)
        work.parent.rename(dest)
        return dest / work.name

    def cmd(self, action, work, repo='app', branch=None):
        args = [sys.executable, str(SCRIPTS / 'cat_room.py'), action, '--work', str(work), '--repo', repo]
        if action == 'acquire':
            args += ['--branch', branch or 'topic/' + work.parent.name]
        return args

    def room(self, action='acquire', work=None, repo='app', branch=None, blocked=False, extra=()):
        run = subprocess.run(self.cmd(action, work or self.work, repo, branch) + list(extra),
                             text=True, capture_output=True, timeout=45)
        self.assertEqual(run.returncode, 2 if blocked else 0, run.stdout + run.stderr)
        data = json.loads(run.stderr if blocked else run.stdout)
        self.assertEqual(data['status'], 'blocked' if blocked else 'passed')
        return data


class Rooms(RoomFixture):
    def test_real_third_room_other_repo_and_handoff_then_reuse(self):
        self.repo('api')
        work = self.manifest('three', ('app', 'api'), markdown=True)
        before = work.read_bytes()
        for name in ('one', 'two'):
            self.room(work=self.work if name == 'one' else self.manifest(name))
        target = self.root / 'Room3/app'
        self.assertEqual(Path(self.room(work=work)['path']), target)
        self.assertEqual(Path(self.room(work=work)['path']), target)
        api = Path(self.room(work=work, repo='api')['path'])
        self.assertEqual(api.parent, target.parent)
        from cat_flow import handoff_work
        handoff = handoff_work(*work_file(work), 'git')
        self.assertEqual({(r['branch'], Path(r['path']), r['head']) for r in handoff['git']},
                         {('topic/three', p, git(p, 'rev-parse', 'HEAD')) for p in (api, target)})
        work = self.finish(work)
        self.room('release', work)
        self.assertFalse(target.exists())
        self.assertTrue((api / 'source').is_file())
        self.room('release', work, 'api')
        self.assertFalse(target.parent.exists())
        self.assertEqual(work.read_bytes(), before)
        self.assertEqual(Path(self.room(work=self.manifest('four'))['path']), target)
        self.room('release', work)
        self.assertEqual(git(target, 'branch', '--show-current'), 'topic/four')
        self.assertEqual(git(self.origin, 'branch', '--show-current'), 'base')

    def test_parallel_allocation_and_busy_branch(self):
        two = self.manifest('two')
        running = [subprocess.Popen(self.cmd('acquire', w), stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, text=True) for w in (self.work, two)]
        results = [(p, p.communicate(timeout=45)) for p in running]
        self.assertEqual([p.returncode for p, _ in results], [0, 0], results)
        self.assertEqual({Path(json.loads(out)['path']).parent.name for _, (out, _) in results},
                         {'Room1', 'Room2'})
        self.room(work=self.manifest('three'), branch='topic/one', blocked=True)
        self.room(branch='topic/new', blocked=True)
        self.assertFalse((self.root / 'Room3').exists())

    def test_release_requires_terminal_work_and_preserved_commit(self):
        target = Path(self.room()['path'])
        self.assertFalse(self.room('status')['releasable'])
        self.room('release', blocked=True)
        (target / 'source').write_text('feature')
        git(target, 'commit', '-qam', 'feature')
        head = git(target, 'rev-parse', 'HEAD')
        work = self.finish(self.work)
        self.room('release', work, blocked=True, extra=['--saved-ref', 'base'])
        self.assertTrue(self.room('status', work)['releasable'])
        self.room('release', work, extra=['--saved-ref', 'refs/heads/topic/one'])
        self.assertEqual(git(self.origin, 'rev-parse', 'topic/one'), head)
        self.assertFalse(target.exists())
        self.assertEqual(Path(self.room(work=self.manifest('next'), branch='topic/one')['path']), target)
        self.assertEqual(git(target, 'rev-parse', 'HEAD'), head)

    def test_untracked_ignored_and_tracked_content_survives(self):
        target = Path(self.room()['path'])
        work = self.finish(self.work, 'Cancelled')
        for name in ('loose', 'cache/only.tmp', 'source'):
            with self.subTest(name=name):
                f = target / name
                f.parent.mkdir(exist_ok=True)
                f.write_text('valuable')
                self.room('release', work, blocked=True)
                self.assertEqual(f.read_text(), 'valuable')
                if name != 'source':
                    f.unlink()
        git(target, 'update-index', '--assume-unchanged', 'source')
        self.room('release', work, blocked=True)
        self.assertEqual(f.read_text(), 'valuable')

    def test_other_work_and_path_dependent_evidence_block_removal(self):
        target = Path(self.room()['path'])
        work = self.finish(self.work)
        other = self.manifest('other', state='Blocked')
        raw = other.read_text()
        other.write_text(raw.replace('Room0/app', 'Room1/app'))
        self.room('release', work, blocked=True)
        other.write_text(raw)
        data = json.loads(raw)
        data['evidence'] = [{'uri': str(target / 'source')}]
        other.write_text(json.dumps(data))
        self.room('release', work, blocked=True)
        other.write_text(raw)
        receipt = work.parent / '.cat-flow/evidence/check.json'
        receipt.parent.mkdir(parents=True)
        for evidence in ({'cwd': str(target)}, {'manifest_sha256': 'bound'}):
            receipt.write_text(json.dumps(evidence))
            self.room('release', work, blocked=True)
            self.assertTrue((target / 'source').exists())
        receipt.unlink()
        gate = json.loads(work.read_bytes())
        gate['evidence'] = [{'uri': '@repo:app/source'}]
        work.write_text(json.dumps(gate))
        self.room('release', work, blocked=True)
        self.assertTrue((target / 'source').exists())

    def test_logical_compilation_destination_follows_the_work_but_receipts_pin_it(self):
        data = json.loads(self.work.read_bytes())
        data['compilation'] = dict(schema='cat-compile/v2', process='process.md', pi='pi.md',
                                   tce='tce.md', model='model.json', allow_draft=False,
                                   tests_output='@repo:app/test.ts')
        self.work.write_text(json.dumps(data))
        target = Path(self.room()['path'])
        self.assertEqual(work_file(self.work)[1]['compilation'], data['compilation'])
        work = self.finish(self.work)
        receipt = work.parent / '.cat-flow/evidence/check.json'
        receipt.parent.mkdir(parents=True)
        receipt.write_text(json.dumps({'output': '@repo:app/test.ts'}))
        self.room('release', work, blocked=True)
        self.assertTrue((target / 'source').exists())
        receipt.unlink()
        self.assertTrue(self.room('release', work)['released'])

    def test_occupied_unregistered_or_manually_created_is_never_removed(self):
        (self.root / 'Room1/app').mkdir(parents=True)
        vacant = self.root / 'Room4'
        vacant.mkdir()
        self.assertEqual(Path(self.room()['path']).parent, vacant)
        other = self.manifest('other')
        path = self.root / 'Room2/app'
        git(self.origin, 'worktree', 'add', '-qb', 'topic/manual', str(path))
        other.write_text(other.read_text().replace('Room0/app', 'Room2/app'))
        self.room('release', self.finish(other), blocked=True)
        self.assertTrue((path / 'source').is_file())
        self.assertTrue((self.root / 'Room1/app').is_dir())

    def test_preflight_and_git_identity(self):
        original = self.work.read_bytes()
        self.room(branch='outside', blocked=True)
        self.room(extra=['--base', 'unknown'], blocked=True)
        self.assertEqual(self.work.read_bytes(), original)
        self.assertFalse((self.root / 'Room1').exists())
        target = Path(self.room()['path'])
        work = self.finish(self.work)
        git(target, 'switch', '-qc', 'topic/changed')
        self.room('release', work, blocked=True)
        git(target, 'switch', '-q', '--detach')
        self.room('release', work, blocked=True)
        self.assertTrue((target / 'source').exists())

    def test_retry_after_work_publication_failure(self):
        import cat_room
        before = self.work.read_bytes()
        args = self.cmd('acquire', self.work)[2:]
        with redirect_stderr(StringIO()), patch.object(cat_room.os, 'replace', side_effect=OSError('interrupted')):
            self.assertEqual(cat_room.main(args), 2)
        self.assertEqual(self.work.read_bytes(), before)
        self.room(branch='topic/other', blocked=True)
        target = Path(self.room()['path'])
        self.assertEqual(target, self.root / 'Room1/app')
        self.assertEqual(len(git(self.origin, 'worktree', 'list', '--porcelain').split('worktree ')), 3)

    def test_release_write_failure_and_git_refusal_are_recoverable(self):
        import cat_room
        target = Path(self.room()['path'])
        work = self.finish(self.work)
        before = work.read_bytes()
        args = self.cmd('release', work)[2:]
        real_git = cat_room.git

        def refuse_removal(repo, *args):
            if args[:2] == ('worktree', 'remove'):
                raise cat_room.Blocked('Git refused removal')
            return real_git(repo, *args)

        for fault in (patch.object(cat_room.os, 'replace', side_effect=OSError('interrupted')),
                      patch.object(cat_room, 'git', side_effect=refuse_removal)):
            with fault, redirect_stderr(StringIO()) as errors:
                self.assertEqual(cat_room.main(args), 2)
                self.assertEqual(json.loads(errors.getvalue())['status'], 'blocked')
            self.assertTrue((target / 'source').is_file())
            self.assertEqual(work.read_bytes(), before)
        self.assertTrue(self.room('release', work)['released'])

    def test_locked_and_invalid_ownership(self):
        target = Path(self.room()['path'])
        admin = Path(git(target, 'rev-parse', '--absolute-git-dir'))
        work = self.finish(self.work)
        git(self.origin, 'worktree', 'lock', str(target))
        self.assertFalse(self.room('status', work)['releasable'])
        git(self.origin, 'worktree', 'unlock', str(target))
        (admin / 'cat-room.json').write_text('{}')
        self.room('release', work, blocked=True)
        self.assertTrue((target / 'source').is_file())

    def test_reserved_slot_and_localized_markdown(self):
        other = self.manifest('reserved', state='Blocked')
        other.write_text(other.read_text().replace('Room0/app', 'Room1/app'))
        work = self.manifest('md', markdown=True)
        body = work.read_text(encoding='utf-8').replace('## Repositories', '## リポジトリ')
        original = body.replace('| Path |', '| パス |').replace('\n', '\r\n').encode('utf-8-sig')
        work.write_bytes(original)
        self.assertEqual(Path(self.room(work=work)['path']), self.root / 'Room2/app')
        self.assertEqual(work.read_bytes(), original.replace(b'Room0/app', b'Room2/app'))
        work = self.finish(work)
        self.room('release', work)
        self.assertEqual(work.read_bytes(), original)
