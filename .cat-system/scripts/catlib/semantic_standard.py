"""Explicit standard value operations; no product code, arbitrary hooks, or I/O context.

The literal runtime profile selects the tested semantics. A missing or different
runtime is an evaluation failure, not a value of the specified result Domain.
The type signatures are shared; the two proof engines must prove containment of
all actual operands, rather than treating a successful sample as totality.
"""
import json
import os
import shutil
import subprocess
from catlib import semantic_types as types, semantic_json_instant as jt, semantic_document as document, semantic_deflate as deflate, semantic_png as png

PROFILE = 'node-22.16.0'
VERSIONS = {'node':'22.16.0','ada':'2.9.2','icu':'77.1','unicode':'16.0','cldr':'47.0','v8':'12.4.254.21-node.26'}
PAIRS = 'sequence<record<name:string,value:string>>'
JSON_PATH = 'sequence<union<string,integer[0..]>>'
JSON_ENTRIES = 'sequence<record<path:'+JSON_PATH+',value:json>>'
GRAPH_EDGES = 'sequence<record<from:string,to:string>>'
JSON_ARRAY_VIEW = 'union<record<kind:enum{array},items:sequence<json>>,record<kind:enum{other}>>'
JSON_OBJECT_VIEW = 'union<record<kind:enum{object},members:sequence<record<key:string,value:json>>>,record<kind:enum{other}>>'
URL = 'nullable<record<href:string,origin:string,protocol:string,username:string,password:string,host:string,hostname:string,port:string,pathname:string,search:string,hash:string,query:'+PAIRS+'>>'
OPS = frozenset(('unicode-nfkc','unicode-lower','utf8-byte-length','whatwg-usv-string','whatwg-form-parse','whatwg-form-encode','whatwg-form-usv','whatwg-url-parse','json-object-merge','exact-equal','same-multiset','utf16-units','json-text-stable','json-tree-entries','directed-acyclic','json-encode','hocon-document','xml-document','css-document','raster-decode','zlib-stream','png-scanlines-valid','json-array-items','json-object-members','json-view'))


def _json_shape(d):
    """A structural JSON view cannot distinguish equal number spellings,
    reinterpret arrays as bytes or sets, or resolve an external name."""
    kind=d.get('type')
    if kind in ('json','boolean','string','null'):return True
    if kind=='enum':return all(type(x) is str for x in d['values'])
    if kind=='nullable':return _json_shape(d['of'])
    if kind=='sequence':return _json_shape(d['element'])
    if kind=='record':
        return (d.get('resolved') is True and all(f['presence'] in ('required','optional')
                and _json_shape(f['domain']) for f in d['fields']))
    return False


def signature(op,args):
    """Return argument/result Domains only for the explicitly admitted operation."""
    if op=='json-view':
        if len(args)!=2 or set(args[0])!={'literal'} or type(args[0]['literal']) is not str:return None
        domain=types.parse(args[0]['literal'])
        if not _json_shape(domain):return None
        result=types.parse('union<record<kind:enum{match},value:'+args[0]['literal']+'>,record<kind:enum{other}>>')
        types.validate(result)
        return ([types.parse('string'),types.parse('json')],result)
    if op=='png-scanlines-valid':
        if len(args)!=3 or args[-1]!={'literal':png.PROFILE}:return None
        return ([types.parse('bytes'),types.parse(png.HEADER),types.parse('string')],types.parse('boolean'))
    if op=='zlib-stream':
        if len(args)!=3 or args[-1]!={'literal':deflate.PROFILE}:return None
        return ([types.parse('bytes'),types.parse('integer[0..]'),types.parse('string')],types.parse(deflate.RESULT))
    if op in ('css-document','raster-decode'):
        operand,choice,profile,result=('string','enum{stylesheet,declarations,values}',document.CSS,document.CSS_RESULT) if op=='css-document' else ('bytes','enum{JPEG,PNG,WEBP}',document.RASTER,document.RASTER_RESULT)
        if len(args)!=3 or args[-1]!={'literal':profile}:return None
        return ([types.parse(operand),types.parse(choice),types.parse('string')],types.parse(result))
    if op in ('hocon-document','xml-document'):
        operand,profile,result=('string',document.HOCON,document.HOCON_RESULT) if op=='hocon-document' else ('bytes',document.XML,document.XML_RESULT)
        if len(args)!=2 or args[-1]!={'literal':profile}:return None
        return ([types.parse(operand),types.parse('string')],types.parse(result))
    if op in ('exact-equal','same-multiset'):
        if len(args)!=3 or set(args[0])!={'literal'} or type(args[0]['literal']) is not str:return None
        from catlib.semantic_collection_relation import _equality_total
        from catlib.typed_domain_rule import _resolved_carrier
        try:domain=types.parse(args[0]['literal'])
        except types.DomainError:return None
        if not _resolved_carrier(domain) or not _equality_total(domain):return None
        if op=='same-multiset' and domain.get('type')!='sequence':return None
        return ([types.parse('string'),domain,domain],types.parse('boolean'))
    structural={'json-text-stable':('json','boolean'),'json-tree-entries':('json',JSON_ENTRIES),
                'directed-acyclic':(GRAPH_EDGES,'boolean'),'json-array-items':('json',JSON_ARRAY_VIEW),
                'json-object-members':('json',JSON_OBJECT_VIEW)}
    if op in structural:
        a,b=structural[op]
        return ([types.parse(a)],types.parse(b)) if len(args)==1 else None
    if op=='utf16-units':
        return ([types.parse('string')],types.parse('sequence<integer[0..65535]>')) if len(args)==1 else None
    if op=='json-encode':
        return ([types.parse('json')],types.parse('string')) if len(args)==1 else None
    if op=='json-object-merge':
        return ([types.parse('json-object')]*2,types.parse('json-object')) if len(args)==2 else None
    contracts={
        'unicode-nfkc':(['string'],'string'), 'unicode-lower':(['string'],'string'), 'utf8-byte-length':(['string'],'integer[0..]'),
        'whatwg-usv-string':(['string'],'string'), 'whatwg-form-parse':(['string'],PAIRS),
        'whatwg-form-encode':([PAIRS],'string'), 'whatwg-form-usv':([PAIRS],PAIRS), 'whatwg-url-parse':(['string','nullable<string>'],URL),
    }
    if op not in contracts:return None
    operands,result=contracts[op]
    if len(args)!=len(operands)+1 or args[-1]!={'literal':PROFILE}:return None
    return ([types.parse(x) for x in operands]+[types.parse('string')],types.parse(result))


# All invocations run this fixed program. The artifact supplies data only.
# URL parsing never resolves the network; parse errors are explicit null.
# Raw form input is not URLSearchParams's optional '?' wrapper; prefix '?' to
# consume exactly that wrapper and keep a literal initial '?' in the data.
_NODE = r'''
const fs = require('node:fs');
const {toUSVString} = require('node:util');
const {op, args, versions} = JSON.parse(fs.readFileSync(0, 'utf8'));
for (const [k,v] of Object.entries(versions)) {
  if (process.versions[k] !== v) throw new Error('CAT standard runtime mismatch: '+k);
}
const pairs = params => Array.from(params, ([name,value]) => ({name,value}));
let result;
switch (op) {
  case 'unicode-nfkc': result = args[0].normalize('NFKC'); break;
  case 'unicode-lower': result = args[0].toLowerCase(); break;
  case 'utf8-byte-length': result = Buffer.byteLength(args[0], 'utf8'); break;
  case 'whatwg-usv-string': result = toUSVString(args[0]); break;
  case 'whatwg-form-parse': result = pairs(new URLSearchParams('?'+args[0])); break;
  case 'whatwg-form-usv': result = args[0].map(r=>({name:toUSVString(r.name),value:toUSVString(r.value)})); break;
  case 'whatwg-form-encode': result = new URLSearchParams(args[0].map(r=>[r.name,r.value])).toString(); break;
  case 'whatwg-url-parse': {
    let u;
    try { u = args[1] === null ? new URL(args[0]) : new URL(args[0],args[1]); }
    catch (e) { if(e instanceof TypeError) { result=null; break; } throw e; }
    result = Object.fromEntries(['href','origin','protocol','username','password','host','hostname','port','pathname','search','hash'].map(k=>[k,u[k]]));
    result.query = pairs(u.searchParams);
    break;
  }
  default: throw new Error('unsupported CAT standard operation');
}
process.stdout.write(JSON.stringify(result));
'''


def merge_objects(left,right):
    """Finite object merge: recursively combine object/object; otherwise right wins.

    Explicit work stack descends only into strict subtrees. No numeric conversion,
    environment, mutation, array concatenation or previous result is involved.
    """
    if not jt.json_contains(left,True) or not jt.json_contains(right,True):
        raise ValueError('object merge requires two finite JSON objects')
    result={};pending=[(left,right,result)]
    while pending:
        a,b,dest=pending.pop()
        dest.update(a)
        for key,value in b.items():
            if key in a and type(a[key]) is dict and type(value) is dict:
                child={};dest[key]=child;pending.append((a[key],value,child))
            else:dest[key]=value
    return result


def _json_entries(value):
    # JSON objects have unordered members. Visit their keys by explicit
    # Unicode code-point lexicographic order; arrays keep index order.
    result=[];pending=[([],value)]
    while pending:
        path,item=pending.pop()
        result.append({'path':path,'value':item})
        children=sorted(item.items()) if type(item) is dict else list(enumerate(item)) if type(item) is list else []
        pending.extend((path+[key],child) for key,child in reversed(children))
    return result


def _acyclic(edges):
    # Kahn's finite graph test. Multiplicity cannot create or remove a cycle.
    outgoing={};indegree={}
    for edge in edges:
        a,b=edge['from'],edge['to']
        indegree.setdefault(a,0);indegree.setdefault(b,0)
        targets=outgoing.setdefault(a,set())
        if b not in targets:targets.add(b);indegree[b]+=1
    ready=[v for v,n in indegree.items() if n==0];visited=0
    while ready:
        v=ready.pop();visited+=1
        for w in outgoing.get(v,()):
            indegree[w]-=1
            if indegree[w]==0:ready.append(w)
    return visited==len(indegree)


def evaluate(op,values):
    spec=signature(op,[{'literal':v} for v in values])
    if spec is None or not all(types.contains(d,v) for d,v in zip(spec[0],values)):
        raise ValueError('invalid standard operation operands or literal profile')
    if op=='json-view':
        domain=types.parse(values[0])
        if types.contains(domain,values[1]):return {'kind':'match','value':values[1]}
        return {'kind':'other'}
    if op=='png-scanlines-valid':return png.valid_scanlines(bytes(types.octet_values(values[0])),values[1])
    if op=='zlib-stream':return deflate.decode(bytes(types.octet_values(values[0])),values[1])
    if op=='css-document':return document.css_document(*values[:2])
    if op=='raster-decode':return document.raster_decode(*values[:2])
    if op=='hocon-document':return document.hocon_document(values[0])
    if op=='xml-document':return document.xml_document(values[0])
    if op=='exact-equal':return types.same_in_domain(spec[0][1],values[1],values[2])
    if op=='same-multiset':
        from catlib.semantic_collection_relation import _same_multiset
        return len(values[1])==len(values[2]) and _same_multiset(spec[0][1]['element'],values[1],values[2])
    if op=='utf16-units':
        raw=values[0].encode('utf-16-be','surrogatepass')
        return [int.from_bytes(raw[i:i+2],'big') for i in range(0,len(raw),2)]
    if op=='json-text-stable':
        # Exact JSON text may combine an explicitly represented UTF-16
        # surrogate pair into a single scalar; never assume raw identity.
        return jt.json_equal(values[0],jt.json_loads_exact(jt.json_dumps_exact(values[0])))
    if op=='json-array-items':return {'kind':'array','items':values[0]} if type(values[0]) is list else {'kind':'other'}
    if op=='json-object-members':return {'kind':'object','members':[{'key':k,'value':v} for k,v in sorted(values[0].items())]} if type(values[0]) is dict else {'kind':'other'}
    if op=='json-tree-entries':return _json_entries(values[0])
    if op=='directed-acyclic':return _acyclic(values[0])
    if op=='json-encode':return jt.json_dumps_exact(values[0])
    if op=='json-object-merge':return merge_objects(*values)
    node=shutil.which('node')
    if node is None:raise ValueError('fixed standard runtime unavailable: '+PROFILE)
    env=dict(os.environ)
    # Prevent ambient preloads, flags and external ICU data from changing the
    # selected standard implementation. No artifact-controlled executable.
    for key in ('NODE_OPTIONS','NODE_PATH','NODE_ICU_DATA'):env.pop(key,None)
    try:
        run=subprocess.run([node,'-e',_NODE],input=json.dumps({'op':op,'args':values[:-1],'versions':VERSIONS}),
                           encoding='utf-8',capture_output=True,env=env,timeout=30,check=True)
        result=json.loads(run.stdout)
    except (OSError,subprocess.SubprocessError,ValueError) as exc:
        raise ValueError('fixed standard evaluation unavailable: '+PROFILE) from exc
    if not types.contains(spec[1],result):raise ValueError('standard result outside declared Domain')
    return result


def _encoded_url_query(expr):
    """Recognize an absolute HTTP(S) literal endpoint plus one encoded query.

    Only the closed prefix is evaluated by the pinned parser. Form
    serialization cannot emit a raw URL fragment delimiter, control or space.
    Thus adding it after the sole query delimiter preserves every endpoint
    component besides href/search/query and yields precisely the USV pairs.
    """
    args=expr.get('args',[])
    if expr.get('op')!='whatwg-url-parse' or len(args)!=3 or args[1:]!=[{'literal':None},{'literal':PROFILE}]:
        return None
    source=args[0];parts=source.get('args',[])
    if source.get('op')!='concat' or len(parts)!=2 or set(parts[0])!={'literal'}:return None
    prefix=parts[0]['literal']
    if type(prefix) is not str or not prefix.endswith('?') or prefix.count('?')!=1 or '#' in prefix:return None
    encoded=parts[1];operands=encoded.get('args',[])
    if encoded.get('op')!='whatwg-form-encode' or len(operands)!=2 or operands[1]!=args[2]:return None
    try:base=evaluate('whatwg-url-parse',[prefix,None,PROFILE])
    except ValueError:return None
    if base is None or base['protocol'] not in ('http:','https:') or base['search'] or base['hash'] or base['query']:
        return None
    return base,{'op':'whatwg-form-usv','args':operands}


def normalize_total_expression(expr,guard=None,object_proof=None):
    """Sound, bounded exact standard laws after the original totality proof."""
    op,args=expr.get('op'),expr.get('args',[])
    if op=='whatwg-form-parse' and len(args)==2 and args[1]=={'literal':PROFILE}:
        source=args[0];operands=source.get('args',[])
        if source.get('op')=='whatwg-form-encode' and len(operands)==2 and operands[1]==args[1]:
            return {'op':'whatwg-form-usv','args':operands}
    if op=='record-get' and len(args)==2 and set(args[1])=={'literal'}:
        source,key=args[0],args[1]['literal']
        # JSON-compatible HOCON syntax is closed and duplicate-free only
        # under an exact-text-stability premise on the SAME JSON object.
        params=source.get('args',[])
        if (source.get('op')=='hocon-document' and len(params)==2
                and params[1]=={'literal':document.HOCON} and params[0].get('op')=='json-encode'
                and len(params[0].get('args',[]))==1 and object_proof is not None):
            obj=params[0]['args'][0]
            from catlib import logical_guard
            def atom(node,truth):
                return {types._signature(node['args'][0])} if truth and node.get('op')=='json-text-stable' and len(node.get('args',[]))==1 else set()
            if (types._signature(obj) in logical_guard.evaluated_facts(guard or {},True,atom)
                    and object_proof(obj)):
                if key=='kind':return {'literal':'ok'}
                if key=='value':return obj
        recognized=_encoded_url_query(source)
        if recognized is not None:
            base,query=recognized
            if key=='query':return query
            if key in ('origin','protocol','username','password','host','hostname','port','pathname','hash'):
                return {'literal':base[key]}
    if op in ('eq','ne') and len(args)==2:
        for value,constant in (args,args[::-1]):
            if constant=={'literal':None} and _encoded_url_query(value) is not None:
                return {'literal':op=='ne'}
    return expr
