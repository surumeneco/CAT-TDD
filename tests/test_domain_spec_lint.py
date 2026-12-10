"""The existing DomainSpec grammar permits types without normative Rules."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '.cat-system/scripts'))
from catlib import semantic_rules, semantic_named_types
from test_domain_rule_responsibility import front

LINT = ROOT / '.cat-system/skills/cat-specification-gate/scripts/cat_artifact_lint.py'
TYPES = '## Types\n\n| ID | Domain |\n| --- | --- |\n'
RULES = '## Targets\n\n| Ref | Aspect |\n| --- | --- |\n| demo.process | layout |\n\n## Rules\n\n| ID | Condition | Requirement | Verification |\n| --- | --- | --- | --- |\n| demo.view | always | Display links in order | inspect actual DOM |\n'

class DomainSpecLint(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def write(self, name, body, **kw):
        path = self.root / (name + '.md')
        path.write_text(front('domain-spec', name, **kw) + '\n# Domain\n\n' + body, encoding='utf-8')
        return path

    def lint(self, *files, passed):
        p = subprocess.run([sys.executable, str(LINT), '--files', *map(str, files)],
                           capture_output=True, text=True, encoding='utf-8', timeout=15)
        self.assertEqual(p.returncode, 0 if passed else 1, p.stdout + p.stderr)

    def test_type_only_rules_only_and_mixed(self):
        for name, body in [('types', TYPES + '| ProbeBool | boolean |\n'),
                           ('ja', TYPES.replace('Types','型定義') + '| ProbeBool | 真偽 |\n'),
                           ('rules', RULES),
                           ('mixed', TYPES + '| ProbeBool | boolean |\n\n' + RULES),
                           ('page.types', TYPES + '| Page | union<record<pattern:enum{"/account"}>,record<pattern:enum{"/admin/:id"},id:string>> |\n'),
                           ('pipe', TYPES + r'| Pipe | enum{"a\|b"} |' + '\n')]:
            with self.subTest(name=name):
                path=self.write(name, body)
                self.lint(path, passed=True)
                doc=semantic_rules.load(path,'demo.process')
                semantic_named_types.resolved_definitions(semantic_named_types.registry([doc]))

    def test_invalid_type_rows_and_rule_contracts(self):
        for idx, body in enumerate(['', TYPES, TYPES + '| Empty | |\n',
                TYPES + '| Invalid | not-a-domain |\n', TYPES + '| Malformed | string | extra |\n',
                TYPES+'| A | string |\n| B | boolean\n',
                TYPES+'| A | string |\n\n'+RULES.replace('| --- | --- | --- | --- |','| --- | no | --- | --- |'),
                TYPES + '| A | string |\n| A | boolean |\n',
                TYPES + '| A | ref<Missing> |\n',
                TYPES + '| A | ref<B> |\n| B | ref<A> |\n',
                TYPES + '| A | string |\n\n' + RULES.replace('| demo.view | always |','| demo.view | |'),
                TYPES + '| A | string |\n\n' + RULES.replace('Verification |','Other |'),
                TYPES.replace('ID | Domain','Name | Domain') + '| A | string |\n',
                TYPES + '| A | string |\n\n' + TYPES + '| A | string |\n',
                TYPES + '| A | string |\n\n' + RULES.replace('| Ref | Aspect |','| Ref | Wrong |')]):
            with self.subTest(idx=idx):
                self.lint(self.write('invalid',body),passed=False)

    def test_selected_ancestor_definitions_and_scope(self):
        parent=self.write('parent', TYPES+'| A | string |\n',process='demo')
        child=self.write('child', TYPES+'| B | ref<A> |\n',process='demo.process')
        self.lint(parent,child,passed=True)
        semantic_named_types.resolved_definitions(semantic_named_types.registry(semantic_rules.load_many([parent,child],'demo.process')))
        self.lint(child,passed=False)
        sibling=self.write('sibling', TYPES+'| A | string |\n',process='demo.sibling')
        self.lint(sibling,child,passed=False)
        duplicate=self.write('duplicate', TYPES+'| A | boolean |\n',process='demo.process')
        self.lint(parent,duplicate,passed=False)

    def test_explicit_refs_and_confirmed_authority_not_waived(self):
        path=self.write('missing', TYPES+'| A | string |\n',refs=('not.present',))
        self.lint(path,passed=False)
        path=self.write('confirmed', TYPES+'| A | string |\n')
        path.write_text(path.read_text(encoding='utf-8').replace('decision_ref: https://example.org/decision\n',''),encoding='utf-8')
        self.lint(path,passed=False)

if __name__=='__main__':
    unittest.main()
