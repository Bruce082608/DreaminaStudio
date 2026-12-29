import type { CreationDraft, DraftReference } from '../types/studio';
import { createUploadKey } from './uploads.js';
import { backendKey } from './desktopSession';

export const DRAFT_VERSION = 1;
const DATABASE = 'dreamina-creation-drafts';
const STORE = 'drafts';
const FILES = 'files';
const fileKey = (userId: string, referenceId: string) => userId + ':' + referenceId;
const textKey = (userId: string) => backendKey('dreamina-draft-v1:' + userId);

// Logout invalidates both delayed saves and the workspace's unmount flush.
// New workspaces capture the new generation when they mount.
let generation = 0;
export const draftGeneration = () => generation;
export function cancelDraftWrites() { generation += 1; }
interface DraftTimes { updatedAt: number; editedAt?: number }
export interface SavedDraft extends DraftTimes { version: number; draft: CreationDraft; incompleteFiles?: boolean }

// A background upload or page exit can be newer than another tab's edit.
// Only use the write time to order metadata belonging to the same edit.
function compareTimes(a: DraftTimes, b: DraftTimes) {
  return (a.editedAt ?? a.updatedAt) - (b.editedAt ?? b.updatedAt) || a.updatedAt - b.updatedAt;
}

export function defaultDraft(): CreationDraft {
  return { taskType: 'text2video', idea: '', draftDuration: 5, ratio: '16:9', selectedModel: null,
    draftResolution: '720p', generateNum: 1, useCustomSize: false, customWidth: '', customHeight: '', references: [], transitions: [] };
}

export function normalizeDraft(value: unknown): CreationDraft | null {
  if (!value || typeof value !== 'object') return null;
  const raw = value as Partial<CreationDraft>;
  const base = defaultDraft();
  if (!['text2video','image2video','multimodal2video','frames2video','multiframe2video','text2image','image2image','image_upscale'].includes(String(raw.taskType))) return null;
  const draft = { ...base, ...raw };
  for (const key of ['idea','ratio','draftResolution','customWidth','customHeight'] as const) if (typeof draft[key] !== 'string') return null;
  if (![draft.draftDuration, draft.generateNum].every(Number.isFinite)) return null;
  draft.selectedModel = typeof raw.selectedModel === 'string' ? raw.selectedModel : null;
  draft.useCustomSize = raw.useCustomSize === true;
  draft.transitions = Array.isArray(raw.transitions) ? raw.transitions.filter((item) => typeof item?.prompt === 'string' && typeof item.duration === 'string').slice(0, 19) : [];
  // HappyWan 支持 50 张图片、10 段视频和 10 段音频。
  draft.references = Array.isArray(raw.references) ? raw.references.filter((item) => item && typeof item.id === 'string' && typeof item.name === 'string' && ['image','video','audio'].includes(item.mediaKind)).slice(0, 70).map((item) => {
    const next: DraftReference = {
      ...item, roleName: typeof item.roleName === 'string' ? item.roleName : '', url: '',
      file: typeof Blob !== 'undefined' && item.file instanceof Blob ? item.file : null,
      uploadId: typeof item.uploadId === 'string' ? item.uploadId : '',
      uploadKey: typeof item.uploadKey === 'string' && item.uploadKey ? item.uploadKey : createUploadKey(),
      uploadStatus: item.uploadId ? 'ready' : 'queued', uploadError: '',
    };
    if (typeof item.libraryName === 'string' && item.libraryName.trim()) next.libraryName = item.libraryName;
    else delete next.libraryName;
    return next;
  }) : [];
  return draft;
}

function openDatabase(): Promise<IDBDatabase> {
  return new Promise((resolve, reject) => {
    let rejected = false;
    const request = indexedDB.open(backendKey(DATABASE), 2);
    request.onupgradeneeded = () => {
      if (!request.result.objectStoreNames.contains(STORE)) request.result.createObjectStore(STORE);
      if (!request.result.objectStoreNames.contains(FILES)) request.result.createObjectStore(FILES);
    };
    request.onsuccess = () => {
      if (rejected) { request.result.close(); return; }
      request.result.onversionchange = () => request.result.close();
      resolve(request.result);
    };
    request.onerror = () => reject(request.error);
    request.onblocked = () => { rejected = true; reject(new Error('草稿存储被其他页面占用')); };
  });
}

async function transaction<T>(mode: IDBTransactionMode, operation: (store: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  const db = await openDatabase();
  try {
    return await new Promise((resolve, reject) => {
      const tx = db.transaction(STORE, mode);
      const request = operation(tx.objectStore(STORE));
      tx.oncomplete = () => resolve(request.result);
      tx.onerror = tx.onabort = () => reject(tx.error || new Error('草稿保存失败'));
    });
  } finally { db.close(); }
}

export function persistTextFallback(userId: string, draft: CreationDraft, updatedAt = Date.now(), editedAt = updatedAt): void {
  try {
    const previous = JSON.parse(localStorage.getItem(textKey(userId)) || 'null');
    if (previous && compareTimes(previous, { updatedAt, editedAt }) > 0) return;
  } catch { /* Replace corrupt fallback metadata. */ }
  const references = draft.references.map((item) => ({ ...item, file: null, url: '' }));
  localStorage.setItem(textKey(userId), JSON.stringify({ version: DRAFT_VERSION, updatedAt, editedAt,
    draft: { ...draft, references }, incompleteFiles: draft.references.some((item) => item.file && !item.uploadId) }));
}

export async function saveDraft(userId: string, draft: CreationDraft, updatedAt = Date.now(), editedAt = updatedAt): Promise<void> {
  const started = generation;
  // Text gets a synchronous fallback before the asynchronous binary transaction.
  try { persistTextFallback(userId, draft, updatedAt, editedAt); } catch { /* IndexedDB may still work. */ }
  const references: DraftReference[] = draft.references.map((item) => ({ ...item, url: '', uploadError: '', uploadStatus: item.uploadId ? 'ready' : 'queued' }));
  const db = await openDatabase();
  try {
    if (started !== generation) return;
    await new Promise<void>((resolve, reject) => {
      const tx = db.transaction([STORE, FILES], 'readwrite');
      const store = tx.objectStore(STORE);
      const files = tx.objectStore(FILES);
      const previous = store.get(userId);
      previous.onsuccess = () => {
        if (previous.result && compareTimes(previous.result, { updatedAt, editedAt }) > 0) return;
        const retained = new Set(references.map((item) => item.id));
        for (const item of previous.result?.draft?.references || []) {
          if (!retained.has(item.id)) files.delete(fileKey(userId, item.id));
        }
        for (const item of references) {
          if (!item.file) continue;
          const key = fileKey(userId, item.id);
          const exists = files.getKey(key);
          exists.onsuccess = () => { if (!exists.result) files.put(item.file, key); };
        }
        // Files have stable reference IDs; text/parameter edits only rewrite metadata.
        store.put({ version: DRAFT_VERSION, updatedAt, editedAt, draft: { ...draft, references: references.map((item) => ({ ...item, file: null })) } }, userId);
      };
      tx.oncomplete = () => resolve();
      tx.onerror = tx.onabort = () => reject(tx.error || new Error('草稿保存失败'));
    });
  } finally { db.close(); }
}

export async function readDraft(userId: string): Promise<SavedDraft | null> {
  let fallback: SavedDraft | null = null;
  try { fallback = JSON.parse(localStorage.getItem(textKey(userId)) || 'null'); } catch { /* Invalid or unavailable storage. */ }
  let stored: SavedDraft | null = null;
  try { stored = await transaction('readonly', (store) => store.get(userId)); } catch { /* Use text fallback. */ }
  const candidates = [stored, fallback].filter((item): item is SavedDraft => !!item && item.version === DRAFT_VERSION && Number.isFinite(item.updatedAt));
  candidates.sort((a, b) => compareTimes(b, a));
  for (const candidate of candidates) {
    const draft = normalizeDraft(candidate.draft);
    if (!draft) continue;
    // A newer text save can recover unchanged binary files from the last IDB save.
    draft.references = draft.references.map((reference) => ({ ...reference,
      file: reference.file || stored?.draft?.references?.find((item) => item.id === reference.id)?.file || null }));
    try {
      const db = await openDatabase();
      try {
        await new Promise<void>((resolve,reject) => {
          const tx = db.transaction(FILES,'readonly');
          for (const reference of draft.references) {
            if (reference.file) continue;
            const request = tx.objectStore(FILES).get(fileKey(userId,reference.id));
            request.onsuccess = () => {
              const blob = request.result;
              if (blob instanceof Blob) reference.file = blob instanceof File ? blob : new File([blob], reference.name, { type: blob.type });
            };
          }
          tx.oncomplete=()=>resolve(); tx.onerror=()=>reject(tx.error);
        });
      } finally { db.close(); }
    } catch { /* Text and remote reference IDs remain recoverable. */ }
    return { ...candidate, draft };
  }
  return null;
}

export async function clearUserDrafts(userId?: string): Promise<void> {
  cancelDraftWrites();
  try {
    if (userId) {
      localStorage.removeItem(textKey(userId));
    } else if (typeof localStorage !== 'undefined' && typeof localStorage.removeItem === 'function') {
      const keysToRemove: string[] = [];
      if (typeof localStorage.length === 'number' && typeof localStorage.key === 'function') {
        for (let index = 0; index < localStorage.length; index += 1) {
          const key = localStorage.key(index);
          if (key && key.startsWith('dreamina-draft-')) {
            keysToRemove.push(key);
          }
        }
      }
      for (const key of Object.keys(localStorage)) {
        if (key.startsWith('dreamina-draft-') && !keysToRemove.includes(key)) {
          keysToRemove.push(key);
        }
      }
      for (const key of keysToRemove) {
        localStorage.removeItem(key);
      }
    }
  } catch { /* Ignore storage quota or sandbox restrictions. */ }
  try {
    const db = await openDatabase();
    try {
      await new Promise<void>((resolve, reject) => {
        const tx = db.transaction([STORE, FILES], 'readwrite');
        const drafts = tx.objectStore(STORE);
        const files = tx.objectStore(FILES);
        if (userId) {
          drafts.delete(userId);
          const prefix = fileKey(userId, '');
          const cursor = files.openKeyCursor(IDBKeyRange.bound(prefix, prefix + '\uffff'));
          cursor.onsuccess = () => {
            const entry = cursor.result;
            if (!entry) return;
            files.delete(entry.primaryKey);
            entry.continue();
          };
        } else {
          drafts.clear();
          files.clear();
        }
        tx.oncomplete = () => resolve();
        tx.onerror = tx.onabort = () => reject(tx.error);
      });
    } finally {
      db.close();
    }
  } catch { /* IndexedDB may be unavailable in private windows or tests. */ }
}
