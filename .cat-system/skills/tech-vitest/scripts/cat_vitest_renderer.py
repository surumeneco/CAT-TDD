#!/usr/bin/env python3
"""Vitest source renderer for concrete CAT test cases.

Owned by the tech-vitest Skill. It does not parse CAT specifications or decide test semantics.
"""
from __future__ import annotations

import json
import hashlib
import re
from pathlib import Path


def _ts(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


# Generated runner compares explicit exact transport values. It does not impose
# a JSON object, date class, DB format, or numeric implementation on production.
_EXACT_HELPERS = r"""function exactNumber(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const m = /^(-?)(0|[1-9][0-9]*)(?:\.([0-9]+))?(?:[eE]([+-]?[0-9]+))?$/.exec(value);
  if (!m || m[0] !== value) return undefined;
  let digits = (m[2]+(m[3]||'')).replace(/^0+/, '');
  if (!digits) return '0';
  let exponent = BigInt(m[4]||'0')-BigInt((m[3]||'').length);
  const tail = /0+$/.exec(digits);
  if (tail) { digits=digits.slice(0,-tail[0].length); exponent+=BigInt(tail[0].length); }
  return m[1]+digits+'e'+exponent.toString();
}
function exactObject(value: unknown, keys: string[]): value is Record<string,unknown> {
  return value !== null && typeof value === 'object' && !Array.isArray(value)
    && Object.keys(value).length === keys.length && keys.every(k => Object.prototype.hasOwnProperty.call(value,k));
}
function exactJSON(a: unknown,b: unknown): boolean {
  if (!exactObject(a,['$cat_json']) || !exactObject(b,['$cat_json'])) return false;
  const stack: [unknown,unknown][] = [[a.$cat_json,b.$cat_json]];
  const members = (v: unknown): Map<string,unknown>|undefined => {
    if (!Array.isArray(v)) return undefined;
    const map = new Map<string,unknown>();
    for (const row of v) {
      if (!Array.isArray(row)||row.length!==2||typeof row[0]!=='string'||map.has(row[0])) return undefined;
      map.set(row[0],row[1]);
    }
    return map;
  };
  while(stack.length) {
    const [x,y]=stack.pop()!;
    if(!Array.isArray(x)||!Array.isArray(y)||x[0]!==y[0])return false;
    if(x[0]==='null'){if(x.length!==1||y.length!==1)return false;continue;}
    if(x.length!==2||y.length!==2)return false;
    if(x[0]==='number'){const n=exactNumber(x[1]);if(n===undefined||n!==exactNumber(y[1]))return false;}
    else if(x[0]==='boolean'||x[0]==='string'){if(typeof x[1]!==x[0]||x[1]!==y[1])return false;}
    else if(x[0]==='array'){
      if(!Array.isArray(x[1])||!Array.isArray(y[1])||x[1].length!==y[1].length)return false;
      for(let i=0;i<x[1].length;i++)stack.push([x[1][i],y[1][i]]);
    } else if(x[0]==='object'){
      const m=members(x[1]),n=members(y[1]);if(!m||!n||m.size!==n.size)return false;
      for(const [k,v] of m){if(!n.has(k))return false;stack.push([v,n.get(k)]);}
    } else return false;
  }
  return true;
}
function exactInstant(a: unknown,b: unknown): boolean {
  if(!exactObject(a,['$cat_instant'])||!exactObject(b,['$cat_instant']))return false;
  const x=a.$cat_instant,y=b.$cat_instant;
  if(!exactObject(x,['n','d'])||!exactObject(y,['n','d']))return false;
  const num=(v: unknown): v is string => typeof v==='string' && /^(?:0|-?[1-9][0-9]*)$/.test(v) && !/\s/.test(v);
  const den=(v: unknown): v is string => typeof v==='string' && /^[1-9][0-9]*$/.test(v) && !/\s/.test(v);
  return num(x.n)&&num(y.n)&&den(x.d)&&den(y.d)&&BigInt(x.n)*BigInt(y.d)===BigInt(y.n)*BigInt(x.d);
}"""


def render_vitest(model, cases, binding, runtime_sha256=None, fixed_exact=None, undefined_by_case=None):
    undefined_by_case=undefined_by_case or {}
    uses_observations=any('observations' in case for case in cases)
    uses_actions=binding.get('action_transport')=='cat-driver-actions/v1'
    action_targets={f['id']:f['target'] for f in model['fields'] if f['role']=='action'} if uses_actions else {}
    relations=[r for c in cases for a in c['allowed'] for r in a.get('relations',{}).values()]
    uses_relations=bool(relations)
    from catlib import runner_value
    exact_runner=binding.get('semantic_value_transport')==runner_value.VERSION
    general=[r for r in relations if r.get('schema')=='cat-result-membership/v1']
    fixed_exact=fixed_exact or {}
    if uses_observations and binding.get('observation_transport')!='js-driver-observed/v1':
        raise ValueError('Vitest renderer cannot transport observed test environment witnesses')
    lines=[
        "// Deterministically generated from a symbolic CAT v2 model and explicit test vectors.",
        "// Draft/evidence oracles are NOT user-confirmed specifications." if model["status"] != "confirmed" else "// Based on confirmed CAT specification; implementation still requires testing.",
        "import {describe,it,expect} from 'vitest'",
        ("import * as catDirectModule from " if 'direct_callable' in binding else "import {createDriver} from ") + _ts(binding["driver"]),
        "import {isDeepStrictEqual} from 'node:util'",
        "",
        "function sameCATSet(observed: unknown, expected: unknown): boolean {",
        "  if (!Array.isArray(observed) || !Array.isArray(expected) || observed.length !== expected.length) return false;",
        "  const hasDuplicate = (items: unknown[]) => items.some((item,index) => items.slice(index+1).some(other => isDeepStrictEqual(item,other)));",
        "  if (hasDuplicate(observed) || hasDuplicate(expected)) return false;",
        "  const used = new Set<number>();",
        "  for (const item of observed) {",
        "    const i = expected.findIndex((candidate,index) => !used.has(index) && isDeepStrictEqual(item, candidate));",
        "    if (i < 0) return false;",
        "    used.add(i);",
        "  }",
        "  return true;",
        "}",
        "function equalCATValue(id: string, observed: unknown, expected: unknown, setFields: string[]): boolean {",
        "  if (setFields.includes(id) && Array.isArray(observed) && Array.isArray(expected)) return sameCATSet(observed,expected);",
        "  return isDeepStrictEqual(observed,expected);",
        "}",
        "function accept(after: Record<string,unknown>, output: Record<string,unknown>, alternatives: Array<{state:Record<string,unknown>,output:Record<string,unknown>}>, declared: string[], stateSetFields: string[], outputSetFields: string[]): boolean {",
        "  return alternatives.some(expected => declared.every(id => Object.prototype.hasOwnProperty.call(after,id) && equalCATValue(id,after[id],expected.state[id],stateSetFields)) && Object.keys(output).length === Object.keys(expected.output).length && Object.keys(output).every(id => Object.prototype.hasOwnProperty.call(expected.output,id) && equalCATValue(id,output[id],expected.output[id],outputSetFields)));",
        "}",
        "",
        "describe(" + _ts(suite_name(model)) + ", () => {",
    ]
    if 'direct_callable' in binding:
        direct=binding['direct_callable']
        receiver=direct.get('receiver')
        presence_transport=(["  undefinedTransport: 'js-undefined/v1',"]
                            if binding.get('undefined_transport')=='js-undefined/v1' else [])
        # Invoke actual production boundaries; no allowed result is available
        # to the connection, including the observed pre/post state.
        connection=[
            "const catDirectInvoke = (catDirectModule as Record<string,unknown>)[" + _ts(receiver['export'] if receiver else direct['export']) + "]",
            "if (typeof catDirectInvoke !== 'function') throw new Error('CAT test connection: direct callable missing')",
            "type CATArgument = string | {[key:string]:CATArgument};",
            "function catDirectArgs(layout:CATArgument[],values:Record<string,unknown>):unknown[] {",
            "    const own=(key:string)=>Object.prototype.hasOwnProperty.call(values,key);",
            "    const pack=(node:CATArgument):unknown=>{",
            "      if(typeof node==='string'){if(!own(node))throw new Error('CAT test connection: missing positional field');return values[node];}",
            "      return Object.fromEntries(Object.entries(node).filter(([,arg])=>typeof arg!=='string'||own(arg)).map(([key,arg])=>[key,pack(arg)]));",
            "    };return layout.map(pack);",
            "}",
            "const catDirectParameters:CATArgument[] = " + _ts(direct['parameters']),
            "const catDirectFields = " + _ts(direct['return_fields']) + " as Record<string,string>",
            "function catDirectRecord(actual:unknown,fields:Record<string,string>) {",
            "    expect(actual !== null && typeof actual === 'object' && !Array.isArray(actual)).toBe(true);",
            "    const entries=Object.entries(actual as Record<string,unknown>);",
            "    expect(entries.every(([key])=>Object.prototype.hasOwnProperty.call(fields,key))).toBe(true);",
            "    return Object.fromEntries(entries.map(([key,value])=>[fields[key],value]));",
            "}",
        ]
        if receiver:
            preparation=("Reflect.construct(catDirectInvoke as new (...args:unknown[])=>object,args)"
                         if receiver['kind']=='constructor' else
                         "await Reflect.apply(catDirectInvoke as (...args:unknown[])=>unknown,undefined,args)")
            connection.extend([
                "const catDirectPreParameters:CATArgument[] = " + _ts(receiver['parameters']),
                "const catDirectStateFields = " + _ts(receiver['return_fields']) + " as Record<string,string>",
                "function catDirectMember(subject:unknown,name:string) {",
                "    if (subject === null || typeof subject !== 'object') throw new Error('CAT test connection: direct receiver missing');",
                "    const member=(subject as Record<string,unknown>)[name];",
                "    if (typeof member !== 'function') throw new Error('CAT test connection: direct receiver method missing: '+name);",
                "    return member;",
                "}",
                "function createDriver() { let subject:unknown; return {",
                *presence_transport,
                "  async prepare(pre:Record<string,unknown>,_input:Record<string,unknown>) {",
                "    const args=catDirectArgs(catDirectPreParameters,pre);",
                "    subject = " + preparation + ";",
                "    catDirectMember(subject," + _ts(receiver['observe']) + ");",
                "    catDirectMember(subject," + _ts(direct['method']) + ");",
                "  },",
                "  async observeState() { return catDirectRecord(await Reflect.apply(catDirectMember(subject," + _ts(receiver['observe']) + "),subject,[]),catDirectStateFields); },",
                "  async trigger(_trigger:string,input:Record<string,unknown>) {",
                "    return catDirectRecord(await Reflect.apply(catDirectMember(subject," + _ts(direct['method']) + "),subject,catDirectArgs(catDirectParameters,input)),catDirectFields);",
                "  } }; }","",
            ])
        else:
            connection.extend([
                "function createDriver() { return {",
                *presence_transport,
                "  async prepare(_pre:Record<string,unknown>,_input:Record<string,unknown>) {}, async observeState() { return {}; },",
                "  async trigger(_trigger:string,input:Record<string,unknown>) {",
                "    const actual = await (catDirectInvoke as (...args:unknown[])=>unknown)(...catDirectArgs(catDirectParameters,input));",
                *([
                    "    if (!(actual instanceof Response)) throw new Error('CAT test connection: direct Response missing');",
                    "    let body:unknown; let parsed=false; try { body=await Response.prototype.json.call(actual); parsed=true; } catch {} expect(parsed).toBe(true);",
                    "    return catDirectRecord(body,catDirectFields);",
                ] if direct.get('return_carrier') else ["    return catDirectRecord(actual,catDirectFields);"]),
                "  } }; }","",
            ])
        lines[5:5]=connection
    if uses_relations:
        if any(r not in general and ('schema' in r or r.get('carrier') not in ({'type':'string'},{'type':'bytes'}))
               for r in relations):
            raise ValueError('Vitest renderer cannot transport unknown constructive result membership')
        if general and not runtime_sha256:
            raise ValueError('Vitest renderer cannot transport general constructive result membership without canonical runtime identity')
        if any(r.get('carrier')=={'type':'bytes'} for c in cases for a in c['allowed'] for r in a.get('relations',{}).values()) and not exact_runner and binding.get('bytes_transport')!='js-driver-octets/v1':
            raise ValueError('constructive bytes relation requires explicit js-driver-octets/v1 transport')
        # JS strings collapse some distinct Python surrogate representations.
        # Restrict concrete comparison operands to ASCII until an explicit
        # exact Unicode carrier exists; never silently narrow observed strings.
        def ascii_predicate(node):
            return ('literal' not in node or type(node['literal']) is not str or node['literal'].isascii()) and all(ascii_predicate(a) for a in node.get('args',[]))
        if any(not ascii_predicate(r['predicate']) for r in relations if r not in general):
            raise ValueError('constructive relation renderer requires ASCII comparison literals or an exact Unicode transport')
        index=next(i for i,line in enumerate(lines) if line.startswith('function accept('))
        lines[index:index+3]=[r'''type ResultPredicate = {literal:string|boolean|number[]}|{ref:string}|{op:'eq'|'ne'|'bytes-equal'|'and'|'or'|'not',args:ResultPredicate[]};
type CATResultRelation = {carrier:{type:'string'|'bytes'},local:string,predicate:ResultPredicate};
type CATAlternative = {state:Record<string,unknown>,output:Record<string,unknown>,relations?:Record<string,CATResultRelation>};
function relationAccept(value:unknown,relation:CATResultRelation): boolean {
  function octets(v:unknown): number[]|undefined {
    if(v instanceof Uint8Array)return Array.from(v);
    if(!Array.isArray(v))return undefined;
    const out:number[]=[];
    for(let i=0;i<v.length;i++){
      if(!Object.prototype.hasOwnProperty.call(v,i)||typeof v[i]!=='number'||!Number.isInteger(v[i])||v[i]<0||v[i]>255)return undefined;
      out.push(v[i]);
    }
    return out;
  }
  const observed=relation.carrier.type==='bytes'?octets(value):value;
  if(relation.carrier.type==='bytes' ? observed===undefined : typeof observed!=='string')return false;
  function evaluate(node:ResultPredicate): string|boolean|number[] {
    if ('literal' in node) return node.literal;
    if ('ref' in node) { if (node.ref !== relation.local) throw new Error('unbound result reference'); return observed as string|number[]; }
    const args=node.args.map(evaluate);
    if(node.op==='bytes-equal'){
      if(relation.carrier.type!=='bytes'||args.length!==2)throw new Error('invalid bytes comparison');
      const a=octets(args[0]),b=octets(args[1]);
      if(!a||!b)throw new Error('invalid octet operand');
      return a.length===b.length&&a.every((v,i)=>v===b[i]);
    }
    if (node.op==='eq'||node.op==='ne') {
      if(relation.carrier.type!=='string'||args.length!==2||args.some(v=>typeof v!=='string'))throw new Error('invalid comparison');
      return node.op==='eq'?args[0]===args[1]:args[0]!==args[1];
    }
    if(args.some(v=>typeof v!=='boolean'))throw new Error('invalid predicate');
    if(node.op==='not'&&args.length===1)return !args[0];
    if(node.op==='and'&&args.length>=2)return args.every(v=>v===true);
    if(node.op==='or'&&args.length>=2)return args.some(v=>v===true);
    throw new Error('unsupported predicate');
  }
  try { return evaluate(relation.predicate)===true; } catch { return false; }
}
function accept(after: Record<string,unknown>, output: Record<string,unknown>, alternatives: CATAlternative[], declared: string[], stateSetFields: string[], outputSetFields: string[]): boolean {
  const owns=(obj:object,key:string)=>Object.prototype.hasOwnProperty.call(obj,key);
  return alternatives.some(expected=>{
    const relations=expected.relations??{};
    const fixed=Object.keys(expected.output), relational=Object.keys(relations);
    if(relational.some(id=>owns(expected.output,id)))return false;
    const keys=[...fixed,...relational];
    return declared.every(id=>owns(after,id)&&equalCATValue(id,after[id],expected.state[id],stateSetFields))
      && Object.keys(output).length===keys.length
      && fixed.every(id=>owns(output,id)&&equalCATValue(id,output[id],expected.output[id],outputSetFields))
      && relational.every(id=>owns(output,id)&&relationAccept(output[id],relations[id]));
  });
}''']
    if general or fixed_exact:
        if not runtime_sha256:raise ValueError("exact value comparison requires canonical runtime identity")
        from catlib import decimal_integer
        # Keep the Source-derived descriptor as text: JSON.parse in JS would
        # change large integers, real literals and potentially Unicode scalars.
        # Only actual observations cross the existing exact CAT value boundary.
        lines.insert(5,"import {spawnSync} from 'node:child_process'")
        helper=r"""function resultValueJSON(value: unknown, active = new Set<object>()): string {
  const invalid=()=>{throw new Error('CAT result membership transport: value is not losslessly representable');};
  if(value===null||typeof value==='boolean')return JSON.stringify(value);
  if(typeof value==='string'){
    if(/[\uD800-\uDFFF]/.test(value))return invalid();
    return JSON.stringify(value);
  }
  if(typeof value==='bigint')return value.toString(10);
  if(typeof value==='number'){
    if(!Number.isFinite(value)||(Number.isInteger(value)&&!Number.isSafeInteger(value)))return invalid();
    return JSON.stringify(value);
  }
  if(typeof value!=='object'||active.has(value))return invalid();
  active.add(value);
  try {
    if(Array.isArray(value)){
      if(Reflect.ownKeys(value).length!==value.length+1)return invalid();
      const items:string[]=[];
      for(let i=0;i<value.length;i++){
        const d=Object.getOwnPropertyDescriptor(value,String(i));
        if(!d||!('value' in d)||!d.enumerable)return invalid();
        items.push(resultValueJSON(d.value,active));
      }
      return '['+items.join(',')+']';
    }
    if(Object.getPrototypeOf(value)!==Object.prototype&&Object.getPrototypeOf(value)!==null)return invalid();
    const entries:string[]=[];
    for(const key of Reflect.ownKeys(value)){
      const d=Object.getOwnPropertyDescriptor(value,key);
      if(typeof key!=='string'||!d||!('value' in d)||!d.enumerable)return invalid();
      entries.push(resultValueJSON(key)+':'+resultValueJSON(d.value,active));
    }
    return '{'+entries.join(',')+'}';
  } finally {active.delete(value);}
}
function commonValueAccept(value:unknown,kind:string,descriptor:string):boolean {
  const python=process.env.CAT_RESULT_MEMBERSHIP_PYTHON, compiler=process.env.CAT_RESULT_MEMBERSHIP_COMPILER;
  if(!python||!compiler)throw new Error('CAT result membership transport: canonical runtime environment missing');
  const request='{'+__WIRE__+'"'+kind+'":'+descriptor+',"value":'+resultValueJSON(value)+'}';
  const p=spawnSync(python,['-E','-s',compiler,'result-membership','--runtime-sha256',__RUNTIME__],
    {input:request,encoding:'utf8',windowsHide:true});
  if(p.error||p.status!==0)throw new Error('CAT result membership transport: evaluator unavailable or rejected request: '+(p.error??p.stderr));
  const result=p.stdout.trim();
  if(result==='{"accepted":true}')return true;
  if(result==='{"accepted":false}')return false;
  throw new Error('CAT result membership transport: invalid evaluator response');
}""".replace('__RUNTIME__',_ts(runtime_sha256)).replace('__WIRE__',_ts('\"transport\":\"'+runner_value.VERSION+'\",' if exact_runner else ''))
        if uses_relations:
            index=next(i for i,line in enumerate(lines) if line.startswith('type ResultPredicate'))
            if general:
                lines[index]=lines[index].replace("type CATResultRelation = {carrier:","type CATResultRelation = string | {carrier:").replace(
                    'function relationAccept(value:unknown,relation:CATResultRelation): boolean {',
                    "function relationAccept(value:unknown,relation:CATResultRelation): boolean {\n  if(typeof relation==='string')return commonValueAccept(value,'relation',relation);")
            # A transport failure in one alternative cannot suppress another.
            lines[index]=lines[index].replace('return alternatives.some(expected=>{',
                'return acceptAlternatives(alternatives,expected=>{')
        else:
            index=next(i for i,line in enumerate(lines) if line.startswith('function accept('))
            lines[index+1]=lines[index+1].replace('alternatives.some(expected =>','acceptAlternatives(alternatives,expected =>')
        lines[index]=helper+'\n'+r"""function acceptAlternatives<T>(alternatives:T[],accept:(value:T)=>boolean):boolean {
  let transportFailure: unknown;
  for(const alternative of alternatives){
    try { if(accept(alternative))return true; } catch(error) {transportFailure=error;}
  }
  if(transportFailure!==undefined)throw transportFailure;
  return false;
}"""+'\n'+lines[index]
        if fixed_exact:
            # Domain descriptors are text: arbitrary integer bounds must not
            # be converted to binary64 on their way into the shared evaluator.
            encoded={k:decimal_integer.dumps(runner_value.encode(d) if exact_runner else d,ensure_ascii=True,sort_keys=True,separators=(',',':')) for k,d in fixed_exact.items()}
            lines[index]='const fixedExactDomains: Record<string,string> = '+_ts(encoded)+'\n'+lines[index]
            equal_index=lines.index('  if (setFields.includes(id) && Array.isArray(observed) && Array.isArray(expected)) return sameCATSet(observed,expected);')
            lines[equal_index:equal_index]=["  if(Object.prototype.hasOwnProperty.call(fixedExactDomains,id))return commonValueAccept(observed,'comparison','{\"domain\":'+fixedExactDomains[id]+',\"expected\":'+resultValueJSON(expected)+'}');"]
    def special(d):
        return d['type'] in ('json','instant','set') or any(special(d[k]) for k in ('of','element') if k in d) or any(special(f['domain']) for f in d.get('fields',[]))
    domains={f['id']:f['domain'] for f in model['fields'] if f['id'] not in fixed_exact and special(f['domain'])}
    if domains:
        lines[5:5]=[_EXACT_HELPERS, 'const exactFields: Record<string,any> = '+_ts(domains), r"""function recursiveCAT(d: any,a: any,b: any): boolean {
  if(d.type==='reference')return recursiveCAT(d.of,a,b);
  if(d.type==='json')return exactJSON(a,b);
  if(d.type==='instant')return exactInstant(a,b);
  if(d.type==='nullable')return a===null||b===null?a===b:recursiveCAT(d.of,a,b);
  if(d.type==='record'){
    if(!a||!b||typeof a!=='object'||typeof b!=='object'||Array.isArray(a)||Array.isArray(b))return false;
    const keys=Object.keys(b);
    return exactObject(a,keys)&&keys.every(k=>{const f=d.fields.find((x:any)=>x.id===k);return !!f&&recursiveCAT(f.domain,a[k],b[k]);});
  }
  if(d.type==='sequence'||d.type==='set'){
    if(!Array.isArray(a)||!Array.isArray(b)||a.length!==b.length)return false;
    const eq=(x:any,y:any)=>recursiveCAT(d.element,x,y);
    if(d.type==='sequence')return a.every((v,i)=>eq(v,b[i]));
    const unique=(xs:any[])=>xs.every((v,i)=>!xs.slice(i+1).some(w=>eq(v,w)));
    return unique(a)&&unique(b)&&a.every(v=>b.some(w=>eq(v,w)));
  }
  return isDeepStrictEqual(a,b);
}""", '']
        index=lines.index('  if (setFields.includes(id) && Array.isArray(observed) && Array.isArray(expected)) return sameCATSet(observed,expected);')
        lines[index:index]=["  if (Object.prototype.hasOwnProperty.call(exactFields,id)) return recursiveCAT(exactFields[id],observed,expected);"]
    uses_undefined=any(undefined_by_case.values())
    if uses_undefined:
        # This helper is injected only for the explicit JS-undefined binding;
        # a JSON sentinel must never be delivered as an ordinary input value.
        lines[-1:-1]=[
            "function decodeUndefinedInput(raw: Record<string,unknown>, ids: string[]): Record<string,unknown> {",
            "  const decoded: Record<string,unknown> = {...raw};",
            "  for (const id of ids) {",
            "    const marker = decoded[id];",
            "    if (marker !== null && typeof marker === 'object' && !Array.isArray(marker)",
            "        && Object.keys(marker as Record<string,unknown>).length === 1",
            "        && (marker as Record<string,unknown>)[\"$cat_presence\"] === \"undefined\") {",
            "      decoded[id] = undefined;",
            "    } else throw new Error('CAT test connection: invalid undefined input marker');",
            "  }",
            "  return decoded;",
            "}",
            "",
        ]
    multi_transport=binding.get('output_operation_transport')=='js-driver-provides/v1'
    uses_frames=multi_transport and any('output_operation' in c or 'output_operations' in c for c in cases)
    if uses_frames:
        lines[-1:-1]=[
            "function flattenProvidedOperations(observed: unknown, fields: Record<string,string[]>): Record<string,unknown> {",
            "  const isRecord = (value: unknown): value is Record<string,unknown> => value !== null && typeof value === 'object' && !Array.isArray(value);",
            "  const own = (value: Record<string,unknown>, id: string) => Object.prototype.hasOwnProperty.call(value,id);",
            "  if (!isRecord(observed) || Object.keys(observed).length !== Object.keys(fields).length) throw new Error('CAT provider operation set mismatch');",
            "  const entries: Array<[string,unknown]> = [];",
            "  for (const operation of Object.keys(fields)) {",
            "    if (!own(observed,operation)) throw new Error('CAT provider operation missing: '+operation);",
            "    const frame = observed[operation];",
            "    if (!isRecord(frame)) throw new Error('CAT provider frame must be a field record: '+operation);",
            "    for (const [id,value] of Object.entries(frame)) {",
            "      if (!fields[operation].includes(id)) throw new Error('CAT output belongs to a different or undeclared PI: '+id);",
            "      entries.push([id,value]);",
            "    }",
            "  }",
            "  return Object.fromEntries(entries);",
            "}",
            "",
        ]
    explicit=bool(model.get('output_frames'))
    if explicit:
        lines[-1:-1]=[
            "function observedOperationIDs(value: unknown, inventory: Record<string,string[]>): string[] {",
            "  if (value === null || typeof value !== 'object' || Array.isArray(value)) throw new Error('CAT provider frame must be a record');",
            "  const ids = Object.keys(value).sort();",
            "  if (!ids.every(id => Object.prototype.hasOwnProperty.call(inventory,id))) throw new Error('CAT unknown provider operation');",
            "  return ids;",
            "}",
            "function selectedFields(ids: string[], inventory: Record<string,string[]>): Record<string,string[]> {",
            "  return Object.fromEntries(ids.map(id => [id,inventory[id]]));",
            "}",
            "",
        ]
    if uses_observations or uses_actions:
        lines[-1:-1]=[r"""function checkObservations(value: unknown, choices: Record<string,unknown>[]) {
  const observed = value as Record<string,unknown>;
  if (!observed || typeof observed !== 'object' || Array.isArray(observed) ||
      !choices.some(expected => Object.keys(observed).length === Object.keys(expected).length &&
        Object.keys(expected).every(id => Object.prototype.hasOwnProperty.call(observed,id) &&
          equalCATValue(id,observed[id],expected[id],[])))) {
    throw new Error('CAT test connection: CAT observed coordinates differ');
  }
}"""]
    if uses_observations and not uses_actions:
        lines[-1:-1]=[
            "function observedResult(value: unknown, choices: Record<string,unknown>[]): unknown {",
            "  const isRecord = (v: unknown): v is Record<string,unknown> => v !== null && typeof v === 'object' && !Array.isArray(v);",
            "  const own = (v: Record<string,unknown>, id: string) => Object.prototype.hasOwnProperty.call(v,id);",
            "  if (!isRecord(value) || Object.keys(value).length !== 2 || !own(value,'observations') || !own(value,'output')) throw new Error('CAT test connection: CAT observed result shape mismatch');",
            "  checkObservations(value.observations, choices);",
            "  if (!isRecord(value.output)) throw new Error('CAT observed output must be a field or operation record');",
            "  return value.output;",
            "}",
            "",
        ]
    if uses_actions:
        lines[-1:-1]=[r"""const actionTargets: Record<string,string> = __TARGETS__;
function executionResult(value: unknown, choices: Record<string,unknown>[]): {output:unknown,actions:unknown} {
  const malformed=()=>{throw new Error('CAT result membership transport: invalid action execution receipt');};
  const record=(v:unknown): v is Record<string,unknown> => v!==null && typeof v==='object' && !Array.isArray(v);
  const own=(v:object,id:string)=>Object.prototype.hasOwnProperty.call(v,id);
  if(!record(value)||Object.keys(value).length!==3||!['output','observations','actions'].every(k=>own(value,k)))return malformed();
  checkObservations(value.observations, choices);
  return {output:value.output,actions:value.actions};
}
function mergeActions(output: Record<string,unknown>, raw:unknown): Record<string,unknown> {
  const malformed=()=>{throw new Error('CAT result membership transport: invalid action observation');};
  if(output===null||typeof output!=='object'||Array.isArray(output)||!Array.isArray(raw))return malformed();
  const own=(v:object,id:string)=>Object.prototype.hasOwnProperty.call(v,id);
  const values: Array<[string,unknown]>=[];
  const ids=new Set<string>();
  for(const row of raw){
    if(!row||typeof row!=='object'||Array.isArray(row)||Object.keys(row).length!==3||!['id','target','value'].every(k=>own(row,k))||typeof row.id!=='string'||typeof row.target!=='string')return malformed();
    expect(own(actionTargets,row.id)&&actionTargets[row.id]===row.target&&!ids.has(row.id)).toBe(true);
    ids.add(row.id);values.push([row.id,row.value]);
  }
  expect(Object.keys(output).some(id=>own(actionTargets,id))).toBe(false);
  return Object.fromEntries([...Object.entries(output),...values]);
}""".replace('__TARGETS__',_ts(action_targets)), '']
    declared=[f["id"] for f in model["fields"] if f["role"]=="state"]
    def is_set_domain(domain):
        # A source-bound named alias and nullable wrapper preserve the same
        # underlying set comparison contract. Unproven unions are not guessed.
        while domain.get('type') in ('reference','nullable'):
            if domain['type']=='reference':
                if not domain.get('resolved'):return False
                domain=domain['of']
            else:
                domain=domain['of']
        return domain.get('type')=='set'
    set_fields=[f["id"] for f in model["fields"] if f["role"]=="state" and is_set_domain(f["domain"])]
    output_set_fields=[f["id"] for f in model["fields"] if f["role"] in ("output","action") and is_set_domain(f["domain"])]
    for c in cases:
        alt=[{"state":a["state"],"output":a["output"],**({"operations":a["output_operations"]} if explicit else {}),**({"relations":{k:(decimal_integer.dumps(runner_value.encode(r) if exact_runner else r,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False) if r in general else r) for k,r in a["relations"].items()}} if a.get("relations") else {})} for a in c["allowed"]]
        undefined_fields=undefined_by_case.get(c['id'],[])
        if undefined_fields:
            input_lines=[
                "    expect((driver as {undefinedTransport?: string}).undefinedTransport).toBe(\"js-undefined/v1\")",
                "    const rawInput = " + _ts(c["input"]) + " as Record<string,unknown>",
                "    const input = decodeUndefinedInput(rawInput, " + _ts(undefined_fields) + ")",
            ]
            for id_ in undefined_fields:
                input_lines += [
                    "    expect(Object.prototype.hasOwnProperty.call(input, " + _ts(id_) + ")).toBe(true)",
                    "    expect(input[" + _ts(id_) + "]).toBeUndefined()",
                ]
        else:
            input_lines=["    const input = " + _ts(c["input"]) + " as Record<string,unknown>"]
        provide_operation=c.get('output_operation')
        provide_operations=c.get('output_operations') or ([provide_operation] if provide_operation is not None else [])
        framed_case=bool(provide_operations) or 'output_operations' in c
        if framed_case and multi_transport:
            owners={op['id']:op['source_pi'] for op in model.get('pi_operations',[]) if op['direction']=='provide'}
            fields={operation:sorted(f['id'] for f in model['fields']
                                     if f['role']=='output' and f.get('source_pi')==owners[operation])
                    for operation in provide_operations}
            output_lines=[
                '    expect((driver as {outputOperationTransport?: string}).outputOperationTransport).toBe("js-driver-provides/v1")',
                '    expect(typeof (driver as {triggerProvidedOperations?: unknown}).triggerProvidedOperations).toBe("function")',
                "    const observed = await (driver as {triggerProvidedOperations:(operations: string[], trigger: string, input: Record<string,unknown>) => Promise<unknown>}).triggerProvidedOperations(" +
                _ts(provide_operations) + "," + _ts(c["trigger"]) + ",input)",
                *(['    const inventory = ' + _ts(fields) + ' as Record<string,string[]>',
                   '    const actualOperations = observedOperationIDs(observed, inventory)',
                   '    const output = flattenProvidedOperations(observed, selectedFields(actualOperations, inventory))'] if explicit else
                  ["    const output = flattenProvidedOperations(observed, " + _ts(fields) + ")"]),
            ]
        elif 'output_operations' in c:
            raise ValueError('multiple provider operations require js-driver-provides/v1')
        elif provide_operation is not None:
            output_lines=[
                '    expect((driver as {outputOperationTransport?: string}).outputOperationTransport).toBe("js-driver-provide/v1")',
                '    expect(typeof (driver as {triggerProvidedOperation?: unknown}).triggerProvidedOperation).toBe("function")',
                "    const output = await (driver as {triggerProvidedOperation:(operation: string, trigger: string, input: Record<string,unknown>) => Promise<Record<string,unknown>>}).triggerProvidedOperation(" +
                _ts(provide_operation) + "," + _ts(c["trigger"]) + ",input)",
            ]
        else:
            output_lines=["    const output = await driver.trigger(" + _ts(c["trigger"]) + ", input)"]
        observation_lines=[]
        if 'observations' in c:
            if framed_case and not multi_transport:
                raise ValueError('observed operation frames require js-driver-provides/v1')
            scope={f['id']:json.loads(f['source'].removeprefix('same-execution-observation '))
                   for f in model['fields'] if f['id'] in c['observations']}
            observation_lines=[
                '    expect((driver as {observationTransport?: string}).observationTransport).toBe("js-driver-observed/v1")',
                '    expect(typeof (driver as {prepareObservations?: unknown}).prepareObservations).toBe("function")',
                *([] if uses_actions else ['    expect(typeof (driver as {triggerObserved?: unknown}).triggerObserved).toBe("function")']),
                '    const observationChoices = ' + _ts(c.get('observation_choices',[c['observations']])) + ' as Record<string,unknown>[]',
                '    await (driver as {prepareObservations:(scope: Record<string,unknown>, values: Record<string,unknown>) => Promise<void>}).prepareObservations(' + _ts(scope) + ', structuredClone(observationChoices[0]))',
            ]
            if framed_case:
                observation_lines.insert(0,'    expect((driver as {outputOperationTransport?: string}).outputOperationTransport).toBe("js-driver-provides/v1")')
            output_lines=[
                '    const observed = await (driver as {triggerObserved:(operations: string[], trigger: string, input: Record<string,unknown>) => Promise<unknown>}).triggerObserved(' + _ts(provide_operations) + ',' + _ts(c['trigger']) + ',input)',
                '    const actualOutput = observedResult(observed, observationChoices)',
                *(['    const inventory = ' + _ts(fields) + ' as Record<string,string[]>',
                   '    const actualOperations = observedOperationIDs(actualOutput, inventory)',
                   '    const output = flattenProvidedOperations(actualOutput, selectedFields(actualOperations, inventory))'] if explicit else
                  [('    const output = flattenProvidedOperations(actualOutput, ' + _ts(fields) + ')' if framed_case else
                   '    const output = actualOutput as Record<string,unknown>')]),
            ]
        if uses_actions:
            if 'observations' not in c:observation_lines=['    const observationChoices: Record<string,unknown>[] = [{}]']
            output_lines=[
                '    expect((driver as {actionTransport?: string}).actionTransport).toBe("cat-driver-actions/v1")',
                '    const execution = executionResult(await (driver as {triggerExecuted:(operations:string[], trigger:string, input:Record<string,unknown>)=>Promise<unknown>}).triggerExecuted('+_ts(provide_operations)+','+_ts(c['trigger'])+',input),observationChoices)',
                *(['    const inventory = '+_ts(fields)+' as Record<string,string[]>',
                   '    const actualOperations = observedOperationIDs(execution.output, inventory)',
                   '    const piOutput = flattenProvidedOperations(execution.output, selectedFields(actualOperations, inventory))'] if explicit else
                  ['    const piOutput = flattenProvidedOperations(execution.output, '+_ts(fields)+')'] if framed_case else
                  ['    const piOutput = execution.output as Record<string,unknown>']),
                '    const output = mergeActions(piOutput,execution.actions)',
            ]
        lines.extend([
            "  it(" + _ts(c["id"]) + ", async () => {",
            "    // TCE: " + c["source_tce"],
            "    const driver = createDriver()",
            *(['    expect((driver as {semanticValueTransport?: string}).semanticValueTransport).toBe('+_ts(binding['semantic_value_transport'])+')'] if binding.get('semantic_value_transport') else []),
            "    const pre = " + _ts(c["initial_state"]) + " as Record<string,unknown>",
            *input_lines,
            ("    try { await driver.prepare(structuredClone(pre), structuredClone(input)); } catch (error) { throw new Error('CAT test connection: preparation failed', {cause:error}); }"
             if 'direct_callable' in binding else
             "    await driver.prepare(structuredClone(pre), structuredClone(input))"),
            *observation_lines,
            ("    const before = await driver.observeState().catch(error => { throw new Error('CAT test connection: initial observation failed', {cause:error}); })"
             if 'direct_callable' in binding else "    const before = await driver.observeState()"),
            ("    for (const id of " + _ts(declared) + ") { if (!Object.prototype.hasOwnProperty.call(before,id) || !equalCATValue(id,before[id],pre[id]," + _ts(set_fields) + ")) throw new Error('CAT test connection: initial state differs: '+id); }"
             if 'direct_callable' in binding else
             "    for (const id of " + _ts(declared) + ") { expect(equalCATValue(id,before[id],pre[id]," + _ts(set_fields) + ")).toBe(true); }"),
            *output_lines,
            "    const after = await driver.observeState()",
            "    const allowed = " + _ts(alt) + ((" as Array<CATAlternative & {operations:string[]}> " if explicit else " as CATAlternative[] ") if uses_relations else (" as Array<{state:Record<string,unknown>,output:Record<string,unknown>,operations:string[]}> " if explicit else " as Array<{state:Record<string,unknown>,output:Record<string,unknown>}> ")),
            "    expect(accept(after, output, " + ("allowed.filter(a => isDeepStrictEqual(a.operations, actualOperations))" if explicit else "allowed") + ", " + _ts(declared) + ", " + _ts(set_fields) + ", " + _ts(output_set_fields) + ")).toBe(true)",
            "  })",
        ])
    lines.append("})")
    return "\n".join(lines) + "\n"


# Binding-specific validation formerly performed by the common compiler.
def direct_operation_cut(model):
    """One raw synchronous callable cannot represent distinct semantic cuts.

    Legacy vectors need not carry provider IDs for ordinary required values.
    Consult the Source-derived operation and PI owner inventory, not merely
    the vector's transport tags. A unique legacy unscoped provide remains
    eligible; actual peer identity is not proved by this optimization.
    """
    triggers=model.get('triggers',[])
    if len(triggers)!=1:
        return None
    trigger=triggers[0]['id']
    operations=model.get('pi_operations',[])
    accepted=[op for op in operations if op['direction']=='accept']
    provided=[op for op in operations if op['direction']=='provide']
    if (len(accepted)>1 or len(provided)>1 or
            len(accepted)+len(provided)!=len(operations) or
            any(op.get('trigger')!=trigger for op in accepted) or
            any(op.get('trigger') not in (None,trigger) for op in provided)):
        return None
    owners={f.get('source_pi') for f in model['fields'] if f['role'] in ('input','output')}
    owners.update(op.get('source_pi') for op in operations)
    owners.discard(None)
    if len(owners)>1:
        return None
    return {'pi':next(iter(owners),None),
            'accept_operation':accepted[0]['id'] if accepted else None,
            'provide_operation':provided[0]['id'] if provided else None}


def emit(model, vectors, binding, compiler):
    from catlib import runner_value
    exact_runner=binding.get('semantic_value_transport')==runner_value.VERSION
    check_keys=compiler.check_keys
    require=compiler.require
    typed=compiler.typed
    _check_observation_transport=compiler._check_observation_transport
    _exact_value_kind=compiler._exact_value_kind
    expand_cases=compiler.expand_cases
    Blocked=compiler.Blocked
    check_keys(binding,['schema','process','driver'],
               optional=('undefined_transport','output_operation_transport','observation_transport','semantic_value_transport','bytes_transport','action_transport','direct_callable'),
               where='driver binding')
    require(binding['schema']=='cat-test-driver/v2' and binding['process']==model['process'],'driver binding incompatible')
    rational=[f for f in model.get('fields',[]) if typed.has_rational_domain(f['domain'])]
    semantic=[f for f in model.get('fields',[]) if typed.has_semantic_domain(f['domain'])]
    require(binding.get('semantic_value_transport') in (None,'cat-exact-values/v1',runner_value.VERSION), 'unsupported semantic value transport')
    require(not semantic or (binding.get('semantic_value_transport') in ('cat-exact-values/v1',runner_value.VERSION) and all(
            f['role'] in ('input','state','output','observation','action') and _exact_value_kind(f['domain'],exact_runner=exact_runner) for f in semantic)),
            'Vitest renderer requires explicit JSON/instant binding for supported recursive fields')
    require(exact_runner or semantic or rational or binding.get('semantic_value_transport') is None, 'semantic transport requires semantic fields')
    require(not semantic or vectors.get('semantic_value_transport')=='cat-exact-values/v1',
            'exact semantic driver requires explicitly tagged vectors; regenerate or convert vectors explicitly')
    if 'direct_callable' in binding:
        module=binding['driver']
        direct=binding['direct_callable']
        require(isinstance(module,str) and module.startswith(('./','../'))
                and not any(c in module for c in ('\\\\',':','?','#','*','[',']'))
                and all(module.split('/')) and Path(module).suffix in ('.ts','.tsx','.mts','.cts','.js','.mjs','.cjs'),
                'direct callable requires an exact relative source module path')
        check_keys(direct,['parameters','return_fields'],optional=('export','method','receiver','return_carrier'),where='direct callable')
        def mapping_ok(parameters,fields):
            try: runner_value.argument_field_ids(parameters)
            except ValueError: return False
            return (isinstance(fields,dict)
                    and all(isinstance(k,str) and k and isinstance(v,str) for k,v in fields.items()))
        def complete(parameters,fields,expected_parameters,expected_fields):
            return (set(runner_value.argument_field_ids(parameters))==expected_parameters
                    and set(fields.values())==expected_fields and len(fields)==len(expected_fields))
        require(mapping_ok(direct['parameters'],direct['return_fields']),'invalid direct callable field mapping')
        fields=model['fields']
        inputs={f['id'] for f in fields if f['role']=='input'}
        outputs={f['id'] for f in fields if f['role']=='output'}
        states={f['id'] for f in fields if f['role']=='state'}
        require(not any(f['role'] not in ('input','output','state') for f in fields)
                and len(model.get('triggers',[]))==1
                and all(f.get('presence','required')=='required' for f in fields if f['role']=='state')
                and not any(key in binding for key in ('output_operation_transport','observation_transport',
                                                       'semantic_value_transport','bytes_transport','action_transport')),
                'direct callable only covers single-trigger ordinary-data PI; use the existing Driver otherwise')
        require(direct_operation_cut(model) is not None,
                'direct callable requires a unique PI operation cut; use the existing Driver otherwise')
        require(complete(direct['parameters'],direct['return_fields'],inputs,outputs),
                'direct callable requires complete one-to-one PI input and output correspondence')
        if states:
            require(set(direct)=={'receiver','method','parameters','return_fields'}
                    and isinstance(direct['method'],str) and direct['method'],
                    'stateful direct callable requires receiver and method')
            receiver=direct['receiver']
            check_keys(receiver,['export','kind','parameters','observe','return_fields'],where='direct receiver')
            require(isinstance(receiver['export'],str) and receiver['export']
                    and receiver['kind'] in ('constructor','factory')
                    and isinstance(receiver['observe'],str) and receiver['observe']
                    and receiver['observe']!=direct['method']
                    and mapping_ok(receiver['parameters'],receiver['return_fields']),
                    'invalid direct receiver connection')
            require(complete(receiver['parameters'],receiver['return_fields'],states,states),
                    'direct receiver requires complete one-to-one pre-state and observation correspondence')
        else:
            require(set(direct)-{'return_carrier'}=={'export','parameters','return_fields'}
                    and isinstance(direct['export'],str) and direct['export'],
                    'stateless direct callable requires a standalone export')
            require('return_carrier' not in direct or direct['return_carrier']=='standard-response-json',
                    'unsupported direct callable return carrier')
    else:
        require(isinstance(binding['driver'],str) and binding['driver'].startswith('./') and not '..' in Path(binding['driver']).parts,
                'driver must be an explicit local relative module')
    acted=compiler._check_action_transport(model,binding)
    observed=_check_observation_transport(model,binding,'js-driver-observed/v1')
    require((observed or not any(f['role']=='observation' for f in model['fields'])) and
            (acted or not any(f['role']=='action' for f in model['fields'])),
            'test-code generation for explicit observation/action capabilities requires a technology binding extension; TestModel remains valid')
    cases=expand_cases(model,vectors)
    # expand_cases validates the actual active input set and every value.
    # Do not reimpose default field Presence on an operation-specific vector.
    presence_by_case={v['id']:compiler._vector_input_context(model,v)[2] for v in vectors['cases']}
    undefined_by_case={c['id']:sorted(k for k in c['input'] if presence_by_case[c['id']][k]=='undefined')
                       for c in cases} if not exact_runner else {}
    if 'direct_callable' in binding:
        positional={p for p in direct['parameters'] if isinstance(p,str)}
        def complete_input(c):
            presence=presence_by_case[c['id']]
            required={k for k,p in presence.items() if p in ('required','undefined')}
            allowed={k for k,p in presence.items() if p!='absent'}
            return required<=set(c['input'])<=allowed
        require(all(complete_input(c) and positional<=set(c['input']) and
                    all(presence_by_case[c['id']][k] in ('required','undefined') for k in positional)
                    and 'output_operation' not in c and 'output_operations' not in c
                    and 'observations' not in c for c in cases),
                'direct callable cannot project or synthesize a framed/partial/observed execution or omit positional fields')
    require(not rational or (binding.get('semantic_value_transport') in ('cat-exact-values/v1',runner_value.VERSION)
                and vectors.get('semantic_value_transport')=='cat-exact-values/v1'
                and all(f['role'] in ('input','state','output','observation','action') and
                        (exact_runner or not typed._has_domain(f['domain'],{'real','bytes'})) and
                        (not typed.has_semantic_domain(f['domain']) or _exact_value_kind(f['domain'],exact_runner=exact_runner)) for f in rational)),
            'Vitest renderer requires explicit supported rational transport')
    fixed_exact={f['id']:f['domain'] for f in (model['fields'] if exact_runner else rational) if f['role'] in ('state','output','observation','action')}
    if exact_runner:
        require(binding.get('undefined_transport') is None,'exact runner transport cannot combine undefined binding')
        cases=compiler.exact_runner_cases(model,vectors,cases)
    byte_relations=any(r.get('carrier')=={'type':'bytes'} for case in cases
                       for alternative in case['allowed'] for r in alternative.get('relations',{}).values())
    require(binding.get('bytes_transport') in (None,'js-driver-octets/v1'),'unsupported bytes transport binding')
    require(exact_runner or not byte_relations or binding.get('bytes_transport')=='js-driver-octets/v1',
            'constructive bytes relation requires explicit js-driver-octets/v1 transport')
    uses_output_operation=any('output_operation' in x or 'output_operations' in x for x in cases)
    multiple=any('output_operations' in x for x in cases)
    transport=binding.get('output_operation_transport')
    if transport not in (None,'js-driver-provide/v1','js-driver-provides/v1'):
        raise Blocked('unsupported output-operation transport binding')
    if acted and uses_output_operation:
        require(transport=='js-driver-provides/v1','action observation with operation frames requires js-driver-provides/v1')
    if multiple and transport!='js-driver-provides/v1':
        raise Blocked('Vitest renderer requires multi-output-operation identity transport')
    if observed and any('observations' in c and ('output_operation' in c or 'output_operations' in c) for c in cases):
        require(transport=='js-driver-provides/v1','observed operation frames require js-driver-provides/v1')
    if uses_output_operation and transport not in ('js-driver-provide/v1','js-driver-provides/v1'):
        raise Blocked('Vitest renderer lacks output-operation identity transport; cannot assert provider operation')
    uses_undefined=any(undefined_by_case.values())
    if binding.get('undefined_transport') not in (None,'js-undefined/v1'):
        raise Blocked('unsupported undefined transport binding')
    if uses_undefined and binding.get('undefined_transport')!='js-undefined/v1':
        raise Blocked('Vitest renderer has no source-backed undefined transport binding; cannot generate a false oracle')
    # The bundled Vitest renderer emits ordinary JavaScript number literals.
    # Integers beyond Number.MAX_SAFE_INTEGER would silently lose precision;
    # require a separately specified BigInt/transport contract instead.
    # General relation descriptors are embedded as exact JSON text, not
    # JavaScript numeric literals. Check only native values and legacy
    # descriptors here, including every fixed alternative and input/state.
    stack=[v for c in cases for k,v in c.items() if k!='allowed']
    stack.extend(v for c in cases for a in c['allowed'] for k,v in a.items() if k!='relations')
    stack.extend(r for c in cases for a in c['allowed'] for r in a.get('relations',{}).values()
                 if r.get('schema')!=compiler.RESULT_MEMBERSHIP)
    while stack:
        item=stack.pop()
        if type(item) is int and abs(item)>9007199254740991:
            raise Blocked('Vitest renderer cannot safely encode integer outside JS safe range; explicit transport required')
        if isinstance(item,dict):stack.extend(item.values())
        elif isinstance(item,(list,tuple)):stack.extend(item)
    general=[r for c in cases for a in c['allowed'] for r in a.get('relations',{}).values()
             if r.get('schema')==compiler.RESULT_MEMBERSHIP]
    for r in general:
        carrier=r['carrier']
        require(exact_runner or not typed._has_domain(carrier,{'real'}),
                'general result membership requires exact real transport; JS Number is ambiguous')
        require(not typed.has_semantic_domain(carrier) or _exact_value_kind(carrier,exact_runner=exact_runner),
                'general result membership requires supported exact semantic carrier')
        require(exact_runner or not typed._has_domain(carrier,{'bytes'}) or binding.get('bytes_transport')=='js-driver-octets/v1',
                'general bytes membership requires explicit octet transport')
    return render_vitest(model,cases,binding,compiler.result_membership_runtime_sha256() if general or fixed_exact else None,fixed_exact,undefined_by_case)


def suite_filename(binding, identity):
    safe = re.sub(r'[^a-z0-9]+', '_', identity.lower()).strip('_')[:40] or 'vector'
    return 'cat_' + safe + '_' + hashlib.sha256(identity.encode()).hexdigest()[:12] + '.test.ts'


def suite_name(model):
    return model['process'] + ' CAT symbolic contract'


def suite_report_id(model, binding, identity):
    # Existing Vitest JUnit reporter full test name.
    return suite_name(model) + ' > ' + identity


def selected_report_ids(model, binding, identities):
    return [suite_report_id(model,binding,identity) for identity in identities]


def connection_candidate(wpath, work, prefix='tests/generated/'):
    """Read-only preparation using the adopted inspector's actual raw PI mapping.

    Reuse the current production binding when it exists. This command does not
    create support files, decide semantic correspondence or grant a Gate pass.
    """
    import os
    import cat_flow as flow
    from catlib.common import require
    require(flow.route(work,'test-preparation')['status']=='ready' and
            'Vitest' in work['technologies'] and 'TypeScript' in work['technologies'],
            'connection candidate requires adopted Vitest/TypeScript and ready test preparation')
    destination,_=flow.preparation_paths(wpath,work)
    require(not destination.exists(),'reuse or review the existing test binding first')
    flow.preparation_inputs(wpath,work)
    conf=work['compilation']
    profiles=[p for p in flow.selected_implementation_profiles(wpath,work,conf)
              if p[0]=='conformance_binding' and 'TypeScript' in p[2]]
    require(len(profiles)==1,'no selected TypeScript PI correspondence; use ordinary test preparation')
    _,row,technologies,bp=profiles[0]
    declared=flow.read_json(bp)
    repos=[r for r in work['repositories'] if r['name']==declared.get('repository')]
    require(len(repos)==1,'conformance binding repository is not uniquely declared')
    repo=repos[0]
    root=flow.resolve_dir(wpath,work,'@repo:'+repo['name'])
    inspector=flow.load_implementation_profile(row)
    require(inspector is not None,'selected inspector not installed')
    sources={'process':flow.compilation_path(wpath,work,conf,'process',True),
             'pis':flow.compilation_pi_paths(wpath,work,conf,True)}
    observed=inspector.inspect_work(wpath,work,root,bp,repository=repo,technologies=technologies,sources=sources)
    reports=[r for r in observed if r.get('technology')=='TypeScript']
    discovery=reports[0].get('source_discovery',{}) if len(reports)==1 else {}
    rows=reports[0].get('raw_callable_connections',[]) if len(reports)==1 else []
    if len(rows)!=1:
        return {'status':'inconclusive','reason':'no unique actual raw callable correspondence'}
    actual=rows[0]
    model=flow.work_test_model(wpath,work)
    vectors=flow.compiler.decimal_integer.loads(Path(flow.compilation_path(wpath,work,conf,'vectors',True)).read_bytes())
    require(actual['process']==model['process'],'discovery refers to another Process')
    cut=direct_operation_cut(model)
    if cut is None or any(actual.get(key)!=value for key,value in cut.items()):
        return {'status':'inconclusive','reason':'actual callable does not match a unique PI operation cut; use ordinary test preparation'}
    source=root/actual['module']
    if conf.get('tests_output'):
        output=flow.compilation_location(wpath,work,conf,'tests_output')
    else:
        require(flow.infer_flow(work)=='spec-test-sync' and prefix.endswith('/') and
                not Path(prefix).is_absolute() and not any(c in prefix for c in ('\\',':','?','#','*','[',']')) and
                all(p not in ('','.','..') for p in prefix[:-1].split('/')),
                'spec-test-sync requires the actual relative suite prefix')
        output=root/prefix/suite_filename({},vectors['cases'][0]['id'])
    relative=Path(os.path.relpath(source,output.parent)).as_posix()
    binding={'schema':'cat-test-driver/v2','process':model['process'],
             'driver':relative if relative.startswith('../') else './'+relative,
             'direct_callable':{'export':actual['symbol'],'parameters':actual['parameters'],
                                'return_fields':actual['return_fields'],
                                **({'return_carrier':actual['return_carrier']} if 'return_carrier' in actual else {})}}
    # Use the canonical operation-aware Source Presence, not the spelling
    # of a value or a fabricated marker, to select existing JS transport.
    if any(presence=='undefined' and field in v['input']
           for v in vectors['cases'] for field,presence in flow.compiler._vector_input_context(model,v)[2].items()):
        binding['undefined_transport']='js-undefined/v1'
    require(flow.direct_callable_source(wpath,work,binding,output)==source and source.is_file(),
            'candidate does not resolve to actual scoped production source')
    # Use the same selected renderer and all canonical vectors. Its existing
    # requirements reject stateful, framed, special-carrier or partial bindings.
    _,descriptor=flow.test_renderers.select(flow.ROOT,binding,technologies=work['technologies'])
    renderer,_=flow.test_renderers.load(flow.ROOT,'vitest',descriptor)
    flow.compiler.render_selected_tests(model,vectors,binding,renderer)
    hashes=discovery.get('source_sha256',{})
    require(hashes.get(actual['module'])==flow.sha(source.read_bytes()),
            'discovered production source changed')
    return {'status':'candidate','binding':binding,'destination':str(destination),
            'correspondence':actual,'source_sha256':hashes}


def connection_main(argv=None):
    import argparse
    import sys
    package=Path(__file__).resolve().parents[3]
    if package.name in ('.github','.agents','.claude'):
        package=package.parent/'.cat-system'
    sys.path.insert(0,str(package/'scripts'))
    import cat_flow as flow
    parser=argparse.ArgumentParser(description='Read-only candidate from adopted TypeScript inspector')
    parser.add_argument('--work',required=True)
    parser.add_argument('--prefix',default='tests/generated/')
    args=parser.parse_args(argv)
    try:
        wpath,work=flow.work_file(args.work)
        result=connection_candidate(wpath,work,args.prefix)
        print(flow.json_bytes(result).decode(),end='')
        return 0 if result['status']=='candidate' else 3
    except (flow.Blocked,flow.compiler.Blocked,OSError,ValueError,KeyError,TypeError) as exc:
        print(flow.json_bytes({'status':'inconclusive','reason':str(exc)}).decode(),end='')
        return 3


if __name__=='__main__':
    raise SystemExit(connection_main())
