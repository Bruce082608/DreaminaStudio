import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  Agent, StudioPipe, checkServer, CommandRouter, CommandVerifier, isFullAccess, Outbox, parseArguments, serve, sign, Site, versionAtLeast,
} from '../../public/downloads/dreamina-agent-bridge.mjs';
import { applySessionUpdate, createBrowserKey, signCommand, verifySiteEvent } from '../../src/utils/localAgent.js';
import { splitStudioMemory, withStudioMemory } from '../../src/utils/localAgentMemory.js';

const FAKE_AGENT = fileURLToPath(new URL('./fake_agent.mjs', import.meta.url));

/** An agent, a router, and the conversation the web page would hold. */
function setup(context, { flags = [], allowFullAccess = false, defaultFullAccess = false } = {}) {
  const home = mkdtempSync(path.join(os.tmpdir(), 'bridge-test-'));
  const page = { conversation: null, updates: 0 };
  const agent = new Agent({ id: 'fake', name: 'Fake', login: '请先登录。', resume: (id) => `fake --resume ${id}` }, {
    folders: [home], home, allowFullAccess, defaultFullAccess,
    launch: () => spawn(process.execPath, [FAKE_AGENT, ...flags], { stdio: ['pipe', 'pipe', 'ignore'] }),
    emit: (update) => {
      page.updates += 1;
      // The page receives JSON, never shared objects.
      page.conversation = applySessionUpdate(page.conversation, JSON.parse(JSON.stringify(update)));
    },
  });
  const router = new CommandRouter({ agents: new Map([['fake', agent]]), folders: [home] });
  const run = (method, params = {}) => router.run({ method, params: { agent: 'fake', ...params } });
  const show = async (method, params) => {
    page.conversation = JSON.parse(JSON.stringify(await run(method, params)));
    return page.conversation;
  };
  context.after(() => { agent.connection?.child.kill(); rmSync(home, { recursive: true, force: true }); });
  return { agent, home, page, run, show };
}

async function until(check, message) {
  for (let attempt = 0; attempt < 200; attempt += 1) {
    const value = check();
    if (value) return value;
    await new Promise((resolve) => { setTimeout(resolve, 20); });
  }
  throw new Error(`timed out: ${message}`);
}

test('opens a desktop conversation with its history and continues it', async (context) => {
  const { home, page, run, show } = setup(context);
  const { sessions, folders } = await run('sessions');
  assert.deepEqual(sessions.map(({ sessionId, title }) => [sessionId, title]), [['old-1', '桌面上的旧对话']]);
  assert.ok(folders.includes(home));

  const opened = await show('open', { sessionId: 'old-1' });
  assert.equal(opened.title, '桌面上的旧对话');
  assert.deepEqual(opened.items.map(({ type, text }) => [type, text]), [['user', '之前的问题'], ['assistant', '之前的回答']]);
  assert.equal(opened.resumeCommand, 'fake --resume old-1');

  await run('prompt', { sessionId: 'old-1', text: '你好' });
  await until(() => page.conversation.running === false && page.conversation.items.length === 4, 'reply');
  // The echoed prompt is not shown twice, and streamed pieces are joined.
  assert.deepEqual(page.conversation.items.slice(2).map(({ type, text }) => [type, text]), [['user', '你好'], ['assistant', '收到：你好']]);
  assert.ok(!page.conversation.stale);

  // A browser that reconnects gets exactly what the live updates built.
  const again = await run('open', { sessionId: 'old-1' });
  assert.equal(again.title, opened.title);
  assert.deepEqual(again.items, page.conversation.items);
  assert.equal(again.seq, page.conversation.seq);
});

test('an existing ACP bridge delivers the snapshot and keeps the question as the title', async (context) => {
  const { page, run, show } = setup(context);
  const { sessionId } = await show('create', {});
  context.mock.method(globalThis, 'fetch', async (url) => Response.json(
    url.endsWith('/settings') ? { directorDefaults: { style: '水彩' } } : { balance: 42 },
  ));
  const text = await withStudioMemory('画什么？', 'test', { draft: { taskType: 'text2image' } }, new AbortController().signal);
  await run('prompt', { sessionId, text });
  await until(() => page.conversation.running === false && page.conversation.items.length === 2, 'reply');
  const snapshot = await run('open', { sessionId });
  assert.equal(snapshot.title, '画什么？');
  assert.equal(snapshot.items[1].text, '收到：' + text);
  assert.equal(splitStudioMemory(snapshot.items[0].text).data.积分余额, 42);
});

test('asks for approval on the page and reports the outcome', async (context) => {
  const { page, run, show } = setup(context);
  const { sessionId } = await show('create', {});
  await run('prompt', { sessionId, text: 'run rm build' });
  const permission = await until(() => page.conversation.items.find(({ type }) => type === 'permission'), 'permission');
  assert.equal(permission.command, 'rm build');
  // Options that would switch every later confirmation off are not offered.
  assert.deepEqual(permission.options.map(({ id }) => id), ['yes', 'no']);
  await assert.rejects(run('permission', { sessionId, id: permission.id, optionId: 'bypassPermissions' }), /无效/);
  await assert.rejects(run('prompt', { sessionId, text: '再来' }), /还在处理/);
  await run('permission', { sessionId, id: permission.id, optionId: 'yes' });
  await until(() => page.conversation.running === false && page.conversation.items.at(-1).text === '命令已执行', 'result');
  assert.equal(page.conversation.items.find(({ type }) => type === 'tool').status, 'completed');
  assert.equal(page.conversation.items.find(({ type }) => type === 'permission').answer, '允许一次');
  await assert.rejects(run('permission', { sessionId, id: permission.id, optionId: 'yes' }), /已经处理/);
});

test('stopping, a missing login and a crash all end the turn with a clear message', async (context) => {
  const { page, run, show } = setup(context);
  const { sessionId } = await show('create', {});
  const ended = (text) => until(() => !page.conversation.running && page.conversation.items.at(-1).text?.includes(text), text);
  await run('prompt', { sessionId, text: 'wait' });
  await run('cancel', { sessionId });
  await ended('已停止');
  await run('prompt', { sessionId, text: 'login' });
  await ended('Fake 还没有登录');
  await run('prompt', { sessionId, text: 'crash' });
  await ended('进程已退出');
  // The next request starts the agent again.
  assert.equal((await run('sessions')).sessions.length, 1);
});

test('keeps web conversations out of modes that skip every confirmation', async (context) => {
  const { show, run } = setup(context, { flags: ['--full-access'] });
  const { sessionId, config } = await show('create', {});
  assert.deepEqual(config[0].options.map(({ value }) => value), ['default']);
  assert.equal(config[0].value, 'default');
  await assert.rejects(run('configure', { sessionId, id: 'mode', value: 'bypassPermissions' }), /不支持/);

  const trusted = setup(context, { flags: ['--full-access'], allowFullAccess: true });
  assert.equal((await trusted.show('create', {})).config[0].value, 'bypassPermissions');
});

test('full access requires local opt-in and uses the native mode for permission prompts', async (context) => {
  const { run, show, page } = setup(context, { allowFullAccess: true, defaultFullAccess: true });
  const { sessionId, config } = await show('create', {});
  assert.equal(config[0].value, 'bypassPermissions');
  await run('prompt', { sessionId, text: 'run echo ok' });
  await until(() => page.conversation.items.at(-1)?.text === '命令已执行', 'auto-approval');
  assert.equal(page.conversation.items.some((i) => i.type === 'permission'), false);
  await run('configure', { sessionId, id: 'mode', value: 'default' });
  await run('prompt', { sessionId, text: 'run echo again' });
  await until(() => page.conversation.items.some((i) => i.type === 'permission'), 'manual permission');
  await run('cancel', { sessionId });
});

test('real MCP child, signed tool events and browser replies are scoped to the current turn', async (t) => {
  const events = [];
  const pipe = new StudioPipe((e) => events.push(e));
  const [server] = await pipe.listen();
  const child = spawn(server.command, server.args, { windowsHide: true,
    env: { ...process.env, ...Object.fromEntries(server.env.map(({ name, value }) => [name, value])) } });
  t.after(() => { child.kill(); pipe.close(); });
  const reader = createInterface({ input: child.stdout });
  const ask = async (method, params) => {
    const answer = once(reader, 'line');
    child.stdin.write(JSON.stringify({ jsonrpc: '2.0', id: 1, method, params }) + '\n');
    return JSON.parse((await answer)[0]).result;
  };
  assert.equal((await ask('initialize', {})).serverInfo.name, 'dreamina_studio');
  assert.equal((await ask('tools/list')).tools.length, 4);
  const input = { name: 'studio_call', arguments: { operation: 'get_users' } };
  assert.equal((await ask('tools/call', input)).isError, true);
  const key = createBrowserKey();
  pipe.begin('turn-1', key);
  const reply = ask('tools/call', input);
  const event = await until(() => events[0], 'MCP event');
  assert.equal(await verifySiteEvent(createBrowserKey(), event), null);
  assert.equal(await verifySiteEvent(key, { ...event, payload: event.payload + ' ' }), null);
  const request = await verifySiteEvent(key, event);
  assert.equal(request.args.operation, 'get_users');
  assert.throws(() => pipe.answer(request, createBrowserKey()), /已结束/);
  pipe.answer({ ...request, result: [{ name: 'Alice' }] }, key);
  assert.match((await reply).content[0].text, /Alice/);
  assert.throws(() => pipe.answer(request, key), /已结束/);
  pipe.end();
  assert.equal((await verifySiteEvent(key, events[1])).tool, 'end');
  assert.equal((await ask('tools/call', input)).isError, true);
});

test('refuses folders, sessions and operations the computer did not offer', async (context) => {
  const { run } = setup(context);
  await assert.rejects(run('create', { cwd: '/etc' }), /允许的文件夹/);
  await assert.rejects(run('open', { sessionId: 'nope' }), /找不到/);
  await assert.rejects(run('constructor'), /不支持的操作/);
  await assert.rejects(run('sessions', { agent: 'other' }), /没有启用/);
});

test('agents without replay show the messages sent from the page after a restart', async (context) => {
  const { agent, page, run, show } = setup(context, { flags: ['--no-load'] });
  await run('sessions');
  await show('open', { sessionId: 'old-1' });
  await run('prompt', { sessionId: 'old-1', text: '记住我' });
  await until(() => page.conversation.running === false && page.conversation.items.some(({ text }) => text === '收到：记住我'), 'reply');
  agent.connection.child.kill();
  await until(() => !agent.connection, 'exit');
  const { items } = await show('open', { sessionId: 'old-1' });
  assert.deepEqual(items.map(({ type }) => type), ['user', 'assistant', 'notice']);
});

test('only accepts fresh commands signed by an authorised browser', async () => {
  const key = createBrowserKey();
  let now = Date.now();
  const verifier = new CommandVerifier(() => [createBrowserKey(), key], () => now);
  const { payload, signature } = await signCommand(key, 'sessions', { agent: '中文' });
  assert.equal(sign(key, payload), signature);
  assert.equal(verifier.verify(payload.replace('sessions', 'create'), signature), null);
  assert.equal(verifier.verify(payload, sign(createBrowserKey(), payload)), null);
  assert.equal(verifier.verify(payload, ''), null);
  assert.deepEqual(verifier.verify(payload, signature).params, { agent: '中文' });
  assert.throws(() => verifier.verify(payload, signature), /重复/);
  const old = await signCommand(key, 'sessions', {});
  now += 11 * 60_000;
  assert.throws(() => verifier.verify(old.payload, old.signature), /过期/);
});

test('the site link answers commands, survives an outage and stops when removed', async (context) => {
  const { agent } = setup(context);
  const key = createBrowserKey();
  const commands = [await signCommand(key, 'sessions', { agent: 'fake' }), await signCommand(createBrowserKey(), 'sessions', { agent: 'fake' })]
    .map((command, index) => ({ id: String(index), ...command }));
  const received = [];
  const instances = [];
  let polls = 0;
  let failedSends = 0;
  const server = createServer((request, response) => {
    let body = '';
    request.on('data', (chunk) => { body += chunk; });
    request.on('end', () => {
      const reply = (status, data) => { response.writeHead(status, { 'Content-Type': 'application/json' }); response.end(JSON.stringify(data)); };
      assert.equal(request.headers.authorization, 'Bearer secret');
      if (request.url.endsWith('/send')) {
        const { replies = [], instance } = JSON.parse(body);
        if (replies.length) instances.push(instance);
        if (replies.length && !failedSends) { failedSends += 1; reply(502, {}); return; }
        received.push(...replies);
        reply(200, { ok: true });
        return;
      }
      polls += 1;
      const poll = JSON.parse(body);
      instances.push(poll.instanceOnSend ? poll.instance : null);
      if (polls === 1) reply(200, { commands });
      else if (received.length < 2) setTimeout(() => reply(200, { commands: [] }), 30);
      else reply(401, { detail: '连接已被移除' });
    });
  });
  await new Promise((resolve) => { server.listen(0, '127.0.0.1', resolve); });
  context.after(() => server.close());
  const site = new Site(`http://127.0.0.1:${server.address().port}/`, 'secret');
  await assert.rejects(serve({
    site, instance: 'instance-test', outbox: new Outbox(site), verifier: new CommandVerifier(() => [key]),
    router: new CommandRouter({ agents: new Map([['fake', agent]]), folders: [] }),
  }), /已被移除/);
  assert.equal(received.find(({ id }) => id === '0').result.sessions.length, 1);
  assert.deepEqual([...new Set(instances)], ['instance-test']);
  assert.match(received.find(({ id }) => id === '1').error, /没有获得本机授权/);
});

async function runPairCommand(home, site, key) {
  const bridge = fileURLToPath(new URL('../../public/downloads/dreamina-agent-bridge.mjs', import.meta.url));
  const child = spawn(process.execPath, [
    bridge, '--agent', 'test-only', '--code', 'ABCDEFGHIJKL.' + key, '--server', site,
  ], { cwd: home, windowsHide: true, timeout: 8000,
    env: { ...process.env, DREAMINA_AGENT_HOME: home, HOME: home, USERPROFILE: home } });
  child.stdout.resume();
  child.stderr.resume();
  const [status] = await once(child, 'close');
  return status;
}

async function pairWithRunningBridge(t, { newSite = false, revoked = false, sameDevice = false } = {}) {
  const home = mkdtempSync(path.join(os.tmpdir(), 'bridge-pair-'));
  const requests = [];
  // Simulate a previous relay that does not understand activeBridgeId.
  const server = createServer(async (req, res) => {
    let body = '';
    for await (const chunk of req) body += chunk;
    requests.push(JSON.parse(body));
    const denied = revoked && req.headers.authorization;
    res.writeHead(denied ? 401 : 200, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(denied ? {} : sameDevice
      ? { account: 'alice@example.test', bridgeId: 'pc-a' }
      : { account: 'bob@example.test', bridgeId: 'pc-b', token: 'device-b' }));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => { server.close(); rmSync(home, { recursive: true, force: true }); });
  const site = 'http://127.0.0.1:' + server.address().port;
  const config = path.join(home, 'config.json');
  const original = { server: site, bridgeId: 'pc-a', token: 'device-a', keys: [createBrowserKey()], fullAccessBridge: 'pc-a' };
  writeFileSync(config, JSON.stringify(original));
  writeFileSync(path.join(home, 'bridge.pid'), String(process.pid));
  const key = createBrowserKey();
  const status = await runPairCommand(home, newSite ? site + '/other' : site, key);
  const saved = JSON.parse(readFileSync(config, 'utf8'));
  assert.equal(requests.length, newSite ? 0 : 1);
  if (sameDevice) {
    assert.equal(status, 0);
    assert.deepEqual(saved, { ...original, keys: [...original.keys, key] });
    assert.equal(requests[0].activeBridgeId, original.bridgeId);
  } else {
    assert.equal(status, 1);
    assert.deepEqual(saved, original);
  }
}

test('a second browser can join the running computer', (t) => pairWithRunningBridge(t, { sameDevice: true }));
test('an older relay cannot switch the running computer to another account', (t) => pairWithRunningBridge(t));
test('changing sites requires stopping the active bridge', (t) => pairWithRunningBridge(t, { newSite: true }));
test('a revoked active bridge cannot silently register a new device', (t) => pairWithRunningBridge(t, { revoked: true }));

test('a stopped bridge can pair elsewhere without inheriting access for the same device id', async (t) => {
  const home = mkdtempSync(path.join(os.tmpdir(), 'bridge-restart-'));
  const headers = [];
  const server = createServer((req, res) => {
    req.resume();
    headers.push(req.headers.authorization);
    const pair = req.url.endsWith('/pair');
    // Stop the synthetic bridge on its first connection check.
    res.writeHead(pair ? 200 : 401, { 'Content-Type': 'application/json' });
    res.end(JSON.stringify(pair ? { bridgeId: 'pc-a', token: 'new-device', account: 'bob@example.test' } : {}));
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  t.after(() => { server.close(); rmSync(home, { recursive: true, force: true }); });
  const site = 'http://127.0.0.1:' + server.address().port;
  const config = path.join(home, 'config.json');
  writeFileSync(config, JSON.stringify({
    server: site + '/old', bridgeId: 'pc-a', token: 'previous', keys: [createBrowserKey()], fullAccessBridge: 'pc-a',
    agents: { 'test-only': { command: process.execPath, args: [FAKE_AGENT] } },
  }));
  const key = createBrowserKey();
  await runPairCommand(home, site, key);
  assert.deepEqual(headers, [undefined, 'Bearer new-device']);
  const saved = JSON.parse(readFileSync(config, 'utf8'));
  assert.deepEqual(saved.keys, [key]);
  assert.equal(saved.fullAccessBridge, undefined);
});

test('command line and version helpers', () => {
  assert.deepEqual(parseArguments(['--server=https://a/api', '--code', 'X.Y', '--dir', '/a', '--dir', '/b', '--allow-full-access']), {
    dir: ['/a', '/b'], agent: [], server: 'https://a/api', code: 'X.Y', 'allow-full-access': true,
  });
  assert.throws(() => parseArguments(['--nope']), /不认识/);
  assert.equal(checkServer('https://site.example/api/'), 'https://site.example/api');
  assert.equal(checkServer('http://127.0.0.1:8000'), 'http://127.0.0.1:8000');
  assert.throws(() => checkServer('http://site.example/api'), /https/);
  assert.equal(versionAtLeast([2, 1, 358], [2, 1, 327]), true);
  assert.equal(versionAtLeast([2, 0, 999], [2, 1, 327]), false);
  assert.equal(versionAtLeast(null, [0, 1, 0]), false);
  assert.equal(isFullAccess({ value: 'agent-full-access' }), true);
  assert.equal(isFullAccess({ id: 'always', name: "Yes, and don't ask again for git" }), false);
});
