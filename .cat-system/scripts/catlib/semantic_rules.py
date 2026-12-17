"""Source-preserving CommonRule and DomainSpec inventory.

A textual contract creates an unresolved obligation, not a verified predicate.
"""
import hashlib
import json
import re
from catlib import semantic_types
from pathlib import Path
from catlib.markdown import parse_frontmatter
from catlib.work import ID

class RuleError(ValueError):
    pass


MODEL_RESPONSIBILITY='model'
DOMAIN_RESPONSIBILITY='domain-conformance'

def domain_check_contract(selector):
    """An opt-in complete verification plan. A bare cat:check/ only links evidence."""
    if not selector.startswith('cat:check-all/'):
        return None
    def unique(pairs):
        if len(dict(pairs))!=len(pairs):
            raise RuleError('duplicate field in domain check contract')
        return dict(pairs)
    def names(values):
        return (isinstance(values,list) and values and
                all(isinstance(v,str) and v and v==v.strip() for v in values) and
                len(set(values))==len(values))
    version,_,raw=selector.partition(' ')
    try:
        plan=json.loads(raw,object_pairs_hook=unique)
    except (ValueError,RecursionError) as exc:
        raise RuleError('invalid domain check contract: '+str(exc)) from exc
    if not (version=='cat:check-all/v1' and isinstance(plan,dict)
            and set(plan)=={'id','repository','targets','subjects','verifier'}
            and all(isinstance(plan[k],str) and ID.fullmatch(plan[k])
                    for k in ('id','repository'))
            and names(plan['targets']) and names(plan['subjects'])
            and isinstance(plan['verifier'],dict) and names(list(plan['verifier']))
            and all(isinstance(d,str) and re.fullmatch('[0-9a-f]{64}',d) for d in plan['verifier'].values())
            and not set(plan['subjects']).intersection(plan['verifier'])):
        raise RuleError('invalid domain check contract or incomplete inventory')
    return plan

def _row(text):
    if not text.startswith('|') or not text.endswith('|'):
        raise RuleError('invalid Markdown table')
    result=[];part=[];escape=False
    for ch in text[1:-1]:
        if escape:
            # Markdown tables escape pipes and literal backslashes. A slash
            # before any other character (e.g. regex \d or \.) is part of
            # the normative Rule text and must not be silently discarded.
            if ch not in ('|', chr(92)):
                part.append(chr(92))
            part.append(ch);escape=False
        elif ch==chr(92):escape=True
        elif ch=='|':result.append(''.join(part).strip());part=[]
        else:part.append(ch)
    if escape:part.append(chr(92))
    result.append(''.join(part).strip())
    return result

def named_type_row(header,cells,prior):
    """Parse one explicit DomainSpec type declaration for both reader and lint."""
    if len(cells)!=len(header):raise RuleError('type table width mismatch')
    item={k.lower():v for k,v in zip(header,cells)}
    name=item.get('id');shape=item.get('domain') or item.get('型')
    if not isinstance(name,str) or not re.fullmatch(r'[\w.-]+',name) or not shape:
        raise RuleError('named type requires ID and Domain')
    if any(t['name']==name for t in prior):raise RuleError('duplicate named type '+name)
    try:domain=semantic_types.parse(shape)
    except semantic_types.DomainError as exc:raise RuleError('named type domain: '+str(exc)) from exc
    return {'name':name,'domain':domain}

def load(path, process, allow_draft=False):
    path=Path(path)
    fm=parse_frontmatter(path)
    if fm.get('kind') not in ('domain-spec','common-rule') or fm.get('semantic_contract')!='markdown-v2':
        raise RuleError('invalid CommonRule/DomainSpec: '+str(path))
    if fm.get('status')=='confirmed':
        if not fm.get('decision_ref'):raise RuleError('missing decision_ref')
    elif not (allow_draft and fm.get('status') in ('candidate','draft')):
        raise RuleError('unconfirmed normative input')
    if not isinstance(fm.get('source_refs'),list) or not fm['source_refs']:
        raise RuleError('source_refs required')
    raw=path.read_bytes()
    rules=[];types=[];heading=False;header=None;type_heading=False;type_header=None
    for line in raw.decode('utf-8-sig').splitlines():
        line=line.strip()
        if line.startswith('## '):
            heading=line[3:] in ('規則','Rules');header=None
            type_heading=line[3:] in ('型定義','Types') and fm['kind']=='domain-spec';type_header=None
            continue
        if type_heading and line.startswith('|'):
            cells=_row(line)
            if all(c.replace(':','').strip('-')=='' for c in cells):continue
            if type_header is None:type_header=cells;continue
            types.append(named_type_row(type_header,cells,types))
            continue
        if not heading or not line.startswith('|'):continue
        cells=_row(line)
        if all(c.replace(':','').strip('-')=='' for c in cells):continue
        if header is None:
            header=cells
            normalized=[('responsibility' if c=='責務' else c.lower()) for c in header]
            if normalized.count('responsibility')>1:
                raise RuleError('duplicate rule responsibility column')
            continue
        if cells==header:continue
        if len(cells)!=len(header):raise RuleError('rule table width mismatch')
        row={k.lower():v for k,v in zip(header,cells)}
        rid=row.get('id')
        condition=row.get('条件') or row.get('適用対象') or row.get('condition')
        requirement=row.get('要求') or row.get('requirement')
        verification=row.get('検証') or row.get('verification')
        if not all((rid,condition,requirement,verification)):
            raise RuleError('rule must have ID/scope/requirement/verification')
        if any(r['id']==rid for r in rules):raise RuleError('duplicate rule '+rid)
        responsibility=row.get('responsibility',row.get('責務',MODEL_RESPONSIBILITY))
        if responsibility not in (MODEL_RESPONSIBILITY,DOMAIN_RESPONSIBILITY):
            raise RuleError('unsupported rule responsibility: '+responsibility)
        if domain_check_contract(verification) and responsibility!=DOMAIN_RESPONSIBILITY:
            raise RuleError('complete domain check requires domain-conformance responsibility')
        if responsibility==DOMAIN_RESPONSIBILITY:
            # A model predicate must never evade its closure obligation by
            # acquiring an implementation responsibility label. Legacy rules
            # keep their previous semantics until the Source owner migrates them.
            if (fm['kind']!='domain-spec' or requirement.startswith('@cat:')
                    or verification.startswith('cat:intrinsic-model/')):
                raise RuleError('domain-conformance responsibility requires a non-model DomainSpec rule')
        rule={'id':rid,'condition':condition,'requirement':requirement,
              'verification_contract':verification,'verification_status':'unverified',
              'source_artifact':fm['id'],'source_kind':fm['kind']}
        if responsibility==DOMAIN_RESPONSIBILITY:rule['responsibility']=responsibility
        rules.append(rule)
    if not rules and not (fm['kind']=='domain-spec' and types):raise RuleError('no rules or type definitions found')
    scope=fm.get('process')
    if not isinstance(scope,str) or not scope:raise RuleError('missing scope')
    source_sha=hashlib.sha256(raw).hexdigest()
    # Every normative Rule (including unresolved free-text Rules) is tied to
    # the *same exact Source bytes* as the document inventory. A Rule that
    # merely names its Source ID without retaining the SHA is not a complete
    # provenance-bound obligation for a later machine verification contract.
    for rule in rules:
        rule['source_sha256']=source_sha
    for definition in types:
        definition.update(source_artifact=fm['id'],source_sha256=source_sha)
    return {'id':fm['id'],'kind':fm['kind'],'process':scope,
            'scope_verified':process==scope or process.startswith(scope+'.'),
            'status':fm['status'],'source_refs':fm['source_refs'],
            'sha256':source_sha,'rules':rules,'types':types}

_PROCESS_COMPONENT=r"[^\W\d][\w-]*"
_PROCESS_IDENTIFIER=re.compile(
    rf"{_PROCESS_COMPONENT}(?:\.{_PROCESS_COMPONENT})+",re.UNICODE)


def explicit_process_targets(condition, declaring_process):
    """Interpret only complete, literal Process IDs separated by semicolons.

    Prose that merely *mentions* a Process is not a scope proof. Each target
    must be inside the declaring rule document's own Process subtree; cross-
    subtree references require a separate, verified binding contract.
    This is a local applicability test, not an existence proof for the other
    Process targets (the enclosing assembly must validate that inventory).
    """
    if not isinstance(condition,str):
        return None
    targets=tuple(part.strip() for part in condition.split(';'))
    if not targets or any(not _PROCESS_IDENTIFIER.fullmatch(part) for part in targets):
        return None
    if any(part!=declaring_process and not part.startswith(declaring_process+'.')
           for part in targets):
        return None
    return targets


def load_many(paths, process, allow_draft=False):
    result=[];ids=set();seen={}
    for path in paths:
        doc=load(path,process,allow_draft)
        if not doc['scope_verified'] and not allow_draft:
            raise RuleError('normative rule input outside Process scope: '+doc['id'])
        if doc['id'] in ids:raise RuleError('duplicate rule input '+doc['id'])
        ids.add(doc['id'])
        for rule in doc['rules']:
            targets=explicit_process_targets(rule['condition'],doc['process'])
            if targets is not None:
                # A Source-bounded, auditable nonapplicability finding does
                # not claim verification of the requirement for a target Process.
                rule['scope_binding']={
                    'schema':'cat-rule-explicit-process-scope/v1',
                    'targets':list(targets),
                    'evaluated_process':process,
                    'source_sha256':doc['sha256'],
                }
                rule['source_sha256']=doc['sha256']
                if process not in targets:
                    rule['verification_status']='not-applicable'
            prior=seen.get(rule['id'])
            if prior:
                keys=('condition','requirement','verification_contract')
                if any(prior[k]!=rule[k] for k in keys):
                    raise RuleError('conflicting rule '+rule['id']+' from '+prior['source_artifact']+' / '+rule['source_artifact'])
                raise RuleError('duplicate normative rule ID '+rule['id']+' in '+prior['source_artifact']+' / '+rule['source_artifact'])
            seen[rule['id']]=rule
        result.append(doc)
    return result
