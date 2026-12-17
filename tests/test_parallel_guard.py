"""Black-box checks on independent Lifecycle Works, real worktrees and CLI."""
import json
import os
from pathlib import Path
import subprocess
import sys

import test_room
from test_write_guard import work


class ParallelGuard(test_room.RoomFixture):
    def setUp(self):
        super().setUp()
        test_room.git(self.root, 'init', '-q')
        (self.root/'.gitignore').write_bytes((test_room.ROOT/'.gitignore').read_bytes())
        self.two = self.manifest('two')
        self.configure(self.work)
        self.configure(self.two)
        self.a = Path(self.room()['path'])
        self.b = Path(self.room(work=self.two)['path'])

    def configure(self, path, stage='spec', **fields):
        data = work()
        data.pop('workspace_outputs')
        data.update(id=path.parent.name, repositories=json.loads(path.read_bytes())['repositories'])
        repo = data['repositories'][0]
        repo.update(allowed_paths=['source','tests/**'], production_paths=['source'], test_paths=['tests/**'])
        if stage == 'implementation':
            data.update(entry='confirmed-spec', flow='spec-implementation', work_kind='implementation')
            data['specification'].update(status='confirmed', decision_ref='decision')
        path.write_text(json.dumps({**data, **fields}), encoding='utf-8')

    def cli(self, path, action='handoff', stage='spec', *, edit=None, blocked=False):
        command = [sys.executable, str(test_room.SCRIPTS/'cat_flow.py')]
        if action in ('finish','edit'):
            command += ['guard','--phase',action]
        else:
            command.append(action)
        command += ['--work', str(path)]
        if action != 'git':
            command += ['--stage',stage]
        run = subprocess.run(command, capture_output=True, timeout=45,
                             env={**os.environ, 'PYTHONIOENCODING':'cp1252'},
                             input=json.dumps(edit).encode() if edit else b'')
        self.assertEqual(run.returncode, 2 if blocked else 0, run.stdout+run.stderr)
        return json.loads(run.stdout or run.stderr)

    def edit(self, path, name, stage='spec', **opts):
        return self.cli(path,'edit',stage,edit={'path':name,'text':'changed'},**opts)

    def test_independent_guards_in_either_order(self):
        for first, last in ((self.work,self.two),(self.two,self.work)):
            self.cli(first)
            self.cli(last)
            self.cli(first,'finish')
            self.cli(last,'finish')

    def test_independent_updates_and_rejected_cross_writes(self):
        self.configure(self.two, 'implementation')
        a = self.cli(self.work)
        b = self.cli(self.two,stage='implementation')
        guard = Path(b['guard']['guard'])
        original = guard.read_bytes()
        for name in ('Room2/app/source','Lifecycle/CAT/Draft/two.md',
                     guard.relative_to(self.root).as_posix(),'Room1/app/source',
                     'Lifecycle/CAT/Draft/one.py','Lifecycle/CAT/Draft/../Draft/one.md'):
            self.assertIn('error', self.edit(self.work,name,blocked=True))
        self.assertEqual(guard.read_bytes(),original)
        self.assertEqual((self.b/'source').read_text(),'base')
        self.edit(self.work,'Lifecycle/CAT/Draft/one.md')
        self.edit(self.two,'Room2/app/source','implementation')
        self.edit(self.two,'Room2/app/tests/unit.py','implementation',blocked=True)
        self.cli(self.two,'finish','implementation')
        self.cli(self.work,'finish')
        self.assertEqual((self.b/'source').read_text(),'changed')
        self.assertEqual((self.a/'source').read_text(),'base')
        self.assertEqual(a['guard']['write_mode'],'mediated')

    def test_unattributed_changes_are_not_exempt(self):
        self.cli(self.work)
        self.cli(self.two)
        name = 'Lifecycle/CAT/Draft/two.md'
        self.edit(self.two,name)
        (self.root/name).write_text('unknown')
        for path in (self.work,self.two):
            result = self.cli(path,'finish',blocked=True)
            self.assertIn(name,str(result['violations']))
        (self.root/name).write_text('changed')
        for path in (self.two,self.work):
            self.cli(path,'finish')

    def test_conflicting_reader_or_writer(self):
        dest = 'Lifecycle/CAT/Draft/shared.md'
        self.configure(self.work, workspace_outputs=[dest])
        for key in ('workspace_inputs','workspace_outputs'):
            self.configure(self.two,**{key:[dest]})
            self.cli(self.work)
            self.assertIn('conflict',self.cli(self.two,blocked=True)['error'])
            self.cli(self.work,'finish')

    def test_git_scope_blocks_before_product_write(self):
        self.configure(self.work,'implementation')
        (self.a/'unrelated').write_text('unknown')
        self.assertIn('unrelated', self.cli(self.work,stage='implementation',blocked=True)['error'])
        self.assertFalse((self.work.parent/'.cat-flow/guards/implementation.json').exists())

    def test_pinned_base_and_approved_transfer(self):
        self.configure(self.work,'implementation')
        initial = test_room.git(self.a,'rev-parse','HEAD')
        inherited = self.a/'inherited'
        inherited.write_text('accepted')
        test_room.git(self.a,'add','inherited')
        test_room.git(self.a,'commit','-qm','prior work')
        accepted = test_room.git(self.a,'rev-parse','HEAD')
        test_room.git(self.origin,'merge','--ff-only',accepted)
        def snapshot():
            return self.cli(self.work,'git')['repos'][0]
        first = snapshot()
        self.assertEqual(first['disallowed_changes'],['inherited'])
        self.assertEqual(first['base_commit'],initial)
        decision = self.root/'Docs/Decisions/accept.json'
        decision.parent.mkdir(parents=True)
        decision.write_text(json.dumps(dict(work='one',repo='app',base=initial,
                                             commit=accepted,approved=True)))
        data = json.loads(self.work.read_bytes())
        data['repositories'][0]['handoff_ref']='Docs/Decisions/accept.json'
        self.work.write_text(json.dumps(data))
        (self.a/'unrelated').write_text('new violation')
        self.assertEqual(snapshot()['disallowed_changes'],['unrelated'])
        (self.a/'unrelated').unlink()
        self.assertEqual(snapshot()['base_commit'],accepted)
        self.cli(self.work,stage='implementation')
        test_room.git(self.a,'switch','-qc','topic/another')
        self.cli(self.work,'finish','implementation',blocked=True)

    def test_literal_edit_and_no_program_execution(self):
        out = self.cli(self.work)
        self.assertEqual(out['agent_edit_policy']['default'],'deny-custom-programs')
        self.assertIn('AI実行契約.md',out['agent_edit_policy']['contract'])
        name = 'Lifecycle/CAT/Draft/one.md'
        self.edit(self.work,name)
        self.cli(self.work,'edit',edit={'path':name,'find':'changed','replace':'new'})
        for form in ('file','inline','stdin'):
            error = self.cli(self.work,'edit',edit={'path':name,form:'unexpected'},blocked=True)
            self.assertIn('commands are forbidden',error['error'])
        self.assertEqual((self.root/name).read_text(),'new')
        self.cli(self.work,'finish')

    def test_bypassed_writes_and_missing_production_paths(self):
        self.configure(self.work,'implementation')
        data = json.loads(self.work.read_bytes())
        data['repositories'][0]['production_paths'] = []
        self.work.write_text(json.dumps(data))
        self.assertIn('production_paths',self.cli(self.work,stage='implementation',blocked=True)['error'])
        self.configure(self.work,'implementation')
        self.cli(self.work,stage='implementation')
        (self.a/'tests').mkdir()
        (self.a/'tests/demo').write_text('outside')
        result = self.cli(self.work,'finish','implementation',blocked=True)
        self.assertIn('tests/demo',result['violations'][0]['paths'])
        (self.a/'tests/demo').unlink()
        self.cli(self.work,'finish','implementation')

    def test_legacy_room_and_invalid_transfer_are_not_write_authority(self):
        decision = self.root/'Docs/Decisions/wrong.json'
        decision.parent.mkdir(parents=True)
        decision.write_text('{}')
        data = json.loads(self.work.read_bytes())
        data['repositories'][0]['handoff_ref']='Docs/Decisions/wrong.json'
        self.work.write_text(json.dumps(data))
        self.assertIn('unverified handoff',self.cli(self.work,blocked=True)['error'])
        self.configure(self.work)
        admin = Path(test_room.git(self.a,'rev-parse','--absolute-git-dir'))
        (admin/'cat-room.json').unlink()
        self.assertFalse(self.cli(self.work,'git')['repos'][0]['registered'])
        self.cli(self.work,blocked=True)

    def test_markdown_ownership_and_interrupted_guard(self):
        path = self.manifest('three',markdown=True)
        name = 'Lifecycle/CAT/Draft/chapter.md'
        body = path.read_text(encoding='utf-8').replace('refs: []','refs: []\nworkspace_outputs: ["'+name+'"]')
        path.write_text(body,encoding='utf-8')
        self.room(work=path)
        first = self.cli(path)
        self.assertEqual(first['guard']['workspace_allowed'],[name])
        self.cli(path,blocked=True)
        self.edit(path,name)
        self.cli(path,'finish')
