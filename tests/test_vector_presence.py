#!/usr/bin/env python3
"""Regression: explicit operation Presence is never silently normalized to a value."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
import cat_compile_v2 as compiler


def model(presence='optional'):
    return {
        'schema': 'cat-test-model/v2', 'process':'demo.process',
        'status':'confirmed','triggers':[{'id':'submit','origin':'demo.pi'}],
        'fields':[
            {'id':'input.flag','role':'input','source_pi':'demo.pi','presence':'required','domain':{'type':'boolean'}},
            {'id':'state.ready','role':'state','domain':{'type':'boolean'}},
            {'id':'output.ok','role':'output','source_pi':'demo.pi','presence':'required','domain':{'type':'boolean'}},
        ],
        'pi_operations':[{'id':'submit.op','direction':'accept','trigger':'submit','source_pi':'demo.pi'}],
        'operation_presence':[{'operation':'submit.op','field':'input.flag','presence':presence,'source_pi':'demo.pi'}],
        'definitions':[],'pi_constraints':[],
        'rules':[{'id':'demo.rule','trigger':'submit','when':{'literal':True},
                  'allowed':[{'write':[{'target':'output.ok','expr':{'literal':True}}],
                              'unchanged':['state.ready'],'absent_outputs':[]}]}],
    }


def vectors(*cases):
    return {'schema':compiler.V,'process':'demo.process','cases':list(cases)}


def case(input_,operation=None):
    out={'id':'case.demo.rule','trigger':'submit','input':input_,
         'state':{'state.ready':False}}
    if operation is not None:out['operation']=operation
    return out


class ExplicitPresenceVectorTest(unittest.TestCase):
    def test_optional_missing_is_preserved_and_queue_accepts_explicit_witness(self):
        m=model('optional')
        v=vectors(case({}))
        expanded=compiler.expand_cases(m,v)
        self.assertEqual(expanded[0]['input'],{})
        self.assertTrue(expanded[0]['allowed'][0]['output']['output.ok'])
        q=compiler.make_queue(m,v,b'fixed-model',b'fixed-vectors')
        self.assertEqual(q['items'][0]['model_ref'],'demo.rule')

    def test_explicit_undefined_is_not_null_or_missing(self):
        m=model('undefined')
        value={'$cat_presence':'undefined'}
        expanded=compiler.expand_cases(m,vectors(case({'input.flag':value})))
        self.assertEqual(expanded[0]['input']['input.flag'],value)
        for payload in ({}, {'input.flag':None},{'input.flag':False}):
            with self.subTest(payload=payload):
                with self.assertRaises(compiler.Blocked):
                    compiler.expand_cases(m,vectors(case(payload)))

    def test_literal_json_object_named_like_presence_marker_is_data(self):
        marker={'$cat_presence':'undefined'}
        for presence in ('required','optional'):
            for root in ('value','object'):
                with self.subTest(presence=presence,root=root):
                    m=model(presence)
                    m['fields'][0]['domain']={'type':'json','root':root}
                    v=vectors(case({'input.flag':marker}))
                    expanded=compiler.expand_cases(m,v)
                    self.assertEqual(expanded[0]['input']['input.flag'],marker)
                    with tempfile.TemporaryDirectory() as td:
                        binding=Path(td)/'binding.json'
                        binding.write_text(json.dumps({'schema':compiler.D,'process':'demo.process','driver':'./driver'}))
                        with self.assertRaisesRegex(compiler.Blocked,'explicit JSON/instant binding'):
                            compiler.emit_vitest(m,v,binding)

    def test_presence_marker_literal_cannot_bypass_boolean_domain(self):
        m=model('required')
        with self.assertRaisesRegex(compiler.Blocked,'out of domain'):
            compiler.expand_cases(m,vectors(case({'input.flag':{'$cat_presence':'undefined'}})))

    def test_operation_override_does_not_rewrite_domain(self):
        m=model('absent')
        compiler.expand_cases(m,vectors(case({})))
        with self.assertRaisesRegex(compiler.Blocked,'Presence'):
            compiler.expand_cases(m,vectors(case({'input.flag':False})))

    def test_guard_may_not_read_missing_input_without_explicit_semantics(self):
        m=model('optional')
        m['rules'][0]['when']={'ref':'input.flag'}
        with self.assertRaisesRegex(compiler.Blocked,'reads missing'):
            compiler.expand_cases(m,vectors(case({})))

    def test_ambiguous_operation_requires_explicit_binding(self):
        m=model('optional')
        m['pi_operations'].append({'id':'other.op','direction':'accept',
                                   'trigger':'submit','source_pi':'demo.pi'})
        with self.assertRaisesRegex(compiler.Blocked,'ambiguous accepted'):
            compiler.expand_cases(m,vectors(case({})))
        self.assertEqual(len(compiler.expand_cases(m,vectors(case({},'submit.op')))),1)

    def test_output_presence_requires_explicit_provide_operation(self):
        m=model('required')
        m['pi_operations'].append({'id':'reply.op','direction':'provide',
                                   'trigger':'submit','source_pi':'demo.pi'})
        m['operation_presence'].append({'operation':'reply.op','field':'output.ok',
                                        'presence':'optional','source_pi':'demo.pi'})
        with self.assertRaisesRegex(compiler.Blocked,'output_operation'):
            compiler.expand_cases(m,vectors(case({'input.flag':True})))
        witness=case({'input.flag':True});witness['output_operation']='reply.op'
        self.assertEqual(len(compiler.expand_cases(m,vectors(witness))),1)
        m['operation_presence'][-1]['presence']='absent'
        with self.assertRaisesRegex(compiler.Blocked,'absent output emitted'):
            compiler.expand_cases(m,vectors(witness))

    def test_required_provided_output_cannot_be_silently_absent(self):
        m=model('required')
        m['pi_operations'].append({'id':'reply.op','direction':'provide',
                                   'trigger':'submit','source_pi':'demo.pi'})
        witness=case({'input.flag':True});witness['output_operation']='reply.op'
        m['rules'][0]['allowed'][0]['write']=[]
        with self.assertRaisesRegex(compiler.Blocked,'required output missing'):
            compiler.expand_cases(m,vectors(witness))

    def test_automatic_witness_refuses_nonrequired_presence(self):
        with self.assertRaisesRegex(compiler.Blocked,'non-required operation Presence'):
            compiler.selection_vectors(model('optional'))

    def test_undefined_renderer_requires_transport_binding(self):
        m=model('undefined');v=vectors(case({'input.flag':{'$cat_presence':'undefined'}}))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'binding.json'
            p.write_text(json.dumps({'schema':compiler.D,'process':'demo.process','driver':'./driver'}))
            with self.assertRaisesRegex(compiler.Blocked,'undefined transport binding'):
                compiler.emit_vitest(m,v,p)


    def test_explicit_js_undefined_transport_generates_real_undefined_input(self):
        m=model('undefined');v=vectors(case({'input.flag':{'$cat_presence':'undefined'}}))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'binding.json'
            p.write_text(json.dumps({'schema':compiler.D,'process':'demo.process',
                'driver':'./driver','undefined_transport':'js-undefined/v1'}))
            content=compiler.emit_vitest(m,v,p)
            self.assertIn('decodeUndefinedInput(rawInput, ["input.flag"])',content)
            self.assertIn('decoded[id] = undefined',content)
            self.assertIn('driver as {undefinedTransport?: string}',content)
            self.assertIn('toBe("js-undefined/v1")',content)
            self.assertIn('hasOwnProperty.call(input, "input.flag")',content)
            self.assertIn('input["input.flag"]).toBeUndefined()',content)
            self.assertEqual(content,compiler.emit_vitest(m,v,p))

    def test_exact_runner_preserves_received_peer_operation_presence(self):
        # Real Source: one accepted PI and a second PI with a provided
        # operation bound to the same Trigger. Its receive field is a reply,
        # not a new accept. Both renderers use the common exact runner carrier.
        from test_cat_compile_readable import write_v2
        from cat_model_conformance import validate
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce=write_v2(root,False)
            peer=root/'PeerPI.md'
            p.write_text(p.read_text(encoding='utf-8')
                .replace('| state.ready | boolean |\n','')
                .replace('\n| demo.process.pi |\n','\n| demo.process.pi |\n| demo.process.peer |\n'),encoding='utf-8')
            peer.write_text(pi.read_text(encoding='utf-8')
                .replace('id: demo.process.pi','id: demo.process.peer')
                .replace('demo.user','demo.peer')
                .replace('input.enabled','input.peer')
                .replace('output.accepted','output.query')
                .replace('| submit_op | accept | submit |','| peer_op | provide | submit |')
                +'\n## Operation presence\n| Operation | Field | Presence |\n| --- | --- | --- |\n'
                +'| peer_op | input.peer | undefined |\n',encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8')
                .replace('refs: ["demo.process.pi"]','refs: ["demo.process.pi", "demo.process.peer"]')
                .replace('state.ready = true; ','')
                .replace('output.accepted = true'+chr(96),'output.accepted = true; output.query = true'+chr(96))
                .replace('output.accepted = false'+chr(96),'output.accepted = false; output.query = false'+chr(96)),encoding='utf-8')
            for source in (p,pi,peer,tce):
                source.write_text(source.read_text(encoding='utf-8').replace('status: draft','status: confirmed')
                    .replace("decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            m=compiler.load(p,[pi,peer],tce,allow_draft=False)
            model_path=root/'Model.json';model_path.write_text(json.dumps(m),encoding='utf-8')
            self.assertEqual(validate(p,[pi,peer],tce,model_path)['status'],'passed')
            v=compiler.selection_vectors(m)
            expanded=compiler.expand_cases(m,v)
            self.assertEqual(len(expanded),2)
            self.assertTrue(all(c['input']['input.peer']=={'$cat_presence':'undefined'} for c in expanded))
            transported=compiler.exact_runner_cases(m,v,expanded)
            self.assertEqual([c['input']['input.peer'] for c in transported],[['undefined'],['undefined']])
            self.assertEqual([c['input']['input.enabled'] for c in transported],
                             [['boolean',c['input']['input.enabled']] for c in expanded])

    def test_direct_callable_cannot_collapse_unframed_operation_inventory(self):
        # Compiler legacy vectors may omit output_operation even when
        # the Source declares multiple provided operations. Absence of a
        # vector transport tag is not a unique semantic direct-call cut.
        from test_cat_compile_readable import write_v2
        from cat_model_conformance import validate
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            p,pi,tce=write_v2(root,False)
            p.write_text(p.read_text(encoding='utf-8').replace('| state.ready | boolean |\n',''),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('state.ready = true; ',''),encoding='utf-8')
            for source in (p,pi,tce):
                source.write_text(source.read_text(encoding='utf-8').replace('status: draft','status: confirmed')
                    .replace("decision_ref: ''",'decision_ref: https://example.org/approved'),encoding='utf-8')
            original=pi.read_text(encoding='utf-8')
            binding=root/'Binding.json'
            binding.write_text(json.dumps({'schema':compiler.D,'process':'demo.process','driver':'../subject.ts',
                'direct_callable':{'export':'submit','parameters':['input.enabled'],
                                   'return_fields':{'accepted':'output.accepted'}}}),encoding='utf-8')
            for providers in ('','| reply | provide | — |',
                              '| reply | provide | — |\n| other_reply | provide | — |'):
                with self.subTest(providers=providers):
                    pi.write_text(original.replace('| submit_op | accept | submit |',
                        '| submit_op | accept | submit |'+('\n'+providers if providers else '')),encoding='utf-8')
                    m=compiler.load(p,pi,tce,allow_draft=False)
                    mp=root/'Model.json';mp.write_text(json.dumps(m),encoding='utf-8')
                    self.assertEqual(validate(p,pi,tce,mp)['status'],'passed')
                    v=compiler.selection_vectors(m)
                    self.assertTrue(all('output_operation' not in c and 'output_operations' not in c
                                        for c in compiler.expand_cases(m,v)))
                    if 'other_reply' in providers:
                        with self.assertRaisesRegex(compiler.Blocked,'direct callable requires a unique PI operation cut'):
                            compiler.emit_vitest(m,v,binding)
                    else:
                        self.assertIn('subject.ts',compiler.emit_vitest(m,v,binding))

    def test_wrong_undefined_transport_is_blocked_even_with_correct_presence(self):
        m=model('undefined');v=vectors(case({'input.flag':{'$cat_presence':'undefined'}}))
        for transport in (None,'json-null/v1','fake',''):
            with self.subTest(transport=transport),tempfile.TemporaryDirectory() as td:
                binding={'schema':compiler.D,'process':'demo.process','driver':'./driver'}
                if transport is not None:binding['undefined_transport']=transport
                p=Path(td)/'binding.json'
                p.write_text(json.dumps(binding))
                with self.assertRaises(compiler.Blocked):
                    compiler.emit_vitest(m,v,p)

    def test_ordinary_presence_does_not_require_undefined_transport(self):
        m=model('required');v=vectors(case({'input.flag':True}))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'binding.json'
            p.write_text(json.dumps({'schema':compiler.D,'process':'demo.process','driver':'./driver'}))
            rendered=compiler.emit_vitest(m,v,p)
            self.assertNotIn('decodeUndefinedInput',rendered)
            self.assertNotIn('undefinedTransport',rendered)


    def test_provided_output_operation_requires_explicit_driver_method(self):
        m=model('required')
        m['pi_operations'].append({'id':'reply.op','direction':'provide',
                                   'trigger':'submit','source_pi':'demo.pi'})
        witness=case({'input.flag':True});witness['output_operation']='reply.op'
        v=vectors(witness)
        self.assertEqual(compiler.expand_cases(m,v)[0]['output_operation'],'reply.op')
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/'binding.json'
            p.write_text(json.dumps({'schema':compiler.D,'process':'demo.process',
                                     'driver':'./driver'}))
            with self.assertRaisesRegex(compiler.Blocked,'output-operation'):
                compiler.emit_vitest(m,v,p)
            p.write_text(json.dumps({'schema':compiler.D,'process':'demo.process',
                'driver':'./driver','output_operation_transport':'js-driver-provide/v1'}))
            rendered=compiler.emit_vitest(m,v,p)
            self.assertIn('driver as {outputOperationTransport?: string}',rendered)
            self.assertIn('triggerProvidedOperation',rendered)
            self.assertIn('("reply.op","submit",input)',rendered)
            self.assertNotIn('await driver.trigger("submit", input)',rendered)
            self.assertEqual(rendered,compiler.emit_vitest(m,v,p))

    def test_unique_source_provide_operation_can_be_selected_for_required_output(self):
        m=model('required')
        m['pi_operations'].append({'id':'reply.op','direction':'provide',
                                   'trigger':'submit','source_pi':'demo.pi'})
        m['operation_presence'].append({'operation':'reply.op','field':'output.ok',
                                        'presence':'required','source_pi':'demo.pi'})
        selected=compiler.selection_vectors(m)
        self.assertEqual([x['output_operation'] for x in selected['cases']],['reply.op'])
        self.assertEqual(len(compiler.expand_cases(m,selected)),1)
        m['pi_operations'].append({'id':'another.reply','direction':'provide',
                                   'trigger':'submit','source_pi':'demo.pi'})
        with self.assertRaisesRegex(compiler.Blocked,'ambiguous provided'):
            compiler.selection_vectors(m)

    def test_unrecognized_output_operation_transport_never_passes(self):
        m=model('required')
        m['pi_operations'].append({'id':'reply.op','direction':'provide',
                                   'trigger':'submit','source_pi':'demo.pi'})
        witness=case({'input.flag':True});witness['output_operation']='reply.op'
        for mode in ('none','json/v1','',None):
            with self.subTest(mode=mode),tempfile.TemporaryDirectory() as td:
                binding={'schema':compiler.D,'process':'demo.process','driver':'./driver'}
                if mode is not None:binding['output_operation_transport']=mode
                p=Path(td)/'binding.json';p.write_text(json.dumps(binding))
                with self.assertRaises(compiler.Blocked):
                    compiler.emit_vitest(m,vectors(witness),p)


if __name__=='__main__':unittest.main()
