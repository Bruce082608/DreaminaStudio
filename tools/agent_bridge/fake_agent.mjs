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
const harness = process.argv.includes('--harness');
const configOptions = harness ? [
  { id: 'model', type: 'select', category: 'model', currentValue: 'api-flash', options: [
    { group: 'deepseek-official', name: 'DeepSeek API', options: [{ name: 'API Flash', value: 'api-flash' }] },
    { group: 'deepseek-account', name: 'DeepSeek Account', options: [
      { name: 'DeepSeek-V4-Pro', value: 'account-pro' }, { name: 'DeepSeek-V4.1-Flash', value: 'account-flash' },
    ] },
  ] },
  { id: 'reasoning_effort', type: 'select', category: 'thought_level', currentValue: 'high',
    options: [{ value: 'high', name: 'High' }, { value: 'low', name: 'Low' }] },
] : [modes];
const settings = new Map();
function settingsOf(sessionId) {
  if (!settings.has(sessionId)) settings.set(sessionId, structuredClone(configOptions));
  return settings.get(sessionId);
}
const sessions = new Map([['old-1', { cwd: process.cwd(), title: '桌面上的旧对话' }]]);
const waiting = new Map();
let nextId = 1000;
let nextSession = 1;
let forms = false;
const steerable = process.argv.includes('--steering');

function ask(sessionId, scenario) {
  if (!forms) throw new Error('client did not advertise form elicitation');
  const id = ++nextId;
  const async = scenario !== 'ask';
  const message = '希望这次做到哪一步？';
  const options = ['只准备分镜', '试做第一段', '制作完整成片'];
  if (async) update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text(message + '\n\n- ' + options.join('\n- ')) });
  const reply = new Promise((resolve) => waiting.set(id, resolve));
  write({ id, method: 'elicitation/create', params: {
    mode: 'form', sessionId, message,
    ...(async && { _meta: { codex: { delivery: 'async' } } }),
    requestedSchema: { type: 'object', required: async ? [] : ['question_0'], properties: {
      question_0: { type: 'string', title: message, oneOf: [...options, 'None of the above'].map((label) => ({ const: label, title: label })) },
      question_0_note: { type: 'string', _meta: { codex: { role: 'user_note', questionId: 'question_0' } } },
    } },
  } });
  if (scenario === 'withdraw') write({ method: '$/cancel_request', params: { requestId: id } });
  return reply;
}

const handlers = {
  initialize: ({ clientCapabilities }) => {
    forms = !!clientCapabilities.elicitation?.form;
    return { protocolVersion: 1, _meta: { steering: { supported: steerable } },
      agentCapabilities: { loadSession: canLoad, promptCapabilities: { image: true }, sessionCapabilities: { list: {}, resume: {}, close: {} } } };
  },
  'session/list': () => ({ sessions: [...sessions].map(([sessionId, session]) => ({ sessionId, ...session, updatedAt: '2026-12-20T00:00:00Z' })) }),
  'session/new': ({ cwd }) => {
    const sessionId = `new-${nextSession}`;
    nextSession += 1;
    sessions.set(sessionId, { cwd, title: '' });
    return { sessionId, configOptions: settingsOf(sessionId) };
  },
  'session/load': ({ sessionId }) => {
    update(sessionId, { sessionUpdate: 'user_message_chunk', content: text('之前的问题') });
    update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text('之前的') });
    update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text('回答') });
    return { configOptions: settingsOf(sessionId) };
  },
  'session/resume': ({ sessionId }) => ({ configOptions: settingsOf(sessionId) }),
  'session/close': () => ({}),
  'session/set_config_option': ({ sessionId, configId, value }) => {
    settingsOf(sessionId).find((entry) => entry.id === configId).currentValue = value;
    return { configOptions: settingsOf(sessionId) };
  },
  '_session/steering': ({ sessionId, prompt, _meta }) => {
    if (!steerable || _meta?.steering?.idleBehavior !== 'promptRequired') throw new Error('invalid steering request');
    if (prompt[0].text === 'busy') return { outcome: 'promptRequired' };
    if (prompt[0].text === 'reject') throw new Error('steering rejected');
    setTimeout(() => update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text('补充：' + prompt[0].text) }), 15);
    return { outcome: 'injected' };
  },
  'session/prompt': async ({ sessionId, prompt }) => {
    const said = prompt.filter(({ type }) => type === 'text').map((part) => part.text).join('');
    if (said === 'crash') process.exit(3);
    if (['ask', 'async', 'withdraw', 'later'].includes(said)) {
      const response = ask(sessionId, said);
      if (said !== 'later') {
        const result = await response;
        if (result) update(sessionId, { sessionUpdate: 'agent_message_chunk', content: text(JSON.stringify(result)) });
      }
      return { stopReason: 'end_turn' };
    }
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
