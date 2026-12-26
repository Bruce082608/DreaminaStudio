// A tiny ACP agent for tests: scripted replies, one approval, history replay.
import { createInterface } from 'node:readline';

const write = (message) => process.stdout.write(`${JSON.stringify({ jsonrpc: '2.0', ...message })}\n`);
const update = (sessionId, body) => write({ method: 'session/update', params: { sessionId, update: body } });
const text = (value) => ({ type: 'text', text: value });
const canLoad = !process.argv.includes('--no-load');
const startMode = process.argv.includes('--full-access') ? 'bypassPermissions' : 'default';
const modes = {
  id: 'mode', name: 'Mode', category: 'mode', type: 'select', currentValue: startMode,
  options: [{ value: 'default', name: 'Manual' }, { value: 'bypassPermissions', name: 'Bypass permissions' }],
};
const sessions = new Map([['old-1', { cwd: process.cwd(), title: '桌面上的旧对话' }]]);
const waiting = new Map();
let nextId = 1000;
let nextSession = 1;

const handlers = {
  initialize: () => ({ protocolVersion: 1, agentCapabilities: { loadSession: canLoad, promptCapabilities: { image: true }, sessionCapabilities: { list: {}, resume: {}, close: {} } } }),
  'session/list': () => ({ sessions: [...sessions].map(([sessionId, session]) => ({ sessionId, ...session, updatedAt: '2026-12-20T00:00:00Z' })) }),
  'session/new': ({ cwd }) => {
    const sessionId = `new-${nextSession}`;
    nextSession += 1;
    sessions.set(sessionId, { cwd, title: '' });
    return { sessionId, configOptions: [modes] };
  },
  'session/load': ({ sessionId }) => {
    update(sessionId, { sessionUpdate: 'user_message_chunk', content: text('之前的问题') });
    update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text('之前的') });
    update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text('回答') });
    return { configOptions: [modes] };
  },
  'session/resume': () => ({ configOptions: [modes] }),
  'session/close': () => ({}),
  'session/set_config_option': ({ value }) => { modes.currentValue = value; return { configOptions: [modes] }; },
  'session/prompt': async ({ sessionId, prompt }) => {
    const said = prompt.filter(({ type }) => type === 'text').map((part) => part.text).join('');
    if (said === 'crash') process.exit(3);
    if (said === 'login') throw Object.assign(new Error('Authentication required'), { code: -32000 });
    if (said === 'wait') return new Promise((resolve) => { waiting.set(`cancel-${sessionId}`, () => resolve({ stopReason: 'cancelled' })); });
    if (said.startsWith('run ')) {
      const command = said.slice(4);
      const toolCall = { toolCallId: 'tool-1', title: command, kind: 'execute', status: 'pending', rawInput: { command } };
      update(sessionId, { sessionUpdate: 'tool_call', ...toolCall });
      nextId += 1;
      const id = nextId;
      const answer = await new Promise((resolve) => {
        waiting.set(id, resolve);
        write({ id, method: 'session/request_permission', params: { sessionId, toolCall, options: [
          { optionId: 'yes', name: '允许一次', kind: 'allow_once' },
          { optionId: 'bypassPermissions', name: 'Yes, and bypass permissions', kind: 'allow_always' },
          { optionId: 'no', name: '拒绝', kind: 'reject_once' },
        ] } });
      });
      const allowed = answer.outcome.optionId === 'yes';
      update(sessionId, { sessionUpdate: 'tool_call_update', toolCallId: 'tool-1', status: allowed ? 'completed' : 'failed', content: [{ type: 'content', content: text(allowed ? 'done' : 'denied') }] });
      update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text(allowed ? '命令已执行' : '好的，不执行') });
      return { stopReason: 'end_turn' };
    }
    update(sessionId, { sessionUpdate: 'user_message_chunk', content: text(said) }); // some agents echo the prompt
    for (const part of ['收到', '：', said]) update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text(part) });
    return { stopReason: 'end_turn' };
  },
};

createInterface({ input: process.stdin }).on('line', async (line) => {
  const message = JSON.parse(line);
  if (!message.method) { waiting.get(message.id)?.(message.result); return; }
  if (message.method === 'session/cancel') { waiting.get(`cancel-${message.params.sessionId}`)?.(); return; }
  try {
    write({ id: message.id, result: await handlers[message.method](message.params) });
  } catch (error) {
    write({ id: message.id, error: { code: error.code || -32603, message: error.message } });
  }
});
