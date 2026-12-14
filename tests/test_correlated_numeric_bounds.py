"""Shared-value range proof preserves the native expression evaluation order."""
import json
import math
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'.cat-system/scripts'))
from catlib import semantic_numeric_range as nr
import cat_compile_v2 as compiler
from cat_compile_v2 import eval_expr
from cat_model_conformance import validate
from test_domain_rule_responsibility import fixture


def lit(x):return {'literal':x}
def ref(x):return {'ref':x}
def op(name,*args):return {'op':name,'args':list(args)}
def key(node):return json.dumps(node,sort_keys=True,ensure_ascii=False,separators=(',',':'))

def rounded(x):return op('floor',op('add',op('mul',lit(255),x),lit(.5)))


class CorrelatedNumericBounds(unittest.TestCase):
    def setUp(self):
        self.v,self.s,self.t=map(ref,('v','s','t'))
        self.p=op('mul',self.v,self.s)
        self.remainder=op('sub',self.v,self.p)
        self.box={key(x):nr.interval('real',0,1) for x in (self.v,self.s,self.t)}
        self.target={'type':'integer','min':0,'max':255}

    def proof(self,node,box=None,target=None):
        return nr.as_domain(nr.subdivide_integer(rounded(node), self.box if box is None else box,
                                                  self.target if target is None else target,budget=1))

    def test_shared_complement_and_scaled_component_proved_without_split(self):
        for expr in [self.remainder,op('add',self.p,self.remainder),
                     op('add',op('mul',self.p,self.t),self.remainder),
                     op('add',self.remainder,op('mul',self.t,self.p))]:
            with self.subTest(expr=expr):
                self.assertEqual(self.proof(expr),self.target)
                for v in (0.,math.nextafter(0.,1.),.1,.5,math.nextafter(1.,0.),1.):
                    for s in (0.,.1,.5,math.nextafter(1.,0.),1.):
                        for t in (0.,.3,math.nextafter(1.,0.),1.):
                            actual=eval_expr(rounded(expr),{'v':v,'s':s,'t':t},{})
                            self.assertTrue(0<=actual<=255)

    def test_not_proved_if_factor_or_identity_premise_missing(self):
        expr=op('add',op('mul',self.p,self.t),self.remainder)
        for leaf,lower,upper in [(self.v,-1,1),(self.s,-1,1),(self.s,0,2),(self.t,0,2),(self.t,-1,1)]:
            with self.subTest(leaf=leaf,lower=lower,upper=upper):
                box={**self.box,key(leaf):nr.interval('real',lower,upper)}
                self.assertIsNone(self.proof(expr,box))
        other=op('add',op('mul',self.v,self.t),self.remainder)
        self.assertIsNone(self.proof(other))
        self.assertIsNone(self.proof(expr,target={'type':'integer','min':0,'max':254}))

    def test_source_and_independent_model_preserve_expression(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);process,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text().replace('| input.extra | receive | boolean | optional |',
                '| input.v | receive | real[0..1] | required |\n| input.s | receive | real[0..1] | required |\n| input.t | receive | real[0..1] | required |\n| output.level | send | integer[0..255] | required |'),encoding='utf-8')
            expr='floor(255*((input.v*input.s)*input.t+(input.v-input.v*input.s))+0.5)'
            tce.write_text(tce.read_text().replace('output.accepted = true','output.accepted = true; output.level = '+expr)
                .replace('output.accepted = false','output.accepted = false; output.level = 0'),encoding='utf-8')
            model=compiler.load(process,pi,tce,allow_partial=True)
            self.assertEqual(model['unverified_effect_ids'],[])
            effect=next(w['expr'] for r in model['rules'] for o in r['allowed'] for w in o['write']
                        if w['target']=='output.level' and w['expr'].get('op')=='floor')
            self.assertEqual(effect,compiler.parse_expr_text(expr))
            for name,body in [('Model.json',json.dumps(model)),('Model.md',compiler.render_model_markdown(model))]:
                out=root/name;out.write_text(body,encoding='utf-8')
                self.assertEqual(validate(process,pi,tce,out)['status'],'passed')

    def test_integer_native_path_and_rounding_limits(self):
        box={key(x):nr.interval('integer',0,1) for x in (self.v,self.s,self.t)}
        # All-integer leaf boxes are handled by existing integer proof paths;
        # this refinement is only for repeated real leaves.
        self.assertIsNone(self.proof(op('add',self.p,self.remainder),box))
        large={**self.box,key(self.v):nr.interval('real',0,2**54)}
        self.assertIsNone(self.proof(op('add',self.p,self.remainder),large))


if __name__=='__main__':unittest.main()
