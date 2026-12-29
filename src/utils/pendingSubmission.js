import { createSubmissionIdempotencyKey } from './queueFormat';
import { backendKey } from './desktopSession';

export const retiredSubmissionMessage = '原任务已删除，本次没有重复扣费。再次提交会创建新任务并重新扣费，请先确认。';

export function submissionError(message, attempt) {
  if (attempt?.canRestore === false) return `${message} 当前浏览器只能在本页识别重复提交，请保留此页并核对任务记录。`;
  return attempt?.limitedStorage ? `${message} 当前浏览器的存储受限，请保留此页并核对任务记录。` : message;
}

const validKey = value => typeof value === 'string' && /^[\w-]{1,128}$/.test(value);

// One read/write transaction per claim or release. A late reply must never
// erase the next deliberate submission, even when it came from another tab.
async function updatePending(slot, key, release = false) {
  const db = await new Promise((resolve, reject) => {
    const open = window.indexedDB.open('dreamina-pending-submissions', 1);
    let blocked = false;
    open.onupgradeneeded = () => open.result.createObjectStore('attempts');
    open.onsuccess = () => blocked ? open.result.close() : resolve(open.result);
    open.onerror = () => reject(open.error);
    open.onblocked = () => {
      blocked = true;
      reject(new Error('提交记录暂不可用'));
    };
  });
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction('attempts', 'readwrite');
      const store = tx.objectStore('attempts');
      const read = store.get(slot);
      let selected = key;
      read.onsuccess = () => {
        if (release) {
          if (read.result === key) store.delete(slot);
        } else if (validKey(read.result)) {
          selected = read.result;
        } else {
          store.put(key, slot);
        }
      };
      tx.oncomplete = () => resolve(selected);
      tx.onabort = () => reject(tx.error);
    });
  } finally {
    db.close();
  }
}

// Store only a digest of server, owner and ordered inputs plus a random key.
// An unconfirmed charge can outlive both the current tab and the browser.
export async function pendingSubmission(apiBaseUrl, userId, operation, previous) {
  const signature = JSON.stringify([backendKey(apiBaseUrl), userId, operation]);
  if (previous?.signature === signature && !previous.settled) return previous;
  let slot, session, saved;
  let shared = false;
  let durable = false;
  let key = createSubmissionIdempotencyKey();
  try {
    const digest = await globalThis.crypto.subtle.digest('SHA-256', new TextEncoder().encode(signature));
    const hex = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
    slot = `dreamina-pending-v1:${hex}`;
    saved = window.sessionStorage.getItem(slot);
    // A v1 key needs migration. A mirror of a committed key is only a
    // fallback: another tab may already have acknowledged and removed it.
    shared = validKey(saved) && window.sessionStorage.getItem(slot + ':shared') === saved;
    session = window.sessionStorage;
    if (validKey(saved) && !shared) key = saved;
  } catch {
    // Missing crypto disables persistence. A missing session store still
    // allows IndexedDB to coordinate tabs.
  }

  if (slot) {
    try {
      key = await updatePending(slot, key);
      durable = true;
    } catch {
      if (validKey(saved)) key = saved;
    }
    try {
      if (durable) session?.setItem(slot + ':shared', key);
      session?.setItem(slot, key);
    } catch {
      session = null;
    }
  }

  let settled = false;
  function clearIfCurrent() {
    settled = true;
    try {
      if (session?.getItem(slot) === key) {
        session.removeItem(slot);
        session.removeItem(slot + ':shared');
      }
    } catch {
      // Storage availability does not change the server's acknowledgement.
    }
    if (durable || shared) return updatePending(slot, key, true).catch(() => {});
  }

  function acknowledge(run) {
    if (typeof run?.id !== 'string' || !run.id.trim() || (run.userId && run.userId !== userId)) {
      throw new Error('未收到有效的任务编号，请先查看任务记录，确认后重试。');
    }
    return clearIfCurrent();
  }

  function retire(error) {
    // An ordinary 409 (such as repricing) still belongs to this same attempt.
    if (error?.status !== 409 || error.headers?.get?.('X-Dreamina-Retired-Key') !== '1') return false;
    clearIfCurrent();
    return true;
  }

  return {
    key, signature, acknowledge, retire,
    // A chat turn is acknowledged by the terminal SSE event, not a run receipt.
    ...(operation[0] === 'director-chat' ? { finishTurn: clearIfCurrent } : {}),
    canRestore: durable || Boolean(session),
    limitedStorage: !durable || !session,
    get settled() { return settled; },
  };
}
