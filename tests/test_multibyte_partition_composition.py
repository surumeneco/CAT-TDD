"""J11 format-shaped but format-independent chunk-envelope contrasts.

BE: four length octets, four type octets, body, four opaque trailer octets.
LE: four type octets, four length octets, body, an alignment octet if odd.
These isolate the region layout needed by CAT59; they do not define full
PNG/WebP validity, CRCs, file headers, MIME recognition or product approval.
"""
import json
import tempfile
import unittest
from pathlib import Path

import cat_compile_v2 as c
import cat_model_conformance as conformance
import cat_flow
from catlib import typed_domain_rule as dr, semantic_types as types
from catlib import independent_effect_proof as independent
from test_domain_rule_responsibility import fixture, front
from test_typed_structured_bytes import definitions, S, I, IS, RESULT

A='sequence_at(boundaries,local.k)'
B='sequence_at(boundaries,local.k+1)'


def at(s,i):return f'sequence_at({s},{i})'


def offset(i,k):return f'({i}+{k})' if k else i


def legal(s,i):return f'{i}>=0 and {i}<length({s})'


def layout_rows(endian):
    little=endian=='little'
    header=8 if little else 12
    length_at=4 if little else 0
    tag_at=0 if little else 4
    tag=b'EXIF' if little else b'eXIf'
    positions=[offset('i',length_at+k) for k in range(4)]
    length='+'.join(f'{256**(k if little else 3-k)}*{at("s",j)}'
                    for k,j in enumerate(positions))
    width=f'{header}+({length})'+(f'+({length})%2' if little else '')
    # One-element slice, rather than searching all N positions for a
    # known adjacent offset: use the precondition and existing slice bounds.
    step=('sum_indices(sequence_slice(s,i,i+1),"once",0,'+
          ' and '.join(legal('s',j) for j in positions)+','+width+')')
    region=('local.k+1>=0 and local.k+1<length(boundaries) and '+
            f'{A}>=0 and {A}<{B} and {B}<=length(s)')
    tag_positions=[offset(A,tag_at+k) for k in range(4)]
    tag_bounds=' and '.join(legal('s',j)+f' and {j}<{B}' for j in tag_positions)
    is_tag=' and '.join(at('s',j)+f'=={v}' for j,v in zip(tag_positions,tag))
    selected=f'{region} and {tag_bounds}'
    rows=[
        ('Step',[('s',S),('i',I)],I,step,'i>=0 and i<length(s)'),
        ('Lengths',[('s',S)],IS,'filter_map_indices(s,"i",true,Step(s,local.i))',None),
        ('Offsets',[('s',S)],IS,'partition_offsets(Lengths(s))',None),
    ]
    if little:
        rows += [
            ('HasTag',[('s',S),('boundaries',IS)],'boolean',
             f'any_indices(boundaries,"k",{selected} and {is_tag})',None),
            ('Valid',[('b','bytes')],'boolean',
             'length(Offsets(bytes_octets(b)))>0 and not HasTag(bytes_octets(b),Offsets(bytes_octets(b)))',None),
        ]
    else:
        rows += [
            ('Kept',[('s',S),('boundaries',IS)],S,
             f'sequence_flatten(filter_map_indices(boundaries,"k",{selected} and not ({is_tag}),sequence_slice(s,{A},{B})))',None),
            ('Valid',[('b','bytes')],'boolean','length(Offsets(bytes_octets(b)))>0',None),
            ('Transform',[('b','bytes')],'bytes',
             'octets_bytes(Kept(bytes_octets(b),Offsets(bytes_octets(b))))',None),
            ('Result',[('b','bytes')],RESULT,'{"valid":Valid(b),"data":Transform(b)}',None),
        ]
    return rows


def make_chunk(tag,data,endian,tail=b'\x9a\x12\x00\xff'):
    size=len(data).to_bytes(4,endian)
    if endian=='little':
        return tag+size+data+(b'\x00' if len(data)%2 else b'')
    return size+tag+data+tail


def oracle(raw,endian):
    little=endian=='little'
    offsets=[0];kept=bytearray();has_tag=False
    while offsets[-1]<len(raw):
        a=offsets[-1]
        if len(raw)-a<(8 if little else 12):return [],[],False
        header=raw[a:a+8]
        length=int.from_bytes(header[4:8] if little else header[:4],endian)
        b=a+(8 if little else 12)+length+(length%2 if little else 0)
        if b>len(raw):return [],[],False
        tag=header[:4] if little else header[4:8]
        hit=tag==(b'EXIF' if little else b'eXIf')
        has_tag|=hit
        if not hit:kept.extend(raw[a:b])
        offsets.append(b)
    return offsets,list(kept),not (little and has_tag)


class MultibytePartitionComposition(unittest.TestCase):
    def test_concrete_and_independent_proof(self):
        for endian in ('big','little'):
            with self.subTest(endian=endian):
                rows=layout_rows(endian);defs=definitions(rows)
                for proof in (c._typed_rule_symbolic,independent._typed_rule_symbolic):
                    self.assertEqual(dr.verify_definitions(defs,proof,c.inspect_expr),set(defs))
                    # Removing the bound on one actual length-byte read is
                    # not repaired by the declared result type.
                    name,params,result,step,pre=rows[0]
                    bad=step.replace(legal('s',offset('i',7 if endian=='little' else 3)),'true',1)
                    self.assertNotEqual(bad,step)
                    with self.assertRaises((c.Blocked,dr.RuleError,types.DomainError)):
                        dr.verify_definitions(definitions([(name,params,result,bad,pre),*rows[1:]]),proof,c.inspect_expr)
                tag=b'EXIF' if endian=='little' else b'eXIf'
                kept=make_chunk(b'DATA',b'\x00\xff\x01',endian)
                removed=make_chunk(tag,b'abcde',endian)
                same_prefix=make_chunk(tag[:3]+b'X',b'\x9a\x00',endian)
                mixed=kept+removed+same_prefix
                large=make_chunk(b'DATA',bytes(range(256))+b'\x11',endian)
                invalid_header=(b'DATA'+b'\xff'*4 if endian=='little' else b'\xff'*4+b'DATA'+b'\x00'*4)
                samples=[b'',kept,removed,same_prefix,mixed,large,invalid_header,
                         *[mixed[:i] for i in range(1,len(mixed))]]
                expr=c.parse_expr_text('Offsets(bytes_octets(input.value))')
                valid=c.parse_expr_text('Valid(input.value)')
                result=c.parse_expr_text('Result(input.value)') if endian=='big' else None
                for raw in samples:
                    expected,retained,accepted=oracle(raw,endian)
                    env={'input.value':list(raw)}
                    self.assertEqual(c.eval_expr(expr,env,defs),expected)
                    self.assertIs(c.eval_expr(valid,env,defs),bool(expected) and accepted)
                    if result is not None:
                        self.assertEqual(c.eval_expr(result,env,defs),
                                         {'valid':bool(expected),'data':retained})
                if endian=='big':
                    self.assertEqual(c.eval_expr(result,{'input.value':mixed},defs),
                                     {'valid':True,'data':list(kept+same_prefix)})
                else:
                    self.assertFalse(c.eval_expr(valid,{'input.value':mixed},defs))
                    self.assertTrue(c.eval_expr(valid,{'input.value':kept+same_prefix},defs))

    def test_source_closure_model_vectors(self):
        for endian in ('big','little'):
            with self.subTest(endian=endian), tempfile.TemporaryDirectory() as td:
                root=Path(td);p,pi,tce,rule=fixture(root)
                output=RESULT if endian=='big' else 'boolean'
                pi.write_text(pi.read_text(encoding='utf-8').replace('input.enabled | receive | boolean',
                    'input.value | receive | bytes').replace('| input.extra | receive | boolean | optional |\n','')
                    .replace('output.accepted | send | boolean',f'output.accepted | send | {output}'),encoding='utf-8')
                table=''.join('| '+name+' | '+', '.join(q+': '+d for q,d in params)
                    +' | `'+body+'` | '+result+' | '+(pre or '—')+' |\n'
                    for name,params,result,body,pre in layout_rows(endian))
                rule.write_text(front('domain-rule','demo.domain')+
                    '\n# Domain Rule: multibyte partition\n## Definitions\n'
                    '| ID | Parameters | Expression | Result Domain | Precondition |\n'
                    '| --- | --- | --- | --- | --- |\n'+table,encoding='utf-8')
                h=tce.read_text(encoding='utf-8').split('| demo.accept |')[0].replace(
                    '  - demo.process.pi\n','  - demo.process.pi\n  - demo.domain\n')
                yes='Result(input.value)' if endian=='big' else 'true'
                no='Result(input.value)' if endian=='big' else 'false'
                tce.write_text(h+f'| demo.accept | submit | `Valid(input.value)` | 1 | `output.accepted = {yes}` |\n'
                    f'| demo.reject | submit | `not Valid(input.value)` | 1 | `output.accepted = {no}` |\n',encoding='utf-8')
                model=c.load(p,pi,tce,rule,allow_partial=True)
                self.assertEqual(model['status'],'confirmed',model.get('unverified_effect_ids'))
                self.assertEqual(len(c.expand_cases(model,c.selection_vectors(model))),2)
                work={'id':'demo.work','scope':{'process_ids':['demo.process']},
                      'compilation':{'process':p.name,'pi':pi.name,'tce':tce.name,
                                     'domain_rule':rule.name,'allow_partial':True,'allow_draft':False}}
                wp=root/'Work.json';wp.write_text(json.dumps(work),encoding='utf-8')
                self.assertEqual(cat_flow.conformance_work(wp,work,'process-closure')['status'],'passed')
                for name,body in [('Model.json',json.dumps(model)),('Model.md',c.render_model_markdown(model))]:
                    out=root/name;out.write_text(body,encoding='utf-8')
                    self.assertEqual(conformance.validate(p,pi,tce,out,rule)['status'],'passed')

if __name__=='__main__':unittest.main()
