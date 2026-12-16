"""PNG3 decompressed frame scanline relation, distinct from container validity."""
import unittest
import cat_compile_v2 as c
from catlib import semantic_standard as std, typed_domain_rule as dr, independent_effect_proof as ip
from test_typed_semantic_rule import definition

PROFILE='png-3/scanlines'
HEADER='record<width:integer[1..2147483647],height:integer[1..2147483647],depth:integer[1..16],color:integer[0..255],interlace:integer[0..1],palette_size:nullable<integer[1..256]>>'


class PNGScanlineRelation(unittest.TestCase):
    def valid(self,data,width,height,depth,color,interlace=0,palette_size=None):
        header=dict(width=width,height=height,depth=depth,color=color,interlace=interlace,palette_size=palette_size)
        return std.evaluate('png-scanlines-valid',[list(data),header,PROFILE])

    def test_exact_scanline_extent_and_filter(self):
        # 1x2 RGB, two scanlines, three octets per row after filter byte.
        self.assertTrue(self.valid(b'\x00\x10\x20\x30\x04\x01\x02\x03',1,2,8,2))
        for bad in (b'\x00\x10\x20\x30\x05\x01\x02\x03',
                    b'\x00\x10\x20\x30\x04\x01\x02',
                    b'\x00\x10\x20\x30\x04\x01\x02\x03\x00'):
            self.assertFalse(self.valid(bad,1,2,8,2))
        self.assertFalse(self.valid(b'',2147483647,2147483647,16,6))
        self.assertFalse(self.valid(b'\x00\x00',1,1,1,2))

    def test_packed_palette_and_inverse_filters(self):
        # Three 2-bit indices 0,1,2 with unused low bits set. Padding is not a pixel.
        self.assertTrue(self.valid(b'\x00\x1b',3,1,2,3,palette_size=3))
        self.assertFalse(self.valid(b'\x00\x1b',3,1,2,3,palette_size=2))
        self.assertFalse(self.valid(b'\x00\x1b',3,1,2,3))
        self.assertFalse(self.valid(b'\x00\x00',1,1,1,3,palette_size=3))
        # Two 8-bit indexed rows with Sub and Up: filtered octets are
        # [1,1]/[1,0], decoded rows are [1,2]/[2,2].
        self.assertTrue(self.valid(b'\x01\x01\x01\x02\x01\x00',2,2,8,3,palette_size=3))
        self.assertFalse(self.valid(b'\x01\x01\x01\x02\x01\x00',2,2,8,3,palette_size=2))
        # Average and Paeth use the reconstructed previous and current rows.
        self.assertTrue(self.valid(b'\x03\x01\x02\x04\x01\x00',2,2,8,3,palette_size=3))

    def test_adam7_empty_passes_and_per_pass_rows(self):
        # For 1x1, only pass 1 is nonempty. For 2x2, passes 1,6,7 are nonempty.
        self.assertTrue(self.valid(b'\x00\x00',1,1,8,0,1))
        raw=b'\x00\x00\x00\x01\x00\x02\x03'
        self.assertTrue(self.valid(raw,2,2,8,3,1,4))
        self.assertFalse(self.valid(raw,2,2,8,3,1,3))
        self.assertFalse(self.valid(raw+b'\0',2,2,8,3,1,4))
        # Previous rows reset at every pass, so an Up-filtered first row
        # in pass 6 uses zeros, not the last row of pass 1.
        self.assertTrue(self.valid(b'\x00\x03\x02\x03\x00\x02\x03',2,2,8,3,1,4))

    def test_typed_signature(self):
        body=f'png_scanlines_valid(x,h,"{PROFILE}")'
        for sym in (c._typed_rule_symbolic,ip._typed_rule_symbolic):
            defs={'Valid':definition('Valid',['x','h'],['bytes',HEADER],body)}
            self.assertEqual(dr.verify_definitions(defs,sym,c.inspect_expr),{'Valid'})
            with self.assertRaises((ValueError,c.Blocked,dr.RuleError)):
                dr.verify_definitions({'Valid':definition('Valid',['x','h'],['bytes','json-object'],body)},sym,c.inspect_expr)
