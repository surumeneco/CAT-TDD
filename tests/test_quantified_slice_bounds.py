"""Strict sequence projections from true, universally quantified integer bounds."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / '.cat-system/scripts'))
import cat_compile_v2 as compiler
from catlib import independent_effect_proof as audit


def op(name, *args):
    return {'op': name, 'args': list(args)}


def lit(value):
    return {'literal': value}


def ref(name):
    return {'ref': name}


class QuantifiedSliceBounds(unittest.TestCase):
    def setUp(self):
        self.element = {'type': 'integer', 'min': 0}
        self.seq = {'type': 'sequence', 'element': self.element}
        self.fields = {n: {'id': n, 'role': 'input', 'presence': 'required', 'domain': self.seq}
                       for n in ('input.values', 'input.indices', 'input.other')}
        self.values, self.indices, self.other = map(ref, self.fields)
        self.length = op('length', self.indices)
        self.last = op('sub', self.length, lit(1))
        self.nonempty = op('ge', self.length, lit(1))
        self.bound = op('all-indices', self.indices, lit('i'),
                        op('lt', op('sequence-at', self.indices, ref('local.i')), op('length', self.values)))

    def prove(self, expr, target, guard, expected, fields=None):
        fields = self.fields if fields is None else fields
        self.assertEqual((bool(compiler._symbolic_effect_containment(expr, target, fields, guard)),
                          bool(audit._symbolic(expr, target, fields, guard))), (expected, expected))

    def test_last_index_only_when_nonempty(self):
        self.prove(op('sequence-at', self.indices, self.last), self.element, self.nonempty, True)
        for idx, guard in [(self.last, lit(True)), (self.length, self.nonempty),
                           (op('sub', self.length, lit(2)), self.nonempty),
                           (self.last, op('or', self.nonempty, lit(True)))]:
            with self.subTest(idx=idx, guard=guard):
                self.prove(op('sequence-at', self.indices, idx), self.element, guard, False)

    def test_singleton_slice_from_universal_bound(self):
        for idx in (lit(0), self.last):
            with self.subTest(idx=idx):
                point = op('sequence-at', self.indices, idx)
                expr = op('sequence-slice', self.values, point, op('add', point, lit(1)))
                self.prove(expr, self.seq, op('and', self.nonempty, self.bound), True)

    def test_wrong_or_missing_universal_bound(self):
        point = op('sequence-at', self.indices, lit(0))
        expr = op('sequence-slice', self.values, point, op('add', point, lit(1)))
        bad = [self.nonempty, self.bound,
               op('and', self.nonempty, op('any-indices', *self.bound['args'])),
               op('and', self.nonempty, op('all-indices', self.other, *self.bound['args'][1:])),
               op('and', self.nonempty, op('or', self.bound, lit(True))),
               op('and', self.nonempty, op('all-indices', self.indices, lit('i'),
                   op('le', op('sequence-at', self.indices, ref('local.i')), op('length', self.values)))),
               op('and', self.nonempty, op('all-indices', self.indices, lit('i'),
                   op('lt', op('sequence-at', self.indices, lit(1)), op('length', self.values))))]
        for guard in bad:
            with self.subTest(guard=guard): self.prove(expr, self.seq, guard, False)

    def test_record_projection_and_concat(self):
        record={'type':'record','resolved':True,'fields':[
            {'id':name,'presence':'required','domain':self.seq} for name in ('values','indices')]}
        fields={'input.request':{'id':'input.request','role':'input','presence':'required','domain':record}}
        values,indices=(op('record-get',ref('input.request'),lit(name)) for name in ('values','indices'))
        last=op('sub',op('length',indices),lit(1))
        point=op('sequence-at',indices,last)
        guard=op('and',op('ge',op('length',indices),lit(1)),
                 op('all-indices',indices,lit('i'),op('lt',op('sequence-at',indices,ref('local.i')),op('length',values))))
        expr=op('sequence-concat',op('sequence-slice',values,point,op('add',point,lit(1))),values)
        self.prove(expr,self.seq,guard,True,fields)
        self.prove(expr,self.seq,guard['args'][0],False,fields)

    def test_disjoint_scope_names_do_not_prove_bound(self):
        # The pure kernel must not equate the local i of a Guard quantifier
        # with a separately scoped local i in a derived Effect source.
        from catlib.semantic_slice_bounds import slice_in_range
        nested=op('filter-map-indices',self.values,lit('j'),op('lt',ref('local.j'),ref('local.i')),lit(1))
        point=op('sequence-at',self.indices,lit(0))
        guard=op('all-indices',self.indices,lit('i'),op('lt',op('sequence-at',self.indices,ref('local.i')),op('length',nested)))
        self.assertFalse(slice_in_range(nested,point,op('add',point,lit(1)),guard,lambda term:0 if term==point else None))

    def test_unproved_projection_and_narrow_target_rejected(self):
        point = op('sequence-at', self.indices, lit(0))
        guard = op('and', self.nonempty, self.bound)
        expr = op('sequence-slice', self.values, point, op('add', point, lit(1)))
        self.prove(expr, {'type':'sequence','element':{'type':'integer','min':0,'max':1}}, guard, False)
        fields = {**self.fields, 'input.indices': {**self.fields['input.indices'], 'domain':{'type':'sequence','element':{'type':'integer'}}}}
        self.prove(expr, self.seq, guard, False, fields)

if __name__ == '__main__': unittest.main()
