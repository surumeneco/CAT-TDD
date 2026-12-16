// Run the selected application entrypoint in its own disposable process.
// Preserve module registration and bootstrap configuration. Only the listening
// socket is redirected. No test-only controller, prefix or route is installed.
'use strict';
const {createRequire, runMain} = require('node:module');
const {readFileSync} = require('node:fs');
const {isDeepStrictEqual: equal} = require('node:util');
const http = require('node:http');
const path = require('node:path');
const spec = JSON.parse(readFileSync(0, 'utf8'));
const req = createRequire(spec.package);
req('reflect-metadata');
const {NestFactory} = req('@nestjs/core');
const {RequestMethod} = req('@nestjs/common');
const {PATH_METADATA, METHOD_METADATA} = req('@nestjs/common/constants');

function check(ok) {
  if (!ok) throw Error('unresolved HTTP boundary');
}

function routes(app) {
  const adapter = app.getHttpAdapter();
  check(adapter.getType() === 'express');
  // Limit completeness to the installed flat Express router and the default
  // Nest middleware. A mounted router or arbitrary middleware can serve paths.
  const stack = adapter.getInstance()._router.stack;
  check(equal(stack.slice(0,4).map(l => l.name), ['query','expressInit','jsonParser','urlencodedParser']));
  check(equal(stack.slice(-2).map(l => [l.name,l.handle.length]), [['<anonymous>',3],['<anonymous>',4]]));
  const keys = new Set();
  const actual = [];
  for (const layer of stack.slice(4,-2)) {
    const route = layer.route;
    check(route && typeof route.path === 'string' && /^\/(?:[a-z0-9_-]+(?:\/[a-z0-9_-]+)*)?$/.test(route.path));
    const methods = Object.keys(route.methods);
    check(methods.length === 1 && route.stack.length === 1 && route.methods[methods[0]] === true);
    const method = methods[0].toUpperCase();
    check(Object.hasOwn(RequestMethod, method) && method !== 'ALL');
    const key = method + ' ' + route.path;
    check(!keys.has(key));
    keys.add(key);
    actual.push([method,route.path]);
  }
  return actual.sort();
}

function exchange(port, target, input, events) {
  return new Promise((resolve,reject) => {
    const payload = JSON.stringify(input);
    let clientPort;
    const request = http.request({host:'127.0.0.1',port,path:target.path,method:target.method,
      agent:false,headers:{'Content-Type':'application/json','Content-Length':Buffer.byteLength(payload)}}, res => {
      const parts = [];
      res.on('data', part => parts.push(part));
      res.on('error', reject);
      res.on('end', () => {
        try {
          check(res.complete && events.length === 1);
          const event = events.pop();
          check(event.port === clientPort && event.path === target.path && event.method === target.method &&
                equal(event.body,input) && event.decorator === target.method);
          check(res.statusCode >= 200 && res.statusCode < 300 && /^application\/json\b/.test(res.headers['content-type']));
          resolve(Buffer.concat(parts).toString('utf8'));
        } catch (e) { reject(e); }
      });
    });
    request.on('socket', socket => socket.once('connect', () => { clientPort = socket.localPort; }));
    request.setTimeout(4000, () => request.destroy(Error('timeout')));
    request.on('error', reject);
    request.end(payload);
  });
}

let created = 0;
let root;
const events = [];
const create = NestFactory.create.bind(NestFactory);
NestFactory.create = async (type, ...args) => {
  check(++created === 1);
  root = type;
  const app = await create(type,...args);
  app.useGlobalInterceptors({intercept(context,next) {
    const request = context.switchToHttp().getRequest();
    const handler = context.getHandler();
    check(Reflect.hasMetadata(PATH_METADATA,handler) &&
          Reflect.hasMetadata(PATH_METADATA,context.getClass()) &&
          request.socket.remoteAddress === '127.0.0.1');
    events.push({port:request.socket.remotePort,method:request.method,path:request.originalUrl,
      decorator:RequestMethod[Reflect.getMetadata(METHOD_METADATA,handler)],body:structuredClone(request.body)});
    return next.handle();
  }});
  const server = app.getHttpServer();
  const listen = server.listen;
  server.listen = function(...listenArgs) {
    const callback = listenArgs.at(-1);
    check(this === server && typeof callback === 'function');
    server.once('listening', () => setImmediate(() => verify(app,server).catch(() => process.exit(1))));
    return listen.call(this,0,'127.0.0.1',callback);
  };
  return app;
};

async function verify(app,server) {
  const address = server.address();
  check(created === 1 && address.address === '127.0.0.1' && address.port > 0);
  check(typeof root === 'function' && require.cache[spec.module]?.exports[spec.export] === root);
  const actual = routes(app);
  const responses = [];
  for (const target of spec.targets) {
    if (actual.some(([m,p]) => m === target.method && p === target.path)) {
      for (const input of target.inputs) responses.push(await exchange(address.port,target,input,events));
    }
  }
  check(created === 1 && equal(routes(app),actual) && !events.length);
  const packages = {};
  for (const name of ['@nestjs/core','@nestjs/common','@nestjs/platform-express','express']) {
    const file = req.resolve(name+'/package.json');
    const meta = req(file);
    packages[name] = {path:file,name:meta.name,version:meta.version};
  }
  const loaded = Object.keys(require.cache).filter(p => p !== __filename && !p.split(path.sep).includes('node_modules'));
  await app.close();
  process.stdout.write('\nCAT_HTTP '+JSON.stringify({actual,responses,packages,loaded})+'\n');
}

process.argv = [process.execPath,spec.bootstrap];
runMain();
