#!/usr/bin/env python3
"""CAT v2 symbolic-IR prototype: explicit semantics only; fail closed on unknowns.

Model preserves predicates/expressions and derived frame conditions. Concrete
vectors and a separate driver are only used in the later test-code phase.
Not a complete CAT solver, arbitrary-process composer or correctness proof.
"""
from __future__ import annotations
import argparse
import ast
from fractions import Fraction
from copy import deepcopy
import hashlib
import itertools
import math
import io
import json
from pathlib import Path
from typing import Callable, NamedTuple
import re
import sys
import tokenize

from catlib.markdown import parse_frontmatter
from catlib import semantic_types as typed
from catlib import semantic_json_instant as json_time
from catlib import semantic_rules
from catlib import semantic_intrinsic_rules
from catlib import semantic_named_types as named_types
from catlib import semantic_subtyping
from catlib import semantic_collection_relation as collection_relation
from catlib import semantic_interval_partition
from catlib import semantic_string_partition
from catlib import semantic_standard
from catlib import decimal_integer
from catlib import peer_binding
from catlib import typed_domain_rule
from catlib import test_renderers
from catlib.common import Blocked as RuntimeBlocked

ROOT = Path(__file__).resolve().parent.parent

S = 'cat-machine/v2'
M = 'cat-test-model/v2'
D = 'cat-test-driver/v2'
Q = 'cat-tdd-queue/v1'
V = 'cat-test-vectors/v2'
ID = re.compile(r'^[a-z][a-z0-9]*(?:[._-][a-z0-9]+)*$')
CODE = re.compile(r'(?ms)^```cat-machine\s*\n(.*?)\n```\s*$')
INT = re.compile(r'^[+-]?(?:0|[1-9][0-9]*)$')
SAFE_INT = 9007199254740991
OPS = {'eq','ne','lt','le','gt','ge','and','or','not','add','sub','mul',
       'radix-match','radix-decode','radix-encode',
       'bytes-equal','bytes-octets','octets-bytes','sequence-slice','sequence-concat','partition-offsets','sequence-flatten',
       'div','mod','rational','floor','abs','length','utf16-length','utf16-all-in','utf16-prefix','utf16-trim','ecma-regex-test','ascii-lower','concat','to-int','set-add','set-remove','sequence-at','sequence-append','sequence-swap','sequence-replace-member','record-value','call',
       'json-kind-is','json-has-member','json-member-kind-is','json-member-equals','json-keys-equal','is-missing','is-undefined','is-present','member','record-get','filter-by','stable-sort-by','ordered-permutation','sum-indices','all-indices','any-indices','min-indices','max-indices','filter-map-indices','fold-sequence','if-value','equal-for-all'} | semantic_standard.OPS

_PRESENT_GUARD_VALUE=object()

class Blocked(ValueError):
    pass

def require(test, message):
    if not test:
        raise Blocked(message)

def check_keys(obj, needed, optional=(), where='object'):
    require(isinstance(obj, dict), f'{where}: object required')
    missing=set(needed)-set(obj); extra=set(obj)-set(needed)-set(optional)
    require(not missing and not extra, f'{where}: missing {sorted(missing)}; unsupported {sorted(extra)}')
    return obj

def unique(items, where):
    require(len(items)==len(set(items)), f'{where}: duplicate identifier')

def ident(s, where):
    require(isinstance(s,str) and ID.fullmatch(s), f'{where}: invalid identifier {s!r}')
    return s


def _markdown_body(path):
    raw=Path(path).read_text(encoding='utf-8-sig')
    end=raw.find('\n---\n',4)
    require(raw.startswith('---\n') and end>=0, f'{path}: invalid front matter')
    return raw[end+5:]


def _section(text, name):
    m=re.search(r'(?ms)^## '+re.escape(name)+r'\s*$\n(.*?)(?=^##\s|\Z)',text)
    return m.group(1).strip() if m else None


def _section_any(text, *names):
    for name in names:
        sec=_section(text,name)
        if sec is not None:return sec
    return None


def _split_md_row(line):
    line=line.strip()
    require(line.startswith('|') and line.endswith('|'),'Markdown table rows must start/end with |')
    cells=[];buf=[];escaped=False
    for ch in line[1:-1]:
        if escaped:
            buf.append(ch);escaped=False;continue
        if ch=='\\':
            escaped=True;buf.append(ch);continue
        if ch=='|':
            cells.append(''.join(buf).strip().replace('\\|','|'));buf=[]
        else:buf.append(ch)
    cells.append(''.join(buf).strip().replace('\\|','|'))
    return cells


def _table_from_section(sec, label, required=True):
    if sec is None:
        require(not required, f'missing ## {label} section')
        return []
    lines=[x for x in sec.splitlines() if x.strip().startswith('|')]
    if not lines:
        require(not required, f'## {label}: table required')
        return []
    header=_split_md_row(lines[0])
    if label=='Fields/項目':
        require(sum(c in ('Definition reason','定義理由') for c in header)<=1,'duplicate PI definition reason column')
    require(len(lines)>=2 and len(_split_md_row(lines[1]))==len(header),'invalid Markdown table header')
    sep=_split_md_row(lines[1])
    require(all(re.fullmatch(r':?-{3,}:?',x.strip()) for x in sep),'invalid Markdown table separator')
    rows=[]
    for i,line in enumerate(lines[2:],2):
        cells=_split_md_row(line)
        require(len(cells)==len(header),f'## {label}: row width differs from header')
        if cells==header:
            require(i+1<len(lines) and all(re.fullmatch(r':?-{3,}:?',x.strip()) for x in _split_md_row(lines[i+1])),
                    f'## {label}: repeated header without separator')
            continue
        if all(re.fullmatch(r':?-{3,}:?',x.strip()) for x in cells):
            require(_split_md_row(lines[i-1])==header,f'## {label}: stray separator')
            continue
        rows.append(dict(zip(header,cells)))
    return rows


def _table(text, section_name, required=True):
    return _table_from_section(_section(text,section_name),section_name,required)


def _table_any(text, names, required=True):
    sec=_section_any(text,*names)
    return _table_from_section(sec,'/'.join(names),required)


def _cell(row, *names, required=True):
    for n in names:
        if n in row:return row[n].strip()
    require(not required, 'table column required: '+('/'.join(names)))
    return ''


def _canon(value, mapping, where):
    key=value.strip().lower()
    for canonical, aliases in mapping.items():
        if key==canonical.lower() or value.strip() in aliases:return canonical
    raise Blocked(f'{where}: unsupported value {value!r}')


def _bool_text(value, where):
    v=value.strip().lower()
    if v in ('true','yes','1') or value.strip() in ('真','はい'):return True
    if v in ('false','no','0') or value.strip() in ('偽','いいえ'):return False
    raise Blocked(f'{where}: true/false or 真/偽 required')


def semantic_ident(s, where, dotted=True):
    require(isinstance(s,str) and s.strip(), f'{where}: identifier required')
    parts=s.strip().split('.') if dotted else [s.strip()]
    require(all(all(part.isidentifier() for part in x.split('-')) for x in parts), f'{where}: invalid Unicode identifier {s!r}')
    return s.strip()


def _dotted(node):
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return _dotted(node.value) + '.' + node.attr
    raise Blocked('field reference must be dotted identifier')

def _unquote_code(value):
    value=value.strip()
    if len(value)>=2 and value[0]=='`' and value[-1]=='`':return value[1:-1].strip()
    return value


def _split_items(text, sep=','):
    out=[];buf=[];quote=None;escaped=False;depth=0
    for ch in text:
        if escaped:buf.append(ch);escaped=False;continue
        if ch=='\\':buf.append(ch);escaped=True;continue
        if quote:
            buf.append(ch)
            if ch==quote:quote=None
            continue
        if ch in ('\"',"'"):
            quote=ch;buf.append(ch);continue
        if ch in '([{':depth+=1
        elif ch in ')]}':depth-=1
        if ch==sep and depth==0:
            out.append(''.join(buf).strip());buf=[]
        else:buf.append(ch)
    out.append(''.join(buf).strip())
    return [x for x in out if x]


def _scalar_token(token):
    token=token.strip()
    if len(token)>=2 and token[0] in ('\"',"'") and token[-1]==token[0]:
        try:return ast.literal_eval(token)
        except (ValueError,SyntaxError) as exc:raise Blocked('invalid quoted enum literal '+token) from exc
    low=token.lower()
    if low=='true':return True
    if low=='false':return False
    if token=='真':return True
    if token=='偽':return False
    if INT.fullmatch(token):return decimal_integer.parse(token)
    require(bool(token),'empty enum value')
    return token


def parse_domain_text(text):
    text=_unquote_code(text).strip()
    # Recursive enum parsing must precede legacy substitutions, which would
    # corrupt quoted enum values such as "整数".
    if any(marker in text for marker in ('enum{','列挙{','型参照<','ref<','Ref<')):
        try:return typed.parse(text)
        except typed.DomainError as exc:raise Blocked(str(exc)) from exc
    aliases={'真偽':'boolean','整数':'integer','文字列':'string','安全符号付き整数':'safe-signed-integer'}
    for ja,en in aliases.items():text=text.replace(ja,en)
    text=text.replace('集合<','set<').replace('列<','sequence<').replace('列挙{','enum{')
    if text=='boolean':return {'type':'boolean'}
    if text=='integer':return {'type':'integer'}
    m=re.fullmatch(r'integer\[\s*([+-]?\d*)\s*\.\.\s*([+-]?\d*)\s*\]',text)
    if m:
        d={'type':'integer'}
        if m.group(1):d['min']=decimal_integer.parse(m.group(1))
        if m.group(2):d['max']=decimal_integer.parse(m.group(2))
        return d
    if text=='string':return {'type':'string'}
    if text=='string<safe-signed-integer>':return {'type':'string','format':'safe-signed-integer'}
    # Scalar collection elements must be structured Domain nodes too;
    # the recursive parser below owns sets/sequences of every supported type.
    m=re.fullmatch(r'enum\{(.*)\}',text)
    if m:return {'type':'enum','values':[_scalar_token(x) for x in _split_items(m.group(1))]}
    try:return typed.parse(text)
    except typed.DomainError as exc:raise Blocked(str(exc)) from exc


def _normalize_expr_language(text):
    """Translate language aliases token-wise without modifying quoted strings."""
    aliases={'真':'True','偽':'False','なし':'None','かつ':'and','または':'or',
             '区画境界':'partition_offsets','列平坦化':'sequence_flatten','基数一致':'radix_match','基数復号':'radix_decode','基数符号化':'radix_encode','列区間':'sequence_slice','列連結':'sequence_concat','バイト列等値':'bytes_equal','オクテット列':'bytes_octets','バイト列化':'octets_bytes','有理数':'rational','長さ':'length','UTF16長':'utf16_length','整数化':'to_int','連結':'concat','集合追加':'set_add','集合削除':'set_remove','列参照':'sequence_at','項目参照':'record_get','添字総和':'sum_indices','添字内包':'filter_map_indices','添字最小':'min_indices','添字最大':'max_indices','添字全称':'all_indices','添字存在':'any_indices','結果関係':'result_where','列追加':'sequence_append','列交換':'sequence_swap','列項目更新':'sequence_replace_member','否定':'not_fn'}
    try:
        tokens=[]
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type==tokenize.NAME and tok.string in aliases:
                tok=tokenize.TokenInfo(tok.type,aliases[tok.string],tok.start,tok.end,tok.line)
            tokens.append(tok)
        return tokenize.untokenize(tokens)
    except tokenize.TokenError as exc:
        raise Blocked('invalid CAT expression tokenization '+repr(text)) from exc


def _require_finite_literal(value):
    if type(value) is float:
        require(math.isfinite(value),'non-finite numeric literal')
    elif isinstance(value,list):
        for member in value:_require_finite_literal(member)
    elif isinstance(value,dict):
        for member in value.values():_require_finite_literal(member)


def parse_expr_text(text, params=()):
    text=_normalize_expr_language(_unquote_code(text))
    try:root=ast.parse(text,mode='eval').body
    except SyntaxError as exc:raise Blocked('invalid CAT expression '+repr(text)) from exc
    builtin={'partition_offsets':'partition-offsets','sequence_flatten':'sequence-flatten','radix_match':'radix-match','radix_decode':'radix-decode','radix_encode':'radix-encode','sequence_slice':'sequence-slice','sequence_concat':'sequence-concat','bytes_equal':'bytes-equal','bytes_octets':'bytes-octets','octets_bytes':'octets-bytes','rational':'rational','length':'length','len':'length','utf16_length':'utf16-length','utf16_all_in':'utf16-all-in','utf16_prefix':'utf16-prefix','utf16_trim':'utf16-trim','ecma_regex_test':'ecma-regex-test','ascii_lower':'ascii-lower','abs':'abs','floor':'floor','to_int':'to-int',
             'concat':'concat','set_add':'set-add','set_remove':'set-remove','sequence_at':'sequence-at','record_get':'record-get','sequence_append':'sequence-append','sequence_swap':'sequence-swap','sequence_replace_member':'sequence-replace-member','not_fn':'not',
             'is_missing':'is-missing','is_undefined':'is-undefined','is_present':'is-present',
             'json_kind_is':'json-kind-is','json_has_member':'json-has-member','json_member_kind_is':'json-member-kind-is','json_member_equals':'json-member-equals','json_keys_equal':'json-keys-equal',
             'filter_by':'filter-by','stable_sort_by':'stable-sort-by','ordered_permutation':'ordered-permutation','sum_indices':'sum-indices','filter_map_indices':'filter-map-indices','fold_sequence':'fold-sequence','if_value':'if-value','equal_for_all':'equal-for-all','min_indices':'min-indices','max_indices':'max-indices','all_indices':'all-indices','any_indices':'any-indices','result_where':'result-where'}
    builtin.update({op.replace('-','_'):op for op in semantic_standard.OPS})
    compare={ast.Eq:'eq',ast.NotEq:'ne',ast.Lt:'lt',ast.LtE:'le',ast.Gt:'gt',ast.GtE:'ge'}
    binary={ast.Add:'add',ast.Sub:'sub',ast.Mult:'mul',ast.Div:'div',ast.Mod:'mod'}
    def cv(n):
        if isinstance(n,ast.Constant):
            require(type(n.value) in (str,int,float,bool,type(None)),'unsupported literal in CAT expression')
            _require_finite_literal(n.value)
            return {'literal':n.value}
        if isinstance(n,ast.List):
            vals=[]
            for e in n.elts:
                x=cv(e);require(set(x)=={'literal'} and type(x['literal']) in (str,int,bool),'list literals must contain scalar literals')
                vals.append(x['literal'])
            return {'literal':vals}
        if isinstance(n,ast.Dict):
            args=[];keys=set()
            for k,v in zip(n.keys,n.values):
                require(isinstance(k,ast.Constant) and type(k.value) is str and k.value not in keys,'record-value keys must be distinct string literals')
                keys.add(k.value);args.extend(({'literal':k.value},cv(v)))
            return {'op':'record-value','args':args}
        if isinstance(n,ast.Name):
            low=n.id.lower()
            if low=='true':return {'literal':True}
            if low=='false':return {'literal':False}
            if low in ('null','none'):return {'literal':None}
            if n.id in params:return {'ref':'param.'+n.id}
            raise Blocked('bare name is not a field/parameter: '+n.id)
        if isinstance(n,ast.Attribute):return {'ref':_dotted(n)}
        if isinstance(n,ast.BoolOp):return {'op':'and' if isinstance(n.op,ast.And) else 'or','args':[cv(x) for x in n.values]}
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,ast.Not):return {'op':'not','args':[cv(n.operand)]}
        if isinstance(n,ast.UnaryOp) and isinstance(n.op,(ast.USub,ast.UAdd)):
            require(isinstance(n.operand,ast.Constant) and type(n.operand.value) in (int,float),'unary +/- requires numeric literal')
            _require_finite_literal(n.operand.value)
            return {'literal':(-n.operand.value if isinstance(n.op,ast.USub) else n.operand.value)}
        if isinstance(n,ast.BinOp):
            op=binary.get(type(n.op));require(op is not None,'unsupported binary CAT operator')
            return {'op':op,'args':[cv(n.left),cv(n.right)]}
        if isinstance(n,ast.Compare):
            require(len(n.ops)==1 and len(n.comparators)==1,'chained comparisons are unsupported; combine explicit comparisons with and/かつ')
            op=compare.get(type(n.ops[0]));require(op is not None,'unsupported comparison')
            return {'op':op,'args':[cv(n.left),cv(n.comparators[0])]}
        if isinstance(n,ast.Call):
            require(not n.keywords and isinstance(n.func,ast.Name),'CAT calls use positional arguments and simple names')
            args=[cv(x) for x in n.args];name=n.func.id
            if name in builtin:return {'op':builtin[name],'args':args}
            return {'op':'call','name':name,'args':args}
        raise Blocked('unsupported CAT expression element '+type(n).__name__)
    return cv(root)


def _effect_items(value):
    raw=_unquote_code(value).strip()
    if raw in ('','-','—','none','なし','変更なし','no effect'):return []
    out=[]
    for item in _split_items(raw,sep=';'):
        item=_unquote_code(item).strip()
        m=re.match(r'^(.+?)\s*=\s*(.+)$',item)
        require(m is not None and '==' not in m.group(1),'Effect must be `target = expression`')
        target=semantic_ident(m.group(1).strip(),'Effect target')
        out.append({'target':target,'expr':parse_expr_text(m.group(2).strip())})
    unique([x['target'] for x in out],'Effect targets')
    return out


def _readable_spec_v1(path, kind, fm):
    body=_markdown_body(path)
    require(not CODE.findall(body),f'{path}: markdown-v1 must not contain a second cat-machine authority')
    process=fm.get('process')
    if kind=='process':
        sec=_section(body,'Contract') or ''
        m=re.search(r'(?im)^Closed world:\s*(true|false)\s*$',sec)
        require(m is not None,'Process ## Contract requires Closed world: true|false')
        triggers=[]
        for row in _table(body,'Triggers'):
            triggers.append({'id':_cell(row,'ID','Id','id'),'origin':_cell(row,'Origin','origin')})
        return {'schema':S,'kind':kind,'process':process,'triggers':triggers,'closed_world':m.group(1).lower()=='true'}
    if kind=='pi':
        fields=[]
        for row in _table(body,'Fields'):
            fields.append({'id':_cell(row,'ID','Id','id'),'role':_cell(row,'Role','role'),
                           'domain':parse_domain_text(_cell(row,'Domain','domain'))})
        constraints=[]
        for row in _table(body,'Constraints',required=False):
            constraints.append(parse_expr_text(_cell(row,'Expression','Condition','expression','condition')))
        return {'schema':S,'kind':kind,'process':process,'fields':fields,'constraints':constraints}
    if kind=='tce':
        m=re.search(r'(?im)^Coverage:\s*(closed|partial)\s*$',body)
        require(m is not None,'TCE requires `Coverage: closed|partial`')
        rules=[];by={}
        for row in _table(body,'Rules'):
            rid=_cell(row,'ID','Id','id')
            r={'id':rid,'trigger':_cell(row,'Trigger','trigger'),
               'when':parse_expr_text(_cell(row,'Condition','When','condition','when')),'allowed':[]}
            require(rid not in by,'duplicate readable TCE rule '+rid)
            by[rid]=r;rules.append(r)
        outcomes={}
        for row in _table(body,'Effects'):
            rid=_cell(row,'Rule','Rule ID','rule');require(rid in by,'Effect references unknown rule '+rid)
            raw_out=_cell(row,'Outcome','outcome');require(raw_out.isdigit() and int(raw_out)>=1,'Outcome must be positive integer')
            key=(rid,int(raw_out));out=outcomes.setdefault(key,{'write':[]})
            target=_cell(row,'Target','target');expr=_cell(row,'Expression','Effect','expression','effect')
            if target in ('','-','none'):
                require(expr in ('','-','none'),'no-effect outcome must use -/none in both target and expression')
            else:out['write'].append({'target':target,'expr':parse_expr_text(expr)})
        for rid,r in by.items():
            nums=sorted(n for (rr,n) in outcomes if rr==rid)
            require(nums and nums==list(range(1,max(nums)+1)),f'{rid}: Outcomes must start at 1 and be contiguous')
            r['allowed']=[outcomes[(rid,n)] for n in nums]
        return {'schema':S,'kind':kind,'process':process,'coverage':m.group(1).lower(),'rules':rules}
    if kind=='domain-rule':
        definitions=[]
        for row in _table(body,'Definitions'):
            params_text=_cell(row,'Parameters','Params','parameters','params')
            params=[] if params_text in ('','-','none') else [x.strip() for x in _split_items(params_text)]
            definitions.append({'id':_cell(row,'ID','Id','id'),'params':params,
                                'body':parse_expr_text(_cell(row,'Expression','Body','expression','body'),params)})
        return {'schema':S,'kind':kind,'process':process,'definitions':definitions}
    raise Blocked('markdown-v1 unsupported for kind '+kind)


def _readable_spec_v2(path, kind, fm):
    body=_markdown_body(path)
    require(not CODE.findall(body),f'{path}: markdown-v2 must not contain a second cat-machine authority')
    process=fm.get('process')
    if kind=='process':
        sec=_section_any(body,'Contract','契約') or ''
        m=re.search(r'(?im)^(?:Closed world|閉世界):\s*(.+?)\s*$',sec)
        require(m is not None,'Process 契約/Contract requires 閉世界/Closed world')
        interfaces=[_cell(r,'PI','pi') for r in _table_any(body,('Interfaces','境界'),required=False)]
        state=[]
        for row in _table_any(body,('State','仕様状態'),required=False):
            state.append({'id':semantic_ident(_cell(row,'ID','Id','id'),'State ID'), 'role':'state',
                          'domain':parse_domain_text(_cell(row,'Domain','domain'))})
        observations=[]
        for row in _table_any(body,('Observations','観測能力'),required=False):
            # Optional exact Trigger binding. Missing column preserves legacy
            # unqualified observations; no temporal ordering is inferred from
            # source prose, names, or a technology-specific clock.
            availability=_cell(row,'Available on','利用可能Trigger',required=False)
            triggers_available=([semantic_ident(item,'Observation availability Trigger')
                                 for item in _split_items(availability)]
                                if availability not in ('','-','—','none','なし') else None)
            observations.append({'id':semantic_ident(_cell(row,'ID','Id','id'),'Observation ID'),'role':'observation',
                                 'source':_cell(row,'Source','Origin','source','由来','情報源'),
                                 'domain':parse_domain_text(_cell(row,'Domain','domain')),
                                 **({'available_on':triggers_available} if triggers_available is not None else {})})
        actions=[]
        for row in _table_any(body,('Actions','作用能力'),required=False):
            actions.append({'id':semantic_ident(_cell(row,'ID','Id','id'),'Action ID'),'role':'action',
                            'target':_cell(row,'Target','target','対象'),
                            'domain':parse_domain_text(_cell(row,'Domain','domain'))})
        triggers=[]
        for row in _table_any(body,('Triggers','起点')):
            triggers.append({'id':semantic_ident(_cell(row,'ID','Id','id'),'Trigger ID'),
                             'origin':_cell(row,'Source','Origin','source','origin','由来','起点元')})
        return {'schema':S,'kind':kind,'process':process,'interfaces':interfaces,'triggers':triggers,
                'closed_world':_bool_text(m.group(1),'Closed world'),'state_fields':state,
                'observations':observations,'actions':actions}
    if kind=='pi':
        boundary_rows=_table_any(body,('Boundary','境界'))
        require(bool(boundary_rows),'PI Boundary/境界 requires at least one row')
        br=boundary_rows[0]
        peer=peer_binding.normalize_peer(_cell(br,'Peer process','Peer Process','peer','相手Process','相手プロセス'))
        direction=_canon(_cell(br,'Direction','direction','方向'),
                         {'receive':{'受信'},'send':{'送信'},'bidirectional':{'双方向'}},'PI boundary direction')
        fields=[]
        for row in _table_any(body,('Fields','項目')):
            require(not any(k in row for k in ('Role','role','役割')),
                    'markdown-v2 PI must not declare Process state via Role/役割; use Process State/仕様状態')
            fdir=_canon(_cell(row,'Direction','direction','方向'),{'receive':{'受信'},'send':{'送信'}},'PI field direction')
            presence=_canon(_cell(row,'Presence','presence','存在'),
                            {'required':{'必須'},'optional':{'任意'},'absent':{'不在'},'undefined':{'未定義'}},'PI field presence')
            require(sum(k in row for k in ('Definition reason','定義理由'))<=1,'duplicate PI definition reason column')
            reason=_cell(row,'Definition reason','定義理由',required=False)
            fields.append({'id':semantic_ident(_cell(row,'ID','Id','id'),'PI field'),'role':'input' if fdir=='receive' else 'output',
                           'direction':fdir,'presence':presence,'domain':parse_domain_text(_cell(row,'Domain','domain')),
                           **({'definition_reason':reason} if reason else {})})
        operations=[]
        for row in _table_any(body,('Operations','操作'),required=False):
            odir=_canon(_cell(row,'Direction','direction','方向'),{'accept':{'受付'},'provide':{'提供'}},'PI operation direction')
            trig=_cell(row,'Trigger','trigger','起点',required=False)
            operation_peer=peer_binding.normalize_peer(_cell(row,'Peer process','Peer Process','peer','相手Process','相手プロセス',required=False))
            operations.append({'id':semantic_ident(_cell(row,'ID','Id','id'),'PI operation ID'),'direction':odir,
                               'trigger':None if trig in ('','-','—','none','なし') else trig,
                               **({'peer':operation_peer} if operation_peer not in ('','-','—','none','なし') else {})})
        operation_presence=[]
        for row in _table_any(body,('Operation presence','操作別存在'),required=False):
            operation_presence.append({
                'operation':semantic_ident(_cell(row,'Operation','操作'),'Operation presence operation'),
                'field':semantic_ident(_cell(row,'Field','項目'),'Operation presence field'),
                'presence':_canon(_cell(row,'Presence','存在'),
                                  {'required':{'必須'},'optional':{'任意'},'absent':{'不在'},
                                   'undefined':{'未定義'}},'Operation presence state')})
        frame_rows=_section_any(body,'Output frames','提供出力フレーム')
        output_frames=[]
        if frame_rows is not None:
            for row in _table_any(body,('Output frames','提供出力フレーム')):
                number=_cell(row,'Outcome','結果')
                require(number.isdigit() and int(number)>0,'Output frame Outcome must be positive integer')
                operation=_cell(row,'Operation','操作')
                output_frames.append({'trigger':semantic_ident(_cell(row,'Trigger','起点'),'Output frame Trigger'),
                    'rule':semantic_ident(_cell(row,'Behavior','振る舞い'),'Output frame Behavior'),
                    'outcome':int(number),'operation':None if operation=='—' else semantic_ident(operation,'Output frame Operation'),
                    'mode':_canon(_cell(row,'Mode','活性'),{'one':{'必ず一つ'},'zero-or-one':{'零または一つ'},'none':{'非活性'}},'Output frame mode')})
            require(output_frames,'explicit Output frames section must not be empty')
        constraints=[]
        for row in _table_any(body,('Constraints','制約'),required=False):
            constraints.append(parse_expr_text(_cell(row,'Expression','Condition','expression','condition','式','条件')))
        extra_peers=[peer_binding.normalize_peer(_cell(row,'Peer process','Peer Process','peer','相手Process','相手プロセス')) for row in boundary_rows]
        for row in boundary_rows:
            require(_canon(_cell(row,'Direction','direction','方向'),
                           {'receive':{'受信'},'send':{'送信'},'bidirectional':{'双方向'}},'PI boundary direction') == direction,
                    'PI boundary mixed direction requires explicit per-peer operation semantics')
        return {'schema':S,'kind':kind,'process':process,'boundary':{'peer':peer,'direction':direction,**({'peers':extra_peers} if len(extra_peers)>1 else {})},
                'fields':fields,'operations':operations,'operation_presence':operation_presence,
                **({'output_frames':output_frames} if frame_rows is not None else {}),'constraints':constraints}
    if kind=='tce':
        require(_section_any(body,'Rules','Effects') is None,
                'markdown-v2 TCE must use Behaviors/振る舞い; legacy Rules/Effects are markdown-v1 only')
        m=re.search(r'(?im)^(?:Coverage requirement|網羅要求):\s*(.+?)\s*$',body)
        require(m is not None,'TCE requires Coverage requirement/網羅要求')
        coverage=_canon(m.group(1),{'closed':{'閉包'},'partial':{'部分'}},'TCE coverage requirement')
        by={};outcomes={}
        for row in _table_any(body,('Behaviors','振る舞い')):
            rid=semantic_ident(_cell(row,'ID','Id','id'),'Behavior ID')
            trigger=semantic_ident(_cell(row,'Trigger','trigger','起点'),'Behavior trigger')
            when=parse_expr_text(_cell(row,'Condition','When','condition','when','条件'))
            raw_out=_cell(row,'Outcome','outcome','結果');require(raw_out.isdigit() and int(raw_out)>=1,'Outcome/結果 must be positive integer')
            effect_text=_cell(row,'Effects','Effect','effects','effect','効果')
            if rid not in by:by[rid]={'id':rid,'trigger':trigger,'when':when,'allowed':[]}
            else:
                require(by[rid]['trigger']==trigger and by[rid]['when']==when,f'{rid}: repeated behavior rows must keep Trigger/Condition identical')
            key=(rid,int(raw_out));require(key not in outcomes,f'{rid}: duplicate Outcome {raw_out}')
            outcomes[key]={'write':_effect_items(effect_text)}
        rules=[]
        for rid,r in by.items():
            nums=sorted(n for rr,n in outcomes if rr==rid)
            require(nums and nums==list(range(1,max(nums)+1)),f'{rid}: Outcomes must start at 1 and be contiguous')
            r['allowed']=[outcomes[(rid,n)] for n in nums];rules.append(r)
        return {'schema':S,'kind':kind,'process':process,'coverage':coverage,'rules':rules}
    if kind=='domain-rule':
        definitions=[]
        for row in _table_any(body,('Definitions','定義')):
            params_text=_cell(row,'Parameters','Params','parameters','params','引数')
            result_text=_cell(row,'Result Domain','結果Domain',required=False)
            precondition_text=_cell(row,'Precondition','前提条件',required=False)
            require(precondition_text in ('','-','—') or result_text not in ('','-','—'),
                    'DomainRule precondition requires typed signature')
            try:items=(typed_domain_rule.parameter_items(params_text) if result_text not in ('','-','—')
                       else [] if params_text in ('','-','—','none','なし') else _split_items(params_text))
            except (ValueError,typed.DomainError) as exc:raise Blocked(str(exc)) from exc
            ident_text=semantic_ident(_cell(row,'ID','Id','id'),'DomainRule ID',False)
            if result_text not in ('','-','—'):
                names=[];domains=[]
                for item in items:
                    name,sep,declared=item.partition(':')
                    require(bool(sep) and name.strip().isidentifier() and bool(declared.strip()),
                            'typed DomainRule parameter requires name: Domain')
                    names.append(name.strip());domains.append(parse_domain_text(declared.strip()))
                definition={'id':ident_text,'params':names,'param_domains':domains,
                            'result_domain':parse_domain_text(result_text),
                            'body':parse_expr_text(_cell(row,'Expression','Body','expression','body','式'),names)}
                if precondition_text not in ('','-','—'):
                    definition['precondition']=parse_expr_text(precondition_text,names)
                try:typed_domain_rule.signature(definition,defer_resolution=True)
                except (ValueError,typed.DomainError) as exc:raise Blocked(str(exc)) from exc
                require(parse_expr_text(ident_text+'()').get('op')=='call','typed DomainRule ID collides with builtin')
            else:
                names=[semantic_ident(x.strip(),'DomainRule parameter',False) for x in items]
                definition={'id':ident_text,'params':names,
                            'body':parse_expr_text(_cell(row,'Expression','Body','expression','body','式'),names)}
            definitions.append(definition)
        return {'schema':S,'kind':kind,'process':process,'definitions':definitions}
    raise Blocked('markdown-v2 deterministic compiler unsupported for kind '+kind)

def read_artifact(path, kind, allow_draft):
    path=Path(path); fm=parse_frontmatter(path)
    require(fm.get('kind')==kind, f'{path}: expected kind {kind}')
    contract=fm.get('semantic_contract')
    require(contract in ('machine-only','markdown-v1','markdown-v2'),f'{path}: semantic_contract must be markdown-v2 (preferred), markdown-v1 or machine-only (legacy)')
    require(fm.get('status')=='confirmed' or (allow_draft and fm.get('status') in ('draft','candidate')),
            f'{path}: only confirmed inputs are normative; --allow-draft for evidence examples')
    if fm.get('status')=='confirmed':
        require(bool(fm.get('decision_ref')), f'{path}: confirmed requires decision_ref')
    require(isinstance(fm.get('source_refs'),list) and bool(fm['source_refs']),
            f'{path}: source_refs required')
    if contract=='markdown-v1':
        spec=_readable_spec_v1(path,kind,fm)
    elif contract=='markdown-v2':
        spec=_readable_spec_v2(path,kind,fm)
    else:
        matches=CODE.findall(path.read_text(encoding='utf-8-sig'))
        require(len(matches)==1, f'{path}: exactly one legacy cat-machine JSON block required')
        try: spec=json.loads(matches[0])
        except json.JSONDecodeError as e: raise Blocked(f'{path}: {e}') from e
    check_keys(spec,['schema','kind','process'],
               ['triggers','fields','rules','definitions','closed_world','coverage','constraints',
                'interfaces','state_fields','observations','actions','boundary','operations','operation_presence','output_frames'],str(path))
    require(spec['schema']==S and spec['kind']==kind and spec['process']==fm.get('process'),
            f'{path}: frontmatter/semantic body mismatch')
    ident(fm.get('id'),'artifact id'); ident(spec['process'],'process id')
    return fm,spec

def validate_domain(d):
    t=d.get('type')
    if t not in {'enum','boolean','integer','string','set','sequence'} or (t in ('set','sequence') and isinstance(d.get('element'),dict)):
        try:return typed.validate(d)
        except typed.DomainError as exc:raise Blocked(str(exc)) from exc
    check_keys(d,['type'],['values','min','max','format','element'],'domain')
    if t=='enum':
        check_keys(d,['type','values'],where='enum domain')
        require(isinstance(d['values'],list) and bool(d['values']), 'enum nonempty values required')
        require(all(isinstance(v,(str,int,bool)) for v in d['values']), 'enum only str/int/bool')
        require(len({decimal_integer.dumps(x,sort_keys=True) for x in d['values']})==len(d['values']), 'enum duplicate')
    if t=='boolean':check_keys(d,['type'],where='boolean domain')
    if t=='integer':
        check_keys(d,['type'],['min','max'],where='integer domain')
        for v in (d.get('min'),d.get('max')):
            require(v is None or type(v) is int,'integer domain bounds must be integer/null')
        if d.get('min') is not None and d.get('max') is not None:
            require(d['min']<=d['max'], 'empty integer domain')
    if t=='string':
        check_keys(d,['type'],['format'],where='string domain')
        require(d.get('format','any') in ('any','safe-signed-integer'),'unsupported string format')
    if t in ('set','sequence'):
        check_keys(d,['type','element'],where='collection domain')
        require(d['element'] in ('string','integer'),'collection element must be string/integer')
    return d

def safe_integer_text(value):
    return isinstance(value,str) and bool(INT.fullmatch(value)) and len(value.lstrip('+-'))<=16 and abs(int(value))<=SAFE_INT

def same_value(a,b):
    if type(a) is not type(b):return False
    return typed.same(a,b)

def in_domain(d, value):
    t=d['type']
    if t=='enum':return any(type(v)==type(value) and v==value for v in d['values'])
    if t=='boolean':return type(value) is bool
    if t=='integer':return type(value) is int and (d.get('min') is None or value>=d['min']) and (d.get('max') is None or value<=d['max'])
    if t=='string':return isinstance(value,str) and (d.get('format','any')=='any' or safe_integer_text(value))
    if t in ('set','sequence') and isinstance(d.get('element'),str):
        # Legacy machine-only format used a scalar element type name. Current
        # recursive typed IR stores a Domain node instead; never treat its
        # dictionary as a signal that collection elements must be integers.
        return isinstance(value,list) and all(type(v) is (str if d['element']=='string' else int) for v in value) and (t!='set' or len(set(value))==len(value))
    try:return typed.contains(d,value)
    except typed.DomainError as exc:raise Blocked(str(exc)) from exc

def literal_type(v):
    if type(v) is bool:return 'boolean'
    if type(v) is int:return 'integer'
    if type(v) is float:return 'real'
    if type(v) is dict:return 'record'
    if isinstance(v,str):return 'string'
    if isinstance(v,list):return 'sequence'
    return 'null'

def _record_shape(domain):
    while domain.get('type')=='reference' and domain.get('resolved'):
        domain=domain['of']
    return domain if domain.get('type')=='record' and domain.get('resolved') else None


def _member_domain(expr,fields):
    if expr.get('op')!='member':return None
    args=expr.get('args',[])
    require(set(expr)=={'op','args'} and len(args)==2 and set(args[0])=={'ref'}
            and set(args[1])=={'literal'} and isinstance(args[1]['literal'],str),'invalid member projection')
    parent=fields.get(args[0]['ref'])
    require(parent and parent['role']=='input', 'member projection requires declared PI input record')
    require(parent.get('presence','required')=='required', 'member projection reads nonrequired PI input record')
    record=_record_shape(parent['domain'])
    require(record is not None,'member projection requires resolved record')
    member=next((f for f in record['fields'] if f['id']==args[1]['literal']),None)
    require(member and member['presence']=='required','member projection requires declared required member')
    domain=member['domain']
    while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
    require(domain.get('type') in ('boolean','integer','real','rational','string','enum','sequence')
            and not _unresolved_domain(domain),
            'member projection requires a supported resolved nonnullable Domain')
    return domain


def _bind_member_refs(expr,fields):
    # Existing exact field IDs have precedence. A projection is one member
    # level, explicitly bound to the parent field, not another wire field.
    if set(expr)=={'ref'} and expr['ref'] not in fields and not expr['ref'].startswith('param.'):
        parent,sep,member=expr['ref'].rpartition('.')
        if sep and parent in fields and _record_shape(fields[parent]['domain']) is not None:
            bound={'op':'member','args':[{'ref':parent},{'literal':member}]}
            _member_domain(bound,fields)
            expr.clear();expr.update(bound);return
    for arg in expr.get('args',[]):_bind_member_refs(arg,fields)


def _member_parents(expr):
    if expr.get('op')=='equal-for-all' and len(expr.get('args',[]))==5:
        _,name,_,a,b=expr['args']
        if set(name)=={'literal'} and type(name['literal']) is str:
            return (_member_parents(a)|_member_parents(b))-{'local.'+name['literal']}
    if expr.get('op')=='fold-sequence' and len(expr.get('args',[]))==7:
        source,_,seed,_,a,b,body=expr['args']
        if all(set(n)=={'literal'} and type(n['literal']) is str for n in (a,b)):
            return (_member_parents(body)-{'local.'+a['literal'],'local.'+b['literal']}) | _member_parents(source) | _member_parents(seed)
    split=collection_relation.projection_split(expr)
    if split is not None:
        args=expr['args'];name=args[split]
        if set(name)=={'literal'} and type(name['literal']) is str:
            return (_member_parents(args[-1])-{'local.'+name['literal']}) | set().union(*(_member_parents(a) for a in args[:split]))
    if expr.get('op')=='result-where' and len(expr.get('args',[])) in (3,4):
        _,name,predicate,*witness=expr['args']
        if set(name)=={'literal'} and type(name['literal']) is str:
            return (_member_parents(predicate)-{'local.'+name['literal']}) | set().union(*(_member_parents(w) for w in witness))
    if expr.get('op')=='member':return {expr['args'][0]['ref']}
    if expr.get('op')=='record-get' and len(expr.get('args',[]))==2 and set(expr['args'][0])=={'ref'}:
        return {expr['args'][0]['ref']}
    return set().union(*(_member_parents(a) for a in expr.get('args',[]))) if expr.get('args') else set()


def _comparison_value_refs(expr, definitions, fields):
    # A validated scalar member reads its own Domain, not the parent record's
    # sibling values. Keep used_refs unchanged for provenance and ownership.
    if expr.get('op')=='member' or typed.direct_record_tag_domain(expr,fields):return set()
    if expr.get('op')=='record-get':
        domain=_record_get_domain(expr,fields)
        if domain is not None and domain.get('type') in ('integer','real','rational','boolean','string','enum'):
            return set()
    if 'ref' in expr or expr.get('op')=='call':return used_refs(expr,definitions)
    return set().union(*(_comparison_value_refs(a,definitions,fields) for a in expr.get('args',[])))


def _index_scope(expr,fields):
    args=expr.get('args',[]);op=expr.get('op')
    require(set(expr)=={'op','args'} and op in ('sum-indices','all-indices','any-indices','min-indices','max-indices')
            and (len(args) in (4,5) if op=='sum-indices' else len(args)==3),
            'index binder needs sequence, local name, optional sum identity/predicate, body')
    source,name=args[:2];body=args[-1]
    require(set(name)=={'literal'} and type(name['literal']) is str and name['literal'].isidentifier(),
            'index binder needs a simple local name literal')
    key='local.'+name['literal']
    require(key not in fields,'index binder local name collides with a declared field or outer binder')
    if set(source)=={'ref'}:
        field=fields.get(source['ref'],{})
        require(field.get('role') in ('input','state','observation') and field.get('presence','required')=='required',
                'index binder requires a readable required sequence')
        domain=field['domain']
    else:
        require(source.get('op') in ('member','record-get','bytes-octets','sequence-slice','sequence-concat','partition-offsets','sequence-flatten','filter-map-indices'),'index binder requires a declared or explicitly derived sequence')
        domain=_bytes_expression_domain(source,fields)
        require(domain is not None,'index binder source Domain unresolved')
    require(domain.get('type')=='sequence' and not _unresolved_domain(domain),'index binder requires a resolved sequence')
    kind='boolean'
    if op=='sum-indices':
        zero=args[2]
        if set(zero)=={'literal'} and type(zero['literal']) is int and zero['literal']==0:
            kind='integer'
        elif (zero.get('op')=='rational' and zero.get('args')==[{'literal':0},{'literal':1}]
              and all(type(a['literal']) is int for a in zero['args'])):
            kind='rational'
        else:raise Blocked('sum_indices identity must be 0 or rational(0,1)')
    # Each nested exact binder receives its own lexical scope and must
    # prove totality under the enclosing index premises. No new recursion,
    # arbitrary DomainRule body is admitted. Computed sequence sources
    # must prove totality before entering the binder.
    forbidden={'call','result-where'}
    def safe_scope(node):
        return (node.get('op') not in forbidden and
                all(safe_scope(a) for a in node.get('args',[])))
    require(safe_scope(body),'unsupported nested binder or DomainRule call in index expression')
    scoped={**fields,key:{'id':key,'role':'state','domain':{'type':'integer','min':0},'presence':'required'}}
    if op=='sum-indices' and len(args)==5:
        predicate=args[3]
        # Use the existing quantifier scope contract for the selection condition.
        _,_,predicate_scope,_=_index_scope({'op':'all-indices','args':[source,name,predicate]},fields)
        require(inspect_expr(predicate,predicate_scope,{})=='boolean','sum_indices predicate must be boolean')
    if op in ('min-indices','max-indices'):
        kind=inspect_expr(body,scoped,{})
        require(kind in ('integer','rational'),'extremum body must be exact integer or rational')
    length={'op':'length','args':[source]}
    local_guard={'op':'and','args':[{'op':'lt','args':[{'ref':key},length]},
                                    {'op':'gt','args':[length,{'literal':0}]}]}
    return kind,body,scoped,local_guard


def _index_source_total(source,fields,guard):
    # Prove eager evaluation of a derived source before adding any local
    # index/length premise. Empty results cannot hide a partial source.
    d=_bytes_expression_domain(source,fields,guard,prove=True)
    return d is not None and d.get('type')=='sequence'


def _sum_indices_domain(expr,fields,guard):
    if expr.get('op')!='sum-indices':return None
    try:
        kind,body,scoped,local_guard=_index_scope(expr,fields)
        if not _index_source_total(expr['args'][0],fields,guard):return None
        if inspect_expr(body,scoped,{})!=kind:return None
        active={'op':'and','args':[guard or {'literal':True},local_guard]}
        if len(expr['args'])==5:
            predicate=expr['args'][3]
            if not _total_index_predicate(predicate,scoped,active):return None
            active={'op':'and','args':[active,predicate]}
        # Each index is in range for this specific sequence. Exact addition is
        # closed on the unbounded integer/rational Domain, including empty sum.
        if kind=='integer' and _integer_term_total(body,scoped,active):return {'type':'integer'}
        if kind=='rational' and _rational_expression_domain(body,scoped,active)=={'type':'rational'}:return {'type':'rational'}
    except (Blocked,KeyError,TypeError,ValueError):pass
    return None


def _extreme_indices_domain(expr,fields,guard):
    if expr.get('op') not in ('min-indices','max-indices'):return None
    try:
        kind,body,scoped,local_guard=_index_scope(expr,fields)
        if not _index_source_total(expr['args'][0],fields,guard):return None
        # An extremum exists only for a nonempty finite sequence. Do not use
        # the local binder's nonempty premise to prove outer nonemptiness.
        if _sequence_at_proved_domain({'op':'sequence-at','args':[expr['args'][0],{'literal':0}]},fields,guard) is None:return None
        active={'op':'and','args':[guard or {'literal':True},local_guard]}
        if kind=='integer' and _integer_term_total(body,scoped,active):return {'type':'integer'}
        if kind=='rational' and _rational_expression_domain(body,scoped,active)=={'type':'rational'}:return {'type':'rational'}
    except (Blocked,KeyError,TypeError,ValueError):pass
    return None


def _filter_map_scope(expr,fields):
    require(set(expr)=={'op','args'} and expr['op']=='filter-map-indices' and len(expr['args'])==4,
            'filter_map_indices requires sequence, local name, predicate and body')
    source,name,predicate,body=expr['args']
    _,_,scoped,local_guard=_index_scope({'op':'all-indices','args':[source,name,predicate]},fields)
    require(inspect_expr(predicate,scoped,{})=='boolean','filter_map_indices predicate must be boolean')
    def safe(node):
        return (node.get('op') not in ('call','result-where','sum-indices','min-indices','max-indices','all-indices','any-indices')
                and all(safe(a) for a in node.get('args',[])))
    require(safe(body),'unsupported nested binder or call in filter_map_indices body')
    inspect_expr(body,scoped,{})
    return predicate,body,scoped,local_guard


def _filter_map_contains(expr,target,fields,guard):
    try:
        predicate,body,scoped,local_guard=_filter_map_scope(expr,fields)
        if not _index_source_total(expr['args'][0],fields,guard):return False
        premise={'op':'and','args':[guard or {'literal':True},local_guard]}
        if not _total_index_predicate(predicate,scoped,premise):return False
        active={'op':'and','args':[premise,predicate]}
        def fits(domain):
            while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
            if domain.get('type')=='union':return any(fits(v) for v in domain['variants'])
            if domain.get('type')!='sequence' or _unresolved_domain(domain):return False
            element=domain['element']
            if set(body)=={'literal'}:return typed.contains(element,body['literal'])
            if set(body)=={'ref'}:
                f=scoped.get(body['ref'],{})
                return (f.get('role') in ('input','state','observation') and
                        (f.get('presence','required')=='required' or _guard_guarantees_present(active,body['ref'])) and
                        semantic_subtyping.subset(f['domain'],element) is True)
            return _symbolic_effect_containment(body,element,scoped,active) is True
        return fits(target)
    except (Blocked,typed.DomainError,KeyError,TypeError,ValueError):return False


def _result_relation_scope(expr,fields,definitions,rule_symbolic=None,*,guard=None):
    """Typed candidate carrier, distinct from the receiving output Domain."""
    require(set(expr)=={'op','args'} and expr['op']=='result-where'
            and len(expr['args']) in (3,4),'result_where requires carrier, local name, predicate and optional witness')
    carrier,name,predicate=expr['args'][:3]
    require(set(carrier)=={'literal'} and type(carrier['literal']) is str,
            'result_where carrier must be a Domain literal')
    require(set(name)=={'literal'} and type(name['literal']) is str and name['literal'].isidentifier(),
            'result_where requires a simple local name')
    key='local.'+name['literal']
    require(key not in fields,'result_where local name collides with declared field')
    try:
        domain=typed.parse(carrier['literal']);typed.validate(domain)
    except typed.DomainError as exc:raise Blocked('invalid result_where carrier Domain') from exc
    require(not _unresolved_domain(domain),'unresolved result_where carrier Domain')
    forbidden={'result-where'}
    def check_names(node):
        if node.get('op')=='call':
            require(node.get('name') in definitions,'unknown DomainRule '+str(node.get('name')))
        for arg in node.get('args',[]):check_names(arg)
    check_names(predicate)
    def safe(node):
        if node.get('op')=='call' and not typed_domain_rule.is_typed(definitions[node['name']]):return False
        return node.get('op') not in forbidden and all(safe(a) for a in node.get('args',[]))
    require(safe(predicate),'unsupported nested binder or call in result_where')
    # The synthetic record is a lexical result coordinate, not a PI field.
    # Use the same required-record projection checks as for a readable PI.
    scoped={**fields,key:{'id':key,'role':'input','domain':domain,'presence':'required'}}
    if typed_domain_rule.has_call(predicate,definitions):
        # Prove the actual predicate under the active Guard and lexical
        # candidate Domain. Enumerate/evaluate its original AST below.
        try:proved=typed_domain_rule.prove_predicate(predicate,fields,definitions,
                    rule_symbolic or _typed_rule_symbolic,inspect_expr,
                    guard=guard,result_binding=(key,domain))
        except (ValueError,typed.DomainError,KeyError,TypeError) as exc:raise Blocked(str(exc)) from exc
        require(proved,'result_where typed DomainRule predicate totality or Boolean Domain unproved')
    else:require(inspect_expr(predicate,scoped,definitions)=='boolean','result_where predicate must be boolean')
    require(all(fields.get(r,{}).get('role') in ('input','state','observation')
                for r in used_refs(predicate,definitions)-{key}), 'result_where reads unavailable field')
    if len(expr['args'])==4:
        witness=expr['args'][3]
        check_names(witness)
        require(safe(witness),'unsupported nested relation or untyped call in constructive witness')
        require(all(fields.get(r,{}).get('role') in ('input','state','observation') for r in used_refs(witness,definitions)),
                'constructive witness reads unavailable field')
        if not typed_domain_rule.has_call(witness,definitions):
            inspect_expr(witness,fields,definitions)
    return domain,key,predicate


def _constructive_string_relation(expr,fields,definitions):
    carrier,key,predicate=_result_relation_scope(expr,fields,definitions)
    witness=expr['args'][3]
    def term(node,local):
        if set(node)=={'literal'}:return type(node['literal']) is str
        if set(node)!={'ref'}:return False
        ref=node['ref']
        if ref==key:return local
        field=fields.get(ref,{})
        return field.get('role') in ('input','state','observation') and field.get('domain')=={'type':'string'} and field.get('presence','required')=='required'
    def boolean(node):
        if set(node)=={'literal'}:return type(node['literal']) is bool
        if set(node)!={'op','args'}:return False
        op,args=node['op'],node['args']
        if op in ('eq','ne'):return len(args)==2 and all(term(a,True) for a in args)
        if op=='not':return len(args)==1 and boolean(args[0])
        return op in ('and','or') and len(args)>=2 and all(boolean(a) for a in args)
    require(term(witness,False) and boolean(predicate),'unsupported constructive string relation fragment or unavailable reference')
    def prove(node):
        if 'literal' in node:return node['literal']
        op,args=node['op'],node['args']
        if op in ('eq','ne'):
            a,b=[witness if x=={'ref':key} else x for x in args]
            equal=True if a==b else (a['literal']==b['literal'] if 'literal' in a and 'literal' in b else None)
            return (not equal if op=='ne' else equal) if equal is not None else None
        values=[prove(x) for x in args]
        if op=='not':return None if values[0] is None else not values[0]
        if op=='and':return False if False in values else (True if all(v is True for v in values) else None)
        return True if True in values else (False if all(v is False for v in values) else None)
    require(prove(predicate) is True,'constructive witness does not establish predicate for all contexts')
    return carrier,key,predicate,witness


def _constructive_bytes_relation(expr,fields,definitions):
    carrier,key,predicate=_result_relation_scope(expr,fields,definitions)
    require(carrier=={'type':'bytes'},'constructive bytes carrier required')
    witness=expr['args'][3]
    def term(node,allow_local):
        if node.get('op')=='octets-bytes':
            args=node.get('args',[])
            if len(args)==1 and set(args[0])=={'literal'} and type(args[0]['literal']) is list and typed.contains(carrier,args[0]['literal']):
                return ('constant',typed.octet_values(args[0]['literal']))
            raise Blocked('constructive bytes constant must be explicit octet literal')
        if set(node)!={'ref'}:raise Blocked('constructive bytes operand must be required reference or explicit constant')
        ref=node['ref']
        if ref==key:
            require(allow_local,'constructive witness cannot read result local')
            return witness_term
        f=fields.get(ref,{})
        require(f.get('role') in ('input','state','observation') and f.get('presence','required')=='required'
                and f.get('domain')==carrier,'constructive bytes reference unavailable')
        return ('reference',ref)
    witness_term=term(witness,False)
    def truth(node):
        if set(node)=={'literal'} and type(node['literal']) is bool:return {node['literal']}
        require(set(node)=={'op','args'},'unsupported constructive bytes predicate')
        op,args=node['op'],node['args']
        if op=='bytes-equal' and len(args)==2:
            a,b=(term(x,True) for x in args)
            return {True} if a==b else ({False} if a[0]==b[0]=='constant' else {True,False})
        if op=='not' and len(args)==1:return {not x for x in truth(args[0])}
        if op in ('and','or') and len(args)>=2:
            values={op=='and'}
            for arg in args:
                other=truth(arg)
                values={(a and b) if op=='and' else (a or b) for a in values for b in other}
            return values
        raise Blocked('unsupported constructive bytes predicate')
    require(truth(predicate)=={True},'constructive witness does not establish predicate for all contexts')
    return carrier,key,predicate,witness


def _legacy_constructive_relation(expr,fields,definitions,guard=None):
    carrier,key,predicate=_result_relation_scope(expr,fields,definitions,guard=guard)
    require(carrier.get('type')=='record' or carrier in ({'type':'string'},{'type':'bytes'}),
            'outside existing constructive relation fragment')
    if carrier['type']=='record':
        from catlib.semantic_rotation_witness import zero_offset_source, nonempty
        witness=expr['args'][3]
        require(all(fields.get(ref,{}).get('presence','required')=='required'
                    for ref in used_refs(expr,definitions)), 'constructive record relation reads nonrequired field')
        require(_symbolic_effect_containment(witness,carrier,fields,guard) is True,
                'constructive record witness totality or carrier inclusion unproved')
        scoped={**fields,key:{'id':key,'role':'input','domain':carrier,'presence':'required'}}
        require(_total_index_predicate(predicate,scoped,guard),'constructive record predicate totality unproved')
        source=zero_offset_source(predicate,key,witness)
        require(source is not None,'unsupported constructive record existence proof')
        # A strict singleton slice has length one only after its own bounds
        # and source totality have been proved (not from AST shape alone).
        domain=_bytes_expression_domain(source,fields,guard,prove=True)
        require(domain is not None and domain.get('type')=='sequence' and nonempty(source,lambda seq:
                _sequence_at_proved_domain({'op':'sequence-at','args':[seq,{'literal':0}]},fields,guard) is not None),
                'constructive record existential source nonemptiness unproved')
        return carrier,key,predicate,witness
    return (_constructive_bytes_relation(expr,fields,definitions) if carrier['type']=='bytes'
            else _constructive_string_relation(expr,fields,definitions))


def _constructive_relation(expr,fields,definitions,guard=None):
    try:
        return _legacy_constructive_relation(expr,fields,definitions,guard)
    except (Blocked,typed.DomainError,ValueError,TypeError,KeyError,IndexError,ArithmeticError):
        pass
    from catlib import semantic_constructive_relation
    carrier,key,predicate=_result_relation_scope(expr,fields,definitions,guard=guard)
    witness=expr['args'][3]
    require(semantic_constructive_relation.prove(carrier,key,predicate,witness,fields,definitions,guard,
                _typed_rule_symbolic,inspect_expr,eval_expr,used_refs,Blocked),
            'constructive relation predicate totality, witness containment or existence unproved')
    return carrier,key,predicate,witness


RESULT_MEMBERSHIP = 'cat-result-membership/v1'


def _relation_definitions(predicate, definitions):
    """Only the transitive typed definitions referenced by the predicate."""
    selected={}
    def visit(node):
        require(type(node) is dict,'invalid result membership expression node')
        if node.get('op')=='call':
            name=node['name']
            if name not in selected:
                definition=definitions[name]
                require(typed_domain_rule.is_typed(definition),'result membership requires a typed definition')
                typed_domain_rule.signature(definition)
                selected[name]=definition
                visit(definition['body'])
                if 'precondition' in definition:visit(definition['precondition'])
        for arg in node.get('args',[]):visit(arg)
    visit(predicate)
    return {k:deepcopy(selected[k]) for k in sorted(selected)}


def result_membership_descriptor(relation):
    """Lift the existing closed string/bytes descriptor to the common schema.

    The old descriptor already substitutes all free context references during
    Case generation. Retain its predicate; do not choose a concrete witness.
    Other schemas are not interchangeable.
    """
    if (type(relation) is dict and set(relation)=={'carrier','local','predicate'}
            and relation['carrier'] in ({'type':'string'},{'type':'bytes'})):
        relation={**relation,'schema':RESULT_MEMBERSHIP,'context':{},'definitions':{}}
    _result_relation_context(relation)
    return relation


def _result_relation_context(relation):
    check_keys(relation,['schema','carrier','local','predicate','context','definitions'],where='result membership')
    require(relation['schema']==RESULT_MEMBERSHIP,'unsupported result membership schema')
    carrier,key,predicate=relation['carrier'],relation['local'],relation['predicate']
    typed.validate(carrier)
    require(type(key) is str and key.startswith('local.') and key[6:].isidentifier(),'invalid result membership binder')
    definitions=relation['definitions'];context=relation['context']
    require(type(definitions) is dict and type(context) is dict and key not in context,'invalid result membership scope')
    require(set(definitions)==set(_relation_definitions(predicate,definitions)), 'result membership definition inventory mismatch')
    require(set(context)==used_refs(predicate,definitions)-{key},'result membership context inventory mismatch')
    env={}
    for name,entry in context.items():
        check_keys(entry,['domain','value'],where='result membership context')
        domain=typed.validate(entry['domain'])
        member=_decode_vector_value(domain,entry['value'])
        require(typed.contains(domain,member),'result membership context outside Domain')
        env[name]=member
    return carrier,key,predicate,definitions,env


def _result_relation_matches(context,value):
    carrier,key,predicate,definitions,env=context
    return typed.contains(carrier,value) and eval_expr(predicate,{**env,key:value},definitions) is True


def result_relation_accept(relation,value):
    """Decide concrete membership with the canonical exact evaluator.

    The relation is generated from a conformed Model, not proof supplied by
    the implementation. Never replace its predicate by an existence witness.
    The caller supplies an actual semantic value (not an encoded wire value).
    """
    try:
        return _result_relation_matches(_result_relation_context(relation),value)
    except (Blocked,typed.DomainError,ValueError,TypeError,KeyError,IndexError,ArithmeticError,RecursionError):
        return False


def result_membership_runtime_sha256():
    """Identify the common evaluator and its shared semantic dependencies.

    Generated test identities change if the evaluator changes, not merely if
    the serialized predicate changes. No runner or product path is embedded.
    """
    scripts=Path(__file__).resolve().parent
    paths=[scripts/'cat_compile_v2.py', *sorted(p for p in (scripts/'catlib').rglob('*') if p.suffix in ('.py','.java') and p.is_file())]
    inventory=[(p.relative_to(scripts).as_posix(),hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths]
    return hashlib.sha256(json.dumps(inventory,separators=(',',':')).encode('utf-8')).hexdigest()


def result_membership_request(raw, runtime_sha256):
    """One runner-neutral request over the existing exact CAT value encoding.

    A malformed request, unavailable evaluator or stale runtime is a transport
    error, not an observed violation of the specification. No witness is used.
    """
    require(runtime_sha256==result_membership_runtime_sha256(),'result membership runtime identity mismatch')
    def unique_object(pairs):
        obj={}
        for k,v in pairs:
            require(k not in obj,'duplicate result membership JSON key')
            obj[k]=v
        return obj
    def invalid_number(token):
        raise Blocked('non-finite result membership JSON number')
    def finite_float(token):
        value=float(token)
        require(math.isfinite(value),'non-finite result membership JSON number')
        return value
    request=decimal_integer.loads(raw,object_pairs_hook=unique_object,parse_constant=invalid_number,parse_float=finite_float)
    from catlib import runner_value
    exact_runner = type(request) is dict and 'transport' in request
    if exact_runner:
        require(request.pop('transport')==runner_value.VERSION, 'unsupported exact runner transport')
        require('value' in request, 'exact runner value missing')
        request['value']=runner_value.decode(request['value'])
    if type(request) is dict and set(request)=={'comparison','value'}:
        comparison=request['comparison']
        check_keys(comparison,['domain','expected'],where='typed value comparison')
        domain=typed.validate(runner_value.decode(comparison['domain']) if exact_runner else comparison['domain'])
        require(exact_runner or not typed._has_domain(domain,{'real'}),'unsupported exact real comparison transport')
        require(not typed.has_semantic_domain(domain) or _exact_value_kind(domain,exact_runner=exact_runner),
                'unsupported exact semantic comparison transport')
        expected=_decode_vector_value(domain,runner_value.decode(comparison['expected']) if exact_runner else comparison['expected'])
        require(typed.contains(domain,expected),'comparison expectation outside Domain')
        actual=_decode_vector_value(domain,request['value'])
        return {'accepted':typed.contains(domain,actual) and typed.same_in_domain(domain,actual,expected)}
    check_keys(request,['relation','value'],where='result membership request')
    context=_result_relation_context(runner_value.decode(request['relation']) if exact_runner else request['relation'])
    carrier=context[0]
    require(not typed.has_semantic_domain(carrier) or _exact_value_kind(carrier,exact_runner=exact_runner),
            'unsupported exact semantic result value transport')
    value=_decode_vector_value(carrier,request['value'])
    return {'accepted':_result_relation_matches(context,value)}


def _constructive_result_descriptor(write,fields,env,definitions,guard=None):
    expr=write['expr']
    require(fields[write['target']]['role'] in ('output','action'),'constructive relation requires output or action target')
    from catlib import semantic_constructive_relation
    carrier,key,predicate,witness=_constructive_relation(expr,fields,definitions,guard)
    require(semantic_constructive_relation.includes(carrier,key,predicate,fields[write['target']]['domain'],guard,_guarded_source_domain,fields,definitions),
            'constructive result inclusion in output Domain unproved')
    require(key not in env and (guard is None or eval_expr(guard,env,definitions) is True),
            'constructive relation requires active Guard and separate result binder')
    value=eval_expr(witness,env,definitions)
    require(typed.contains(carrier,value) and eval_expr(predicate,{**env,key:value},definitions) is True,'constructive witness invalid for selected context')
    # Preserve the existing renderer descriptor for its already supported
    # closed string/bytes equality fragment. General membership retains the
    # original AST, exact selected coordinates, and lexical definition DAG.
    if carrier in ({'type':'string'},{'type':'bytes'}):
        try:
            _legacy_constructive_relation(expr,fields,definitions,guard)
        except (Blocked,typed.DomainError,ValueError,TypeError,KeyError,IndexError,ArithmeticError):
            pass
        else:
            def bind(node):
                if set(node)=={'ref'} and node['ref']!=key or carrier['type']=='bytes' and node.get('op')=='octets-bytes':
                    v=eval_expr(node,env,definitions)
                    require(typed.contains(carrier,v),'invalid constructive relation context')
                    return {'literal':list(typed.octet_values(v)) if carrier['type']=='bytes' else v}
                if 'args' in node:return {**node,'args':[bind(a) for a in node['args']]}
                return deepcopy(node)
            return {'carrier':carrier,'local':key,'predicate':bind(predicate)}
    context={}
    for name in sorted(used_refs(predicate,definitions)-{key}):
        domain=fields[name]['domain'];member=env[name]
        require(typed.contains(domain,member),'result membership context outside Domain')
        try:
            encoded=decimal_integer.loads(decimal_integer.dumps(_encode_vector_value(domain,member),allow_nan=False))
            decoded=_decode_vector_value(domain,encoded)
            require(typed.same_in_domain(domain,member,decoded),'result membership context changes semantic value')
        except (typed.DomainError,ValueError,TypeError,KeyError,RecursionError) as exc:
            raise Blocked('result membership requires exact context transport') from exc
        context[name]={'domain':deepcopy(domain),'value':encoded}
    relation={'schema':RESULT_MEMBERSHIP,'carrier':deepcopy(carrier),'local':key,
              'predicate':deepcopy(predicate),'context':context,'definitions':_relation_definitions(predicate,definitions)}
    try:
        transported=decimal_integer.loads(decimal_integer.dumps(relation,allow_nan=False))
        require(typed.same(relation,transported),'result membership transport changes AST, Domain or scope')
    except (ValueError,TypeError,RecursionError) as exc:
        raise Blocked('result membership requires exact relation transport') from exc
    require(result_relation_accept(transported,value),'result membership transport does not preserve witness membership')
    return transported


def _constructive_record_values(write,fields,env,definitions,guard,limit=4096):
    """Expand a proved, fully determining cyclic relation for one concrete input."""
    from catlib.semantic_rotation_witness import rotation_pattern, concrete_values
    expr=write['expr']
    require(fields[write['target']]['role'] in ('output','action'),'constructive relation requires output or action target')
    scope={k:{**v,'presence':'required'} if k in env else v for k,v in fields.items()}
    carrier,key,predicate,witness=_legacy_constructive_relation(expr,scope,definitions,guard)
    require(carrier.get('type')=='record' and semantic_subtyping.subset(carrier,fields[write['target']]['domain']) is True,
            'constructive record carrier is outside target Domain')
    require(eval_expr(guard,env,definitions) is True,'constructive record vector Guard is not active')
    chosen=eval_expr(witness,env,definitions)
    require(typed.contains(carrier,chosen) and eval_expr(predicate,{**env,key:chosen},definitions) is True,
            'constructive record witness invalid for selected context')
    pattern=rotation_pattern(predicate,key,witness)
    require(pattern is not None,'constructive record vector relation not proved')
    source=eval_expr(pattern[0],env,definitions)
    values=concrete_values(carrier,pattern,source,limit)
    require(bool(values),'constructive record vector transport unsupported or exceeds capacity; no witness substitution')
    return values


def result_values(expr,env,definitions,limit=4096):
    """All satisfying candidates, not a selected witness or target-clipped set."""
    require(len(expr['args'])==3,'constructive result relation requires predicate membership, not finite expansion')
    carrier,name,predicate=expr['args']
    key='local.'+name['literal']
    require(key not in env,'result_where local name collides with environment')
    candidates=typed.finite_values(typed.parse(carrier['literal']),limit)
    require(candidates is not None,'result_where needs finite carrier within proof capacity')
    result=[]
    for value in candidates:
        valid=eval_expr(predicate,{**env,key:value},definitions)
        require(type(valid) is bool,'result_where predicate not boolean')
        if valid:result.append(value)
    require(bool(result),'result_where has no allowed result')
    return result


def effect_assignments(outcome,env,definitions,selected_targets=None):
    """Expand finite relational writes while retaining simultaneous pre-state semantics."""
    writes=[w for w in outcome['write'] if selected_targets is None or w['target'] in selected_targets]
    relations=[w for w in writes if w['expr'].get('op')=='result-where']
    require(len(relations)<=1,'only one result relation per Outcome is supported')
    common={w['target']:eval_expr(w['expr'],env,definitions) for w in writes if w not in relations}
    if not relations:return [common]
    write=relations[0]
    return [{**common,write['target']:v} for v in result_values(write['expr'],env,definitions)]


def _finite_result_relation_check(rule,write,fields,definitions,limit):
    try:
        require(fields[write['target']]['role'] in ('output','action'),'result_where requires output or action target')
        if len(write['expr'].get('args',[]))==4:
            from catlib import semantic_constructive_relation
            carrier,key,predicate,_=_constructive_relation(write['expr'],fields,definitions,rule['when'])
            require(semantic_constructive_relation.includes(carrier,key,predicate,fields[write['target']]['domain'],rule['when'],_guarded_source_domain,fields,definitions),'constructive result inclusion in output Domain unproved')
            return {'result':'proved','proof_method':'constructive-'+carrier['type']+'-result-relation/v1'}
        carrier,_,_=_result_relation_scope(write['expr'],fields,definitions,guard=rule['when'])
        candidates=typed.finite_values(carrier,limit)
        require(bool(candidates),'result_where carrier not finite within proof capacity')
        refs=sorted(used_refs(rule['when'],definitions)|used_refs(write['expr'],definitions))
        dimensions=[]
        for ref in refs:
            field=fields[ref]
            require(field['role'] in ('input','state','observation') and field.get('presence','required')=='required',
                    'result_where requires readable required input context')
            vals=typed.finite_values(field['domain'],limit)
            require(bool(vals),'result_where input context not finite within proof capacity')
            dimensions.append(vals)
        require(__import__('math').prod(map(len,dimensions))*len(candidates)<=limit,'result_where proof capacity exceeded')
        active=0
        for concrete in itertools.product(*dimensions):
            env=dict(zip(refs,concrete));guard=eval_expr(rule['when'],env,definitions)
            require(type(guard) is bool,'result_where Guard is not boolean')
            if not guard:continue
            active+=1
            allowed=result_values(write['expr'],env,definitions,limit)
            require(all(typed.contains(fields[write['target']]['domain'],value) for value in allowed),
                    'result_where permits value outside target Domain')
        require(active>0,'result_where has no active finite input context')
        return {'result':'proved','proof_method':'finite-result-relation/v1'}
    except (Blocked,typed.DomainError,ValueError,TypeError,KeyError,IndexError,ArithmeticError) as exc:
        return {'result':'unproven','reason':str(exc)}


def inspect_expr(expr, fields, definitions, params=(), stack=()):
    """Conservative AST type checker; unsupported conversions fail, never coerce."""
    require(isinstance(expr,dict),'expression must be AST object')
    if 'literal' in expr:
        check_keys(expr,['literal'],where='literal expression')
        require(type(expr['literal']) in (str,int,float,bool,list,dict,type(None)), 'unsupported literal type')
        _require_finite_literal(expr['literal'])
        return literal_type(expr['literal'])
    if 'ref' in expr:
        check_keys(expr,['ref'],where='reference expression')
        ref=expr['ref']; require(isinstance(ref,str),'reference string required')
        if ref.startswith('param.'):
            key=ref[6:]
            require(key in params, 'unbound function parameter '+ref)
            return params[key] if isinstance(params,dict) else 'parameter'
        require(ref in fields and fields[ref]['role'] in ('input','state','observation','output'), 'unknown or non-readable ref '+ref)
        domain=fields[ref]['domain'];resolved=domain
        while resolved.get('type')=='reference' and resolved.get('resolved'):resolved=resolved['of']
        return 'rational' if resolved.get('type')=='rational' else domain['type']
    check_keys(expr,['op','args'],['name'],where='operator expression')
    op=expr['op']; require(op in OPS,'unsupported operator '+str(op))
    args=expr['args']; require(isinstance(args,list),'operator args must be array')
    if op=='equal-for-all':
        from catlib import semantic_universal
        try:local,_,_=semantic_universal.plan(expr,fields,definitions)
        except (ValueError,KeyError,TypeError,IndexError) as exc:raise Blocked(str(exc)) from exc
        for body in args[3:]:inspect_expr(body,{**fields,**local},definitions,params,stack)
        return 'boolean'
    if op=='if-value':
        from catlib import semantic_conditional
        domain=semantic_conditional.shape(expr)
        require(domain is not None,'invalid if_value Domain or arity')
        require(inspect_expr(args[1],fields,definitions,params,stack)=='boolean','if_value requires boolean condition')
        for branch in args[2:]:inspect_expr(branch,fields,definitions,params,stack)
        return domain['type']
    if op=='fold-sequence':
        shape=collection_relation.fold_shape(expr,fields)
        require(shape is not None,'invalid fold_sequence Domain or binders')
        seq,acc,locals_=shape
        require(inspect_expr(args[0],fields,definitions,params,stack)=='sequence','fold_sequence requires a sequence')
        inspect_expr(args[2],fields,definitions,params,stack)
        inspect_expr(args[-1],{**fields,**locals_},definitions,params,stack)
        return acc['type']
    if op in ('sum-indices','all-indices','any-indices','min-indices','max-indices'):
        kind,body,scoped,_=_index_scope(expr,fields)
        require(inspect_expr(body,scoped,definitions,params,stack)==kind,'index binder body must have the declared exact numeric or boolean type')
        return kind
    if op=='filter-map-indices':
        _filter_map_scope(expr,fields)
        return 'sequence'
    if op in semantic_standard.OPS:
        spec=semantic_standard.signature(op,args)
        require(spec is not None,'invalid standard operation signature or literal profile')
        for arg in args:inspect_expr(arg,fields,definitions,params,stack)
        return spec[1]['type']
    if op=='ecma-regex-test':
        require(typed.direct_ecma_regex(expr,fields,lambda term:_record_get_domain(term,fields)),'ecma_regex_test requires a required direct string and admitted literal ECMAScript pattern/flags')
        return 'boolean'
    if op=='ascii-lower':
        require(typed.direct_ascii_lower(expr,fields,lambda term:_record_get_domain(term,fields)),'ascii_lower requires a required direct string')
        return 'string'
    if op in ('utf16-prefix','utf16-trim'):
        require(len(args)==(2 if op=='utf16-prefix' else 3),'invalid UTF-16 value transform arity')
        require(inspect_expr(args[0],fields,definitions,params,stack)=='string','UTF-16 value transform requires string')
        if op=='utf16-prefix':
            require(inspect_expr(args[1],fields,definitions,params,stack)=='integer','utf16_prefix requires integer count')
        else:
            require(all(set(a)=={'literal'} and typed.utf16_alphabet(a['literal']) for a in args[1:]),'utf16_trim requires explicit literal unit lists')
        return 'string'
    if op=='utf16-all-in':
        require(typed.direct_utf16_all_in(expr,fields,lambda term:_record_get_domain(term,fields)),'utf16_all_in requires a required direct string and literal UTF-16 unit list')
        return 'boolean'
    if op in json_time.JSON_SHAPE_OPERATORS:
        require(typed.direct_json_shape(expr,fields,lambda term:_record_get_domain(term,fields) if term.get('op')=='record-get' else _sequence_at_element_domain(term,fields)),'JSON shape predicate requires a declared JSON carrier or compatible record and literal key/kind')
        return 'boolean'
    if op=='member':return _member_domain(expr,fields)['type']
    if op=='record-get':
        domain=_record_get_domain(expr,fields)
        require(domain is not None,'record_get requires a resolved record and a declared required member')
        return domain['type']
    if op in ('radix-match','radix-decode','radix-encode'):
        d=_radix_domain(expr,fields)
        require(d is not None,'invalid explicit radix grammar or operand type')
        return d['type']
    if op in ('bytes-equal','bytes-octets','octets-bytes','sequence-slice','sequence-concat','partition-offsets','sequence-flatten'):
        domain=_bytes_expression_domain(expr,fields)
        require(domain is not None,'explicit bytes operator requires declared typed operands')
        return domain['type']
    if op=='sequence-at':
        domain=_sequence_at_element_domain(expr,fields)
        require(domain is not None,'sequence-at requires a declared sequence and an integer index')
        while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
        return domain['type']
    if op in collection_relation.PURE_OPERATORS:
        result=collection_relation.operator_domain(expr,fields,_order_projection_proved)
        require(result is not None,'unsupported or ill-typed collection relation')
        return result['type']
    if op=='record-value':
        require(len(args)%2==0 and all(set(x)=={'literal'} and type(x['literal']) is str for x in args[::2]),'record-value keys must be string literals')
        require(len({x['literal'] for x in args[::2]})==len(args)//2,'duplicate record-value key')
        for a in args[1::2]:inspect_expr(a,fields,definitions,params,stack)
        return 'record'
    if op in ('is-missing','is-undefined','is-present'):
        require(len(args)==1 and isinstance(args[0],dict),
                op+' requires one declared PI field or direct record member')
        if args[0].get('op')=='record-get':
            require(_direct_presence_member(args[0],fields) is not None,
                    op+' requires a declared member of a required PI input record')
            return 'boolean'
        require(set(args[0])=={'ref'},op+' requires a direct PI field reference')
        ref=args[0]['ref']
        require(ref in fields and fields[ref]['role']=='input',
                op+' is only defined for declared PI input fields')
        return 'boolean'
    if op=='call':
        check_keys(expr,['op','name','args'],where='domain-rule invocation')
        name=expr['name']; require(name in definitions,'unknown DomainRule '+str(name))
        require(not typed_domain_rule.is_typed(definitions[name]),
                'typed DomainRule initially requires direct Effect invocation')
        require(not any(ref in fields and typed.has_semantic_domain(fields[ref]['domain'])
                        for ref in used_refs(expr,definitions)),
                'typed JSON/instant expression requires explicit domain binding')
        require(name not in stack,'recursive DomainRule invocation '+str(name))
        defi=definitions[name];require(len(args)==len(defi['params']), 'DomainRule arity mismatch '+name)
        types=[inspect_expr(a,fields,definitions,params,stack) for a in args]
        return inspect_expr(defi['body'],fields,definitions,dict(zip(defi['params'],types)),stack+(name,))
    check_keys(expr,['op','args'],where='operator expression')
    arity={'rational':2,'not':1,'floor':1,'abs':1,'length':1,'utf16-length':1,'to-int':1,'set-add':2,'set-remove':2,'sequence-append':2,'sequence-swap':3,'sequence-replace-member':4}
    if op in arity:require(len(args)==arity[op],f'{op} needs {arity[op]} args')
    elif op in ('and','or','concat','add','mul'):require(len(args)>=2,op+' needs >=2 args')
    else:require(len(args)==2,op+' needs exactly 2 args')
    if op in ('and','or'):
        from catlib import logical_guard
        scope=fields;types=[]
        for arg in args:
            types.append(inspect_expr(arg,scope,definitions,params,stack))
            scope=logical_guard.present_scope(scope,arg,op=='and')
    else:types=[inspect_expr(a,fields,definitions,params,stack) for a in args]
    def types_are(permitted):
        require(all(t in permitted or t=='parameter' for t in types),
                f'{op}: invalid operand types {types}; expected {sorted(permitted)}')
    if op in ('eq','ne'):
        if 'rational' in types:types_are({'integer','rational'})
        if any(_member_parents(a) for a in args):
            def comparable(a,t):
                d=(_member_domain(a,fields) if a.get('op')=='member' else _record_get_domain(a,fields) if a.get('op')=='record-get' else fields.get(a.get('ref'),{}).get('domain',{}))
                if d and d.get('type')=='enum':
                    kinds={literal_type(x) for x in d['values']}
                    require(len(kinds)==1,'heterogeneous enum member comparison unsupported')
                    return next(iter(kinds))
                return t
            nullable_test=set(types)=={'nullable','null'} and any(a=={'literal':None} for a in args)
            require(nullable_test or comparable(args[0],types[0])==comparable(args[1],types[1]) or set(types)=={'integer','rational'},'member comparison type mismatch')
        # The compared values, not every ancestor of their provenance,
        # determine whether legacy scalar equality is well-defined. Child
        # inspection has already checked operand types; totality and scope
        # remain separate proof obligations. A nullness test on a required
        # nullable value never compares the non-null carrier's contents.
        from catlib import logical_guard
        scalar_results={'integer','real','rational','boolean','string','enum','null'}
        require(logical_guard.direct_nullable_comparison(expr,fields) or
                (set(types)=={'nullable','null'} and any(a=={'literal':None} for a in args)) or
                not any(ref in fields and typed.has_semantic_domain(fields[ref]['domain'])
                        for arg, result_type in zip(args,types) if result_type not in scalar_results
                        for ref in _comparison_value_refs(arg,definitions,fields)),
                'typed JSON/instant expression requires explicit domain binding')
        return 'boolean'
    if op in ('lt','le','gt','ge'):
        if typed.direct_instant_order(expr,fields):return 'boolean'
        types_are({'integer','rational'} if 'rational' in types else {'integer','real'})
        parents=set().union(*(_member_parents(a) for a in args))
        if parents:
            result_literal_bound=(all(fields.get(parent,{}).get('_pi_result_type_scope') is True for parent in parents)
                                  and set(types)=={'integer','real'}
                                  and set(args[types.index('integer')])=={'literal'})
            require(types[0]==types[1] or set(types)=={'integer','rational'} or result_literal_bound,'member comparison type mismatch')
        return 'boolean'
    if op in ('and','or','not'):types_are({'boolean'});return 'boolean'
    if op=='rational':
        types_are({'integer'})
        require(args[1]!={'literal':0},'rational denominator must be nonzero')
        return 'rational'
    if op in ('add','sub','mul'):
        if 'rational' in types:
            types_are({'integer','rational'});return 'rational'
        types_are({'integer','real'});return 'real' if 'real' in types else 'integer'
    if op=='mod':
        types_are({'integer'})
        require('literal' not in args[1] or (type(args[1]['literal']) is int and args[1]['literal']>0),'mod requires positive modulus')
        return 'integer'
    if op=='div':
        if 'rational' in types:
            types_are({'integer','rational'});return 'rational'
        types_are({'integer','real'})
        # Type inspection is not a totality proof. Dynamic numeric
        # divisors must separately pass Guard/Effect totality and containment.
        require('literal' not in args[1] or (type(args[1]['literal']) in (int,float) and args[1]['literal']!=0),
                'div denominator literal must be nonzero')
        return 'real'
    if op=='floor':types_are({'integer','real','rational'});return 'integer'
    if op=='abs':types_are({'integer','real','rational'});return types[0]
    if op=='length':types_are({'string','set','sequence','bytes'});return 'integer'
    if op=='utf16-length':types_are({'string'});return 'integer'
    if op=='concat':types_are({'string'});return 'string'
    if op in ('set-add','set-remove'):
        require(types[0] in ('set','parameter') and types[1] in ('string','integer','record','parameter'),
                f'{op}: expected set and element, got {types}')
        return 'set'
    if op=='sequence-append':
        require(types[0]=='sequence','sequence-append requires a sequence')
        return 'sequence'
    if op=='sequence-swap':
        require(types==['sequence','integer','integer'],'sequence-swap requires a sequence and two integer indices')
        return 'sequence'
    if op=='sequence-replace-member':
        require(types[:3]==['sequence','integer','string'] and set(args[2])=={'literal'},'sequence-replace-member requires a sequence, integer index and literal member key')
        return 'sequence'
    if op=='to-int':
        types_are({'string'})
        v=args[0]
        require(('ref' in v and v['ref'] in fields and fields[v['ref']]['domain'].get('format')=='safe-signed-integer')
                or ('literal' in v and isinstance(v['literal'],str) and safe_integer_text(v['literal'])),
                'to-int requires declared safe-signed-integer PI domain or safe integer literal')
        return 'integer'
    raise Blocked('operator missing return type '+op)

def _linear_order_atom(expr):
    """Recognize only direct order comparison of two distinct numeric refs
    added/subtracted against an integer literal. Never reinterpret equality.
    """
    if expr.get('op') not in ('lt','le','gt','ge') or len(expr.get('args',[]))!=2:return None
    for index in (0,1):
        term,limit=expr['args'][index],expr['args'][1-index]
        if (term.get('op') not in ('add','sub') or len(term.get('args',[]))!=2
                or set(limit)!={'literal'} or type(limit['literal']) is not int):continue
        a,b=term['args']
        if set(a)==set(b)=={'ref'} and a['ref']!=b['ref']:
            return term,limit['literal'],index
    return None


def _linear_order_values(fields,names,predicates,presence,definitions):
    """Order-cell witnesses for one scalar sum/difference over two intervals.

    Every observed atom of the pair must depend on the same exact term.
    Its image is an interval (integer lattice or real interval); we only
    certify when a legal, exactly representable preimage of every cell exists.
    """
    from fractions import Fraction
    terms=[]
    def collect(node):
        if node.get('op') in ('and','or','not'):
            for arg in node['args']:collect(arg)
        else:
            atom=_linear_order_atom(node)
            if atom:terms.append(atom)
    for pred in predicates:collect(pred)
    if not terms:return {}
    term=terms[0][0];a,b=(x['ref'] for x in term['args']);group={a,b}
    if not group<=set(names):return {}
    def legal(node):
        if node.get('op')=='call':return False
        if not group.intersection(used_refs(node,definitions)):return True
        if node.get('op') in ('and','or','not'):return all(legal(x) for x in node['args'])
        atom=_linear_order_atom(node)
        return atom is not None and atom[0]==term
    if not all(legal(p) for p in predicates):return {}
    domains=[fields[n]['domain'] for n in (a,b)]
    kind=domains[0].get('type')
    if kind not in ('integer','real') or domains[1].get('type')!=kind:return {}
    if any(n in presence and presence[n]!='required' for n in group):return {}
    bounds=[(d.get('min'),d.get('max')) for d in domains]
    if any(v is not None and type(v) is not int for pair in bounds for v in pair):return {}
    (al,ah),(bl,bh)=bounds
    negative=term['op']=='sub'
    if negative:bl,bh=(-bh if bh is not None else None),(-bl if bl is not None else None)
    lower=al+bl if al is not None and bl is not None else None
    upper=ah+bh if ah is not None and bh is not None else None
    cuts=sorted({x for x in [*(t[1] for t in terms if t[0]==term),lower,upper]
                 if x is not None and (lower is None or x>=lower) and (upper is None or x<=upper)})
    targets=[]
    if not cuts:targets=[0]
    else:
        if lower is None:targets.append(cuts[0]-1)
        for i,cut in enumerate(cuts):
            targets.append(cut)
            if i+1<len(cuts):
                right=cuts[i+1]
                if cut+1<right:targets.append(cut+1)
                elif kind=='real':targets.append(Fraction(cut+right,2))
        if upper is None:targets.append(cuts[-1]+1)
    values={a:set(),b:set()}
    for z in targets:
        lows=[x for x in (al,z-bh if bh is not None else None) if x is not None]
        highs=[x for x in (ah,z-bl if bl is not None else None) if x is not None]
        lo=max(lows) if lows else None;hi=min(highs) if highs else None
        if lo is not None and hi is not None and lo>hi:return {}
        x=lo if lo is not None else min(0,hi) if hi is not None else 0
        y=z-x
        if negative:y=-y
        for name,value,domain in zip((a,b),(x,y),domains):
            f=Fraction(value)
            try:concrete=int(f) if f.denominator==1 else float(f)
            except OverflowError:return {}
            if Fraction(concrete)!=f or not typed.contains(domain,concrete):return {}
            values[name].add(concrete)
    return {n:sorted(v) for n,v in values.items()} if all(values.values()) else {}


def _copy_semantic_value(value):
    # Python deepcopy otherwise creates a new object() for a nested
    # Presence sentinel, losing its identity in record/sequence values.
    return typed.copy_value(value)


def eval_expr(expr, env, definitions, params=None):
    if 'literal' in expr:
        _require_finite_literal(expr['literal'])
        return _copy_semantic_value(expr['literal'])
    if 'ref' in expr:
        v=expr['ref']
        if v.startswith('param.'):return _copy_semantic_value((params or {})[v[6:]])
        require(v in env and env[v] is not typed.MISSING and env[v] is not typed.UNDEFINED,
                'ordinary expression reads missing/undefined field '+v)
        return _copy_semantic_value(env[v])
    op=expr['op']
    if op=='equal-for-all':
        from catlib import semantic_universal
        try:
            return semantic_universal.evaluate(expr,env,definitions,
                    lambda body,scoped:eval_expr(body,scoped,definitions,params))
        except (ValueError,KeyError,TypeError,IndexError) as exc:raise Blocked(str(exc)) from exc
    if op=='if-value':
        from catlib import semantic_conditional
        domain=semantic_conditional.shape(expr)
        require(domain is not None,'invalid if_value Domain or arity')
        _,condition,yes,no=expr['args']
        selected=eval_expr(condition,env,definitions,params)
        require(type(selected) is bool,'if_value requires boolean condition')
        result=eval_expr(yes if selected else no,env,definitions,params)
        require(typed.contains(domain,result),'if_value selected value outside Domain')
        return result
    if op=='fold-sequence':
        shape=collection_relation.fold_shape(expr,env)
        require(shape is not None,'invalid fold_sequence Domain or binders')
        seq,acc,locals_=shape;source,_,seed,_,_,_,body=expr['args']
        items=eval_expr(source,env,definitions,params)
        value=eval_expr(seed,env,definitions,params)
        require(typed.contains(seq,items) and typed.contains(acc,value),'fold_sequence input outside Domain')
        a,b=locals_
        for item in items:
            value=eval_expr(body,{**env,a:value,b:item},definitions,params)
            require(typed.contains(acc,value),'fold_sequence step outside accumulator Domain')
        return value
    split=collection_relation.projection_split(expr)
    if split is not None:
        args=expr['args'];name,carrier,body=args[split:]
        require(set(name)=={'literal'} and type(name['literal']) is str and name['literal'].isidentifier()
                and set(carrier)=={'literal'} and type(carrier['literal']) is str,'invalid order projection binder')
        key='local.'+name['literal'];require(key not in env,'order projection local name collides with environment')
        values=[eval_expr(a,env,definitions,params) for a in args[:split]]
        return collection_relation.evaluate_projected(op,values,carrier['literal'],
                    lambda row:eval_expr(body,{**env,key:row},definitions,params))
    if op in ('all-indices','any-indices'):
        source,name,body=expr['args']
        sequence=eval_expr(source,env,definitions,params)
        require(type(sequence) is list,'quantifier requires a sequence')
        key='local.'+name['literal']
        require(key not in env,'quantifier local name collides with environment')
        universal=op=='all-indices'
        for index in range(len(sequence)):
            term=eval_expr(body,{**env,key:index},definitions,params)
            require(type(term) is bool,'quantifier body must be boolean')
            if term is not universal:return not universal
        return universal
    if op=='filter-map-indices':
        source,name,predicate,body=expr['args']
        sequence=eval_expr(source,env,definitions,params)
        require(type(sequence) is list,'filter_map_indices requires a sequence')
        key='local.'+name['literal']
        require(key not in env,'filter_map_indices local name collides with environment')
        result=[]
        for index in range(len(sequence)):
            scoped={**env,key:index}
            selected=eval_expr(predicate,scoped,definitions,params)
            require(type(selected) is bool,'filter_map_indices predicate must be boolean')
            if selected:result.append(eval_expr(body,scoped,definitions,params))
        return result
    if op in ('min-indices','max-indices'):
        source,name,body=expr['args']
        sequence=eval_expr(source,env,definitions,params)
        require(type(sequence) is list and bool(sequence),'extremum requires nonempty sequence')
        key='local.'+name['literal']
        require(key not in env,'extremum local name collides with environment')
        extreme=None
        for index in range(len(sequence)):
            term=eval_expr(body,{**env,key:index},definitions,params)
            require(type(term) in (int,Fraction) and (extreme is None or type(term) is type(extreme)),'extremum body has wrong exact numeric type')
            if extreme is None or (term<extreme if op=='min-indices' else term>extreme):extreme=term
        return extreme
    if op=='sum-indices':
        args=expr['args'];source,name,zero=args[:3];body=args[-1]
        predicate=args[3] if len(args)==5 else {'literal':True}
        sequence=eval_expr(source,env,definitions,params)
        require(type(sequence) is list,'sum_indices requires a sequence')
        total=eval_expr(zero,env,definitions,params)
        require(type(total) in (int,Fraction) and total==0,'invalid sum_indices identity')
        key='local.'+name['literal']
        require(key not in env,'sum_indices local name collides with environment')
        for index in range(len(sequence)):
            scoped={**env,key:index}
            selected=eval_expr(predicate,scoped,definitions,params)
            require(type(selected) is bool,'sum_indices predicate must be boolean')
            if not selected:continue
            term=eval_expr(body,scoped,definitions,params)
            require(type(term) is type(total),'sum_indices body has wrong exact numeric type')
            total+=term
        return total
    if op in ('is-missing','is-undefined','is-present'):
        require(len(expr['args'])==1,'invalid Presence predicate shape')
        arg=expr['args'][0]
        if arg.get('op')=='record-get':
            operands=arg.get('args',[])
            require(len(operands)==2 and set(operands[0])=={'ref'} and set(operands[1])=={'literal'}
                    and type(operands[1]['literal']) is str,'invalid record member Presence predicate')
            record=eval_expr(operands[0],env,definitions,params)
            require(type(record) is dict,'record member Presence requires a record')
            value=record.get(operands[1]['literal'],typed.MISSING)
        else:
            require(set(arg)=={'ref'},'invalid Presence predicate shape')
            ref=arg['ref']
            value=(params or {}).get(ref[6:],typed.MISSING) if ref.startswith('param.') else env.get(ref,typed.MISSING)
        if op=='is-missing':return value is typed.MISSING
        if op=='is-undefined':return value is typed.UNDEFINED
        return value is not typed.MISSING and value is not typed.UNDEFINED
    if op in ('and','or'):
        for part in expr['args']:
            value=eval_expr(part,env,definitions,params)
            require(type(value) is bool,op+' requires boolean')
            if op=='and' and not value:return False
            if op=='or' and value:return True
        return op=='and'
    # This exact order fragment compares mathematical numeric values, not a
    # rounded intermediate binary64 sum. Integer/float inputs retain their
    # represented values; general arithmetic and Effect values are unchanged.
    atom=_linear_order_atom(expr)
    if atom is not None:
        import math
        term,limit,index=atom
        operands=[eval_expr(x,env,definitions,params) for x in term['args']]
        require(all(type(x) is int or type(x) is Fraction or type(x) is float and math.isfinite(x) for x in operands)
                and not (any(type(x) is Fraction for x in operands) and any(type(x) is float for x in operands)),
                'linear order requires compatible finite numeric operands')
        a,b=map(Fraction,operands)
        value=a+b if term['op']=='add' else a-b
        left,right=(value,limit) if index==0 else (limit,value)
        return {'lt':lambda:left<right,'le':lambda:left<=right,
                'gt':lambda:left>right,'ge':lambda:left>=right}[op]()
    xs=[eval_expr(x,env,definitions,params) for x in expr['args']]
    if op in semantic_standard.OPS:
        require(semantic_standard.signature(op,expr['args']) is not None,'standard operation profile must be literal')
        try:return semantic_standard.evaluate(op,xs)
        except ValueError as exc:raise Blocked(str(exc)) from exc
    if op in ('ecma-regex-test','ascii-lower'):
        from catlib import semantic_lexical as lexical
        if op=='ascii-lower':
            require(len(xs)==1 and type(xs[0]) is str,'ascii_lower requires one string')
            return lexical.ascii_lower(xs[0])
        grammar=lexical.expression_profile(expr['args'])
        require(grammar is not None and type(xs[0]) is str,'inadmissible ECMAScript lexical predicate')
        return lexical.matches(grammar,xs[0])
    if op in ('utf16-prefix','utf16-trim'):
        from catlib import semantic_lexical as lexical
        try:return lexical.utf16_value(op,xs)
        except ValueError as exc:raise Blocked(str(exc)) from exc
    if op=='utf16-all-in':
        require(len(xs)==2 and type(xs[0]) is str and typed.utf16_alphabet(xs[1]),'utf16_all_in requires a string and UTF-16 unit list')
        alphabet=set(xs[1]);raw=xs[0].encode('utf-16-le',errors='surrogatepass')
        return all(raw[i]+256*raw[i+1] in alphabet for i in range(0,len(raw),2))
    if op in json_time.JSON_SHAPE_OPERATORS:
        try:return json_time.json_shape_predicate(op,xs)
        except json_time.BindingError as exc:raise Blocked(str(exc)) from exc
    if op in ('radix-match','radix-decode','radix-encode'):
        from catlib import semantic_radix as radix
        p=radix.profile(op,expr['args'])
        require(p is not None,'invalid explicit radix grammar')
        if op=='radix-match':return radix.matches(p,xs[0])
        if op=='radix-decode':
            require(radix.matches(p,xs[0]),'radix code does not match declared grammar')
            return radix.decode(p,xs[0])
        require(type(xs[0]) is int and 0<=xs[0]<=radix.maximum(p),'radix integer outside declared width')
        return radix.encode(p,xs[0])
    if op=='sequence-slice':
        require(len(xs)==3 and type(xs[0]) is list and type(xs[1]) is int and type(xs[2]) is int
                and 0<=xs[1]<=xs[2]<=len(xs[0]),'sequence_slice requires 0 <= start <= end <= length')
        return xs[0][xs[1]:xs[2]]
    if op=='partition-offsets':
        require(len(xs)==1 and type(xs[0]) is list and all(type(n) is int for n in xs[0]),
                'partition_offsets requires an integer sequence')
        sizes=xs[0]
        offsets=[0]
        while offsets[-1]<len(sizes):
            start=offsets[-1]
            size=sizes[start]
            if size<=0 or size>len(sizes)-start:
                return []
            offsets.append(start+size)
        return offsets
    if op=='sequence-flatten':
        require(len(xs)==1 and type(xs[0]) is list and all(type(x) is list for x in xs[0]),'sequence_flatten requires a sequence of sequences')
        return [item for part in xs[0] for item in part]
    if op=='sequence-concat':
        require(len(xs)>=2 and all(type(x) is list for x in xs),'sequence_concat requires sequences')
        return [item for part in xs for item in part]
    if op=='bytes-equal':
        require(len(xs)==2,'bytes_equal arity')
        return typed.same_in_domain({'type':'bytes'},xs[0],xs[1])
    if op=='bytes-octets':
        require(len(xs)==1,'bytes_octets arity')
        return list(typed.octet_values(xs[0]))
    if op=='octets-bytes':
        require(len(xs)==1 and type(xs[0]) is list,'octets_bytes requires a sequence')
        return list(typed.octet_values(xs[0]))
    if op in collection_relation.PURE_OPERATORS:return collection_relation.evaluate(op,xs)
    if op in ('member','record-get'):
        require(len(xs)==2 and isinstance(xs[0],dict) and isinstance(xs[1],str) and xs[1] in xs[0]
                and xs[0][xs[1]] is not typed.MISSING and xs[0][xs[1]] is not typed.UNDEFINED,
                'required record member absent')
        return _copy_semantic_value(xs[0][xs[1]])
    if op=='record-value':return {key:_copy_semantic_value(value) for key,value in zip(xs[::2],xs[1::2])}
    if op=='call':
        f=definitions[expr['name']]
        if typed_domain_rule.is_typed(f):
            try:return typed_domain_rule.evaluate(expr['name'],xs,definitions,eval_expr)
            except (ValueError,typed.DomainError) as exc:raise Blocked(str(exc)) from exc
        return eval_expr(f['body'],env,definitions,dict(zip(f['params'],xs)))
    try:
        if op in ('lt','le','gt','ge') and any(type(x) is json_time.InstantValue for x in xs):
            order=typed.compare_in_domain({'type':'instant'},*xs)
            return {'lt':order<0,'le':order<=0,'gt':order>0,'ge':order>=0}[op]
        if op=='rational':
            require(len(xs)==2 and all(type(x) is int for x in xs) and xs[1]!=0,'rational requires two integers and nonzero denominator')
            return Fraction(xs[0],xs[1])
        if op in ('eq','ne','lt','le','gt','ge','add','sub','mul','div','floor','abs') and any(type(x) is Fraction for x in xs):
            require(all(type(x) in (int,Fraction) for x in xs),'rational cannot implicitly mix with real or nonnumeric operands')
            if op=='eq':return xs[0]==xs[1]
            if op=='ne':return xs[0]!=xs[1]
            if op=='add':return sum(xs,Fraction(0))
            if op=='sub':return Fraction(xs[0])-Fraction(xs[1])
            if op=='mul':
                result=Fraction(1)
                for x in xs:result*=x
                return result
            if op=='div':return Fraction(xs[0])/Fraction(xs[1])
            # floor, abs and ordered comparisons use exact Fraction operators below.
        if op in ('eq','ne'):
            for added,original in (expr['args'],expr['args'][::-1]):
                if (added.get('op')=='set-add' and len(added.get('args',[]))==2
                        and set(original)=={'ref'} and added['args'][0]==original
                        and set(added['args'][1])=={'ref'} and all(type(x) is list for x in xs)
                        and any(all(type(v) is kind for x in xs for v in x) for kind in (str,int))):
                    equal=set(xs[0])==set(xs[1])
                    return equal if op=='eq' else not equal
        if op=='eq':return same_value(xs[0],xs[1])
        if op=='ne':return not same_value(xs[0],xs[1])
        if op=='lt':return xs[0]<xs[1]
        if op=='le':return xs[0]<=xs[1]
        if op=='gt':return xs[0]>xs[1]
        if op=='ge':return xs[0]>=xs[1]
        if op=='and':return all(type(x) is bool and x for x in xs)
        if op=='or':return any(type(x) is bool and x for x in xs)
        if op=='not':require(type(xs[0]) is bool,'not requires boolean');return not xs[0]
        if op=='add':require(all(type(x) in (int,float) for x in xs),'add requires number');return sum(xs)
        if op=='sub':require(all(type(x) in (int,float) for x in xs),'sub requires number');return xs[0]-xs[1]
        if op=='mul':
            require(all(type(x) in (int,float) for x in xs),'mul requires number')
            a=1
            for x in xs:a*=x
            return a
        if op=='div':require(all(type(x) in (int,float) for x in xs) and xs[1]!=0,'div requires numbers and nonzero divisor');return xs[0]/xs[1]
        if op=='mod':
            require(len(xs)==2 and all(type(x) is int for x in xs) and xs[1]>0,'mod requires integers and positive modulus')
            return xs[0]%xs[1]
        if op=='floor':import math;return math.floor(xs[0])
        if op=='abs':return abs(xs[0])
        if op=='length':return len(xs[0])
        if op=='utf16-length':
            require(len(xs)==1 and type(xs[0]) is str,'utf16-length requires one string')
            return sum(2 if ord(ch)>0xffff else 1 for ch in xs[0])
        if op=='to-int':
            require(safe_integer_text(xs[0]),'to-int requires safe canonical signed-integer string')
            return int(xs[0])
        if op=='concat':return ''.join(xs)
        if op=='sequence-at':
            require(len(xs)==2 and isinstance(xs[0],list) and type(xs[1]) is int and 0<=xs[1]<len(xs[0]),'sequence-at requires an in-range integer index')
            return _copy_semantic_value(xs[0][xs[1]])
        if op=='sequence-append':
            require(isinstance(xs[0],list),'sequence-append expects list')
            return _copy_semantic_value(xs[0]+[xs[1]])
        if op=='sequence-swap':
            require(isinstance(xs[0],list) and all(type(x) is int for x in xs[1:]),'sequence-swap expects list and integer indices')
            result=_copy_semantic_value(xs[0]);i,j=xs[1:]
            if 0<=i<len(result) and 0<=j<len(result):result[i],result[j]=result[j],result[i]
            return result
        if op=='sequence-replace-member':
            require(isinstance(xs[0],list) and type(xs[1]) is int and type(xs[2]) is str,'sequence-replace-member expects list, integer and member key')
            result=_copy_semantic_value(xs[0]);i,key,value=xs[1:]
            if 0<=i<len(result):
                require(type(result[i]) is dict and key in result[i],'sequence-replace-member requires existing record member')
                result[i][key]=_copy_semantic_value(value)
            return result
        if op=='set-add':
            require(isinstance(xs[0],list),'set-add expects list')
            return typed.set_add(xs[0],xs[1])
        if op=='set-remove':
            require(isinstance(xs[0],list),'set-remove expects list')
            return typed.set_remove(xs[0],xs[1])
    except (TypeError,ValueError,ZeroDivisionError,OverflowError) as ex:
        raise Blocked(f'undefined expression {op}: {ex}') from ex
    raise Blocked('unsupported operator '+op)

def used_refs(expr, definitions, result=None, stack=()):
    result=result if result is not None else set()
    if 'ref' in expr:
        if not expr['ref'].startswith('param.'):result.add(expr['ref'])
    elif 'op' in expr:
        if expr['op']=='equal-for-all' and len(expr['args'])==5:
            _,name,_,a,b=expr['args']
            inner=used_refs(a,definitions,set(),stack)|used_refs(b,definitions,set(),stack)
            if set(name)=={'literal'} and type(name['literal']) is str:inner.discard('local.'+name['literal'])
            result.update(inner);return result
        if expr['op']=='fold-sequence' and len(expr['args'])==7:
            source,_,seed,_,a,b,body=expr['args']
            used_refs(source,definitions,result,stack);used_refs(seed,definitions,result,stack)
            body_refs=used_refs(body,definitions,set(),stack)
            for name in (a,b):
                if set(name)=={'literal'} and type(name['literal']) is str:body_refs.discard('local.'+name['literal'])
            result.update(body_refs);return result
        split=collection_relation.projection_split(expr)
        if split is not None:
            for arg in expr['args'][:split]:used_refs(arg,definitions,result,stack)
            body_refs=used_refs(expr['args'][-1],definitions,set(),stack)
            name=expr['args'][split]
            if set(name)=={'literal'} and type(name['literal']) is str:body_refs.discard('local.'+name['literal'])
            result.update(body_refs);return result
        if expr['op']=='result-where' and len(expr['args'])==4:
            carrier,name,predicate,witness=expr['args']
            refs=used_refs(predicate,definitions,set(),stack)
            if set(name)=={'literal'} and type(name['literal']) is str:refs.discard('local.'+name['literal'])
            result.update(refs)
            used_refs(witness,definitions,result,stack)
            return result
        if (expr['op']=='sum-indices' and len(expr['args']) in (4,5) or
                expr['op']=='filter-map-indices' and len(expr['args'])==4 or
                expr['op'] in ('all-indices','any-indices','min-indices','max-indices','result-where') and len(expr['args'])==3):
            source,name=expr['args'][:2];body=expr['args'][-1]
            used_refs(source,definitions,result,stack)
            if expr['op']=='sum-indices':used_refs(expr['args'][2],definitions,result,stack)
            body_refs=used_refs(body,definitions,set(),stack)
            if expr['op']=='filter-map-indices':body_refs.update(used_refs(expr['args'][2],definitions,set(),stack))
            if expr['op']=='sum-indices' and len(expr['args'])==5:body_refs.update(used_refs(expr['args'][3],definitions,set(),stack))
            if set(name)=={'literal'} and type(name['literal']) is str:body_refs.discard('local.'+name['literal'])
            result.update(body_refs)
            return result
        for a in expr['args']:used_refs(a,definitions,result,stack)
        if expr['op']=='call':
            n=expr['name'];require(n in definitions,'unknown DomainRule '+str(n))
            require(n not in stack,'recursive definition')
            # Typed definitions are closed over their explicitly bound arguments.
            # Admission checks this before any Source-based proof or evaluation.
            if not typed_domain_rule.is_typed(definitions[n]):
                used_refs(definitions[n]['body'],definitions,result,stack+(n,))
    return result

def _unresolved_domain(d):
    t=d['type']
    if t=='reference':return (not d.get('resolved') or _unresolved_domain(d['of']))
    if t=='record':
        return not d.get('resolved',False) or any(_unresolved_domain(f['domain']) for f in d.get('fields',[]))
    if t in ('set','sequence'):return isinstance(d['element'],dict) and _unresolved_domain(d['element'])
    if t=='nullable':return _unresolved_domain(d['of'])
    if t=='union':return any(_unresolved_domain(x) for x in d['variants'])
    return False

def _guard_reads_value_before_presence(node, field):
    if not isinstance(node,dict):return False
    if node.get('op') in ('is-present','is-missing','is-undefined'):
        return False  # Presence tests inspect state, not a present value.
    if node.get('op')=='call':
        return True  # Unknown function-body evaluation order.
    return node.get('ref')==field or any(
        _guard_reads_value_before_presence(arg,field) for arg in node.get('args',[]))


def _guard_nonnull_term(expr, term):
    """Sufficient truth implication at the exact same evaluated value."""
    op=expr.get('op'); args=expr.get('args',[])
    if op=='and': return any(_guard_nonnull_term(x,term) for x in args)
    if op=='or': return bool(args) and all(_guard_nonnull_term(x,term) for x in args)
    if op=='not' and len(args)==1 and args[0].get('op')=='eq':
        args=args[0].get('args',[]); op='ne'
    return op=='ne' and (args==[term,{'literal':None}] or args==[{'literal':None},term])


def _guard_guarantees_nonnull(expr, field):
    return _guard_nonnull_term(expr, {'ref':field})


def _guarded_source_domain(domain, guard, field):
    if domain.get('type')=='nullable' and _guard_guarantees_nonnull(guard,field):
        return domain['of']
    if domain.get('type')!='integer':return domain
    # Guard truth implies every conjunct. Restrict only direct integer
    # comparisons; a disjunction or unrelated expression proves no bound.
    result=dict(domain)
    pending=[guard]
    while pending:
        node=pending.pop();op=node.get('op');args=node.get('args',[])
        if op=='and':pending.extend(args);continue
        if op not in ('eq','lt','le','gt','ge') or len(args)!=2:continue
        left,right=args
        if right=={'ref':field}:
            left,right=right,left
            op={'eq':'eq','lt':'gt','le':'ge','gt':'lt','ge':'le'}[op]
        if left!={'ref':field} or set(right)!={'literal'} or type(right['literal']) is not int:continue
        value=right['literal']
        if op in ('eq','gt','ge'):
            lower=value+(op=='gt');result['min']=max(result.get('min',lower),lower)
        if op in ('eq','lt','le'):
            upper=value-(op=='lt');result['max']=min(result.get('max',upper),upper)
    # Never use an empty interval as positive proof of an Effect.
    if 'min' in result and 'max' in result and result['min']>result['max']:return domain
    return result


def _guarded_effect_fields(fields,guard):
    return {ref:({**field,'domain':_guarded_source_domain(field['domain'],guard,ref)}
                 if field['domain'].get('type')=='integer' else field)
            for ref,field in fields.items()}


def _guard_guarantees_present(expr, field):
    """Sound, evaluation-order-aware Guard truth implies value Presence."""
    if expr.get('op')=='is-present' and expr.get('args')==[{'ref':field}]:
        return True
    if expr.get('op')=='and':
        prefix=[]
        for part in expr['args']:
            if (_guard_guarantees_present(part,field)
                    and not any(_guard_reads_value_before_presence(x,field)
                                for x in prefix)):
                return True
            prefix.append(part)
    if expr.get('op')=='or':
        return all(_guard_guarantees_present(x,field) for x in expr['args'])
    return False


def _presence_only_guard_use(expr, field):
    """Only direct Presence predicates may inspect a partitioned value."""
    if not isinstance(expr,dict):return False
    if expr.get('op') in ('is-present','is-missing','is-undefined'):
        return expr.get('args')==[{'ref':field}] or field not in used_refs(expr,{})
    if expr.get('op')=='call':return False
    if expr.get('ref')==field:return False
    if 'args' in expr:
        return all(_presence_only_guard_use(a,field) for a in expr['args'])
    return True


def _rational_expression_domain(expr, fields, guard):
    """Sufficient exact arithmetic closure; no division of unchecked values."""
    def nonzero(node):
        if set(node)=={'literal'}:
            return type(node['literal']) is int and node['literal']!=0
        # The caller has already derived exact numeric type and totality for
        # this term (and its operands). Nonzero is a separate implication.
        op,args=node.get('op'),node.get('args',[])
        if op in ('rational','mul','abs') and args and all(nonzero(x) for x in args):return True
        domain={}
        if set(node)=={'ref'}:
            field=fields.get(node['ref'],{})
            if field.get('role') not in ('input','state','observation'):return False
            domain=field.get('domain',{})
            while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
        elif node.get('op')=='member':
            try:domain=_member_domain(node,fields)
            except Blocked:return False
        elif op not in ('rational','add','sub','mul','div','abs','floor','mod','record-get','sequence-at','sum-indices','min-indices','max-indices'):return False
        if domain and domain.get('type') not in ('integer','rational'):return False
        if domain.get('type')=='integer' and (domain.get('min',0)>0 or domain.get('max',0)<0):return True
        def implies(g):
            op=g.get('op');args=g.get('args',[])
            if op=='and':return any(implies(x) for x in args)
            if op=='or':return bool(args) and all(implies(x) for x in args)
            if op=='all-indices' and len(args)==3:
                # Universal elimination at a proved legal index. The
                # quantified predicate is from a true Guard, not a witness.
                source,name,body=args
                if set(name)!={'literal'} or type(name['literal']) is not str:return False
                bound='local.'+name['literal']
                def instance(term,index):
                    if term.get('op') in ('call','all-indices','any-indices','sum-indices','min-indices','max-indices','filter-map-indices','result-where'):
                        raise ValueError('nested scope in universal instance')
                    if term=={'ref':bound}:return index
                    return dict(term,args=[instance(x,index) for x in term['args']]) if 'args' in term else term
                for local in sorted(used_refs(node,{}) & set(fields)):
                    if not local.startswith('local.'):continue
                    index={'ref':local}
                    try:
                        if _sequence_at_proved_domain({'op':'sequence-at','args':[source,index]},fields,guard) is None:continue
                        if implies(instance(body,index)):return True
                    except (Blocked,KeyError,TypeError,ValueError):continue
                return False
            if op=='not' and len(args)==1 and args[0].get('op')=='eq':
                op='ne';args=args[0].get('args',[])
            if op not in ('ne','lt','gt') or len(args)!=2:return False
            def zero(term):
                if set(term)=={'literal'}:return type(term['literal']) is int and term['literal']==0
                operands=term.get('args',[])
                return (term.get('op')=='rational' and len(operands)==2
                        and all(set(x)=={'literal'} and type(x['literal']) is int for x in operands)
                        and operands[0]['literal']==0 and operands[1]['literal']!=0)
            return any(a==node and zero(b) for a,b in (args,args[::-1]))
        return implies(guard or {})
    def infer(node):
        if set(node)=={'literal'}:return ('integer',False) if type(node['literal']) is int else None
        if set(node)=={'ref'}:
            f=fields.get(node['ref'],{});d=f.get('domain',{})
            if f.get('role') not in ('input','state','observation'):return None
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            t=d.get('type');return (t,t=='rational') if t in ('integer','rational') else None
        op=node.get('op');args=node.get('args',[])
        if op=='member':
            try:t=_member_domain(node,fields)['type']
            except Blocked:return None
            return (t,t=='rational') if t in ('integer','rational') else None
        if op=='record-get':
            d=_record_get_domain(node,fields,guard,prove=True)
            t=d.get('type') if d else None
            return (t,t=='rational') if t in ('integer','rational') else None
        if op=='mod':return ('integer',False) if _modulo_proved_domain(node,fields,guard) is not None else None
        if op in ('sequence-at','sum-indices','min-indices','max-indices'):
            d=(_sequence_at_proved_domain(node,fields,guard) if op=='sequence-at' else _sum_indices_domain(node,fields,guard) if op=='sum-indices' else _extreme_indices_domain(node,fields,guard))
            kind=d.get('type') if d else None
            return (kind,kind=='rational') if kind in ('integer','rational') else None
        terms=[infer(a) for a in args]
        if not terms or any(x is None for x in terms):return None
        kinds=[x[0] for x in terms];exact=any(x[1] for x in terms)
        if op=='rational' and kinds==['integer','integer'] and nonzero(args[1]):return ('rational',True)
        if op in ('add','mul','sub') and (len(args)==2 if op=='sub' else len(args)>=2):
            return ('rational' if 'rational' in kinds else 'integer',exact)
        if op=='div' and len(args)==2 and 'rational' in kinds and nonzero(args[1]):return ('rational',True)
        if op in ('floor','abs') and len(args)==1:return ('integer' if op=='floor' else kinds[0],exact)
        return None
    result=infer(expr)
    return {'type':result[0]} if result and result[1] else None


def _bounded_numeric_domain(expr,fields,guard,target=None):
    """Derive conservative numeric range from declared, readable values."""
    from catlib import semantic_numeric_range as nr
    import json
    leaves={}
    key=lambda n:json.dumps(n,sort_keys=True,ensure_ascii=False,separators=(',',':'))
    conjuncts=[];pending=[guard or {}]
    while pending:
        part=pending.pop()
        if part.get('op')=='and':pending.extend(part.get('args',[]))
        else:conjuncts.append(part)
    def leaf(node,domain):
        kind=domain.get('type')
        if kind not in ('integer','real'):return None
        low,high=domain.get('min'),domain.get('max')
        for part in conjuncts:
            op,args=part.get('op'),part.get('args',[])
            if op not in ('lt','le','gt','ge','eq') or len(args)!=2:continue
            a,b=args
            if key(b)==key(node):a,b=b,a;op={'lt':'gt','le':'ge','gt':'lt','ge':'le','eq':'eq'}[op]
            if key(a)!=key(node) or set(b)!={'literal'} or not nr.numeric(b['literal']):continue
            value=b['literal']
            if kind=='integer' and type(value) is not int:continue
            # Integer strict comparisons have exact adjacent bounds.
            # Real strict comparisons keep the conservative closed endpoint.
            if op in ('eq','gt','ge'):
                v=value+1 if kind=='integer' and op=='gt' else value
                low=v if low is None else max(low,v)
            if op in ('eq','lt','le'):
                v=value-1 if kind=='integer' and op=='lt' else value
                high=v if high is None else min(high,v)
        return nr.interval(kind,low,high)
    def remember(node,domain):
        result=leaf(node,domain)
        if result is not None:leaves[key(node)]=result
        return result
    def ordered_difference(args):
        if len(args)!=2:return None
        a,b=args;divisor=None
        if all(n.get('op')=='div' and len(n.get('args',[]))==2 for n in args):
            a,k=a['args'];b,m=b['args']
            if set(k)!={'literal'} or key(k)!=key(m) or type(k['literal']) is not int:return None
            divisor=k['literal']
        if not all(set(n)=={'ref'} or n.get('op') in ('member','record-get') for n in (a,b)):
            return None
        if not any((p.get('op')=='gt' and key(p.get('args'))==key([a,b]))
                   or (p.get('op')=='lt' and key(p.get('args'))==key([b,a]))
                   for p in conjuncts):return None
        return nr.ordered_integer_difference(derive(a),derive(b),divisor)
    def ordered_quotient(args):
        if len(args)!=2:return None
        top,bottom=args;scale=1
        if top.get('op')=='mul' and len(top.get('args',[]))==2:
            left,right=top['args']
            if set(right)=={'literal'}:left,right=right,left
            if set(left)!={'literal'} or type(left['literal']) is not int:return None
            scale=left['literal'];top=right
        if top.get('op')!='sub' or len(top.get('args',[]))!=2:return None
        numerator=top['args']
        denominator=bottom['args'] if bottom.get('op')=='sub' and len(bottom.get('args',[]))==2 else [bottom,{'literal':0}]
        bounds={}
        for node in numerator+denominator:
            if set(node)=={'ref'}:
                f=fields.get(node['ref'],{})
                if f.get('presence','required')!='required':return None
            elif node.get('op')!='member' and not (set(node)=={'literal'} and type(node['literal']) is int):return None
            d=derive(node)
            if d is None or d[0]!='integer':return None
            bounds[key(node)]=d
        orders=[]
        for part in conjuncts:
            op,p=part.get('op'),part.get('args',[])
            if op not in ('eq','lt','le','gt','ge') or len(p)!=2:continue
            a,b=map(key,p)
            if op in ('gt','ge'):a,b=b,a
            if a in bounds and b in bounds:
                orders.append((a,b,op in ('lt','gt')))
                if op=='eq':orders.append((b,a,False))
        return nr.ordered_integer_quotient(bounds,orders,tuple(map(key,numerator)),tuple(map(key,denominator)),scale)
    def derive(node):
        if set(node)=={'literal'}:
            x=node['literal']
            return nr.interval('integer' if type(x) is int else 'real',x,x)
        if set(node)=={'ref'}:
            f=fields.get(node['ref'],{})
            if f.get('role') not in ('input','state','observation'):return None
            return remember(node,f['domain'])
        op,args=node.get('op'),node.get('args',[])
        if op=='member':
            try:return remember(node,_member_domain(node,fields))
            except Blocked:return None
        if op=='record-get':
            d=_record_get_domain(node,fields,guard,prove=True)
            return remember(node,d) if d else None
        if op=='sequence-at':
            d=_sequence_at_proved_domain(node,fields,guard)
            return remember(node,d) if d else None
        if op=='radix-decode':
            d=_radix_domain(node,fields,guard,prove=True)
            return remember(node,d) if d else None
        if op=='sub':
            ordered=ordered_difference(args)
            if ordered is not None:return ordered
        if op=='div':
            ordered=ordered_quotient(args)
            if ordered is not None:return ordered
        # combine checks a bounded nonzero divisor and finite result.
        result=nr.combine(op,[derive(a) for a in args])
        # Narrow only an already total native product with identical AST.
        if op=='mul' and result is not None:
            tightened=leaf(node,nr.as_domain(result))
            if tightened is not None:return tightened
        return result
    result=derive(expr)
    direct=nr.as_domain(result)
    if (direct is not None and target is not None and target.get('type')=='integer'
            and semantic_subtyping.subset(direct,target) is not True):
        refined=nr.as_domain(nr.subdivide_integer(expr,leaves,target))
        if refined is not None:return refined
    return direct


def _sequence_at_element_domain(expr,fields):
    """Static type of a direct ordered sequence projection; not totality."""
    args=expr.get('args',[])
    if set(expr)!={'op','args'} or expr.get('op')!='sequence-at' or len(args)!=2:return None
    if set(args[0])=={'ref'}:
        source=fields.get(args[0]['ref'],{})
        if source.get('role') not in ('input','state','observation'):return None
        domain=source['domain']
    elif args[0].get('op')=='member':
        try:domain=_member_domain(args[0],fields)
        except Blocked:return None
    elif args[0].get('op') in ('record-get','bytes-octets','sequence-slice','sequence-concat','partition-offsets','sequence-flatten','filter-map-indices'):
        domain=_bytes_expression_domain(args[0],fields)
        if domain is None:return None
    else:return None
    if domain.get('type')!='sequence' or _unresolved_domain(domain):return None
    idx=args[1]
    if set(idx)=={'literal'} and type(idx['literal']) is int:return domain['element']
    if set(idx)=={'ref'}:
        f=fields.get(idx['ref'],{})
        if f.get('role') in ('input','state','observation') and f['domain'].get('type')=='integer':return domain['element']
    if idx.get('op')=='member':
        try:
            if _member_domain(idx,fields).get('type')=='integer':return domain['element']
        except Blocked:return None
    if idx.get('op') in ('sequence-at','record-get','add','sub','mul','length','radix-decode','floor','mod'):
        try:
            if inspect_expr(idx,fields,{})=='integer':return domain['element']
        except Blocked:return None
    return None


def _sequence_at_proved_domain(expr,fields,guard):
    element=_sequence_at_element_domain(expr,fields)
    if element is None:return None
    owner,index=expr['args'];length={'op':'length','args':[owner]}
    if not _index_source_total(owner,fields,guard):return None
    if index.get('op')=='mod' and index.get('args',[])[1:]==[length]:
        return element if _modulo_proved_domain(index,fields,guard) is not None else None
    if not _integer_term_total(index,fields,guard):return None
    # A nonempty sequence admits length(s)-1, without enumerating lengths.
    # Reuse the strict half-open integer bound proof after source totality.
    if index=={'op':'sub','args':[length,{'literal':1}]}:
        from catlib.semantic_slice_bounds import slice_in_range
        if (_bytes_expression_domain(owner,fields,guard,prove=True) is not None
                and slice_in_range(owner,index,length,guard,lambda term:0 if term==length else None)):
            return element
    if set(index)=={'literal'}:bounds={'min':index['literal'],'max':index['literal']}
    elif set(index)=={'ref'}:bounds=fields[index['ref']]['domain']
    elif index.get('op')=='member':bounds=_member_domain(index,fields)
    elif index.get('op')=='sequence-at':bounds=_sequence_at_proved_domain(index,fields,guard)
    elif index.get('op')=='record-get':bounds=_record_get_domain(index,fields,guard,prove=True)
    elif index.get('op')=='mod':bounds=_modulo_proved_domain(index,fields,guard)
    else:bounds=_bounded_numeric_domain(index,fields,guard)
    bounds=bounds or {}
    # Each atom supplies a sufficient bound; all OR branches must imply it.
    def implies(node,predicate):
        op=node.get('op');args=node.get('args',[])
        if op=='and':return any(implies(a,predicate) for a in args)
        if op=='or':return bool(args) and all(implies(a,predicate) for a in args)
        if op not in ('eq','lt','le','gt','ge') or len(args)!=2:return False
        a,b=args;reverse={'eq':'eq','lt':'gt','le':'ge','gt':'lt','ge':'le'}
        return predicate(a,op,b) or predicate(b,reverse[op],a)
    def lower(a,op,b):
        return (a==index and set(b)=={'literal'} and type(b['literal']) is int
                and op in ('gt','ge','eq') and b['literal']+(op=='gt')>=0)
    def upper(a,op,b):
        if a==index and op=='lt' and b==length:return True
        maximum=bounds.get('max')
        return (type(maximum) is int and a==length and set(b)=={'literal'}
                and type(b['literal']) is int and op in ('gt','ge','eq')
                and b['literal']+(op=='gt')>maximum)
    if set(index)=={'literal'} and index['literal']<0:return None
    condition=guard or {}
    if bounds.get('min',-1)<0 and not implies(condition,lower):return None
    if not implies(condition,upper):return None
    return element


def _integer_term_total(term,fields,guard):
    """Exact integer-only, total expression fragment used for explicit remainder."""
    from catlib import logical_guard
    fields=logical_guard.present_scope(fields,guard)
    if not logical_guard.guarded_presence_reads(term,fields):return False
    if set(term)=={'literal'}:return type(term['literal']) is int
    if set(term)=={'ref'}:
        f=fields.get(term['ref'],{})
        return f.get('role') in ('input','state','observation') and f['domain'].get('type')=='integer'
    op,args=term.get('op'),term.get('args',[])
    if op=='member':
        try:return _member_domain(term,fields).get('type')=='integer'
        except Blocked:return False
    if op=='record-get':
        d=_record_get_domain(term,fields,guard,prove=True)
        return d is not None and d.get('type')=='integer'
    if op=='sequence-at':
        d=_sequence_at_proved_domain(term,fields,guard)
        return d is not None and d.get('type')=='integer'
    if op in semantic_standard.OPS:
        spec=semantic_standard.signature(op,args)
        return spec is not None and spec[1].get('type')=='integer' and _symbolic_effect_containment(term,spec[1],fields,guard) is True
    if op=='radix-decode':return _radix_domain(term,fields,guard,prove=True) is not None
    if op=='floor':
        d=_bounded_numeric_domain(term,fields,guard)
        return d is not None and d.get('type')=='integer'
    if op=='mod':return _modulo_proved_domain(term,fields,guard) is not None
    if op=='sum-indices':return _sum_indices_domain(term,fields,guard)=={'type':'integer'}
    if op in ('min-indices','max-indices'):return _extreme_indices_domain(term,fields,guard)=={'type':'integer'}
    if op in ('length','utf16-length') and len(args)==1 and args[0].get('op') in ('utf16-prefix','utf16-trim'):
        return _symbolic_effect_containment(args[0],{'type':'string'},fields,guard) is True
    if op=='length' and len(args)==1:
        if args[0].get('op') in ('bytes-octets','sequence-slice','sequence-concat','record-get','partition-offsets','sequence-flatten','filter-map-indices'):
            d=_bytes_expression_domain(args[0],fields,guard,prove=True)
            return d is not None and d.get('type')=='sequence'
        if set(args[0])=={'ref'}:
            f=fields.get(args[0]['ref'],{})
            return f.get('role') in ('input','state','observation') and f['domain'].get('type')=='sequence'
        if args[0].get('op')=='member':
            try:return _member_domain(args[0],fields).get('type')=='sequence'
            except Blocked:return False
        return False
    return (op in ('add','sub','mul') and (len(args)==2 if op=='sub' else len(args)>=2)
            and all(_integer_term_total(a,fields,guard) for a in args))


def _modulo_proved_domain(expr,fields,guard):
    args=expr.get('args',[])
    if expr.get('op')!='mod' or len(args)!=2:return None
    a,b=args
    if not _integer_term_total(a,fields,guard) or not _integer_term_total(b,fields,guard):return None
    if set(b)=={'literal'}:
        return {'type':'integer','min':0,'max':b['literal']-1} if b['literal']>0 else None
    if set(b)=={'ref'}:d=fields[b['ref']]['domain']
    elif b.get('op')=='member':d=_member_domain(b,fields)
    else:d={}
    def positive(node):
        op,children=node.get('op'),node.get('args',[])
        if op=='and':return any(positive(x) for x in children)
        if op=='or':return bool(children) and all(positive(x) for x in children)
        if op not in ('lt','le','gt','ge','eq') or len(children)!=2:return False
        left,right=children
        if right==b:left,right=right,left;op={'lt':'gt','le':'ge','gt':'lt','ge':'le','eq':'eq'}[op]
        return (left==b and set(right)=={'literal'} and type(right['literal']) is int
                and op in ('gt','ge','eq') and right['literal']+(op=='gt')>0)
    if d.get('min',0)<=0 and not positive(guard or {}):return None
    result={'type':'integer','min':0}
    if type(d.get('max')) is int:result['max']=d['max']-1
    return result


def _direct_presence_member(expr,fields):
    if set(expr)!={'op','args'} or expr.get('op')!='record-get':return None
    args=expr['args']
    if len(args)!=2 or set(args[0])!={'ref'} or set(args[1])!={'literal'} or type(args[1]['literal']) is not str:return None
    parent=fields.get(args[0]['ref'],{})
    if parent.get('role')!='input' or parent.get('presence','required')!='required':return None
    shape=_record_shape(parent['domain'])
    if shape is None:return None
    member=next((m for m in shape['fields'] if m['id']==args[1]['literal']),None)
    return member if member is not None and not _unresolved_domain(member['domain']) else None


def _guard_member_present(term,guard):
    op,args=guard.get('op'),guard.get('args',[])
    if op=='is-present':return args==[term]
    if op=='and':return any(_guard_member_present(term,x) for x in args)
    if op=='or':return bool(args) and all(_guard_member_present(term,x) for x in args)
    return False


def _radix_domain(expr,fields,guard=None,*,prove=False):
    from catlib import semantic_radix as radix
    if set(expr)!={'op','args'}:return None
    op,args=expr['op'],expr['args']
    p=radix.profile(op,args)
    if p is None:return None
    term=args[0];maximum=radix.maximum(p)
    result={'type':'boolean'} if op=='radix-match' else {'type':'integer','min':0,'max':maximum} if op=='radix-decode' else {'type':'string'}
    if not prove:
        return result if inspect_expr(term,fields,{})==('integer' if op=='radix-encode' else 'string') else None
    if op=='radix-encode':
        d=_radix_domain(term,fields,guard,prove=True) if term.get('op')=='radix-decode' else _bounded_numeric_domain(term,fields,guard)
        return result if d is not None and semantic_subtyping.subset(d,{'type':'integer','min':0,'max':maximum}) is True else None
    if set(term)=={'literal'}:
        if type(term['literal']) is not str:return None
    else:
        d=_bytes_expression_domain(term,fields,guard,prove=True)
        if d is None or d.get('type')!='string':return None
    if op=='radix-match':return result
    if set(term)=={'literal'} and radix.matches(p,term['literal']):return result
    return result if radix.guard_matches(expr,guard) else None


def _derived_map_domain(expr,fields,guard=None,*,prove=False):
    """Infer an explicit map's result Domain; prove it before using as source.

    The limited inference supports declared projections, exact scalars and
    nested explicit sequence relations. It does not guess record shapes or
    narrow arithmetic by sampling.
    """
    try:
        _,body,scoped,_=_filter_map_scope(expr,fields)
        if set(body)=={'ref'}:
            d=scoped[body['ref']]['domain']
        elif body.get('op')=='sequence-at':
            d=_sequence_at_element_domain(body,scoped)
        elif body.get('op') in ('member','record-get','filter-map-indices','partition-offsets','sequence-flatten',
                               'sequence-slice','sequence-concat','bytes-octets'):
            d=_bytes_expression_domain(body,scoped)
        else:
            kind=inspect_expr(body,scoped,{})
            d={'type':kind} if kind in ('integer','rational','boolean','string','null') else None
        if d is None or _unresolved_domain(d):return None
        result={'type':'sequence','element':d}
        if prove and not _filter_map_contains(expr,result,fields,guard):return None
        return result
    except (Blocked,KeyError,TypeError,ValueError):return None


def _bytes_expression_domain(expr,fields,guard=None,*,prove=False):
    """Explicit bytes/sequence conversions; never infer bytes from a carrier."""
    octets={'type':'sequence','element':{'type':'integer','min':0,'max':255}}
    if set(expr)=={'ref'}:
        f=fields.get(expr['ref'],{})
        if f.get('role') not in ('input','state','observation'):return None
        if prove and f.get('presence','required')!='required' and not _guard_guarantees_present(guard or {},expr['ref']):return None
        d=f['domain']
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
        return d
    if expr.get('op')=='record-get':return _record_get_domain(expr,fields,guard,prove=prove)
    if expr.get('op')=='member':
        try:return _member_domain(expr,fields)
        except Blocked:return None
    if set(expr)=={'literal'}:
        return octets if typed.contains(octets,expr['literal']) else None
    if set(expr)!={'op','args'}:return None
    op,args=expr['op'],expr['args']
    if op=='filter-map-indices':
        return _derived_map_domain(expr,fields,guard,prove=prove)
    if op=='partition-offsets' and len(args)==1:
        d=_bytes_expression_domain(args[0],fields,guard,prove=prove)
        if d is None or d.get('type')!='sequence' or _unresolved_domain(d):return None
        if semantic_subtyping.subset(d['element'],{'type':'integer'}) is not True:return None
        # At most N strictly increasing steps on a sequence of length N.
        # Invalid/overshooting steps yield []; empty input yields [0].
        return {'type':'sequence','element':{'type':'integer','min':0}}
    if op=='sequence-flatten' and len(args)==1:
        d=_bytes_expression_domain(args[0],fields,guard,prove=prove)
        if d is None or d.get('type')!='sequence' or _unresolved_domain(d):return None
        element=d['element']
        while element.get('type')=='reference' and element.get('resolved'):element=element['of']
        return element if element.get('type')=='sequence' else None
    if op=='sequence-concat' and len(args)>=2:
        domains=[_bytes_expression_domain(a,fields,guard,prove=prove) for a in args]
        if any(d is None or d.get('type')!='sequence' or _unresolved_domain(d) for d in domains):return None
        # An existing common supertype is sufficient; do not coerce values.
        return next((d for d in domains if all(semantic_subtyping.subset(x,d) is True for x in domains)),None)
    if op=='sequence-slice' and len(args)==3:
        source,start,end=args
        d=_bytes_expression_domain(source,fields,guard,prove=prove)
        if d is None or d.get('type')!='sequence' or _unresolved_domain(d):return None
        if not prove:
            if any(inspect_expr(a,fields,{})!='integer' for a in (start,end)):return None
        else:
            if not all(_integer_term_total(a,fields,guard) for a in (start,end)):return None
            from catlib.semantic_slice_bounds import slice_in_range
            def integer_min(a):
                if set(a)=={'literal'} and type(a['literal']) is int:return a['literal']
                if a.get('op')=='length':
                    # Only called after integer-term totality established.
                    return 0
                t=(_sequence_at_proved_domain(a,fields,guard) if a.get('op')=='sequence-at'
                   else _bytes_expression_domain(a,fields,guard,prove=True))
                return t.get('min') if t and t.get('type')=='integer' else None
            if not slice_in_range(source,start,end,guard,integer_min):return None
        return d
    if op=='bytes-equal':
        if len(args)==2 and all(_bytes_expression_domain(a,fields,guard,prove=prove)=={'type':'bytes'} for a in args):
            return {'type':'boolean'}
    if op in ('bytes-octets','octets-bytes') and len(args)==1:
        source=_bytes_expression_domain(args[0],fields,guard,prove=prove)
        if source is None:return None
        if op=='bytes-octets' and source=={'type':'bytes'}:return octets
        if op=='octets-bytes' and semantic_subtyping.subset(source,octets) is True:return {'type':'bytes'}
    return None


def _guard_selects_tag(guard, term, tag):
    op=guard.get('op');args=guard.get('args',[])
    if op=='and':return any(_guard_selects_tag(a,term,tag) for a in args)
    if op=='or':return bool(args) and all(_guard_selects_tag(a,term,tag) for a in args)
    if op=='not' and len(args)==1 and args[0].get('op')=='ne':
        op='eq';args=args[0]['args']
    return op=='eq' and args in ([term,{'literal':tag}],[{'literal':tag},term])


def _record_get_domain(expr,fields,guard=None,*,prove=False):
    """Type projection, or proof of total projection on the current Guard."""
    args=expr.get('args',[])
    if set(expr)!={'op','args'} or expr.get('op')!='record-get' or len(args)!=2:return None
    base,key=args
    if set(key)!={'literal'} or type(key['literal']) is not str:return None
    if prove:
        from catlib import logical_guard
        fields=logical_guard.present_scope(fields,guard)
    projected=typed.guarded_json_member_domain(expr,fields)
    if projected is not None:return projected
    if set(base)=={'ref'}:
        field=fields.get(base['ref'],{})
        if (field.get('role') not in ('input','observation') and not (field.get('role')=='output' and field.get('_pi_result_type_scope') is True)) or field.get('presence','required')!='required':return None
        domain=field['domain']
    elif base.get('op')=='record-get':domain=_record_get_domain(base,fields,guard,prove=prove)
    elif base.get('op')=='sequence-at':
        domain=(_sequence_at_proved_domain(base,fields,guard) if prove else _sequence_at_element_domain(base,fields))
    elif base.get('op') in semantic_standard.OPS:
        spec=semantic_standard.signature(base['op'],base.get('args',[]))
        if spec is None:return None
        domain=spec[1]
        if prove and _symbolic_effect_containment(base,domain,fields,guard) is not True:return None
        if not prove:inspect_expr(base,fields,{})
    else:return None
    while domain is not None and domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
    if domain is None:return None
    if domain.get('type')=='nullable':
        if prove and not _guard_nonnull_term(guard or {},base):return None
        domain=typed.resolved_domain(domain['of'])
    if domain.get('type')=='union':
        # The type of a projection is the union of its declared member
        # types, not a requirement that all arms have identical types.
        # Totality is separate: restrict alternatives only using a true
        # discriminator comparison of this exact, already-readable base.
        arms=typed.union_arms(domain)
        if any(_record_shape(arm) is None for arm in arms):return None
        if prove:
            for name,choices in typed.tagged_record_discriminators(domain).items():
                selected=[arm for tag,arm in choices.items()
                          if _guard_selects_tag(guard or {},{'op':'record-get','args':[base,{'literal':name}]},tag)]
                if len(selected)>1:return None
                if selected:arms=[arm for arm in arms if typed.same(arm,selected[0])]
        members=[]
        for arm in arms:
            shape=_record_shape(arm)
            candidate=next((m for m in shape['fields'] if m['id']==key['literal'] and m['presence']=='required'),None)
            if candidate is None:
                if prove:return None
                continue
            members.append(candidate['domain'])
        result=typed.union_of_domains(members)
        if result is None:return None
        member={'presence':'required','domain':result}
    else:
        shape=_record_shape(domain)
        if shape is None:return None
        member=next((m for m in shape['fields'] if m['id']==key['literal']),None)
        if member is None:return None
    if member['presence']!='required':
        # Only a declared optional member of a required direct PI record.
        # Nested optional/sequence-index presence is deliberately outside
        # this fragment. Type inspection does not certify the value read.
        if member['presence']!='optional' or _direct_presence_member(expr,fields) is None:return None
        if prove and not _guard_member_present(expr,guard or {}):return None
    domain=member['domain']
    while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
    if domain.get('type') not in ('integer','real','rational','boolean','string','enum','record','sequence','bytes','union','instant','nullable','json') or _unresolved_domain(domain):return None
    if domain.get('type')=='nullable':
        from catlib import logical_guard
        if logical_guard.projection_known_nonnull(expr,fields):domain=typed.resolved_domain(domain['of'])
    return domain


def _quantifier_domain(expr,fields,guard):
    if expr.get('op') not in ('all-indices','any-indices'):return None
    try:
        kind,body,scoped,local_guard=_index_scope(expr,fields)
        if not _index_source_total(expr['args'][0],fields,guard):return None
        if kind!='boolean' or inspect_expr(body,scoped,{})!='boolean':return None
        premise={'op':'and','args':[guard or {'literal':True},local_guard]}
        return {'type':'boolean'} if _total_index_predicate(body,scoped,premise) else None
    except (Blocked,KeyError,TypeError,ValueError):return None


def _total_index_predicate(expr,fields,guard):
    from catlib import logical_guard
    fields=logical_guard.present_scope(fields,guard)
    if not logical_guard.guarded_presence_reads(expr,fields):return False
    if logical_guard.direct_presence_predicate(expr,fields) or logical_guard.direct_nullable_comparison(expr,fields):return True
    resolve=lambda term:_record_get_domain(term,fields,guard,prove=True)
    if typed.direct_ecma_regex(expr,fields,resolve) or typed.direct_json_shape(expr,fields,lambda term:resolve(term) if term.get('op')=='record-get' else _sequence_at_proved_domain(term,fields,guard)) or typed.direct_utf16_all_in(expr,fields,resolve) or typed.direct_utf16_length_order(expr,fields,resolve) or typed.direct_record_tag_comparison(expr,fields):return True
    if set(expr)=={'literal'}:return type(expr['literal']) is bool
    if set(expr)=={'ref'}:
        f=fields.get(expr['ref'],{})
        return f.get('role') in ('input','state','observation') and f.get('presence','required')=='required' and f['domain'].get('type')=='boolean'
    op,args=expr.get('op'),expr.get('args',[])
    if op in semantic_standard.OPS or op in ('if-value','equal-for-all'):return _symbolic_effect_containment(expr,{'type':'boolean'},fields,guard) is True
    if op in ('is-missing','is-undefined','is-present') and len(args)==1 and args[0].get('op')=='record-get':
        return _direct_presence_member(args[0],fields) is not None
    if op=='ordered-permutation':return collection_relation.operator_domain(expr,fields,_order_projection_proved)=={'type':'boolean'}
    if op=='radix-match':return _radix_domain(expr,fields,guard,prove=True)=={'type':'boolean'}
    if op=='bytes-equal':return _bytes_expression_domain(expr,fields,guard,prove=True)=={'type':'boolean'}
    if op=='member':
        try:return _member_domain(expr,fields).get('type')=='boolean'
        except Blocked:return False
    if op in ('record-get','sequence-at'):
        d=(_record_get_domain(expr,fields,guard,prove=True) if op=='record-get'
           else _sequence_at_proved_domain(expr,fields,guard))
        return d is not None and d.get('type')=='boolean'
    if op in ('all-indices','any-indices'):return _quantifier_domain(expr,fields,guard) is not None
    if op=='not':return len(args)==1 and _total_index_predicate(args[0],fields,guard)
    if op in ('and','or'):
        if len(args)<2:return False
        premise=guard or {'literal':True}
        for term in args:
            if not _total_index_predicate(term,fields,premise):return False
            assumption=term if op=='and' else {'op':'not','args':[term]}
            premise={'op':'and','args':[premise,assumption]}
        return True
    if op in ('eq','ne','lt','le','gt','ge') and len(args)==2:
        if typed.direct_instant_order(expr,fields):return True
        if op in ('eq','ne'):
            for term,constant in (args,args[::-1]):
                if constant=={'literal':None} and term.get('op')=='record-get':
                    d=_record_get_domain(term,fields,guard,prove=True)
                    if d is not None:return True
                if constant=={'literal':None} and term.get('op') in semantic_standard.OPS:
                    spec=semantic_standard.signature(term['op'],term.get('args',[]))
                    if spec is not None and spec[1].get('type')=='nullable':
                        return _symbolic_effect_containment(term,spec[1],fields,guard) is True
            for added,original in (args,args[::-1]):
                parts=added.get('args',[])
                if (added.get('op')=='set-add' and len(parts)==2 and parts[0]==original
                        and all(set(a)=={'ref'} for a in parts)):
                    collection,item=(fields.get(a['ref'],{}) for a in parts)
                    if all(f.get('role') in ('input','state','observation') and f.get('presence','required')=='required' for f in (collection,item)):
                        domain=collection.get('domain',{}); element=domain.get('element',{}); value=item.get('domain',{})
                        if (domain.get('type')=='set' and element.get('type') in ('integer','string')
                                and element.get('type')==value.get('type') and semantic_subtyping.subset(value,element) is True):return True
        def exact_numeric(term):
            return (_integer_term_total(term,fields,guard) or
                    _rational_expression_domain(term,fields,guard) in ({'type':'integer'},{'type':'rational'}))
        def scalar_equality(a,b):
            if set(b)!={'literal'} or type(b['literal']) not in (str,int,float,bool,type(None)):return False
            if set(a)=={'ref'}:
                f=fields.get(a['ref'],{})
                if f.get('role') not in ('input','state','observation') or f.get('presence','required')!='required':return False
                d=f.get('domain',{})
            elif a.get('op')=='member':
                try:d=_member_domain(a,fields)
                except Blocked:return False
            elif a.get('op')=='record-get':
                d=_record_get_domain(a,fields,guard,prove=True) or {}
            else:return False
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            return d.get('type')=='string' or (d.get('type')=='enum' and
                    all(type(v) in (str,int,float,bool,type(None)) for v in d['values']))
        def string_value(term):
            if set(term)=={'literal'}:return type(term['literal']) is str
            if set(term)=={'ref'}:
                field=fields.get(term['ref'],{})
                if field.get('role') not in ('input','state','observation') or field.get('presence','required')!='required':return False
                domain=field.get('domain',{})
            elif term.get('op')=='record-get':domain=_record_get_domain(term,fields,guard,prove=True) or {}
            elif term.get('op')=='sequence-at':domain=_sequence_at_proved_domain(term,fields,guard) or {}
            else:return False
            while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
            return domain.get('type')=='string' or (domain.get('type')=='enum' and all(type(v) is str for v in domain['values']))
        return (all(exact_numeric(a) for a in args) or op in ('eq','ne') and
                (all(_total_index_predicate(a,fields,guard) for a in args)
                 or all(string_value(a) for a in args)
                 or any(scalar_equality(a,b) for a,b in (args,args[::-1]))))
    return False


def _order_projection_proved(expr,domain,fields):
    return typed_domain_rule._contains(expr,domain,fields,_typed_rule_symbolic,inspect_expr)


def _typed_rule_symbolic(expr, target, fields, guard=None):
    # Called only with required, lexically admitted proof coordinates.
    # Exact unbounded integer expressions need totality, not finite endpoints.
    return (_symbolic_effect_containment(expr,target,fields,guard) is True
            or target=={'type':'integer'} and _integer_term_total(expr,fields,guard))


def _symbolic_effect_containment(expr, target_domain, fields, guard=None):
    """Prove only exact, total integer addition and typed Set insertion/removal.

    No representative values, floating-point arithmetic, implicit casts,
    nominal alias guesses, or arbitrary function-body assumptions are used.
    None means this fragment cannot establish the proof.
    """
    from catlib import logical_guard
    if not logical_guard.guarded_presence_reads(expr,logical_guard.present_scope(fields,guard)):return False
    op,args=expr.get('op'),expr.get('args',[])
    scope=logical_guard.present_scope(fields,guard)
    if op=='equal-for-all':
        from catlib import semantic_universal
        return semantic_universal.proved(expr,target_domain,scope,guard,
                lambda term,d,fs,g:typed_domain_rule._contains(term,d,fs,_typed_rule_symbolic,inspect_expr,g))
    if op=='if-value':
        from catlib import semantic_conditional
        return semantic_conditional.proved(expr,target_domain,scope,guard,
                lambda term,d,fs,g:typed_domain_rule._contains(term,d,fs,_typed_rule_symbolic,inspect_expr,g))
    if op=='fold-sequence':
        return collection_relation.fold_proved(expr,target_domain,scope,guard,
                lambda term,d,fs,g:typed_domain_rule._contains(term,d,fs,_typed_rule_symbolic,inspect_expr,g))
    if op in semantic_standard.OPS:
        spec=semantic_standard.signature(op,args)
        if spec is None or semantic_subtyping.subset(spec[1],target_domain) is not True:return False
        def fits_standard(term,domain):
            if set(term)=={'literal'}:return typed.contains(domain,term['literal'])
            if set(term)=={'ref'}:
                f=scope.get(term['ref'],{})
                return (f.get('role') in ('input','state','observation') and f.get('presence','required')=='required'
                        and semantic_subtyping.subset(_guarded_source_domain(f['domain'],guard or {},term['ref']),domain) is True)
            return _symbolic_effect_containment(term,domain,fields,guard) is True
        return all(fits_standard(arg,d) for arg,d in zip(args,spec[0]))
    if target_domain.get('type')=='boolean' and _total_index_predicate(expr,fields,guard):return True
    scope=logical_guard.present_scope(fields,guard)
    resolve=lambda term:_record_get_domain(term,fields,guard,prove=True)
    if typed.direct_ascii_lower(expr,scope,resolve):return semantic_subtyping.subset({'type':'string'},target_domain) is True
    rational_domain=_rational_expression_domain(expr,fields,guard)
    if rational_domain is not None:return semantic_subtyping.subset(rational_domain,target_domain) is True
    numeric_domain=_bounded_numeric_domain(expr,fields,guard,target_domain)
    if numeric_domain is not None and semantic_subtyping.subset(numeric_domain,target_domain) is True:return True
    op=expr.get('op')
    args=expr.get('args',[])
    if op in ('utf16-prefix','utf16-trim'):
        def fits(term,domain):
            if set(term)=={'literal'}:return typed.contains(domain,term['literal'])
            if set(term)=={'ref'}:
                f=scope.get(term['ref'],{})
                return (f.get('role') in ('input','state','observation') and f.get('presence','required')=='required'
                        and semantic_subtyping.subset(_guarded_source_domain(f['domain'],guard or {},term['ref']),domain) is True)
            return _symbolic_effect_containment(term,domain,fields,guard) is True
        if not semantic_subtyping.subset({'type':'string'},target_domain) is True:return False
        if len(args)!=(2 if op=='utf16-prefix' else 3) or not fits(args[0],{'type':'string'}):return False
        if op=='utf16-prefix':return fits(args[1],{'type':'integer','min':0})
        return all(set(a)=={'literal'} and typed.utf16_alphabet(a['literal']) for a in args[1:])
    if op in ('length','utf16-length') and len(args)==1 and args[0].get('op') in ('utf16-prefix','utf16-trim'):
        return (_symbolic_effect_containment(args[0],{'type':'string'},fields,guard) is True
                and semantic_subtyping.subset({'type':'integer','min':0},target_domain) is True)
    if op in ('radix-match','radix-decode','radix-encode'):
        d=_radix_domain(expr,fields,guard,prove=True)
        return d is not None and semantic_subtyping.subset(d,target_domain) is True
    if op in ('bytes-equal','bytes-octets','octets-bytes','sequence-slice','sequence-concat','partition-offsets','sequence-flatten'):
        d=_bytes_expression_domain(expr,fields,guard,prove=True)
        return d is not None and semantic_subtyping.subset(d,target_domain) is True
    if op=='concat':
        def total_string(node):
            if set(node)=={'literal'}:return type(node['literal']) is str
            if set(node)=={'ref'}:
                field=scope.get(node['ref'],{})
                return (field.get('role') in ('input','state','observation')
                        and field.get('presence','required')=='required'
                        and semantic_subtyping.subset(field['domain'],{'type':'string'}) is True)
            return _symbolic_effect_containment(node,{'type':'string'},fields,guard) is True
        return len(args)>=2 and all(total_string(arg) for arg in args) and semantic_subtyping.subset({'type':'string'},target_domain) is True
    if op=='filter-map-indices':return _filter_map_contains(expr,target_domain,fields,guard)
    if op in ('all-indices','any-indices'):
        d=_quantifier_domain(expr,fields,guard)
        return d is not None and semantic_subtyping.subset(d,target_domain) is True
    if op in ('min-indices','max-indices'):
        d=_extreme_indices_domain(expr,fields,guard)
        return d is not None and semantic_subtyping.subset(d,target_domain) is True
    if op in ('mod','sum-indices'):
        d=(_modulo_proved_domain(expr,fields,guard) if op=='mod' else _sum_indices_domain(expr,fields,guard))
        return d is not None and semantic_subtyping.subset(d,target_domain) is True
    if op=='record-get':
        domain=_record_get_domain(expr,fields,guard,prove=True)
        return domain is not None and semantic_subtyping.subset(domain,target_domain) is True
    if op=='sequence-at':
        element=typed.json_kind_refined_domain(_sequence_at_proved_domain(expr,fields,guard),expr,guard)
        return element is not None and semantic_subtyping.subset(element,target_domain) is True
    if op=='utf16-length' and len(args)==1:
        return typed.required_direct_string(args[0],scope,resolve) and semantic_subtyping.subset({'type':'integer','min':0},target_domain) is True
    if op in collection_relation.PURE_OPERATORS:
        domain=collection_relation.operator_domain(expr,fields,_order_projection_proved)
        return domain is not None and semantic_subtyping.subset(domain,target_domain) is True
    if op=='member':
        try:return semantic_subtyping.subset(_member_domain(expr,fields),target_domain) is True
        except Blocked:return None
    if op=='add' and len(args)>=2:
        domains=[]
        for arg in args:
            if set(arg)=={'literal'} and type(arg['literal']) is int:
                domains.append({'type':'integer','min':arg['literal'],'max':arg['literal']})
            elif set(arg)=={'ref'} and arg['ref'] in fields:
                field=fields[arg['ref']]
                if field['role'] not in ('input','state','observation'):
                    return None
                domains.append(field['domain'])
            else:
                return None
        if any(d.get('type')!='integer' for d in domains):
            return None
        if any(_unresolved_domain(d) for d in domains):
            return None
        # Python integer arithmetic has no overflow; the interval endpoints
        # are exact integers. An absent endpoint represents infinity.
        inferred={'type':'integer'}
        for endpoint in ('min','max'):
            endpoints=[d.get(endpoint) for d in domains]
            if all(type(value) is int for value in endpoints):
                inferred[endpoint]=sum(endpoints)
        return semantic_subtyping.subset(inferred,target_domain) is True
    def constructed_value_fits(node,domain):
        if set(node)=={'literal'}:return typed.contains(domain,node['literal'])
        if set(node)=={'ref'}:
            f=fields.get(node['ref'],{})
            return (f.get('role') in ('input','state','observation') and
                    (f.get('presence','required')=='required' or _guard_guarantees_present(guard or {},node['ref'])) and
                    semantic_subtyping.subset(_guarded_source_domain(f['domain'],guard or {},node['ref']),domain) is True)
        if node.get('op')!='record-value':
            return _symbolic_effect_containment(node,domain,fields,guard) is True
        while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
        if domain.get('type')=='union':
            return any(constructed_value_fits(node,variant) for variant in domain['variants'])
        shape=_record_shape(domain)
        if shape is None:return False
        terms=node['args'];values={k['literal']:v for k,v in zip(terms[::2],terms[1::2])}
        members={f['id']:f for f in shape['fields']}
        if set(values)-set(members):return False
        for name,member in members.items():
            presence=member['presence']
            if name in values:
                if presence not in ('required','optional') or not constructed_value_fits(values[name],member['domain']):return False
            elif presence in ('required','undefined'):return False
        return True
    if op=='record-value':return constructed_value_fits(expr,target_domain)
    if op=='sequence-append':
        # Append preserves the source elements and contributes exactly one
        # value. Both operands must prove containment recursively; an empty
        # sequence literal has no invented element Domain.
        target=typed.resolved_domain(target_domain)
        return (len(args)==2 and target.get('type')=='sequence' and not _unresolved_domain(target)
                and constructed_value_fits(args[0],target)
                and constructed_value_fits(args[1],target['element']))
    if op in ('sequence-swap','sequence-replace-member'):
        if len(args)!={'sequence-swap':3,'sequence-replace-member':4}[op] or set(args[0])!={'ref'}:return None
        source=fields.get(args[0]['ref'],{})
        if source.get('role') not in ('input','state','observation'):return None
        collection=source['domain']
        if collection.get('type')!='sequence' or target_domain.get('type')!='sequence':return None
        if semantic_subtyping.subset(collection,target_domain) is not True:return None
        def integer_index(node):
            if set(node)=={'literal'}:return type(node['literal']) is int
            if set(node)=={'ref'}:
                field=fields.get(node['ref'],{})
                return field.get('role') in ('input','state','observation') and field.get('domain',{}).get('type')=='integer'
            if node.get('op') in ('add','sub') and len(node.get('args',[]))>=2:
                return all(integer_index(x) for x in node['args'])
            return False
        if op=='sequence-replace-member':
            shape=_record_shape(collection['element'])
            if shape is None or not integer_index(args[1]) or set(args[2])!={'literal'}:return None
            member=next((x for x in shape['fields'] if x['id']==args[2]['literal']),None)
            return bool(member and member['presence']=='required' and constructed_value_fits(args[3],member['domain']))
        return all(integer_index(x) for x in args[1:])
    if op=='set-add' and len(args)==2 and all(set(a)=={'ref'} for a in args):
        set_ref,item_ref=(a['ref'] for a in args)
        if set_ref not in fields or item_ref not in fields:
            return None
        collection=fields[set_ref]; item=fields[item_ref]
        if collection['role'] not in ('input','state','observation') or item['role'] not in ('input','state','observation'):
            return None
        source=collection['domain']
        if source.get('type')!='set' or target_domain.get('type')!='set':
            return None
        if _unresolved_domain(source) or _unresolved_domain(item['domain']):
            return None
        return (semantic_subtyping.subset(source,target_domain) is True
                and semantic_subtyping.subset(item['domain'],target_domain['element']) is True)
    if op=='set-remove' and len(args)==2 and all(set(a)=={'ref'} for a in args):
        set_ref,item_ref=(a['ref'] for a in args)
        if set_ref not in fields or item_ref not in fields:
            return None
        collection=fields[set_ref];item=fields[item_ref]
        if collection['role'] not in ('input','state','observation') or item['role'] not in ('input','state','observation'):
            return None
        source=collection['domain']
        if source.get('type')!='set' or target_domain.get('type')!='set':
            return None
        if (_unresolved_domain(source) or _unresolved_domain(item['domain'])
                or _unresolved_domain(target_domain)):
            return None
        # Deletion never adds an element. The source collection must fit
        # the target Set, and the removal key must belong to the source
        # element Domain so typed comparison is well defined.
        return (semantic_subtyping.subset(source,target_domain) is True
                and semantic_subtyping.subset(item['domain'],source['element']) is True)
    return None


def _proof_input_environment(fields,trigger,pi_operations,operation_presence):
    """Use the effective Operation Presence for all expression proof entries."""
    accepted=[op for op in pi_operations
              if op['direction']=='accept' and op.get('trigger')==trigger]
    bindings=_input_operation_bindings(pi_operations,trigger)
    def input_presence(field):
        if len(accepted)>1:
            # Every possible accepted Operation must guarantee readability.
            return ('required' if all(
                op['source_pi']==field.get('source_pi') and
                _presence_for_field(field,op,operation_presence)=='required'
                for op in accepted) else 'optional')
        return _trigger_input_presence(field,bindings,operation_presence)
    return {key:({**field,'presence':input_presence(field)}
                 if field['role']=='input' else field) for key,field in fields.items()}


def _effect_totality_checks(rules, fields, definitions, max_combinations=4096,
                             pi_operations=(), operation_presence=()):
    """Prove Effect target containment separately from Guard closure.

    A direct reference uses structural Domain inclusion. A narrow set of
    integer and typed-set operators permits exact, non-enumerative closure.
    Other operators require exhaustive finite Domain enumeration. A positive
    input-Presence Guard may justify an otherwise unsafe Effect input read,
    but Guard coverage and external Effect authenticity are separate duties.
    Unsupported, nonfinite or exhausted cases remain unproven.
    """
    checks={}
    declared_fields=fields
    for rule in rules:
        fields=_proof_input_environment(declared_fields,rule['trigger'],pi_operations,operation_presence)
        for outcome_number,outcome in enumerate(rule['allowed'],1):
            for write_number,write in enumerate(outcome['write'],1):
                target=write['target'];expr=write['expr']
                ident=f"{rule['source_artifact']}#{rule['id']}:{outcome_number}:{write_number}:{target}"
                domain=fields[target]['domain']
                if _unresolved_domain(domain):
                    checks[ident]={'result':'unproven','reason':'Effect target Domain unresolved'}
                    continue
                if expr.get('op')=='result-where':
                    checks[ident]=_finite_result_relation_check(rule,write,fields,definitions,max_combinations)
                    continue
                if typed_domain_rule.has_call(expr,definitions):
                    try:
                        proved=typed_domain_rule.prove_effect(expr,domain,fields,definitions,
                                                             _typed_rule_symbolic,inspect_expr,rule['when'])
                    except (Blocked,ValueError,typed.DomainError,KeyError,TypeError):
                        proved=False
                    checks[ident]=({'result':'proved','proof_method':'typed-domain-rule-structural/v1'} if proved else
                                   {'result':'unproven','reason':'typed DomainRule Effect totality or Domain inclusion unproved'})
                    continue
                if 'literal' in expr:
                    checks[ident]={'result':'proved'}  # checked against full Domain during parsing
                    continue
                if 'ref' in expr and expr['ref'] in fields:
                    source_field=fields[expr['ref']]
                    if source_field['role'] in ('output','action'):
                        checks[ident]={'result':'unproven','reason':'Effect reads an unavailable source field'}
                    elif (source_field['role']=='input' and
                          source_field.get('presence','required')!='required' and
                          not _guard_guarantees_present(rule['when'],expr['ref'])):
                        checks[ident]={'result':'unproven','reason':'Effect reads nonrequired input without a Presence proof'}
                    else:
                        proof=semantic_subtyping.subset(source_field['domain'],domain)
                        if proof is not True:
                            proof=semantic_subtyping.subset(_guarded_source_domain(source_field['domain'],rule['when'],expr['ref']),domain)
                        checks[ident]=({'result':'proved'} if proof is True
                                      else {'result':'unproven','reason':'Effect source Domain unresolved or inclusion unproved'})
                    continue
                # Exact algebraic fragments can prove membership even for
                # infinite Domains. Unsupported expressions keep the existing
                # exhaustive finite checker; they never become assumed total.
                if _symbolic_effect_containment(expr,domain,_guarded_effect_fields(fields,rule['when']),rule['when']) is True:
                    # A non-required input remains unsafe until the Guard
                    # separately establishes that the field is present.
                    refs=used_refs(expr,definitions)
                    if not any(fields[ref]['role']=='input' and
                               fields[ref].get('presence','required')!='required' and
                               not _guard_guarantees_present(rule['when'],ref)
                               for ref in refs if ref in fields):
                        checks[ident]={'result':'proved','proof_method':'typed-domain-closure/v1'}
                        continue
                refs=sorted(used_refs(expr,definitions))
                values=[];reason=None
                for ref in refs:
                    f=fields.get(ref)
                    if f is None or f['role'] in ('output','action'):
                        reason='Effect expression reads an unavailable field';break
                    if (f['role']=='input' and f.get('presence','required')!='required'
                            and not _guard_guarantees_present(rule['when'],ref)):
                        reason='Effect expression reads nonrequired input without a Presence proof';break
                    try:
                        vals=typed.finite_values(_guarded_source_domain(f['domain'],rule['when'],ref),max_values=max_combinations)
                    except typed.DomainError:
                        vals=None
                    if vals is None:
                        reason='Effect expression depends on nonfinite or unresolved Domain';break
                    values.append(vals)
                if reason is None and __import__('math').prod(len(v) for v in values)>max_combinations:
                    reason='Effect expression proof exceeds finite enumeration limit'
                if reason is None:
                    for concrete in itertools.product(*values):
                        env=dict(zip(refs,concrete))
                        try:
                            output=eval_expr(expr,env,definitions)
                            accepted=typed.contains(domain,output)
                        except (Blocked,typed.DomainError,ValueError,TypeError):
                            reason='Effect expression totality or output Domain unproved';break
                        if not accepted:
                            reason='Effect expression can produce a value outside the declared Domain';break
                checks[ident]=({'result':'proved'} if reason is None
                               else {'result':'unproven','reason':reason})
    return checks


def _string_reference_values(fields,names,predicates,presence):
    group={n for n in names if fields.get(n,{}).get('domain')=={'type':'string'}
           and presence.get(n,'required')=='required'}
    if len(group)<2:return {}
    palette=semantic_string_partition.reference_palette(group,predicates)
    return {n:palette for n in group} if palette is not None else {}


def _integer_reference_equality_values(fields, names, predicates, input_presence, definitions):
    """Exact weak-order Guard classes for 2..5 same-Domain integer references.

    Direct pairwise ==/!=/</<=/>/>= predicates under Boolean composition
    depend only on the references' total preorder (including ties). Every
    such preorder of N integers can be represented by N consecutive Domain
    values, or by *all* Domain values if a finite interval is shorter.
    The 2-reference v1 proof identity remains unchanged; N>=3 uses v2.
    No initial-state reachability, Effect, or Provider proof is implied.
    """
    names=set(names)
    candidates=sorted(name for name in names if name in fields
                      and fields[name]['domain'].get('type')=='integer'
                      and set(fields[name]['domain']) <= {'type','min','max'}
                      and (name not in input_presence or input_presence[name]=='required'))
    if not 2 <= len(candidates) <= 5:return {}
    domain=fields[candidates[0]]['domain']
    if any(fields[name]['domain']!=domain for name in candidates[1:]):return {}
    low,high=domain.get('min'),domain.get('max')
    if low is not None and type(low) is not int:return {}
    if high is not None and type(high) is not int:return {}
    if low is not None and high is not None and low>high:return {}
    width=min(len(candidates),high-low+1) if low is not None and high is not None else len(candidates)
    if width<2:return {}  # Exact finite enumeration already handles a singleton.
    # When only an upper bound exists, choose the highest width values if
    # required. Re-ranking never leaves the declared integral Domain.
    lower=low if low is not None else (min(0,high-width+1) if high is not None else 0)
    if high is not None and lower+width-1>high:return {}
    group=set(candidates)
    def supported(node):
        if not isinstance(node,dict):return False
        if not group.intersection(used_refs(node,definitions)):
            return True
        op=node.get('op');args=node.get('args',[])
        if op in ('and','or','not') and isinstance(args,list):
            return all(supported(arg) for arg in args)
        if op in ('eq','ne','lt','le','gt','ge') and isinstance(args,list) and len(args)==2:
            return (all(isinstance(arg,dict) and set(arg)=={'ref'}
                        and arg['ref'] in group for arg in args)
                    and args[0]['ref']!=args[1]['ref'])
        return False
    if not all(supported(predicate) for predicate in predicates):return {}
    representatives=[lower+i for i in range(width)]
    return {name:representatives for name in candidates}


def _integer_reference_range_values(fields, names, predicates, input_presence, definitions):
    """Exact local order classes across 2..3 integer Domains and literal cuts.

    Every direct integer comparison is invariant under an order-preserving
    re-ranking that fixes all integer literal constants and all Domain
    endpoints. Splitting Z at these values makes every Domain constant
    throughout each open interval. Up to N ordered representatives per
    open interval cover every weak order of N reference values in that cell.
    This is not a state-reachability, Effect, or Provider proof.
    """
    names=set(names)
    refs=sorted(name for name in names if name in fields
                and fields[name]['domain'].get('type')=='integer'
                and set(fields[name]['domain']) <= {'type','min','max'}
                and (name not in input_presence or input_presence[name]=='required'))
    if not 2 <= len(refs) <= 3:return {}
    group=set(refs)
    cuts=set()
    for name in refs:
        domain=fields[name]['domain']
        low,high=domain.get('min'),domain.get('max')
        if low is not None and type(low) is not int:return {}
        if high is not None and type(high) is not int:return {}
        if low is not None and high is not None and low>high:return {}
        if low is not None:cuts.add(low)
        if high is not None:cuts.add(high)
    saw_reference_pair=False
    def supported(node):
        nonlocal saw_reference_pair
        if not isinstance(node,dict):return False
        if not (group & used_refs(node,definitions)):return True
        op=node.get('op');args=node.get('args',[])
        if op in ('and','or','not') and isinstance(args,list):
            return all(supported(arg) for arg in args)
        if op not in ('eq','ne','lt','le','gt','ge') or not isinstance(args,list) or len(args)!=2:
            return False
        left,right=args
        # A comparison of exact integer x-y with the literal integer zero
        # depends only on the weak order of x and y. Keep Source AST intact;
        # only admit it to the existing complete rank palette.
        for difference,zero in ((left,right),(right,left)):
            if (set(zero)=={'literal'} and type(zero['literal']) is int and zero['literal']==0
                    and difference.get('op')=='sub' and len(difference.get('args',[]))==2):
                terms=difference['args']
                if all(set(term)=={'ref'} and term['ref'] in group for term in terms):
                    saw_reference_pair=True
                    return True
        if (all(isinstance(a,dict) and set(a)=={'ref'} and a['ref'] in group for a in args)
                and left['ref']!=right['ref']):
            saw_reference_pair=True
            return True
        for ref,lit in ((left,right),(right,left)):
            if (isinstance(ref,dict) and set(ref)=={'ref'} and ref['ref'] in group
                    and isinstance(lit,dict) and set(lit)=={'literal'}
                    and type(lit['literal']) is int):
                cuts.add(lit['literal'])
                return True
        return False
    if not all(supported(predicate) for predicate in predicates) or not saw_reference_pair:return {}
    ordered_cuts=sorted(cuts)
    values=[]
    n=len(refs)
    if not ordered_cuts:
        values=list(range(n))
    else:
        for index,cut in enumerate(ordered_cuts):
            if index==0:
                values.extend(range(cut-n,cut))
            else:
                start=ordered_cuts[index-1]+1
                values.extend(range(start,min(cut,start+n)))
            values.append(cut)
        values.extend(range(ordered_cuts[-1]+1,ordered_cuts[-1]+n+1))
    result={}
    for name in refs:
        domain=fields[name]['domain']
        low,high=domain.get('min'),domain.get('max')
        admissible=[v for v in values
                    if (low is None or v>=low) and (high is None or v<=high)]
        if not admissible:return {}
        result[name]=admissible
    return result

def _real_reference_range_values(fields, names, predicates, input_presence, definitions):
    """Local real weak-order classes for 2..3 direct required references.

    Fix every literal and Domain endpoint, then cover all relative orderings
    within each open cell by N distinct representable values. Failure to
    construct such witnesses stays unproved; no arithmetic or typed equality.
    """
    from fractions import Fraction
    import math
    refs=sorted(name for name in names if name in fields
                and fields[name]['domain'].get('type')=='real'
                and (name not in input_presence or input_presence[name]=='required'))
    if not 2<=len(refs)<=3:return {}
    group=set(refs);cuts=set();coupled=False
    def number(x):return type(x) is int or type(x) is float and math.isfinite(x)
    domains={name:fields[name]['domain'] for name in refs}
    for domain in domains.values():
        for value in (domain.get('min'),domain.get('max')):
            if value is None:continue
            if not number(value):return {}
            cuts.add(Fraction(value))
    def supported(node):
        nonlocal coupled
        if not isinstance(node,dict) or node.get('op')=='call':return False
        if not group.intersection(used_refs(node,definitions)):return True
        op,args=node.get('op'),node.get('args',[])
        if op in ('and','or','not'):return all(supported(a) for a in args)
        if op not in ('lt','le','gt','ge') or len(args)!=2:return False
        if all(set(a)=={'ref'} and a['ref'] in group for a in args):
            coupled |= args[0]['ref']!=args[1]['ref']
            return True
        for a,b in (args,args[::-1]):
            if set(a)=={'ref'} and a['ref'] in group and set(b)=={'literal'} and number(b['literal']):
                cuts.add(Fraction(b['literal']));return True
        return False
    if not all(supported(p) for p in predicates) or not coupled:return {}
    n=len(refs);points=sorted(cuts);values=[]
    if not points:values=list(range(n))
    else:
        if any(d.get('min') is None for d in domains.values()):
            values.extend(range(math.floor(points[0])-n,math.floor(points[0])))
        for i,point in enumerate(points):
            values.append(int(point) if point.denominator==1 else float(point))
            if i+1==len(points):continue
            right=points[i+1]
            if not any((d.get('min') is None or Fraction(d['min'])<=point)
                       and (d.get('max') is None or Fraction(d['max'])>=right) for d in domains.values()):continue
            start=math.floor(point)+1
            if start+n-1<right:cell=list(range(start,start+n))
            else:
                try:cell=[float((point*(n+1-k)+right*k)/(n+1)) for k in range(1,n+1)]
                except OverflowError:return {}
                if not all(math.isfinite(x) for x in cell):return {}
                if not point<Fraction(cell[0]) or not Fraction(cell[-1])<right or any(a>=b for a,b in zip(cell,cell[1:])):return {}
            values.extend(cell)
        if any(d.get('max') is None for d in domains.values()):
            start=math.ceil(points[-1])+1;values.extend(range(start,start+n))
    result={name:[v for v in values if typed.contains(domain,v)] for name,domain in domains.items()}
    return result if all(result.values()) else {}


def _has_pair_order_comparison(node):
    """Ordering labels cannot be confused with equality-only receipts."""
    if not isinstance(node,dict):return False
    return (node.get('op') in ('lt','le','gt','ge')
            or any(_has_pair_order_comparison(x) for x in node.get('args',[])))


def _record_projection_values(fields,names,predicates,presence,definitions,member_exprs=(),*,guard_only=False):
    """Exact Cartesian cells of projected scalar members; reassemble wire record.

    Temporary analysis IDs never escape into the Model or vector payload.
    A whole-record read or unknown relation disables this proof fragment.
    """
    parents=set().union(*(_member_parents(p) for p in [*predicates,*member_exprs]))
    if not parents:return {}
    if not parents<=set(names):return {}
    flat={name:fields[name] for name in names if name not in parents}
    flat_presence={n:presence[n] for n in flat if n in presence}
    groups={};keys={};presence_pairs=set()
    def collect_presence(node):
        args=node.get('args',[])
        if node.get('op') in ('is-missing','is-undefined','is-present') and len(args)==1 and args[0].get('op')=='record-get':
            if _direct_presence_member(args[0],fields) is None:raise Blocked('unresolved direct member Presence')
            a,b=args[0]['args'];presence_pairs.add((a['ref'],b['literal']))
        else:
            for child in args:collect_presence(child)
    try:
        for predicate in predicates:collect_presence(predicate)
    except Blocked:return {}
    for parent in sorted(parents):
        if presence.get(parent)!='required':return {}
        shape=_record_shape(fields[parent]['domain'])
        if shape is None:return {}
        groups[parent]=[]
        for member in shape['fields']:
            mid=member['id'];key='@member:'+parent+':'+mid
            if key in flat or key in fields:return {}
            pr=member['presence']
            if pr in ('optional','absent') and (parent,mid) not in presence_pairs:
                continue
            if pr not in ('required','optional','absent'):return {}
            d=member['domain']
            while d.get('type')=='reference' and d.get('resolved'):d=d['of']
            if d.get('type') not in ('boolean','integer','real','rational','string','enum','sequence','record') and not (guard_only and d.get('type') in ('json','instant')) and (parent,mid) not in presence_pairs:return {}
            keys[parent,mid]=key;groups[parent].append((mid,key))
            flat[key]={'id':key,'domain':d,'role':'input','presence':pr}
            flat_presence[key]=pr
    def rewrite(node):
        args=node.get('args',[])
        if node.get('op') in ('is-missing','is-undefined','is-present') and len(args)==1 and args[0].get('op')=='record-get':
            a,b=args[0]['args']
            if (a['ref'],b['literal']) not in presence_pairs:raise Blocked('unresolved member Presence')
            return {**node,'args':[{'ref':keys[a['ref'],b['literal']]}]}
        if node.get('op')=='member' or node.get('op')=='record-get':
            if node.get('op')=='record-get' and _direct_presence_member(node,fields) is None:
                raise Blocked('not a direct member projection')
            parent,mid=node['args'][0]['ref'],node['args'][1]['literal']
            if (parent,mid) not in keys:raise Blocked('projection not in declared member scope')
            return {'ref':keys[parent,mid]}
        if node.get('ref') in parents or node.get('op')=='call':raise Blocked('whole record or opaque call in projection partition')
        return ({**node,'args':[rewrite(a) for a in node['args']]} if 'args' in node else node)
    try:clauses=[rewrite(p) for p in predicates]
    except Blocked:return {}
    used=set().union(*(used_refs(p,definitions) for p in clauses)) if clauses else set()
    if not used<=set(flat):return {}
    integer_pair=_integer_reference_equality_values(flat,used,clauses,flat_presence,definitions)
    integer_range={} if integer_pair else _integer_reference_range_values(flat,used,clauses,flat_presence,definitions)
    strings={n for n in used if flat[n]['domain']=={'type':'string'} and flat_presence.get(n,'required')=='required'}
    string_values={}
    if 2<=len(strings)<=5:
        constants=set();pair=False
        def string_clause(n):
            nonlocal pair
            if not strings.intersection(used_refs(n,definitions)):return True
            args=n.get('args',[])
            if n.get('op') in ('and','or','not'):return all(string_clause(a) for a in args)
            if n.get('op') not in ('eq','ne') or len(args)!=2:return False
            if all(set(a)=={'ref'} and a['ref'] in strings for a in args):pair=True;return True
            for a,b in (args,args[::-1]):
                if set(a)=={'ref'} and a['ref'] in strings and set(b)=={'literal'} and type(b['literal']) is str:
                    constants.add(b['literal']);return True
            return False
        if all(string_clause(c) for c in clauses) and pair:
            fresh=[];candidate=''
            while len(fresh)<len(strings):
                if candidate not in constants:fresh.append(candidate)
                candidate+='\x00'
            string_values={n:[*sorted(constants),*fresh] for n in strings}
    values={}
    for name,field in flat.items():
        domain=field['domain'];pr=flat_presence.get(name,'required')
        candidates=integer_range.get(name) or integer_pair.get(name) or string_values.get(name)
        # Presence-only coordinates have one concrete witness per Presence
        # state; no claim is made about their present value equivalence.
        presence_only=(name in {keys[p] for p in presence_pairs} and
                       not any(_guard_reads_value_before_presence(p,name) for p in clauses))
        if presence_only:
            if pr=='absent':candidates=[typed.MISSING]
            else:
                from catlib.semantic_structural_copy import _example
                try:
                    d=domain
                    witness=(d.get('min',d.get('max',0)) if d.get('type')=='real' else
                             [] if d.get('type')=='bytes' else _example(d,empty=True))
                    if not typed.contains(d,witness):return {}
                    candidates=[typed.MISSING,witness] if pr=='optional' else [witness]
                except (ValueError,TypeError,KeyError,IndexError,RecursionError):return {}
        if candidates is None:
            candidates=_presence_cases(domain,pr) if name in flat_presence else typed.finite_values(domain)
        if candidates is None and name not in used and pr=='optional':candidates=[typed.MISSING]
        if candidates is None and pr=='required' and domain.get('type')=='record' and name not in used:
            # An unread sibling is a concrete legal value, never a truth-class
            # abstraction of a nested record that the Guard actually reads.
            from catlib.semantic_structural_copy import _example
            try:
                example=_example(domain,empty=True)
                if typed.contains(domain,example):candidates=[example]
            except (ValueError,TypeError,KeyError,IndexError,RecursionError):pass
        if candidates is None and pr=='required' and domain.get('type')=='sequence':
            candidates=semantic_interval_partition.sequence_length_values(domain,name,clauses) if name in used else [[]]
            if candidates is None:
                exact_indices={n:flat[n]['domain'] for n in used if flat_presence.get(n,'required')=='required'
                               and n not in integer_pair and n not in integer_range}
                candidates=semantic_interval_partition.sequence_index_length_values(domain,name,clauses,exact_indices)
        if guard_only and candidates is None and name not in used and pr=='required':
            # Whole-record reads/calls have already been rejected. These
            # representatives witness nonempty unread sibling Domains only.
            if domain.get('type')=='json':candidates=[{} if domain['root']=='object' else None]
            elif domain.get('type')=='instant':candidates=[json_time.decode_offset_datetime('1970-01-01T00:00:00Z')]
        if candidates is None and pr=='optional' and name in {keys[p] for p in presence_pairs}:
            # The present-value partition ignores only Presence predicates on
            # this exact coordinate. Reassemble missing separately and evaluate
            # the unchanged Source AST, including ordered short circuit reads.
            def present_clause(node):
                if node.get('op') in ('is-present','is-missing','is-undefined') and node.get('args')==[{'ref':name}]:
                    return {'literal':node['op']=='is-present'}
                return {**node,'args':[present_clause(c) for c in node['args']]} if 'args' in node else node
            present_clauses=[present_clause(c) for c in clauses]
            present=semantic_interval_partition.real_partition_values(domain,name,present_clauses)
            if present is not None and guard_only:
                # Exact real cells may split equality boundaries even when
                # the actual strict/non-strict predicates agree. Keep one
                # representative of each observed unary atom profile.
                def atoms(node):
                    if node.get('op') in ('and','or','not'):
                        return [a for child in node['args'] for a in atoms(child)]
                    return [node] if name in used_refs(node,definitions) else []
                tests=[a for clause in present_clauses for a in atoms(clause)]
                distinct={}
                for value in present:
                    signature=tuple(eval_expr(a,{name:value},definitions) for a in tests)
                    distinct.setdefault(signature,value)
                present=list(distinct.values())
            if present is None:
                present=semantic_string_partition.single_radix_partition_values(domain,name,present_clauses)
            if present is not None:candidates=[typed.MISSING,*present]
        if candidates is None and pr=='required':
            for solver in (semantic_interval_partition.integer_partition_values,semantic_string_partition.string_partition_values,semantic_interval_partition.real_partition_values,semantic_interval_partition.rational_partition_values):
                candidates=solver(domain,name,clauses,allow_unused=name not in used)
                if candidates is not None:break
        if candidates is None or not candidates:return {}
        # All unobserved variables are irrelevant to this Guard relation;
        # choose one valid witness, not a sampled truth cell.
        values[name]=candidates if name in used else candidates[:1]
    result={n:values[n] for n in names if n not in parents}
    for parent,members in groups.items():
        dims=[values[key] for _,key in members]
        if __import__('math').prod(map(len,dims))>65536:return {}
        result[parent]=[{mid:v for (mid,_),v in zip(members,cell) if v is not typed.MISSING}
                        for cell in itertools.product(*dims)]
        if not all(typed.contains(fields[parent]['domain'],value) for value in result[parent]):return {}
    return result


def _presence_cases(domain,presence,max_values=65536):
    """Exact PI input-state enumeration, not a fabricated ordinary value."""
    require(presence in ('required','optional','absent','undefined'),'invalid input Presence')
    if presence=='absent':return [typed.MISSING]
    if presence=='undefined':return [typed.UNDEFINED]
    values=typed.finite_values(domain,max_values)
    if values is None:return None
    return ([typed.MISSING,*values] if presence=='optional' else values)


def _guard_invariant_exprs(proofs):
    """Only opt-in certificates may restrict the finite Guard universe."""
    return {p['rule_id']:parse_expr_text(p['scope'][len('initial-state-relation '):])
            for p in proofs if p.get('requirement')=='@cat:finite-state-guard-invariant/v1'
            and p.get('status')=='passed' and p.get('scope','').startswith('initial-state-relation ')}


def _proved_guard_invariants(documents, fields, process, rules, checks, confirmed):
    if not confirmed:return {}
    proved={}
    for doc in documents:
        if doc['process']!=process or doc['kind']!='domain-spec' or not doc['scope_verified']:continue
        for rule in doc['rules']:
            scope=rule.get('condition','')
            if (rule.get('requirement')!='@cat:finite-state-guard-invariant/v1'
                    or rule.get('verification_contract')!='cat:intrinsic-model/v1'
                    or not scope.startswith('initial-state-relation ')):continue
            try:
                expr=parse_expr_text(scope[len('initial-state-relation '):])
                refs=sorted(used_refs(expr,{}))
                if not refs or any(fields.get(r,{}).get('role')!='state' for r in refs):continue
                if inspect_expr(expr,fields,{})!='boolean':continue
                dims=[typed.finite_values(fields[r]['domain']) for r in refs]
                if any(not d for d in dims) or __import__('math').prod(map(len,dims))>4096:continue
                states=[dict(zip(refs,v)) for v in itertools.product(*dims)]
                valid=[env for env in states if eval_expr(expr,env,{}) is True]
                if not valid:continue
                preserves=True
                for row in rules:
                    for n,out in enumerate(row['allowed'],1):
                        writes=[(i,w) for i,w in enumerate(out['write'],1) if w['target'] in refs]
                        if any(used_refs(w['expr'],{})-set(refs) or checks.get(
                            f"{row['source_artifact']}#{row['id']}:{n}:{i}:{w['target']}",{}).get('result')!='proved'
                            for i,w in writes):preserves=False;break
                        for env in valid:
                            after={**env,**{w['target']:eval_expr(w['expr'],env,{}) for _,w in writes}}
                            if eval_expr(expr,after,{}) is not True:preserves=False;break
                        if not preserves:break
                    if not preserves:break
                if preserves:proved[rule['id']]=expr
            except (Blocked,KeyError,TypeError,ValueError,ArithmeticError):continue
    return proved


def _inspect_tagged_pi_result_constraint(expr, fields, operations, overrides, definitions):
    """Type-check a provided Union predicate, not a Guard or result proof.

    The admitted short-circuit form is tag != literal OR predicate. Every
    variant must declare a distinct required singleton string enum tag. Only
    the selected variant reads the right operand. Keep the original AST and
    all result obligations; a typed predicate does not prove every Effect.
    """
    if expr.get('op')!='or' or len(expr.get('args',[]))!=2:return False
    selector,body=expr['args']
    if selector.get('op')!='ne' or len(selector.get('args',[]))!=2:return False
    tag,literal=selector['args']
    if set(tag)=={'literal'}:tag,literal=literal,tag
    if tag.get('op')!='record-get' or len(tag.get('args',[]))!=2:return False
    ref,key=tag['args']
    if set(ref)!={'ref'} or set(key)!={'literal'} or type(key['literal']) is not str:return False
    if set(literal)!={'literal'} or type(literal['literal']) is not str:return False
    field=fields.get(ref['ref'],{})
    if field.get('role')!='output':return False
    domain=field.get('domain',{})
    while domain.get('type')=='reference' and domain.get('resolved'):domain=domain['of']
    if domain.get('type')!='union':return False
    require(used_refs(expr,definitions)=={ref['ref']},'tagged PI result constraint must reference its own output only')
    providers=[op for op in operations if op['direction']=='provide']
    require(providers and all(op.get('trigger') for op in providers),
            'tagged PI result constraint requires explicit provide Operations')
    require(all(_presence_for_field(field,op,overrides)=='required' for op in providers),
            'tagged PI result constraint requires result Presence required on every provide Operation')
    tags={}
    for variant in domain['variants']:
        shape=_record_shape(variant)
        require(shape is not None,'tagged PI result constraint requires resolved record variants')
        members=[m for m in shape['fields'] if m['id']==key['literal']]
        require(len(members)==1 and members[0]['presence']=='required','tagged PI result constraint requires required tag in all variants')
        d=members[0]['domain']
        while d.get('type')=='reference' and d.get('resolved'):d=d['of']
        values=d.get('values',[])
        require(d.get('type')=='enum' and len(values)==1 and type(values[0]) is str and values[0] not in tags,
                'tagged PI result constraint requires distinct singleton string enum tags')
        tags[values[0]]=shape
    require(literal['literal'] in tags,'tagged PI result constraint selects undeclared variant')
    # Only the type inspection uses this scope. No output is available to a
    # TCE Guard, no original field or Domain is narrowed, and no proof is made.
    scope={ref['ref']:{**field,'domain':tags[literal['literal']],'presence':'required','_pi_result_type_scope':True}}
    require(inspect_expr(body,scope,definitions)=='boolean','tagged PI result constraint body must be boolean')
    return True


def _prove_tagged_pi_result_constraint(item,fields,operations,overrides,rules,definitions,effect_checks,explicit_frames):
    """Prove each Outcome at its actual provided result cut, not at acceptance."""
    from catlib import semantic_result_pi as result_pi
    from catlib import semantic_radix as radix
    predicate=item['expr'];owner=item['source_pi']
    owned={k:f for k,f in fields.items() if f.get('source_pi')==owner}
    ops=[op for op in operations if op['source_pi']==owner]
    from catlib.output_frame_contract import provided_operation_at_outcome
    if item['reason']!='non-input result relation':return False
    if not _inspect_tagged_pi_result_constraint(predicate,owned,ops,overrides,definitions):return False
    ref=result_pi.selector(predicate)[0]
    proved=set()
    for rule in rules:
        trigger=rule['trigger']
        for n,outcome in enumerate(rule['allowed'],1):
            matches=[(k,w) for k,w in enumerate(outcome['write'],1) if w['target']==ref]
            try:operation=provided_operation_at_outcome(owner,explicit_frames,ops,trigger,rule['id'],n)
            except ValueError:return False
            if operation is None:
                if matches:return False
                continue
            if len(matches)!=1:return False
            accepted=[o for o in operations if o['direction']=='accept' and o.get('trigger')==trigger]
            if len(accepted)>1:return False
            bindings=_input_operation_bindings(operations,trigger)
            scoped={k:({**f,'presence':_trigger_input_presence(f,bindings,overrides)} if f['role']=='input' else f)
                    for k,f in fields.items()}
            scoped=_guarded_effect_fields(scoped,rule['when'])
            proved.add(operation['id'])
            k,write=matches[0]
            ident=f"{rule['source_artifact']}#{rule['id']}:{n}:{k}:{ref}"
            if effect_checks.get(ident,{}).get('result')!='proved':return False
            atoms=result_pi.atoms(predicate,write['expr'])
            if atoms is None:return False
            for kind,term,*params in atoms:
                if kind=='numeric':
                    d=_bounded_numeric_domain(term,scoped,rule['when'])
                    if not result_pi.numeric_inclusion(d,*params):return False
                elif kind=='radix':
                    profile=params[0]
                    if set(term)=={'literal'}:
                        if not radix.matches(profile,term['literal']):return False
                    elif not (result_pi.encoded_grammar_inclusion(term,profile)
                              and _radix_domain(term,scoped,rule['when'],prove=True)=={'type':'string'}):return False
                else:return False
    return proved=={op['id'] for op in ops if op['direction']=='provide'}


def _active_pi_constraints(model, trigger):
    """Constraints on a PI are obligations only at that PI's accepted operation.

    Legacy models without source scopes retain the original single-boundary
    behavior. The scope inventory is preserved separately from its expressions
    so no generated guard may borrow another PI's input state.
    """
    scopes = model.get('pi_constraint_scopes')
    if scopes is None:
        return model.get('pi_constraints', [])
    return [item['expr'] for item in scopes if trigger in item['triggers']]


def _presence_accepted_operation(operations,trigger):
    matches=[op for op in operations if op['direction']=='accept' and op.get('trigger')==trigger]
    if len(matches)>1:
        return None,'ambiguous accepted PI operations for Presence closure'
    return (matches[0] if matches else None),None


def _input_operation_bindings(operations, trigger):
    """Local trigger readability only; does not prove peer/caller correlation.

    A provided PI's receive field is a reply, not a new external Trigger.
    It may be read by the caller's TCE only when a provided Operation has
    explicitly named that caller Trigger. An unspecified provide Trigger does
    not grant blanket permission, and ambiguous providers grant none.
    """
    matches=[op for op in operations if op['direction']=='accept'
             and op.get('trigger')==trigger]
    if len(matches)>1:
        return {}  # Existing ambiguous-accept proof remains unproven.
    bindings={op['source_pi']:op for op in matches}
    provided={}
    for op in operations:
        if op['direction']=='provide' and op.get('trigger')==trigger:
            provided.setdefault(op['source_pi'],[]).append(op)
    for owner,items in provided.items():
        if owner not in bindings and len(items)==1:
            bindings[owner]=items[0]
    return bindings


def _trigger_input_presence(field, bindings, overrides):
    return _presence_for_field(field,bindings.get(field.get('source_pi')),overrides)


def _presence_for_field(field,operation,overrides):
    result=field.get('presence','required')
    if operation is not None and operation['source_pi']==field.get('source_pi'):
        entries=[x for x in overrides if x['operation']==operation['id'] and x['field']==field['id']]
        require(len(entries)<=1,'duplicate operation Presence override')
        if entries:result=entries[0]['presence']
    return result


def _nonrequired_output_ids(fields,overrides):
    return {f['id'] for f in fields.values()
            if f['role']=='output' and f.get('presence','required')!='required'} | {
        item['field'] for item in overrides
        if fields[item['field']]['role']=='output' and item['presence']!='required'}


def _provided_output_frames(fields,operations,overrides,trigger):
    """Resolve fresh result frames by PI, not by a global provider count.

    Multiple frames require explicit Trigger bindings and distinct owners.
    The legacy singular unscoped operation is retained; no ordering or
    transport protocol is inferred from the frame map.
    """
    special=_nonrequired_output_ids(fields,overrides)
    declared=any(fields[item['field']]['role']=='output' for item in overrides)
    if not special and not declared:
        return None
    candidates=[op for op in operations if op['direction']=='provide'
                and (op.get('trigger') is None or op['trigger']==trigger)]
    frames={op['source_pi']:op for op in candidates}
    if not candidates:
        # An explicitly Trigger-bound provider inventory can be inactive.
        # Do not infer an empty frame for legacy/undeclared output owners.
        owners={f['source_pi'] for f in fields.values() if f['role']=='output'}
        scoped={op['source_pi'] for op in operations if op['direction']=='provide'
                and op.get('trigger') is not None}
        return {} if owners and owners<=scoped else None
    if len(frames)!=len(candidates):
        return None
    if len(candidates)>1 and any(op.get('trigger')!=trigger for op in candidates):
        return None
    # Overrides of explicitly distinct response Triggers belong to those
    # fresh frames. A declared absent send field on an explicit accept
    # operation belongs to the request, not the later result frame.
    # Other accept overrides and ambiguous/unscoped operations remain unproved.
    for item in overrides:
        field=fields[item['field']]
        operation=frames.get(field.get('source_pi'))
        if field['role']!='output' or operation is None or item['operation']==operation['id']:
            continue
        other=[op for op in operations if op['id']==item['operation']
               and op['source_pi']==operation['source_pi']]
        if len(other)==1 and (other[0]['direction']=='accept'
                and other[0].get('trigger') is not None and item['presence']=='absent'):
            continue
        if (len(other)!=1 or other[0]['direction']!='provide'
                or other[0].get('trigger') in (None,trigger)):
            return None
    return frames


def _unproved_output_presence(fields,operations,overrides,rules,triggers,explicit_frames=()):
    """Audit required output emission independently of nonrequired fields.

    No provide operation is needed for the legacy direct TCE output frame,
    but a nonrequired field still needs its explicit operation Presence.
    """
    if explicit_frames:
        from catlib.output_frame_contract import active_frames, declared_owners
        owners=declared_owners(explicit_frames)
        # Reuse legacy audit on the remaining owners, with no foreign writes.
        remaining={k:f for k,f in fields.items() if f.get('source_pi') not in owners}
        legacy_rules=[{**rule,'allowed':[{**out,'write':[w for w in out['write'] if w['target'] in remaining]}
                                      for out in rule['allowed']]} for rule in rules]
        errors=_unproved_output_presence(remaining,[op for op in operations if op['source_pi'] not in owners],
            [ov for ov in overrides if ov['field'] in remaining],legacy_rules,triggers)
        owned=[f for f in fields.values() if f['role']=='output' and f.get('source_pi') in owners]
        for rule in rules:
            for n,outcome in enumerate(rule['allowed'],1):
                active=active_frames(explicit_frames,operations,rule['trigger'],rule['id'],n)
                emitted={w['target'] for w in outcome['write']}
                for field in owned:
                    op=active.get(field['source_pi'])
                    presence=_presence_for_field(field,op,overrides) if op is not None else 'absent'
                    if presence=='undefined' or (presence=='required' and field['id'] not in emitted) or (presence=='absent' and field['id'] in emitted):
                        errors.add(field['id'])
        return errors
    special=_nonrequired_output_ids(fields,overrides)
    outputs=[f for f in fields.values() if f['role']=='output']
    errors=set()
    covered_owners=set()
    for trigger in triggers:
        frames=_provided_output_frames(fields,operations,overrides,trigger)
        if frames is not None:
            covered_owners.update(frames)
        if frames is None:
            errors.update(special)
            scoped_outputs=outputs
        else:
            scoped_outputs=[f for f in outputs
                            if f['source_pi'] in frames]
        scoped_ids={f['id'] for f in scoped_outputs}
        for rule in (r for r in rules if r['trigger']==trigger):
            for outcome in rule['allowed']:
                emitted={w['target'] for w in outcome['write']}
                if frames is not None:
                    # An unrelated PI may not silently be declared emitted
                    # under a selected provider for this trigger.
                    errors.update(emitted & ({f['id'] for f in outputs}-scoped_ids))
                for field in scoped_outputs:
                    name=field['id']
                    presence=(_presence_for_field(field,frames[field['source_pi']],overrides)
                              if frames is not None else field.get('presence','required'))
                    if (presence=='undefined'
                            or (presence=='required' and name not in emitted)
                            or (presence=='absent' and name in emitted)):
                        errors.add(name)
    errors.update(f['id'] for f in outputs if f['id'] in special
                  and f['source_pi'] not in covered_owners)
    return errors


def _large_finite_predicate_cache(ordered, dimensions, predicates, definitions):
    """Bounded exact factorization; retain native ordered evaluation semantics.

    Keys are axis indices, not serialized values. Only dependencies identified
    by the full AST (including called definitions) enter each cache. Full
    Cartesian traversal is still exact; the expensive evaluator is memoized.
    """
    import math
    from operator import itemgetter
    product=math.prod(map(len,dimensions))
    if product>2_000_000 or product*len(predicates)>64_000_000:return None
    if any(any(v is _PRESENT_GUARD_VALUE for v in dim) for dim in dimensions):return None
    budget=0;lookups=0
    def plan(expr):
        nonlocal budget,lookups
        refs=used_refs(expr,definitions)
        if not refs<=set(ordered):raise ValueError('unknown predicate dependency')
        axes=tuple(i for i,n in enumerate(ordered) if n in refs)
        cells=math.prod(len(dimensions[i]) for i in axes)
        if cells>65536:
            # Split only a typed boolean connective. Retain source ordering
            # and short-circuit semantics; never evaluate an unreachable read.
            op=expr.get('op')
            if op not in ('and','or','not'):raise ValueError('large atomic predicate')
            children=[plan(child) for child in expr['args']]
            def evaluate(row):
                for child in children:
                    value=child(row)
                    require(type(value) is bool,op+' requires boolean')
                    if op=='not':return not value
                    if op=='and' and not value:return False
                    if op=='or' and value:return True
                return op=='and'
            return evaluate
        budget+=cells;lookups+=1
        if budget>1_000_000 or product*lookups>64_000_000:
            raise ValueError('predicate proof budget exceeded')
        cache={}
        get=itemgetter(*axes) if len(axes)>1 else (lambda row:(row[axes[0]],)) if axes else (lambda row:())
        def evaluate(row):
            key=get(row)
            if key not in cache:
                env={ordered[i]:dimensions[i][j] for i,j in zip(axes,key)}
                cache[key]=eval_expr(expr,env,definitions)
            return cache[key]
        return evaluate
    try:return [plan(expr) for expr in predicates]
    except ValueError:return None


def _debug_presence_env(env):
    def transport(value):
        if type(value) is Fraction:return typed.encode_rational(value)
        if type(value) is json_time.InstantValue:return json_time.encode_instant_transport(value)
        if isinstance(value,dict):return {k:transport(v) for k,v in value.items()}
        if isinstance(value,list):return [transport(v) for v in value]
        return value
    return {key:({'$cat_presence':'missing'} if value is typed.MISSING else
                 {'$cat_presence':'undefined'} if value is typed.UNDEFINED else
                 {'$cat_presence':'present'} if value is _PRESENT_GUARD_VALUE else transport(value))
            for key,value in env.items()}


class _Sources(NamedTuple):
    process_meta: dict
    process: dict
    pi_docs: list
    tce_docs: list
    domain_meta: dict | None
    domain: dict | None
    rule_docs: list
    files: list
    contract: str
    type_definitions: list
    resolve_domain: Callable


class _Interface(NamedTuple):
    fields: dict
    pi_fields: dict
    constraints: list
    constraint_sources: list
    operations: list
    presence: list
    unresolved: list


class _Bindings(NamedTuple):
    definitions: dict
    scopes: list
    unbound: list


class _Proofs(NamedTuple):
    effects: dict
    invariants: dict
    observations: dict
    frames: list
    unbound: list
    intrinsic: list


class _Coverage(NamedTuple):
    checks: dict
    presence_unproven: list
    proved: bool


def _resolve_source_types(rule_docs):
    try:
        type_registry=named_types.registry(rule_docs)
        resolved_type_definitions=named_types.resolved_definitions(type_registry)
    except (named_types.NamedTypeError,typed.DomainError) as exc:raise Blocked(str(exc)) from exc
    def resolve_domain_types(domain):
        try:return named_types.resolve(domain,type_registry)
        except (named_types.NamedTypeError,typed.DomainError) as exc:raise Blocked(str(exc)) from exc
    return resolved_type_definitions, resolve_domain_types


def _read_sources(process_path, pi_path, tce_path, domain_path, allow_draft, common_rules, domain_specs):
    pf,p=read_artifact(process_path,'process',allow_draft)
    rule_paths=[*common_rules,*domain_specs]
    try:rule_docs=semantic_rules.load_many(rule_paths,p['process'],allow_draft)
    except semantic_rules.RuleError as exc:raise Blocked(str(exc)) from exc
    type_definitions, resolve_domain = _resolve_source_types(rule_docs)
    pi_paths=list(pi_path) if isinstance(pi_path,(list,tuple)) else [pi_path]
    require(bool(pi_paths),'at least one PI required')
    pi_docs=[]
    for path in pi_paths:
        pif,pi_item=read_artifact(path,'pi',allow_draft)
        pi_docs.append((path,pif,pi_item))
    tce_paths=list(tce_path) if isinstance(tce_path,(list,tuple)) else [tce_path]
    require(tce_paths,'at least one TCE artifact required')
    tce_docs=[]
    for path in tce_paths:
        tf,tce=read_artifact(path,'tce',allow_draft)
        tce_docs.append((path,tf,tce))
    dfile,domain=(read_artifact(domain_path,'domain-rule',allow_draft) if domain_path else (None,None))
    files=[(process_path,pf),*[(path,fm) for path,fm,_ in pi_docs],*[(path,fm) for path,fm,_ in tce_docs]]
    if dfile:files.append((domain_path,dfile))
    for path, doc in zip(rule_paths,rule_docs):
        files.append((path,{'id':doc['id'],'kind':doc['kind'],'status':doc['status'],
                            'semantic_contract':'markdown-v2'}))
    contracts={fm.get('semantic_contract') for _,fm in files}
    require(len(contracts)==1,'all compiled CAT artifacts must use the same semantic_contract')
    contract=next(iter(contracts))
    semantics=[p,*[a for _,_,a in pi_docs],*[tce for _,_,tce in tce_docs]]
    require(len({a['process'] for a in semantics})==1,'different Process IDs in artifacts')
    if domain and domain['process']!=p['process']:
        require(p['process'].startswith(domain['process']+'.'),
                'DomainRule scope is not an ancestor of the assembled Process')
        require(p['process'] in dfile.get('refs',[]),
                'shared DomainRule must explicitly reference the assembled Process')
    for _,item_fm,_ in pi_docs:
        require(pf['id'] in item_fm['refs'] or item_fm['id'] in p.get('interfaces',[]),
                'missing Process→PI reference: '+item_fm['id'])
    for _,tce_fm,_ in tce_docs:
        require(any(pi_fm['id'] in tce_fm['refs'] for _,pi_fm,_ in pi_docs),
                'missing assembled PI→TCE reference: '+tce_fm['id'])
    if domain:
        require(any(dfile['id'] in tce_fm['refs'] for _,tce_fm,_ in tce_docs),
                'DomainRule artifact not referenced by any TCE')
    return _Sources(pf, p, pi_docs, tce_docs, dfile, domain, rule_docs, files, contract,
                    type_definitions, resolve_domain)


def _assemble_interface(src):
    p, contract, pi_docs = src.process, src.contract, src.pi_docs
    resolve_domain_types = src.resolve_domain
    unresolved_interfaces = []
    process_optional=['interfaces','state_fields','observations','actions'] if contract=='markdown-v2' else []
    check_keys(p,['schema','kind','process','triggers','closed_world'],process_optional,where='Process')
    require(type(p['closed_world']) is bool,'Process closed_world must be boolean')
    require(isinstance(p['triggers'],list) and p['triggers'],'Process triggers required')
    for t in p['triggers']:
        check_keys(t,['id','origin'],where='Trigger');semantic_ident(t['id'],'Trigger');require(isinstance(t['origin'],str) and t['origin'],'Trigger origin required')
    unique([t['id'] for t in p['triggers']],'Triggers')

    fields={}
    pi_fields={}
    constraints=[]
    pi_constraint_sources=[]
    pi_operations=[]
    operation_presence=[]
    for _,pif,pi in pi_docs:
        if contract=='markdown-v2':
            require(pif['id'] in p.get('interfaces',[]),'Process Interfaces must reference loaded PI '+pif['id'])
            check_keys(pi,['schema','kind','process','boundary','fields','operations'],
                       ['constraints','operation_presence','output_frames'],where='PI')
            check_keys(pi['boundary'],['peer','direction'],['peers'],where='PI boundary')
            require(all(x==peer_binding.ORIGIN or peer_binding.concrete_process_id(x) for x in pi['boundary'].get('peers',[pi['boundary']['peer']])),
                    'PI peer process must use stable Process IDs')
            require(pi['boundary']['direction'] in ('receive','send','bidirectional'),'PI boundary direction invalid')
            peers=pi['boundary'].get('peers',[pi['boundary']['peer']])
            require(bool(peers) and len(peers)==len(set(peers)) and pi['boundary']['peer']==peers[0],
                    'PI boundary peers must be nonempty, unique and agree with primary peer')
            require(isinstance(pi['operations'],list),'PI operations must be array')
            for op in pi['operations']:
                check_keys(op,['id','direction','trigger'],['peer'],where='PI operation')
                semantic_ident(op['id'],'PI operation ID')
                require(op['direction'] in ('accept','provide'),'PI operation direction invalid')
                if 'peer' in op:
                    require(isinstance(op['peer'],str) and (op['peer']==peer_binding.ORIGIN or op['peer'] in peers),
                            'PI operation peer must match a declared boundary peer')
                else:
                    require(len(peers)==1,'PI operation peer required for multi-peer boundary')
                if op['direction']=='accept':
                    require(op['trigger'] in {t['id'] for t in p['triggers']},'accepted PI operation must reference Process trigger')
                elif op['trigger'] is not None:
                    require(op['trigger'] in {t['id'] for t in p['triggers']},'PI operation trigger undeclared')
            pi_operations.extend(dict(op, source_pi=pif['id']) for op in pi['operations'])
            known_ops={op['id'] for op in pi['operations']}
            known_fields={f['id'] for f in pi['fields']}
            for entry in pi.get('operation_presence',[]):
                check_keys(entry,['operation','field','presence'],where='Operation presence')
                require(entry['operation'] in known_ops,'presence references operation outside owning PI')
                require(entry['field'] in known_fields,'presence references field outside owning PI')
                require(entry['presence'] in ('required','optional','absent','undefined'),
                        'invalid operation presence')
                operation_presence.append(dict(entry,source_pi=pif['id']))
        else:
            check_keys(pi,['schema','kind','process','fields'],['constraints'],where='PI')
        require(isinstance(pi['fields'],list) and pi['fields'],'PI fields required')
        for field in pi['fields']:
            if contract=='markdown-v2':
                check_keys(field,['id','role','direction','presence','domain'],['definition_reason'],where='PI field')
                if 'definition_reason' in field:
                    require(isinstance(field['definition_reason'],str) and bool(field['definition_reason'].strip()),'PI definition reason must be nonempty text')
                require(field['role'] in ('input','output'),'PI field role invalid')
                require(field['direction'] in ('receive','send'),'PI field direction invalid')
                require(field['presence'] in ('required','optional','absent','undefined'),'PI field presence invalid')
                semantic_ident(field['id'],'PI field')
            else:
                check_keys(field,['id','role','domain'],where='PI field')
                ident(field['id'],'PI field');require(field['role'] in ('input','state','output'),'PI field role invalid')
                require(field['id'].startswith(field['role']+'.'),'PI field ID must start with role')
            require(field['id'] not in fields,'duplicate PI field '+field['id'])
            field['domain']=resolve_domain_types(field['domain'])
            validate_domain(field['domain'])
            # Preserve PI ownership in the compiled TestModel, not just the
            # flat field name. Cross-Process bindings must not borrow a field
            # belonging to another PI of the same Process.
            owned={**field,'source_pi':pif['id']}
            fields[field['id']]=owned
            pi_fields[field['id']]=owned
        if contract=='markdown-v2':
            dirs={f['direction'] for f in pi['fields']}
            if pi['boundary']['direction']=='receive':
                require(dirs <= {'receive'},'receive-only PI boundary cannot contain send fields')
            elif pi['boundary']['direction']=='send':
                require(dirs <= {'send'},'send-only PI boundary cannot contain receive fields')
        cs=pi.get('constraints',[])
        require(isinstance(cs,list),'PI constraints must be array')
        constraints.extend(cs)
        pi_constraint_sources.extend((pif['id'], expr) for expr in cs)
    if contract=='markdown-v2':
        require(len(p.get('interfaces',[]))==len(set(p.get('interfaces',[]))),'duplicate Process Interface reference')
        require({fm['id'] for _,fm,_ in pi_docs} <= set(p.get('interfaces',[])),
                'compiled PI not declared in Process interfaces')
        unresolved_interfaces=sorted(set(p.get('interfaces',[]))-{fm['id'] for _,fm,_ in pi_docs})
        unique([op['id'] for op in pi_operations], 'assembled PI operations')
        unique([(x['operation'],x['field']) for x in operation_presence],
               'operation/field presence declarations')

    if contract=='markdown-v2':
        for name,items,role,extra in (
            ('State',p.get('state_fields',[]),'state',()),
            ('Observation',p.get('observations',[]),'observation',('source',)),
            ('Action',p.get('actions',[]),'action',('target',))):
            require(isinstance(items,list),f'Process {name} must be array')
            for field in items:
                check_keys(field,['id','role','domain',*extra],
                           ['available_on'] if role=='observation' else (),
                           where=f'Process {name}')
                require(field['role']==role,f'Process {name} role invalid')
                if role=='observation' and 'available_on' in field:
                    declared=[t['id'] for t in p['triggers']]
                    available=field['available_on']
                    require(isinstance(available,list) and bool(available)
                            and len(available)==len(set(available))
                            and all(t in declared for t in available),
                            'Observation available_on must contain unique declared Process triggers')
                semantic_ident(field['id'],f'Process {name} ID')
                require(field['id'] not in fields,f'duplicate specification field {field["id"]}')
                field['domain']=resolve_domain_types(field['domain'])
                validate_domain(field['domain']);fields[field['id']]=field
    return _Interface(fields, pi_fields, constraints, pi_constraint_sources, pi_operations,
                      operation_presence, unresolved_interfaces)


def _bind_domains_and_constraints(src, interface):
    domain, contract, resolve_domain_types = src.domain, src.contract, src.resolve_domain
    fields, pi_fields = interface.fields, interface.pi_fields
    pi_constraint_sources = interface.constraint_sources
    pi_operations, operation_presence = interface.operations, interface.presence
    definitions={}
    if domain:
        check_keys(domain,['schema','kind','process','definitions'],where='DomainRule')
        require(isinstance(domain['definitions'],list),'DomainRule definitions required')
        for d in domain['definitions']:
            check_keys(d,['id','params','body'],['param_domains','result_domain','precondition'] if contract=='markdown-v2' else [],where='DomainRule definition')
            if contract=='markdown-v2':semantic_ident(d['id'],'DomainRule id',False)
            else:ident(d['id'],'DomainRule id')
            require(d['id'] not in definitions,'duplicate DomainRule')
            require(isinstance(d['params'],list),'DomainRule params array required')
            for param in d['params']:
                (semantic_ident(param,'DomainRule param',False) if contract=='markdown-v2' else ident(param,'DomainRule param'))
            unique(d['params'],'DomainRule params')
            try:definitions[d['id']]=typed_domain_rule.resolve_signature(d,resolve_domain_types)
            except (ValueError,typed.DomainError) as exc:raise Blocked(str(exc)) from exc
        try:typed_domain_rule.verify_definitions(definitions,_typed_rule_symbolic,inspect_expr)
        except (ValueError,typed.DomainError) as exc:raise Blocked(str(exc)) from exc
        for d in definitions.values():
            if typed_domain_rule.is_typed(d):continue
            require(not _member_parents(d['body']),'record member projections must be bound directly in PI/TCE, not hidden in DomainRule')
            inspect_expr(d['body'],fields,definitions,d['params'])
    for owner, predicate in pi_constraint_sources:
        if contract=='markdown-v2':
            owned={key:field for key,field in pi_fields.items() if field['source_pi']==owner}
            operations=[op for op in pi_operations if op['source_pi']==owner]
            if _inspect_tagged_pi_result_constraint(predicate,owned,operations,operation_presence,definitions):continue
            _bind_member_refs(predicate,pi_fields)
        else:require(not _member_parents(predicate),'record projection requires markdown-v2 Source')
        require(inspect_expr(predicate,pi_fields,definitions)=='boolean','PI constraint must be boolean')

    # A flattened inventory is retained for old source/model readers, but
    # normative Guard-space evaluation is bound to the owning PI's accept
    # operations. A provide-only constraint describes a later result, not an
    # unobserved input at request start. The separately scoped result proof
    # below may discharge the obligation, without making it an input Guard.
    pi_constraint_scopes=[]
    unbound_pi_constraints=[]
    for pi_id, predicate in pi_constraint_sources:
        refs=used_refs(predicate,definitions)
        require(all(ref in pi_fields and pi_fields[ref]['source_pi']==pi_id
                    for ref in refs),
                'PI constraint references a field outside its owning PI: '+pi_id)
        input_only=all(pi_fields[ref]['role']=='input' for ref in refs)
        accepted=sorted({op['trigger'] for op in pi_operations
                         if op['source_pi']==pi_id and op['direction']=='accept'})
        active=accepted if input_only else []
        for trigger in active:
            for parent in _member_parents(predicate):
                require(_trigger_input_presence(fields[parent],_input_operation_bindings(pi_operations,trigger),operation_presence)=='required',
                        'record projection parent is not required on accepted Operation')
        pi_constraint_scopes.append({'source_pi':pi_id,'expr':predicate,
                                     'triggers':active})
        if not active and contract=='markdown-v2':
            unbound_pi_constraints.append({'source_pi':pi_id,'expr':predicate,
                'reason':'non-input result relation' if not input_only
                         else 'no accepted Operation to bind PI constraint'})
    return _Bindings(definitions, pi_constraint_scopes, unbound_pi_constraints)


def _assemble_behaviors(src, interface, definitions):
    p, contract, tce_docs = src.process, src.contract, src.tce_docs
    fields, pi_fields = interface.fields, interface.pi_fields
    pi_operations, operation_presence = interface.operations, interface.presence
    rules=[]
    local_coverage_requirements={}
    for _,tce_fm,tce in tce_docs:
        check_keys(tce,['schema','kind','process','coverage','rules'],where='TCE')
        require(tce['coverage'] in ('closed','partial'),'coverage requirement must be closed or partial')
        require(isinstance(tce['rules'],list) and tce['rules'],'TCE behaviors required')
        local_coverage_requirements[tce_fm['id']]=tce['coverage']
        for r in tce['rules']:
            check_keys(r,['id','trigger','when','allowed'],where='TCE behavior')
            (semantic_ident(r['id'],'TCE behavior id') if contract=='markdown-v2' else ident(r['id'],'TCE rule id'))
            require(r['trigger'] in {t['id'] for t in p['triggers']},'undeclared trigger '+str(r['trigger']))
            scoped=_proof_input_environment(fields,r['trigger'],pi_operations,operation_presence)
            if contract=='markdown-v2':
                try:typed_domain_rule.check_invocations(p['process'],r,definitions)
                except typed_domain_rule.RuleError as exc:raise Blocked(str(exc)) from exc
                _bind_member_refs(r['when'],scoped)
            else:require(not _member_parents(r['when']),'record projection requires markdown-v2 Source')
            if typed_domain_rule.has_call(r['when'],definitions):
                try:proved=typed_domain_rule.prove_predicate(r['when'],scoped,definitions,_typed_rule_symbolic,inspect_expr)
                except (ValueError,typed.DomainError,KeyError,TypeError):proved=False
                require(proved,'typed DomainRule Guard totality or Boolean Domain unproved')
            else:require(inspect_expr(r['when'],scoped,definitions)=='boolean','TCE condition must be boolean')
            require(not any(fields[x]['role'] in ('output','action') for x in used_refs(r['when'],definitions)),'Condition reads non-observable output/action')
            require(isinstance(r['allowed'],list) and r['allowed'],'allowed results must be nonempty')
            outcomes=[]
            for outcome in r['allowed']:
                check_keys(outcome,['write'],where='TCE outcome');require(isinstance(outcome['write'],list),'write list required')
                targets=[]
                for e in outcome['write']:
                    check_keys(e,['target','expr'],where='Effect')
                    require(e['target'] in fields and fields[e['target']]['role'] in ('state','output','action'),'Effect target not declared/actuable '+str(e['target']))
                    if contract=='markdown-v2':_bind_member_refs(e['expr'],scoped)
                    else:require(not _member_parents(e['expr']),'record projection requires markdown-v2 Source')
                    if e['expr'].get('op')=='result-where':
                        require(contract=='markdown-v2' and fields[e['target']]['role'] in ('output','action'),
                                'result_where requires a markdown-v2 output or action Effect')
                        require(sum(w['expr'].get('op')=='result-where' for w in outcome['write'])==1,
                                'only one result relation per Outcome is supported')
                        _result_relation_scope(e['expr'],scoped,definitions,guard=r['when'])
                        targets.append(e['target']);continue
                    if typed_domain_rule.has_call(e['expr'],definitions):
                        # Type/totality/inclusion of the entire composed Effect
                        # are checked together by the typed expression proof
                        # on its actual Operation/Guard; unproved remains Draft.
                        # Never treat its declared target as the inferred type.
                        targets.append(e['target']);continue
                    from catlib import logical_guard
                    produced=inspect_expr(e['expr'],logical_guard.present_scope(scoped,r['when']),definitions)
                    expected=fields[e['target']]['domain']['type']
                    # Direct references preserve their full declared Domain, not only
                    # the top-level type. Python == would equate enum true with 1.
                    # A partial or unbounded subtype proof cannot license an Effect.
                    # Identical unresolved aliases retain Draft status (never Confirmed).
                    expression=e['expr'];target_domain=fields[e['target']]['domain']
                    if set(expression)=={'ref'} and expression['ref'] in fields:
                        source_domain=fields[expression['ref']]['domain']
                        inclusion=semantic_subtyping.subset(source_domain,target_domain)
                        if inclusion is not True:
                            inclusion=semantic_subtyping.subset(_guarded_source_domain(source_domain,r['when'],expression['ref']),target_domain)
                        if inclusion is None and _unresolved_domain(source_domain):
                            # Deferred name resolution is permitted only for an
                            # identical unresolved alias or an exact union arm.
                            inclusion=(typed.same(source_domain,target_domain)
                                or (expected=='union' and any(
                                    typed.same(source_domain,variant)
                                    for variant in target_domain['variants']))
                                or (expected=='nullable' and
                                    typed.same(source_domain,target_domain['of'])))
                        require(inclusion is True,
                                f'Effect {e["target"]}: type mismatch, {produced} -> {expected}')
                    elif expression.get('op') in collection_relation.PURE_OPERATORS:
                        require(semantic_subtyping.subset(collection_relation.operator_domain(expression,fields,_order_projection_proved),target_domain) is True,
                                f'Effect {e["target"]}: collection Domain mismatch')
                    elif expression.get('op')=='record-get':
                        included=semantic_subtyping.subset(_record_get_domain(expression,fields),target_domain) is True
                        if not included:
                            # A broad projection type may narrow under this Rule's
                            # actual Guard and Operation. Use the same totality and
                            # inclusion proof as the subsequent Effect checks.
                            candidate={**r,'source_artifact':tce_fm['id'],'allowed':[{'write':[e]}]}
                            proof=_effect_totality_checks([candidate],fields,definitions,
                                pi_operations=pi_operations,operation_presence=operation_presence)
                            included=next(iter(proof.values()))['result']=='proved'
                        require(included,f'Effect {e["target"]}: projected member Domain mismatch')
                    elif expression.get('op')=='sequence-at':
                        require(semantic_subtyping.subset(_sequence_at_element_domain(expression,fields),target_domain) is True,
                                f'Effect {e["target"]}: sequence element Domain mismatch')
                    elif expression.get('op')=='member':
                        require(semantic_subtyping.subset(_member_domain(expression,fields),target_domain) is True,
                                f'Effect {e["target"]}: projected member Domain mismatch')
                    elif expression.get('op')=='record-value' and expected=='union':
                        # A constructor may inhabit different Union variants
                        # in different states. Reuse the Effect proof over the
                        # whole expression (not independent member samples).
                        # The structural proof remains the fast path.
                        included=_symbolic_effect_containment(expression,target_domain,_guarded_effect_fields(fields,r['when']),r['when']) is True
                        if not included:
                            candidate={**r,'source_artifact':tce_fm['id'],'allowed':[{'write':[e]}]}
                            proof=_effect_totality_checks([candidate],fields,definitions,
                                pi_operations=pi_operations,operation_presence=operation_presence)
                            included=next(iter(proof.values()))['result']=='proved'
                        require(included,f'Effect {e["target"]}: record construction Domain inclusion unproved')
                    elif 'literal' in expression:
                        # A literal that has the right broad kind may still fall
                        # outside a range, format, collection, or enum Domain.
                        try:
                            literal_accepted=typed.contains(target_domain,expression['literal'])
                        except typed.DomainError as exc:
                            raise Blocked(f'Effect {e["target"]}: unresolved domain: {exc}') from exc
                        require(literal_accepted,
                                f'Effect {e["target"]}: type mismatch, {produced} -> {expected}')
                    else:
                        # Legacy operator expressions retain their independent
                        # expression type check; runtime range proof is separate.
                        require(produced==expected or (produced=='rational' and semantic_subtyping.subset({'type':'rational'},target_domain) is True),
                                f'Effect {e["target"]}: type mismatch, {produced} -> {expected}')
                    if expected=='enum':
                        expr=e['expr']
                        if 'literal' in expr:
                            require(in_domain(fields[e['target']]['domain'],expr['literal']),'enum literal not in Effect target domain')
                        elif expr.get('op')=='record-get':
                            # The full projection inclusion was checked above.
                            pass
                        elif expr.get('op')=='sequence-at':
                            require(semantic_subtyping.subset(_sequence_at_element_domain(expr,fields),fields[e['target']]['domain']) is True,
                                    'sequence element enum not subset of effect enum')
                        elif expr.get('op')=='member':
                            require(semantic_subtyping.subset(_member_domain(expr,fields),fields[e['target']]['domain']) is True,
                                    'member enum not subset of effect enum')
                        elif 'ref' in expr and expr['ref'] in fields and fields[expr['ref']]['domain']['type']=='enum':
                            require(all(in_domain(fields[e['target']]['domain'],x) for x in fields[expr['ref']]['domain']['values']),'source enum not subset of effect enum')
                        else:
                            raise Blocked('effect enum range not proven; explicit enum mapping required')
                    targets.append(e['target'])
                unique(targets,'Effect targets')
                frame=sorted(f for f in fields if fields[f]['role']=='state' and f not in targets)
                absent=sorted(f for f in fields if fields[f]['role'] in ('output','action') and f not in targets)
                outcomes.append({'write':outcome['write'],'unchanged':frame,'absent_outputs':absent})
            rules.append({'id':r['id'],'trigger':r['trigger'],'when':r['when'],'allowed':outcomes,
                          'source_artifact':tce_fm['id']})
    unique([r['id'] for r in rules],'TCE behaviors')

    if contract=='markdown-v2':
        # A PI input is an event-bound input, never Process state. Another
        # Operation's inputs cannot be borrowed by a TCE Condition/Effect,
        # even if finite Guard enumeration would make its truth table look
        # complete. Retaining the value needs an explicit Process State or
        # independently declared Observation with lawful provenance.
        for rule in rules:
            accepted=[op for op in pi_operations if op['direction']=='accept'
                      and op.get('trigger')==rule['trigger']]
            member_parents=_member_parents(rule['when'])
            for outcome in rule['allowed']:
                for write in outcome['write']:member_parents.update(_member_parents(write['expr']))
            if len(accepted)>1:
                require(not member_parents,'member projection requires unambiguous accepted Operation')
                continue  # The existing ambiguous-Operation audit fails closed.
            input_owners=_input_operation_bindings(pi_operations,rule['trigger'])
            for parent in member_parents:
                if fields[parent]['role']=='observation':continue
                require(len(accepted)==1 and accepted[0]['source_pi']==fields[parent].get('source_pi') and
                        (_trigger_input_presence(fields[parent],input_owners,operation_presence)=='required' or
                         fields[parent]['domain'].get('type')=='json' and _trigger_input_presence(fields[parent],input_owners,operation_presence)=='optional'),
                        'member projection parent unavailable or nonrequired on this Operation')
            refs=used_refs(rule['when'],definitions)
            for outcome in rule['allowed']:
                for write in outcome['write']:
                    refs.update(used_refs(write['expr'],definitions))
            invalid=sorted(ref for ref in refs if ref in pi_fields
                           and pi_fields[ref]['role']=='input'
                           and pi_fields[ref]['source_pi'] not in input_owners)
            require(not invalid,
                    f'TCE {rule["id"]} reads PI input from inactive accepted Operation at {rule["trigger"]}: {invalid}')
            unavailable=sorted(ref for ref in refs if ref in fields
                               and fields[ref]['role']=='observation'
                               and 'available_on' in fields[ref]
                               and rule['trigger'] not in fields[ref]['available_on'])
            require(not unavailable,
                    f'TCE {rule["id"]} reads Observation unavailable at Trigger {rule["trigger"]}: {unavailable}')
    return rules, local_coverage_requirements


def _prove_effects_and_rules(src, interface, bindings, rules):
    p, files, rule_docs, pi_docs = src.process, src.files, src.rule_docs, src.pi_docs
    fields, definitions = interface.fields, bindings.definitions
    pi_operations, operation_presence = interface.operations, interface.presence
    effect_checks=_effect_totality_checks(
        rules,fields,definitions,pi_operations=pi_operations,
        operation_presence=operation_presence)
    guard_invariants=_proved_guard_invariants(rule_docs,fields,p['process'],rules,effect_checks,
        all(fm['status']=='confirmed' for _,fm in files))
    from catlib import semantic_observation_relation
    observation_relations=semantic_observation_relation.prove(rule_docs,p['process'],fields,
        {t['id'] for t in p['triggers']},all(fm['status']=='confirmed' for _,fm in files))
    observation_proof_ids={rid for rels in observation_relations.values() for rid in rels}
    from catlib import semantic_transition_relation
    transition_proofs={r['id'] for doc in rule_docs for r in doc['rules']
        if all(fm['status']=='confirmed' for _,fm in files) and doc['process']==p['process']
        and doc['kind']=='domain-spec' and doc['scope_verified']
        and semantic_transition_relation.matches(r.get('requirement'),r.get('condition'))
        and r.get('verification_contract')=='cat:intrinsic-model/v1'
        and semantic_transition_relation.prove(r['condition'],fields,pi_docs,rules,effect_checks,guard_invariants.values(),observation_relations)}
    from catlib.output_frame_contract import declarations, validate_declarations
    explicit_frames=declarations(pi_docs)
    try:validate_declarations(explicit_frames,fields,pi_operations,operation_presence,rules,p['triggers'])
    except ValueError as exc:raise Blocked(str(exc)) from exc
    unbound_pi_constraints=[item for item in bindings.unbound
        if not _prove_tagged_pi_result_constraint(item,fields,pi_operations,operation_presence,
                                                 rules,definitions,effect_checks,explicit_frames)]
    intrinsic_proofs=semantic_intrinsic_rules.evaluate(
        rule_docs,list(fields.values()),p['triggers'],rules,pi_operations,
        operation_presence,effect_checks,guard_invariants,transition_proofs,observation_proof_ids,explicit_frames)
    return _Proofs(effect_checks, guard_invariants, observation_relations, explicit_frames,
                   unbound_pi_constraints, intrinsic_proofs)


def _trigger_proofs(src, interface, bindings, rules, proofs, allow_draft):
    p, contract = src.process, src.contract
    fields, pi_fields, constraints = interface.fields, interface.pi_fields, interface.constraints
    pi_operations, operation_presence = interface.operations, interface.presence
    definitions, pi_constraint_scopes = bindings.definitions, bindings.scopes
    guard_invariants, observation_relations, explicit_frames = proofs.invariants, proofs.observations, proofs.frames
    per_trigger={}; triggers=[t['id'] for t in p['triggers']]
    # A nonrequired output is provable only when a unique provided PI
    # operation owns its output and every TCE alternative respects the
    # presence-specific emission frame. Missing/undefined are never coerced.
    presence_unproven=_unproved_output_presence(
        fields,pi_operations,operation_presence,rules,triggers,explicit_frames)
    for trigger in triggers:
        rr=[r for r in rules if r['trigger']==trigger]
        operation,ambiguous=_presence_accepted_operation(pi_operations,trigger)
        if ambiguous:
            per_trigger[trigger]={'result':'unproven','reason':ambiguous}
            presence_unproven.update(
                f['id'] for f in pi_fields.values() if f['role']=='input')
            continue
        bindings=_input_operation_bindings(pi_operations,trigger)
        input_presence={
            field_id:_trigger_input_presence(field,bindings,operation_presence)
            for field_id,field in pi_fields.items() if field['role']=='input'
        }
        special={field_id for field_id,presence in input_presence.items() if presence!='required'}
        scoped_constraints = ([x['expr'] for x in pi_constraint_scopes
                               if trigger in x['triggers']]
                              if contract=='markdown-v2' else constraints)
        has_pi_constraints=bool(scoped_constraints)
        trigger_observations=observation_relations.get(trigger,{})
        scoped_constraints=[*scoped_constraints,*guard_invariants.values(),*trigger_observations.values()]
        relevant=set().union(
            *(used_refs(r['when'],definitions) for r in rr),
            *(used_refs(c,definitions) for c in scoped_constraints)) if rr or scoped_constraints else set()
        # Optional Presence is relevant to Guard closure only if the
        # normative Guard or PI constraint actually observes this field.
        # Otherwise all present/missing values share the same truth profile.
        # An Effect reading a missing/undefined input cannot be proved total
        # merely because the guards cover all states; keep such a contract open.
        effect_reads=set().union(
            *(used_refs(w['expr'],definitions) for r in rr for outcome in r['allowed']
              for w in outcome['write'])) if rr else set()
        unsafe_effect_reads={ref for r in rr for outcome in r['allowed']
                             for write in outcome['write']
                             for ref in used_refs(write['expr'],definitions) & special
                             if not _guard_guarantees_present(r['when'],ref)}
        if unsafe_effect_reads:
            per_trigger[trigger]={'result':'unproven','reason':'Effect reads a non-required PI input',
                                  'guard_refs':sorted(relevant)}
            presence_unproven.update(unsafe_effect_reads)
            continue
        ordered=sorted(relevant)
        domainvalues=[]
        partition_fields=[]
        partition_kinds=set()
        predicates=[*scoped_constraints,*(r['when'] for r in rr)]
        # Never let finite enumeration or abstract Boolean coverage replace
        # the proof of each typed call on the effective accepted PI cut.
        def total_guard(expr,scope,guard):
            if not typed_domain_rule.has_call(expr,definitions):return _total_index_predicate(expr,scope,guard)
            try:return typed_domain_rule.prove_predicate(expr,scope,definitions,_typed_rule_symbolic,inspect_expr)
            except (Blocked,ValueError,typed.DomainError,KeyError,TypeError):return False
        guard_fields={n:{**fields[n],'presence':input_presence.get(n,'required')} for n in ordered}
        if any(typed_domain_rule.has_call(expr,definitions) and not total_guard(expr,guard_fields,{'literal':True})
               for expr in predicates):
            per_trigger[trigger]={'result':'unproven','reason':'typed DomainRule Guard call unproved on accepted Operation','guard_refs':ordered}
            continue
        projected=_record_projection_values(fields,ordered,predicates,input_presence,definitions,guard_only=True)
        integer_pair=_integer_reference_equality_values(
            fields,ordered,predicates,input_presence,definitions)
        integer_range=({} if integer_pair else _integer_reference_range_values(
            fields,ordered,predicates,input_presence,definitions))
        raw_count=__import__('math').prod(len(v) if v is not None else 1 for v in
            (_presence_cases(fields[k]['domain'],input_presence[k]) if k in input_presence
             else typed.finite_values(fields[k]['domain']) for k in ordered)) if integer_pair else 0
        real_range=_real_reference_range_values(fields,ordered,predicates,input_presence,definitions)
        linear_range=_linear_order_values(fields,ordered,predicates,input_presence,definitions)
        string_pair=_string_reference_values(fields,ordered,predicates,input_presence)
        nullable_pair=semantic_string_partition.nullable_reference_cells({n:fields[n]['domain'] for n in ordered},predicates,input_presence)
        for field_id in ordered:
            if projected:
                domainvalues.append(projected[field_id]);partition_fields.append(field_id);partition_kinds.add('record_member');continue
            field=fields[field_id]
            values=(_presence_cases(field['domain'],input_presence[field_id])
                    if field_id in input_presence else typed.finite_values(field['domain']))
            if field_id in string_pair:
                values=string_pair[field_id]
                partition_fields.append(field_id)
                partition_kinds.add('string_ref')
            if field_id in nullable_pair:
                values=nullable_pair[field_id]
                if field_id not in partition_fields:partition_fields.append(field_id)
                partition_kinds.add('nullable_ref_equality')
            if field_id in linear_range:
                values=linear_range[field_id]
                partition_fields.append(field_id)
                partition_kinds.add('linear_order')
            if field_id in real_range:
                values=real_range[field_id]
                partition_fields.append(field_id)
                partition_kinds.add('real_ref_range')
            if field_id in integer_range:
                # Values for every coupled reference must come from the same
                # Domain-endpoint/literal cuts. A per-field interval sampler
                # would not preserve x<y when x and y occupy the same cell.
                values=integer_range[field_id]
                partition_fields.append(field_id)
                partition_kinds.add('integer_ref_range')
            if (values is None and field_id in input_presence
                    and input_presence[field_id]=='optional'
                    and all(_presence_only_guard_use(predicate,field_id) for predicate in predicates)):
                # Every predicate sees presence only, not the arbitrary value.
                # A marker represents the entire class of present values.
                values=[typed.MISSING,_PRESENT_GUARD_VALUE]
            if values is None and (field_id not in input_presence
                                   or input_presence[field_id]=='required'):
                values=semantic_interval_partition.integer_partition_values(
                    field['domain'],field_id,predicates)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('integer')
            if values is None and (field_id not in input_presence
                                   or input_presence[field_id]=='required'):
                values=semantic_string_partition.string_partition_values(
                    field['domain'],field_id,predicates)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('string')
            if values is None and (field_id not in input_presence
                                   or input_presence[field_id]=='required'):
                values=semantic_string_partition.nullable_null_partition(field['domain'],field_id,predicates)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('nullable_string_null' if field['domain']=={'type':'nullable','of':{'type':'string'}} else 'nullable_null')
            if values is None and (field_id not in input_presence
                                   or input_presence[field_id]=='required'):
                values=semantic_interval_partition.real_partition_values(field['domain'],field_id,predicates)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('real')
            if values is None and (field_id not in input_presence or input_presence[field_id]=='required'):
                values=semantic_interval_partition.rational_partition_values(field['domain'],field_id,predicates)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('rational')
            if values is None and (field_id not in input_presence or input_presence[field_id]=='required'):
                values=semantic_interval_partition.sequence_length_values(field['domain'],field_id,predicates)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('sequence_length')
            if values is None and (field_id not in input_presence or input_presence[field_id]=='required'):
                # Refuse to use a finite index as a threshold if another
                # partition family would replace its full integer Domain.
                integer_domains={n:fields[n]['domain'] for n in ordered
                                 if input_presence.get(n,'required')=='required'
                                 and n not in integer_pair and n not in integer_range and n not in linear_range}
                values=semantic_interval_partition.sequence_index_length_values(field['domain'],field_id,predicates,integer_domains)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('sequence_length_finite_index')
            if values is None and (field_id not in input_presence or input_presence[field_id]=='required'):
                values=semantic_interval_partition.utf16_length_values(field['domain'],field_id,predicates)
                if values is not None:
                    partition_fields.append(field_id)
                    partition_kinds.add('utf16_length')
            if values is None and input_presence.get(field_id)=='optional':
                present=semantic_interval_partition.integer_partition_values(
                    field['domain'],field_id,predicates,allow_presence=True)
                kind='optional_integer'
                if present is None:
                    present=semantic_string_partition.string_partition_values(
                        field['domain'],field_id,predicates,allow_presence=True)
                    kind='optional_string'
                if present is not None:
                    values=[typed.MISSING,*present]
                    partition_fields.append(field_id)
                    partition_kinds.add(kind)
            if field_id in integer_pair and (values is None or raw_count>65536):
                values=integer_pair[field_id]
                partition_fields.append(field_id)
                partition_kinds.add((
                    'integer_ref_multi_order' if any(
                        _has_pair_order_comparison(clause) for clause in predicates)
                    else 'integer_ref_multi_equality') if len(integer_pair)>=3 else (
                    'integer_ref_order' if any(
                        _has_pair_order_comparison(clause) for clause in predicates)
                    else 'integer_ref_pair'))
            domainvalues.append(values)
        if any(values is None for values in domainvalues):
            from catlib import logical_guard
            logic=logical_guard.prove(
                {n:{**fields[n],'presence':input_presence.get(n,'required')} for n in ordered},
                scoped_constraints,rr,definitions,total_guard,eval_expr,Blocked)
            if logic is not None:
                logic['excluded_by_pi_constraints']=has_pi_constraints
                if guard_invariants:logic['guard_invariant_rule_ids']=sorted(guard_invariants)
                if trigger_observations:logic['observation_relation_rule_ids']=sorted(trigger_observations)
                require(allow_draft or logic['result']!='conflict',
                        'overlapping TCE behaviors: '+json.dumps(logic['overlaps'],ensure_ascii=False))
                per_trigger[trigger]=logic
                continue
            per_trigger[trigger]={'result':'unproven',
                                  'reason':'guard reads non-finite or too-large domain/Presence',
                                  'guard_refs':ordered}
            presence_unproven.update(special & relevant)
            continue
        combinations=__import__('math').prod(len(x) for x in domainvalues)
        cache=(_large_finite_predicate_cache(ordered,domainvalues,predicates,definitions)
               if combinations>65536 else None)
        masks=None
        if combinations>65536 and cache is None and not any(
                any(v is _PRESENT_GUARD_VALUE for v in dim) for dim in domainvalues):
            from catlib.finite_truth_masks import truth_masks
            masks=truth_masks(ordered,domainvalues,scoped_constraints,[r['when'] for r in rr],
                              definitions,eval_expr,used_refs,Blocked)
        if combinations>65536 and cache is None and masks is None:
            # Solver capacity is an absence of proof, not a domain mismatch.
            # Shadow/partial models retain the source-bound reason; normative
            # compilation still blocks unless an independent proof is supplied.
            per_trigger[trigger]={'result':'unproven',
                                  'reason':'finite closure exceeds configured 65536 combinations and factorized proof budget',
                                  'combination_count':combinations,
                                  'guard_refs':ordered}
            presence_unproven.update(special & relevant)
            continue
        gaps=[];overlaps=[];unreachable=set(r['id'] for r in rr);unknown=None
        admissible=0;gap_count=overlap_count=0
        if masks is not None:
            from catlib.finite_truth_masks import row_indices, first_indices
            accepted,hits=masks
            admissible=accepted.bit_count();seen=collision=0
            for rule,hit in zip(rr,hits):
                if hit:unreachable.discard(rule['id'])
                collision|=seen&hit;seen|=hit
            missing=accepted^seen
            gap_count=missing.bit_count();overlap_count=collision.bit_count()
            def env_at(i):return {k:d[j] for k,d,j in zip(ordered,domainvalues,row_indices(i,domainvalues))}
            gaps=[_debug_presence_env(env_at(i)) for i in first_indices(missing,64)]
            overlaps=[{'state':_debug_presence_env(env_at(i)),
                       'rules':[r['id'] for r,hit in zip(rr,hits) if (hit>>i)&1]}
                      for i in first_indices(collision,16)]
        rows=(() if masks is not None else
              itertools.product(*(range(len(d)) for d in domainvalues)) if cache is not None
              else itertools.product(*domainvalues))
        for values in rows:
            env=None if cache is not None else dict(zip(ordered,values))
            try:
                if cache is not None:
                    if not all(fn(values) for fn in cache[:len(scoped_constraints)]):continue
                    admissible+=1
                    hit=[r['id'] for r,fn in zip(rr,cache[len(scoped_constraints):]) if fn(values)]
                else:
                    if not all(eval_expr(c,env,definitions) for c in scoped_constraints):continue
                    admissible+=1
                    hit=[r['id'] for r in rr if eval_expr(r['when'],env,definitions)]
            except Blocked as exc:
                unknown=str(exc)
                break
            if not hit or len(hit)>1:
                if env is None:env={k:d[i] for k,d,i in zip(ordered,domainvalues,values)}
                if not hit:
                    gap_count+=1
                    if len(gaps)<64:gaps.append(_debug_presence_env(env))
                else:
                    overlap_count+=1
                    if len(overlaps)<16:overlaps.append({'state':_debug_presence_env(env),'rules':hit})
            unreachable-=set(hit)
        if unknown:
            per_trigger[trigger]={'result':'unproven','reason':unknown,
                                  'guard_refs':ordered}
            presence_unproven.update(special & relevant)
            continue
        if not admissible:
            # A closed truth table over zero accepted states is vacuous.
            # It does not establish an executable Trigger's Source closure.
            per_trigger[trigger]={'result':'unproven',
                                  'reason':'no admissible Source-constrained Guard state',
                                  'guard_refs':ordered,
                                  'unreachable_rules':sorted(unreachable),
                                  'excluded_by_pi_constraints':has_pi_constraints}
            presence_unproven.update(special & relevant)
            continue
        require(allow_draft or not overlaps,'overlapping TCE behaviors: '+json.dumps(overlaps[:4],ensure_ascii=False))
        check={'result':'conflict' if overlaps else 'proved' if not gaps else 'uncovered',
               'guard_refs':ordered,'overlap_count':overlap_count if not partition_fields else None,
               'overlaps':overlaps[:16],'uncovered':gaps[:64],
               'uncovered_count':gap_count if not partition_fields else None,
               'unreachable_rules':sorted(unreachable),
               'excluded_by_pi_constraints':has_pi_constraints}
        if guard_invariants:check['guard_invariant_rule_ids']=sorted(guard_invariants)
        if trigger_observations:check['observation_relation_rule_ids']=sorted(trigger_observations)
        if partition_fields:
            method=('integer-literal-partition/v1' if partition_kinds=={'integer'}
                    else 'string-literal-equality-partition/v1' if partition_kinds=={'string'}
                    else 'string-reference-equality-partition/v1' if partition_kinds=={'string_ref'}
                    else 'nullable-string-null-partition/v1' if partition_kinds=={'nullable_string_null'}
                    else 'nullable-null-partition/v1' if partition_kinds=={'nullable_null'}
                    else 'nullable-reference-equality-partition/v1' if partition_kinds=={'nullable_ref_equality'}
                    else 'sequence-length-literal-partition/v1' if partition_kinds=={'sequence_length'}
                    else 'sequence-length-finite-index-partition/v1' if partition_kinds=={'sequence_length_finite_index'}
                    else 'utf16-length-literal-partition/v1' if partition_kinds=={'utf16_length'}
                    else 'rational-literal-order-partition/v1' if partition_kinds=={'rational'}
                    else 'real-literal-order-partition/v1' if partition_kinds=={'real'}
                    else 'real-reference-order-partition/v1' if partition_kinds=={'real_ref_range'}
                    else 'two-reference-linear-order-partition/v1' if partition_kinds=={'linear_order'}
                    else 'required-record-member-partition/v1' if partition_kinds=={'record_member'}
                    else 'optional-string-literal-equality-partition/v1' if partition_kinds=={'optional_string'}
                    else 'optional-integer-literal-partition/v1' if partition_kinds=={'optional_integer'}
                    else 'integer-reference-equality-partition/v1' if partition_kinds=={'integer_ref_pair'}
                    else 'integer-reference-order-partition/v1' if partition_kinds=={'integer_ref_order'}
                    else 'integer-reference-equality-partition/v2' if partition_kinds=={'integer_ref_multi_equality'}
                    else 'integer-reference-order-partition/v2' if partition_kinds=={'integer_ref_multi_order'}
                    else 'integer-reference-range-order-partition/v1' if partition_kinds=={'integer_ref_range'}
                    else 'mixed-exact-predicate-partition/v1')
            check.update(proof_method=method,
                         partition_fields=partition_fields,
                         abstract_state_count=combinations,
                         proof_scope='local-guard-truth-partition-not-effect-or-implementation')
        per_trigger[trigger]=check
        require(allow_draft or not unreachable,'unreachable TCE behavior(s): '+str(sorted(unreachable)))
    return per_trigger, sorted(presence_unproven)


def _check_coverage(src, interface, bindings, rules, proofs, local_coverage_requirements,
                    allow_draft, allow_partial):
    per_trigger, presence_unproven = _trigger_proofs(src, interface, bindings, rules, proofs, allow_draft)
    p = src.process
    coverage_proved = (p['closed_world'] and all(x['result']=='proved' for x in per_trigger.values())
                       and not presence_unproven and not proofs.unbound
                       and not interface.unresolved
                       )
    if not coverage_proved:
        require(allow_draft or allow_partial,
                'assembled Process closed-world coverage requirement not proved: '+json.dumps({'closed_world':p['closed_world'],'tce':local_coverage_requirements,'presence':presence_unproven,'triggers':per_trigger},ensure_ascii=False)[:700])
    return _Coverage(per_trigger, presence_unproven, coverage_proved)


def _source_digests(files):
    source_records=[]
    hashes={}
    for path,fm in files:
        digest=hashlib.sha256(Path(path).read_bytes()).hexdigest()
        source_records.append({'id':fm['id'],'kind':fm['kind'],'sha256':digest})
        key=fm['kind'] if fm['kind'] not in hashes else fm['kind']+':'+fm['id']
        hashes[key]=digest
    return source_records, hashes


def _semantic_map(src, interface, definitions, rules, local_coverage_requirements):
    p, pf, dfile = src.process, src.process_meta, src.domain_meta
    pi_docs, tce_docs, rule_docs = src.pi_docs, src.tce_docs, src.rule_docs
    tce_map=[]
    for _,tce_fm,_ in tce_docs:
        owned=[x for x in rules if x.get('source_artifact')==tce_fm['id']]
        tce_map.append({'artifact':tce_fm['id'],'rules':[x['id'] for x in owned],
                        'outcome_count':sum(len(x['allowed']) for x in owned),
                        'local_coverage':local_coverage_requirements[tce_fm['id']]})
    return {
        'process':{
            'artifact':pf['id'],
            'triggers':[x['id'] for x in p['triggers']],
            'interfaces':list(p.get('interfaces',[])),
            'state':[x['id'] for x in p.get('state_fields',[])],
            'observations':[x['id'] for x in p.get('observations',[])],
            'actions':[x['id'] for x in p.get('actions',[])]},
        'pi':{
            'artifact':pi_docs[0][1]['id'] if len(pi_docs)==1 else None,
            'artifacts':[fm['id'] for _,fm,_ in pi_docs],
            'fields':list(interface.pi_fields),
            'operations':[x['id'] for x in interface.operations],
            'constraint_count':len(interface.constraints)},
        'tce':tce_map,
        'common_rules':[d['id'] for d in rule_docs if d['kind']=='common-rule'],
        'domain_specs':[d['id'] for d in rule_docs if d['kind']=='domain-spec'],
        'type_definitions':[d['id'] for d in src.type_definitions],
        'domain_rule':{
            'artifact':dfile['id'] if dfile else None,
            'definitions':sorted(definitions)}}


def _build_model(src, interface, bindings, rules, local_coverage_requirements, proofs, coverage):
    p, contract, files = src.process, src.contract, src.files
    pi_docs, rule_docs, tf = src.pi_docs, src.rule_docs, src.tce_docs[0][1]
    fields, constraints = interface.fields, interface.constraints
    definitions, pi_constraint_scopes = bindings.definitions, bindings.scopes
    effect_checks, intrinsic_proofs = proofs.effects, proofs.intrinsic
    per_trigger, presence_unproven, coverage_proved = coverage
    source_records, hashes = _source_digests(files)
    rule_obligations=[x for d in rule_docs for x in d['rules']]
    authority={'markdown-v2':'cat-markdown/v2','markdown-v1':'cat-markdown/v1','machine-only':'cat-machine/v2'}[contract]
    unresolved_domains=sorted(x['id'] for x in fields.values() if _unresolved_domain(x['domain']))
    # A rule can be proved here only when the *authorized source itself*
    # declares one of the exact, fully decidable model predicates.
    # Runtime fixtures and free-text Rule verification do not qualify.
    # Establish selected Effect value totality before certifying a fresh output.
    proven_rule_ids={proof['rule_id'] for proof in intrinsic_proofs}
    for rule in rule_obligations:
        if rule['id'] in proven_rule_ids:
            rule['verification_status']='intrinsic-proved'
    unverified_domain_rule_ids=sorted(r['id'] for r in rule_obligations
        if r.get('responsibility')==semantic_rules.DOMAIN_RESPONSIBILITY
        and r['verification_status']!='not-applicable')
    # Domain implementation conformance is not a predicate on the assembled
    # PI/TCE model. Keep the obligations and their pending status, but do not
    # turn missing implementation evidence into a failed specification model.
    unverified_rule_ids=sorted({r['id'] for r in rule_obligations
                                if r['verification_status']!='not-applicable'}-proven_rule_ids-set(unverified_domain_rule_ids))
    # Guard coverage does not prove all Effect expressions total and in Domain.
    unverified_effect_ids=sorted(key for key,proof in effect_checks.items()
                                 if proof['result']!='proved')
    normative_model = (all(fm['status']=='confirmed' for _,fm in files)
                       and coverage_proved and not unresolved_domains
                       and not unverified_rule_ids and not unverified_effect_ids)
    result={'schema':M,'process':p['process'],'status':('confirmed' if normative_model else 'draft'),
            'semantic_authority':authority,'language':tf.get('language','en') if contract=='markdown-v2' else 'en',
            'source_artifacts':[fm['id'] for _,fm in files],
            'source_records':source_records,
            'source_sha256':hashes,'triggers':p['triggers'],'fields':list(fields.values()),'pi_constraints':constraints,
            **({'pi_constraint_scopes':pi_constraint_scopes,
                'unbound_pi_constraints':proofs.unbound} if contract=='markdown-v2' else {}),
            'definitions':list(definitions.values()),'coverage_requirement':'closed' if coverage_proved else 'partial',
            'local_coverage_requirements':local_coverage_requirements,
            'coverage_checks':per_trigger,'rules':rules,
            'model_type':'symbolic-relation','limits':['bounded-exact-guard-proof-only' if any(
                c.get('proof_method')=='total-predicate-logic/v1' for c in per_trigger.values())
                else 'finite-guard-closure-only','no-general-reachability-proof','no-process-composition']}
    result['coverage_claim']='closed' if coverage_proved else 'partial'
    result['presence_unproven']=presence_unproven
    result['unresolved_domains']=unresolved_domains
    result['unresolved_interfaces']=interface.unresolved
    result['pi_artifacts']=[fm['id'] for _,fm,_ in pi_docs]
    result['rule_obligations']=rule_obligations
    result['normative_rule_inputs']=[{'id':d['id'],'kind':d['kind'],'process':d['process'],
                                      'sha256':d['sha256']} for d in rule_docs]
    result['named_type_definitions']=src.type_definitions
    result['unverified_rule_ids']=unverified_rule_ids
    if unverified_domain_rule_ids:result['unverified_domain_rule_ids']=unverified_domain_rule_ids
    result['effect_checks']=effect_checks
    result['unverified_effect_ids']=unverified_effect_ids
    result['intrinsic_rule_proofs']=intrinsic_proofs
    result['source_semantic_map'] = _semantic_map(src, interface, definitions, rules, local_coverage_requirements)
    if contract=='markdown-v2':
        result['pi_boundary']=pi_docs[0][2]['boundary'] if len(pi_docs)==1 else None
        result['pi_boundaries']=[{'artifact':fm['id'],**spec['boundary']} for _,fm,spec in pi_docs]
        result['pi_operations']=interface.operations
        result['operation_presence']=interface.presence
        if proofs.frames:result['output_frames']=proofs.frames
        result['process_interfaces']=p.get('interfaces',[])
    if contract in ('markdown-v1','markdown-v2'):result['normalized_ir']='cat-machine/v2'
    return result


def load(process_path,pi_path,tce_path,domain_path=None,allow_draft=False,common_rules=(),domain_specs=(),allow_partial=False):
    src = _read_sources(process_path, pi_path, tce_path, domain_path, allow_draft, common_rules, domain_specs)
    interface = _assemble_interface(src)
    bindings = _bind_domains_and_constraints(src, interface)
    rules, requirements = _assemble_behaviors(src, interface, bindings.definitions)
    proofs = _prove_effects_and_rules(src, interface, bindings, rules)
    coverage = _check_coverage(src, interface, bindings, rules, proofs, requirements, allow_draft, allow_partial)
    return _build_model(src, interface, bindings, rules, requirements, proofs, coverage)


def match_rules(model, trigger, env):
    defs={d['id']:d for d in model['definitions']}
    matched=[r for r in model['rules'] if r['trigger']==trigger and eval_expr(r['when'],env,defs)]
    require(len(matched)==1,f'test vector has {len(matched)} matching TCE rules at {trigger}')
    return matched[0]

def _vector_operation(model,test):
    matches=[op for op in model.get('pi_operations',[])
             if op['direction']=='accept' and op.get('trigger')==test['trigger']]
    specified=test.get('operation')
    if specified is None:
        require(len(matches)<=1,
                'ambiguous accepted PI operations for trigger; vector.operation required')
        return matches[0] if matches else None
    matching=[op for op in matches if op['id']==specified]
    require(len(matching)==1,'vector.operation not accepted for trigger')
    return matching[0]


def _vector_input_context(model,test):
    """Resolve the same active input cut for evaluation and runner transport."""
    operation=_vector_operation(model,test)
    bindings=_input_operation_bindings(model.get('pi_operations',[]),test['trigger'])
    if operation is not None:
        bindings[operation['source_pi']]=operation
    presence={f['id']:_trigger_input_presence(f,bindings,model.get('operation_presence',[]))
              for f in model['fields'] if f['role']=='input'}
    return operation,bindings,presence


def _vector_field_presence(model,operation,field):
    presence=field.get('presence','required')
    if operation is None or field.get('source_pi')!=operation.get('source_pi'):
        return presence
    matched=[x for x in model.get('operation_presence',[])
             if x['operation']==operation['id'] and x['field']==field['id']]
    require(len(matched)<=1,'ambiguous per-operation field presence')
    return matched[0]['presence'] if matched else presence


def _exact_value_kind(domain, *, exact_runner=False):
    from catlib.semantic_structural_copy import _supported_value
    if not typed.has_semantic_domain(domain):return None
    if _supported_value(domain):return 'recursive'
    if not exact_runner:return None
    from catlib.typed_domain_rule import _resolved_carrier
    # v2 delegates recursive equality to the canonical evaluator. The v1
    # renderer profile is unchanged; nested undefined still has no wire form.
    def nested_undefined(d):
        return (any(f['presence']=='undefined' or nested_undefined(f['domain']) for f in d.get('fields',[]))
                or any(nested_undefined(d[k]) for k in ('of','element') if k in d)
                or any(nested_undefined(x) for x in d.get('variants',[])))
    return 'recursive' if _resolved_carrier(domain) and not nested_undefined(domain) else None


def _transport_value(domain,value,decode=False):
    kind=domain['type']
    if kind=='reference':return _transport_value(domain['of'],value,decode)
    if kind=='nullable':return None if value is None else _transport_value(domain['of'],value,decode)
    if kind=='json':return (json_time.decode_json_transport if decode else json_time.encode_json_transport)(value)
    if kind=='instant':return (json_time.decode_instant_transport if decode else json_time.encode_instant_transport)(value)
    if kind=='rational':return (typed.decode_rational if decode else typed.encode_rational)(value)
    if kind=='bytes':return list(typed.octet_values(value))
    if kind=='union' and (typed.has_rational_domain(domain) or typed.has_semantic_domain(domain)):
        results=[]
        for arm in domain['variants']:
            try:
                if not decode and not typed.contains(arm,value):continue
                converted=_transport_value(arm,value,decode)
                if decode and not typed.contains(arm,converted):continue
                results.append(converted)
            except (typed.DomainError,ValueError,TypeError,KeyError):continue
        require(bool(results) and all(typed.same(x,results[0]) for x in results),'ambiguous or invalid exact Union carrier')
        if not decode:
            # Reject collisions between raw and tagged arm representations.
            restored=_transport_value(domain,results[0],True)
            require(typed.same_in_domain(domain,value,restored),'exact Union transport changes semantic value')
        return results[0]
    if kind in ('sequence','set') and isinstance(value,list):return [_transport_value(domain['element'],v,decode) for v in value]
    if kind=='record' and isinstance(value,dict):
        domains={f['id']:f['domain'] for f in domain['fields']}
        return {k:_transport_value(domains[k],v,decode) if k in domains else v for k,v in value.items()}
    return value


def _encode_vector_value(domain,value):
    return _transport_value(domain,value) if _exact_value_kind(domain,exact_runner=True) or typed.has_rational_domain(domain) else value


def _decode_vector_value(domain,value):
    return _transport_value(domain,value,True) if _exact_value_kind(domain,exact_runner=True) or typed.has_rational_domain(domain) else value


def _vector_input_value(domain,presence,payload,name,exact_values=False):
    if name not in payload:
        require(presence in ('optional','absent'),
                'vector missing required/undefined input '+name)
        return typed.MISSING
    value=payload[name]
    if presence=='undefined' and value=={'$cat_presence':'undefined'}:
        return typed.UNDEFINED
    require(presence not in ('absent','undefined'),
            'value input incompatible with Presence '+name)
    if exact_values:value=_decode_vector_value(domain,value)
    require(in_domain(domain,value), 'input out of domain '+name)
    return value



def exact_runner_cases(model,vectors,cases):
    """Encode generated concrete values without changing model/vector identity.

    Non-value input Presence uses its existing operation-aware contract;
    an undefined coordinate is an explicit tag, not an ordinary record.
    """
    from catlib import runner_value
    fields={f['id']:f for f in model['fields']}
    result=[]
    for vector,case in zip(vectors['cases'],cases,strict=True):
        require(vector['id']==case['id'],'exact runner vector/case identity mismatch')
        _,_,presence=_vector_input_context(model,vector)
        def encode_map(values):
            return {k:runner_value.encode(v) for k,v in values.items()}
        inputs={k:(['undefined'] if presence[k]=='undefined'
                    else runner_value.encode(v)) for k,v in case['input'].items()}
        projected={**case,'input':inputs,'initial_state':encode_map(case['initial_state'])}
        if 'observations' in case:projected['observations']=encode_map(case['observations'])
        if 'observation_choices' in case:
            projected['observation_choices']=[encode_map(row) for row in case['observation_choices']]
        projected['allowed']=[{**alt,'state':encode_map(alt['state']),'output':encode_map(alt['output']),
            **({'relations':{k:result_membership_descriptor(r) for k,r in alt['relations'].items()}} if alt.get('relations') else {})}
            for alt in case['allowed']]
        result.append(projected)
    return result


def _explicit_vector_frames(model,fields,rule):
    from catlib.output_frame_contract import active_frames, declared_owners
    rows=model['output_frames']; owners=declared_owners(rows)
    operations=model.get('pi_operations',[])
    legacy_fields={k:f for k,f in fields.items() if f.get('source_pi') not in owners}
    legacy_ops=[op for op in operations if op['source_pi'] not in owners]
    legacy_overrides=[ov for ov in model.get('operation_presence',[]) if ov['field'] in legacy_fields]
    legacy=_provided_output_frames(legacy_fields,legacy_ops,legacy_overrides,rule['trigger'])
    require(legacy is not None or not any(f['role']=='output' for f in legacy_fields.values()),
            'explicit frames with unresolved legacy output transport')
    alternatives=[{**(legacy or {}),**active_frames(rows,operations,rule['trigger'],rule['id'],n)}
                  for n in range(1,len(rule['allowed'])+1)]
    require(bool(alternatives),'empty allowed result')
    return alternatives


def _vector_output_operations(model,test,fields,rule=None):
    overrides=model.get('operation_presence',[])
    declared=[x for x in overrides if fields[x['field']]['role']=='output']
    operations=model.get('pi_operations',[])
    frames=_provided_output_frames(fields,operations,overrides,test['trigger'])
    chosen=test.get('output_operation')
    if 'output_operations' in test:
        many=test['output_operations']
        require('output_operation' not in test,
                'vector.output_operation and output_operations are mutually exclusive')
        require(isinstance(many,list) and len(many)>1
                and all(isinstance(x,str) for x in many) and len(set(many))==len(many),
                'vector.output_operations requires distinct operation IDs')
        require(frames is not None and set(many)=={x['id'] for x in frames.values()},
                'vector.output_operations must match every source-bound provided operation for trigger')
        return frames
    require(frames is None or len(frames)<=1,
            'multiple source-bound providers require vector.output_operations')
    if frames == {}:
        require(chosen is None, 'inactive provided output frame cannot select an operation')
        return {}
    if declared or _nonrequired_output_ids(fields,overrides):
        require(chosen is not None,
                'nonrequired/operation-scoped output Presence requires vector.output_operation')
    if chosen is None:return {}
    ops=[x for x in operations if x['direction']=='provide'
         and (x.get('trigger') is None or x['trigger']==test['trigger'])]
    require(len(ops)==1 and ops[0]['id']==chosen,
            'vector.output_operation is not a unique provided operation for trigger')
    op=ops[0]
    require(all(x['source_pi']==op['source_pi'] for x in declared
                if x['operation']==op['id']),
            'output Presence override belongs to another PI')
    return {op['source_pi']:op}


def _vector_observation_context(model, trigger, fields, *, source_bindings=True):
    """Concrete test environment witnesses, not caller input or runtime evidence.

    Normative CLI independently checks the model against Source before selection.
    Retain the approved trigger-entry scope and proved restrictions here.
    """
    from catlib import semantic_transition_relation as relation
    from catlib import semantic_observation_relation as observation
    from catlib import semantic_structural_copy as copy_relation
    proofs=model.get('intrinsic_rule_proofs',[])
    if not any(f.get('role')=='observation' for f in fields.values()) and not any(
            p.get('requirement') in (relation.OBS_TOKEN,observation.TOKEN) for p in proofs):
        return [],[]
    defs={d['id']:d for d in model['definitions']}
    inventory=set();constraints=[];constraint_ids=[]
    def verified(proof):
        require(proof.get('status')=='passed' and proof.get('verification_contract')=='cat:intrinsic-model/v1'
                and proof.get('proof_method')=='cat:intrinsic-model/v1',
                'observation witness requires passed intrinsic proof')
        require(any(x.get('id')==proof.get('rule_id') and x.get('condition')==proof.get('scope')
                    and x.get('requirement')==proof.get('requirement')
                    and x.get('verification_contract')==proof.get('verification_contract')
                    and x.get('verification_status')=='intrinsic-proved'
                    and x.get('source_artifact')==proof.get('source_artifact')
                    and x.get('source_sha256')==proof.get('source_sha256')
                    and x.get('source_kind')=='domain-spec'
                    for x in model.get('rule_obligations',[]))
                and any(x.get('id')==proof.get('source_artifact') and x.get('kind')=='domain-spec'
                        and x.get('sha256')==proof.get('source_sha256')
                        and x.get('process')==model.get('process')
                        for x in model.get('normative_rule_inputs',[])),
                'observation proof is not bound to normative Source')
    for proof in proofs:
        token=proof.get('requirement');scope=proof.get('scope','')
        if token==relation.OBS_TOKEN:
            require(scope.startswith(relation.OBS_PREFIX),'invalid observed relation scope')
            try:spec=json.loads(scope[len(relation.OBS_PREFIX):],object_pairs_hook=relation._unique_object)
            except (ValueError,TypeError) as e:raise Blocked('invalid observed relation scope') from e
            require(isinstance(spec,dict),'invalid observed relation scope')
            if spec.get('trigger')!=trigger:continue
            verified(proof)
            required={'trigger','pi','operation','peer'}
            require(required<=spec.keys(),'incomplete observed relation scope')
            accept=[op for op in model.get('pi_operations',[]) if op.get('direction')=='accept' and op.get('trigger')==trigger]
            require(len(accept)==1 and accept[0].get('id')==spec['operation'] and accept[0].get('source_pi')==spec['pi'],
                    'observation witness accept scope mismatch')
            boundary=[b for b in model.get('pi_boundaries',[]) if b.get('artifact')==spec['pi']]
            require(len(boundary)==1 and peer_binding.match_operation(boundary[0].get('peers',[boundary[0].get('peer')]),accept[0].get('peer'),spec['peer'])=='static',
                    'observation witness peer scope mismatch')
            names=spec.get('observations')
            require(isinstance(names,list) and names and all(isinstance(n,str) for n in names) and len(set(names))==len(names),'invalid observation witness inventory')
            for name in names:
                field=fields.get(name,{})
                require(field.get('role')=='observation' and field.get('available_on')==[trigger] and field['domain']['type'] in ('boolean','enum'),
                        'unsupported observation witness domain or availability '+name)
                binding=observation.source_binding(field,trigger,model.get('pi_operations',[]),model.get('pi_boundaries',[]))
                require(binding is not None and all(binding[k]==spec[k] for k in required),
                        'observation witness source scope mismatch '+name)
                inventory.add(name)
        elif token in (copy_relation.TOKEN,collection_relation.TOKEN):
            prefix=copy_relation.PREFIX if token==copy_relation.TOKEN else collection_relation.PREFIX
            require(scope.startswith(prefix),'invalid structural relation scope')
            spec=json.loads(scope[len(prefix):],object_pairs_hook=relation._unique_object)
            if spec.get('trigger')!=trigger:continue
            names={n for n in used_refs(parse_expr_text(spec['relation']),defs) if fields.get(n,{}).get('role')=='observation'}
            if names:
                verified(proof)
                for name in names:
                    field=fields[name]
                    require(field.get('available_on')==[trigger] and copy_relation._supported_value(field['domain']), 'unsupported structural observation')
                    bind=observation.source_binding(field,trigger,model.get('pi_operations',[]),model.get('pi_boundaries',[]))
                    require(bind is not None and all(bind[k]==spec[k] for k in ('trigger','pi','operation','peer')),
                            'structural observation binding mismatch')
                    inventory.add(name)
        elif token==observation.TOKEN:
            require(scope.startswith(observation.PREFIX),'invalid observation constraint scope')
            cut,sep,expr=scope[len(observation.PREFIX):].partition(' ')
            require(sep and expr,'invalid observation constraint scope')
            if cut!=trigger:continue
            verified(proof);constraints.append(parse_expr_text(expr));constraint_ids.append(proof['rule_id'])
    check=model.get('coverage_checks',{}).get(trigger,{})
    require(set(constraint_ids)==set(check.get('observation_relation_rule_ids',[])),
            'observation constraint inventory differs from proved coverage')
    exprs=[*_active_pi_constraints(model,trigger),*_guard_invariant_exprs(proofs).values(),*constraints]
    for row in model['rules']:
        if row['trigger']==trigger:
            exprs.append(row['when'])
            exprs.extend(w['expr'] for out in row['allowed'] for w in out['write'])
    refs=set().union(*(used_refs(expr,defs) for expr in exprs)) if exprs else set()
    needed={n for n in refs if fields.get(n,{}).get('role')=='observation'}
    # A Source-bound observation is a coordinate, not an equality-profile
    # result. Use the same explicit scope check for general proved TCEs.
    # An existing declared intrinsic relation still requires its own proof;
    # the binding cannot replace a missing proof or an unproved Effect.
    if source_bindings and needed-inventory:
        obligation_ids={r['id'] for r in model.get('rule_obligations',[])
                        if r.get('verification_status')=='intrinsic-proved'
                        and r.get('requirement') in (relation.OBS_TOKEN,observation.TOKEN,copy_relation.TOKEN,collection_relation.TOKEN)}
        require(obligation_ids<={p.get('rule_id') for p in proofs},'observation relation proof inventory is incomplete')
        require(model.get('status')=='confirmed' and model.get('coverage_requirement')=='closed'
                and check.get('result')=='proved','observation witness requires proved closed trigger')
        require(all(model.get('effect_checks',{}).get(f"{r['source_artifact']}#{r['id']}:{n}:{i}:{w['target']}",{}).get('result')=='proved'
                    for r in model['rules'] if r['trigger']==trigger
                    for n,out in enumerate(r['allowed'],1) for i,w in enumerate(out['write'],1)),
                'observation witness requires proved Effects')
        for name in sorted(needed-inventory):
            field=fields[name]
            require(observation.source_binding(field,trigger,model.get('pi_operations',[]),model.get('pi_boundaries',[])) is not None,
                    'observation relation requires explicit proved finite observation binding for vectors: '+name)
            require(typed_domain_rule._resolved_carrier(field['domain']), 'unresolved observation Domain '+name)
            inventory.add(name)
    require(needed<=inventory and (not constraints or inventory),
            'observation relation requires explicit proved finite observation binding for vectors')
    if inventory:
        require(model.get('status')=='confirmed' and model.get('coverage_requirement')=='closed' and check.get('result')=='proved',
                'observation witness requires proved closed trigger')
    return sorted(inventory),constraints


def expand_cases(model, vectors):
    check_keys(vectors,['schema','process','cases'],optional=('selection_rule','semantic_value_transport'),where='vectors')
    require(vectors.get('semantic_value_transport') in (None,'cat-exact-values/v1'),'unsupported vector semantic value transport')
    exact_values=vectors.get('semantic_value_transport')=='cat-exact-values/v1'
    require(vectors['schema']==V and vectors['process']==model['process'],'vector version/Process mismatch')
    fields={f['id']:f for f in model['fields']}
    require(exact_values or not any(typed.has_rational_domain(f['domain']) for f in fields.values()),'exact rational vectors require explicit cat-exact-values/v1 carrier')
    inputs={f for f in fields if fields[f]['role']=='input'}
    states={f for f in fields if fields[f]['role']=='state'}
    cases=[]
    for test in vectors['cases']:
        check_keys(test,['id','trigger','input','state'],optional=('operation','output_operation','output_operations','observations'),where='test vector')
        ident(test['id'],'test ID');require(test['trigger'] in {t['id'] for t in model['triggers']},'unknown vector trigger')
        require(isinstance(test['input'],dict) and isinstance(test['state'],dict),'vector input/state must be objects')
        operation,bindings,presence_by_id=_vector_input_context(model,test)
        require(set(test['input'])<=inputs and set(test['state'])==states,
                'vector input includes undeclared fields or omits state')
        observation_ids,observation_constraints=_vector_observation_context(model,test['trigger'],fields)
        payload=test.get('observations',{})
        require(isinstance(payload,dict) and set(payload)==set(observation_ids) and ('observations' not in test or observation_ids),
                'vector observations must match the proved trigger inventory')
        env={}
        for name,val in payload.items():
            if exact_values:val=_decode_vector_value(fields[name]['domain'],val)
            require(in_domain(fields[name]['domain'],val),'observation out of domain '+name)
            env[name]=val
        # An explicit vector.operation resolves an otherwise ambiguous accept
        # operation without altering Source-level coverage/closure proofs.
        # The selected operation's Presence overrides must be used for this
        # witness, rather than discarding them because two accepts share a Trigger.
        active_inputs=(set(inputs) if 'pi_constraint_scopes' not in model or operation is None
                       else {name for name in inputs if fields[name].get('source_pi') in bindings})
        require(set(test['input'])<=active_inputs,
                'vector contains input from an inactive PI Operation')
        for name in sorted(active_inputs):
            field=fields[name]
            presence=presence_by_id[name]
            val=_vector_input_value(field['domain'],presence,test['input'],name,exact_values)
            if val is not typed.MISSING:env[name]=val
        for name,val in test['state'].items():
            if exact_values:val=_decode_vector_value(fields[name]['domain'],val)
            require(in_domain(fields[name]['domain'],val),f'{test["id"]}: {name} out of declared domain')
            env[name]=val
        defs={d['id']:d for d in model['definitions']}
        # Presence-aware expressions may inspect missing/undefined inputs. An
        # ordinary read still fails inside eval_expr and cannot become an oracle.
        require(all(eval_expr(c,env,defs) for c in _active_pi_constraints(model,test['trigger'])),
                f'{test["id"]}: violates PI combination constraint')
        require(all(eval_expr(c,env,defs) for c in _guard_invariant_exprs(model.get('intrinsic_rule_proofs',[])).values()),
                f'{test["id"]}: violates proved state invariant')
        require(all(eval_expr(c,env,defs) is True for c in observation_constraints),
                f'{test["id"]}: violates proved observation relation')
        rule=match_rules(model,test['trigger'],env)
        case_data=_expand_rule_case(model,test,fields,rule,env,states,exact_values)
        if observation_ids:
            case_data['observations']=payload
            if vectors.get('selection_rule')=='rule-witness/v1':
                from catlib.semantic_observation_relation import equivalent_witnesses
                choices=equivalent_witnesses(model,fields,rule,env,payload,observation_constraints,
                    case_data['allowed'],lambda trial:_expand_rule_case(
                        model,test,fields,rule,trial,states,exact_values)['allowed'])
                if len(choices)>1:case_data['observation_choices']=choices
        cases.append(case_data)
    unique([t['id'] for t in cases],'vector IDs')
    return cases

def _expand_rule_case(model,test,fields,rule,env,states,exact_values):
    """Expand all simultaneous outcomes at one legal cut, including provider frames."""
    explicit=bool(model.get('output_frames'))
    if explicit:
        alternative_frames=_explicit_vector_frames(model,fields,rule)
        inventory=sorted({op['id'] for frame in alternative_frames for op in frame.values()})
        require('output_operation' not in test and test.get('output_operations')==inventory,
                'vector.output_operations must equal explicit source-bound provider inventory (including empty)')
    else:output_frames=_vector_output_operations(model,test,fields,rule)
    defs={d['id']:d for d in model['definitions']}
    allowed=[]
    for index,out in enumerate(rule['allowed']):
        if explicit:output_frames=alternative_frames[index]
        constructive=[w for w in out['write'] if w['expr'].get('op')=='result-where' and len(w['expr'].get('args',[]))==4]
        require(len(constructive)<=1,'only one constructive relation per Outcome')
        relations={};record_results=None
        for w in constructive:
            scope=_proof_input_environment(fields,rule['trigger'],model.get('pi_operations',[]),model.get('operation_presence',[]))
            carrier=typed.parse(w['expr']['args'][0]['literal'])
            if carrier.get('type')=='record':
                try:
                    record_results=(w['target'],_constructive_record_values(w,scope,env,defs,rule['when']))
                except Blocked:
                    # Finite materialization is an optimization, never
                    # a requirement on the mathematical result carrier.
                    relations[w['target']]=_constructive_result_descriptor(w,scope,env,defs,rule['when'])
            else:relations[w['target']]=_constructive_result_descriptor(w,scope,env,defs,rule['when'])
        common=effect_assignments(out,env,defs,{w['target'] for w in out['write'] if w not in constructive})
        if record_results is not None:
            target,values=record_results
            common=[{**assignment,target:value} for assignment in common for value in values]
        for assignments in common:
            after={key:deepcopy(env[key]) for key in states}; emitted={}
            for target,val in assignments.items():
                require(in_domain(fields[target]['domain'],val),f'{test["id"]}: output {target} out of declared domain')
                if fields[target]['role']=='state':after[target]=val
                else:emitted[target]=val
            emitted_keys=set(emitted)|set(relations)
            if model.get('output_frames') or output_frames or _provided_output_frames(fields,model.get('pi_operations',[]),
                    model.get('operation_presence',[]),test['trigger']) == {}:
                require(all(fields[target].get('source_pi') in output_frames
                            for target in emitted_keys if fields[target]['role']=='output'),
                        'output Effect belongs to another provided PI')
                for field in fields.values():
                    owner=field.get('source_pi')
                    if field['role']!='output' or owner not in output_frames:
                        continue
                    output_operation=output_frames[owner]
                    pres=_vector_field_presence(model,output_operation,field)
                    require(pres!='undefined',
                            'undefined output effect requires explicit technology transport')
                    require(pres!='required' or field['id'] in emitted_keys,
                            'required output missing for operation '+output_operation['id']+': '+field['id'])
                    require(pres!='absent' or field['id'] not in emitted_keys,
                            'absent output emitted by operation '+output_operation['id']+': '+field['id'])
            allowed.append({'state':{k:(_encode_vector_value(fields[k]['domain'],v) if exact_values else v) for k,v in after.items()},'output':{k:(_encode_vector_value(fields[k]['domain'],v) if exact_values else v) for k,v in emitted.items()},'unchanged':out['unchanged'],'absent_outputs':out['absent_outputs'],
                            **({'relations':relations} if relations else {}),
                            **({'output_operations':sorted(op['id'] for op in output_frames.values())} if explicit else {})})
    case_data={'id':test['id'],'source_tce':rule['id'],'trigger':test['trigger'],
               'input':test['input'],'initial_state':test['state'],'allowed':allowed}
    if explicit:
        case_data['output_operations']=inventory
    elif len(output_frames)==1:
        case_data['output_operation']=next(iter(output_frames.values()))['id']
    elif output_frames:
        case_data['output_operations']=sorted(op['id'] for op in output_frames.values())
    return case_data


def _ordered_effect_witness_values(model, trigger, fields, guard_names, observed, presence, definitions):
    """Concrete values for guard-independent required structured fields only.

    The rule coverage and all Effect totality checks must already be proved.
    Witness selection is not a new proof of totality or implementation correctness.
    """
    from catlib.semantic_structural_copy import _example, _supported
    if (model.get('coverage_requirement') != 'closed'
            or model.get('coverage_checks', {}).get(trigger, {}).get('result') != 'proved'):
        return {}
    checks = model.get('effect_checks', {})
    refs = set()
    typed_refs = set()
    partition_refs = set()
    collection_ops = {}
    scoped={n:{**f,'presence':presence.get(n,f.get('presence','required'))}
            if f['role']=='input' else f for n,f in fields.items()}
    for rule in model['rules']:
        if rule['trigger'] != trigger:
            continue
        for n, outcome in enumerate(rule['allowed'], 1):
            for i, write in enumerate(outcome['write'], 1):
                target, expr = write['target'], write['expr']
                check = checks.get(f"{rule['source_artifact']}#{rule['id']}:{n}:{i}:{target}", {})
                if check.get('result') != 'proved':
                    return {}
                if expr.get('op') in ('sequence-append', 'sequence-swap', 'sequence-replace-member', 'record-value'):
                    if (check.get('proof_method') != 'typed-domain-closure/v1'
                            or _symbolic_effect_containment(expr, fields[target]['domain'], fields) is not True):
                        return {}
                    refs.update(used_refs(expr, definitions))
                elif expr in collection_relation.dynamic_expressions(model,rule,scoped):
                    names=used_refs(expr,definitions)
                    if names & guard_names or any(scoped[name].get('presence','required')!='required' for name in names):continue
                    refs.update(names);collection_ops[expr['args'][0]['ref']]=expr
                elif expr.get('op') == 'partition-offsets':
                    # A representative for a guard-independent bytes
                    # coordinate is an existential vector, not a universal
                    # proof. Re-establish the exact Effect proof and require
                    # readable inputs before selecting any witness.
                    if check.get('proof_method')!='typed-domain-closure/v1':
                        return {}
                    names=used_refs(expr,definitions)
                    if any(name not in scoped or scoped[name]['role'] not in ('input','state','observation')
                           or scoped[name].get('presence','required')!='required' for name in names):
                        return {}
                    if _symbolic_effect_containment(expr,fields[target]['domain'],
                                                    _guarded_effect_fields(scoped,rule['when']),rule['when']) is not True:
                        return {}
                    refs.update(names);partition_refs.update(names)
                elif typed_domain_rule.has_call(expr,definitions):
                    if check.get('proof_method')!='typed-domain-rule-structural/v1':
                        return {}
                    try:
                        if not typed_domain_rule.prove_effect(expr,fields[target]['domain'],scoped,
                                                              definitions,_typed_rule_symbolic,inspect_expr,rule['when']):
                            return {}
                    except (Blocked,ValueError,typed.DomainError,KeyError,TypeError):
                        return {}
                    names=used_refs(expr,definitions)
                    refs.update(names);typed_refs.update(names)
    if not refs:
        return {}
    values = {}
    for name, field in fields.items():
        domain = field['domain']
        shape = domain
        while shape.get('type') == 'reference' and shape.get('resolved') is True:
            shape = shape['of']
        if (field['role'] not in ('input', 'state') or name in guard_names
                or presence.get(name, 'required') != 'required'
                or (name in observed and name not in refs)):
            continue
        if name in typed_refs and shape.get('type') in ('json','instant'):
            from catlib import logical_guard
            palette=logical_guard.candidates(domain,[],definitions)
            if palette:values[name]=[palette[0]]
            continue
        if shape.get('type')=='bytes':
            if name not in partition_refs:continue
            from catlib import logical_guard
            palette=logical_guard.candidates(domain,[])
            sample=next((v for v in palette if v),None)
            if sample is not None and typed.contains(domain,sample):values[name]=[sample]
            continue
        if name in collection_ops:
            sample=collection_relation.example(domain,collection_ops[name],fields)
            if typed.contains(domain,sample):values[name]=[sample]
            continue
        if (shape.get('type') not in ('record', 'sequence')
                or not (_supported(domain) or name in typed_refs and typed_domain_rule.supported(domain))):
            continue
        try:
            if _supported(domain):
                sample = _example(domain, empty=name not in refs)
            else:
                # Pure typed structure: choose a legal concrete witness,
                # never use it to establish a universal Effect/Guard proof.
                from catlib import logical_guard
                palette=logical_guard.candidates(domain,[])
                if not palette:continue
                sample=next((v for v in palette if v),palette[0])
            if typed.contains(domain, sample):
                values[name] = [sample]
        except (ValueError, TypeError, KeyError, IndexError, RecursionError):
            continue
    return values


def _selection_fields(model, strategy):
    require(strategy == 'rule-witness/v1','unsupported test-selection rule: '+str(strategy))
    require(model.get('status')=='confirmed','normative vector selection requires confirmed TestModel')
    fields={f['id']:f for f in model['fields']}
    presence_inputs=[f['id'] for f in fields.values() if f['role']=='input'
                     and f.get('presence','required')!='required']
    presence_inputs.extend(x['operation']+':'+x['field']
                           for x in model.get('operation_presence',[])
                           if fields[x['field']]['role']=='input' and x['presence']!='required')
    if presence_inputs:
        checks=model.get('coverage_checks',{})
        require(model.get('coverage_requirement')=='closed'
                and not model.get('presence_unproven',[*presence_inputs])
                and bool(checks) and all(c.get('result')=='proved' for c in checks.values()),
                'non-required operation Presence lacks a source-backed finite closure proof')
    output_special=_nonrequired_output_ids(fields,model.get('operation_presence',[]))
    if output_special:
        checks=model.get('coverage_checks',{})
        require(model.get('coverage_requirement')=='closed'
                and model.get('presence_unproven')==[]
                and bool(checks) and all(x.get('result')=='proved' for x in checks.values()),
                'nonrequired output Presence needs proved operation and Effect frame')
    return fields, output_special


def _select_witnesses(model, fields, output_special):
    all_variable_ids=sorted(f for f in fields if fields[f]['role'] in ('input','state'))
    defs={d['id']:d for d in model['definitions']}
    witnesses={}
    for trigger in sorted(t['id'] for t in model['triggers']):
        operation,ambiguous=_presence_accepted_operation(model.get('pi_operations',[]),trigger)
        require(ambiguous is None,ambiguous or 'ambiguous operation')
        bindings=_input_operation_bindings(model.get('pi_operations',[]),trigger)
        presence={
            fid:_trigger_input_presence(field,bindings,model.get('operation_presence',[]))
            for fid,field in fields.items() if field['role']=='input'
        }
        output_overrides=[x for x in model.get('operation_presence',[])
                          if fields[x['field']]['role']=='output']
        provide_frames=None
        if not model.get('output_frames') and (output_overrides or output_special):
            provide_frames=_provided_output_frames(
                fields,model.get('pi_operations',[]),
                model.get('operation_presence',[]),trigger)
            require(provide_frames is not None,
                    'ambiguous provided output operation for deterministic vectors')
        observation_ids,observation_constraints=_vector_observation_context(model,trigger,fields)
        variable_ids=([name for name in all_variable_ids
                       if fields[name]['role']=='state' or operation is None
                       or 'pi_constraint_scopes' not in model
                       or fields[name].get('source_pi') in bindings])+observation_ids
        domains=[]
        rules_here=[r for r in model['rules'] if r['trigger']==trigger]
        constraints=[*_active_pi_constraints(model,trigger),*_guard_invariant_exprs(model.get('intrinsic_rule_proofs',[])).values(),*observation_constraints]
        predicates=[*constraints,*(r['when'] for r in rules_here)]
        observed=set().union(*(used_refs(expr,defs) for expr in predicates)) if predicates else set()
        for rule in rules_here:
            for outcome in rule['allowed']:
                for write in outcome['write']:
                    observed.update(used_refs(write['expr'],defs))
        guard_names=set().union(*(used_refs(predicate,defs) for predicate in predicates)) if predicates else set()
        from catlib import logical_guard
        logical_mode=model.get('coverage_checks',{}).get(trigger,{}).get('proof_method')==logical_guard.METHOD
        # Guard-independent coordinates do not need a universal value partition
        # to select a legal concrete test. Use the existing typed candidate
        # generator only after closed coverage and all Effects are proved.
        checks=model.get('effect_checks',{})
        independent_witness=(model.get('coverage_requirement')=='closed'
            and model.get('coverage_checks',{}).get(trigger,{}).get('result')=='proved'
            and all(checks.get(f"{r['source_artifact']}#{r['id']}:{n}:{i}:{w['target']}",{}).get('result')=='proved'
                for r in rules_here for n,o in enumerate(r['allowed'],1)
                for i,w in enumerate(o['write'],1)))
        projected=_record_projection_values(fields,variable_ids,predicates,presence,defs,
            [w['expr'] for r in rules_here for outcome in r['allowed'] for w in outcome['write']],
            guard_only=independent_witness)
        integer_pair=_integer_reference_equality_values(
            fields,guard_names,predicates,presence,defs)
        integer_range=({} if integer_pair else _integer_reference_range_values(
            fields,guard_names,predicates,presence,defs))
        raw_count=__import__('math').prod(len(v) if v is not None else 1 for v in
            (_presence_cases(fields[k]['domain'],presence[k]) if k in presence
             else typed.finite_values(fields[k]['domain']) for k in variable_ids)) if integer_pair else 0
        real_range=_real_reference_range_values(fields,guard_names,predicates,presence,defs)
        linear_range=_linear_order_values(fields,guard_names,predicates,presence,defs)
        string_pair=_string_reference_values(fields,guard_names,predicates,presence)
        nullable_pair=semantic_string_partition.nullable_reference_cells({n:fields[n]['domain'] for n in guard_names},predicates,presence)
        from catlib.semantic_structural_copy import witness_values
        copy_values=witness_values(model,trigger,fields,guard_names,observed,presence)
        ordered_values=_ordered_effect_witness_values(model,trigger,fields,guard_names,observed,presence,defs)
        if logical_mode:
            scope={n:{**fields[n],'presence':presence.get(n,'required')} for n in guard_names}
            require(all(logical_guard.guarded_presence_reads(predicate,scope) for predicate in predicates),
                    'logical Guard witness requires readable fields at their evaluated cuts')
        for field_id in variable_ids:
            if logical_mode and field_id in guard_names:
                pr=presence.get(field_id,'required')
                values=logical_guard.field_candidates({**fields[field_id],'presence':pr},predicates,defs)
                require(values,'logical Guard witness domain is empty: '+field_id)
                domains.append(values);continue
            if projected:
                domains.append(projected[field_id]);continue
            field=fields[field_id]
            values=(_presence_cases(field['domain'],presence[field_id])
                    if field_id in presence else typed.finite_values(field['domain']))
            if field_id in string_pair:values=string_pair[field_id]
            if field_id in nullable_pair:values=nullable_pair[field_id]
            if field_id in integer_range:
                values=integer_range[field_id]
            if field_id in real_range:
                values=real_range[field_id]
            if field_id in linear_range:
                values=linear_range[field_id]
            if values is None and field_id in presence and presence[field_id]=='optional' and field_id not in observed:
                # The omission is a valid witness of an unobserved optional
                # value; it is not a sample used as a finite-domain proof.
                values=[typed.MISSING]
            if values is None and (field_id not in presence
                                   or presence[field_id]=='required'):
                values=semantic_interval_partition.integer_partition_values(
                    field['domain'],field_id,predicates,allow_unused=True)
            if values is None and (field_id not in presence
                                   or presence[field_id]=='required'):
                values=semantic_string_partition.string_partition_values(
                    field['domain'],field_id,predicates,allow_unused=True)
            if values is None and (field_id not in presence or presence[field_id]=='required'):
                values=semantic_string_partition.nullable_null_partition(field['domain'],field_id,predicates)
            if values is None and (field_id not in presence or presence[field_id]=='required'):
                values=semantic_interval_partition.real_partition_values(field['domain'],field_id,predicates,allow_unused=True)
            if values is None and (field_id not in presence or presence[field_id]=='required'):
                values=semantic_interval_partition.rational_partition_values(field['domain'],field_id,predicates,allow_unused=True)
            if values is None and (field_id not in presence or presence[field_id]=='required'):
                values=semantic_interval_partition.sequence_length_values(field['domain'],field_id,predicates)
            if values is None and (field_id not in presence or presence[field_id]=='required'):
                integer_domains={n:fields[n]['domain'] for n in guard_names
                                 if presence.get(n,'required')=='required'
                                 and n not in integer_pair and n not in integer_range and n not in linear_range}
                values=semantic_interval_partition.sequence_index_length_values(field['domain'],field_id,predicates,integer_domains)
            if values is None and (field_id not in presence or presence[field_id]=='required'):
                values=semantic_interval_partition.utf16_length_values(field['domain'],field_id,predicates)
            if values is None and presence.get(field_id)=='optional':
                present=semantic_interval_partition.integer_partition_values(
                    field['domain'],field_id,predicates,allow_unused=True,allow_presence=True)
                if present is None:
                    present=semantic_string_partition.string_partition_values(
                        field['domain'],field_id,predicates,allow_unused=True,allow_presence=True)
                if present is not None:values=[typed.MISSING,*present]
            if field_id in integer_pair and (values is None or raw_count>65536):
                values=integer_pair[field_id]
            if values is None and field['domain'].get('type')=='rational' and field_id not in guard_names and presence.get(field_id,'required')=='required':
                values=[Fraction(0)]
            if values is None and field_id in copy_values:
                values=copy_values[field_id]
            if values is None and field_id in ordered_values:
                values=ordered_values[field_id]
            if values is None and logical_mode and presence.get(field_id,'required')=='required':
                values=logical_guard.candidates(field['domain'],predicates,defs)
            if values is None and independent_witness and field_id not in guard_names and presence.get(field_id,'required')=='required':
                palette=[v for v in logical_guard.candidates(field['domain'],[],defs) if typed.contains(field['domain'],v)]
                if palette:values=[next((v for v in palette if v),palette[0])]
            require(values is not None,
                    'rule-witness/v1 cannot enumerate or soundly partition domain/Presence of '+field_id)
            require(values,'test-selection domain is empty: '+field_id)
            domains.append(values)
        # Logical Guard closure already searches only its free coordinates.
        # Independent coordinates still need legal concrete values for the
        # selected Effect, but cannot change reachability. Avoid multiplying
        # the bounded existential search by irrelevant candidate palettes.
        if logical_mode and independent_witness:
            domains=[d if name in guard_names else d[:1]
                     for name,d in zip(variable_ids,domains)]
        combinations=__import__('math').prod(len(x) for x in domains)
        cache=None
        if logical_mode:
            selected=itertools.islice(logical_guard.witness_rows(domains),logical_guard.LIMIT)
        elif combinations>65536:
            require(model.get('coverage_requirement')=='closed'
                    and model.get('coverage_checks',{}).get(trigger,{}).get('result')=='proved',
                    'large test-selection requires proved source-bound Guard coverage')
            cache=_large_finite_predicate_cache(variable_ids,domains,predicates,defs)
            if cache is None:
                from catlib.finite_truth_masks import truth_masks, row_indices, first_indices
                masks=truth_masks(variable_ids,domains,constraints,[r['when'] for r in rules_here],
                                  defs,eval_expr,used_refs,Blocked)
                require(masks is not None,'test-selection exceeds configured 65536 combinations and factorized proof budget')
                accepted,hits=masks;seen=0
                for hit in hits:
                    require(hit and not (seen&hit),'confirmed TestModel has empty or overlapping Guard region')
                    seen|=hit
                require(seen==accepted,'confirmed TestModel has uncovered Guard region')
                indices=sorted(next(first_indices(hit,1)) for hit in hits)
                selected=[tuple(d[j] for d,j in zip(domains,row_indices(i,domains))) for i in indices]
            else:selected=None
        else:selected=None
        rows=(selected if selected is not None else
              itertools.product(*(range(len(d)) for d in domains)) if cache is not None
              else itertools.product(*domains))
        for values in rows:
            if cache is not None:
                if not all(fn(values) for fn in cache[:len(constraints)]):continue
                hit=[r for r,fn in zip(rules_here,cache[len(constraints):]) if fn(values)]
                env=None
            else:
                env=dict(zip(variable_ids,values))
                if not all(eval_expr(c,env,defs) for c in constraints):continue
                hit=[r for r in rules_here if eval_expr(r['when'],env,defs)]
            require(len(hit)==1,f'confirmed TestModel selection found {len(hit)} rules at {trigger}')
            rule=hit[0]
            if rule['id'] in witnesses:continue
            if env is None:env={k:d[i] for k,d,i in zip(variable_ids,domains,values)}
            sample={
                'id':'case.'+rule['id'],'trigger':trigger,
                'input':{key:({'$cat_presence':'undefined'} if env[key] is typed.UNDEFINED else _encode_vector_value(fields[key]['domain'],env[key]))
                         for key in variable_ids if fields[key]['role']=='input'
                         and env[key] is not typed.MISSING},
                'state':{key:_encode_vector_value(fields[key]['domain'],env[key]) for key in variable_ids if fields[key]['role']=='state'}
            }
            if observation_ids:sample['observations']={key:_encode_vector_value(fields[key]['domain'],env[key]) for key in observation_ids}
            if operation is not None and any(value!='required' for value in presence.values()):
                sample['operation']=operation['id']
            if model.get('output_frames'):
                sample['output_operations']=sorted({op['id'] for frame in _explicit_vector_frames(model,fields,rule) for op in frame.values()})
            elif provide_frames:
                if len(provide_frames)==1:
                    sample['output_operation']=next(iter(provide_frames.values()))['id']
                else:
                    sample['output_operations']=sorted(op['id'] for op in provide_frames.values())
            witnesses[rule['id']]=sample
            if logical_mode and all(r['id'] in witnesses for r in rules_here):break
    return witnesses


def _emit_vectors(model, strategy, fields, witnesses):
    missing=[r['id'] for r in model['rules'] if r['id'] not in witnesses]
    require(not missing,'test-selection produced no witness for TestModel rule(s): '+str(missing))
    vectors={'schema':V,'process':model['process'],'selection_rule':strategy,
            'cases':[],
            **({'semantic_value_transport':'cat-exact-values/v1'} if any(_exact_value_kind(f['domain'],exact_runner=True) or typed.has_rational_domain(f['domain']) for f in fields.values()) else {})}
    allocated={sample['id'] for sample in witnesses.values()}
    for rule in model['rules']:
        sample=witnesses[rule['id']];vectors['cases'].append(sample)
        count=0
        for expr in collection_relation.dynamic_expressions(model,rule,fields):
            source=expr['args'][0]['ref'];selector=expr['args'][2]['ref']
            source_role=fields[source]['role'];selector_role=fields[selector]['role']
            if source not in sample[source_role] or selector not in sample[selector_role]:continue
            for rows,value in collection_relation.contrast_values(fields[source]['domain'],expr,fields):
                candidate=deepcopy(sample)
                candidate[source_role][source]=_encode_vector_value(fields[source]['domain'],rows)
                candidate[selector_role][selector]=_encode_vector_value(fields[selector]['domain'],value)
                if any(all(typed.same(candidate[k],previous[k]) for k in ('input','state'))
                       for previous in vectors['cases'] if previous['trigger']==sample['trigger']):continue
                count+=1;identifier=sample['id']+'.filter.'+str(count)
                while identifier in allocated:count+=1;identifier=sample['id']+'.filter.'+str(count)
                candidate['id']=identifier
                # Re-run canonical typed input, Guard, and Outcome evaluation
                # rather than bypassing constraints or trusting a witness.
                expanded=expand_cases(model,{**vectors,'cases':[candidate]})
                require(expanded[0]['source_tce']==rule['id'],'dynamic filter contrast changed Rule')
                allocated.add(identifier);vectors['cases'].append(candidate)
    return vectors


def selection_vectors(model, strategy='rule-witness/v1'):
    fields, output_special = _selection_fields(model, strategy)
    witnesses = _select_witnesses(model, fields, output_special)
    return _emit_vectors(model, strategy, fields, witnesses)


ACTION_TRANSPORT='cat-driver-actions/v1'


def _check_action_transport(model,binding):
    """Only explicit same-execution observation of declared external effects."""
    from catlib import runner_value
    transport=binding.get('action_transport')
    require(transport in (None,ACTION_TRANSPORT),'unsupported action transport binding')
    if transport is None:return False
    require(binding.get('semantic_value_transport')==runner_value.VERSION,
            'action transport requires exact runner values')
    require(binding.get('capability_scope') is None,'action transport cannot exclude capabilities')
    actions=[f for f in model['fields'] if f['role']=='action']
    require(actions,'action transport requires declared action capability')
    require(all(isinstance(f.get('target'),str) and f['target'] for f in actions),
            'action transport requires declared action targets')
    return True


def _check_observation_transport(model, binding, expected):
    """Admit only proved finite trigger-entry observations to a test adapter.

    The driver reports what it actually observed in its controlled execution;
    this is not independent runtime/provider evidence for implementation closure.
    """
    transport=binding.get('observation_transport')
    require(transport in (None,expected),'unsupported observation transport binding')
    if transport is None:return False
    fields={f['id']:f for f in model['fields']}
    observations={f['id'] for f in fields.values() if f['role']=='observation'}
    require(observations and (binding.get('action_transport')==ACTION_TRANSPORT or not any(f['role']=='action' for f in fields.values())),
            'observation transport requires finite observations and no unsupported action capabilities')
    inventory=set()
    for trigger in model['triggers']:
        ids,_=_vector_observation_context(model,trigger['id'],fields,source_bindings=False)
        inventory.update(ids)
    # Unused capabilities supply no witness. Still reject an unbound or
    # mis-scoped declaration instead of silently dropping an unknown ID.
    from catlib.semantic_observation_relation import source_binding
    triggers={t['id'] for t in model['triggers']}
    for name in observations-inventory:
        field=fields[name];cuts=field.get('available_on',[])
        require(len(cuts)==1 and cuts[0] in triggers and
                source_binding(field,cuts[0],model.get('pi_operations',[]),model.get('pi_boundaries',[])) is not None,
                'observation transport requires proved source-bound inventory for every declared observation')
    require(binding.get('capability_scope') is None,
            'observation transport cannot be combined with PI-only-unverified scope')
    return True


def resolve_test_renderer(binding_path, framework=None, technologies=None):
    require(binding_path is not None, 'test renderer requires explicit driver binding')
    binding=json.loads(Path(binding_path).read_text(encoding='utf-8'))
    try:
        name, row = test_renderers.select(ROOT, binding, framework=framework, technologies=technologies)
        module, path = test_renderers.load(ROOT, name, row)
    except (RuntimeBlocked, ValueError) as exc:
        raise Blocked(str(exc)) from exc
    return binding, module, path


def render_selected_tests(model, vectors, binding, renderer):
    try:
        return renderer.emit(model, vectors, binding, sys.modules[__name__])
    except ValueError as exc:
        raise Blocked(str(exc)) from exc


def emit_tests(model, vectors, binding_path, framework=None, technologies=None):
    binding, renderer, _ = resolve_test_renderer(binding_path, framework, technologies)
    return render_selected_tests(model, vectors, binding, renderer)


# Compatibility entrypoints for existing callers; dispatch is catalogue-driven.
def emit_vitest(model, vectors, binding_path):
    require(binding_path is not None, 'Vitest renderer requires explicit JSON/instant binding and driver binding')
    return emit_tests(model, vectors, binding_path, 'vitest')


def emit_junit(model, vectors, binding_path):
    return emit_tests(model, vectors, binding_path, 'junit')


def _vitest_renderer():
    rows = test_renderers.catalogue(ROOT)
    return test_renderers.load(ROOT, 'vitest', rows['vitest'])[0].render_vitest


def make_queue(model, vectors, model_bytes, vector_bytes):
    require(model.get('status') == 'confirmed', 'normative Queue requires confirmed TestModel')
    cases = expand_cases(model, vectors)
    require(cases, 'Queue requires at least one concrete vector')
    covered={case['source_tce'] for case in cases}
    missing=sorted({r['id'] for r in model['rules']}-covered)
    require(not missing, 'test-selection omitted TestModel rule(s): '+str(missing))
    items = []
    for order, case in enumerate(cases, 1):
        items.append({'id': case['id'], 'model_ref': case['source_tce'], 'vector_ref': case['id'],
                      'order': order, 'status': 'current' if order == 1 else 'pending',
                      'evidence_ref': None})
    return {'schema': Q, 'process': model['process'],
            'model_sha256': hashlib.sha256(model_bytes).hexdigest(),
            'vectors_sha256': hashlib.sha256(vector_bytes).hexdigest(),
            'items': items}


def validate_queue(queue, model, vectors, model_bytes, vector_bytes):
    check_keys(queue, ['schema','process','model_sha256','vectors_sha256','items'], where='TDD Execution Queue')
    require(queue['schema'] == Q and queue['process'] == model['process'], 'Queue version/Process mismatch')
    require(queue['model_sha256'] == hashlib.sha256(model_bytes).hexdigest(), 'Queue is stale: TestModel changed')
    require(queue['vectors_sha256'] == hashlib.sha256(vector_bytes).hexdigest(), 'Queue is stale: vectors changed')
    require(isinstance(queue['items'], list), 'Queue items must be array')
    # Re-derive source TCE identity from every concrete vector, including
    # pending/done items. The SHA of the vector file authenticates the vector
    # set, but must not be used to trust the Queue's mutable references.
    expected_cases = expand_cases(model, vectors)
    expected_by_id = {case['id']:case['source_tce'] for case in expected_cases}
    require(len(queue['items']) == len(expected_cases),
            'Queue vectors do not match complete test selection')
    seen_vectors = set()
    seen = set(); current = []
    last_order = 0
    for item in queue['items']:
        check_keys(item, ['id','model_ref','vector_ref','order','status','evidence_ref'], where='Queue item')
        ident(item['id'], 'Queue item ID')
        require(item['id'] not in seen, 'duplicate Queue item ID'); seen.add(item['id'])
        require(item['vector_ref'] in expected_by_id, 'Queue item references unknown vector')
        require(item['vector_ref'] not in seen_vectors,
                'Queue vectors do not match: duplicate vector_ref')
        seen_vectors.add(item['vector_ref'])
        require(item['model_ref'] == expected_by_id[item['vector_ref']],
                'Queue model_ref does not match vector-derived TestModel rule')
        require(item['id'] == item['vector_ref'],
                'Queue item ID must equal its vector_ref')
        require(type(item['order']) is int and item['order'] > last_order,
                'Queue order must be strictly increasing integers')
        last_order = item['order']
        require(item['status'] in ('pending','current','done','blocked'), 'Queue status invalid')
        require(item['evidence_ref'] is None or isinstance(item['evidence_ref'], str), 'Queue evidence_ref invalid')
        if item['status'] == 'current': current.append(item)
    require(seen_vectors == set(expected_by_id),
            'Queue vectors do not match complete test selection')
    require([item['vector_ref'] for item in queue['items']] ==
            [case['id'] for case in expected_cases] and
            [item['order'] for item in queue['items']] ==
            list(range(1, len(expected_cases)+1)),
            'Queue order or vector sequence differs from deterministic selection')
    require(len(current) <= 1, 'Queue may contain at most one current item')
    return current[0] if current else None


def current_vectors(model, vectors, queue, model_bytes, vector_bytes):
    current = validate_queue(queue, model, vectors, model_bytes, vector_bytes)
    require(current is not None, 'Queue has no current item')
    chosen = [x for x in vectors['cases'] if x['id'] == current['vector_ref']]
    require(len(chosen) == 1, 'current Queue vector must resolve exactly once')
    probe = expand_cases(model, {**vectors, 'cases': chosen})[0]
    require(probe['source_tce'] == current['model_ref'], 'Queue model_ref does not match vector-derived TestModel rule')
    return {**vectors, 'cases': chosen}

def format_domain(d, language='en'):
    t=d['type']
    if t=='reference':return ('型参照<' if language=='ja' else 'ref<')+d['name']+'>'
    if t=='null':return '明示null' if language=='ja' else 'null'
    if t=='json':return ('JSON値' if d['root']=='value' else 'JSONオブジェクト') if language=='ja' else ('json' if d['root']=='value' else 'json-object')
    if t=='instant':return '瞬間値' if language=='ja' else 'instant'
    if t=='rational':return '有理数' if language=='ja' else 'rational'
    names={'ja':{'boolean':'真偽','integer':'整数','string':'文字列','set':'集合','sequence':'列','enum':'列挙'},
           'en':{'boolean':'boolean','integer':'integer','string':'string','set':'set','sequence':'sequence','enum':'enum'}}[language]
    if t=='boolean':return names['boolean']
    if t=='integer':
        if d.get('min') is None and d.get('max') is None:return names['integer']
        return names['integer']+'['+(decimal_integer.format_int(d['min']) if 'min' in d else '')+'..'+(decimal_integer.format_int(d['max']) if 'max' in d else '')+']'
    if t=='string':
        if d.get('format','any')=='any':return names['string']
        fmt='安全符号付き整数' if language=='ja' and d['format']=='safe-signed-integer' else d['format']
        return names['string']+'<'+fmt+'>'
    if t in ('set','sequence'):
        element=d['element']
        return f"{names[t]}<{format_domain(element,language) if isinstance(element,dict) else names[element]}>"
    if t=='enum':return names['enum']+'{' + ', '.join(_format_literal(v,language) for v in d['values']) + '}'
    if t=='bytes':return 'バイト列' if language=='ja' else 'bytes'
    if t=='real':return ('実数' if language=='ja' else 'real')+('['+(decimal_integer.format_int(d['min']) if type(d.get('min')) is int else str(d.get('min','')))+'..'+(decimal_integer.format_int(d['max']) if type(d.get('max')) is int else str(d.get('max','')))+']' if 'min' in d or 'max' in d else '')
    if t=='nullable':return format_domain(d['of'],language)+('またはnull' if language=='ja' else '|null')
    if t=='union':return 'Union<'+', '.join(format_domain(x,language) for x in d['variants'])+'>'
    if t=='record':
        if 'name' in d:return ('レコード<' if language=='ja' else 'record<')+d['name']+'>'
        return ('レコード<' if language=='ja' else 'record<')+','.join(
            f['id']+('['+f['presence']+']' if f.get('presence','required')!='required' else '')+
            (':'+format_domain(f['domain'],language) if f['domain']['type']!='unknown' else '')
            for f in d['fields'])+'>'
    raise Blocked('unknown domain for rendering')


def _format_literal(v, language='en'):
    if v is True:return '真' if language=='ja' else 'true'
    if v is False:return '偽' if language=='ja' else 'false'
    if v is None:return 'なし' if language=='ja' else 'null'
    if isinstance(v,str):return decimal_integer.dumps(v,ensure_ascii=False)
    if isinstance(v,list):return '['+', '.join(_format_literal(x,language) for x in v)+']'
    return decimal_integer.format_int(v) if type(v) is int else str(v)


def format_expr(expr, params=(), language='en'):
    if 'literal' in expr:return _format_literal(expr['literal'],language)
    if 'ref' in expr:
        ref=expr['ref']
        return ref[6:] if ref.startswith('param.') and ref[6:] in params else ref
    op=expr['op'];args=[format_expr(x,params,language) for x in expr['args']]
    if op=='member':
        require(set(expr)=={'op','args'} and len(args)==2 and set(expr['args'][0])=={'ref'}
                and set(expr['args'][1])=={'literal'} and isinstance(expr['args'][1]['literal'],str),'invalid projected Model expression')
        return 'member['+args[0]+', '+args[1]+']'
    symbols={'eq':'==','ne':'!=','lt':'<','le':'<=','gt':'>','ge':'>=','add':'+','sub':'-','mul':'*','div':'/','mod':'%'}
    if op in symbols:return '('+(' '+symbols[op]+' ').join(args)+')'
    if op=='record-value':return '{'+', '.join(k+': '+v for k,v in zip(args[::2],args[1::2]))+'}'
    if op in ('and','or'):
        word={'and':('かつ' if language=='ja' else 'and'),'or':('または' if language=='ja' else 'or')}[op]
        return '('+(' '+word+' ').join(args)+')'
    if op=='not':return ('否定('+args[0]+')') if language=='ja' else '(not '+args[0]+')'
    if op in ('is-missing','is-undefined','is-present'):
        return op.replace('-','_')+'('+args[0]+')'
    funcs_en={'partition-offsets':'partition_offsets','sequence-flatten':'sequence_flatten','radix-match':'radix_match','radix-decode':'radix_decode','radix-encode':'radix_encode','sequence-slice':'sequence_slice','sequence-concat':'sequence_concat','bytes-equal':'bytes_equal','bytes-octets':'bytes_octets','octets-bytes':'octets_bytes','result-where':'result_where','all-indices':'all_indices','any-indices':'any_indices','sum-indices':'sum_indices','fold-sequence':'fold_sequence','if-value':'if_value','equal-for-all':'equal_for_all','filter-map-indices':'filter_map_indices','min-indices':'min_indices','max-indices':'max_indices','rational':'rational','floor':'floor','abs':'abs','length':'length','utf16-length':'utf16_length','concat':'concat','to-int':'to_int','set-add':'set_add','set-remove':'set_remove','sequence-at':'sequence_at','record-get':'record_get','sequence-append':'sequence_append','sequence-swap':'sequence_swap','sequence-replace-member':'sequence_replace_member'}
    funcs_ja={'partition-offsets':'区画境界','sequence-flatten':'列平坦化','radix-match':'基数一致','radix-decode':'基数復号','radix-encode':'基数符号化','sequence-slice':'列区間','sequence-concat':'列連結','bytes-equal':'バイト列等値','bytes-octets':'オクテット列','octets-bytes':'バイト列化','result-where':'結果関係','all-indices':'添字全称','any-indices':'添字存在','sum-indices':'添字総和','fold-sequence':'fold_sequence','if-value':'if_value','equal-for-all':'equal_for_all','filter-map-indices':'添字内包','min-indices':'添字最小','max-indices':'添字最大','rational':'有理数','floor':'floor','abs':'abs','length':'長さ','utf16-length':'UTF16長','concat':'連結','to-int':'整数化','set-add':'集合追加','set-remove':'集合削除','sequence-at':'列参照','record-get':'項目参照','sequence-append':'列追加','sequence-swap':'列交換','sequence-replace-member':'列項目更新'}
    if op=='call':return expr['name']+'('+', '.join(args)+')'
    if op in semantic_standard.OPS or op in collection_relation.PURE_OPERATORS or op in json_time.JSON_SHAPE_OPERATORS or op in ('utf16-all-in','utf16-prefix','utf16-trim','ecma-regex-test','ascii-lower'):return op.replace('-','_')+'('+', '.join(args)+')'
    funcs=funcs_ja if language=='ja' else funcs_en
    if op in funcs:return funcs[op]+'('+', '.join(args)+')'
    raise Blocked('unknown expression for rendering '+op)


def _md(value):
    return str(value).replace('\\','\\\\').replace('|','\\|').replace('\n','<br>')


def render_model_markdown(model):
    lang=model.get('language','en')
    ja=lang=='ja'
    title='テストモデル' if ja else 'Test Model'
    lines=['---',f"schema: {model['schema']}",f"process: {model['process']}",f"status: {model['status']}",
           f"semantic_authority: {model['semantic_authority']}",f"language: {lang}",*( [f"normalized_ir: {model['normalized_ir']}"] if model.get('normalized_ir') else []),'---','',f"# {title}: {model['process']}",'']
    h_source=('出典Artifact','Artifact ID','種別','SHA-256') if ja else ('Source artifacts','Artifact ID','Kind','SHA-256')
    lines += [f'## {h_source[0]}','',f'| {h_source[1]} | {h_source[2]} | {h_source[3]} |','| --- | --- | --- |']
    records=model.get('source_records')
    if records is None:
        records=[{'id':aid,'kind':kind,'sha256':digest} for aid,(kind,digest) in zip(model['source_artifacts'],model['source_sha256'].items())]
    for rec in records:lines.append(f"| {_md(rec['id'])} | {_md(rec['kind'])} | `{rec['sha256']}` |")
    # Source-bound CommonRule/DomainSpec inventory is normative data, not a
    # comment on TCE behavior. The Markdown Model must retain the same
    # ownership, meaning and unresolved proof status as the JSON Model.
    lines += ['',('## 規範Rule出典' if ja else '## Normative rule sources'),'',
              ('| 出典ID | 種別 | 宣言元Process | SHA-256 |' if ja else
               '| Source ID | Kind | Declaring Process | SHA-256 |'),
              '| --- | --- | --- | --- |']
    for source in model.get('normative_rule_inputs',[]):
        lines.append(f"| {_md(source['id'])} | {_md(source['kind'])} | "
                     f"{_md(source['process'])} | `{source['sha256']}` |")
    # A responsibility is Source semantics, not a reviewer waiver.
    explicit_responsibility=any(r.get('responsibility') for r in model.get('rule_obligations',[]))
    lines += ['',('## 規範Rule義務' if ja else '## Normative rule obligations'),'',
              ('| ID | 出典Artifact | 出典種別 | 適用条件 | 要求 | 検証契約 | 検証状態 | 出典SHA-256 | 適用範囲束縛 |' if ja else
               '| ID | Source artifact | Source kind | Condition | Requirement | Verification contract | Verification status | Source SHA-256 | Scope binding |'),
              '| --- | --- | --- | --- | --- | --- | --- | --- | --- |']
    if explicit_responsibility:
        lines[-2]+=(' 責務 |' if ja else ' Responsibility |')
        lines[-1]+=' --- |'
    for rule in model.get('rule_obligations',[]):
        scope=rule.get('scope_binding')
        scope_text=('—' if scope is None else
                    json.dumps(scope,sort_keys=True,ensure_ascii=False,separators=(',',':')))
        lines.append(f"| {_md(rule['id'])} | {_md(rule['source_artifact'])} | "
                     f"{_md(rule['source_kind'])} | {_md(rule['condition'])} | {_md(rule['requirement'])} | "
                     f"{_md(rule['verification_contract'])} | "
                     f"{_md(rule.get('verification_status','unverified'))} | "
                     f"{_md(rule.get('source_sha256') or '—')} | {_md(scope_text)} |")
        if explicit_responsibility:
            lines[-1]+=' '+_md(rule.get('responsibility',semantic_rules.MODEL_RESPONSIBILITY))+' |'
    # Exact typed declarations are not equivalent to display-only Domain names.
    # Preserve full resolved definitions, including their Source and SHA.
    lines += ['',('## 解決済み名前付き型' if ja else '## Resolved named types'),'',
              '```json',json.dumps(model.get('named_type_definitions',[]),
                  ensure_ascii=False,sort_keys=True,indent=2),'```']
    # Operations can override the base PI Presence for a particular Trigger.
    lines += ['',('## 操作別Presence' if ja else '## Operation presence'),'',
              ('| 操作 | フィールド | Presence | 出典PI |' if ja else
               '| Operation | Field | Presence | Source PI |'),
              '| --- | --- | --- | --- |']
    for entry in model.get('operation_presence',[]):
        lines.append('| '+' | '.join(_md(entry[key]) for key in
            ('operation','field','presence','source_pi'))+' |')
    if model.get('output_frames'):
        lines += ['',('## 提供出力フレーム' if ja else '## Output frames'),'','```json',
                  json.dumps(model['output_frames'],ensure_ascii=False,sort_keys=True,indent=2),'```']
    lines += ['',('## 観測利用可能時点' if ja else '## Observation availability'),'',
              ('| 観測ID | 出典 | 利用可能な起点(JSON) |' if ja else
               '| Observation ID | Source | Available on (JSON) |'),
              '| --- | --- | --- |']
    for entry in model['fields']:
        if entry['role']!='observation':continue
        available=(entry['available_on'] if 'available_on' in entry else None)
        lines.append(f"| {_md(entry['id'])} | {_md(entry['source'])} | "+
                     '`'+json.dumps(available,ensure_ascii=False,separators=(',',':'))+'` |')
    actions=[f for f in model['fields'] if f['role']=='action']
    if actions:
        lines += ['',('## 作用先' if ja else '## Action targets'),'',
                  ('| 作用ID | 対象 |' if ja else '| Action ID | Target |'),'| --- | --- |']
        for action in actions:
            lines.append(f"| {_md(action['id'])} | {_md(action['target'])} |")
    # Only established Source-bound intrinsic structural predicates can have
    # proof certificates. Preserve the entire certificate in readable Models;
    # a Rule's `intrinsic-proved` label alone cannot prove its predicate.
    lines += ['',('## 内在Rule証明' if ja else '## Intrinsic rule proofs'),'',
              ('| Rule ID | 出典Artifact | 出典SHA-256 | 要求 | 検証契約 | 証明方法 | 適用範囲 | 証明状態 |' if ja else
               '| Rule ID | Source artifact | Source SHA-256 | Requirement | Verification contract | Proof method | Scope | Proof status |'),
              '| --- | --- | --- | --- | --- | --- | --- | --- |']
    for proof in model.get('intrinsic_rule_proofs',[]):
        lines.append('| '+' | '.join(_md(proof[field]) for field in
            ('rule_id','source_artifact','source_sha256','requirement',
             'verification_contract','proof_method','scope','status'))+' |')
    if model.get('process_interfaces') is not None:
        lines += ['',('## Process境界' if ja else '## Process interfaces'),'', '| PI |','| --- |']
        for ref in model.get('process_interfaces',[]): lines.append(f"| {_md(ref)} |")
    if model.get('pi_boundary'):
        boundary=model['pi_boundary']
        lines += ['',('## PI境界' if ja else '## PI boundary'),'',('| 相手Process | 方向 |' if ja else '| Peer process | Direction |'),'| --- | --- |']
        direction={'receive':'受信','send':'送信','bidirectional':'双方向'}.get(boundary['direction'],boundary['direction']) if ja else boundary['direction']
        for peer in boundary.get('peers',[boundary['peer']]):
            lines.append(f"| {_md(peer)} | {_md(direction)} |")
    if model.get('pi_boundaries') is not None:
        # A Process may have several PIs, each with a distinct peer/direction.
        # The legacy singular PI boundary view is insufficient for this graph.
        lines += ['',('## PI境界一覧' if ja else '## PI boundaries'),'',
                  ('| 出典PI | 相手Process | 方向 | 相手Process一覧(JSON) |' if ja else
                   '| Source PI | Peer process | Direction | Peers (JSON) |'),
                  '| --- | --- | --- | --- |']
        direction_ja={'receive':'受信','send':'送信','bidirectional':'双方向'}
        for boundary in model['pi_boundaries']:
            direction=(direction_ja.get(boundary['direction'],boundary['direction'])
                       if ja else boundary['direction'])
            peers=json.dumps(boundary.get('peers'),ensure_ascii=False,separators=(',',':'))
            lines.append(f"| {_md(boundary['artifact'])} | {_md(boundary['peer'])} | "
                         f"{_md(direction)} | `{_md(peers)}` |")
    if model.get('pi_operations') is not None:
        has_peer=any('peer' in op for op in model['pi_operations'])
        heading=('| ID | 方向 | 起点 | 相手Process | 出典PI |' if ja else '| ID | Direction | Trigger | Peer process | Source PI |') if has_peer else ('| ID | 方向 | 起点 | 出典PI |' if ja else '| ID | Direction | Trigger | Source PI |')
        lines += ['',('## PI操作' if ja else '## PI operations'),'',heading,
                  '| --- | --- | --- | --- | --- |' if has_peer else '| --- | --- | --- | --- |']
        direction_ja={'accept':'受付','provide':'提供'}
        for op in model.get('pi_operations',[]):
            direction=direction_ja.get(op['direction'],op['direction']) if ja else op['direction']
            row=f"| {_md(op['id'])} | {_md(direction)} | {_md(op.get('trigger') or '—')} |"
            if has_peer:
                row+=f" {_md(op.get('peer') or '—')} |"
            row+=f" {_md(op.get('source_pi') or '—')} |"
            lines.append(row)
    lines += ['',('## 起点' if ja else '## Triggers'),'',('| ID | 由来 |' if ja else '| ID | Origin |'),'| --- | --- |']
    for t in model['triggers']:lines.append(f"| {_md(t['id'])} | {_md(t['origin'])} |")
    has_definition_reason=any(f.get('definition_reason') for f in model['fields'])
    reason_heading=(' 定義理由 |' if ja else ' Definition reason |') if has_definition_reason else ''
    lines += ['',('## 仕様要素' if ja else '## Fields'),'',('| ID | 役割 | Domain | Presence | 出典PI |' if ja else '| ID | Role | Domain | Presence | Source PI |')+reason_heading,'| --- | --- | --- | --- | --- |'+(' --- |' if has_definition_reason else '')]
    role_ja={'input':'受信','output':'送信','state':'状態','observation':'観測','action':'作用'}
    for f in model['fields']:
        is_pi_field=f['role'] in ('input','output')
        lines.append(f"| {_md(f['id'])} | {_md(role_ja.get(f['role'],f['role']) if ja else f['role'])} | `{_md(format_domain(f['domain'],lang))}` | {_md(f.get('presence','required') if is_pi_field else '—')} | {_md((f.get('source_pi') or '—') if is_pi_field else '—')} |"+(' '+_md(f.get('definition_reason',''))+' |' if has_definition_reason else ''))
    if model['pi_constraints']:
        lines += ['',('## PI制約' if ja else '## PI constraints'),'',('| 式 |' if ja else '| Expression |'),'| --- |']
        for c in model['pi_constraints']:lines.append(f'| `{_md(format_expr(c,language=lang))}` |')
    if model.get('pi_constraint_scopes'):
        # The human-readable TestModel must preserve the owning PI and the
        # exact Trigger/evaluation-time binding, not merely the formula text.
        # Missing binding is an unresolved Source relation, not a no-op.
        lines += ['',('## PI制約の束縛' if ja else '## PI constraint bindings'),'',
                  ('| 出典PI | 起点 | 式 | 未証明理由 |' if ja else
                   '| Source PI | Triggers | Expression | Unproved reason |'),
                  '| --- | --- | --- | --- |']
        unbound=model.get('unbound_pi_constraints',[])
        for binding in model['pi_constraint_scopes']:
            matches=[item['reason'] for item in unbound
                     if item['source_pi']==binding['source_pi']
                     and item['expr']==binding['expr']]
            reason=(matches[0] if not binding['triggers'] and matches else '—')
            lines.append('| '+_md(binding['source_pi'])+' | '
                         +_md(', '.join(binding['triggers']) or '—')+' | `'
                         +_md(format_expr(binding['expr'],language=lang))+'` | '
                         +_md(reason)+' |')
    if model['definitions']:
        typed_rows=any(typed_domain_rule.is_typed(d) for d in model['definitions'])
        header='| ID | 引数 | 式 |' if ja else '| ID | Parameters | Expression |'
        if typed_rows:header+=(' 結果Domain |' if ja else ' Result Domain |')
        conditional_rows=any('precondition' in d for d in model['definitions'])
        if conditional_rows:header+=(' 前提条件 |' if ja else ' Precondition |')
        lines += ['',('## DomainRule定義' if ja else '## DomainRule definitions'),'',header,
                  '| --- | --- | --- |'+(' --- |' if typed_rows else '')+(' --- |' if conditional_rows else '')]
        for d in model['definitions']:
            is_typed=typed_domain_rule.is_typed(d)
            params=([p+': '+format_domain(domain,lang) for p,domain in zip(d['params'],d['param_domains'])]
                    if is_typed else d['params'])
            row=f"| {_md(d['id'])} | {_md(', '.join(params) or '—')} | `{_md(format_expr(d['body'],d['params'],lang))}` |"
            if typed_rows:row+=' '+(_md(format_domain(d['result_domain'],lang)) if is_typed else '—')+' |'
            if conditional_rows:row+=' '+('`'+_md(format_expr(d['precondition'],d['params'],lang))+'`' if 'precondition' in d else '—')+' |'
            lines.append(row)
    lines += ['',('## 網羅要求' if ja else '## Coverage requirement'),'','`'+model.get('coverage_requirement',model.get('coverage_claim','partial'))+'`']
    lines += ['',('## 規則' if ja else '## Rules'),'',('| ID | 出典TCE | 起点 | 条件 |' if ja else '| ID | Source TCE | Trigger | Condition |'),'| --- | --- | --- | --- |']
    for r in model['rules']:lines.append(f"| {_md(r['id'])} | {_md(r.get('source_artifact','—'))} | {_md(r['trigger'])} | `{_md(format_expr(r['when'],language=lang))}` |")
    lines += ['',('## 効果' if ja else '## Effects'),'',('| 規則 | 結果 | 対象 | 式 |' if ja else '| Rule | Outcome | Target | Expression |'),'| --- | ---: | --- | --- |']
    for r in model['rules']:
        for n,out in enumerate(r['allowed'],1):
            if out['write']:
                for w in out['write']:lines.append(f"| {_md(r['id'])} | {n} | {_md(w['target'])} | `{_md(format_expr(w['expr'],language=lang))}` |")
            else:lines.append(f"| {_md(r['id'])} | {n} | — | — |")
    lines += ['',('## 導出された不変条件' if ja else '## Derived frame conditions'),'',('| 規則 | 結果 | 不変状態 | 不在の出力・作用 |' if ja else '| Rule | Outcome | Unchanged state | Absent outputs/actions |'),'| --- | ---: | --- | --- |']
    for r in model['rules']:
        for n,out in enumerate(r['allowed'],1):lines.append(f"| {_md(r['id'])} | {n} | {_md(', '.join(out['unchanged']) or '—')} | {_md(', '.join(out['absent_outputs']) or '—')} |")
    lines += ['',('## 網羅検証' if ja else '## Coverage verification'),'',('| 起点 | 結果 | 参照 | 未被覆数 | 到達不能規則 | 注記 |' if ja else '| Trigger | Result | Guard refs | Uncovered count | Unreachable rules | Note |'),'| --- | --- | --- | ---: | --- | --- |']
    result_ja={'proved':'証明済み','uncovered':'未被覆','unproven':'未証明'}
    for trigger,c in model['coverage_checks'].items():
        result=result_ja.get(c['result'],c['result']) if ja else c['result']
        lines.append(f"| {_md(trigger)} | {_md(result)} | {_md(', '.join(c.get('guard_refs',[])) or '—')} | {c.get('uncovered_count','—')} | {_md(', '.join(c.get('unreachable_rules',[])) or '—')} | {_md(c.get('reason',''))} |")
    examples=[]
    for trigger,c in model['coverage_checks'].items():
        for env in c.get('uncovered',[]):examples.append((trigger,'; '.join(f'{k} = {_format_literal(v,lang)}' for k,v in env.items())))
    if examples:
        lines += ['',('### 未被覆例' if ja else '### Uncovered examples'),'',('| 起点 | 状態 |' if ja else '| Trigger | State |'),'| --- | --- |']
        for trigger,state in examples:lines.append(f'| {_md(trigger)} | `{_md(state)}` |')
    lines += ['',('## 制限' if ja else '## Limits'),'']+[f'- `{x}`' for x in model['limits']]
    return '\n'.join(lines)+'\n'

def is_markdown_model(path):
    return Path(path).suffix.lower() == '.md'


def _model_content(model, output_path):
    return render_model_markdown(model) if is_markdown_model(output_path) else decimal_integer.dumps(model,sort_keys=True,ensure_ascii=False,indent=2)+'\n'

def write(path,content,check):
    p=Path(path);require(not check or (p.exists() and p.read_bytes()==content.encode()),f'{p}: output differs or missing')
    if not check:p.parent.mkdir(parents=True,exist_ok=True);p.write_text(content,encoding='utf-8',newline='\n')

def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    sub=cli.add_subparsers(dest='command',required=True)
    m=sub.add_parser('model');m.add_argument('process');m.add_argument('pi');m.add_argument('--pi-extra',action='append',default=[]);m.add_argument('--common-rule',action='append',default=[]);m.add_argument('--domain-spec',action='append',default=[]);m.add_argument('--allow-partial',action='store_true');m.add_argument('tce',nargs='+');m.add_argument('--domain-rule');m.add_argument('--allow-draft',action='store_true');m.add_argument('--check',action='store_true');m.add_argument('-o','--output',required=True)
    v=sub.add_parser('vectors');v.add_argument('model');v.add_argument('--selection-rule',default='rule-witness/v1');v.add_argument('--process',required=True);v.add_argument('--pi',required=True);v.add_argument('--pi-extra',action='append',default=[]);v.add_argument('--common-rule',action='append',default=[]);v.add_argument('--domain-spec',action='append',default=[]);v.add_argument('--allow-partial',action='store_true');v.add_argument('--tce',action='append',required=True);v.add_argument('--domain-rule');v.add_argument('--allow-draft',action='store_true');v.add_argument('--check',action='store_true');v.add_argument('-o','--output',required=True)
    q=sub.add_parser('queue');q.add_argument('model');q.add_argument('vectors');q.add_argument('--process',required=True);q.add_argument('--pi',required=True);q.add_argument('--pi-extra',action='append',default=[]);q.add_argument('--common-rule',action='append',default=[]);q.add_argument('--domain-spec',action='append',default=[]);q.add_argument('--allow-partial',action='store_true');q.add_argument('--tce',action='append',required=True);q.add_argument('--domain-rule');q.add_argument('--allow-draft',action='store_true');q.add_argument('--check',action='store_true');q.add_argument('-o','--output',required=True)
    t=sub.add_parser('tests');t.add_argument('model');t.add_argument('vectors');t.add_argument('binding');t.add_argument('--queue');t.add_argument('--regression',action='store_true',help='render all canonical vectors after the Queue is complete');t.add_argument('--framework',help='explicit registered renderer; default selects from the binding schema');t.add_argument('--process',required=True);t.add_argument('--pi',required=True);t.add_argument('--pi-extra',action='append',default=[]);t.add_argument('--common-rule',action='append',default=[]);t.add_argument('--domain-spec',action='append',default=[]);t.add_argument('--allow-partial',action='store_true');t.add_argument('--tce',action='append',required=True);t.add_argument('--domain-rule');t.add_argument('--allow-draft',action='store_true');t.add_argument('--check',action='store_true');t.add_argument('-o','--output',required=True)
    r=sub.add_parser('result-membership',help='evaluate one generated result relation and actual encoded value from stdin');r.add_argument('--runtime-sha256',required=True)
    args=cli.parse_args(argv)
    try:
        if args.command=='result-membership':
            result=result_membership_request(sys.stdin.buffer.read().decode('utf-8'),args.runtime_sha256)
            print(json.dumps(result,separators=(',',':')))
        elif args.command=='model':
            result=load(args.process,[args.pi,*getattr(args,'pi_extra',[])],args.tce,args.domain_rule,args.allow_draft,args.common_rule,args.domain_spec,args.allow_partial)
            write(args.output,_model_content(result,args.output),args.check)
        else:
            fresh=load(args.process,[args.pi,*args.pi_extra],args.tce,
                       args.domain_rule,args.allow_draft,args.common_rule,
                       args.domain_spec,args.allow_partial)
            model_bytes=Path(args.model).read_bytes()
            if is_markdown_model(args.model):
                require(model_bytes.decode('utf-8')==render_model_markdown(fresh),
                        'test model does not match current CAT source: regenerate')
                model=fresh
            else:
                model=decimal_integer.loads(model_bytes.decode('utf-8'))
                require(model.get('schema')==M,'wrong model schema')
                require(model.get('status')=='confirmed' or args.allow_draft,'draft model requires --allow-draft')
                require(model.get('semantic_authority') in (S,'cat-markdown/v1','cat-markdown/v2'),'missing CAT semantic authority')
                require(model==fresh,'test model does not match current CAT source: regenerate')
            if args.command=='vectors':
                result=selection_vectors(model,args.selection_rule)
                write(args.output,decimal_integer.dumps(result,sort_keys=True,ensure_ascii=False,indent=2)+'\n',args.check)
            else:
                vector_bytes=Path(args.vectors).read_bytes()
                vectors=decimal_integer.loads(vector_bytes.decode('utf-8'))
                if not args.allow_draft:
                    require(vectors==selection_vectors(model),
                            'test vectors differ from deterministic test-selection output: regenerate')
                if args.command=='queue':
                    result=make_queue(model,vectors,model_bytes,vector_bytes)
                    # A new selection must not silently reset accepted
                    # lifecycle history, even if its source is unchanged.
                    output=Path(args.output)
                    if not args.check and output.is_file():
                        previous=json.loads(output.read_text(encoding='utf-8'))
                        require(not (isinstance(previous,dict) and previous.get('schema')==Q and
                                     any(item.get('status')=='done' for item in previous.get('items',[]))),
                                'Queue contains completed items; retain it and use a new Queue destination for a new Work')
                    write(args.output,decimal_integer.dumps(result,sort_keys=True,ensure_ascii=False,indent=2)+'\n',args.check)
                else:
                    if args.regression:
                        require(args.queue and not args.allow_draft,
                                'regression generation requires a normative completed Queue')
                        queue=json.loads(Path(args.queue).read_text(encoding='utf-8'))
                        validate_queue(queue,model,vectors,model_bytes,vector_bytes)
                        require(queue['items'] and all(x['status']=='done' for x in queue['items']),
                                'regression generation requires all Queue items done')
                    elif args.queue:
                        queue=json.loads(Path(args.queue).read_text(encoding='utf-8'))
                        vectors=current_vectors(model,vectors,queue,model_bytes,vector_bytes)
                    else:
                        require(args.allow_draft, 'normative test generation requires --queue with exactly one current item')
                    write(args.output,emit_tests(model,vectors,args.binding,args.framework),args.check)
        return 0
    except (Blocked,TypeError,KeyError,ValueError,FileNotFoundError,IndexError,ArithmeticError,RecursionError) as e:
        print('BLOCKED: '+str(e),file=sys.stderr);return 2

if __name__=='__main__':raise SystemExit(main())
