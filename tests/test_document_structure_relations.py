"""Exact finite JSON/HOCON values and finite structure relations."""
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from test_typed_semantic_rule import definition
import test_typed_semantic_rule as fixture
import cat_compile_v2 as c
import cat_flow
import cat_model_conformance as independent
from catlib import semantic_standard as std, semantic_document as doc, semantic_json_instant as jt
from catlib import semantic_types as types, typed_domain_rule as dr, independent_effect_proof as ip

H=doc.HOCON
PATH='sequence<union<string,integer[0..]>>'
ENTRIES=f'sequence<record<path:{PATH},value:json>>'
EDGES='sequence<record<from:string,to:string>>'

class DocumentStructureRelations(unittest.TestCase):
    def test_exact_hocon_json_subset_and_syntax(self):
        value={'z':[{'x':Decimal('1.234567890123456789012345678901')},True,None],
               'a.b':10**100,'s':'a\ud800','😀':'value'}
        text=jt.json_dumps_exact(value)
        result=std.evaluate('hocon-document',[text,H])
        self.assertEqual(result['kind'],'ok')
        self.assertTrue(jt.json_equal(result['value'],value))
        self.assertEqual([x['path'] for x in result['syntax']['children']],[['a.b'],['s'],['z'],['😀']])
        self.assertEqual(result['syntax']['children'][0]['value']['kind'],'scalar')
        self.assertEqual(Decimal(result['syntax']['children'][0]['value']['text']),Decimal(10**100))
        # HOCON duplicates and non-JSON syntax are not consumed by the
        # mathematical JSON subset parser.
        self.assertIsNone(doc.exact_json_hocon('{"a":1,"a":2}'))
        self.assertIsNone(doc.exact_json_hocon('{"a":{"x":1,"x":2}}'))
        self.assertIsNone(doc.exact_json_hocon('{"a":1,}'))
        self.assertIsNone(doc.exact_json_hocon('a=1'))
        self.assertIsNone(doc.exact_json_hocon('[1,2]'))
        self.assertTrue(std.evaluate('json-text-stable',[value]))
        self.assertFalse(std.evaluate('json-text-stable',[{'s':'\ud83d\ude00'}]))
        self.assertFalse(std.evaluate('json-text-stable',[{'😀':0,'\ud83d\ude00':1}]))

    def test_typed_tree_entries_and_graph(self):
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            for name,body,d,result in [('Entries','json_tree_entries(x)','json',ENTRIES),
                                        ('Cycle','directed_acyclic(x)',EDGES,'boolean'),
                                        ('Stable','json_text_stable(x)','json','boolean')]:
                self.assertEqual(dr.verify_definitions({name:definition(name,['x'],[d],body,result)},sym,c.inspect_expr),{name})
            with self.assertRaises((dr.RuleError,c.Blocked,ValueError)):
                dr.verify_definitions({'F':definition('F',['x'],['sequence<string>'],'directed_acyclic(x)','boolean')},sym,c.inspect_expr)
        v={'a':[{'b':None},2],'0':'key'}
        entries=std.evaluate('json-tree-entries',[v])
        self.assertEqual([x['path'] for x in entries],[[],['0'],['a'],['a',0],['a',0,'b'],['a',1]])
        self.assertIsNone(entries[4]['value'])
        edge=lambda a,b:{'from':a,'to':b}
        for edges,want in [([],True),([edge('a','b'),edge('b','c')],True),
                           ([edge('a','b'),edge('a','b')],True),([edge('a','a')],False),
                           ([edge('a','b'),edge('b','c'),edge('c','a')],False),
                           ([edge(str(i),str(i+1)) for i in range(3000)],True)]:
            self.assertIs(std.evaluate('directed-acyclic',[edges]),want)

    def test_hocon_constructive_proof_requires_exact_same_guard(self):
        fields={'input.x':{'id':'input.x','role':'input','presence':'required','domain':types.parse('json-object')},
                'input.y':{'id':'input.y','role':'input','presence':'required','domain':types.parse('json-object')},
                'output.y':{'id':'output.y','role':'output','domain':types.parse('string')}}
        p=f'hocon_document(local.r,"{H}")'
        predicate=f'record_get({p},"kind") == "ok" and exact_equal("json-object",record_get({p},"value"),input.x)'
        write={'target':'output.y','expr':c.parse_expr_text(f'result_where("string","r",{predicate},json_encode(input.x))')}
        for guard,want in [('json_text_stable(input.x)',True),('true',False),
                           ('json_text_stable(input.y)',False),
                           ('json_text_stable(input.x) or true',False),
                           ('not json_text_stable(input.x)',False)]:
            row={'id':'r','source_artifact':'test','trigger':'t','when':c.parse_expr_text(guard),'allowed':[{'write':[write]}]}
            self.assertEqual(next(iter(c._effect_totality_checks([row],fields,{}).values()))['result'],'proved' if want else 'unproven')
            self.assertIs(ip._certifies(row,write,fields,{},{}),want)
