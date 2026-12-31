import assert from 'node:assert/strict';
import { createInterface } from 'node:readline';
import { once } from 'node:events';
import { spawn } from 'node:child_process';
import { existsSync, linkSync, mkdirSync, mkdtempSync, readFileSync, rmSync, symlinkSync, writeFileSync } from 'node:fs';
import { createServer } from 'node:http';
import os from 'node:os';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath, pathToFileURL } from 'node:url';
import {
  Agent, StudioPipe, checkServer, childEnvironment, CommandRouter, CommandVerifier, findHarnessWindows, isFullAccess, launcherFile, Outbox, parseArguments,
  questionForm, serve, Session, sign, Site, verifyLaunch, versionAtLeast,
} from '../../public/downloads/dreamina-agent-bridge.mjs';
import { applySessionUpdate, completedEdits, createBrowserKey, launchUrl, readAgentFile, signCommand, verifySiteEvent } from '../../src/utils/localAgent.js';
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

function filesFixture(t) {
  const { home, agent } = setup(t);
  const cwd = path.join(home, 'workspace');
  mkdirSync(cwd);
  const session = agent.newSession('saved-session', cwd, '');
  const router = new CommandRouter({ agents: new Map([['fake', agent]]), folders: [home] });
  const key = createBrowserKey();
  const read = (itemId, params) => router.run({ method: 'file', signingKey: key,
    params: { agent: 'fake', sessionId: session.sessionId, itemId, ...params } });
  return { cwd, home, key, session, read };
}

test('assistant file references work across split notifications, snapshots, Chinese paths and signed chunks', async (t) => {
  const { session, cwd, key, read } = filesFixture(t);
  const file = path.join(cwd, '分镜 (01).mp4');
  const original = Buffer.alloc(2_500_045, 0x71);
  writeFileSync(file, original);
  const url = file.replaceAll('\\', '/').replaceAll(' ', '%20');
  session.appendText('assistant', '下载 [样片](');
  assert.equal(session.snapshot().items[0].files, undefined);
  session.appendText('assistant', url + ')\n\n![封面](./封面.jpg)');
  const item = session.snapshot().items[0];
  const [video, image] = item.files;
  assert.equal(video.name, '分镜 (01).mp4');
  assert.equal(video.mime, 'video/mp4');
  assert.equal(image.inline, true);
  session.appendText('assistant', '\n[字幕](<字幕 1.srt>)');
  assert.equal(session.snapshot().items[0].files[0].id, video.id);
  const progress = [];
  const blob = await readAgentFile(key, video, (params) => read(item.id, params), new AbortController().signal,
    (bytes) => progress.push(bytes));
  assert.ok(progress.length > 1);
  assert.equal(progress.at(-1), original.length);
  assert.deepEqual(Buffer.from(await blob.arrayBuffer()), original);
  const part = await read(item.id, { fileId: video.id, offset: 0 });
  assert.equal(await verifySiteEvent(key, part), null);
  await assert.rejects(readAgentFile(createBrowserKey(), video, async () => part, new AbortController().signal), /校验失败/);
  const first = JSON.parse(part.payload);
  writeFileSync(file, 'updated');
  await assert.rejects(read(item.id, { fileId: video.id, offset: 1, version: first.version }), /已更新/);
  await assert.rejects(read(item.id, { fileId: image.id, offset: 0 }), /找不到/);
  const cancelled = new AbortController();
  await assert.rejects(readAgentFile(key, video, async () => { cancelled.abort(); return part; }, cancelled.signal), { name: 'AbortError' });
});

test('only assistant links to regular in-scope outputs are readable; arbitrary paths and file aliases are refused', async (t) => {
  const { session, cwd, home, read } = filesFixture(t);
  const file = path.join(cwd, 'example.txt');
  writeFileSync(file, 'example');
  const outside = path.join(home, 'other');
  mkdirSync(outside);
  writeFileSync(path.join(outside, 'report.txt'), 'out-of-scope');
  symlinkSync(outside, path.join(cwd, 'redirect'), process.platform === 'win32' ? 'junction' : 'dir');
  linkSync(path.join(outside, 'report.txt'), path.join(cwd, 'alias.txt'));
  const user = session.add({ type: 'user', text: '[user](./example.txt)' });
  session.replaying = true;
  session.appendText('assistant', ['[outside](../other/report.txt)', '[hidden](.private/data.txt)', '[remote](https://site.example/data.jpg)',
    '[unsupported](tool.exe)', '`[sample](sample.txt)`', '[directory](redirect/report.txt)', '[link](alias.txt)',
    '[ok](' + pathToFileURL(file).href + ')'].join('\n'));
  session.replaying = false;
  const item = session.snapshot().items.at(-1);
  assert.equal(user.files, undefined);
  assert.deepEqual(item.files.map((entry) => entry.name), ['report.txt', 'alias.txt', 'example.txt']);
  for (const entry of item.files.slice(0, 2)) {
    await assert.rejects(read(item.id, { fileId: entry.id, offset: 0 }), /链接|普通文件/);
  }
  await assert.rejects(read(user.id, { fileId: item.files[2].id, offset: 0 }), /已失效/);
  await assert.rejects(read(item.id, { fileId: 'fake', path: file, offset: 0 }), /已失效/);
  const chunk = JSON.parse((await read(item.id, { fileId: item.files[2].id, path: outside, offset: 0 })).payload);
  assert.equal(Buffer.from(chunk.data, 'base64').toString(), 'example');
});

test('completed changes survive an empty tool update and group by turn without granting file access', () => {
  const session = new Session({ cwd: process.cwd(), emit() {} });
  session.apply({ sessionUpdate: 'tool_call', toolCallId: 'first', kind: 'edit', title: 'Editing files',
    content: [{ type: 'diff', path: 'story.cjs', oldText: '', newText: 'draft' }] });
  session.apply({ sessionUpdate: 'tool_call_update', toolCallId: 'first', status: 'completed', content: [],
    locations: [{ path: 'story.cjs' }, { path: 'build.cjs' }] });
  session.appendText('assistant', '已写入');
  const { items } = session.snapshot();
  assert.equal(completedEdits(items, true).size, 0);
  const changes = completedEdits(items, false).get(items[1].id);
  assert.deepEqual(changes.map((item) => item.path), ['story.cjs', 'build.cjs']);
  assert.equal(changes[0].diffs[0].newText, 'draft');
  assert.ok(items.every((item) => !item.files));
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

test('active questions roundtrip through the ACP request, independently of local approval mode', async (t) => {
  const { show, page, run } = setup(t, { allowFullAccess: true, defaultFullAccess: true });
  const { sessionId, forms } = await show('create');
  assert.equal(forms, true);
  await run('prompt', { sessionId, text: 'async' });
  const pending = await until(() => page.conversation.items.find((item) => item.type === 'question'), 'async question');
  assert.ok(pending.async && page.conversation.running);
  assert.equal(pending.fields[1].noteFor, 'question_0');
  const reopened = await run('open', { sessionId });
  assert.equal(reopened.items.at(-1).id, pending.id);
  const params = { sessionId, id: pending.id, action: 'accept' };
  await assert.rejects(run('answer', { ...params, answers: { question_0: '伪造选项' } }), /无效/);
  await assert.rejects(run('answer', { ...params, answers: { other: 'extra' } }), /无效/);
  const answers = { question_0: '只准备分镜', question_0_note: '先别生成' };
  await run('answer', { ...params, answers });
  await until(() => !page.conversation.running, 'accepted answer');
  assert.deepEqual(JSON.parse(page.conversation.items.at(-1).text), { action: 'accept', content: answers });
  assert.equal(page.conversation.items.find((i) => i.id === pending.id).state, 'answered');
  await assert.rejects(run('answer', { ...params, answers }), /已结束/);
});

test('blocking questions can be declined, withdrawn or stopped, and late async answers need a fresh turn', async (t) => {
  const { show, page, run, agent } = setup(t);
  const { sessionId } = await show('create');
  const session = agent.sessions.get(sessionId);
  const ask = async (text) => {
    await run('prompt', { sessionId, text });
    return until(() => page.conversation.items.find((i) => i.type === 'question' && i.state === 'pending'), 'waiting');
  };
  const first = await ask('ask');
  assert.equal(first.async, false);
  await assert.rejects(run('answer', { sessionId, id: first.id, action: 'accept', answers: {} }), /请回答/);
  await run('answer', { sessionId, id: first.id, action: 'decline' });
  await until(() => !page.conversation.running, 'declined');
  assert.deepEqual(JSON.parse(page.conversation.items.at(-1).text), { action: 'decline' });
  await run('prompt', { sessionId, text: 'withdraw' });
  await until(() => !page.conversation.running, 'withdrawn');
  assert.equal(page.conversation.items.findLast((i) => i.type === 'question').state, 'cancelled');
  await ask('async');
  await run('cancel', { sessionId });
  await until(() => !page.conversation.running, 'stopped');
  assert.equal(page.conversation.items.findLast((i) => i.type === 'question').state, 'cancelled');
  await run('prompt', { sessionId, text: 'later' });
  await until(() => !page.conversation.running, 'finished before user reply');
  assert.equal(page.conversation.items.at(-1).state, 'followup');
  assert.equal(session.questions.size, 0);
  await run('prompt', { sessionId, text: '我的回答' });
  await until(() => !page.conversation.running, 'reply');
  assert.equal(page.conversation.items.findLast((i) => i.type === 'question').state, 'closed');
});

test('form validation supports multiple choice, rejects secrets, and cancels invalid replies safely', async () => {
  const form = { mode: 'form', message: '选择场景', requestedSchema: { type: 'object', properties: {
    places: { type: 'array', items: { anyOf: [{ const: 'a', title: '海边' }, { const: 'b', title: '老街' }] }, minItems: 1 },
    count: { type: 'integer', minimum: 1 }, approved: { type: 'boolean' },
  } } };
  const session = new Session({ sessionId: 'test', emit() {} });
  session.setRunning(true);
  const result = session.requestQuestion(form, 1);
  const id = session.items.at(-1).id;
  assert.throws(() => session.answerQuestion(id, 'accept', { places: ['b', 'b'] }), /无效/);
  assert.throws(() => session.answerQuestion(id, 'accept', { count: 0 }), /无效/);
  const answers = { places: ['a', 'b'], count: 2, approved: false };
  session.answerQuestion(id, 'accept', answers);
  assert.deepEqual(JSON.parse(JSON.stringify(await result)), { action: 'accept', content: answers });
  assert.equal(questionForm({ ...form, mode: 'url' }), null);
  form.requestedSchema.properties.secret = { type: 'string', _meta: { codex: { isSecret: true } } };
  assert.equal(questionForm(form), null);
});

test('steering preserves the live turn and its site authorization, rejects stale commands and never repeats uncertain delivery', async (t) => {
  const { page, agent, show, run } = setup(t, { flags: ['--steering'] });
  const { sessionId, steering } = await show('create');
  assert.equal(steering, true);
  const session = agent.sessions.get(sessionId);
  const { runId } = await run('prompt', { sessionId, text: 'wait' });
  session.pipe.begin('current-grant', createBrowserKey());
  const grant = session.pipe.active;
  const steer = (text) => run('steer', { sessionId, runId, text });
  assert.deepEqual(await steer('只调整最后一幕'), { outcome: 'injected' });
  await until(() => page.conversation.items.at(-1).text === '补充：只调整最后一幕', 'steered reply');
  assert.equal(session.running, true);
  assert.equal(session.pipe.active, grant);
  assert.deepEqual(await steer('busy'), { outcome: 'promptRequired' });
  await assert.rejects(steer('reject'), /rejected/);
  assert.deepEqual(session.items.filter((item) => item.type === 'user').map((item) => item.text), ['wait', '只调整最后一幕']);
  await run('cancel', { sessionId });
  await until(() => !page.conversation.running, 'cancel after steering');
  assert.equal(session.pipe.active, null);
  await run('prompt', { sessionId, text: 'wait' });
  await assert.rejects(steer('过期'), /切换/);
  await run('cancel', { sessionId });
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

test('standalone Windows Codex does not inherit a desktop-only sandbox provisioner', () => {
  const parent = { CODEX_WINDOWS_REGISTERED_CORE: '1', CODEX_PERMISSION_PROFILE: 'workspace',
    CODEX_HOME: 'D:\\user', PATH: 'D:\\tools' };
  const env = childEnvironment({ CODEX_PATH: 'D:\\tools\\codex.exe' }, 'codex', parent, true);
  assert.deepEqual(env, { CODEX_HOME: parent.CODEX_HOME, PATH: parent.PATH,
    CODEX_PERMISSION_PROFILE: 'workspace', CODEX_PATH: 'D:\\tools\\codex.exe' });
  assert.equal(parent.CODEX_WINDOWS_REGISTERED_CORE, '1');
  assert.deepEqual(childEnvironment({}, 'dsh', parent, true), parent);
  assert.deepEqual(childEnvironment({}, 'codex', parent, false), parent);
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
  assert.deepEqual((await ask('tools/list')).tools.map((tool) => tool.name).sort(),
    ['studio_call', 'studio_result', 'studio_run_status', 'studio_schema', 'studio_search']);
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
  const status = { name: 'studio_run_status', arguments: { run_id: 'run-1', follow_retry: true } };
  assert.equal((await ask('tools/call', status)).isError, true);
  pipe.begin('turn-2', key, 'read');
  const query = ask('tools/call', status);
  const event2 = await until(() => events[2], 'read-only status');
  const read = await verifySiteEvent(key, event2);
  assert.deepEqual(read.args, { operation: 'get_agent_run', params: { run_id: 'run-1', follow_retry: true } });
  assert.equal(read.tool, 'studio_call');
  assert.equal(read.claimRequired, true);
  const claim = { ...read, claim: 'tab-2' };
  pipe.claim(claim, key);
  pipe.answer({ ...claim, result: { status: 'generating' } }, key);
  assert.match((await query).content[0].text, /generating/);
  assert.equal((await ask('tools/call', { ...status, arguments: { run_id: 'id', wait_seconds: 3600 } })).isError, true);
  assert.equal((await ask('tools/call', { ...status, arguments: { run_id: 'id', action_id: 'plan' } })).isError, true);
  const project = ask('tools/call', { ...status, arguments: { action_id: 'act-production' } });
  const plan = await verifySiteEvent(key, await until(() => events[3], 'managed production review status'));
  assert.deepEqual(plan.args, { operation: 'get_action', params: { action_id: 'act-production' } });
  const accepted = { ...plan, claim: 'production-owner' };
  pipe.claim(accepted, key);
  pipe.answer({ ...accepted, result: { delivered: false, filmReview: { status: 'reviewing' } } }, key);
  assert.match((await project).content[0].text, /reviewing/);
});

test('missed tool events are retrievable, claims are exclusive and lost reply receipts are safe', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval', 'setTimeout', 'Date'], now: Date.now() });
  const events = [];
  const pipe = new StudioPipe((event) => events.push(event));
  const key = createBrowserKey();
  pipe.begin('turn', key, 'write');
  const task = pipe.request({ tool: 'studio_call', args: { operation: 'update_me' } });
  const original = await verifySiteEvent(key, events[0]);
  t.mock.timers.tick(4200);
  const second = await verifySiteEvent(key, events[1]);
  assert.equal(second.id, original.id);
  assert.ok(second.at > original.at);
  assert.equal(pipe.sync('turn', createBrowserKey()).active, false);
  assert.equal(pipe.sync('other', key).active, false);
  const pulled = pipe.sync('turn', key).events[0];
  assert.deepEqual(await verifySiteEvent(key, pulled), { ...original, at: Date.now() });
  const claim = { turn: 'turn', id: original.id, claim: 'receiver' };
  assert.throws(() => pipe.answer(claim, key), /已结束/);
  assert.throws(() => pipe.claim(claim, createBrowserKey()), /其他网页/);
  const ack = pipe.claim(claim, key);
  assert.deepEqual(pipe.claim(claim, key), ack);
  assert.throws(() => pipe.claim({ ...claim, claim: 'other' }, key), /其他网页/);
  assert.throws(() => pipe.answer({ ...claim, claim: 'other' }, key), /已结束/);
  assert.deepEqual(pipe.sync('turn', key).events, []);
  t.mock.timers.tick(45000);
  assert.equal(events.length, 2);
  pipe.answer({ ...claim, result: 1 }, key);
  pipe.answer({ ...claim, result: 2 }, key);
  assert.deepEqual(await task, { result: 1, error: undefined });
  assert.equal(pipe.pending.size, 0);
  pipe.end();
  assert.throws(() => pipe.answer(claim, key), /已结束/);
});

test('the bridge stops waiting for an absent page, and cannot execute an expired request', async (t) => {
  t.mock.timers.enable({ apis: ['setInterval', 'setTimeout'] });
  const events = [];
  const pipe = new StudioPipe((event) => events.push(event));
  const key = createBrowserKey();
  pipe.begin('turn', key, 'read');
  const task = pipe.request({ tool: 'studio_search', args: {} });
  const request = await verifySiteEvent(key, events[0]);
  t.mock.timers.tick(30001);
  assert.match((await task).error, /未执行.*恢复网站工具/);
  assert.throws(() => pipe.claim({ ...request, claim: 'late' }, key), /已结束/);
  const count = events.length;
  t.mock.timers.tick(200000);
  assert.equal(events.length, count);
  assert.equal(pipe.pending.size, 0);
  const waiting = pipe.request({ tool: 'studio_run_status', args: { run_id: 'run-1', wait_seconds: 5 } });
  assert.deepEqual(pipe.sync('turn', key).events, []);
  assert.equal(pipe.pending.size, 1);
  pipe.end();
  pipe.begin('new', key, 'read');
  t.mock.timers.tick(6000);
  assert.match((await waiting).error, /已结束/);
  assert.equal(pipe.pending.size, 0);
});

test('explicit recovery binds to the same run, key and mode without replaying writes or claimed reads', async () => {
  const key = createBrowserKey();
  const events = [];
  const pipe = new StudioPipe((event) => events.push(event));
  pipe.begin('before', key, 'read');
  const router = new CommandRouter({ agents: new Map([['fake', { sessions: new Map([['s1', {
    pipe, running: true, runId: 'running',
  }]]) }]]), folders: [] });
  const run = (params, signingKey = key) => router.run({ method: 'siteResume', signingKey,
    params: { agent: 'fake', sessionId: 's1', siteTurn: 'after', siteMode: 'read', runId: 'running', ...params } });
  await assert.rejects(run({ siteMode: 'write' }), /授权/);
  await assert.rejects(run({ runId: 'stale' }), /已结束/);
  await assert.rejects(run({}, createBrowserKey()), /授权/);
  const claimed = pipe.request({ tool: 'studio_search' });
  pipe.claim({ ...await verifySiteEvent(key, events[0]), claim: 'owner' }, key);
  const write = pipe.request({ tool: 'studio_call', args: { operation: 'upload_library_asset' } });
  const query = pipe.request({ tool: 'studio_call', args: { operation: 'get_agent_run' } });
  await run({});
  assert.match((await write).error, /已切换/);
  assert.match((await claimed).error, /已切换/);
  assert.equal(pipe.pending.size, 1);
  assert.equal(pipe.sync('before', key).active, false);
  const restored = await verifySiteEvent(key, events.at(-1));
  assert.equal(restored.turn, 'after');
  assert.equal(restored.args.operation, 'get_agent_run');
  pipe.end();
  assert.match((await query).error, /已结束/);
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

test('a quick launch is bound to one paired computer and browser, expires and cannot be replayed', async () => {
  const key = createBrowserKey();
  const pairing = { bridgeId: 'pc-1', keys: [key], launcher: true };
  const url = await launchUrl(key, pairing.bridgeId);
  assert.ok(!url.includes(key));
  const launchAt = verifyLaunch(url, pairing);
  assert.ok(launchAt);
  assert.ok(!verifyLaunch(url, { ...pairing, launchAt }));
  assert.ok(!verifyLaunch(url, { ...pairing, keys: [createBrowserKey()] }));
  assert.ok(!verifyLaunch(url, { ...pairing, launcher: false }));
  assert.ok(!verifyLaunch(url, { ...pairing, bridgeId: 'pc-2' }));
  assert.ok(!verifyLaunch(url, pairing, Date.now() + 121000));
  assert.ok(!verifyLaunch(url + '?--default-full-access', pairing));
  assert.ok(!verifyLaunch(url.replace('pc-1', 'pc-2'), { ...pairing, bridgeId: 'pc-2' }));
  const [, cmd] = launcherFile('win32', 'C:\\Program Files\\node.exe', 'C:\\Users\\张三\\bridge.mjs');
  assert.match(cmd, /"C:\\Program Files\\node.exe" "C:\\Users\\张三\\bridge.mjs" --background/);
  const [, sh] = launcherFile('darwin', '/opt/node', "/Users/O'Neil/bridge.mjs");
  assert.ok(sh.includes("O'\\''Neil"));
});

test('a background bridge exits on disconnect and a signed relaunch restores the same settings', async (t) => {
  const home = mkdtempSync(path.join(os.tmpdir(), 'bridge-launch-'));
  const key = createBrowserKey();
  const config = path.join(home, 'config.json');
  const lockFile = path.join(home, 'bridge.pid');
  const script = fileURLToPath(new URL('../../public/downloads/dreamina-agent-bridge.mjs', import.meta.url));
  const instances = new Set();
  const replies = [];
  let disconnect = false;
  const queue = [];
  const server = createServer(async (req, res) => {
    let body = '';
    for await (const chunk of req) body += chunk;
    const data = JSON.parse(body);
    const reply = (code, value) => {
      res.writeHead(code, { 'Content-Type': 'application/json' });
      res.end(JSON.stringify(value));
    };
    assert.equal(req.headers.authorization, 'Bearer device');
    if (req.url.endsWith('/send')) {
      replies.push(...(data.replies || []));
      return reply(200, {});
    }
    assert.ok(req.url.endsWith('/poll'));
    assert.equal(data.quickStart, true);
    instances.add(data.instance);
    if (disconnect) return reply(409, { detail: '已断开' });
    setTimeout(() => reply(200, { commands: queue.splice(0) }), 20);
  });
  await new Promise((resolve) => server.listen(0, '127.0.0.1', resolve));
  const saved = () => JSON.parse(readFileSync(config, 'utf8'));
  const stopped = () => !readFileSync(lockFile, 'utf8');
  t.after(async () => {
    disconnect = true;
    if (existsSync(lockFile)) {
      await until(stopped, 'background bridge shutdown');
    }
    server.close();
    rmSync(home, { recursive: true, force: true });
  });
  writeFileSync(config, JSON.stringify({
    server: 'http://127.0.0.1:' + server.address().port, bridgeId: 'pc', token: 'device', keys: [key],
    launcher: true, enabledAgents: ['fake'], agents: { fake: { command: process.execPath, args: [FAKE_AGENT, '--harness'] } },
  }));
  async function start(...args) {
    const child = spawn(process.execPath, [script, ...args], {
      cwd: home, timeout: 8000, windowsHide: true, env: { ...process.env, DREAMINA_AGENT_HOME: home, HOME: home, USERPROFILE: home },
    });
    child.stdout.resume();
    child.stderr.resume();
    return (await once(child, 'close'))[0];
  }
  async function request(method, params = {}) {
    const id = String(replies.length);
    queue.push({ id, ...await signCommand(key, method, { agent: 'fake', ...params }) });
    const result = await until(() => replies.find((r) => r.id === id), method);
    assert.ok(!result.error, result.error);
    return result.result;
  }
  assert.equal(await start('--background'), 0);
  const { sessionId } = await request('create');
  await request('configure', { sessionId, id: 'model', value: 'account-pro' });
  disconnect = true;
  await until(stopped, 'first disconnect');
  assert.equal(saved().defaults.fake.model, 'account-pro');
  assert.deepEqual(saved().keys, [key]);
  disconnect = false;
  assert.equal(await start('--launch', await launchUrl(createBrowserKey(), 'pc')), 1);
  const url = await launchUrl(key, 'pc');
  assert.equal(await start('--launch', url), 0);
  assert.equal((await request('create')).config[0].value, 'account-pro');
  assert.equal(instances.size, 2);
  disconnect = true;
  await until(stopped, 'second disconnect');
  assert.equal(await start('--launch', url), 1);
});

test('Windows discovers Harness desktop even without PATH or an npm shim', () => {
  const env = { LOCALAPPDATA: 'C:\\Users\\用户\\AppData\\Local', ProgramFiles: 'C:\\Program Files' };
  const installed = env.LOCALAPPDATA + '\\Programs\\DeepSeek Harness\\resources\\runtime\\cli\\bin\\dsh.cmd';
  assert.equal(findHarnessWindows([], env, (file) => file === installed), installed);
  assert.equal(findHarnessWindows(['C:\\tools\\dsh.exe'], env, () => true), 'C:\\tools\\dsh.exe');
  assert.equal(findHarnessWindows(['dsh.cmd'], {}, () => true), undefined);
});

test('Harness prefers account Flash, remembers manual model and effort only for new conversations', async (t) => {
  const previous = process.env.DEEPSEEK_API_KEY;
  t.after(() => {
    if (previous === undefined) delete process.env.DEEPSEEK_API_KEY;
    else process.env.DEEPSEEK_API_KEY = previous;
  });
  delete process.env.DEEPSEEK_API_KEY;
  const { agent, show, run } = setup(t, { flags: ['--harness', '--no-load'] });
  agent.preset.id = 'dsh';
  let saved;
  agent.remember = (prefs) => { saved = prefs; };
  const first = await show('create');
  assert.equal(first.config[0].value, 'account-flash');
  assert.equal(first.config[0].options[0].provider, 'deepseek-official');
  assert.equal(saved, undefined);
  await run('configure', { sessionId: first.sessionId, id: 'model', value: 'account-pro' });
  await run('configure', { sessionId: first.sessionId, id: 'reasoning_effort', value: 'low' });
  assert.deepEqual(saved, { model: 'account-pro', thought_level: 'low' });
  assert.deepEqual((await show('create')).config.map(({ value }) => value), ['account-pro', 'low']);
  assert.equal((await show('open', { sessionId: 'old-1' })).config[0].value, 'api-flash');
  await run('configure', { sessionId: first.sessionId, id: 'model', value: 'api-flash' });
  assert.equal((await show('create')).config[0].value, 'api-flash');
  agent.preferences = {};
  process.env.DEEPSEEK_API_KEY = 'synthetic';
  assert.equal((await show('create')).config[0].value, 'api-flash');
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
