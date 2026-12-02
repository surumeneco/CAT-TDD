"""Approved typed octet equality; never untyped carrier coercion."""
import sys,unittest,itertools
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
from catlib import semantic_types as t,semantic_subtyping as sub

class BytesEquality(unittest.TestCase):
    def test_carriers_and_order(self):
        d=t.parse('bytes')
        for raw in ([],[0],[0,1,255],[255,0,255],list(range(256))):
            carriers=(raw,bytes(raw),bytearray(raw))
            for a,b in itertools.product(carriers,repeat=2):
                self.assertTrue(t.same_in_domain(d,a,b))
                self.assertEqual(t.octet_values(a),tuple(raw))
        for a,b in (([0,1],[1,0]),([0],[0,0]),([], [0]),([0],[255])):
            for x,y in itertools.product((list,bytes,bytearray),repeat=2):
                self.assertFalse(t.same_in_domain(d,x(a),y(b)))
        self.assertFalse(t.same([1],b'\x01'))
        self.assertFalse(t.same([1],bytearray([1])))
    def test_invalid_carriers_and_distinct_domains(self):
        for v in ([True],[1.0],[-1],[256],None,'01',(1,),{},t.MISSING,t.UNDEFINED):
            self.assertFalse(t.contains(t.parse('bytes'),v))
            with self.assertRaises(t.DomainError):t.octet_values(v)
            with self.assertRaises(t.DomainError):t.same_in_domain(t.parse('bytes'),v,[])
        d=t.parse('sequence<integer[0..255]>')
        self.assertTrue(t.contains(d,[1]))
        self.assertFalse(t.contains(d,b'\x01'))
        self.assertIsNot(sub.subset(t.parse('bytes'),d),True)
        self.assertIsNot(sub.subset(d,t.parse('bytes')),True)
    def test_recursive_typed_equality_and_set_identity(self):
        d=t.parse('record<items:sequence<nullable<bytes>>,data[optional]:bytes>')
        a={'items':[None,b'\x00',[255]],'data':bytearray([2])}
        b={'items':[None,[0],b'\xff'],'data':[2]}
        self.assertTrue(t.same_in_domain(d,a,b))
        self.assertFalse(t.same_in_domain(d,a,{'items':b['items']}))
        self.assertFalse(t.same_in_domain(d,a,{'items':b['items'][::-1],'data':[2]}))
        s=t.parse('set<bytes>')
        self.assertFalse(t.contains(s,[[1],b'\x01']))
        self.assertTrue(t.contains(s,[[1],b'\x02']))
        self.assertEqual(t.set_add_in_domain(t.parse('bytes'),[[1]],b'\x01'),[[1]])
        self.assertEqual(t.set_remove_in_domain(t.parse('bytes'),[[1],b'\x02'],bytearray([1])),[b'\x02'])
        self.assertFalse(t.contains(t.parse('set<record<b:bytes>>'),[{'b':[1]},{'b':bytes([1])}]))
        self.assertTrue(t.same_in_domain(s,[[1],b'\x02'],[bytearray([2]),bytes([1])]))
if __name__=='__main__':unittest.main()
