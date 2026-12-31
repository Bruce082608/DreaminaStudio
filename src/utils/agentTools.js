import catalog from '../config/agentTools.generated.json' with { type: 'json' };
import { API_BASE_URL } from './api.js';
import { backendFetch } from './desktopSession';

const { schemas } = catalog;
const operations = {
  ...catalog.operations,
  workspace_draft: { role: 'user', method: 'GET', path: 'workspace/draft', description: '当前创作草稿，包括提示词、生成参数与素材数量' },
  workspace_fill_prompt: { role: 'user', method: 'PUT', path: 'workspace/prompt', description: '替换编辑框提示词，不提交生成',
    body: { type: 'object', properties: { prompt: { type: 'string' } }, required: ['prompt'] } },
};
const levels = { user: 0, admin: 1, super_admin: 2 };
const PAGE = 16000;
const secrets = /^(?:authorization|cookie|access[_-]?token|refresh[_-]?token|token|api[_-]?key|password|secret|appSecret|privateKey|currentPassword|newPassword)$/i;

function allowed(op, role, mode) {
  if (op === operations.direct_production) return mode === 'director' && Object.hasOwn(levels, role);
  if (mode === 'director') return op?.role === 'user' && op.method === 'GET' && Object.hasOwn(levels, role);
  return op && Object.hasOwn(levels, role) && levels[role] >= levels[op.role]
    && (mode === 'write' || (mode === 'read' && op.method === 'GET'));
}

function describe(op) {
  const definitions = {};
  function visit(node) {
    if (!node || typeof node !== 'object') return;
    const key = node.$ref?.split('/').pop();
    if (key && Object.hasOwn(schemas, key) && !Object.hasOwn(definitions, key)) {
      definitions[key] = schemas[key];
      visit(schemas[key]);
    }
    Object.values(node).forEach(visit);
  }
  visit(op);
  if (op === operations.direct_production) {
    // The model supplies the plan. Never ask it to invent the user's words,
    // authorization, attachment order or idempotency identity.
    const { properties, required, ...root } = definitions.ManagedProduction;
    const fields = new Set(['brief', 'requestId', 'referenceIds']);
    definitions.ManagedProduction = { ...root, required: required.filter((key) => !fields.has(key)),
      properties: Object.fromEntries(Object.entries(properties).filter(([key]) => !fields.has(key))) };
  }
  return { ...op, components: { schemas: definitions } };
}

// The model selects a known operation, never a URL, credentials, headers or an HTTP verb.
function buildStudioRequest(name, args, op, files) {
  const { params = {}, body } = args;
  const query = new URLSearchParams();
  let path = op.path;
  for (const key of Object.keys(params)) {
    if (!op.parameters?.some((p) => p.name === key)) throw new Error('未知参数 ' + key);
  }
  for (const param of op.parameters || []) {
    const value = params[param.name];
    if (param.required && value == null) throw new Error('缺少参数 ' + param.name);
    if (value == null) continue;
    if (param.in === 'path') {
      if (!['string', 'number'].includes(typeof value) || !String(value)
        || /[/\\%?#]|\p{Cc}|^\.{1,2}$/u.test(String(value))) throw new Error('路径参数无效');
      path = path.replace('{' + param.name + '}', () => encodeURIComponent(String(value)));
    } else {
      for (const part of [].concat(value)) query.append(param.name, String(part));
    }
  }
  if (/[{}]/.test(path)) throw new Error('路径参数不完整');
  const options = { method: op.method, headers: {}, redirect: 'error', cache: 'no-store' };
  if (op.idempotent) options.headers['Idempotency-Key'] = args.idempotencyKey || crypto.randomUUID();
  if (op.form) {
    const form = new FormData();
    for (const [key, value] of Object.entries(body || {})) {
      if (typeof value === 'string' && /^@file:\d+$/.test(value)) {
        const file = files[Number(value.slice(6))];
        if (!file) throw new Error('请在网站工具旁添加要上传的文件');
        form.append(key, file, file.name);
      } else if (value != null) form.append(key, String(value));
    }
    options.body = form;
  } else if (body != null) {
    if (!op.body || op.method === 'GET') throw new Error('此操作不接受请求体');
    if (name === 'update_me' && Object.keys(body).some((key) => key !== 'name')) throw new Error('仅支持修改昵称');
    options.headers['Content-Type'] = 'application/json';
    options.body = JSON.stringify(body);
  }
  return { path: path + (query.size ? '?' + query : ''), options };
}

async function readResponse(response, name) {
  const type = response.headers.get('Content-Type') || '';
  if (response.status === 204) return { ok: true };
  if (type.includes('json')) {
    const json = await response.json();
    if (!response.ok) throw new Error('HTTP ' + response.status + ' ' + JSON.stringify(json.detail ?? '请求失败',
      (key, value) => key === 'input' || secrets.test(key) ? undefined : value).slice(0, 1500));
    if (name === 'upload_my_avatar' || name === 'update_me') return { user: json.user };
    return json;
  }
  if (!response.ok) throw new Error('HTTP ' + response.status);
  if (type.includes('text/event-stream')) return { stream: await response.text() };
  if (type.includes('text/html')) throw new Error('网站返回了网页，请检查登录状态');
  const blob = await response.blob();
  const link = document.createElement('a');
  link.href = URL.createObjectURL(blob);
  link.download = name + (type.startsWith('image/') ? '.' + type.split('/')[1].split(';')[0] : '');
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
  return { browserDownload: true, bytes: blob.size, type };
}

// An in-memory capability belongs to one sending tab, one account and one turn.
// Keep large results here, so paging them never repeats a mutation.
export function studioTurn({ token, getToken = () => token, role, mode, files = [], onChange, signal, workspace, onFillPrompt, production, onProduction }) {
  const pages = new Map();
  let draft = workspace?.draft;
  function page(id, offset = 0, search = '') {
    const raw = pages.get(id);
    if (!raw) throw new Error('结果已过期，请勿重复提交写操作');
    const start = search ? raw.toLowerCase().indexOf(String(search).toLowerCase(), offset) : offset;
    if (start < 0) return { found: false };
    return { resultId: id, offset: start, total: raw.length, text: raw.slice(start, start + PAGE) };
  }
  return async ({ tool, args = {} }, deadline) => {
    signal.throwIfAborted();
    if (tool === 'studio_search') {
      const words = String(args.query || '').trim().toLowerCase().split(/\s+/);
      const list = Object.entries(operations).filter(([, op]) => allowed(op, role, mode))
        .map(([name, op]) => name + ' ' + op.method + ' ' + op.path)
        .filter((line) => words.every((word) => line.toLowerCase().includes(word)));
      return { role, mode, files: files.map((file, i) => ['@file:' + i, file.name, file.size]), operations: list };
    }
    if (tool === 'studio_result') return page(args.resultId, args.offset, args.search);
    const name = args.operation;
    const op = Object.hasOwn(operations, name) && operations[name];
    if (!allowed(op, role, mode)) throw new Error('未知操作或当前网站权限不足，请用 studio_search 查看可用操作');
    let data;
    if (tool === 'studio_schema') data = describe(op);
    else if (tool === 'studio_call' && name === 'workspace_draft') data = draft || null;
    else if (tool === 'studio_call' && name === 'workspace_fill_prompt') {
      const prompt = args.body?.prompt;
      if (typeof prompt !== 'string' || !prompt.trim() || !onFillPrompt?.(prompt)) throw new Error('创作台目前无法接收提示词');
      draft = { ...draft, prompt: prompt.trim() };
      data = { filled: true, submitted: false };
    } else if (tool === 'studio_call') {
      if (name === 'direct_production') {
        if (!production?.brief || !production.requestId) throw new Error('本轮没有可托管的原始创作指令，请发送新的制作消息。');
        args = { ...args, body: { ...args.body, ...production } };
      }
      const { path, options } = buildStudioRequest(name, args, op, files);
      options.headers.Authorization = 'Bearer ' + getToken();
      // Leave time to return even a slow response. Cover body reads as well
      // as headers, and never submit another website action on timeout.
      const timeout = new AbortController();
      const limit = op.method === 'GET' ? 35000 : 130000;
      const budget = deadline ? Math.min(limit, deadline - Date.now() - 10000) : limit;
      if (budget <= 0) throw new Error('网站请求已过期，未执行。');
      const timer = setTimeout(() => timeout.abort(), budget);
      try {
        const response = await backendFetch(API_BASE_URL + path, { ...options, signal: AbortSignal.any([signal, timeout.signal]) });
        data = await readResponse(response, name);
      } catch (error) {
        if (!timeout.signal.aborted) throw error;
        throw new Error(op.method === 'GET' ? '网站查询超时，请检查连接。' : '网站操作超时，结果未知，请先核对，勿重复提交。', { cause: error });
      } finally {
        clearTimeout(timer);
      }
      if (name === 'direct_production' && data?.actionId) onProduction?.(data);
      if (op.method !== 'GET') onChange?.(op.path);
    } else throw new Error('未知网站工具');
    const raw = JSON.stringify(data, (key, value) => tool !== 'studio_schema' && secrets.test(key) ? undefined : value);
    if (raw.length <= PAGE) return JSON.parse(raw);
    const id = crypto.randomUUID();
    if (pages.size >= 4) pages.delete(pages.keys().next().value);
    pages.set(id, raw);
    return page(id);
  };
}
