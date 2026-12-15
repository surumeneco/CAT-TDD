"""Compose total indexed predicates and complementary comparisons under PI constraints."""
import json
import sys
import tempfile
import unittest
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.cat-system' / 'scripts'))
import cat_compile_v2 as c
import cat_model_conformance as independent
import cat_flow
from catlib import independent_effect_proof as proof


def sources(root, *, defect=None):
    process='synthetic.guard.partition'; pi=process+'.pi'; tce=process+'.tce'
    def fm(kind, identifier, refs):
        return (f"---\ncat_version: '0.3'\nkind: {kind}\nid: {identifier}\n"
                f"status: confirmed\nprocess: {process}\nsource_refs: [\"https://example.org/spec\"]\n"
                f"refs: {json.dumps(refs)}\ndecision_ref: 'https://example.org/decision'\n"
                "semantic_contract: markdown-v2\nlanguage: ja\n---\n")
    p=root/'Process.md'; i=root/'PI.md'; t=root/'TCE.md'
    p.write_text(fm('process',process,[pi,tce])+f'''# Process: synthetic
## 契約
閉世界: 真
## 境界
| PI |
| --- |
| {pi} |
## 仕様状態
| ID | Domain |
| --- | --- |
## 観測能力
| ID | 情報源 | Domain |
| --- | --- | --- |
## 作用能力
| ID | 対象 | Domain |
| --- | --- | --- |
## 起点
| ID | 由来 |
| --- | --- |
| operate | {pi}/operate |
''',encoding='utf-8')
    fields=[('op','enum{refresh,open,cancel,return,add,remove}'),
            ('status','enum{success,failure}'),('series','文字列'),('response','文字列'),
            ('target','文字列'),('selected','列<文字列>'),('old','集合<文字列>')]
    constraints='''| `添字全称(入力.selected, "i", 添字全称(入力.selected, "j", local.i == local.j または 列参照(入力.selected, local.i) != 列参照(入力.selected, local.j)))` |
| `入力.op != "add" または (集合追加(入力.old, 入力.target) == 入力.old かつ not 添字存在(入力.selected, "i", 列参照(入力.selected, local.i) == 入力.target))` |
| `入力.op != "remove" または 添字存在(入力.selected, "i", 列参照(入力.selected, local.i) == 入力.target)` |
'''
    if defect=='unreachable': constraints+='| `入力.op != "remove"` |\n'
    i.write_text(fm('pi',pi,[])+'''# PI: synthetic
## 境界
| 相手Process | 方向 |
| --- | --- |
| synthetic.peer | 双方向 |
## 項目
| ID | 方向 | Domain | 存在 |
| --- | --- | --- | --- |
'''+''.join(f'| 入力.{n} | 受信 | {d} | 必須 |\n' for n,d in fields)+'''| 出力.result | 送信 | enum{a,b,c,d,e,f,g,h} | 必須 |
## 操作
| ID | 方向 | 起点 |
| --- | --- | --- |
| operate | 受付 | operate |
## 制約
| 式 |
| --- |
'''+constraints,encoding='utf-8')
    conds=[f'入力.op == "{x}" かつ {cond}' for x in ('refresh','return') for cond in (
        '入力.status == "success" かつ 入力.series == 入力.response',
        '(入力.status == "failure" または 入力.series != 入力.response)')]
    conds += [f'入力.op == "{x}"' for x in ('open','cancel','add','remove')]
    rows=[f'| rule.{k} | operate | `{cond}` | 1 | `出力.result = "{k}"` |\n'
          for k,cond in zip('abcdefgh',conds)]
    if defect=='gap': rows.pop()
    if defect=='overlap': rows.append(rows[0].replace('rule.a','rule.extra'))
    t.write_text(fm('tce',tce,[pi])+'''# TCE: synthetic
網羅要求: closed
## 振る舞い
| ID | 起点 | 条件 | 結果 | 効果 |
| --- | --- | --- | --- | --- |
'''+''.join(rows),encoding='utf-8')
    if defect:
        for f in (p,i,t):
            f.write_text(f.read_text(encoding='utf-8').replace('status: confirmed','status: draft'),encoding='utf-8')
    return p,i,t


class ConstrainedGuardPartition(unittest.TestCase):
    def test_indexed_string_comparison_requires_legal_index(self):
        domain={'type':'sequence','element':{'type':'string'}}
        fields={'input.values':{'role':'input','presence':'required','domain':domain},
                'input.other':{'role':'input','presence':'required','domain':{'type':'sequence','element':{'type':'string'}}}}
        good=c.parse_expr_text('any_indices(input.values,"i",sequence_at(input.values,local.i) == "a")',[])
        bad=c.parse_expr_text('any_indices(input.values,"i",sequence_at(input.other,local.i) == "a")',[])
        for total in (c._total_index_predicate,proof._index_predicate):
            self.assertTrue(total(good,fields,{'literal':True}))
            self.assertFalse(total(bad,fields,{'literal':True}))

    def test_source_model_closure_and_vectors(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); p,pi,tce=sources(root)
            model=c.load(p,pi,tce)
            self.assertEqual(model['coverage_claim'],'closed')
            self.assertEqual(model['coverage_checks']['operate']['result'],'proved')
            for name in ('Model.json','Model.md'):
                dest=root/name
                c.write(dest,c._model_content(model,dest),False)
                self.assertEqual(independent.validate(p,pi,tce,dest)['status'],'passed')
            work={'id':'synthetic.guard.work','scope':{'process_ids':['synthetic.guard.partition']},
                  'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                 'allow_partial':False,'allow_draft':False}}
            wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
            self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
            vectors=c.selection_vectors(model)
            self.assertEqual(len(vectors['cases']),8)

    def test_legal_gap_overlap_and_unreachable_rule_are_not_closed(self):
        for defect,expected in [('gap','uncovered'),('overlap','conflict'),('unreachable','unproven')]:
            with self.subTest(defect=defect),tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce=sources(root,defect=defect)
                model=c.load(p,pi,tce,allow_draft=True)
                self.assertEqual(model['coverage_checks']['operate']['result'],expected)
                dest=root/'Model.json'; c.write(dest,c._model_content(model,dest),False)
                self.assertEqual(independent.validate(p,pi,tce,dest,allow_draft=True)['status'],'passed')

if __name__=='__main__':unittest.main()
