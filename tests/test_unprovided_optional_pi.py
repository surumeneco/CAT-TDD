"""A receiver may accept a field absent from its provider, not undefined."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
from cat_process_composition import _link, _check_finite_connection, CompositionError


def models_and_binding(presence='optional', constraint=None, override=None):
    source={'process':'p.sender','pi_boundaries':[{'artifact':'sender.pi','peer':'p.receiver','direction':'send'}],
            'pi_operations':[{'id':'send','source_pi':'sender.pi','direction':'provide','trigger':'send'}],
            'fields':[{'id':'output.value','role':'output','source_pi':'sender.pi','presence':'required','domain':{'type':'boolean'}}],
            'rules':[{'id':'send.one','trigger':'send','when':{'literal':True},'allowed':[{'write':[{'target':'output.value','expr':{'literal':True}}]}]}]}
    target={'process':'p.receiver','pi_boundaries':[{'artifact':'receiver.pi','peer':'p.sender','direction':'receive'}],
            'pi_operations':[{'id':'receive','source_pi':'receiver.pi','direction':'accept','trigger':'receive'}],
            'fields':[{'id':'input.value','role':'input','source_pi':'receiver.pi','presence':'required','domain':{'type':'boolean'}},
                      {'id':'input.extra','role':'input','source_pi':'receiver.pi','presence':presence,'domain':{'type':'boolean'}}],
            'pi_constraints':[] if constraint is None else [constraint]}
    if override is not None:
        target['operation_presence']=[{'source_pi':'receiver.pi','operation':'receive','field':'input.extra','presence':override}]
    return {'p.sender':source,'p.receiver':target}, {'source_process':'p.sender','source_pi':'sender.pi','target_process':'p.receiver','target_pi':'receiver.pi','source_operation':'send','target_operation':'receive','field_links':[{'source_field':'output.value','target_field':'input.value'}]}


class UnprovidedOptionalPI(unittest.TestCase):
    def evaluate(self, **kwargs):
        models,binding=models_and_binding(**kwargs)
        link=_link(binding,models)
        return link,_check_finite_connection(link,models)

    def test_missing_optional_is_a_legitimate_tuple(self):
        link,relation=self.evaluate()
        self.assertEqual(link['status'],'structurally-matched')
        self.assertEqual(link['unprovided_target_fields'],['input.extra'])
        self.assertEqual(link['unmapped_target_fields'],[])
        self.assertEqual(relation['relation_status'],'proved')
        self.assertFalse(link['external_effects_verified'])

    def test_missing_and_undefined_are_distinct(self):
        for op,expected in [('is-missing','proved'),('is-present','refuted'),('is-undefined','refuted')]:
            with self.subTest(op=op):
                link,relation=self.evaluate(constraint={'op':op,'args':[{'ref':'input.extra'}]})
                self.assertEqual(relation['relation_status'],expected)
                if expected=='refuted':
                    self.assertEqual(relation['relation_counterexample'],{'input.value':True})

    def test_missing_required_or_undefined_does_not_match(self):
        for presence in ('required','undefined'):
            with self.subTest(presence=presence):
                link,relation=self.evaluate(presence=presence)
                self.assertEqual(link['status'],'inconclusive')
                self.assertEqual(link['unmapped_target_fields'],['input.extra'])
                self.assertEqual(relation['relation_status'],'inconclusive')

    def test_operation_presence_overrides_base(self):
        self.assertEqual(self.evaluate(presence='required',override='optional')[0]['status'],'structurally-matched')
        self.assertEqual(self.evaluate(presence='optional',override='required')[0]['status'],'inconclusive')
        self.assertEqual(self.evaluate(presence='required',override='absent')[1]['relation_status'],'proved')

    def test_unsafe_read_remains_inconclusive(self):
        _,relation=self.evaluate(constraint={'op':'eq','args':[{'ref':'input.extra'},{'literal':True}]})
        self.assertEqual(relation['relation_status'],'inconclusive')

    def test_unbound_source_is_not_erased(self):
        models,binding=models_and_binding()
        models['p.sender']['fields'].append({'id':'output.extra','role':'output','source_pi':'sender.pi','presence':'optional','domain':{'type':'boolean'}})
        link=_link(binding,models)
        self.assertEqual(link['status'],'inconclusive')
        self.assertEqual(link['unmapped_source_fields'],['output.extra'])

    def test_other_pi_reference_is_not_assumed_missing(self):
        _,relation=self.evaluate(constraint={'op':'is-missing','args':[{'ref':'input.other'}]})
        self.assertEqual(relation['relation_status'],'inconclusive')

    def test_invalid_presence_is_not_accepted(self):
        with self.assertRaises(CompositionError):
            self.evaluate(presence='unknown')

if __name__=='__main__':unittest.main()
