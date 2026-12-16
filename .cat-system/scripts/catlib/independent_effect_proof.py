"""Independent positive Effect-Domain audit over original Source expressions.

This is a second, conservative proof path, not a general Effect solver.
It never calls the Compiler's Effect proof or symbolic containment helpers.
The common expression evaluator and Domain semantics define the notation;
proof selection and the accepted algebraic fragments are separate here.
"""
from __future__ import annotations

import itertools
import math
from catlib import semantic_types as types
from catlib import semantic_subtyping as subtyping
from catlib.independent_coverage import _implies_value
from cat_compile_v2 import Blocked, eval_expr, used_refs, inspect_expr
from catlib import typed_domain_rule


def _source_input_presence(rule, fields, operations, overrides):
    """Independently check Presence across all possible active PI Operations.

    Ambiguous accepted Operations do not erase a valid literal Effect proof.
    For an input read, *every* possible active Operation must guarantee
    required Presence before an unguarded positive proof is admissible.
    """
    trigger=rule['trigger']
    accepted=[op for op in operations
              if op['direction']=='accept' and op.get('trigger')==trigger]
    active={}
    for op in accepted:
        active.setdefault(op['source_pi'],[]).append(op)
    provided={}
    for op in operations:
        if op['direction']=='provide' and op.get('trigger')==trigger:
            provided.setdefault(op['source_pi'],[]).append(op)
    for owner,choices in provided.items():
        if owner not in active:
            active[owner]=choices
    result={}
    for field_id,field in fields.items():
        if field['role']!='input':
            continue
        baseline=field.get('presence','required')
        options=active.get(field.get('source_pi'),[])
        statuses=[]
        for operation in options:
            matches=[item for item in overrides
                     if item['operation']==operation['id']
                     and item['field']==field_id
                     and item.get('source_pi')==field.get('source_pi')]
            if len(matches)>1:
                return None
            statuses.append(matches[0]['presence'] if matches else baseline)
        # The Effect can treat an input as required only if every possible
        # active Operation has that property; otherwise it is conservatively
        # nonrequired. No candidate means the declared PI default applies.
        result[field_id]=('required' if statuses and all(x=='required' for x in statuses)
                          else 'optional' if statuses else baseline)
    return result

def _exact_arithmetic(expr, fields, guard):
    """Reconstruct exact numeric typing and denominator safety from Source."""
    def excludes_zero(term, condition):
        if set(term)=={'literal'}:return type(term['literal']) is int and term['literal']!=0
        # derive() has established the exact type and totality before this
        # implication is used. Products and abs preserve nonzero factors.
        operator,operands=term.get('op'),term.get('args',[])
        if operator in ('rational','mul','abs') and operands and all(excludes_zero(x,condition) for x in operands):return True
        domain={}
        if set(term)=={'ref'}:
            field=fields.get(term['ref'],{})
            if field.get('role') not in ('input','state','observation'):return False
            domain=field.get('domain',{})
        elif term.get('op')=='member':
            args=term.get('args',[])
            if len(args)!=2 or set(args[0])!={'ref'} or set(args[1])!={'literal'}:return False
            owner=fields.get(args[0]['ref'],{})
            if owner.get('role')!='input' or owner.get('presence','required')!='required':return False
            record=owner['domain']
            while record.get('type')=='reference' and record.get('resolved'):record=record['of']
            if record.get('type')!='record' or not record.get('resolved'):return False
            members=[m for m in record['fields'] if m['id']==args[1]['literal'] and m['presence']=='required']
            if len(members)!=1:return False
            domain=members[0]['domain']
        elif operator not in ('rational','add','sub','mul','div','abs','floor','mod','record-get','sequence-at','sum-indices','min-indices','max-indices'):return False
        while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
        if domain and domain.get('type') not in ('integer','rational'):return False
        if domain.get('type')=='integer' and (domain.get('min',0)>0 or domain.get('max',0)<0):return True
        op=condition.get('op');children=condition.get('args',[])
        if op in ('and','or'):
            proofs=[excludes_zero(term,x) for x in children]
            return any(proofs) if op=='and' else bool(proofs) and all(proofs)
        if op=='all-indices' and len(children)==3:
            source,name,predicate=children
            if set(name)!={'literal'} or type(name['literal']) is not str:return False
            formal='local.'+name['literal']
            forbidden={'call','all-indices','any-indices','sum-indices','min-indices','max-indices','filter-map-indices','result-where'}
            def refs(n):
                return ({n['ref']} if set(n)=={'ref'} else set().union(*(refs(x) for x in n.get('args',[]))))
            def substitute(n,actual):
                if n.get('op') in forbidden:raise ValueError('unsupported universal scope')
                if set(n)=={'ref'} and n['ref']==formal:return actual
                if 'args' not in n:return n
                return {**n,'args':[substitute(x,actual) for x in n['args']]}
            for ident in sorted(refs(term)&fields.keys()):
                if not ident.startswith('local.'):continue
                actual={'ref':ident}
                if _indexed_element({'op':'sequence-at','args':[source,actual]},fields,guard) is None:continue
                try:
                    if excludes_zero(term,substitute(predicate,actual)):return True
                except (ValueError,KeyError,TypeError):continue
            return False
        if op=='not' and len(children)==1 and children[0].get('op')=='eq':
            op='ne';children=children[0].get('args',[])
        if len(children)!=2 or op not in ('lt','gt','ne'):return False
        for index in (0,1):
            other=children[1-index]
            if children[index]!=term:continue
            if set(other)=={'literal'} and type(other['literal']) is int and other['literal']==0:return True
            if other.get('op')=='rational':
                values=other.get('args',[])
                if (len(values)==2 and values[0]=={'literal':0} and type(values[0]['literal']) is int
                        and set(values[1])=={'literal'} and type(values[1]['literal']) is int and values[1]['literal']!=0):return True
        return False
    def derive(node):
        if set(node)=={'literal'}:return ('integer',False) if type(node['literal']) is int else None
        if set(node)=={'ref'}:
            field=fields.get(node['ref'],{})
            if field.get('role') not in ('input','state','observation'):return None
            d=field['domain']
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            kind=d.get('type')
            return (kind,kind=='rational') if kind in ('integer','rational') else None
        children=node.get('args',[]);op=node.get('op')
        if op=='member':
            if len(children)!=2 or set(children[0])!={'ref'} or set(children[1])!={'literal'}:return None
            f=fields.get(children[0]['ref'],{})
            if f.get('role')!='input' or f.get('presence','required')!='required':return None
            d=f['domain']
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            if d.get('type')!='record' or not d.get('resolved'):return None
            matches=[m for m in d['fields'] if m['id']==children[1]['literal'] and m['presence']=='required']
            if len(matches)!=1:return None
            d=matches[0]['domain']
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            kind=d.get('type')
            return (kind,kind=='rational') if kind in ('integer','rational') else None
        if op=='record-get':
            d=_record_projection(node,fields,guard)
            kind=d.get('type') if d else None
            return (kind,kind=='rational') if kind in ('integer','rational') else None
        if op=='mod':return ('integer',False) if _positive_modulo(node,fields,guard) is not None else None
        if op in ('sequence-at','sum-indices','min-indices','max-indices'):
            d=_indexed_element(node,fields,guard) if op=='sequence-at' else _sum_domain(node,fields,guard) if op=='sum-indices' else _extreme_domain(node,fields,guard)
            kind=d.get('type') if d else None
            return (kind,kind=='rational') if kind in ('integer','rational') else None
        facts=[derive(x) for x in children]
        if not facts or None in facts:return None
        kinds,flags=zip(*facts);q='rational' in kinds
        if op=='rational':return ('rational',True) if kinds==('integer','integer') and excludes_zero(children[1],guard or {}) else None
        if op=='div':return ('rational',True) if len(facts)==2 and q and excludes_zero(children[1],guard or {}) else None
        if op in ('add','sub','mul') and (len(facts)==2 if op=='sub' else len(facts)>1):return ('rational' if q else 'integer',any(flags))
        if len(facts)==1 and op in ('floor','abs'):return ('integer' if op=='floor' else kinds[0],any(flags))
        return None
    result=derive(expr)
    return {'type':result[0]} if result and result[1] else None


def _independent_numeric_domain(expr,fields,guard,target=None):
    """Reconstruct numeric leaves and Guard implications from Source AST."""
    from catlib import semantic_numeric_range as nr
    import json
    leaves={}
    key=lambda n:json.dumps(n,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    def bounds(node,domain):
        kind=domain.get('type')
        if kind not in ('real','integer'):return None
        lower=[domain['min']] if 'min' in domain else []
        upper=[domain['max']] if 'max' in domain else []
        def visit(clause):
            op=clause.get('op');parts=clause.get('args',[])
            if op=='and':
                for child in parts:visit(child)
            elif op in ('eq','lt','le','gt','ge') and len(parts)==2:
                for index in (0,1):
                    if key(parts[index])!=key(node):continue
                    other=parts[1-index]
                    if set(other)!={'literal'} or not nr.numeric(other['literal']):continue
                    v=other['literal']
                    if kind=='integer' and type(v) is not int:continue
                    if op=='eq':lower.append(v);upper.append(v)
                    elif (op in ('gt','ge')) != bool(index):
                        lower.append(v+1 if kind=='integer' and op in ('lt','gt') else v)
                    else:upper.append(v-1 if kind=='integer' and op in ('lt','gt') else v)
        visit(guard or {})
        return nr.interval(kind,max(lower),min(upper)) if lower and upper else None
    def remember(node,domain):
        result=bounds(node,domain)
        if result is not None:leaves[key(node)]=result
        return result
    def ordered_difference(args):
        if len(args)!=2:return None
        x,y=args
        scale=None
        if x.get('op')==y.get('op')=='div':
            if len(x.get('args',[]))!=2 or len(y.get('args',[]))!=2:return None
            x,s=x['args'];y,t=y['args']
            if set(s)!={'literal'} or key(s)!=key(t) or type(s['literal']) is not int:return None
            scale=s['literal']
        if any(set(n)!={'ref'} and n.get('op') not in ('member','record-get') for n in (x,y)):
            return None
        def proves(clause):
            op=clause.get('op');p=clause.get('args',[])
            if op=='and':return any(proves(c) for c in p)
            if op not in ('gt','lt') or len(p)!=2:return False
            a,b=p if op=='gt' else p[::-1]
            return key(a)==key(x) and key(b)==key(y)
        if not proves(guard or {}):return None
        return nr.ordered_integer_difference(derive(x),derive(y),scale)
    def quotient(children):
        if len(children)!=2:return None
        numerator,denominator=children
        factor=1
        if numerator.get('op')=='mul':
            parts=numerator.get('args',[])
            if len(parts)!=2:return None
            constants=[i for i,n in enumerate(parts) if set(n)=={'literal'} and type(n['literal']) is int]
            if len(constants)!=1:return None
            factor=parts[constants[0]]['literal'];numerator=parts[1-constants[0]]
        if numerator.get('op')!='sub' or len(numerator.get('args',[]))!=2:return None
        n=numerator['args'];d=denominator.get('args',[]) if denominator.get('op')=='sub' else [denominator,{'literal':0}]
        if len(d)!=2:return None
        coordinates={}
        for term in n+d:
            if set(term)=={'ref'}:
                if fields.get(term['ref'],{}).get('presence','required')!='required':return None
            elif set(term)=={'literal'}:
                if type(term['literal']) is not int:return None
            elif term.get('op')!='member':return None
            v=derive(term)
            if v is None or v[0]!='integer':return None
            coordinates[key(term)]=v
        facts=[]
        def visit(clause):
            op=clause.get('op');args=clause.get('args',[])
            if op=='and':
                for child in args:visit(child)
            elif op in ('eq','lt','le','gt','ge') and len(args)==2:
                a,b=map(key,args)
                if a not in coordinates or b not in coordinates:return
                if op in ('lt','le','eq'):facts.append((a,b,op=='lt'))
                if op in ('gt','ge','eq'):facts.append((b,a,op=='gt'))
        visit(guard or {})
        return nr.ordered_integer_quotient(coordinates,facts,tuple(map(key,n)),tuple(map(key,d)),factor)
    def derive(node):
        if set(node)=={'literal'}:
            v=node['literal'];return nr.interval('integer' if type(v) is int else 'real',v,v)
        if set(node)=={'ref'}:
            source=fields.get(node['ref'],{})
            if source.get('role') not in ('input','state','observation'):return None
            return remember(node,source['domain'])
        op=node.get('op');args=node.get('args',[])
        if op=='member':
            if len(args)!=2 or set(args[0])!={'ref'} or set(args[1])!={'literal'}:return None
            f=fields.get(args[0]['ref'],{})
            if f.get('role')!='input' or f.get('presence','required')!='required':return None
            d=f['domain']
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            if d.get('type')!='record' or not d.get('resolved'):return None
            matched=[m for m in d['fields'] if m['id']==args[1]['literal'] and m['presence']=='required']
            if len(matched)!=1:return None
            d=matched[0]['domain']
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            return remember(node,d)
        if op=='record-get':
            domain=_record_projection(node,fields,guard)
            return remember(node,domain) if domain else None
        if op=='sequence-at':
            domain=_indexed_element(node,fields,guard)
            return remember(node,domain) if domain else None
        if op=='radix-decode':
            d=_independent_radix_domain(node,fields,guard)
            return remember(node,d) if d else None
        if op=='sub':
            ordered=ordered_difference(args)
            if ordered is not None:return ordered
        if op=='div':
            proven=quotient(args)
            if proven is not None:return proven
        result=nr.combine(op,[derive(a) for a in args])
        # Narrow only an already total native product with identical AST.
        if op=='mul' and result is not None:
            tightened=bounds(node,nr.as_domain(result))
            if tightened is not None:return tightened
        return result
    result=derive(expr)
    direct=nr.as_domain(result)
    if (direct is not None and target is not None and target.get('type')=='integer'
            and subtyping.subset(direct,target) is not True):
        refined=nr.as_domain(nr.subdivide_integer(expr,leaves,target))
        if refined is not None:return refined
    return direct


def _indexed_element(expr,fields,guard):
    """Independently verify projection type and the two index inequalities."""
    if set(expr)!={'op','args'} or expr.get('op')!='sequence-at':return None
    args=expr.get('args',[])
    if len(args)!=2:return None
    sequence,idx=args
    def readable_domain(term):
        if set(term)=={'ref'}:
            owner=fields.get(term['ref'],{})
            if owner.get('role') not in ('input','state','observation'):return None
            if owner.get('presence','required')!='required' and not _implies_value(guard or {},term['ref']):return None
            return owner['domain']
        if term.get('op') in ('record-get','bytes-octets','sequence-slice','sequence-concat','partition-offsets','sequence-flatten','filter-map-indices'):return _octet_expression(term,fields,guard)
        if term.get('op')!='member':return None
        operands=term.get('args',[])
        if len(operands)!=2 or set(operands[0])!={'ref'} or set(operands[1])!={'literal'}:return None
        parent=fields.get(operands[0]['ref'],{})
        if parent.get('role')!='input' or parent.get('presence','required')!='required':return None
        shape=parent['domain']
        while shape.get('type')=='reference' and shape.get('resolved'):shape=shape['of']
        if shape.get('type')!='record' or not shape.get('resolved'):return None
        members=[m for m in shape['fields'] if m['id']==operands[1]['literal'] and m['presence']=='required']
        if len(members)!=1:return None
        d=members[0]['domain']
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
        return d
    domain=readable_domain(sequence)
    if domain is None:return None
    if domain.get('type')!='sequence':return None
    from catlib.semantic_named_types import _resolved
    if not _resolved(domain):return None
    if idx.get('op')=='mod' and idx.get('args',[])[1:]==[{'op':'length','args':[sequence]}]:
        return domain['element'] if _positive_modulo(idx,fields,guard) is not None else None
    if not _integer_term(idx,fields,guard):return None
    size={'op':'length','args':[sequence]}
    if idx=={'op':'sub','args':[size,{'literal':1}]}:
        from catlib.semantic_slice_bounds import slice_in_range
        if (_octet_expression(sequence,fields,guard) is not None
                and slice_in_range(sequence,idx,size,guard,lambda term:0 if term==size else None)):
            return domain['element']
    if set(idx)=={'literal'} and type(idx['literal']) is int:
        if idx['literal']<0:return None
        lo=hi=idx['literal']
    else:
        if idx.get('op')=='sequence-at':d=_indexed_element(idx,fields,guard)
        elif idx.get('op')=='record-get':d=_record_projection(idx,fields,guard)
        elif idx.get('op')=='mod':d=_positive_modulo(idx,fields,guard)
        elif set(idx)=={'ref'} or idx.get('op')=='member':d=readable_domain(idx)
        else:d=_independent_numeric_domain(idx,fields,guard)
        if d is not None and d.get('type')!='integer':return None
        d=d or {}
        lo,hi=d.get('min'),d.get('max')
    size={'op':'length','args':[sequence]}
    def constant(term):
        return term['literal'] if set(term)=={'literal'} and type(term['literal']) is int else None
    # The bits track universally implied lower and upper bounds.
    def evidence(term):
        op=term.get('op');children=term.get('args',[])
        if op=='and':
            result=0
            for child in children:result|=evidence(child)
            return result
        if op=='or':
            result=3 if children else 0
            for child in children:result&=evidence(child)
            return result
        if op not in ('eq','lt','le','gt','ge') or len(children)!=2:return 0
        result=0
        for a,b,operator in [(children[0],children[1],op),(children[1],children[0],{'eq':'eq','lt':'gt','le':'ge','gt':'lt','ge':'le'}[op])]:
            v=constant(b)
            if a==idx and operator in ('eq','gt','ge') and v is not None and v+(operator=='gt')>=0:result|=1
            if a==size and operator in ('eq','gt','ge') and v is not None and hi is not None and v+(operator=='gt')>hi:result|=2
            if a==size and b==idx and operator=='gt':result|=2
        return result
    flags=evidence(guard or {})
    return domain['element'] if (lo is not None and lo>=0 or flags&1) and flags&2 else None


def _integer_term(term,fields,guard):
    from catlib import logical_guard
    fields=logical_guard.present_scope(fields,guard)
    if not logical_guard.guarded_presence_reads(term,fields):return False
    if set(term)=={'literal'}:return type(term['literal']) is int
    if set(term)=={'ref'}:
        field=fields.get(term['ref'],{})
        return field.get('role') in ('input','state','observation') and field['domain'].get('type')=='integer'
    op,args=term.get('op'),term.get('args',[])
    def direct_member(node):
        operands=node.get('args',[])
        if node.get('op')!='member' or len(operands)!=2 or set(operands[0])!={'ref'} or set(operands[1])!={'literal'}:return None
        owner=fields.get(operands[0]['ref'],{})
        if owner.get('role')!='input' or owner.get('presence','required')!='required':return None
        shape=owner['domain']
        while shape.get('type')=='reference' and shape.get('resolved'):shape=shape['of']
        if shape.get('type')!='record' or not shape.get('resolved'):return None
        matches=[m for m in shape['fields'] if m['id']==operands[1]['literal'] and m['presence']=='required']
        if len(matches)!=1:return None
        domain=matches[0]['domain']
        while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
        return domain
    if op=='member':
        d=direct_member(term)
        return d is not None and d.get('type')=='integer'
    if op=='record-get':
        d=_record_projection(term,fields,guard)
        return d is not None and d.get('type')=='integer'
    if op=='sequence-at':
        d=_indexed_element(term,fields,guard)
        return d is not None and d.get('type')=='integer'
    from catlib import semantic_standard
    if op in semantic_standard.OPS:
        spec=semantic_standard.signature(op,args)
        return spec is not None and spec[1].get('type')=='integer' and _symbolic(term,spec[1],fields,guard) is True
    if op=='radix-decode':return _independent_radix_domain(term,fields,guard) is not None
    if op=='floor':
        d=_independent_numeric_domain(term,fields,guard)
        return d is not None and d.get('type')=='integer'
    if op=='mod':return _positive_modulo(term,fields,guard) is not None
    if op=='sum-indices':return _sum_domain(term,fields,guard)=={'type':'integer'}
    if op in ('min-indices','max-indices'):return _extreme_domain(term,fields,guard)=={'type':'integer'}
    if op in ('length','utf16-length') and len(args)==1 and args[0].get('op') in ('utf16-prefix','utf16-trim'):
        return _symbolic(args[0],{'type':'string'},fields,guard) is True
    if op=='length' and len(args)==1:
        child=args[0]
        if child.get('op') in ('bytes-octets','sequence-slice','sequence-concat','record-get','partition-offsets','sequence-flatten','filter-map-indices'):
            d=_octet_expression(child,fields,guard)
            return d is not None and d.get('type')=='sequence'
        if set(child)=={'ref'}:
            f=fields.get(child['ref'],{})
            return f.get('role') in ('input','state','observation') and f['domain'].get('type')=='sequence'
        d=direct_member(child)
        return d is not None and d.get('type')=='sequence'
    if op=='sub' and len(args)!=2:return False
    return op in ('add','sub','mul') and len(args)>=2 and all(_integer_term(x,fields,guard) for x in args)


def _positive_modulo(expr,fields,guard):
    children=expr.get('args',[])
    if expr.get('op')!='mod' or len(children)!=2 or not all(_integer_term(a,fields,guard) for a in children):return None
    divisor=children[1]
    if set(divisor)=={'literal'}:
        return {'type':'integer','min':0,'max':divisor['literal']-1} if divisor['literal']>0 else None
    def guaranteed(node):
        op,args=node.get('op'),node.get('args',[])
        if op=='and':return any(guaranteed(a) for a in args)
        if op=='or':return bool(args) and all(guaranteed(a) for a in args)
        if len(args)!=2:return False
        for i in (0,1):
            if args[i]!=divisor:continue
            other=args[1-i]
            if set(other)!={'literal'} or type(other['literal']) is not int:continue
            if op=='eq' and other['literal']>0:return True
            if (op==('gt' if i==0 else 'lt') and other['literal']>=0
                    or op==('ge' if i==0 else 'le') and other['literal']>0):return True
        return False
    d={}
    if set(divisor)=={'ref'}:d=fields[divisor['ref']]['domain']
    elif divisor.get('op')=='member':
        parent,key=divisor['args'];shape=fields[parent['ref']]['domain']
        while shape.get('type')=='reference' and shape.get('resolved'):shape=shape['of']
        d=next(m['domain'] for m in shape['fields'] if m['id']==key['literal'])
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
    if not (d.get('min',0)>0 or guaranteed(guard or {})):return None
    result={'type':'integer','min':0}
    if type(d.get('max')) is int:result['max']=d['max']-1
    return result


def _independent_presence_member(term,fields):
    if term.get('op')!='record-get' or set(term)!={'op','args'}:return None
    args=term['args']
    if len(args)!=2 or set(args[0])!={'ref'} or set(args[1])!={'literal'} or type(args[1]['literal']) is not str:return None
    owner=fields.get(args[0]['ref'],{})
    if owner.get('role')!='input' or owner.get('presence','required')!='required':return None
    shape=owner['domain']
    while shape.get('type')=='reference' and shape.get('resolved'):shape=shape['of']
    if shape.get('type')!='record' or not shape.get('resolved'):return None
    matches=[m for m in shape['fields'] if m['id']==args[1]['literal']]
    from catlib.semantic_named_types import _resolved
    return matches[0] if len(matches)==1 and _resolved(matches[0]['domain']) else None


def _member_value_on_true(term,condition):
    operator,children=condition.get('op'),condition.get('args',[])
    if operator=='is-present' and len(children)==1:return children[0]==term
    if operator=='and':return any(_member_value_on_true(term,c) for c in children)
    if operator=='or':return bool(children) and all(_member_value_on_true(term,c) for c in children)
    return False


def _independent_radix_domain(expr,fields,guard):
    from catlib import semantic_radix as radix
    if set(expr)!={'op','args'}:return None
    operator,operands=expr['op'],expr['args']
    p=radix.profile(operator,operands)
    if p is None:return None
    term=operands[0]
    numeric={'type':'integer','min':0,'max':radix.maximum(p)}
    if operator=='radix-encode':
        d=(_independent_radix_domain(term,fields,guard) if term.get('op')=='radix-decode'
           else _independent_numeric_domain(term,fields,guard))
        return {'type':'string'} if d is not None and subtyping.subset(d,numeric) is True else None
    if set(term)=={'literal'}:
        if type(term['literal']) is not str:return None
    else:
        source=_octet_expression(term,fields,guard)
        if source is None or source.get('type')!='string':return None
    if operator=='radix-match':return {'type':'boolean'}
    if set(term)=={'literal'} and radix.matches(p,term['literal']):return numeric
    return numeric if radix.guard_matches(expr,guard) else None


def _independent_map_domain(expr,fields,guard):
    scope=_map_scope(expr,fields,guard)
    if scope is None:return None
    body,scoped,active=scope
    if set(body)=={'ref'} or body.get('op') in ('member','record-get','filter-map-indices','partition-offsets','sequence-flatten',
                                                'sequence-slice','sequence-concat','bytes-octets'):
        d=_octet_expression(body,scoped,active)
    elif body.get('op')=='sequence-at':
        d=_indexed_element(body,scoped,active)
    elif set(body)=={'literal'}:
        kind={int:'integer',str:'string',bool:'boolean',type(None):'null'}.get(type(body['literal']))
        d={'type':kind} if kind else None
    else:
        d=_exact_arithmetic(body,scoped,active)
        if d is None and _integer_term(body,scoped,active):d={'type':'integer'}
        if d is None and _index_predicate(body,scoped,active):d={'type':'boolean'}
        if d is None and body.get('op') in ('radix-match','radix-decode','radix-encode'):
            d=_independent_radix_domain(body,scoped,active)
    if d is None:return None
    from catlib.semantic_named_types import _resolved
    return {'type':'sequence','element':d} if _resolved(d) else None


def _octet_expression(expr,fields,guard):
    """Independently reconstruct declared byte and octet sequence Domains."""
    octets={'type':'sequence','element':{'type':'integer','min':0,'max':255}}
    if set(expr)=={'ref'}:
        field=fields.get(expr['ref'],{})
        if field.get('role') not in ('input','state','observation'):return None
        if field.get('presence','required')!='required' and not _implies_value(guard or {},expr['ref']):return None
        d=field['domain']
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
        return d
    if expr.get('op')=='record-get':return _record_projection(expr,fields,guard)
    if expr.get('op')=='member':
        args=expr.get('args',[])
        if len(args)!=2:return None
        return _record_projection({'op':'record-get','args':args},fields,guard)
    if set(expr)=={'literal'}:
        return octets if types.contains(octets,expr['literal']) else None
    if set(expr)!={'op','args'}:return None
    operator,children=expr['op'],expr['args']
    if operator=='filter-map-indices':
        return _independent_map_domain(expr,fields,guard)
    if operator=='partition-offsets' and len(children)==1:
        source=_octet_expression(children[0],fields,guard)
        if source is None or source.get('type')!='sequence':return None
        from catlib.semantic_named_types import _resolved
        if not _resolved(source) or subtyping.subset(source['element'],{'type':'integer'}) is not True:
            return None
        # Each successful step strictly increases the boundary within N.
        # Rejection is [], not undefined evaluation or a partial partition.
        return {'type':'sequence','element':{'type':'integer','min':0}}
    if operator=='sequence-flatten' and len(children)==1:
        d=_octet_expression(children[0],fields,guard)
        if d is None or d.get('type')!='sequence':return None
        element=d['element']
        while element.get('type')=='reference' and element.get('resolved'):element=element['of']
        return element if element.get('type')=='sequence' else None
    if operator=='sequence-concat' and len(children)>=2:
        ds=[_octet_expression(x,fields,guard) for x in children]
        if any(d is None or d.get('type')!='sequence' for d in ds):return None
        return next((target for target in ds if all(subtyping.subset(source,target) is True for source in ds)),None)
    if operator=='sequence-slice' and len(children)==3:
        collection,lower,upper=children
        d=_octet_expression(collection,fields,guard)
        if d is None or d.get('type')!='sequence':return None
        if not _integer_term(lower,fields,guard) or not _integer_term(upper,fields,guard):return None
        from catlib.semantic_slice_bounds import slice_in_range
        def minimum(term):
            if set(term)=={'literal'} and type(term['literal']) is int:return term['literal']
            if term.get('op')=='length':return 0
            dom=(_indexed_element(term,fields,guard) if term.get('op')=='sequence-at'
                 else _octet_expression(term,fields,guard))
            return dom.get('min') if dom and dom.get('type')=='integer' else None
        if slice_in_range(collection,lower,upper,guard,minimum):return d
        return None
    if operator=='bytes-equal' and len(children)==2:
        if all(_octet_expression(n,fields,guard)=={'type':'bytes'} for n in children):return {'type':'boolean'}
    elif operator=='bytes-octets' and len(children)==1:
        if _octet_expression(children[0],fields,guard)=={'type':'bytes'}:return octets
    elif operator=='octets-bytes' and len(children)==1:
        d=_octet_expression(children[0],fields,guard)
        if d is not None and subtyping.subset(d,octets) is True:return {'type':'bytes'}
    return None


def _record_projection(expr,fields,guard):
    """Reconstruct each required member and its base totality from Source."""
    if set(expr)!={'op','args'} or expr.get('op')!='record-get':return None
    args=expr['args']
    if len(args)!=2 or set(args[1])!={'literal'} or type(args[1]['literal']) is not str:return None
    base=args[0]
    from catlib import logical_guard
    fields=logical_guard.present_scope(fields,guard)
    projected=types.guarded_json_member_domain(expr,fields)
    if projected is not None:return projected
    if set(base)=={'ref'}:
        field=fields.get(base['ref'],{})
        if field.get('role') not in ('input','observation') or field.get('presence','required')!='required':return None
        shape=field['domain']
    elif base.get('op')=='sequence-at':shape=_indexed_element(base,fields,guard)
    elif base.get('op')=='record-get':shape=_record_projection(base,fields,guard)
    else:
        from catlib import semantic_standard
        if base.get('op') not in semantic_standard.OPS:return None
        spec=semantic_standard.signature(base['op'],base.get('args',[]))
        if spec is None or _symbolic(base,spec[1],fields,guard) is not True:return None
        shape=spec[1]
    if shape is None:return None
    while shape.get('type')=='reference' and shape.get('resolved'):shape=shape['of']
    if shape.get('type')=='nullable':
        if not _nonnull_term_on_true(guard or {},base):return None
        shape=types.resolved_domain(shape['of'])
    if shape.get('type')=='union':
        # Derive the viable alternatives from Source and the independently
        # proved base. A declared possible type is not proof of a read.
        alternatives=types.union_arms(shape)
        if any(d.get('type')!='record' or not d.get('resolved') for d in alternatives):return None
        def entails(node, coordinate, tag):
            op=node.get('op');children=node.get('args',[])
            if op=='and':return any(entails(c,coordinate,tag) for c in children)
            if op=='or':return bool(children) and all(entails(c,coordinate,tag) for c in children)
            negated=op=='not' and len(children)==1 and children[0].get('op')=='ne'
            if negated:children=children[0].get('args',[])
            return (op=='eq' or negated) and len(children)==2 and any(
                a==coordinate and b=={'literal':tag} for a,b in (children,children[::-1]))
        for name,choices in types.tagged_record_discriminators(shape).items():
            possible=[arm for tag,arm in choices.items()
                      if entails(guard or {},{'op':'record-get','args':[base,{'literal':name}]},tag)]
            if len(possible)>1:return None
            if possible:alternatives=[d for d in alternatives if types.same(d,possible[0])]
        projected=[]
        for alternative in alternatives:
            required=[f['domain'] for f in alternative['fields'] if f['id']==args[1]['literal'] and f['presence']=='required']
            if len(required)!=1:return None
            projected.append(required[0])
        result=types.union_of_domains(projected)
        if result is None:return None
        selected=[{'domain':result,'presence':'required'}]
    else:
        if shape.get('type')!='record' or not shape.get('resolved'):return None
        selected=[f for f in shape['fields'] if f['id']==args[1]['literal']]
        if len(selected)!=1:return None
    if selected[0]['presence']!='required':
        if selected[0]['presence']!='optional' or _independent_presence_member(expr,fields) is None:return None
        if not _member_value_on_true(expr,guard or {}):return None
    result=selected[0]['domain']
    while result.get('type')=='reference' and result.get('resolved'):result=result['of']
    from catlib.semantic_named_types import _resolved
    if result.get('type') not in ('integer','real','rational','boolean','string','enum','record','sequence','bytes','union','instant','nullable','json') or not _resolved(result):return None
    if result.get('type')=='nullable' and logical_guard.projection_known_nonnull(expr,fields):result=types.resolved_domain(result['of'])
    return result


def _sum_domain(expr,fields,guard):
    if set(expr)!={'op','args'} or expr.get('op')!='sum-indices' or len(expr.get('args',[])) not in (4,5):return None
    args=expr['args'];source,name,identity=args[:3];body=args[-1]
    if set(name)!={'literal'} or type(name['literal']) is not str or not name['literal'].isidentifier():return None
    local='local.'+name['literal']
    if local in fields:return None
    if set(source)=={'ref'}:
        field=fields.get(source['ref'],{})
        if field.get('role') not in ('input','state','observation') or field.get('presence','required')!='required':return None
    elif source.get('op') in ('record-get','bytes-octets','sequence-slice','sequence-concat','partition-offsets','sequence-flatten','filter-map-indices'):
        d=_octet_expression(source,fields,guard)
        if d is None or d.get('type')!='sequence':return None
    elif source.get('op')!='member':return None
    # Prove that the declared sequence is a readable resolved sequence by
    # independently checking a synthetic valid index under the nonempty premise.
    size={'op':'length','args':[source]}
    nonempty={'op':'gt','args':[size,{'literal':0}]}
    if _indexed_element({'op':'sequence-at','args':[source,{'literal':0}]},fields,{'op':'and','args':[guard or {'literal':True},nonempty]}) is None:return None
    pending=[body]
    while pending:
        node=pending.pop()
        if node.get('op') in ('call','result-where'):return None
        pending.extend(node.get('args',[]))
    if set(identity)=={'literal'} and type(identity['literal']) is int and identity['literal']==0:kind='integer'
    elif (identity.get('op')=='rational' and identity.get('args')==[{'literal':0},{'literal':1}]
          and all(type(a['literal']) is int for a in identity['args'])):kind='rational'
    else:return None
    scoped=dict(fields)
    scoped[local]={'id':local,'role':'state','presence':'required','domain':{'type':'integer','min':0}}
    premise={'op':'and','args':[guard or {'literal':True},nonempty,{'op':'gt','args':[size,{'ref':local}]}]}
    if len(args)==5:
        predicate=args[3]
        if not _index_predicate(predicate,scoped,premise):return None
        premise={'op':'and','args':[premise,predicate]}
    if kind=='integer' and _integer_term(body,scoped,premise):return {'type':'integer'}
    if kind=='rational' and _exact_arithmetic(body,scoped,premise)=={'type':'rational'}:return {'type':'rational'}
    return None


def _extreme_domain(expr,fields,guard):
    if set(expr)!={'op','args'} or expr.get('op') not in ('min-indices','max-indices') or len(expr.get('args',[]))!=3:return None
    source,name,body=expr['args']
    if set(name)!={'literal'} or type(name['literal']) is not str or not name['literal'].isidentifier():return None
    local='local.'+name['literal']
    if local in fields:return None
    if set(source)=={'ref'}:
        f=fields.get(source['ref'],{})
        if f.get('role') not in ('input','state','observation') or f.get('presence','required')!='required':return None
    elif source.get('op') in ('record-get','bytes-octets','sequence-slice','sequence-concat','partition-offsets','sequence-flatten','filter-map-indices'):
        d=_octet_expression(source,fields,guard)
        if d is None or d.get('type')!='sequence':return None
    elif source.get('op')!='member':return None
    # Independently prove index zero valid under the original Guard.
    if _indexed_element({'op':'sequence-at','args':[source,{'literal':0}]},fields,guard) is None:return None
    pending=[body]
    while pending:
        node=pending.pop()
        if node.get('op') in ('call','result-where'):return None
        pending.extend(node.get('args',[]))
    size={'op':'length','args':[source]}
    scoped={**fields,local:{'id':local,'role':'state','presence':'required','domain':{'type':'integer','min':0}}}
    premise={'op':'and','args':[guard or {'literal':True},{'op':'gt','args':[size,{'literal':0}]},{'op':'gt','args':[size,{'ref':local}]}]}
    if _integer_term(body,scoped,premise):return {'type':'integer'}
    if _exact_arithmetic(body,scoped,premise)=={'type':'rational'}:return {'type':'rational'}
    return None


def _quantified_domain(expr,fields,guard):
    if set(expr)!={'op','args'} or expr.get('op') not in ('all-indices','any-indices') or len(expr.get('args',[]))!=3:return None
    source,name,body=expr['args']
    if set(name)!={'literal'} or type(name['literal']) is not str or not name['literal'].isidentifier():return None
    local='local.'+name['literal']
    if local in fields:return None
    if set(source)=={'ref'}:
        f=fields.get(source['ref'],{})
        if f.get('role') not in ('input','state','observation') or f.get('presence','required')!='required':return None
    elif source.get('op') in ('record-get','bytes-octets','sequence-slice','sequence-concat','partition-offsets','sequence-flatten','filter-map-indices'):
        d=_octet_expression(source,fields,guard)
        if d is None or d.get('type')!='sequence':return None
    elif source.get('op')!='member':return None
    size={'op':'length','args':[source]}
    nonempty={'op':'gt','args':[size,{'literal':0}]}
    if _indexed_element({'op':'sequence-at','args':[source,{'literal':0}]},fields,{'op':'and','args':[guard or {'literal':True},nonempty]}) is None:return None
    pending=[body]
    while pending:
        node=pending.pop()
        if node.get('op') in ('call','result-where'):return None
        pending.extend(node.get('args',[]))
    scoped={**fields,local:{'id':local,'role':'state','presence':'required','domain':{'type':'integer','min':0}}}
    premise={'op':'and','args':[guard or {'literal':True},nonempty,{'op':'gt','args':[size,{'ref':local}]}]}
    return {'type':'boolean'} if _index_predicate(body,scoped,premise) else None


def _index_predicate(expr,fields,guard):
    from catlib import logical_guard
    fields=logical_guard.present_scope(fields,guard)
    if not logical_guard.guarded_presence_reads(expr,fields):return False
    if logical_guard.direct_presence_predicate(expr,fields) or logical_guard.direct_nullable_comparison(expr,fields):return True
    resolve=lambda term:_record_projection(term,fields,guard)
    if types.direct_ecma_regex(expr,fields,resolve) or types.direct_json_shape(expr,fields,lambda term:resolve(term) if term.get('op')=='record-get' else _indexed_element(term,fields,guard)) or types.direct_utf16_all_in(expr,fields,resolve) or types.direct_utf16_length_order(expr,fields,resolve) or types.direct_record_tag_comparison(expr,fields):return True
    if set(expr)=={'literal'}:return type(expr['literal']) is bool
    if set(expr)=={'ref'}:
        f=fields.get(expr['ref'],{})
        return f.get('role') in ('input','state','observation') and f.get('presence','required')=='required' and f['domain'].get('type')=='boolean'
    if set(expr)!={'op','args'}:return False
    op,args=expr['op'],expr['args']
    from catlib import semantic_standard
    if op in semantic_standard.OPS or op in ('if-value','equal-for-all'):return _symbolic(expr,{'type':'boolean'},fields,guard) is True
    if op in ('is-missing','is-undefined','is-present') and len(args)==1 and args[0].get('op')=='record-get':
        return _independent_presence_member(args[0],fields) is not None
    if op=='ordered-permutation':
        from catlib.semantic_collection_relation import operator_domain
        return operator_domain(expr,fields,_order_projection_proved)=={'type':'boolean'}
    if op=='radix-match':return _independent_radix_domain(expr,fields,guard)=={'type':'boolean'}
    if op=='bytes-equal':return _octet_expression(expr,fields,guard)=={'type':'boolean'}
    if op=='member':
        if len(args)!=2 or set(args[0])!={'ref'} or set(args[1])!={'literal'}:return False
        f=fields.get(args[0]['ref'],{})
        if f.get('role')!='input' or f.get('presence','required')!='required':return False
        d=f['domain']
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
        if d.get('type')!='record' or not d.get('resolved'):return False
        members=[m for m in d['fields'] if m['id']==args[1]['literal'] and m['presence']=='required']
        if len(members)!=1:return False
        d=members[0]['domain']
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
        return d.get('type')=='boolean'
    if op in ('record-get','sequence-at'):
        d=(_record_projection(expr,fields,guard) if op=='record-get' else _indexed_element(expr,fields,guard))
        return d is not None and d.get('type')=='boolean'
    if op in ('all-indices','any-indices'):return _quantified_domain(expr,fields,guard) is not None
    if op=='not':return len(args)==1 and _index_predicate(args[0],fields,guard)
    if op in ('and','or'):
        if len(args)<2:return False
        premise=guard or {'literal':True}
        for term in args:
            if not _index_predicate(term,fields,premise):return False
            assumption=term if op=='and' else {'op':'not','args':[term]}
            premise={'op':'and','args':[premise,assumption]}
        return True
    if op in ('eq','ne','lt','le','gt','ge') and len(args)==2:
        if types.direct_instant_order(expr,fields):return True
        if op in ('eq','ne'):
            for term,constant in (args,args[::-1]):
                if constant=={'literal':None} and term.get('op')=='record-get':
                    d=_record_projection(term,fields,guard)
                    if d is not None:return True
                if constant=={'literal':None} and term.get('op') in semantic_standard.OPS:
                    spec=semantic_standard.signature(term['op'],term.get('args',[]))
                    if spec is not None and spec[1].get('type')=='nullable':
                        return _symbolic(term,spec[1],fields,guard) is True
            for original,added in (args,args[::-1]):
                if set(original)!={'ref'} or added.get('op')!='set-add':continue
                parts=added.get('args',[])
                if len(parts)!=2 or parts[0]!=original or set(parts[1])!={'ref'}:continue
                collection=fields.get(original['ref'],{}); item=fields.get(parts[1]['ref'],{})
                if any(f.get('presence','required')!='required' or f.get('role') not in ('input','state','observation') for f in (collection,item)):continue
                d=collection.get('domain',{}); e=d.get('element',{}); v=item.get('domain',{})
                if d.get('type')=='set' and e.get('type') in ('integer','string') and e.get('type')==v.get('type') and subtyping.subset(v,e) is True:return True
        def numeric(term):return _integer_term(term,fields,guard) or _exact_arithmetic(term,fields,guard) in ({'type':'integer'},{'type':'rational'})
        def scalar_literal(a,b):
            if set(b)!={'literal'} or type(b['literal']) not in (str,int,float,bool,type(None)):return False
            def resolved(d):
                while d.get('type')=='reference' and d.get('resolved'):d=d['of']
                return d
            if set(a)=={'ref'}:
                f=fields.get(a['ref'],{})
                if f.get('role') not in ('input','state','observation') or f.get('presence','required')!='required':return False
                d=resolved(f.get('domain',{}))
            elif a.get('op')=='member':
                parts=a.get('args',[])
                if len(parts)!=2 or set(parts[0])!={'ref'} or set(parts[1])!={'literal'}:return False
                f=fields.get(parts[0]['ref'],{})
                if f.get('role')!='input' or f.get('presence','required')!='required':return False
                shape=resolved(f['domain'])
                if shape.get('type')!='record' or not shape.get('resolved'):return False
                ms=[m for m in shape['fields'] if m['id']==parts[1]['literal'] and m['presence']=='required']
                if len(ms)!=1:return False
                d=resolved(ms[0]['domain'])
            elif a.get('op')=='record-get':d=_record_projection(a,fields,guard) or {}
            else:return False
            return d.get('type')=='string' or (d.get('type')=='enum' and
                   all(type(v) in (str,int,float,bool,type(None)) for v in d['values']))
        def total_string(term):
            if set(term)=={'literal'}:return type(term['literal']) is str
            if term.get('op')=='record-get':d=_record_projection(term,fields,guard)
            elif term.get('op')=='sequence-at':d=_indexed_element(term,fields,guard)
            elif set(term)=={'ref'}:
                f=fields.get(term['ref'],{})
                if f.get('role') not in ('input','state','observation') or f.get('presence','required')!='required':return False
                d=f.get('domain')
            else:return False
            if d is None:return False
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            return d.get('type')=='string' or (d.get('type')=='enum' and all(type(v) is str for v in d['values']))
        return all(numeric(a) for a in args) or op in ('eq','ne') and (
            all(_index_predicate(a,fields,guard) for a in args)
            or all(total_string(a) for a in args)
            or any(scalar_literal(a,b) for a,b in (args,args[::-1])))
    return False


def _map_scope(expr,fields,guard):
    if set(expr)!={'op','args'} or expr.get('op')!='filter-map-indices' or len(expr.get('args',[]))!=4:return None
    source,name,predicate,body=expr['args']
    if set(name)!={'literal'} or type(name['literal']) is not str or not name['literal'].isidentifier():return None
    local='local.'+name['literal']
    if local in fields:return None
    if set(source)=={'ref'}:
        f=fields.get(source['ref'],{})
        if f.get('role') not in ('input','state','observation') or f.get('presence','required')!='required':return None
    elif source.get('op') in ('record-get','bytes-octets','sequence-slice','sequence-concat','partition-offsets','sequence-flatten','filter-map-indices'):
        d=_octet_expression(source,fields,guard)
        if d is None or d.get('type')!='sequence':return None
    elif source.get('op')!='member':return None
    size={'op':'length','args':[source]};nonempty={'op':'gt','args':[size,{'literal':0}]}
    if _indexed_element({'op':'sequence-at','args':[source,{'literal':0}]},fields,{'op':'and','args':[guard or {'literal':True},nonempty]}) is None:return None
    scoped={**fields,local:{'id':local,'role':'state','presence':'required','domain':{'type':'integer','min':0}}}
    premise={'op':'and','args':[guard or {'literal':True},nonempty,{'op':'gt','args':[size,{'ref':local}]}]}
    if not _index_predicate(predicate,scoped,premise):return None
    pending=[body]
    while pending:
        n=pending.pop()
        if n.get('op') in ('call','result-where','sum-indices','min-indices','max-indices','all-indices','any-indices'):return None
        pending.extend(n.get('args',[]))
    active={'op':'and','args':[premise,predicate]}
    return body,scoped,active


def _filter_map_proof(expr,target,fields,guard):
    scope=_map_scope(expr,fields,guard)
    if scope is None:return False
    body,scoped,active=scope
    def fits(domain):
        while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
        if domain.get('type')=='union':return any(fits(v) for v in domain['variants'])
        if domain.get('type')!='sequence':return False
        element=domain['element']
        if set(body)=={'literal'}:return types.contains(element,body['literal'])
        if set(body)=={'ref'}:
            f=scoped.get(body['ref'],{})
            return (f.get('role') in ('input','state','observation') and
                    (f.get('presence','required')=='required' or _implies_value(active,body['ref'])) and
                    subtyping.subset(f['domain'],element) is True)
        return _symbolic(body,element,scoped,active) is True
    return fits(target)


def _order_projection_proved(expr,domain,fields):
    from cat_compile_v2 import inspect_expr
    from catlib import typed_domain_rule
    return typed_domain_rule._contains(expr,domain,fields,_typed_rule_symbolic,inspect_expr)


def _typed_rule_symbolic(expr,target,fields,guard=None):
    # Independently establish total exact integer arithmetic when its
    # result is unbounded; finite endpoint inference is not required.
    return (_symbolic(expr,target,fields,guard) is True
            or target=={'type':'integer'} and _integer_term(expr,fields,guard))


def _symbolic(expr, target, fields, guard=None):
    """An independent sufficient condition for exact integer/Set closure."""
    from catlib import logical_guard
    if not logical_guard.guarded_presence_reads(expr,logical_guard.present_scope(fields,guard)):return False
    op,args=expr.get('op'),expr.get('args',[])
    scope=logical_guard.present_scope(fields,guard)
    from catlib import semantic_standard
    if op=='equal-for-all':
        from catlib import semantic_universal, typed_domain_rule
        return semantic_universal.proved(expr,target,scope,guard,
                lambda term,d,fs,g:typed_domain_rule._contains(term,d,fs,_typed_rule_symbolic,inspect_expr,g))
    if op=='if-value':
        from catlib import semantic_conditional, typed_domain_rule
        return semantic_conditional.proved(expr,target,scope,guard,
                lambda term,d,fs,g:typed_domain_rule._contains(term,d,fs,_typed_rule_symbolic,inspect_expr,g))
    if op=='fold-sequence':
        from catlib import semantic_collection_relation as collection, typed_domain_rule
        return collection.fold_proved(expr,target,scope,guard,
                lambda term,d,fs,g:typed_domain_rule._contains(term,d,fs,_typed_rule_symbolic,inspect_expr,g))
    if op in semantic_standard.OPS:
        spec=semantic_standard.signature(op,args)
        if spec is None or subtyping.subset(spec[1],target) is not True:return False
        def contained_standard(term,domain):
            if set(term)=={'literal'}:return types.contains(domain,term['literal'])
            if set(term)=={'ref'}:
                source=scope.get(term['ref'],{})
                if source.get('role') not in ('input','state','observation') or source.get('presence','required')!='required':return False
                return subtyping.subset(_guard_domain(source['domain'],guard or {},term['ref']),domain) is True
            return _symbolic(term,domain,fields,guard) is True
        return all(contained_standard(arg,d) for arg,d in zip(args,spec[0]))
    if target.get('type')=='boolean' and _index_predicate(expr,fields,guard):return True
    scope=logical_guard.present_scope(fields,guard)
    resolve=lambda term:_record_projection(term,fields,guard)
    if types.direct_ascii_lower(expr,scope,resolve):return subtyping.subset({'type':'string'},target) is True
    exact=_exact_arithmetic(expr,fields,guard)
    if exact is not None:return subtyping.subset(exact,target) is True
    numeric_domain=_independent_numeric_domain(expr,fields,guard,target)
    if numeric_domain is not None and subtyping.subset(numeric_domain,target) is True:return True
    op=expr.get('op')
    args=expr.get('args',[])
    if op in ('utf16-prefix','utf16-trim'):
        def contained(term,domain):
            if set(term)=={'literal'}:return types.contains(domain,term['literal'])
            if set(term)=={'ref'}:
                source=scope.get(term['ref'],{})
                if source.get('role') not in ('input','state','observation') or source.get('presence','required')!='required':return False
                return subtyping.subset(_guard_domain(source['domain'],guard or {},term['ref']),domain) is True
            return _symbolic(term,domain,fields,guard) is True
        if subtyping.subset({'type':'string'},target) is not True:return False
        if op=='utf16-prefix':
            return len(args)==2 and contained(args[0],{'type':'string'}) and contained(args[1],{'type':'integer','min':0})
        return (len(args)==3 and contained(args[0],{'type':'string'}) and
                all(set(a)=={'literal'} and types.utf16_alphabet(a['literal']) for a in args[1:]))
    if op in ('length','utf16-length') and len(args)==1 and args[0].get('op') in ('utf16-prefix','utf16-trim'):
        return (_symbolic(args[0],{'type':'string'},fields,guard) is True
                and subtyping.subset({'type':'integer','min':0},target) is True)
    if op in ('radix-match','radix-decode','radix-encode'):
        d=_independent_radix_domain(expr,fields,guard)
        return d is not None and subtyping.subset(d,target) is True
    if op in ('bytes-equal','bytes-octets','octets-bytes','sequence-slice','sequence-concat','partition-offsets','sequence-flatten'):
        d=_octet_expression(expr,fields,guard)
        return d is not None and subtyping.subset(d,target) is True
    if op=='concat':
        if len(args)<2 or subtyping.subset({'type':'string'},target) is not True:return False
        for node in args:
            if set(node)=={'literal'}:
                if type(node['literal']) is not str:return False
            elif set(node)=={'ref'}:
                field=scope.get(node['ref'],{})
                if (field.get('role') not in ('input','state','observation')
                        or field.get('presence','required')!='required'
                        or subtyping.subset(field['domain'],{'type':'string'}) is not True):return False
            elif _symbolic(node,{'type':'string'},fields,guard) is not True:return False
        return True
    if op in ('filter-by','stable-sort-by','ordered-permutation'):
        from catlib.semantic_collection_relation import operator_domain
        source=operator_domain(expr,fields,_order_projection_proved)
        return source is not None and subtyping.subset(source,target) is True
    if op=='filter-map-indices':return _filter_map_proof(expr,target,fields,guard)
    if op in ('all-indices','any-indices'):
        d=_quantified_domain(expr,fields,guard)
        return d is not None and subtyping.subset(d,target) is True
    if op in ('min-indices','max-indices'):
        d=_extreme_domain(expr,fields,guard)
        return d is not None and subtyping.subset(d,target) is True
    if op in ('mod','sum-indices'):
        d=(_positive_modulo(expr,fields,guard) if op=='mod' else _sum_domain(expr,fields,guard))
        return d is not None and subtyping.subset(d,target) is True
    if op=='record-get':
        domain=_record_projection(expr,fields,guard)
        return domain is not None and subtyping.subset(domain,target) is True
    if op=='sequence-at':
        element=types.json_kind_refined_domain(_indexed_element(expr,fields,guard),expr,guard)
        return element is not None and subtyping.subset(element,target) is True
    if op=='utf16-length' and isinstance(args,list) and len(args)==1:
        return types.required_direct_string(args[0],scope,resolve) and subtyping.subset({'type':'integer','min':0},target) is True
    if op=='add' and isinstance(args,list) and len(args)>=2:
        bounds=[]
        for arg in args:
            if not isinstance(arg,dict):return False
            if set(arg)=={'literal'} and type(arg['literal']) is int:
                value=arg['literal'];bounds.append((value,value))
            elif set(arg)=={'ref'} and arg['ref'] in fields:
                field=fields[arg['ref']]
                domain=field['domain']
                if field['role'] not in ('input','state','observation') or domain.get('type')!='integer':
                    return False
                bounds.append((domain.get('min'),domain.get('max')))
            else:return False
        derived={'type':'integer'}
        for position,key in ((0,'min'),(1,'max')):
            endpoints=[pair[position] for pair in bounds]
            if all(type(x) is int for x in endpoints):
                derived[key]=sum(endpoints)
        return subtyping.subset(derived,target) is True
    def constructed_value_fits(node,domain):
        if set(node)=={'literal'}:return types.contains(domain,node['literal'])
        if set(node)=={'ref'}:
            source=fields.get(node['ref'],{})
            return (source.get('role') in ('input','state','observation') and
                    (source.get('presence','required')=='required' or _implies_value(guard or {},node['ref'])) and
                    subtyping.subset(_guard_domain(source['domain'],guard or {},node['ref']),domain) is True)
        if node.get('op')!='record-value':return _symbolic(node,domain,fields,guard) is True
        while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
        if domain.get('type')=='union':
            return any(constructed_value_fits(node,variant) for variant in domain['variants'])
        if domain.get('type')!='record' or not domain.get('resolved'):return False
        arguments=node.get('args',[])
        if len(arguments)%2:return False
        result={}
        for k,v in zip(arguments[::2],arguments[1::2]):
            if set(k)!={'literal'} or type(k['literal']) is not str or k['literal'] in result:return False
            result[k['literal']]=v
        for member in domain['fields']:
            name=member['id'];presence=member['presence']
            if name not in result:
                if presence in ('required','undefined'):return False
                continue
            if presence not in ('required','optional') or not constructed_value_fits(result.pop(name),member['domain']):return False
        return not result
    if op=='record-value':return constructed_value_fits(expr,target)
    if op=='sequence-append':
        # Re-derive the whole source containment and the appended member's
        # containment separately. No assumption about the source syntax.
        sequence=types.resolved_domain(target)
        return (len(args)==2 and sequence.get('type')=='sequence'
                and constructed_value_fits(args[0],sequence)
                and constructed_value_fits(args[1],sequence['element']))
    if op in ('sequence-swap','sequence-replace-member'):
        if not isinstance(args,list) or len(args)!={'sequence-swap':3,'sequence-replace-member':4}[op]:return False
        if set(args[0])!={'ref'} or args[0]['ref'] not in fields:return False
        source=fields[args[0]['ref']]
        if source['role'] not in ('input','state','observation'):return False
        collection=source['domain']
        if collection.get('type')!='sequence' or target.get('type')!='sequence' or subtyping.subset(collection,target) is not True:return False
        # A swap never introduces a new value. Totality of the index
        # arithmetic is derived from its own integer-only expression tree.
        if op=='sequence-replace-member':
            element=collection['element']
            while element.get('type')=='reference' and element.get('resolved'):element=element['of']
            if element.get('type')!='record' or not element.get('resolved') or set(args[2])!={'literal'}:return False
            matches=[f for f in element['fields'] if f['id']==args[2]['literal'] and f['presence']=='required']
            if len(matches)!=1 or not constructed_value_fits(args[3],matches[0]['domain']):return False
        pending=list(args[1:2] if op=='sequence-replace-member' else args[1:])
        while pending:
            node=pending.pop()
            if set(node)=={'literal'} and type(node['literal']) is int:continue
            if set(node)=={'ref'} and node['ref'] in fields:
                field=fields[node['ref']]
                if field['role'] in ('input','state','observation') and field['domain'].get('type')=='integer':continue
            if node.get('op') in ('add','sub') and len(node.get('args',[]))>=2:
                pending.extend(node['args']);continue
            return False
        return True
    if op in ('set-add','set-remove') and isinstance(args,list) and len(args)==2:
        if not all(isinstance(x,dict) and set(x)=={'ref'} and x['ref'] in fields for x in args):
            return False
        owner=fields[args[0]['ref']];item=fields[args[1]['ref']]
        if (owner['role'] not in ('input','state','observation')
                or item['role'] not in ('input','state','observation')):
            return False
        collection=owner['domain']
        if collection.get('type')!='set' or target.get('type')!='set':
            return False
        item_target=(target['element'] if op=='set-add' else collection['element'])
        return (subtyping.subset(collection,target) is True
                and subtyping.subset(item['domain'],item_target) is True)
    return False


def _nonnull_term_on_true(node, term):
    # Independently derive the sufficient implication from original Source.
    op=node.get('op'); children=node.get('args',[])
    if op in ('and','or'):
        evidence=[_nonnull_term_on_true(child,term) for child in children]
        return any(evidence) if op=='and' else bool(evidence) and all(evidence)
    negated=op=='not' and len(children)==1 and children[0].get('op')=='eq'
    if negated: children=children[0].get('args',[])
    if op!='ne' and not negated: return False
    return len(children)==2 and any(
        a==term and b=={'literal':None} for a,b in (children,children[::-1]))


def _nonnull_on_true(node, ref):
    return _nonnull_term_on_true(node, {'ref':ref})


def _integer_guard_domain(domain,guard,ref):
    # Independently collect bounds implied by each true conjunction term.
    if domain.get('type')!='integer':return domain
    lower=[] if 'min' not in domain else [domain['min']]
    upper=[] if 'max' not in domain else [domain['max']]
    def visit(node):
        op=node.get('op');children=node.get('args',[])
        if op=='and':
            for child in children:visit(child)
            return
        if op not in ('eq','lt','le','gt','ge') or len(children)!=2:return
        a,b=children
        for position,(field,literal) in enumerate(((a,b),(b,a))):
            if field!={'ref':ref} or set(literal)!={'literal'} or type(literal['literal']) is not int:continue
            value=literal['literal']
            if op=='eq':lower.append(value);upper.append(value)
            elif (op in ('gt','ge')) != bool(position):lower.append(value+(op in ('lt','gt')))
            else:upper.append(value-(op in ('lt','gt')))
    visit(guard)
    if lower and upper and max(lower)>min(upper):return domain
    return {'type':'integer',**({'min':max(lower)} if lower else {}),**({'max':min(upper)} if upper else {})}


def _guard_domain(domain,guard,ref):
    if domain.get("type")=="nullable" and _nonnull_on_true(guard,ref):
        return domain["of"]
    return _integer_guard_domain(domain,guard,ref)

def _constructive_string_certifies(write,fields,definitions,presence_map):
    from cat_compile_v2 import _result_relation_scope
    expr=write['expr']
    carrier,key,predicate=_result_relation_scope(expr,fields,definitions,_typed_rule_symbolic)
    witness=expr['args'][3]
    if carrier!={'type':'string'} or subtyping.subset(carrier,fields[write['target']]['domain']) is not True:return False
    def term(node,allow_local):
        if set(node)=={'literal'} and type(node['literal']) is str:return ('constant',node['literal'])
        if set(node)!={'ref'}:raise ValueError('not a string term')
        ref=node['ref']
        if ref==key and allow_local:return witness_term
        f=fields.get(ref,{})
        if ref==key or f.get('role') not in ('input','state','observation') or f.get('domain')!={'type':'string'} or presence_map.get(ref,f.get('presence','required'))!='required':raise ValueError('unavailable string term')
        return ('variable',ref)
    witness_term=term(witness,False)
    def truth(node):
        if set(node)=={'literal'} and type(node['literal']) is bool:return {node['literal']}
        if set(node)!={'op','args'}:raise ValueError('unsupported predicate')
        op,args=node['op'],node['args']
        if op in ('eq','ne') and len(args)==2:
            left,right=[term(a,True) for a in args]
            possible={True} if left==right else ({False} if left[0]==right[0]=='constant' else {False,True})
            return {not x for x in possible} if op=='ne' else possible
        if op=='not' and len(args)==1:return {not x for x in truth(args[0])}
        if op in ('and','or') and len(args)>=2:
            possible={op=='and'}
            for arg in args:
                values=truth(arg)
                possible={(a and b) if op=='and' else (a or b) for a in possible for b in values}
            return possible
        raise ValueError('unsupported predicate')
    return truth(predicate)=={True}


def _constructive_bytes_certifies(write,fields,definitions,presence_map):
    from cat_compile_v2 import _result_relation_scope
    e=write['expr'];d,key,predicate=_result_relation_scope(e,fields,definitions,_typed_rule_symbolic)
    if d!={'type':'bytes'} or subtyping.subset(d,fields[write['target']]['domain']) is not True:return False
    def atom(n,local=False):
        if set(n)=={'op','args'} and n['op']=='octets-bytes':
            parts=n['args']
            if len(parts)==1 and set(parts[0])=={'literal'}:
                v=parts[0]['literal']
                if type(v) is list and types.contains(d,v):return ('value',tuple(v))
            raise ValueError('invalid bytes literal')
        if set(n)!={'ref'}:raise ValueError('not a typed bytes term')
        ref=n['ref']
        if ref==key and local:return chosen
        f=fields.get(ref,{})
        if ref==key or f.get('role') not in ('input','state','observation') or f.get('domain')!=d or presence_map.get(ref,f.get('presence','required'))!='required':
            raise ValueError('unavailable bytes reference')
        return ('ref',ref)
    chosen=atom(e['args'][3])
    def evaluate(n):
        if set(n)=={'literal'} and type(n['literal']) is bool:return n['literal']
        if set(n)!={'op','args'}:raise ValueError('unsupported predicate')
        op,children=n['op'],n['args']
        if op=='bytes-equal' and len(children)==2:
            left,right=[atom(x,True) for x in children]
            return True if left==right else False if left[0]==right[0]=='value' else None
        values=[evaluate(x) for x in children]
        if op=='not' and len(values)==1:return None if values[0] is None else not values[0]
        if op=='and' and len(values)>=2:return False if False in values else True if all(v is True for v in values) else None
        if op=='or' and len(values)>=2:return True if True in values else False if all(v is False for v in values) else None
        raise ValueError('unsupported bytes predicate')
    return evaluate(predicate) is True


def _legacy_constructive_certifies(rule,write,fields,definitions,presence_map):
    from cat_compile_v2 import _result_relation_scope
    expr=write['expr'];target=fields[write['target']]
    carrier,_,_=_result_relation_scope(expr,fields,definitions,_typed_rule_symbolic)
    if carrier=={'type':'bytes'}:return _constructive_bytes_certifies(write,fields,definitions,presence_map)
    if carrier.get('type')=='record':
        from catlib.semantic_rotation_witness import zero_offset_source, nonempty
        if subtyping.subset(carrier,target['domain']) is not True:return False
        scoped={ref:{**field,'presence':presence_map.get(ref,field.get('presence','required'))}
                for ref,field in fields.items()}
        if any(scoped.get(ref,{}).get('presence','required')!='required' for ref in used_refs(expr,definitions)):return False
        carrier,key,predicate=_result_relation_scope(expr,scoped,definitions,_typed_rule_symbolic)
        witness=expr['args'][3]
        if not _symbolic(witness,carrier,scoped,rule['when']):return False
        result_scope={**scoped,key:{'id':key,'role':'input','presence':'required','domain':carrier}}
        if not _index_predicate(predicate,result_scope,rule['when']):return False
        source=zero_offset_source(predicate,key,witness)
        if source is None:return False
        domain=_octet_expression(source,scoped,rule['when'])
        return (domain is not None and domain.get('type')=='sequence' and nonempty(source,lambda seq:
                _indexed_element({'op':'sequence-at','args':[seq,{'literal':0}]},scoped,rule['when']) is not None))
    return _constructive_string_certifies(write,fields,definitions,presence_map)


def _finite_result_relation_certifies(rule,write,fields,definitions,presence_map,limit):
    """Independently enumerate every Guard-active context and every candidate."""
    from cat_compile_v2 import _result_relation_scope
    expr=write['expr'];target=fields[write['target']]
    if target['role'] not in ('output','action'):return False
    if len(expr.get('args',[]))==4:
        try:
            if _legacy_constructive_certifies(rule,write,fields,definitions,presence_map):return True
        except (Blocked,types.DomainError,ValueError,TypeError,KeyError,IndexError,ArithmeticError):
            pass
        from catlib import semantic_constructive_relation
        carrier,key,predicate=_result_relation_scope(expr,fields,definitions,_typed_rule_symbolic,guard=rule['when'])
        return (semantic_constructive_relation.prove(carrier,key,predicate,expr['args'][3],fields,definitions,rule['when'],
                    _typed_rule_symbolic,inspect_expr,eval_expr,used_refs,Blocked) and
                semantic_constructive_relation.includes(carrier,key,predicate,target['domain'],rule['when'],_guard_domain,fields,definitions))
    carrier,key,predicate=_result_relation_scope(expr,fields,definitions,_typed_rule_symbolic,guard=rule['when'])
    candidates=types.finite_values(carrier,limit)
    if not candidates:return False
    refs=sorted(used_refs(rule['when'],definitions)|used_refs(expr,definitions))
    dimensions=[]
    for ref in refs:
        field=fields[ref]
        if field['role'] not in ('input','state','observation') or presence_map.get(ref,field.get('presence','required'))!='required':return False
        values=types.finite_values(field['domain'],limit)
        if not values:return False
        dimensions.append(values)
    if math.prod(map(len,dimensions))*len(candidates)>limit:return False
    found=False
    for values in itertools.product(*dimensions):
        env=dict(zip(refs,values));active=eval_expr(rule['when'],env,definitions)
        if type(active) is not bool:return False
        if not active:continue
        found=True;nonempty=False
        for value in candidates:
            permitted=eval_expr(predicate,{**env,key:value},definitions)
            if type(permitted) is not bool:return False
            if permitted:
                nonempty=True
                if not types.contains(target['domain'],value):return False
        if not nonempty:return False
    return found


def _certifies(rule,write,fields,definitions,presence_map,limit=4096):
    target=fields.get(write.get('target'))
    expr=write.get('expr')
    if not isinstance(target,dict) or not isinstance(expr,dict):return False
    domain=target.get('domain')
    if not isinstance(domain,dict):return False
    # Reconstruct one effective input environment at the proof boundary.
    # Every nested operator must see the same independently derived Operation
    # Presence, not the base PI declaration. Never mutate the Source fields.
    fields={ref:{**field,'presence':presence_map.get(ref,field.get('presence','required'))}
            if field.get('role')=='input' else field for ref,field in fields.items()}
    try:
        if expr.get('op')=='result-where':return _finite_result_relation_certifies(rule,write,fields,definitions,presence_map,limit)
        if typed_domain_rule.has_call(expr,definitions):
            return typed_domain_rule.prove_effect(expr,domain,fields,definitions,_typed_rule_symbolic,inspect_expr,rule['when'])
        refs=sorted(used_refs(expr,definitions))
        for ref in refs:
            field=fields.get(ref)
            if field is None or field.get('role') not in ('input','state','observation'):
                return False
            if (field['role']=='input' and presence_map.get(ref,field.get('presence','required'))!='required'
                    and not _implies_value(rule['when'],ref)):
                return False
        if 'literal' in expr:
            return types.contains(domain,expr['literal'])
        if set(expr)=={'ref'}:
            source=fields[expr['ref']]['domain']
            if subtyping.subset(_integer_guard_domain(source,rule['when'],expr['ref']),domain) is True: return True
            return (source.get('type')=='nullable' and _nonnull_on_true(rule['when'],expr['ref'])
                    and subtyping.subset(source['of'],domain) is True)
        if expr.get('op')=='member':
            parent=fields[expr['args'][0]['ref']]
            if parent['role']!='input' or presence_map.get(parent['id'])!='required':return False
            record=parent['domain']
            while record.get('type')=='reference' and record.get('resolved'):record=record['of']
            if record.get('type')!='record' or not record.get('resolved'):return False
            matches=[m for m in record['fields'] if m['id']==expr['args'][1]['literal'] and m['presence']=='required']
            if len(matches)!=1:return False
            member=matches[0]['domain']
            while member.get('type')=='reference' and member.get('resolved'):member=member['of']
            return subtyping.subset(member,domain) is True
        if expr.get('op') in ('filter-by','stable-sort-by','ordered-permutation'):
            # Preserve the original direct-operator scope before narrowing.
            return _symbolic(expr,domain,fields,rule['when'])
        guarded={ref:{**field,'domain':_guard_domain(field['domain'],rule['when'],ref)} for ref,field in fields.items()}
        if _symbolic(expr,domain,guarded,rule['when']):return True
        dimensions=[]
        for ref in refs:
            values=types.finite_values(_guard_domain(fields[ref]['domain'],rule['when'],ref),max_values=limit)
            if values is None or not values:return False
            dimensions.append(values)
        if math.prod(map(len,dimensions))>limit:return False
        for values in itertools.product(*dimensions):
            env=dict(zip(refs,values))
            if not types.contains(domain,eval_expr(expr,env,definitions)):
                return False
        return True
    except (Blocked,types.DomainError,ValueError,TypeError,KeyError,IndexError,OverflowError):
        return False


def certifies_tagged_result(predicate,owner,fields,operations,overrides,rules,definitions,explicit_frames):
    """Independently bind the provided PI and certify every original Outcome.

    Only the syntax projector and interval/grammar primitives are shared.
    The original Effect and projected numeric/radix proof are re-established
    here, not taken from a Compiler receipt or the submitted Model.
    """
    from catlib import semantic_result_pi as result_pi
    from catlib import semantic_radix as radix
    from cat_compile_v2 import _inspect_tagged_pi_result_constraint
    from catlib.output_frame_contract import provided_operation_at_outcome
    owned={k:f for k,f in fields.items() if f.get('source_pi')==owner}
    choices=[op for op in operations if op['source_pi']==owner]
    if not _inspect_tagged_pi_result_constraint(predicate,owned,choices,overrides,definitions):return False
    ref=result_pi.selector(predicate)[0]
    proved=set()
    for rule in rules:
        cut=rule['trigger']
        for n,out in enumerate(rule['allowed'],1):
            writes=[w for w in out['write'] if w['target']==ref]
            try:operation=provided_operation_at_outcome(owner,explicit_frames,choices,cut,rule['id'],n)
            except ValueError:return False
            if operation is None:
                if writes:return False
                continue
            if sum(op['direction']=='accept' and op.get('trigger')==cut for op in operations)>1:return False
            pm=_source_input_presence(rule,fields,operations,overrides)
            if pm is None:return False
            scoped={k:{**f,'presence':pm.get(k,f.get('presence','required')),
                       'domain':_guard_domain(f['domain'],rule['when'],k)} for k,f in fields.items()}
            if len(writes)!=1 or not _certifies(rule,writes[0],fields,definitions,pm):return False
            proved.add(operation['id'])
            projected=result_pi.atoms(predicate,writes[0]['expr'])
            if projected is None:return False
            for check in projected:
                kind,term,*params=check
                if kind=='numeric':
                    derived=_independent_numeric_domain(term,scoped,rule['when'])
                    if not result_pi.numeric_inclusion(derived,*params):return False
                elif kind=='radix':
                    grammar=params[0]
                    if 'literal' in term:
                        if not radix.matches(grammar,term['literal']):return False
                    elif not (result_pi.encoded_grammar_inclusion(term,grammar)
                              and _independent_radix_domain(term,scoped,rule['when'])=={'type':'string'}):return False
                else:return False
    return proved=={op['id'] for op in choices if op['direction']=='provide'}


def unjustified_positive(rules,fields,definitions,compiler_checks,
                         pi_operations=(),operation_presence=()):
    """Return Source Effect IDs that lack a separate positive proof."""
    rejected=[]
    for rule in rules:
        presence_map=_source_input_presence(
            rule,fields,pi_operations,operation_presence)
        for n,outcome in enumerate(rule['allowed'],1):
            for k,write in enumerate(outcome['write'],1):
                ident=f"{rule['source_artifact']}#{rule['id']}:{n}:{k}:{write['target']}"
                if compiler_checks.get(ident,{}).get('result')=='proved':
                    if (presence_map is None or
                            not _certifies(rule,write,fields,definitions,presence_map)):
                        rejected.append(ident)
    return sorted(rejected)
