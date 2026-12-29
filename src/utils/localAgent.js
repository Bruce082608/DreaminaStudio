// 「我的 agent」: talks to agents on the user's own computer through the bridge
// program (public/downloads/dreamina-agent-bridge.mjs) and the site's relay.

import { backendKey } from './desktopSession';

const KEYS_STORAGE_KEY = 'dreamina_local_agent_keys';
export const BRIDGE_FILE = 'dreamina-agent-bridge.mjs';

function toBase64Url(bytes) {
  return btoa(String.fromCharCode(...bytes)).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

function fromBase64Url(text) {
  return Uint8Array.from(atob(text.replace(/-/g, '+').replace(/_/g, '/')), (char) => char.charCodeAt(0));
}

// --- this browser's keys ----------------------------------------------------
// Each key authorises this browser on one computer. It reaches the computer only
// inside the connection command the user pastes there, never through the server.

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

export function saveBrowserKey(userId, bridgeId, key, storage = window.localStorage) {
  const keys = readKeys(storage);
  if (key) keys[`${userId}:${bridgeId}`] = key;
  else delete keys[`${userId}:${bridgeId}`];
  storage.setItem(backendKey(KEYS_STORAGE_KEY), JSON.stringify(keys));
}

export async function signCommand(key, method, params) {
  const payload = JSON.stringify({ method, params, at: Date.now(), nonce: toBase64Url(crypto.getRandomValues(new Uint8Array(12))) });
  const hmac = await crypto.subtle.importKey('raw', fromBase64Url(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['sign']);
  const signature = await crypto.subtle.sign('HMAC', hmac, new TextEncoder().encode(payload));
  return { payload, signature: toBase64Url(new Uint8Array(signature)) };
}

// A separate signature domain prevents a site-tool event from being replayed as a bridge command.
export async function verifySiteEvent(key, event) {
  if (!key || typeof event.payload !== 'string' || typeof event.signature !== 'string') return null;
  try {
    const hmac = await crypto.subtle.importKey('raw', fromBase64Url(key), { name: 'HMAC', hash: 'SHA-256' }, false, ['verify']);
    const ok = await crypto.subtle.verify('HMAC', hmac, fromBase64Url(event.signature),
      new TextEncoder().encode('studio-tool-v1:' + event.payload));
    if (!ok) return null;
    const data = JSON.parse(event.payload);
    return Math.abs(Date.now() - data.at) < 60000 ? data : null;
  } catch {
    return null;
  }
}

// --- connecting ---------------------------------------------------------------

/** One command that downloads the bridge and connects it. `$HOME` works in PowerShell and in bash. */
export function connectCommand({ platform, siteUrl, apiUrl, code, key }) {
  const file = `"$HOME/${BRIDGE_FILE}"`;
  const source = `${siteUrl}/downloads/${BRIDGE_FILE}`;
  const run = `node ${file} --server ${apiUrl} --code ${code}.${key}`;
  return platform === 'windows' ? `irm ${source} -OutFile ${file}; ${run}` : `curl -fsSL ${source} -o ${file} && ${run}`;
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
