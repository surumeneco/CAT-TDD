/** Bounded source inspection. Never evaluates the inspected TypeScript. */
import fs from 'node:fs';
import path from 'node:path';
import crypto from 'node:crypto';
import { createRequire } from 'node:module';

const fail = message => { throw new Error(message); };
const requireThat = (condition, message) => { if (!condition) fail(message); };
const digest = name => crypto.createHash('sha256').update(fs.readFileSync(name)).digest('hex');
const read = name => JSON.parse(fs.readFileSync(name, 'utf8'));
const inside = (root, name) => { const p = path.relative(root, name); return p !== '..' && !p.startsWith('..'+path.sep) && !path.isAbsolute(p); };
const repo = fs.realpathSync(process.argv[2]);
const discoveryOnly = process.argv[3] === '--discover';
const explicitProject = discoveryOnly && process.argv[4] === '--project';
const fileStart = explicitProject ? 6 : discoveryOnly ? 4 : 3;
const suppliedInputs = discoveryOnly && process.argv[fileStart] === '--flow-inputs';
const files = process.argv.slice(fileStart + Number(suppliedInputs)).map(p => fs.realpathSync(p));
const finiteInputs = suppliedInputs ? JSON.parse(fs.readFileSync(0,'utf8')) : {};
let source_discovery;
const scope = 'typed data arguments and unmodified standard intrinsics; explicit locale for collation; excludes callers, accessor/proxy behavior, loader and build transforms';
try {
  requireThat(files.length && files.every(p => inside(repo,p) &&
    (discoveryOnly ? /\.(?:ts|tsx|mts|cts)$/.test(p) : p.endsWith('.ts'))), 'exact TypeScript source files required');
  const pkg = fs.realpathSync(path.join(repo, 'node_modules/typescript'));
  requireThat(inside(repo,pkg), 'compiler outside repository');
  const meta = read(path.join(pkg,'package.json'));
  const lock = read(path.join(repo,'package-lock.json'));
  requireThat(meta.name === 'typescript' && meta.version === lock.packages?.['node_modules/typescript']?.version, 'installed TypeScript differs from lockfile');
  const compiler = path.join(pkg,'lib/typescript.js');
  const ts = createRequire(import.meta.url)(compiler);
  requireThat(ts.version === meta.version, 'compiler version mismatch');
  const boundedOptions={target:ts.ScriptTarget.ES2022, module:ts.ModuleKind.NodeNext,
    moduleResolution:ts.ModuleResolutionKind.NodeNext, strict:true, noUncheckedIndexedAccess:true,
    noEmit:true, skipLibCheck:true, types:[]};
  // General discovery follows the real project configuration, not the
  // intentionally restrictive pure-data proof's synthetic compiler options.
  // An explicit config also supports projects with non-default config names.
  // Freshness concerns every file actually read by the compiler, including
  // ignored dependency declarations and module-resolution metadata. This is
  // an input inventory, not an expansion of the analyzed runtime scope.
  const hashes={};
  function observeInput(name){
    const absolute=path.resolve(name), actual=fs.realpathSync(absolute);
    requireThat(inside(repo,absolute)&&inside(repo,actual),'compiler input outside repository');
    const relative=path.relative(repo,absolute).split(path.sep).join('/');
    const value=digest(actual);
    requireThat(!(relative in hashes)||hashes[relative]===value,'compiler input changed: '+relative);
    hashes[relative]=value;
  }
  function readObserved(name){
    const content=ts.sys.readFile(name);
    if(content!==undefined) observeInput(name);
    return content;
  }
  function compilerProgram(options,rootNames,projectReferences){
    const host=ts.createCompilerHost(options);
    host.readFile=readObserved;
    return ts.createProgram({rootNames,options,projectReferences,host});
  }
  observeInput(path.join(pkg,'package.json'));
  observeInput(path.join(repo,'package-lock.json'));
  let configuration={kind:'bounded-default'};
  function nearestConfig(file){
    let dir=path.dirname(file);
    while(inside(repo,dir)){
      const candidate=path.join(dir,'tsconfig.json');
      if(ts.sys.fileExists(candidate)) return fs.realpathSync(candidate);
      if(dir===repo) break;
      dir=path.dirname(dir);
    }
    return null;
  }
  let program;
  if(discoveryOnly){
    const configs=explicitProject ? [fs.realpathSync(path.resolve(repo,process.argv[5]))] :
      [...new Set(files.map(nearestConfig))];
    requireThat(configs.length===1,'selected sources have different nearest tsconfigs; discover per actual project');
    const config=configs[0];
    if(config){
      requireThat(inside(repo,config),'project config outside repository');
      const host={...ts.sys,
        readFile:readObserved,
        onUnRecoverableConfigFileDiagnostic(d){fail(ts.flattenDiagnosticMessageText(d.messageText,' '));}};
      const parsed=ts.getParsedCommandLineOfConfigFile(config,{},host);
      requireThat(parsed && !parsed.errors.length,parsed?.errors.length ?
        ts.flattenDiagnosticMessageText(parsed.errors[0].messageText,' ') : 'cannot read project configuration');
      program=compilerProgram({...parsed.options,noEmit:true},parsed.fileNames,parsed.projectReferences);
      configuration={kind:'project',path:path.relative(repo,config).split(path.sep).join('/')};
    }
  }
  if(!program) program=compilerProgram(boundedOptions,files);
  const checker = program.getTypeChecker();
  const ordinaryData = (type, opaque, visited=new Set(), remember=()=>{}) => {
    if (type.flags & (ts.TypeFlags.Any|ts.TypeFlags.Unknown|ts.TypeFlags.ESSymbolLike|ts.TypeFlags.BigIntLike)) return false;
    if (type.flags & (ts.TypeFlags.BooleanLike|ts.TypeFlags.StringLike|ts.TypeFlags.NumberLike|ts.TypeFlags.Null|ts.TypeFlags.Undefined|ts.TypeFlags.Never)) return true;
    if (type.flags & ts.TypeFlags.TypeParameter) return opaque.has(type.symbol);
    if (type.isUnion?.()) return type.types.every(t=>ordinaryData(t,opaque,visited,remember));
    if (visited.has(type) || visited.size>=16) return false;
    const next=new Set(visited);next.add(type);
    if(checker.isArrayType(type)||checker.isTupleType(type)) return checker.getTypeArguments(type).length>0 && checker.getTypeArguments(type).every(t=>ordinaryData(t,opaque,next,remember));
    if(!(type.flags & ts.TypeFlags.Object) || type.getCallSignatures().length || type.getConstructSignatures().length || checker.getIndexInfosOfType(type).length) return false;
    const props=checker.getPropertiesOfType(type);
    return props.length>0 && props.length<=64 && props.every(prop => {
      if (!prop.declarations?.length || !prop.declarations.every(d=>ts.isPropertySignature(d)&&!ts.isComputedPropertyName(d.name))) return false;
      prop.declarations.forEach(remember);
      return ordinaryData(checker.getTypeOfSymbolAtLocation(prop,prop.declarations[0]),opaque,next,remember);
    });
  };
  const sources = files.map(file => program.getSourceFile(file));
  requireThat(sources.every(Boolean), 'selected source not loaded by compiler project');
  // Project-wide type correctness is a different, explicitly selected
  // implementation constraint. Do not turn discovery into that constraint.
  const diagnostics=(configuration.kind==='project' ?
      [...program.getOptionsDiagnostics(),...program.getGlobalDiagnostics(),
       ...sources.flatMap(sf=>[...program.getSyntacticDiagnostics(sf),...program.getSemanticDiagnostics(sf)])] :
      ts.getPreEmitDiagnostics(program)).filter(d=>d.category===ts.DiagnosticCategory.Error);
  requireThat(!diagnostics.length, diagnostics.length ? ts.flattenDiagnosticMessageText(diagnostics[0].messageText,' ') : 'compiler diagnostics');
  // Non-normative source evidence from the same compiler. Keep this separate
  // from the stricter closed-set proof below, including when that proof fails.
  // Resolved call signatures and language exports are not semantic PI IDs.
  const relative = name => path.relative(repo,name).split(path.sep).join('/');
  const localSource = sf => inside(repo,sf.fileName) &&
      !relative(sf.fileName).split('/').includes('node_modules') &&
      !program.isSourceFileDefaultLibrary(sf);
  const location = node => {
    const sf=node.getSourceFile(), at=sf.getLineAndCharacterOfPosition(node.getStart(sf));
    return {path:program.isSourceFileDefaultLibrary(sf) ? 'typescript/lib/'+path.basename(sf.fileName)
                    : inside(repo,sf.fileName) ? relative(sf.fileName) : sf.fileName,
            line:at.line+1,column:at.character+1};
  };
  const key = n => {const l=location(n);return l.path+':'+l.line+':'+l.column;};
  const alias = s => s && (s.flags & ts.SymbolFlags.Alias) ? checker.getAliasedSymbol(s) : s;
  const symbolAt = n => alias(checker.getSymbolAtLocation(n));
  const lib = s => !!s?.declarations?.length &&
    s.declarations.every(d=>program.isSourceFileDefaultLibrary(d.getSourceFile()));
  const typeText = (t,n) => checker.typeToString(t,n,ts.TypeFormatFlags.NoTruncation);
  const selected = new Set(sources);
  for(const sf of program.getSourceFiles()) observeInput(sf.fileName);
  const exports=[], calls=[], edges=new Map(), callNodes=new Map();
  function addEdge(from,to){
    if(!edges.has(from)) edges.set(from,new Set());
    edges.get(from).add(to);
  }
  function declaredBody(s){
    const bodies=(s?.declarations??[]).filter(d=>ts.isFunctionDeclaration(d)&&d.body);
    if(bodies.length) return bodies.length===1 ? bodies[0] : undefined;
    // A directly initialized const has one statically resolved function body.
    // Mutable bindings and indirect/constructed values remain unresolved.
    const d=s?.valueDeclaration;
    if(s?.declarations?.length===1&&d&&ts.isVariableDeclaration(d)&&ts.isIdentifier(d.name)&&
        ts.isVariableDeclarationList(d.parent)&&(d.parent.flags&ts.NodeFlags.Const)&&
        d.initializer&&(ts.isArrowFunction(d.initializer)||ts.isFunctionExpression(d.initializer)))
      return d.initializer;
    return undefined;
  }
  // Checker export inventory includes aliases and re-exports, excludes type-only
  // symbols, and keeps signatures as facts about TypeScript, not CAT types.
  for(const sf of sources){
    const mod=checker.getSymbolAtLocation(sf);
    if(mod) for(const exp of checker.getExportsOfModule(mod)){
      const target=alias(exp);
      if(!target || !(target.flags & ts.SymbolFlags.Value) || checker.getTypeOnlyAliasDeclaration(exp)) continue;
      const decl=target.valueDeclaration??target.declarations?.[0];
      if(!decl) continue;
      const value=checker.getTypeOfSymbolAtLocation(target,decl);
      const signatures=value.getCallSignatures().map(sig=>({
        parameters:sig.getParameters().map(p=>({
          name:p.getName(),type:typeText(checker.getTypeOfSymbolAtLocation(p,p.valueDeclaration??decl),decl),
          optional:!!(p.flags&ts.SymbolFlags.Optional)})),
        returns:typeText(checker.getReturnTypeOfSignature(sig),decl)
      }));
      const body=declaredBody(target);
      const fixedArity=body&&selected.has(body.getSourceFile())&&!body.asteriskToken&&
        signatures.length===1&&signatures[0].parameters.length===body.parameters.length&&
        body.parameters.every(p=>ts.isIdentifier(p.name)&&
          !p.initializer&&!p.dotDotDotToken&&!p.questionToken&&!p.modifiers?.length)
        ? body.parameters.length : undefined;
      exports.push({module:relative(sf.fileName),symbol:exp.getName(),declaration:location(decl),
        type:typeText(value,decl),signatures,
        ...(body&&selected.has(body.getSourceFile())?{function_id:key(body)}:{}),
        ...(fixedArity===undefined?{}:{fixed_arity:fixedArity})});
    }
  }
  function visit(n,caller){
    // Do not treat lexical nesting as a call edge. A nested function/callback
    // may not execute; it has its own identity until resolved by a call.
    if(ts.isFunctionLike(n)&&n.body) caller=key(n);
    if(ts.isCallExpression(n)||ts.isNewExpression(n)){
      const expr=n.expression;
      const sig=checker.getResolvedSignature(n), decl=sig?.getDeclaration();
      const callee=symbolAt(ts.isPropertyAccessExpression(expr)?expr.name:expr);
      const body=declaredBody(callee);
      // A namespace import is a compiler-resolved module binding, unlike
      // an arbitrary object member or mutable property dispatch. Follow only
      // the explicit import namespace and a known body in the selected scope.
      const namespace=ts.isPropertyAccessExpression(expr)&&ts.isIdentifier(expr.expression)&&
        checker.getSymbolAtLocation(expr.expression)?.declarations?.some(ts.isNamespaceImport);
      const direct=(ts.isIdentifier(expr)||namespace)&&body&&selected.has(body.getSourceFile());
      const call={site:location(n),caller,callee:callee?.getName()??null,
        origin:decl?(program.isSourceFileDefaultLibrary(decl.getSourceFile())?'standard-library':
          localSource(decl.getSourceFile())?'project-source':'dependency'):'unresolved',
        declaration:decl?location(decl):null,
        result_usage:ts.isExpressionStatement(n.parent)?'discarded-expression':'expression',
        resolution:direct?'direct-local-function':decl?'signature-only':'unresolved'};
      if(direct){call.target_function=key(body);addEdge(caller,call.target_function);}
      // Identify real standard declarations, never lexical spelling alone.
      // These are potential observations/effects, not a proof that a given
      // branch executes, that the value influences behavior or that PI matches.
      if(ts.isPropertyAccessExpression(expr)&&lib(callee)&&lib(symbolAt(expr.expression))){
        const base=symbolAt(expr.expression)?.getName(), member=callee?.getName();
        if(base==='Date'&&member==='now'){call.capability_candidate='clock';call.capability_identity='clock:Date.now';}
        if(base==='Math'&&member==='random'){call.capability_candidate='random';call.capability_identity='random:Math.random';}
      }
      if(ts.isNewExpression(n)&&lib(callee)&&callee?.getName()==='Date'&&
         (n.arguments?.length??0)===0) call.capability_candidate='clock';
      if(ts.isCallExpression(n)&&lib(callee)&&callee?.getName()==='fetch') call.capability_candidate='network';
      if(ts.isCallExpression(n)&&lib(callee)&&callee?.getName()==='Date') call.capability_candidate='clock';
      calls.push(call);callNodes.set(n,call);
    }
    ts.forEachChild(n,child=>visit(child,caller));
  }
  for(const sf of sources) visit(sf,'module:'+relative(sf.fileName));
  // A static direct-call path is not a dynamic reachability/feasibility proof.
  // Keep separate roots for each export and module initialization.
  const roots=[...exports.filter(e=>e.function_id).map(e=>({id:e.function_id,root:e.module+'#'+e.symbol})),
               ...sources.map(sf=>({id:'module:'+relative(sf.fileName),root:'module:'+relative(sf.fileName)}))];
  const reach=new Map();
  for(const {id,root} of roots){
    const seen=new Set(), pending=[id];
    while(pending.length){
      const item=pending.pop();
      if(seen.has(item)) continue;
      seen.add(item);
      if(!reach.has(item)) reach.set(item,[]);
      reach.get(item).push(root);
      for(const target of edges.get(item)??[]) pending.push(target);
    }
  }
  for(const call of calls) call.direct_path_roots=reach.get(call.caller)??[];
  // Sufficient identity-flow and invocation proofs, not generic taint/reachability. In a
  // callable with exact ordinary-data flow, a returned standard observation
  // survives aliases, argument passing, literal construction and projection.
  // Only statically determined boolean control is followed; unsupported control,
  // arithmetic, dispatch and initialization produce no such proof.
  // A resolved straight-line network invocation does not require a used result.
  let finite_callable_flows=[], possible_callable_flows=[];
  function directCallableFlows(){
    const bodies=new Map();
    for(const sf of sources){
      if(/@ts-(?:nocheck|ignore|expect-error)\b/.test(sf.text) ||
         sf.referencedFiles.length || sf.typeReferenceDirectives.length || sf.libReferenceDirectives.length) return [];
      for(const n of sf.statements){
        if(ts.isInterfaceDeclaration(n)||ts.isTypeAliasDeclaration(n)||
           ts.isImportDeclaration(n)&&n.importClause?.isTypeOnly||
           ts.isExportDeclaration(n)&&n.isTypeOnly) continue;
        // The existing compiler-resolved call graph can cross local module
        // boundaries. Runtime dependencies must themselves be selected,
        // inspected ordinary modules. Type-only hashing is not evidence of
        // runtime inspection. No package/loader/dynamic import is inferred.
        if(ts.isExportDeclaration(n)&&!n.moduleSpecifier)continue;
        if(ts.isImportDeclaration(n)||ts.isExportDeclaration(n)){
          const specifier=n.moduleSpecifier;
          const module=checker.getSymbolAtLocation(specifier);
          if(!ts.isStringLiteral(specifier)||!specifier.text.startsWith('.')||
             n.attributes||!module?.declarations?.length||
             !module.declarations.every(d=>ts.isSourceFile(d)&&selected.has(d)&&!d.isDeclarationFile))return [];
          continue;
        }
        if(n.modifiers?.some(m=>m.kind!==ts.SyntaxKind.ExportKeyword&&
             !(ts.isFunctionDeclaration(n)&&m.kind===ts.SyntaxKind.AsyncKeyword))) return [];
        if(ts.isFunctionDeclaration(n)&&n.name&&n.body&&!n.asteriskToken){
          bodies.set(key(n),n);
          continue;
        }
        if(!ts.isVariableStatement(n)||!(n.declarationList.flags&ts.NodeFlags.Const)) return [];
        for(const d of n.declarationList.declarations){
          if(!ts.isIdentifier(d.name)||!d.initializer||declaredBody(symbolAt(d.name))!==d.initializer||
             d.initializer.asteriskToken||d.initializer.modifiers?.some(m=>m.kind!==ts.SyntaxKind.AsyncKeyword)) return [];
          bodies.set(key(d.initializer),d.initializer);
        }
      }
    }
    // Canonical values for comparing the observable result and ordered
    // complete requests across exact and conservative control paths.
    function canonical(v){
      if(Array.isArray(v))return v.map(canonical);
      if(v!==null&&typeof v==='object')return Object.fromEntries(Object.keys(v).sort().map(k=>[k,canonical(v[k])]));
      return v;
    }
    function evaluateRoot(root, inputValues, probe, choice=null, possibleChoices=null,undefinedPaths=[]){
      let budget=4096;
      // A second interpretation of the same evaluator deliberately
      // overapproximates ordinary-input predicates. It is used only to
      // exclude extra capabilities, never to assert a feasible witness.
      let decisionIndex=0;
      const possibleControls=[];
      function possibleDecision(){
        if(possibleChoices===null)return null;
        if(decisionIndex===possibleChoices.length){
          probe.needsDecision=true;
          return null;
        }
        return literal(possibleChoices[decisionIndex++]);
      }
      const stack=new Set(), actions=[], effectValues=[];
      let unresolved_external_control=false;
      // Ordinary-data projections and scalar evaluations may terminate
      // exceptionally for some unknown inputs. They add no external
      // capability under the existing data-only premise, but their normal
      // result cannot erase a possible external control dependency.
      let uncertainOrdinaryEvaluation=false;
      const asyncFunction=fn=>!!fn.modifiers?.some(m=>m.kind===ts.SyntaxKind.AsyncKeyword);
      // Track exact constructed values rather than separate syntactic patterns
      // for record shape, returned observations and literal destinations.
      // Unknown values stay opaque. Only the conservative upper bound
      // may carry an unknown ordinary-data projection; it never certifies
      // a concrete read, prototype/accessor, arbitrary call or mutation.
      const unknown={kind:'unknown'};
      const literal=value=>({kind:'literal',value});
      const boolean=value=>value?.kind==='literal'&&typeof value.value==='boolean';
      const integer=value=>value?.kind==='literal'&&Number.isSafeInteger(value.value);
      // The existing exact scalar operators also have a conservative
      // interpretation. An unknown typed ordinary scalar never becomes an
      // exact value. Actual ordinary data outside the static type may coerce,
      // round or throw; its effects are not a witness or inertness proof.
      // Do not abstract away external observations, arbitrary calls or any.
      function scalarType(n,flags){
        function matches(type){
          return !!(type.flags&flags)||!!type.isUnion?.()&&type.types.every(matches);
        }
        return matches(checker.getTypeAtLocation(n));
      }
      function abstractScalar(operands,flags){
        if(possibleChoices===null||!operands.some(([value])=>value?.kind==='unknown')||
           !operands.every(([value,n])=>value&&
               ['unknown','literal','numeric-literal'].includes(value.kind)&&scalarType(n,flags)))return null;
        uncertainOrdinaryEvaluation=true;
        return unknown;
      }
      // All resolved external predicates share the same decision and replay.
      // No independent second external choice or provider distribution is
      // assumed. The predicate's provenance stays tied to its actual read.
      function decide(observation,predicate){
        if(possibleChoices!==null){
          const {kind,...origin}=observation;
          possibleControls.push({...origin,...predicate,dependency:'possible-control',decision_index:decisionIndex});
          return possibleDecision();
        }
        if(probe.decision)return null;
        const {kind,...origin}=observation;
        probe.decision={...origin,...predicate};
        return choice===null?null:literal(choice);
      }
      function condition(value,site){
        if(boolean(value))return value;
        if(possibleChoices!==null&&value?.kind==='unknown')return possibleDecision();
        if(value?.kind==='observation'&&!value.transform&&value.member==='ok'&&
           value.identity?.startsWith('network-response:'))
          return decide(value,{condition_site:location(site),predicate:'standard-response-boolean'});
        return null;
      }
      const explicitUndefined=new Set(undefinedPaths.map(p=>JSON.stringify(p))), consumedUndefined=new Set();
      if(explicitUndefined.size!==undefinedPaths.length)return null;
      function exactInput(value,site,inputPath){
        if(--budget<0)return null;
        const identity=JSON.stringify(inputPath);
        if(explicitUndefined.has(identity)){
          if(value===null||typeof value!=='object'||Array.isArray(value)||
             Object.keys(value).length!==1||value.$cat_presence!=='undefined')return null;
          consumedUndefined.add(identity);
          return literal(undefined);
        }
        if(value===null||typeof value==='boolean'||typeof value==='string'||Number.isSafeInteger(value))
          return literal(value);
        if(typeof value!=='object')return null;
        const array=Array.isArray(value),fields=new Map();
        for(const [key,child] of Object.entries(value)){
          if(key==='__proto__')return null;
          const item=exactInput(child,site,[...inputPath,array?Number(key):key]);
          if(item===null)return null;
          fields.set(array?Number(key):key,item);
        }
        return {kind:array?'array':'record',fields,site};
      }
      function throughCall(value,site){
        if(--budget<0)return null;
        if(value.kind==='observation'||value.kind==='external-result'||value.kind==='response'||value.kind==='response-data-promise')
          return {...value,call_path:[site,...value.call_path]};
        if(value.kind==='record'||value.kind==='array'){
          const fields=new Map();
          for(const [key,member] of value.fields){
            const next=throughCall(member,site);
            if(next===null)return null;
            fields.set(key,next);
          }
          return {...value,fields};
        }
        return value;
      }
      function functionFlow(fn,args,callPath=[]){
        if(!fn||stack.has(fn)||stack.size>=32||fn.parameters.length!==args.length||
           fn.parameters.some(p=>!ts.isIdentifier(p.name)||
             p.initializer||p.dotDotDotToken||p.questionToken||p.modifiers?.length)) return null;
        const env=new Map();
        fn.parameters.forEach((p,i)=>env.set(symbolAt(p.name),args[i]));
        stack.add(fn);
        try{
          function flow(n){
            if(!n||--budget<0) return null;
            if(ts.isIdentifier(n)){
              const symbol=symbolAt(n);
              if(env.has(symbol))return env.get(symbol);
              // Resolve the actual global intrinsic, not a shadowed spelling.
              if(n.text==='undefined'&&symbol?.getName()==='undefined'&&
                 (symbol.flags&ts.SymbolFlags.Transient)&&!symbol.declarations?.length&&
                 checker.getTypeAtLocation(n).flags===ts.TypeFlags.Undefined)return literal(undefined);
              return null;
            }
            if(ts.isStringLiteral(n))return literal(n.text);
            if(ts.isNumericLiteral(n)){
              const number=Number(n.text);
              return Number.isSafeInteger(number)?literal(number):
                Number.isFinite(number)?{kind:'numeric-literal',value:number}:null;
            }
            if(n.kind===ts.SyntaxKind.TrueKeyword)return literal(true);
            if(n.kind===ts.SyntaxKind.FalseKeyword)return literal(false);
            if(n.kind===ts.SyntaxKind.NullKeyword)return literal(null);
            if(ts.isParenthesizedExpression(n)) return flow(n.expression);
            if(ts.isAwaitExpression(n)){
              const value=flow(n.expression);
              if(!value)return null;
              // Awaited real network results carry their provider identity.
              // Rejection/exception paths are not modeled by this value flow.
              if(value.kind==='external-result'){
                unresolved_external_control=true;
                return {...value,kind:'response'};
              }
              if(value.kind==='response-data-promise'){
                unresolved_external_control=true;
                return {...value,kind:'observation',capability:'network',
                        identity:'network-response:'+value.target};
              }
              return null;
            }
            if(ts.isVoidExpression(n)) return flow(n.expression)===null?null:{kind:'void'};
            if(ts.isConditionalExpression(n)){
              const selected=condition(flow(n.condition),n.condition);
              return selected?flow(selected.value?n.whenTrue:n.whenFalse):null;
            }
            if(ts.isPrefixUnaryExpression(n)&&n.operator===ts.SyntaxKind.ExclamationToken){
              const value=condition(flow(n.operand),n.operand);
              return value?literal(!value.value):null;
            }
            // Exact ordinary scalar arithmetic composes the existing legal
            // input tuples through helpers and branches. No coercion, rounded
            // result, or assumption about an unknown input is a proof.
            if(ts.isPrefixUnaryExpression(n)&&n.operator===ts.SyntaxKind.MinusToken){
              const value=flow(n.operand);
              return integer(value)?literal(-value.value):
                abstractScalar([[value,n.operand]],ts.TypeFlags.NumberLike);
            }
            if(ts.isBinaryExpression(n)&&[ts.SyntaxKind.LessThanToken,ts.SyntaxKind.LessThanEqualsToken,
                ts.SyntaxKind.GreaterThanToken,ts.SyntaxKind.GreaterThanEqualsToken].includes(n.operatorToken.kind)){
              const left=flow(n.left),right=flow(n.right);
              const operator=n.operatorToken.getText();
              const compare=(a,b)=>operator==='<'?a<b:operator==='<='?a<=b:operator==='>'?a>b:a>=b;
              if((integer(left)&&integer(right))||
                 (left?.kind==='literal'&&right?.kind==='literal'&&
                  typeof left.value==='string'&&typeof right.value==='string'))
                return literal(compare(left.value,right.value));
              const operands=[[left,n.left],[right,n.right]];
              if(abstractScalar(operands,ts.TypeFlags.NumberLike)||
                 abstractScalar(operands,ts.TypeFlags.StringLike))return possibleDecision();
              const observation=left?.kind==='observation'?left:right?.kind==='observation'?right:null;
              const threshold=observation===left?right:left;
              // Use only resolved standard value domains. Endpoints must
              // distinguish the ordered predicate; do not claim a clock
              // occurrence, actual RNG distribution, or provider availability.
              if(!observation||observation.transform||
                 !['literal','numeric-literal'].includes(threshold?.kind)||
                 typeof threshold.value!=='number')return null;
              const bounds=observation.identity==='random:Math.random'&&threshold.value>0&&threshold.value<1
                ? [0,1-Number.EPSILON/2]
                : observation.identity==='clock:Date.now' ? [-8640000000000000,8640000000000000]
                : null;
              if(!bounds)return null;
              function at(value){
                const a=observation===left?value:threshold.value,b=observation===left?threshold.value:value;
                return compare(a,b);
              }
              if(at(bounds[0])===at(bounds[1]))return null;
              return decide(observation,{comparison_site:location(n),operator,
                threshold:threshold.value,observation_operand:observation===left?'left':'right'});
            }
            if(ts.isBinaryExpression(n)){
              const op=n.operatorToken.kind;
              if([ts.SyntaxKind.PlusToken,ts.SyntaxKind.MinusToken,ts.SyntaxKind.AsteriskToken,
                  ts.SyntaxKind.SlashToken,ts.SyntaxKind.PercentToken].includes(op)){
                const left=flow(n.left),right=flow(n.right);
                if(!integer(left)||!integer(right))
                  return abstractScalar([[left,n.left],[right,n.right]],ts.TypeFlags.NumberLike);
                const a=left.value,b=right.value;
                if((op===ts.SyntaxKind.SlashToken||op===ts.SyntaxKind.PercentToken)&&b===0)return null;
                if(op===ts.SyntaxKind.SlashToken&&a%b!==0)return null;
                const result=op===ts.SyntaxKind.PlusToken?a+b:op===ts.SyntaxKind.MinusToken?a-b:
                  op===ts.SyntaxKind.AsteriskToken?a*b:op===ts.SyntaxKind.SlashToken?a/b:a%b;
                return Number.isSafeInteger(result)?literal(result):null;
              }
              if(op===ts.SyntaxKind.AmpersandAmpersandToken||op===ts.SyntaxKind.BarBarToken){
                const rawLeft=flow(n.left),left=condition(rawLeft,n.left);
                if(!left)return null;
                const short=op===ts.SyntaxKind.AmpersandAmpersandToken?!left.value:left.value;
                // JS short-circuit returns the actual operand, not its
                // truthiness. In the overapproximation never invent a value.
                if(short)return possibleChoices!==null&&rawLeft.kind==='unknown'?rawLeft:left;
                const right=flow(n.right);
                return possibleChoices!==null?right:condition(right,n.right);
              }
              if(op===ts.SyntaxKind.EqualsEqualsEqualsToken||op===ts.SyntaxKind.ExclamationEqualsEqualsToken){
                let left=flow(n.left),right=flow(n.right);
                if(boolean(right)&&left?.kind==='observation')left=condition(left,n.left);
                if(boolean(left)&&right?.kind==='observation')right=condition(right,n.right);
                if(possibleChoices!==null&&left&&right&&
                   ['unknown','literal'].includes(left.kind)&&['unknown','literal'].includes(right.kind)&&
                   (left.kind==='unknown'||right.kind==='unknown'))return possibleDecision();
                if(left?.kind!=='literal'||right?.kind!=='literal')return null;
                return literal(op===ts.SyntaxKind.EqualsEqualsEqualsToken?left.value===right.value:left.value!==right.value);
              }
              return null;
            }
            if(ts.isPropertyAccessExpression(n)||ts.isElementAccessExpression(n)){
              if(n.questionDotToken)return null;
              const base=flow(n.expression);
              if(base?.kind==='response'&&ts.isPropertyAccessExpression(n)&&
                 lib(symbolAt(n.name))&&['ok','status'].includes(n.name.text)){
                return {...base,kind:'observation',capability:'network',
                        identity:'network-response:'+base.target,source_site:base.site,
                        site:location(n),member:n.name.text};
              }
              if(!base||!['record','array','unknown'].includes(base.kind))return null;
              const field=ts.isPropertyAccessExpression(n)?literal(n.name.text):flow(n.argumentExpression);
              if(field?.kind!=='literal')return null;
              const key=field.value;
              if(base.kind==='unknown'){
                if(possibleChoices===null||!ordinaryData(checker.getTypeAtLocation(n.expression),new Set())||key==='__proto__'||
                   !(typeof key==='string'||Number.isSafeInteger(key)&&key>=0))return null;
                // A normal ordinary-data read supplies no known value.
                // Do not infer presence or validity of the receiver; a
                // throwing read is only a shorter path with no extra effect.
                uncertainOrdinaryEvaluation=true;
                return unknown;
              }
              // Exact mode still requires a known own member. No coercion
              // or prototype lookup is used to establish concrete values.
              if(base.kind==='record'&&typeof key!=='string'||
                 base.kind==='array'&&(!Number.isSafeInteger(key)||key<0))return null;
              return base.fields.get(key)??null;
            }
            if(ts.isObjectLiteralExpression(n)||ts.isArrayLiteralExpression(n)){
              const record=ts.isObjectLiteralExpression(n),fields=new Map();
              for(const [i,el] of [...(record?n.properties:n.elements)].entries()){
                const shorthand=record&&ts.isShorthandPropertyAssignment(el)&&!el.objectAssignmentInitializer;
                if(record&&(!shorthand&&(!ts.isPropertyAssignment(el)||!(ts.isIdentifier(el.name)||ts.isStringLiteral(el.name)))))return null;
                const field=record?el.name.text:i;
                if(field==='__proto__'||fields.has(field))return null;
                const found=shorthand?env.get(checker.getShorthandAssignmentValueSymbol(el))??null:flow(record?el.initializer:el);
                if(found===null)return null;
                fields.set(field,found);
              }
              return {kind:record?'record':'array',fields,site:location(n)};
            }
            if(!ts.isCallExpression(n)||n.questionDotToken||n.arguments.some(ts.isSpreadElement)) return null;
            const call=callNodes.get(n);
            if(!call) return null;
            if(n.arguments.length===0&&ts.isPropertyAccessExpression(n.expression)&&!n.expression.questionDotToken&&
               ['clock','random'].includes(call.capability_candidate)&&call.origin==='standard-library')
              return {kind:'observation',capability:call.capability_candidate,identity:call.capability_identity,site:call.site,call_path:[]};
            // Own-property presence is exact for the ordinary records
            // already represented by the finite input/record evaluator.
            if(call.origin==='standard-library'&&call.callee==='hasOwn'&&
               ts.isPropertyAccessExpression(n.expression)&&!n.expression.questionDotToken&&
               lib(symbolAt(n.expression.expression))&&symbolAt(n.expression.expression)?.getName()==='Object'&&
               n.arguments.length===2){
              const object=flow(n.arguments[0]),key=flow(n.arguments[1]);
              if(key?.kind!=='literal'||typeof key.value!=='string')return null;
              if(possibleChoices!==null&&object?.kind==='unknown'){
                if(!ordinaryData(checker.getTypeAtLocation(n.arguments[0]),new Set()))return null;
                uncertainOrdinaryEvaluation=true;
                return possibleDecision();
              }
              if(object?.kind!=='record')return null;
              return literal(object.fields.has(key.value));
            }
            // Resolved standard conversion preserves a clock/RNG value's
            // direct contribution to a string request body. No user method,
            // object coercion or arbitrary transformation is assumed.
            if(call.origin==='standard-library'&&call.callee==='String'&&
               ts.isIdentifier(n.expression)&&n.arguments.length===1){
              const value=flow(n.arguments[0]);
              if(value?.kind==='literal'||value?.kind==='numeric-literal')return literal(String(value.value));
              if(value?.kind==='observation'&&['clock','random'].includes(value.capability)&&!value.transform)
                return {...value,transform:'standard-string'};
              return null;
            }
            // A standard returned Response contains a real serialized JSON
            // body, not a projection of a DTO. Only the default response
            // constructor with an entirely exact ordinary record is admitted.
            // Unknown serialization, user methods and custom init are not
            // certified as this carrier.
            if(call.origin==='standard-library'&&call.callee==='json'&&
               ts.isPropertyAccessExpression(n.expression)&&!n.expression.questionDotToken&&
               lib(symbolAt(n.expression.expression))&&symbolAt(n.expression.expression)?.getName()==='Response'&&
               n.arguments.length===1){
              const body=flow(n.arguments[0]);
              if(body?.kind!=='record'||exact(body)===undefined)return null;
              return {kind:'json-response',body,site:call.site};
            }
            // Response methods must resolve to the standard library AND
            // receive a value actually derived from this fetch invocation.
            if(call.origin==='standard-library'&&ts.isPropertyAccessExpression(n.expression)&&
               !n.expression.questionDotToken&&['json','text'].includes(call.callee)&&!n.arguments.length){
              const base=flow(n.expression.expression);
              if(base?.kind!=='response')return null;
              return {...base,kind:'response-data-promise',source_site:base.site,
                      site:call.site,member:call.callee};
            }
            // Use the same ordinary values for destinations and request
            // data. Only representable, valid method/string-body requests
            // can be compared; unsupported options never count as proof.
            if(call.origin==='standard-library'&&call.capability_candidate==='network'&&
               ts.isIdentifier(n.expression)&&[1,2].includes(n.arguments.length)){
              const value=flow(n.arguments[0]);
              if(value?.kind!=='literal'||typeof value.value!=='string')return null;
              const target=value.value;
              let url;
              try{url=new URL(target);}catch{return null;}
              if(!/^https?:\/\//i.test(target)||!['http:','https:'].includes(url.protocol)||url.username||url.password) return null;
              let method='GET',body=null;
              if(n.arguments.length===2){
                const options=flow(n.arguments[1]);
                if(options?.kind!=='record'||[...options.fields.keys()].some(k=>!['method','body'].includes(k)))return null;
                const verb=options.fields.get('method');
                if(verb){
                  if(verb.kind!=='literal'||typeof verb.value!=='string'||
                     !['GET','HEAD','POST','PUT','DELETE','OPTIONS','PATCH'].includes(verb.value.toUpperCase()))return null;
                  // Fetch normalizes the six standard methods; PATCH is
                  // case-sensitive, so accept its canonical spelling only.
                  if(verb.value.toUpperCase()==='PATCH'&&verb.value!=='PATCH')return null;
                  method=verb.value.toUpperCase();
                }
                const data=options.fields.get('body');
                if(data&&!(data.kind==='literal'&&data.value===null)){
                  if(['GET','HEAD'].includes(method))return null;
                  if(data.kind==='literal'&&typeof data.value==='string'){
                    // Use actual UTF-8 request bytes (lone surrogates are
                    // replaced by Web/Node string-body encoding).
                    body=Buffer.from(data.value,'utf8').toString('hex');
                  }else if(data.kind==='observation'&&data.transform==='standard-string'){
                    effectValues.push({member:data,action_site:call.site,target,action_path:['body']});
                    body=undefined;
                  }else return null;
                }
              }
              url.hash='';
              actions.push({capability:'network',identity:'network:'+target,target,site:call.site,call_path:callPath,
                            request:{url:url.href,method,...(body===undefined?{}:{body})},request_complete:body!==undefined});
              return {kind:'external-result',target,site:call.site,call_path:callPath};
            }
            if(call.resolution!=='direct-local-function') return null;
            const actual=n.arguments.map(flow);
            if(actual.some(a=>a===null)) return null;
            const body=bodies.get(call.target_function);
            // Do not mistake an async local helper's Promise for a value.
            // Direct async roots are admitted; async helper composition
            // remains unresolved until the awaited result can be modeled.
            if(!body||asyncFunction(body))return null;
            const found=functionFlow(body,actual,[...callPath,call.site]);
            return found===null?null:throughCall(found,call.site);
          }
          const next={returned:false};
          function statement(n){
            if(--budget<0)return null;
            if(ts.isBlock(n)){
              for(const child of n.statements){
                const result=statement(child);
                if(result===null||result.returned)return result;
              }
              return next;
            }
            if(ts.isIfStatement(n)){
              const selected=condition(flow(n.expression),n.expression);
              if(!selected)return null;
              return selected.value?statement(n.thenStatement):n.elseStatement?statement(n.elseStatement):next;
            }
            if(ts.isReturnStatement(n)){
              const value=n.expression?flow(n.expression):{kind:'void'};
              return value===null?null:{returned:true,value};
            }
            if(ts.isExpressionStatement(n))return flow(n.expression)===null?null:next;
            if(!ts.isVariableStatement(n)||n.modifiers?.length||
               !(n.declarationList.flags&ts.NodeFlags.Const))return null;
            for(const d of n.declarationList.declarations){
              if(!ts.isIdentifier(d.name)||!d.initializer)return null;
              const value=flow(d.initializer),id=symbolAt(d.name);
              if(value===null||!id||env.has(id))return null;
              env.set(id,value);
            }
            return next;
          }
          if(!ts.isBlock(fn.body))return flow(fn.body);
          const result=statement(fn.body);
          return result===null?null:result.returned?result.value:{kind:'void'};
        }finally{stack.delete(fn);}
      }
      const fn=bodies.get(root.function_id);
      if(!fn)return null;
      if(inputValues!==null&&inputValues.length!==fn.parameters.length)return null;
      const args=inputValues===null?fn.parameters.map(()=>unknown):
        inputValues.map((value,i)=>exactInput(value,location(fn.parameters[i]),[i]));
      if(args.some(a=>a===null)||consumedUndefined.size!==explicitUndefined.size)return null;
      const value=functionFlow(fn,args);
      if(value===null)return null;
      const observations=[];
      let external_result_observed=false;
      function collect(member,return_path=[]){
        if(--budget<0)return false;
        if(member.kind==='observation'){
          const {kind,...observation}=member;
          observations.push({...observation,return_path});
        }else if(member.kind==='json-response'){
          return collect(member.body,return_path);
        }else if(['external-result','response','response-data-promise'].includes(member.kind)){
          external_result_observed=true;
        }else if(member.kind==='record'||member.kind==='array'){
          for(const [field,child] of member.fields)if(!collect(child,[...return_path,field]))return false;
        }
        return true;
      }
      if(!collect(value))return null;
      if(possibleChoices!==null)observations.push(...possibleControls);
      for(const {member,...effect} of effectValues){
        const {kind,...observation}=member;
        observations.push({...observation,...effect,dependency:'action-data'});
      }
      // Async functions may fail or reject before their normal return.
      // Preserve individual fulfilled-path evidence, never close that
      // unmodeled exception/control space or prove all return records.
      if(asyncFunction(fn))unresolved_external_control=true;
      function exact(member){
        if(--budget<0)return undefined;
        if(member.kind==='literal')return member.value;
        if(!['record','array'].includes(member.kind))return undefined;
        const values=[];
        for(const [key,child] of member.fields){
          const result=exact(child);
          if(result===undefined)return undefined;
          values.push([key,result]);
        }
        return member.kind==='record'?Object.fromEntries(values):values.map(([,v])=>v);
      }
      const raw=value.kind==='json-response'?value.body:value;
      const record=raw.kind==='record'?{site:raw.site,fields:[...raw.fields].map(([key,member])=>{
        const result=exact(member);
        return result===undefined?{key}:{key,value:result};
      }),...(value.kind==='json-response'?{carrier:'standard-response-json',carrier_site:value.site}:{})}:null;
      const exactResult=choice===null&&possibleChoices===null?undefined:exact(raw);
      return {module:root.module,symbol:root.symbol,function_id:root.function_id,observations,actions,record:unresolved_external_control?null:record,
              external_result_observed,unresolved_external_control,
              ...(choice===null&&possibleChoices===null?{}:{control_result:uncertainOrdinaryEvaluation?null:
                value.kind==='void'?{kind:'void'}:
                exactResult===undefined?null:{kind:value.kind==='json-response'?'json-response':'exact',value:exactResult}}),
              ...(inputValues===null?{}:{input_values:inputValues,input_undefined_paths:undefinedPaths})};
    }
    function rootFlow(root,inputValues=null,undefinedPaths=[]){
      const probe={};
      const plain=evaluateRoot(root,inputValues,probe,null,null,undefinedPaths);
      if(plain!==null){
        const {record,...flow}=plain;
        return {...flow,return_records:record?[record]:[],return_records_complete:record!==null};
      }
      if(!probe.decision)return null;
      const yesProbe={},noProbe={};
      const yes=evaluateRoot(root,inputValues,yesProbe,true,null,undefinedPaths),
            no=evaluateRoot(root,inputValues,noProbe,false,null,undefinedPaths);
      if(!yes||!no||!yes.control_result||!no.control_result||
         JSON.stringify(yesProbe.decision)!==JSON.stringify(probe.decision)||
         JSON.stringify(noProbe.decision)!==JSON.stringify(probe.decision)||
         yes.external_result_observed||no.external_result_observed||
         [...yes.actions,...no.actions].some(a=>!a.request_complete))return null;
      // Compare semantic ordinary values, not AST locations or record key order.
      const differs=JSON.stringify(canonical(yes.control_result))!==JSON.stringify(canonical(no.control_result))||
        JSON.stringify(yes.actions.map(a=>a.request))!==JSON.stringify(no.actions.map(a=>a.request));
      const observations=[...new Map([...yes.observations,...no.observations,
        ...(differs?[{...probe.decision,dependency:'control'}]:[])].map(o=>[JSON.stringify(o),o])).values()];
      // Preserve each actual abstract execution's raw return record. The
      // consumer must prove every alternative, not merge fields across paths
      // or treat one conforming record as coverage of the others.
      const return_records=[[true,yes],[false,no]].flatMap(([branch,path])=>
        path.record?[{...path.record,control_branch:branch}]:[]);
      const actions=[...new Map([...yes.actions,...no.actions].map(a=>[JSON.stringify(a),a])).values()];
      return {module:root.module,symbol:root.symbol,function_id:root.function_id,observations,actions,return_records,
              return_records_complete:return_records.length===2,
              external_result_observed:false,control_dependency:true,
              unresolved_external_control:yes.unresolved_external_control||no.unresolved_external_control,
              ...(inputValues===null?{}:{input_values:inputValues,input_undefined_paths:undefinedPaths})};
    }
    // Explore a bounded superset of all ordinary-data input/observation
    // choices only where the exact interpretation could not cover a root.
    // Every leaf must complete. Unknown calls/data, async control and
    // incomplete exploration remain unproved. Never use these rows as
    // individual observation/action evidence or record witnesses.
    function possibleRootFlow(root){
      const pending=[[]], completed=[];
      let attempts=0;
      while(pending.length){
        if(++attempts>255)return null;
        const choices=pending.pop(), probe={};
        const row=evaluateRoot(root,null,probe,null,choices);
        if(row){
          if(row.external_result_observed||row.unresolved_external_control)return null;
          completed.push({row,choices});
        }else if(probe.needsDecision){
          if(choices.length>=7)return null;
          pending.push([...choices,false],[...choices,true]);
        }else return null;
      }
      if(!completed.length)return null;
      // An overapproximation may conservatively mention an external
      // predicate even if it does not determine any behavior. Remove it
      // only when *all* leaves under that decision have exactly the same
      // observable return and complete ordered request sequence. This
      // needs no feasibility or independence assumptions about choices.
      // Unknown values, incomplete requests and direct observations are
      // never erased by this comparison.
      const outcomes=new Map();
      const prefix=(choices,length)=>JSON.stringify(choices.slice(0,length));
      for(const {row,choices} of completed){
        const outcome=row.control_result&&row.actions.every(a=>a.request_complete)
          ? JSON.stringify(canonical([row.control_result,row.actions.map(a=>a.request)]))
          : null;
        for(let i=0;i<choices.length;i++){
          const id=prefix(choices,i);
          if(!outcomes.has(id))outcomes.set(id,outcome);
          else if(outcomes.get(id)!==outcome)outcomes.set(id,null);
        }
      }
      const observations=completed.flatMap(({row,choices})=>row.observations.flatMap(o=>{
        if(o.dependency!=='possible-control')return [o];
        const {decision_index,...observation}=o;
        const outcome=outcomes.get(prefix(choices,decision_index));
        return typeof outcome==='string'?[]:[observation];
      }));
      const unique=rows=>[...new Map(rows.map(r=>[JSON.stringify(r),r])).values()];
      return {module:root.module,symbol:root.symbol,function_id:root.function_id,
        observations:unique(observations),
        actions:unique(completed.flatMap(({row})=>row.actions)),
        external_result_observed:false,unresolved_external_control:false,
        method:'conservative-ordinary-paths/v1',path_count:completed.length};
    }
    const defaults=exports.map(root=>rootFlow(root)).filter(Boolean);
    const coveredRoots=new Set(defaults.map(f=>f.module+'#'+f.symbol));
    possible_callable_flows=exports.filter(r=>!coveredRoots.has(r.module+'#'+r.symbol))
      .map(possibleRootFlow).filter(Boolean);
    for(const [symbol,input] of Object.entries(finiteInputs)){
      const modules=input?.entrypoint_modules;
      if(modules!==undefined&&(!Array.isArray(modules)||
         !modules.every(p=>typeof p==='string')))continue;
      const roots=exports.filter(root=>root.symbol===symbol&&
        (modules===undefined||modules.includes(root.module)));
      const cases=input?.cases,undefinedPaths=input?.undefined_paths;
      if(roots.length!==1||!Array.isArray(cases)||cases.length>128||
         !Array.isArray(undefinedPaths)||!undefinedPaths.every(p=>Array.isArray(p)&&p.length&&
           Number.isSafeInteger(p[0])&&p[0]>=0&&p.slice(1).every(k=>typeof k==='string')))continue;
      for(const values of cases){
        if(!Array.isArray(values))continue;
        const result=rootFlow(roots[0],values,undefinedPaths);
        if(result!==null)finite_callable_flows.push(result);
      }
    }
    return defaults;
  }
  const callableFlows=directCallableFlows();
  const direct_return_flows=callableFlows.filter(f=>f.observations.length)
    .map(({actions,return_records,return_records_complete,...f})=>({...f,method:f.control_dependency?'resolved-control-dependency/v1':'direct-return-identity/v1'}));
  const direct_action_calls=callableFlows.filter(f=>f.actions.length)
    .map(({observations,return_records,return_records_complete,...f})=>({...f,method:f.control_dependency?'resolved-control-dependency/v1':'direct-network-invocation/v1'}));
  const direct_return_records=callableFlows.flatMap(({observations,actions,return_records,return_records_complete,...f})=>
    return_records.map(record=>({...f,...record,method:'direct-return-record/v1'})));
  source_discovery={status:'candidate',scope:'compiler-resolved exports and calls in explicit source files; direct function paths only',
    source_files:files.map(relative),source_sha256:hashes,exports,calls,direct_return_flows,direct_action_calls,direct_return_records,configuration,
    complete_callable_flows:callableFlows,
    ...(possible_callable_flows.length?{possible_callable_flows}:{}),
    ...(suppliedInputs?{finite_callable_flows}:{}),
    compiler:{version:ts.version,sha256:digest(compiler)},
    limitations:['language exports are not semantic Interfaces','signature resolution is not dynamic dispatch proof',
      'direct paths alone do not prove feasible execution or dataflow relevance','direct return identity and network invocation proofs assume ordinary data and unmodified standard intrinsics','unresolved and indirect paths are not covered',
      'type strings are not CAT state-space conformance','no closure or individual obligation coverage']};
  if(discoveryOnly){
    console.log(JSON.stringify({status:'candidate',source_discovery}));
    process.exit(0);
  }
  const funcs = new Map(), publicNames = new Set(), graph = new Map();
  const typeFiles = new Set(program.getSourceFiles().filter(f=>!program.isSourceFileDefaultLibrary(f)).map(f=>{const file=fs.realpathSync(f.fileName); requireThat(inside(repo,file) && !file.includes(path.sep+'node_modules'+path.sep), 'nonlocal data type dependency'); requireThat(!/@ts-(?:nocheck|ignore|expect-error)\b/.test(f.text),'typecheck suppression in dependency'); return file;}));
  const symbol = node => checker.getSymbolAtLocation(node);
  const nameOf = node => ts.isIdentifier(node) ? node.text : '';
  const modifiers = node => node.modifiers?.map(m=>m.kind) ?? [];
  const primitive = (type, flags) => !!(type.flags & flags) || !!type.isUnion?.() && type.types.every(t=>primitive(t,flags));
  const numeric = type => primitive(type,ts.TypeFlags.NumberLike);
  const text = type => primitive(type,ts.TypeFlags.StringLike);
  const array = type => checker.isArrayType(type) || checker.isTupleType(type);
  const libSymbol = (node, name) => { const s=symbol(node); return s?.name===name && !!s.declarations?.length && s.declarations.every(d => program.isSourceFileDefaultLibrary(d.getSourceFile())); };
  const remember = node => { const f=node.getSourceFile(); if (!program.isSourceFileDefaultLibrary(f)) { requireThat(inside(repo,f.fileName), 'data type outside repository'); typeFiles.add(f.fileName); } };
  const data = (type, opaque, visited=new Set()) => ordinaryData(type,opaque,visited,remember);
  for(const sf of sources){
    requireThat(!sf.referencedFiles.length&&!sf.typeReferenceDirectives.length&&!sf.libReferenceDirectives.length,'reference directives unsupported');
    requireThat(!/@ts-(?:nocheck|ignore|expect-error)\b/.test(sf.text),'typecheck suppression unsupported');
    for(const statement of sf.statements){
      if(ts.isImportDeclaration(statement)){
        requireThat(statement.importClause?.isTypeOnly && ts.isStringLiteral(statement.moduleSpecifier) && statement.moduleSpecifier.text.startsWith('.'), 'runtime or external import unsupported');
        continue;
      }
      // The same proof works for local helpers: they need not be exported.
      // Still exclude runtime initialization and unsupported declarations.
      const mods=modifiers(statement), exported=mods.length===1&&mods[0]===ts.SyntaxKind.ExportKeyword;
      requireThat(ts.isFunctionDeclaration(statement)&&statement.name&&statement.body&&!statement.asteriskToken&&
        (mods.length===0||exported),'unsupported top-level declaration');
      const id=symbol(statement.name), name=statement.name.text;
      requireThat(id&&!funcs.has(id)&&(!exported||!publicNames.has(name)),'duplicate function declaration');
      if(exported) publicNames.add(name);
      funcs.set(id,statement);graph.set(id,new Set());
    }
  }
  requireThat(funcs.size>0 && funcs.size<=32,'empty or excessive function scope');
  const typeOf = node => checker.getTypeAtLocation(node);
  const magic = new Set(['__proto__','prototype','constructor','caller','callee','arguments']);
  const K=ts.SyntaxKind;
  const comparisons = new Set([K.LessThanToken,K.LessThanEqualsToken,K.GreaterThanToken,K.GreaterThanEqualsToken]);
  const logical = new Set([K.AmpersandAmpersandToken,K.BarBarToken,K.EqualsEqualsEqualsToken,K.ExclamationEqualsEqualsToken]);
  for(const [functionId,fn] of funcs){
    const locals=new Set(), ownedArrays=new Set(), opaque=new Set();
    for(const tp of fn.typeParameters??[]){
      requireThat(!tp.constraint&&!tp.default&&!tp.modifiers?.length,'only opaque unconstrained type parameters supported');
      opaque.add(symbol(tp.name));
    }
    function parameter(p, target){
      requireThat(ts.isIdentifier(p.name)&&!p.initializer&&!p.dotDotDotToken&&!p.questionToken&&!p.modifiers?.length,'unsupported parameter');
      requireThat(data(typeOf(p),opaque),'non-data parameter: '+p.name.text);
      target.add(symbol(p.name));
    }
    for(const p of fn.parameters){ requireThat(!!p.type,'explicit parameter type required'); parameter(p,locals); }
    const seen = node => node.getText().slice(0,100);
    function expression(n, env=locals){
      requireThat(!!n,'expression missing');
      if(ts.isIdentifier(n)){requireThat(env.has(symbol(n)),'ambient or unresolved identifier: '+n.text);return;}
      if(ts.isStringLiteral(n)||ts.isNumericLiteral(n)||[K.TrueKeyword,K.FalseKeyword,K.NullKeyword].includes(n.kind))return;
      if(ts.isParenthesizedExpression(n)||ts.isNonNullExpression(n)){expression(n.expression,env);return;}
      if(ts.isPrefixUnaryExpression(n)){requireThat(n.operator===K.ExclamationToken||(n.operator===K.MinusToken&&numeric(typeOf(n.operand))),'unsupported unary operator');expression(n.operand,env);return;}
      if(ts.isConditionalExpression(n)){expression(n.condition,env);expression(n.whenTrue,env);expression(n.whenFalse,env);return;}
      if(ts.isPropertyAccessExpression(n)){
        expression(n.expression,env);const base=checker.getNonNullableType(typeOf(n.expression));
        requireThat(!n.questionDotToken&&!magic.has(n.name.text)&&data(base,opaque),'unsupported property access: '+seen(n));
        if(array(base)){requireThat(n.name.text==='length','array properties other than length unsupported');return;}
        requireThat(!(base.flags&ts.TypeFlags.TypeParameter)&&!(base.flags&(ts.TypeFlags.StringLike|ts.TypeFlags.NumberLike|ts.TypeFlags.BooleanLike)), 'non-record property access');
        const prop=checker.getPropertyOfType(base,n.name.text);
        requireThat(prop?.declarations?.every(d=>ts.isPropertySignature(d)&&!ts.isComputedPropertyName(d.name)),'not a declared data property');return;
      }
      if(ts.isElementAccessExpression(n)){
        requireThat(!n.questionDotToken&&array(typeOf(n.expression))&&numeric(typeOf(n.argumentExpression)),'only typed array indexing allowed');
        expression(n.expression,env);expression(n.argumentExpression,env);return;
      }
      if(ts.isArrayLiteralExpression(n)){
        for(const el of n.elements){if(ts.isSpreadElement(el)){requireThat(array(typeOf(el.expression)),'non-array spread');expression(el.expression,env);}else expression(el,env);}return;
      }
      if(ts.isObjectLiteralExpression(n)){
        const keys=new Set();for(const prop of n.properties){requireThat(ts.isPropertyAssignment(prop)&&(ts.isIdentifier(prop.name)||ts.isStringLiteral(prop.name))&&!magic.has(prop.name.text)&&!keys.has(prop.name.text),'unsupported object property');keys.add(prop.name.text);expression(prop.initializer,env);}return;
      }
      if(ts.isBinaryExpression(n)){
        const op=n.operatorToken.kind;
        requireThat(logical.has(op)||(comparisons.has(op)&&((numeric(typeOf(n.left))&&numeric(typeOf(n.right)))||(text(typeOf(n.left))&&text(typeOf(n.right)))))||
          ([K.PlusToken,K.MinusToken].includes(op)&&numeric(typeOf(n.left))&&numeric(typeOf(n.right))), 'unsupported binary operator: '+seen(n));
        expression(n.left,env);expression(n.right,env);return;
      }
      if(ts.isCallExpression(n)){
        requireThat(!n.questionDotToken&&!n.typeArguments?.length&&!n.arguments.some(ts.isSpreadElement),'unsupported call shape');
        const callee=n.expression;
        if(ts.isIdentifier(callee)){
          const target=symbol(callee);
          if(funcs.has(target)){graph.get(functionId).add(target);}
          else requireThat(libSymbol(callee,'Boolean')&&n.arguments.length===1,'unapproved direct call: '+seen(n));
          n.arguments.forEach(arg=>expression(arg,env));return;
        }
        requireThat(ts.isPropertyAccessExpression(callee)&&!callee.questionDotToken,'unsupported indirect call');
        const base=callee.expression, member=callee.name.text;
        if(ts.isIdentifier(base)&&libSymbol(base,'Number')&&['isFinite','isInteger'].includes(member)){
          requireThat(n.arguments.length===1&&numeric(typeOf(n.arguments[0])),'numeric intrinsic argument invalid');expression(n.arguments[0],env);return;
        }
        if(member==='localeCompare'&&text(typeOf(base))){
          requireThat(n.arguments.length===2&&text(typeOf(n.arguments[0]))&&ts.isStringLiteral(n.arguments[1])&&/^[a-z]{2,3}(?:-[A-Z]{2})?$/.test(n.arguments[1].text),'collation needs explicit fixed locale');
          expression(base,env);expression(n.arguments[0],env);return;
        }
        requireThat(array(typeOf(base))&&['find','every'].includes(member)&&n.arguments.length===1&&ts.isArrowFunction(n.arguments[0]),'unapproved member call: '+seen(n));
        expression(base,env);const callback=n.arguments[0];requireThat(!callback.modifiers?.length&&!callback.typeParameters?.length&&!ts.isBlock(callback.body)&&callback.parameters.length===1,'unsupported array predicate');
        const child=new Set(env);parameter(callback.parameters[0],child);expression(callback.body,child);return;
      }
      fail('unsupported expression: '+seen(n));
    }
    function statement(n){
      if(ts.isBlock(n)){n.statements.forEach(statement);return;}
      if(ts.isReturnStatement(n)){expression(n.expression);return;}
      if(ts.isIfStatement(n)){expression(n.expression);statement(n.thenStatement);if(n.elseStatement)statement(n.elseStatement);return;}
      if(ts.isVariableStatement(n)){
        requireThat(!n.modifiers?.length&&(n.declarationList.flags&ts.NodeFlags.Const),'only const locals allowed');
        for(const d of n.declarationList.declarations){requireThat(ts.isIdentifier(d.name)&&d.initializer,'unsupported local binding');expression(d.initializer);requireThat(data(typeOf(d),opaque),'non-data local');const id=symbol(d.name);locals.add(id);if(ts.isArrayLiteralExpression(d.initializer))ownedArrays.add(id);}return;
      }
      // Destructuring swap of freshly allocated local arrays; never write inputs.
      if(ts.isExpressionStatement(n)&&ts.isBinaryExpression(n.expression)&&n.expression.operatorToken.kind===K.EqualsToken){
        const {left,right}=n.expression;
        requireThat(ts.isArrayLiteralExpression(left)&&ts.isArrayLiteralExpression(right)&&left.elements.length===right.elements.length&&left.elements.length>0,'only local array destructuring assignment allowed');
        for(const el of left.elements){requireThat(ts.isElementAccessExpression(el)&&ts.isIdentifier(el.expression)&&ownedArrays.has(symbol(el.expression)),'write to non-owned array');expression(el);}
        expression(right);return;
      }
      fail('unsupported statement: '+seen(n));
    }
    statement(fn.body);
  }
  const visiting=new Set(), visited=new Set();
  function walk(id){requireThat(!visiting.has(id),'recursive call graph unsupported');if(visited.has(id))return;visiting.add(id);graph.get(id).forEach(walk);visiting.delete(id);visited.add(id);}
  funcs.forEach((_,id)=>walk(id));
  for(const file of typeFiles) observeInput(file);
  const source_sha256=hashes;
  // Reuse the existing compiler-resolved declarations for non-normative
  // boundary discovery. A language export is not a Process Interface.
  const export_candidates = [...funcs.values()].filter(fn=>modifiers(fn).includes(K.ExportKeyword)).map(fn => {
    const sf=fn.getSourceFile();
    const at=sf.getLineAndCharacterOfPosition(fn.name.getStart(sf));
    return {symbol:fn.name.text,path:path.relative(repo,sf.fileName).split(path.sep).join('/'),
      line:at.line+1,column:at.character+1};
  }).sort((a,b)=>a.path<b.path?-1:a.path>b.path?1:a.line-b.line||a.column-b.column);
  // Type dependencies are hashed for freshness, not automatically analyzed
  // for runtime capability use. Only primary checked modules and dependencies
  // with exclusively erased declarations may discharge production scope.
  const analyzed = new Set(files);
  for (const sf of program.getSourceFiles()) {
    if (program.isSourceFileDefaultLibrary(sf)) continue;
    const file=fs.realpathSync(sf.fileName);
    if (typeFiles.has(file) && (sf.isDeclarationFile || sf.statements.every(n=>
      ts.isInterfaceDeclaration(n) || ts.isTypeAliasDeclaration(n) ||
      (ts.isImportDeclaration(n) && n.importClause?.isTypeOnly) ||
      (ts.isExportDeclaration(n) && n.isTypeOnly)))) analyzed.add(file);
  }
  const analyzed_source_files=[...analyzed].map(f=>path.relative(repo,f).split(path.sep).join('/')).sort();
  console.log(JSON.stringify({status:'passed',scope,source_sha256,public_symbols:[...publicNames].sort(),
    export_candidates,analyzed_source_files,compiler:{version:ts.version,sha256:digest(compiler)},source_discovery}));
}catch(e){console.log(JSON.stringify({status:'inconclusive',scope,reason:String(e.message??e),...(source_discovery?{source_discovery}:{})}));process.exitCode=3;}
