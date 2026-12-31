import { useCallback, useEffect, useMemo, useReducer, useRef, useState } from 'react';
import type { CreationDraft, DraftReference } from '../types/studio';
import { defaultDraft, draftGeneration, persistTextFallback, readDraft, saveDraft } from '../utils/draftStorage';
import { apiBlobRequest } from '../utils/api';
import { loadAssetThumbUrl } from '../utils/assetBlobs';

type SetValue<K extends keyof CreationDraft> = CreationDraft[K] | ((value: CreationDraft[K]) => CreationDraft[K]);
type Action = { type: 'restore'; draft: CreationDraft } | { type: 'set'; key: keyof CreationDraft; value: unknown };
function reducer(state: CreationDraft, action: Action): CreationDraft {
  if (action.type === 'restore') return action.draft;
  const value = typeof action.value === 'function' ? action.value(state[action.key]) : action.value;
  return Object.is(state[action.key], value) ? state : { ...state, [action.key]: value };
}

function changedInputs(before: CreationDraft, after: CreationDraft) {
  const fields = Object.keys(after) as (keyof CreationDraft)[];
  return fields.some(key => key !== 'references' && before[key] !== after[key])
    || before.references.length !== after.references.length
    || before.references.some((ref, index) => {
      const next = after.references[index];
      return ref.id !== next.id || ref.roleName !== next.roleName;
    });
}

export default function useCreationDraft(userId: string, token: string, objectUrls: React.RefObject<Set<string>>) {
  const [draft, dispatch] = useReducer(reducer, undefined, defaultDraft);
  const [generation] = useState(draftGeneration);
  const [ready, setReady] = useState(false);
  // True once a saved draft was found on this device; a fresh draft can take the account's creation defaults.
  const [restored, setRestored] = useState(false);
  const [saveStatus, setSaveStatus] = useState('正在恢复草稿…');
  const [restoreWarning, setRestoreWarning] = useState('');
  const latest = useRef(draft);
  const editedAt = useRef(0);
  const queued = useRef<CreationDraft | null>(null);
  const saveChain = useRef<Promise<void>>(Promise.resolve());
  const saveVersion = useRef(0);
  const currentToken = useRef(token);
  useEffect(() => { currentToken.current = token; }, [token]);
  const field = useCallback(<K extends keyof CreationDraft>(key: K) => (value: SetValue<K>) => dispatch({ type: 'set', key, value }), []);
  const setters = useMemo(() => ({
    setTaskType: field('taskType'), setIdea: field('idea'), setDuration: field('draftDuration'), setRatio: field('ratio'),
    setJimengModel: field('selectedModel'), setResolution: field('draftResolution'), setGenerateNum: field('generateNum'),
    setUseCustomSize: field('useCustomSize'), setCustomWidth: field('customWidth'), setCustomHeight: field('customHeight'),
    setReferences: field('references'), setTransitions: field('transitions'),
  }), [field]);
  useEffect(() => {
    let cancelled = false;
    const controller = new AbortController();
    const restoredUrls: string[] = [];
    const ownedUrls = objectUrls.current;
    readDraft(userId).then(async (saved) => {
      if (!saved || cancelled) return;
      let missing = 0;
      const remote: DraftReference[] = [];
      for (const item of saved.draft.references) {
        if (cancelled) return;
        const blob: Blob | null = item.file;
        if (blob && !(blob instanceof File)) item.file = new File([blob], item.name, { type: blob.type });
        if (!blob && item.uploadId) remote.push(item);
        if (blob) {
          const url = URL.createObjectURL(blob);
          restoredUrls.push(url); item.url = url;
        } else if (!item.uploadId) { missing += 1; item.uploadStatus = 'error'; item.uploadError = '本地素材未能恢复，请移除后重新选择'; }
      }
      if (!cancelled) {
        restoredUrls.forEach((url) => ownedUrls.add(url));
        latest.current = queued.current = saved.draft;
        editedAt.current = saved.editedAt ?? saved.updatedAt;
        dispatch({ type: 'restore', draft: saved.draft });
        setRestored(true);
        setSaveStatus(missing ? '已恢复文字与参数，部分本地素材需重新选择' : '');
        if (missing) setRestoreWarning('部分本地素材未能恢复，请移除后重新选择。');
        setReady(true);
        // Text and parameters are ready immediately; remote previews never hold
        // the composer hostage to offline network timeouts.
        async function previews() {
          while (remote.length && !cancelled) {
            const item = remote.shift()!;
            try {
              const url = item.mediaKind === 'image'
                ? await loadAssetThumbUrl(item.uploadId!, currentToken.current, {
                  signal: controller.signal,
                  sessionKey: userId,
                })
                : URL.createObjectURL(await apiBlobRequest('/agent/uploads/' + encodeURIComponent(item.uploadId!), {
                  authToken: currentToken.current, signal: controller.signal, requestPolicy: { timeoutMs: 12000 },
                }));
              if (cancelled) { URL.revokeObjectURL(url); return; }
              restoredUrls.push(url); ownedUrls.add(url);
              setters.setReferences((current) => {
                if (!current.some((reference) => reference.id === item.id)) { URL.revokeObjectURL(url); ownedUrls.delete(url); return current; }
                return current.map((reference) => reference.id === item.id ? { ...reference, url } : reference);
              });
            } catch { /* Server still checks reference ownership and availability on submit. */ }
          }
        }
        void Promise.all([previews(), previews()]);
      }
    }).catch(() => { if (!cancelled) setSaveStatus('无法读取本机草稿，可继续创作'); })
      .finally(() => { if (!cancelled) setReady(true); else restoredUrls.forEach((url) => URL.revokeObjectURL(url)); });
    return () => { cancelled = true; controller.abort(); restoredUrls.forEach((url) => { URL.revokeObjectURL(url); ownedUrls.delete(url); }); };
  }, [userId, objectUrls, setters]);
  const queueSave = useCallback((value: CreationDraft, notify = true) => {
    if (generation !== draftGeneration() || queued.current === value) return;
    queued.current = value;
    const version = ++saveVersion.current;
    const time = Date.now();
    const edit = editedAt.current;
    try { persistTextFallback(userId, value, time, edit); } catch { /* Report if durable save also fails. */ }
    saveChain.current = saveChain.current.catch(() => {}).then(() => {
      if (generation === draftGeneration()) return saveDraft(userId, value, time, edit);
    });
    saveChain.current.then(() => { if (notify && version === saveVersion.current) setSaveStatus(''); })
      .catch(() => {
        if (queued.current === value) queued.current = null;
        if (notify && version === saveVersion.current) setSaveStatus('本机存储不足或不可用，素材可能无法恢复，请保留页面');
      });
  }, [generation, userId]);
  useEffect(() => {
    if (!ready) return undefined;
    if (!editedAt.current || changedInputs(latest.current, draft)) editedAt.current = Date.now();
    latest.current = draft;
    const timer = setTimeout(() => queueSave(draft), 350);
    return () => clearTimeout(timer);
  }, [draft, ready, queueSave]);
  useEffect(() => {
    if (!ready) return undefined;
    const flush = () => queueSave(latest.current);
    window.addEventListener('pagehide', flush);
    const visibility = () => { if (document.hidden) flush(); };
    document.addEventListener('visibilitychange', visibility);
    return () => { queueSave(latest.current, false); window.removeEventListener('pagehide', flush); document.removeEventListener('visibilitychange', visibility); };
  }, [ready, queueSave]);
  return { ...draft, ...setters, draftReady: ready, draftRestored: restored, draftSnapshot: draft,
    replaceDraft: (next: CreationDraft) => dispatch({ type: 'restore', draft: next }),
    draftSaveStatus: restoreWarning && draft.references.some((item) => !item.file && !item.uploadId) ? restoreWarning : saveStatus };
}
