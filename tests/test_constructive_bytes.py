"""Constructive bytes membership is a relation, not a selected witness."""
import json,os,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'.cat-system'/'scripts'))
from cat_compile_v2 import (Blocked,load,render_model_markdown,parse_expr_text,
    _effect_totality_checks,selection_vectors,expand_cases,emit_vitest)
from cat_model_conformance import validate
from catlib.independent_effect_proof import _certifies
from catlib import semantic_types as typed
from test_domain_rule_responsibility import fixture
R='result_where("bytes","r",bytes_equal(local.r,octets_bytes([1,2])) or bytes_equal(local.r,octets_bytes([2,1])),octets_bytes([1,2]))'
class ConstructiveBytes(unittest.TestCase):
    def proof(self,expr,ok,target='bytes',presence='required'):
        f={'input.x':{'role':'input','presence':presence,'domain':typed.parse('bytes')},
           'output.value':{'role':'output','domain':typed.parse(target)}}
        w={'target':'output.value','expr':parse_expr_text(expr)}
        r={'id':'test','source_artifact':'test','trigger':'test','when':parse_expr_text('true'),'allowed':[{'write':[w]}]}
        self.assertEqual(next(iter(_effect_totality_checks([r],f,{}).values()))['result']=='proved',ok)
        self.assertEqual(_certifies(r,w,f,{}, {'input.x':presence}),ok)
    def test_witness_and_carrier(self):
        self.proof(R,True)
        self.proof('result_where("bytes","r",not bytes_equal(local.r,octets_bytes([])),octets_bytes([0]))',True)
        self.proof('result_where("bytes","r",bytes_equal(local.r,input.x),input.x)',True)
        self.proof('result_where("bytes","r",bytes_equal(local.r,input.x),input.x)',False,presence='optional')
        self.proof('result_where("bytes","r",bytes_equal(local.r,octets_bytes([1,2])),octets_bytes([0]))',False)
        self.proof(R,False,target='sequence<integer[0..255]>')
        self.proof('result_where("bytes","r",not bytes_equal(local.r,octets_bytes([])),octets_bytes([]))',False)
        self.proof('result_where("bytes","r",local.r == local.r,octets_bytes([]))',False)
        self.proof('result_where("bytes","r",bytes_equal(local.r,local.r),local.r)',False)
        self.proof('result_where("bytes","r",bytes_equal(local.r,octets_bytes([256])),octets_bytes([]))',False)
    def test_model_vectors_and_real_vitest_smoke(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td);p,pi,tce,_=fixture(root)
            pi.write_text(pi.read_text(encoding='utf-8').replace('output.accepted | send | boolean','output.accepted | send | bytes'),encoding='utf-8')
            tce.write_text(tce.read_text(encoding='utf-8').replace('output.accepted = true','output.accepted = '+R).replace('output.accepted = false','output.accepted = octets_bytes([])'),encoding='utf-8')
            m=load(p,pi,tce,allow_partial=True);self.assertEqual(m['status'],'confirmed',m.get('unverified_effect_ids'))
            for name,body in [('Model.json',json.dumps(m)),('Model.md',render_model_markdown(m))]:
                path=root/name;path.write_text(body,encoding='utf-8');self.assertEqual(validate(p,pi,tce,path)['status'],'passed')
            vectors=selection_vectors(m)
            accept=next(c for c in expand_cases(m,vectors) if c['input']['input.enabled'])
            alt=accept['allowed'][0];self.assertNotIn('output.accepted',alt['output'])
            relation=alt['relations']['output.accepted'];self.assertEqual(relation['carrier'],{'type':'bytes'})
            self.assertEqual(relation['predicate']['op'],'or')
            self.assertNotIn('witness',relation)
            binding=root/'binding.json'
            data={'schema':'cat-test-driver/v2','process':m['process'],'driver':'./driver','output_operation_transport':'js-driver-provide/v1'}
            binding.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaisesRegex(Blocked,'js-driver-octets/v1'):emit_vitest(m,vectors,binding)
            binding.write_text(json.dumps({**data,'bytes_transport':'js-driver-octets/v1'}),encoding='utf-8')
            generated=emit_vitest(m,vectors,binding);self.assertIn('bytes-equal',generated)
            smoke=os.environ.get('CAT_CONSTRUCTIVE_BYTES_VITEST_SMOKE_DIR')
            if smoke:
                dest=Path(smoke);dest.mkdir(parents=True,exist_ok=True)
                (dest/'Generated.test.ts').write_text(generated,encoding='utf-8')
                (dest/'driver.ts').write_text("""export function createDriver(){
  let ready=false;
  return {
    async prepare(state:Record<string,unknown>){ready=Boolean(state['state.ready']);},
    async observeState(){return {'state.ready':ready};},
    async trigger(_id:string,input:Record<string,unknown>){
      if(!input['input.enabled'])return {'output.accepted':[]};
      ready=true;
      const mode=process.env.CAT_BYTES_MODE;
      const v=mode==='alternate'?[2,1]:mode==='typed'?new Uint8Array([1,2]):mode==='wrong'?[1,1]:
        mode==='invalid'?[1,256]:mode==='sparse'?[1,,2]:mode==='empty'?[]:[1,2];
      return {'output.accepted':v};
    }
  };
}
""",encoding='utf-8')
if __name__=='__main__':unittest.main()
