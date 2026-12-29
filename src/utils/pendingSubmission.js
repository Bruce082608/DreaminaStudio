import { createSubmissionIdempotencyKey } from './queueFormat';
import { backendKey } from './desktopSession';

export const retiredSubmissionMessage = '原任务已删除，本次没有重复扣费。再次提交会创建新任务并重新扣费，请先确认。';

export function submissionError(message, attempt) {
  return attempt?.canRestore === false
    ? `${message} 当前浏览器只能在本页识别重复提交，请保留此页并核对任务记录。`
    : message;
}

// A network error can follow server acceptance. Keep the key in the same tab
// across reloads, without adding prompts, media names or credentials to storage.
export async function pendingSubmission(apiBaseUrl, userId, operation, previous) {
  const signature = JSON.stringify([backendKey(apiBaseUrl), userId, operation]);
  if (previous?.signature === signature) return previous;
  let slot;
  let key = createSubmissionIdempotencyKey();
  try {
    const digest = await globalThis.crypto.subtle.digest('SHA-256', new TextEncoder().encode(signature));
    const hex = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
    slot = `dreamina-pending-v1:${hex}`;
    const saved = window.sessionStorage.getItem(slot);
    if (saved && /^[\w-]{1,128}$/.test(saved)) key = saved;
    else window.sessionStorage.setItem(slot, key);
  } catch {
    // Restricted storage and non-secure contexts still reuse the in-memory key.
    slot = null;
  }

  function clearIfCurrent() {
    if (!slot) return;
    try {
      if (window.sessionStorage.getItem(slot) === key) window.sessionStorage.removeItem(slot);
    } catch {
      // Storage availability does not change the server's acknowledgement.
    }
  }

  function acknowledge(run) {
    if (typeof run?.id !== 'string' || !run.id.trim() || (run.userId && run.userId !== userId)) {
      throw new Error('未收到有效的任务编号，请先查看任务记录，确认后重试。');
    }
    clearIfCurrent();
  }

  function retire(error) {
    // An ordinary 409 (such as repricing) still belongs to this same attempt.
    if (error?.status !== 409 || error.headers?.get?.('X-Dreamina-Retired-Key') !== '1') return false;
    clearIfCurrent();
    return true;
  }

  return { key, signature, acknowledge, retire, canRestore: Boolean(slot) };
}
