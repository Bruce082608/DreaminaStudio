// Local models in AI 导演 talk to the user's computer through the bridge
// program (public/downloads/dreamina-agent-bridge.mjs) and the site's relay.

import { backendKey } from './desktopSession';

const KEYS_STORAGE_KEY = 'dreamina_local_agent_keys';
const CHOICE_STORAGE_KEY = 'dreamina_local_agent_choice';
export const BRIDGE_FILE = 'dreamina-agent-bridge.mjs';

function toBase64Url(bytes) {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function fromBase64Url(text) {
  return Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (char) => char.charCodeAt(0));
}

// Only for deciding when to discard this tab's in-memory turn. The server
// authenticates every request, including the bridge claim and reply.
export function agentSessionIdentity(token) {
  try {
    const [payload, signature, extra] = token.split('.');
    if (signature && extra === undefined) {
      const { email, tv } = JSON.parse(new TextDecoder().decode(fromBase64Url(payload)));
      if (typeof email === 'string' && email && Number.isSafeInteger(tv)) return JSON.stringify([email, tv]);
    }
  } catch { /* Opaque credentials cannot safely survive rotation. */ }
  return token;
}

// --- this browser's keys ----------------------------------------------------
// Each key authorises this browser on one computer. It reaches the computer only
// inside the code the user pastes into the assistant or terminal, never through the server.

export function createBrowserKey() {
  return toBase64Url(crypto.getRandomValues(new Uint8Array(32)));
}

function readKeys(storage) {
  try {
    return JSON.parse(storage.getItem(backendKey(KEYS_STORAGE_KEY))) || {};
  } catch {
    return {};
  }
}

export function browserKey(userId, bridgeId, storage = window.localStorage) {
  return readKeys(storage)[`${userId}:${bridgeId}`] || '';
}

export function hasPairedComputer(userId, storage = window.localStorage) {
  return Boolean(userId) && Object.entries(readKeys(storage)).some(([id, key]) => id.startsWith(userId + ':') && key);
}

export function readChoice(userId) {
  try {
    const saved = JSON.parse(window.localStorage.getItem(backendKey(`${CHOICE_STORAGE_KEY}:${userId}`)));
    if (saved?.devices) return saved;
    const old = JSON.parse(window.localStorage.getItem(backendKey(CHOICE_STORAGE_KEY)));
    if (old?.bridgeId && browserKey(userId, old.bridgeId)) {
      return { bridgeId: old.bridgeId, devices: { [old.bridgeId]: { agent: old.agent } } };
    }
  } catch { /* Per visit only. */ }
  return { devices: {} };
}

export function writeChoice(userId, choice) {
  try {
    window.localStorage.setItem(backendKey(`${CHOICE_STORAGE_KEY}:${userId}`), JSON.stringify(choice));
  } catch { /* Per visit only. */ }
}

export function selectedComputer(bridges, choice, userId) {
  const bridge = bridges?.find(({ id }) => id === choice.bridgeId)
    || bridges?.find(({ id, online }) => online && browserKey(userId, id))
    || bridges?.find(({ id }) => browserKey(userId, id)) || bridges?.[0];
  const device = choice.devices[bridge?.id] || {};
  const agents = bridge?.agents || [];
  const agent = agents.find(({ id }) => id === device.agent) || agents.find(({ problem }) => !problem) || agents[0];
  return { bridge, agent, device, authorised: Boolean(bridge && browserKey(userId, bridge.id)) };
}

export function saveBrowserKey(userId, bridgeId, key, storage = window.localStorage) {
  const keys = readKeys(storage);
  if (key) keys[`${userId}:${bridgeId}`] = key;
  else delete keys[`${userId}:${bridgeId}`];
  storage.setItem(backendKey(KEYS_STORAGE_KEY), JSON.stringify(keys));
}

async function signPayload(key, payload) {
  const hmac = await crypto.subtle.importKey('raw', fromBase64Url(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const signature = await crypto.subtle.sign('HMAC', hmac, new TextEncoder().encode(payload));
  return toBase64Url(new Uint8Array(signature));
}

export async function signCommand(key, method, params) {
  const payload = JSON.stringify({ method, params, at: Date.now(), nonce: toBase64Url(crypto.getRandomValues(new Uint8Array(12))) });
  return { payload, signature: await signPayload(key, payload) };
}

export async function launchUrl(key, bridgeId) {
  if (!key || !/^[\w-]{1,64}$/.test(bridgeId)) throw new Error('请先授权这台电脑。');
  const data = `${bridgeId}/${Date.now()}/${toBase64Url(crypto.getRandomValues(new Uint8Array(12)))}`;
  const signature = await signPayload(key, 'dreamina-agent-start-v1:' + data);
  return `dreamina-agent://start/${data}/${signature}`;
}

// Separate signatures keep bridge commands, site events and file data distinct.
async function verifyPayload(key, event, domain) {
  if (!key || typeof event.payload !== 'string' || typeof event.signature !== 'string') return null;
  try {
    const hmac = await crypto.subtle.importKey('raw', fromBase64Url(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
    const ok = await crypto.subtle.verify('HMAC', hmac, fromBase64Url(event.signature),
      new TextEncoder().encode(domain + event.payload));
    if (!ok) return null;
    return JSON.parse(event.payload);
  } catch {
    return null;
  }
}

export async function verifySiteEvent(key, event) {
  const data = await verifyPayload(key, event, 'studio-tool-v1:');
  return data && Math.abs(Date.now() - data.at) < 60000 ? data : null;
}

export async function readAgentFile(key, file, request, signal, onProgress) {
  const parts = [];
  let offset = 0;
  let first;
  do {
    signal.throwIfAborted();
    const reply = await request({ fileId: file.id, offset, version: first?.version });
    const chunk = await verifyPayload(key, reply, 'studio-file-v1:');
    signal.throwIfAborted();
    if (!chunk || chunk.fileId !== file.id || chunk.offset !== offset || chunk.name !== file.name || chunk.mime !== file.mime
        || !Number.isSafeInteger(chunk.size) || chunk.size < 0 || !chunk.version
        || (first && (chunk.version !== first.version || chunk.size !== first.size))) {
      throw new Error('文件校验失败，请同步会话后重试。');
    }
    first ??= chunk;
    if (chunk.size > 512 * 1024 * 1024) throw new Error('文件超过 512 MB，请在本机打开。');
    const binary = atob(chunk.data);
    if ((!binary.length && chunk.size > offset) || offset + binary.length > chunk.size) throw new Error('收到的文件不完整。');
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < bytes.length; i++) bytes[i] = binary.charCodeAt(i);
    parts.push(bytes);
    offset += bytes.length;
    onProgress?.(offset, chunk.size);
  } while (offset < first.size);
  return new Blob(parts, { type: first.mime });
}

// --- connecting ---------------------------------------------------------------

function bridgeSource(siteUrl, apiUrl) {
  // These are pasted into a shell. Only use simple, absolute site and API URLs.
  for (const url of [siteUrl, apiUrl]) {
    if (!/^https?:\/\/[\w.:[\]-]+(?:\/[\w./-]*)?$/.test(url)
      || (!url.startsWith('https:') && !['127.0.0.1', 'localhost', '[::1]'].includes(new URL(url).hostname))) {
      throw new Error('连接地址无效，请使用 HTTPS 站点。');
    }
  }
  return `${siteUrl}/downloads/${BRIDGE_FILE}`;
}

/** One command that downloads the bridge and connects it. */
export function connectCommand({ platform, siteUrl, apiUrl, code, key, quick = true }) {
  if (code && (!/^[\w-]+$/.test(code) || !key || !/^[\w-]+$/.test(key))) throw new Error('授权码格式无效。');
  const file = `"$HOME/${BRIDGE_FILE}"`;
  const source = bridgeSource(siteUrl, apiUrl);
  const run = `node ${file}${quick ? ' --install' : ''} --server ${apiUrl}${code ? ` --code ${code}.${key}` : ''}`;
  return platform === 'windows' ? `irm ${source} -OutFile ${file} -ErrorAction Stop; ${run}` : `curl -fsSL ${source} -o ${file} && ${run}`;
}

// Only public URLs go into the downloaded file. The user pastes the code
// into a native prompt once. The downloaded file contains no credentials.
export function windowsAssistant({ siteUrl, apiUrl }, pair) {
  const source = bridgeSource(siteUrl, apiUrl);
  const commands = [
    "$ErrorActionPreference = 'Stop'",
    "if (!(Get-Command node.exe -ErrorAction SilentlyContinue)) { throw '请先安装 Node.js 22 或更高版本。' }",
    ...(pair ? [
      'Add-Type -AssemblyName Microsoft.VisualBasic',
      `$pair = [Microsoft.VisualBasic.Interaction]::InputBox('请粘贴在「AI 导演」复制的授权码。仅授权你信任的浏览器。', '连接到 ${siteUrl}').Trim()`,
      'if (!$pair) { exit 0 }',
      "if ($pair -cnotmatch '^[A-Z0-9]{12}\\.[A-Za-z0-9_-]{43}$') { throw '授权码不完整，请回到网页重新复制。' }",
    ] : []),
    `$file = Join-Path $HOME '${BRIDGE_FILE}'`,
    `Invoke-RestMethod -Uri '${source}' -OutFile $file`,
    `& node.exe $file --install --server '${apiUrl}'${pair ? ' --code $pair' : ''}`,
    'exit $LASTEXITCODE',
  ];
  return ['@echo off', 'setlocal DisableDelayedExpansion', 'chcp 65001 >nul',
    `powershell.exe -NoProfile -Command "${commands.join('; ')}"`, 'if errorlevel 1 pause', ''].join('\r\n');
}

export const START_COMMAND = `node "$HOME/${BRIDGE_FILE}"`;

export function detectPlatform(userAgent = navigator.userAgent) {
  return /windows/i.test(userAgent) ? 'windows' : 'unix';
}

/** Opens the same conversation in a terminal; `;` separates commands in PowerShell and in bash. */
export function terminalCommand({ cwd, resumeCommand }) {
  return resumeCommand ? `cd "${cwd}"; ${resumeCommand}` : '';
}

// --- live conversation --------------------------------------------------------

/**
 * Applies one numbered update to an opened conversation.
 * `stale` means an update was missed: the caller reopens the conversation.
 */
export function applySessionUpdate(conversation, update) {
  if (!conversation || update.agent !== conversation.agent || update.sessionId !== conversation.sessionId) return conversation;
  if (conversation.stale || update.seq <= conversation.seq) return conversation;
  if (update.seq !== conversation.seq + 1) return { ...conversation, stale: true };
  let { items } = conversation;
  let state = {};
  for (const operation of update.ops) {
    if (operation.op === 'state') state = { ...state, ...operation.state };
    else if (operation.op === 'text') {
      items = items.map((item) => (item.id === operation.id ? { ...item, text: item.text + operation.text } : item));
    } else if (operation.op === 'item') {
      const index = items.findIndex(({ id }) => id === operation.item.id);
      items = index < 0 ? [...items, operation.item] : items.with(index, operation.item);
    }
  }
  return { ...conversation, ...state, items, seq: update.seq };
}

export function folderName(folder) {
  return String(folder || '').split(/[\\/]/).filter(Boolean).at(-1) || folder || '';
}

// Place the reported edits after the last message of each finished turn.
// Agent locations are display metadata only, never downloadable file ids.
export function completedEdits(items, running) {
  const summaries = new Map();
  let changes = new Map();
  let tail;
  function finish() {
    if (tail && changes.size) summaries.set(tail.id, [...changes.values()]);
    changes = new Map();
    tail = null;
  }
  for (const item of items) {
    if (item.type === 'user' && !item.steered) finish();
    if (item.type === 'tool' && item.status === 'completed' && (item.kind === 'edit' || item.diffs?.length)) {
      for (const path of [...(item.paths || []), ...(item.diffs || []).map((diff) => diff.path)]) {
        if (path && !changes.has(path)) changes.set(path, { path, diffs: [] });
      }
      for (const diff of item.diffs || []) changes.get(diff.path)?.diffs.push(diff);
    }
    if (item.type === 'assistant' || item.type === 'tool') tail = item;
  }
  if (!running) finish();
  return summaries;
}

// Group the noisy parts of a turn for display only. Keep the original items
// intact for streaming deltas, edit summaries, question matching and replay.
export function conversationRows(items, running, hidden = new Set()) {
  const rows = [];
  const edits = completedEdits(items, running);
  let process;
  for (const item of items) {
    if (item.type === 'user' && !item.steered) process = null;
    if (['tool', 'thought', 'plan'].includes(item.type)) {
      if (!process) {
        process = { type: 'process', id: item.id, steps: [], tools: 0, failed: 0 };
        rows.push(process);
      }
      process.steps.push(item);
      if (item.type === 'tool') {
        process.tools += 1;
        if (item.status === 'failed') process.failed += 1;
      }
    } else if (!hidden.has(item.id) && !(item.type === 'question' && ['pending', 'followup'].includes(item.state))) {
      rows.push(item);
    }
    // A turn may end on a tool with no final assistant text.
    if (edits.has(item.id)) rows.push({ type: 'changes', id: item.id, changes: edits.get(item.id) });
  }
  if (running && process) process.active = true;
  return rows;
}

/** Lines of a small before / after view; agents already send only the changed part. */
export function diffLines({ oldText = '', newText = '' }) {
  const before = oldText ? oldText.split('\n') : [];
  const after = newText ? newText.split('\n') : [];
  let start = 0;
  while (start < before.length && start < after.length && before[start] === after[start]) start += 1;
  let end = 0;
  while (end < before.length - start && end < after.length - start && before.at(-1 - end) === after.at(-1 - end)) end += 1;
  const line = (type) => (text) => ({ type, text });
  return [
    ...before.slice(Math.max(0, start - 2), start).map(line('same')),
    ...before.slice(start, before.length - end).map(line('removed')),
    ...after.slice(start, after.length - end).map(line('added')),
    ...before.slice(before.length - end).slice(0, 2).map(line('same')),
  ];
}
