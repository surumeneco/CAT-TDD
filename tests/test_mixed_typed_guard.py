"""Typed invocation mixed with declared enum/union and resolved row carriers."""
import unittest
from catlib import typed_domain_rule as dr, independent_effect_proof as proof, semantic_types as types
import cat_compile_v2 as c
import test_guarded_typed_member_call as fixture


class MixedTypedGuard(unittest.TestCase):
    def test_mixed_carriers_preserve_totality(self):
        fields={k:{'role':role,'presence':'required','domain':types.parse(domain)} for k,role,domain in (
            ('input.raw','input','record<id:string,kind:string>'),
            ('obs.auth','observation','union<record<kind:enum{allowed},id:string>,record<kind:enum{exception},reason:enum{unauthorized,lookup_error}>>'),
            ('obs.end','observation','enum{ok,failed}'),
            ('obs.db','observation','record<rows:sequence<record<id:string,status:enum{draft,published},kind:enum{public,tourist},published:instantまたはnull,extra:json>>>'))}
        defs=fixture.GuardedTypedMemberCall().definitions()
        match='any_indices(record_get(obs.db,"rows"), "i", record_get(sequence_at(record_get(obs.db,"rows"), local.i),"status") == "published" and record_get(sequence_at(record_get(obs.db,"rows"), local.i),"id") == Value(input.raw.id) and record_get(sequence_at(record_get(obs.db,"rows"), local.i),"kind") == input.raw.kind)'
        allowed='record_get(obs.auth,"kind") == "allowed"'
        prefix=f'{allowed} and (input.raw.kind == "public" or input.raw.kind == "tourist") and Valid(input.raw.id) and obs.end == "ok"'
        def ast(text):
            expr=c.parse_expr_text(text);c._bind_member_refs(expr,fields);return expr
        for symbolic in (c._typed_rule_symbolic,proof._typed_rule_symbolic):
            for text in (f'{prefix} and {match}',f'{prefix} and not ({match})',f'(record_get(obs.auth,"kind") == "exception" and record_get(obs.auth,"reason") == "lookup_error") or ({allowed} and Valid(input.raw.id) and obs.end == "failed")'):
                with self.subTest(text=text,symbolic=symbolic):self.assertTrue(dr.prove_predicate(ast(text),fields,defs,symbolic,c.inspect_expr))
            for text in (f'{allowed} and record_get(obs.auth,"reason") == "lookup_error" and Valid(input.raw.id)',f'{allowed} and {match} and Valid(input.raw.id)',f'{prefix} and record_get(sequence_at(record_get(obs.db,"rows"), 0),"status") == "published"'):
                with self.subTest(text=text,symbolic=symbolic):
                    try: result=dr.prove_predicate(ast(text),fields,defs,symbolic,c.inspect_expr)
                    except (c.Blocked,dr.RuleError):continue
                    self.assertFalse(result)

            for ref,domain,presence in (
                ('obs.auth',types.parse('ref<Unknown>'),'required'),
                ('obs.auth',fields['obs.auth']['domain'],'optional'),
                ('obs.db',fields['obs.db']['domain'],'absent'),
                ('obs.end',fields['obs.end']['domain'],'undefined')):
                bad={**fields,ref:{**fields[ref],'domain':domain,'presence':presence}}
                with self.subTest(ref=ref,presence=presence), self.assertRaises(dr.RuleError):
                    dr.prove_predicate(ast(f'{prefix} and {match}'),bad,defs,symbolic,c.inspect_expr)

    def test_signature_uses_resolved_carriers_without_licensing_partial_reads(self):
        for domain in ('enum{allowed,exception}','stringまたはnull','union<record<id:string>,record<reason:string>>'):
            with self.subTest(domain=domain):
                self.assertEqual(dr.admitted_domain(types.parse(domain)), types.parse(domain))
        for domain in ('ref<Unknown>', 'record<Unknown>', 'sequence<ref<Unknown>>'):
            with self.subTest(domain=domain), self.assertRaises(dr.RuleError):
                dr.admitted_domain(types.parse(domain))
