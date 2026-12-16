"""Recursive CAT type domains: preserve structured meaning and missing/null separation."""
from __future__ import annotations
import math
import re
import json
import ast
from fractions import Fraction
from catlib import semantic_json_instant as json_time
from catlib import decimal_integer

class DomainError(ValueError):
    pass

MISSING=object()
UNDEFINED=object()

def _parts(value):
    """Split generic/enum items, ignoring commas or delimiters in literals."""
    depth=0; start=0; out=[]; quote=None; escaped=False
    for i,ch in enumerate(value):
        if quote:
            if escaped:escaped=False
            elif ch=='\\':escaped=True
            elif ch==quote:quote=None
            continue
        if ch in ('"',"'"):
            quote=ch
        elif ch in '<{[':depth+=1
        elif ch in '>}]':
            depth-=1
            if depth<0:raise DomainError('unbalanced domain delimiters')
        elif ch==',' and depth==0:
            out.append(value[start:i].strip());start=i+1
    if quote:raise DomainError('unclosed quoted domain literal')
    if depth:raise DomainError('unbalanced domain delimiters')
    out.append(value[start:].strip())
    if not all(out):raise DomainError('empty domain component')
    return out


def _enum_scalar(token):
    token=token.strip()
    if token.startswith(('"',"'")):
        try:value=ast.literal_eval(token)
        except (SyntaxError,ValueError) as exc:raise DomainError('invalid quoted enum literal') from exc
        if type(value) is not str:raise DomainError('enum quoted literal must be string')
        return value
    if token.lower()=='true' or token=='真':return True
    if token.lower()=='false' or token=='偽':return False
    if re.fullmatch(r'[+-]?(?:0|[1-9][0-9]*)',token):return decimal_integer.parse(token)
    if not token or '\\' in token or any(ch in token for ch in ('"',"'",'{','}','<','>')):
        raise DomainError('invalid enum literal')
    return token


def _parse_real_bound(token):
    # Integer-valued real limits are exact; binary64 would round large values.
    # Preserve the existing float semantics of explicitly fractional literals.
    return float(token) if '.' in token else decimal_integer.parse(token)


def parse(text):
    if not isinstance(text,str) or not text.strip():raise DomainError('empty domain')
    text=text.strip().strip(chr(96))
    if text in ('json','JSON値'):return {'type':'json','root':'value'}
    if text in ('json-object','JSONオブジェクト'):return {'type':'json','root':'object'}
    if text in ('instant','瞬間値'):return {'type':'instant'}
    aliases={'文字列':'string','整数':'integer','真偽':'boolean','バイト列':'bytes','明示null':'null',
             '実数':'real','有理数':'rational','安全符号付き整数':'string<safe-signed-integer>'}
    text=aliases.get(text,text)
    if text in ('string','integer','boolean','bytes','real','rational','null'):return {'type':text}
    if text=='string<safe-signed-integer>':return {'type':'string','format':'safe-signed-integer'}
    if (text.startswith('enum{') or text.startswith('列挙{')) and text.endswith('}'):
        opening=text.index('{')
        values=[_enum_scalar(item) for item in _parts(text[opening+1:-1])]
        result={'type':'enum','values':values}
        validate(result)
        return result
    if text.endswith('|null'):
        return {'type':'nullable','of':parse(text[:-len('|null')].strip())}
    if text.endswith('またはnull'):
        return {'type':'nullable','of':parse(text[:-len('またはnull')].strip())}
    for prefix in ('nullable<','Nullable<'):
        if text.startswith(prefix) and text.endswith('>'):
            return {'type':'nullable','of':parse(text[len(prefix):-1])}
    for prefix in ('union<','Union<'):
        if text.startswith(prefix) and text.endswith('>'):
            variants=[parse(v) for v in _parts(text[len(prefix):-1])]
            if len(variants)<2:raise DomainError('union needs >=2 variants')
            return {'type':'union','variants':variants}
    for prefix,kind in (('集合<','set'),('set<','set'),('列<','sequence'),('sequence<','sequence')):
        if text.startswith(prefix) and text.endswith('>'):
            return {'type':kind,'element':parse(text[len(prefix):-1])}
    for prefix in ('型参照<','ref<','Ref<'):
        if text.startswith(prefix) and text.endswith('>'):
            name=text[len(prefix):-1].strip()
            if not name or any(ch in name for ch in ('<','>',',','[',']','{','}')):
                raise DomainError('invalid named type reference')
            return {'type':'reference','name':name,'resolved':False}
    for prefix in ('レコード<','record<','Record<'):
        if text.startswith(prefix) and text.endswith('>'):
            components=_parts(text[len(prefix):-1])
            if len(components)==1 and ':' not in components[0]:
                return {'type':'record','name':components[0],'resolved':False}
            fields=[];seen=set()
            for component in components:
                key,has_type,definition=component.partition(':')
                key=key.strip()
                match=re.fullmatch(
                    r'(?P<name>[\w-]+)(?:\[(?P<presence>required|optional|absent|undefined)\])?',
                    key,flags=re.UNICODE)
                if match is None:
                    raise DomainError('invalid record field or Presence '+key)
                name=match.group('name')
                if name in seen:
                    raise DomainError('duplicate record field '+name)
                seen.add(name)
                fields.append({'id':name,
                               'domain':parse(definition) if has_type else {'type':'unknown'},
                               'presence':match.group('presence') or 'required'})
            return {'type':'record','fields':fields,
                    'resolved':all(f['domain']['type']!='unknown' for f in fields)}
    for pattern,kind,cast in (
        (r'(?:整数|integer)\[\s*([+-]?\d+)?\s*\.\.\s*([+-]?\d+)?\s*\]','integer',decimal_integer.parse),
        (r'(?:実数|real)\[\s*([+-]?(?:\d+(?:\.\d+)?))?\s*\.\.\s*([+-]?(?:\d+(?:\.\d+)?))?\s*\]','real',_parse_real_bound)):
        m=re.fullmatch(pattern,text)
        if m:
            d={'type':kind}
            for key,val in zip(('min','max'),m.groups()):
                if val is not None:d[key]=cast(val)
            return d
    raise DomainError('unsupported domain '+repr(text))

def _keys(d,required,optional=frozenset()):
    if not isinstance(d,dict) or required-set(d) or set(d)-required-optional:
        raise DomainError('unexpected domain keys')

def validate(d):
    if not isinstance(d,dict):raise DomainError('domain object required')
    t=d.get('type')
    if t=='json':
        _keys(d,{'type','root'})
        if d['root'] not in ('value','object'):raise DomainError('invalid JSON root')
    elif t=='instant':_keys(d,{'type'})
    elif t in ('boolean','bytes','null','rational'):_keys(d,{'type'})
    elif t in ('integer','real'):
        _keys(d,{'type'},{'min','max'})
        for key in ('min','max'):
            if key in d and (type(d[key]) not in ((int,) if t=='integer' else (int,float))
                              or t=='real' and type(d[key]) is float and not math.isfinite(d[key])):
                raise DomainError('invalid numeric bound')
        if 'min' in d and 'max' in d and d['min']>d['max']:
            raise DomainError('empty numeric domain')
    elif t=='enum':
        _keys(d,{'type','values'})
        values=d['values']
        if not isinstance(values,list) or not values or any(type(v) not in (str,int,bool) for v in values):
            raise DomainError('enum requires nonempty scalar values')
        if len({_signature(v) for v in values})!=len(values):
            raise DomainError('duplicate enum value')
    elif t=='reference':
        if d.get('resolved') is True:
            _keys(d,{'type','name','resolved','of','definition_source','definition_sha256'})
            if not isinstance(d['definition_source'],str) or not d['definition_source']:
                raise DomainError('missing type reference source')
            if not isinstance(d['definition_sha256'],str) or not d['definition_sha256']:
                raise DomainError('missing type reference digest')
            validate(d['of'])
        else:
            _keys(d,{'type','name','resolved'})
        if not isinstance(d.get('name'),str) or not d['name']:
            raise DomainError('type reference name required')
    elif t=='string':
        _keys(d,{'type'},{'format'})
        if d.get('format','any') not in ('any','safe-signed-integer'):
            raise DomainError('unsupported string format')
    elif t in ('set','sequence'):
        _keys(d,{'type','element'});validate(d['element'])
    elif t=='nullable':
        _keys(d,{'type','of'});validate(d['of'])
    elif t=='union':
        _keys(d,{'type','variants'})
        if not isinstance(d['variants'],list) or len(d['variants'])<2:
            raise DomainError('union needs >=2 variants')
        for v in d['variants']:validate(v)
    elif t=='record':
        _keys(d,{'type','resolved'},{'name','fields','definition_source','definition_sha256'})
        if 'name' in d and not d.get('resolved',False):
            if not isinstance(d['name'],str) or not d['name'] or 'fields' in d:
                raise DomainError('unresolved nominal record required')
        else:
            if 'name' in d:
                if not isinstance(d['name'],str) or not d['name'] or not d.get('resolved'):
                    raise DomainError('invalid resolved nominal record')
                for name in ('definition_source','definition_sha256'):
                    if not isinstance(d.get(name),str) or not d[name]:
                        raise DomainError('missing named type provenance')
                _keys(d,{'type','resolved','name','fields','definition_source','definition_sha256'})
            if not isinstance(d.get('fields'),list) or not d['fields']:
                raise DomainError('record fields required')
            names=set()
            for field in d['fields']:
                _keys(field,{'id','domain','presence'})
                if field['id'] in names:raise DomainError('duplicate record field')
                names.add(field['id'])
                if field['presence'] not in ('required','optional','absent','undefined'):
                    raise DomainError('invalid nested presence')
                if field['domain']!={'type':'unknown'}:validate(field['domain'])
            if d.get('resolved') is True and any(f['domain']=={'type':'unknown'} for f in d['fields']):
                raise DomainError('record falsely resolved')
    else:raise DomainError('unsupported type '+repr(t))
    return d

def copy_value(value):
    """Copy structured carrier values without imposing Python's recursion depth.

    Retain exact numeric types, Presence sentinels and shared substructures.
    Domain validation, not the copy operation, decides whether a cycle is legal.
    """
    from copy import deepcopy
    memo={id(MISSING):MISSING,id(UNDEFINED):UNDEFINED}
    pending=[]
    def clone(v):
        if id(v) in memo:return memo[id(v)]
        if type(v) not in (dict,list):return deepcopy(v,memo)
        result={} if type(v) is dict else []
        memo[id(v)]=result
        pending.append((v,result))
        return result
    result=clone(value)
    while pending:
        source,target=pending.pop()
        if type(source) is dict:
            for key,item in source.items():target[key]=clone(item)
        else:
            target.extend(clone(item) for item in source)
    return result


def _signature(value):
    if isinstance(value,list):return ('list',tuple(_signature(x) for x in value))
    if isinstance(value,dict):return ('record',tuple(sorted((k,_signature(v)) for k,v in value.items())))
    if isinstance(value,(bytes,bytearray)):return ('bytes',bytes(value))
    return (type(value).__name__,value)

def same(a,b):return _signature(a)==_signature(b)

def check_presence(domain,presence,value=MISSING):
    if presence not in ('required','optional','absent','undefined'):
        raise DomainError('unsupported presence')
    if value is MISSING:return ('missing',presence in ('optional','absent'))
    if value is UNDEFINED:return ('undefined',presence=='undefined')
    if presence in ('absent','undefined'):
        return ('null' if value is None else 'value',False)
    if value is None:return ('null',contains(domain,None))
    valid=contains(domain,value)
    return ('value' if valid else 'out-of-domain',valid)

def contains(d,value):
    t=d['type']
    if t=='json':return json_time.json_contains(value,d['root']=='object')
    if t=='instant':return type(value) is json_time.InstantValue
    if t=='reference':
        if not d.get('resolved'):
            raise DomainError('unresolved named type reference: '+d['name'])
        return contains(d['of'],value)
    if t=='null':return value is None
    if t=='nullable':return value is None or contains(d['of'],value)
    if t=='union':
        unknown=None
        for variant in d['variants']:
            try:
                if contains(variant,value):return True
            except DomainError as exc:
                unknown=exc
        if unknown is not None:raise unknown
        return False
    if t=='enum':return any(same(value,v) for v in d['values'])
    if t=='integer':
        return type(value) is int and (d.get('min') is None or value>=d['min']) and (d.get('max') is None or value<=d['max'])
    if t=='rational':return type(value) is Fraction
    if t=='real':
        return type(value) in (int,float) and (type(value) is int or math.isfinite(value)) and (d.get('min') is None or value>=d['min']) and (d.get('max') is None or value<=d['max'])
    if t=='boolean':return type(value) is bool
    if t=='string':
        if type(value) is not str:return False
        if d.get('format','any')=='any':return True
        if re.fullmatch(r'[+-]?(?:0|[1-9][0-9]*)',value) is None:
            return False
        # Compare canonical decimal digits directly: untrusted input can
        # exceed Python's int-string conversion limit (4300 digits).
        digits=value.lstrip('+-')
        bound='9007199254740991'
        return len(digits)<len(bound) or (len(digits)==len(bound) and digits<=bound)
    if t=='bytes':
        return isinstance(value,(bytes,bytearray)) or (isinstance(value,list) and all(type(v) is int and 0<=v<=255 for v in value))
    if t in ('set','sequence'):
        if not isinstance(value,list):return False
        if t=='set' and not (has_semantic_domain(d['element']) or has_set_domain(d['element']) or _has_domain(d['element'],{'bytes'})) and len({_signature(v) for v in value})!=len(value):return False
        unknown=None
        for element in value:
            try:
                if not contains(d['element'],element):return False
            except DomainError as exc:
                unknown=exc
        if unknown is not None:raise unknown
        if t=='set' and (has_semantic_domain(d['element']) or has_set_domain(d['element']) or _has_domain(d['element'],{'bytes'})):
            for i,item in enumerate(value):
                if any(same_in_domain(d['element'],item,other) for other in value[:i]):return False
        return True
    if t=='record':
        # Record shape is irrelevant for values that cannot be records.
        # Unknown field schemas are inconclusive only for record-shaped values.
        if type(value) is not dict:return False
        if not d.get('resolved'):raise DomainError('unresolved record shape')
        if set(value)-{f['id'] for f in d['fields']}:return False
        unknown=None
        for field in d['fields']:
            try:
                if not check_presence(field['domain'],field['presence'],value.get(field['id'],MISSING))[1]:
                    return False
            except DomainError as exc:
                unknown=exc
        if unknown is not None:raise unknown
        return True
    raise DomainError('cannot validate type '+repr(t))


def finite_values(domain,max_values=65536):
    """Enumerate an exact finite domain, or return None; never guess witnesses."""
    if type(max_values) is not int or max_values<1:
        raise DomainError('finite-domain cap must be positive integer')
    validate(domain)
    t=domain['type']
    if t=='reference':
        return finite_values(domain['of'],max_values) if domain.get('resolved') else None
    if t=='null':return [None]
    if t=='boolean':return [False,True] if max_values>=2 else None
    if t=='enum':
        return list(domain['values']) if len(domain['values'])<=max_values else None
    if t=='integer':
        low=domain.get('min');high=domain.get('max')
        if low is None or high is None or high-low+1>max_values:return None
        return list(range(low,high+1))
    if t=='nullable':
        values=finite_values(domain['of'],max_values)
        if values is None:return None
        result=[None]
        for value in values:
            if not any(same(value,item) for item in result):
                result.append(value)
                if len(result)>max_values:return None
        return result
    if t=='union':
        values=[]
        for v in domain['variants']:
            part=finite_values(v,max_values)
            if part is None:return None
            for item in part:
                if not any(same(item,old) for old in values):
                    values.append(item)
                    if len(values)>max_values:return None
        return values
    if t=='record':
        if not domain.get('resolved'):
            return None
        from itertools import product
        dimensions=[]
        capacity=1
        for field in domain['fields']:
            presence=field['presence']
            if presence=='undefined':
                # The JSON witness format cannot carry a present JS undefined.
                # Never silently invent an ordinary value or treat as absent.
                return None
            if presence=='absent':
                cases=[(False,None)]
            else:
                values=finite_values(field['domain'],max_values)
                if values is None:return None
                cases=([(False,None)] if presence=='optional' else [])
                cases.extend((True,value) for value in values)
            capacity*=len(cases)
            if capacity>max_values:return None
            dimensions.append(cases)
        return [{f['id']:value for f,(present,value)
                 in zip(domain['fields'],choices) if present}
                for choices in product(*dimensions)]
    # Arbitrary-length sequences, real, text, bytes and unbounded sets
    # remain unproven, even when a representative sample could be constructed.
    return None



def set_add(values,element):
    out=list(values)
    if not any(same(v,element) for v in out):out.append(element)
    return sorted(out,key=lambda x:decimal_integer.dumps(_signature(x),ensure_ascii=False,default=str))

def set_remove(values,element):
    return sorted((v for v in values if not same(v,element)),
                  key=lambda x:decimal_integer.dumps(_signature(x),ensure_ascii=False,default=str))


# Appended to semantic_types.py in the isolated implementation proposal.
def has_set_domain(domain):
    return _has_domain(domain,{'set'})

def has_rational_domain(domain):
    return _has_domain(domain,{'rational'})


def encode_rational(value):
    if type(value) is not Fraction:raise DomainError('exact rational value required')
    return {'$cat_value':'rational','numerator':decimal_integer.format_int(value.numerator),
            'denominator':decimal_integer.format_int(value.denominator)}


def decode_rational(packet):
    if (type(packet) is not dict or set(packet)!={'$cat_value','numerator','denominator'}
            or packet['$cat_value']!='rational'):
        raise DomainError('explicit rational carrier required')
    n,d=packet['numerator'],packet['denominator']
    if (type(n) is not str or type(d) is not str or not re.fullmatch(r'0|-?[1-9][0-9]*',n)
            or not re.fullmatch(r'[1-9][0-9]*',d)):
        raise DomainError('canonical rational decimal integers required')
    value=Fraction(decimal_integer.parse(n),decimal_integer.parse(d))
    if encode_rational(value)!=packet:raise DomainError('rational carrier must be reduced')
    return value


def has_semantic_domain(domain):
    return _has_domain(domain,{'json','instant'})

def _has_domain(domain,kinds):
    stack=[domain];seen=set()
    while stack:
        item=stack.pop()
        if not isinstance(item,dict) or id(item) in seen:continue
        seen.add(id(item))
        if item.get('type') in kinds:return True
        for key in ('of','element'):
            if key in item:stack.append(item[key])
        stack.extend(item.get('variants',[]))
        stack.extend(field['domain'] for field in item.get('fields',[]))
    return False


def octet_values(value):
    """An immutable logical octet view of a declared bytes carrier.

    This is not a conversion of arbitrary iterables or scalar values.
    bool, floats, out-of-range integers and non-carriers are rejected.
    """
    if not contains({'type':'bytes'},value):
        raise DomainError('bytes value required')
    return tuple(value)


def same_in_domain(domain,left,right):
    """Explicit typed equality; legacy same() keeps its existing contract."""
    if not contains(domain,left) or not contains(domain,right):
        raise DomainError('typed equality requires in-domain values')
    kind=domain['type']
    if kind=='reference':return same_in_domain(domain['of'],left,right)
    if kind=='json':return json_time.json_equal(left,right)
    if kind=='instant':return left.seconds==right.seconds
    if kind=='bytes':return octet_values(left)==octet_values(right)
    if kind=='nullable':
        return left is right if left is None or right is None else same_in_domain(domain['of'],left,right)
    if kind=='union':
        results={same_in_domain(arm,left,right) for arm in domain['variants'] if contains(arm,left) and contains(arm,right)}
        if len(results)>1:raise DomainError('ambiguous union equality needs an explicit binding')
        return results.pop() if results else False
    if kind=='record':
        if left.keys()!=right.keys():return False
        fields={field['id']:field['domain'] for field in domain['fields']}
        return all((left[key] is right[key]) if left[key] is UNDEFINED or right[key] is UNDEFINED
                   else same_in_domain(fields[key],left[key],right[key]) for key in left)
    if kind=='sequence':
        return len(left)==len(right) and all(same_in_domain(domain['element'],a,b) for a,b in zip(left,right))
    if kind=='set':
        return len(left)==len(right) and all(any(same_in_domain(domain['element'],a,b) for b in right) for a in left)
    return same(left,right)


def utf16_alphabet(value):
    return type(value) is list and all(type(v) is int and 0 <= v <= 65535 for v in value)


def guarded_json_member_domain(expr,fields):
    """A proof-only readable projection from a raw JSON value."""
    args=expr.get('args',[])
    if expr.get('op')!='record-get' or len(args)!=2 or set(args[0])!={'ref'} or set(args[1])!={'literal'} or type(args[1]['literal']) is not str:return None
    field=fields.get(args[0]['ref'],{})
    if field.get('role') not in ('input','observation') or field.get('presence','required')!='required' or field.get('domain',{}).get('type')!='json':return None
    kinds={kind for key,kind in field.get('_proof_json_members',()) if key==args[1]['literal']}
    if not kinds:return None
    specific=kinds-{'value'}
    if len(specific)>1:return None
    kind=next(iter(specific),'value')
    if kind in ('string','boolean','null'):return {'type':kind}
    if kind=='array':return {'type':'sequence','element':{'type':'json','root':'value'}}
    return {'type':'json','root':'object' if kind=='object' else 'value'}


def required_direct_string(term, fields, resolve=None):
    if resolve is not None and term.get('op')=='record-get':return resolve(term)=={'type':'string'}
    if set(term)!={'ref'}:return False
    f=fields.get(term['ref'],{})
    return (f.get('role') in ('input','state','observation') and f.get('presence','required')=='required'
            and f.get('domain')=={'type':'string'})


def direct_ecma_regex(expr, fields, resolve=None):
    from catlib import semantic_lexical as lexical
    args=expr.get('args',[])
    return (set(expr)=={'op','args'} and expr['op']=='ecma-regex-test'
            and len(args)==3 and required_direct_string(args[0],fields,resolve)
            and lexical.expression_profile(args) is not None)


def direct_ascii_lower(expr, fields, resolve=None):
    args=expr.get('args',[])
    return (set(expr)=={'op','args'} and expr['op']=='ascii-lower'
            and len(args)==1 and required_direct_string(args[0],fields,resolve))


def direct_utf16_all_in(expr, fields, resolve=None):
    if set(expr)!={'op','args'} or expr['op']!='utf16-all-in' or len(expr['args'])!=2:return False
    term,alphabet=expr['args']
    return (required_direct_string(term,fields,resolve) and set(alphabet)=={'literal'}
            and utf16_alphabet(alphabet['literal']))


def direct_utf16_length_order(expr, fields, resolve=None):
    if set(expr)!={'op','args'} or expr['op'] not in ('lt','le','gt','ge') or len(expr['args'])!=2:return False
    left,right=expr['args']
    return (left.get('op')=='utf16-length' and len(left.get('args',[]))==1
            and required_direct_string(left['args'][0],fields,resolve)
            and set(right)=={'literal'} and type(right['literal']) is int)


def direct_json_shape(expr, fields, resolve=None):
    """JSON coordinates or projections with an independently established carrier."""
    if set(expr) != {'op', 'args'} or expr['op'] not in json_time.JSON_SHAPE_OPERATORS:
        return False
    op, args = expr['op'], expr['args']
    if (len(args) != (3 if op in ('json-member-kind-is','json-member-equals') else 2)
            or set(args[1]) != {'literal'}
            or (not json_time.literal_key_set(args[1]['literal']) if op=='json-keys-equal' else type(args[1]['literal']) is not str)
            or any(set(a) != {'literal'} for a in args[2:])):
        return False
    if set(args[0]) == {'ref'}:
        f = fields.get(args[0]['ref'], {})
        domain = f.get('domain', {})
    elif resolve is not None and args[0].get('op') in ('sequence-at','record-get'):
        domain = resolve(args[0]) or {}
        if domain.get('type') != 'json':return False
        f = {'role':'state','presence':'required'}
    else:return False
    carrier = domain.get('type') == 'json'
    if domain.get('type') == 'record' and domain.get('resolved') and op != 'json-kind-is':
        # The existing JSON predicate is total on the original record only
        # if every legal carrier is a JSON object. Do not erase its Domain,
        # coerce sibling values or read an undeclared/undefined member.
        from catlib import semantic_subtyping
        carrier = ((op=='json-keys-equal' or any(m['id'] == args[1]['literal'] and m['presence'] in ('required', 'optional')
                       and m['domain'].get('type') == 'json' for m in domain['fields']))
                   and semantic_subtyping.subset(domain, {'type':'json','root':'object'}) is True)
    return (f.get('role') in ('input', 'state', 'observation')
            and f.get('presence', 'required') == 'required'
            and carrier
            and (op in ('json-has-member','json-keys-equal')
                 or (op == 'json-member-equals' and type(args[-1]['literal']) in (type(None),bool,int,str))
                 or (op in ('json-kind-is','json-member-kind-is') and args[-1]['literal'] in json_time.JSON_KINDS)))


def json_kind_refined_domain(domain, term, guard):
    """Narrow an already-total JSON read using its exact evaluated kind fact."""
    if domain is None or domain.get('type')!='json' or domain.get('root','value')!='value':return domain
    from catlib.logical_guard import evaluated_facts
    def atom(node,truth):
        args=node.get('args',[])
        if (truth and node.get('op')=='json-kind-is' and len(args)==2
                and args[0]==term and set(args[1])=={'literal'}
                and args[1]['literal'] in json_time.JSON_KINDS):
            return {args[1]['literal']}
        return set()
    kinds=evaluated_facts(guard or {},True,atom)
    if len(kinds)!=1:return domain
    kind=next(iter(kinds))
    if kind in ('string','boolean','null'):return {'type':kind}
    if kind=='array':return {'type':'sequence','element':{'type':'json','root':'value'}}
    if kind=='object':return {'type':'json','root':'object'}
    return domain


def direct_instant_order(expr,fields):
    """Typed order fragment over two required, declared instant coordinates.

    No implicit codec, nullable projection or date-string interpretation.
    The caller still owns the actual cut/availability and Guard proof.
    """
    if set(expr)!={'op','args'} or expr['op'] not in ('lt','le','gt','ge') or len(expr['args'])!=2:
        return False
    for arg in expr['args']:
        if set(arg)!={'ref'}:return False
        field=fields.get(arg['ref'],{})
        if (field.get('role') not in ('input','state','observation')
                or field.get('presence','required')!='required'
                or field.get('domain')!={'type':'instant'}):return False
    return True


def compare_in_domain(domain,left,right):
    if not contains(domain,left) or not contains(domain,right):
        raise DomainError('typed ordering requires in-domain values')
    kind=domain['type']
    if kind=='reference':return compare_in_domain(domain['of'],left,right)
    if kind=='instant':left,right=left.seconds,right.seconds
    elif kind not in ('integer','real','string'):raise DomainError('no ordering contract for '+kind)
    return int(left>right)-int(left<right)


def _require_typed_set_input(element_domain, values, element):
    # The existing input must itself satisfy set invariants, including
    # domain-specific equality (for example JSON 1 == 1.0).
    if (type(values) is not list
            or not contains({'type': 'set', 'element': element_domain}, values)
            or not contains(element_domain, element)):
        raise DomainError('typed set operation requires a valid set and in-domain element')


def set_add_in_domain(element_domain,values,element):
    _require_typed_set_input(element_domain, values, element)
    return list(values) if any(same_in_domain(element_domain,v,element) for v in values) else [*values,element]


def set_remove_in_domain(element_domain,values,element):
    _require_typed_set_input(element_domain, values, element)
    return [v for v in values if not same_in_domain(element_domain,v,element)]


def bind_in_domain(domain,value,*,instant_decoder=None):
    """Explicit owner-selected binding; never guess a string/date wire format."""
    kind=domain['type']
    if kind=='reference':
        if not domain.get('resolved'):raise DomainError('unresolved named type binding')
        result=bind_in_domain(domain['of'],value,instant_decoder=instant_decoder)
    elif kind=='instant':
        if type(value) is json_time.InstantValue:result=value
        elif instant_decoder is None:raise DomainError('explicit instant decoder required')
        else:
            try:result=instant_decoder(value)
            except ValueError as exc:raise DomainError('instant binding rejected: '+str(exc)) from exc
    elif kind=='nullable':
        result=None if value is None else bind_in_domain(domain['of'],value,instant_decoder=instant_decoder)
    elif kind=='record':
        if not domain.get('resolved') or type(value) is not dict:raise DomainError('resolved record binding required')
        fields={field['id']:field for field in domain['fields']}
        if set(value)-set(fields):raise DomainError('unknown record binding field')
        result={}
        for key,item in value.items():
            if fields[key]['presence']=='undefined' and item is UNDEFINED:result[key]=item
            else:result[key]=bind_in_domain(fields[key]['domain'],item,instant_decoder=instant_decoder)
    elif kind in ('sequence','set'):
        if type(value) is not list:raise DomainError('collection binding requires a list')
        result=[bind_in_domain(domain['element'],item,instant_decoder=instant_decoder) for item in value]
    elif kind=='union':
        candidates=[]
        for arm in domain['variants']:
            try:candidates.append(bind_in_domain(arm,value,instant_decoder=instant_decoder))
            except DomainError:pass
        if not candidates:raise DomainError('no applicable union binding')
        if not all(same(candidates[0],item) for item in candidates[1:]):
            raise DomainError('ambiguous union binding needs an explicit branch')
        result=candidates[0]
    else:result=value
    if not contains(domain,result):raise DomainError('bound value is outside declared Domain')
    return result


def resolved_domain(domain):
    while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
    return domain


def union_arms(domain):
    """Flatten resolved union alternatives without changing any carrier."""
    domain=resolved_domain(domain)
    if domain.get('type')=='union':
        return [arm for item in domain['variants'] for arm in union_arms(item)]
    return [domain]


def union_of_domains(domains):
    """Exact union of projected Domains; preserve typed value identity."""
    arms=[]
    for domain in domains:
        for arm in union_arms(domain):
            if not any(same(arm,previous) for previous in arms):arms.append(arm)
    if not arms:return None
    if len(arms)==1:return arms[0]
    if all(arm.get('type')=='enum' for arm in arms):
        values=[]
        for arm in arms:
            for value in arm['values']:
                if not any(same(value,previous) for previous in values):values.append(value)
        return {'type':'enum','values':values}
    return {'type':'union','variants':arms}


def tagged_record_discriminators(domain):
    """Only disjoint required singleton string enum tags, in closed records."""
    domain=resolved_domain(domain)
    if domain.get('type')!='union':return {}
    arms=[resolved_domain(d) for d in domain['variants']]
    if not arms or not all(d.get('type')=='record' and d.get('resolved') for d in arms):return {}
    maps=[]
    for arm in arms:
        tags={}
        for f in arm['fields']:
            d=resolved_domain(f['domain'])
            if f['presence']=='required' and d.get('type')=='enum' and len(d['values'])==1 and type(d['values'][0]) is str:
                tags[f['id']]=d['values'][0]
        maps.append(tags)
    return {k:{tags[k]:arm for tags,arm in zip(maps,arms)} for k in sorted(maps[0])
            if all(k in tags for tags in maps) and len({tags[k] for tags in maps})==len(arms)}


def direct_record_tag_domain(term, fields):
    if set(term)!={'op','args'} or term['op']!='record-get' or len(term['args'])!=2:return None
    base,key=term['args']
    if set(base)!={'ref'} or set(key)!={'literal'} or type(key['literal']) is not str:return None
    f=fields.get(base['ref'],{})
    if f.get('role') not in ('input','observation') or f.get('presence','required')!='required':return None
    tags=tagged_record_discriminators(f.get('domain',{})).get(key['literal'])
    return {'type':'enum','values':sorted(tags)} if tags else None


def direct_record_tag_comparison(expr,fields):
    return (expr.get('op') in ('eq','ne') and len(expr.get('args',[]))==2 and any(
        direct_record_tag_domain(a,fields) is not None and set(b)=={'literal'} and type(b['literal']) is str
        for a,b in (expr['args'],expr['args'][::-1])))
