// An optional static check of the two application-owned CommonJS modules.
// This never loads the application. The HTTP inspector verifies the actual
// bootstrap, controller, route inventory, loaded files and exchanges.
import fs from 'node:fs';
import {createRequire} from 'node:module';
const [compiler, boot, api, handler, exported] = process.argv.slice(2);
const ts = createRequire(import.meta.url)(compiler);
const K = ts.SyntaxKind;
function need(value) {
  if (!value) throw Error('unsupported application wiring');
}
function statements(path) {
  const sf=ts.createSourceFile(path,fs.readFileSync(path,'utf8'),ts.ScriptTarget.Latest,true,ts.ScriptKind.JS);
  need(!sf.parseDiagnostics.length);
  return sf.statements;
}
const id=n=>ts.isIdentifier(n) && n.text;
const is=(node,text)=>id(node)===text;
const member=(n,base,key)=>ts.isPropertyAccessExpression(n) && !n.questionDotToken &&
  is(n.expression,base) && is(n.name,key);
const call=n=>ts.isCallExpression(n) && !n.questionDotToken;
const literal=n=>ts.isStringLiteral(n)||ts.isNumericLiteral(n)||[K.TrueKeyword,K.FalseKeyword].includes(n.kind);
function single(node){
  need(ts.isVariableStatement(node) && !node.modifiers?.length &&
       (node.declarationList.flags & ts.NodeFlags.Const) && node.declarationList.declarations.length===1);
  const d=node.declarationList.declarations[0];
  need(d.initializer);
  return d;
}
function imported(node,file,from,allowed){
  const {name,initializer:r}=single(node);
  need(call(r)&&is(r.expression,'require')&&r.arguments.length===1&&ts.isStringLiteral(r.arguments[0]));
  const spec=r.arguments[0].text;
  need(from.startsWith('@') ? spec===from : spec.startsWith('./') && createRequire(file).resolve(spec)===from);
  need(ts.isObjectBindingPattern(name)&&name.elements.length);
  return name.elements.map(e=>{
    const key=id(e.name);
    need(key && !e.propertyName && !e.initializer && !e.dotDotDotToken && (!allowed||allowed.includes(key)));
    return key;
  });
}
function fields(n,keys,check){
  return ts.isObjectLiteralExpression(n)&&n.properties.every(p=>ts.isPropertyAssignment(p)&&
    keys.includes(id(p.name))&&check(p.initializer));
}
function bootstrap(){
  const [core,module,fn,run,...extra]=statements(boot);
  need(!extra.length);
  imported(core,boot,'@nestjs/core',['NestFactory']);
  imported(module,boot,api,[exported]);
  need(ts.isFunctionDeclaration(fn)&&fn.name&&fn.modifiers?.length===1&&fn.modifiers[0].kind===K.AsyncKeyword&&
       !fn.parameters.length&&!fn.asteriskToken&&ts.isExpressionStatement(run));
  const expr=run.expression;
  const start=ts.isBinaryExpression(expr)&&expr.operatorToken.kind===K.EqualsToken&&member(expr.left,'module','exports') ?
    expr.right : expr;
  need(call(start)&&is(start.expression,id(fn.name))&&!start.arguments.length);
  const [init,...body]=fn.body.statements;
  const {name,initializer}=single(init);
  const app=id(name), create=initializer.expression;
  need(app&&ts.isAwaitExpression(initializer)&&call(create)&&member(create.expression,'NestFactory','create')&&
       is(create.arguments[0],exported)&&(create.arguments.length===1||create.arguments.length===2&&
       fields(create.arguments[1],['logger','abortOnError'],v=>v.kind===K.FalseKeyword)));
  for(const statement of body){
    if(ts.isReturnStatement(statement)){need(is(statement.expression,app));continue;}
    need(ts.isExpressionStatement(statement));
    const exp=statement.expression, op=ts.isAwaitExpression(exp)?exp.expression:exp;
    need(call(op)&&op.arguments.every(literal)&&
         (member(op.expression,app,'listen')||member(op.expression,app,'setGlobalPrefix')));
  }
}
function application(){
  const nodes=[...statements(api)];
  if(ts.isExpressionStatement(nodes[0])){
    const r=nodes.shift().expression;
    need(call(r)&&is(r.expression,'require')&&r.arguments.length===1&&
         ts.isStringLiteral(r.arguments[0])&&r.arguments[0].text==='reflect-metadata');
  }
  const decorators=imported(nodes.shift(),api,'@nestjs/common',
    ['Controller','Module','Body','Get','Post','Put','Delete','Patch']);
  const methods=imported(nodes.shift(),api,handler);
  const classes=new Set();
  const prototype=n=>ts.isPropertyAccessExpression(n)&&classes.has(id(n.expression))&&is(n.name,'prototype');
  const descriptor=n=>call(n)&&member(n.expression,'Object','getOwnPropertyDescriptor')&&
    n.arguments.length===2&&prototype(n.arguments[0])&&ts.isStringLiteral(n.arguments[1]);
  const called=new Set();
  for(const node of nodes){
    if(ts.isClassDeclaration(node)){
      need(node.name&&!node.heritageClauses&&!node.modifiers?.length);
      classes.add(id(node.name));
      for(const m of node.members){
        need(ts.isMethodDeclaration(m)&&id(m.name)&&!m.modifiers?.length&&!m.asteriskToken&&
             m.parameters.length===1&&m.body.statements.length===1&&ts.isReturnStatement(m.body.statements[0]));
        const p=m.parameters[0], value=m.body.statements[0].expression;
        need(id(p.name)&&!p.initializer&&!p.dotDotDotToken&&call(value)&&
             methods.includes(id(value.expression))&&id(p.name)!==id(value.expression));
        need(value.arguments.every(a=>ts.isPropertyAccessExpression(a)&&is(a.expression,id(p.name))&&
             id(a.name)&&!['__proto__','constructor','prototype'].includes(a.name.text)));
        called.add(id(value.expression));
      }
      continue;
    }
    need(ts.isExpressionStatement(node));
    const x=node.expression;
    if(ts.isBinaryExpression(x)){
      need(x.operatorToken.kind===K.EqualsToken&&member(x.left,'exports',exported)&&
           is(x.right,exported)&&classes.has(exported));
      continue;
    }
    need(call(x)&&call(x.expression)&&decorators.includes(id(x.expression.expression)));
    need(x.expression.arguments.every(a=>literal(a)||fields(a,['controllers'],v=>
      ts.isArrayLiteralExpression(v)&&v.elements.every(e=>classes.has(id(e))))));
    need(x.arguments.every(a=>literal(a)||classes.has(id(a))||prototype(a)||descriptor(a)));
  }
  need(called.size===methods.length);
  return [...called].sort();
}
bootstrap();
console.log(JSON.stringify(application()));
