import assert from 'node:assert/strict';
import test from 'node:test';
import {
  applySessionUpdate, browserKey, connectCommand, conversationRows, createBrowserKey, detectPlatform, diffLines, folderName, saveBrowserKey, terminalCommand, windowsAssistant,
} from './localAgent.js';

const conversation = { agent: 'claude', sessionId: 's', seq: 4, running: false, items: [{ id: 'a', type: 'assistant', text: '你' }] };
const update = (seq, ops, changes = {}) => ({ agent: 'claude', sessionId: 's', seq, ops, ...changes });

test('one expandable process per turn leaves messages, decisions, errors and edits in the main feed', () => {
  const items = [
    { id: 'first', type: 'user' },
    { id: 'read', type: 'tool', status: 'completed' },
    { id: 'thought', type: 'thought' },
    { id: 'plan', type: 'plan' },
    { id: 'progress', type: 'assistant' },
    { id: 'approval', type: 'permission', state: 'pending' },
    { id: 'interject', type: 'user', steered: true },
    { id: 'failed', type: 'tool', status: 'failed' },
    { id: 'err', type: 'error' },
    { id: 'edit', type: 'tool', kind: 'edit', status: 'completed', paths: ['story.js'] },
    { id: 'result', type: 'assistant', files: [{ name: 'demo.mp4' }] },
    { id: 'next', type: 'user' },
    { id: 'last', type: 'tool', status: 'in_progress' },
    { id: 'copy', type: 'assistant' },
    { id: 'form', type: 'question', state: 'pending' },
  ];
  const original = structuredClone(items);
  const rows = conversationRows(items, true, new Set(['copy']));
  assert.deepEqual(rows.map((row) => row.type), [
    'user', 'process', 'assistant', 'permission', 'user', 'error', 'assistant', 'changes', 'user', 'process',
  ]);
  assert.deepEqual(rows[1].steps.map((step) => step.id), ['read', 'thought', 'plan', 'failed', 'edit']);
  assert.equal(rows[1].tools, 3);
  assert.equal(rows[1].failed, 1);
  assert.ok(!rows[1].active);
  assert.equal(rows.at(-1).active, true);
  assert.equal(rows[6].files[0].name, 'demo.mp4');
  assert.equal(rows[7].changes[0].path, 'story.js');
  assert.deepEqual(items, original);
});

test('streaming updates keep the process row stable, including a turn ending in an edit', () => {
  const initial = { ...conversation, items: [{ type: 'thought', id: 't', text: '分析' }] };
  const step = { type: 'tool', id: 'e', kind: 'edit', status: 'in_progress' };
  const during = applySessionUpdate(initial, update(5, [{ op: 'item', item: step }]));
  const after = applySessionUpdate(during, update(6, [
    { op: 'item', item: { ...step, status: 'completed', paths: ['example.md'] } },
    { op: 'state', state: { running: false } },
  ]));
  const active = conversationRows(during.items, during.running);
  const complete = conversationRows(after.items, after.running);
  assert.equal(active.length, 1);
  assert.equal(complete[0].id, active[0].id);
  assert.equal(complete[0].tools, 1);
  assert.equal(complete.at(-1).type, 'changes');
  assert.equal(complete[0].steps.at(-1).status, 'completed');
  assert.deepEqual(conversationRows([conversation.items[0]], false), conversation.items);
});

test('live updates extend, replace and append items in order', () => {
  const next = applySessionUpdate(conversation, update(5, [
    { op: 'text', id: 'a', text: '好' },
    { op: 'item', item: { id: 't', type: 'tool', status: 'pending' } },
    { op: 'item', item: { id: 't', type: 'tool', status: 'completed' } },
    { op: 'state', state: { running: true, title: '新标题' } },
  ]));
  assert.deepEqual(next.items, [{ id: 'a', type: 'assistant', text: '你好' }, { id: 't', type: 'tool', status: 'completed' }]);
  assert.deepEqual([next.seq, next.running, next.title], [5, true, '新标题']);
  assert.equal(conversation.items[0].text, '你');
});

test('repeated and foreign updates are ignored; a gap asks for a reload', () => {
  assert.equal(applySessionUpdate(conversation, update(4, [])), conversation);
  assert.equal(applySessionUpdate(conversation, update(5, [], { sessionId: 'other' })), conversation);
  assert.equal(applySessionUpdate(null, update(1, [])), null);
  const stale = applySessionUpdate(conversation, update(6, [{ op: 'text', id: 'a', text: '!' }]));
  assert.equal(stale.stale, true);
  assert.equal(stale.items, conversation.items);
});

test('keys are kept per account and computer', () => {
  const values = new Map();
  const storage = { getItem: (key) => values.get(key) ?? null, setItem: (key, value) => values.set(key, value) };
  const key = createBrowserKey();
  assert.match(key, /^[\w-]{43}$/);
  saveBrowserKey('alice', 'pc', key, storage);
  assert.equal(browserKey('alice', 'pc', storage), key);
  assert.equal(browserKey('bob', 'pc', storage), '');
  saveBrowserKey('alice', 'pc', '', storage);
  assert.equal(browserKey('alice', 'pc', storage), '');
});

test('connection commands fit PowerShell and Unix shells', () => {
  const options = { siteUrl: 'https://site.example', apiUrl: 'https://site.example/api', code: 'CODE', key: 'KEY' };
  assert.equal(
    connectCommand({ platform: 'windows', ...options }),
    'irm https://site.example/downloads/dreamina-agent-bridge.mjs -OutFile "$HOME/dreamina-agent-bridge.mjs" -ErrorAction Stop; '
      + 'node "$HOME/dreamina-agent-bridge.mjs" --install --server https://site.example/api --code CODE.KEY',
  );
  assert.match(connectCommand({ platform: 'unix', ...options }), /^curl -fsSL .+ -o .+ && node /);
  assert.doesNotMatch(connectCommand({ ...options, quick: false }), /--install/);
  assert.doesNotMatch(connectCommand({ ...options, code: undefined }), /--code/);
  assert.throws(() => connectCommand({ ...options, code: 'X;ls' }), /格式无效/);
  assert.equal(detectPlatform('Mozilla/5.0 (Windows NT 10.0; Win64; x64)'), 'windows');
  assert.equal(detectPlatform('Mozilla/5.0 (Macintosh)'), 'unix');
  assert.equal(terminalCommand({ cwd: 'C:\\work', resumeCommand: 'codex resume 1' }), 'cd "C:\\work"; codex resume 1');
  assert.equal(terminalCommand({ cwd: '/a', resumeCommand: '' }), '');
});

test('Windows setup includes public endpoints only and never reads the clipboard', () => {
  const offer = { siteUrl: 'https://studio.example', apiUrl: 'https://studio.example/api', key: createBrowserKey(), code: 'ALICECODE123' };
  const setup = windowsAssistant(offer, true);
  assert.ok(!setup.includes(offer.key) && !setup.includes(offer.code));
  assert.match(setup, /InputBox/);
  assert.doesNotMatch(setup, /Clipboard|--default-full-access/i);
  assert.match(setup, /--install --server 'https:\/\/studio\.example\/api' --code \$pair/);
  assert.doesNotMatch(windowsAssistant(offer, false), /--code|InputBox/);
  for (const siteUrl of ['http://remote.example', 'https://example/;echo', 'https://site/$x', "https://site/'", 'https://x/%USERNAME%']) {
    assert.throws(() => windowsAssistant({ ...offer, siteUrl }, true), /连接地址无效/);
  }
});

test('small diffs keep only the changed lines and their surroundings', () => {
  assert.deepEqual(
    diffLines({ oldText: 'a\nb\nc\nold\nd', newText: 'a\nb\nc\nnew\nd' }).map(({ type, text }) => `${type}:${text}`),
    ['same:b', 'same:c', 'removed:old', 'added:new', 'same:d'],
  );
  assert.deepEqual(diffLines({ newText: 'x\ny' }).map(({ type }) => type), ['added', 'added']);
  assert.equal(folderName('C:\\Users\\me\\proj\\'), 'proj');
});
