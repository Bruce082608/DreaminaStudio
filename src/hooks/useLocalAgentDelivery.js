import { useCallback, useEffect, useRef, useState } from 'react';
import { prepareAgentImages } from '../utils/localAgentImages';
import { withDirectorGuide, withStudioMemory } from '../utils/localAgentMemory';
import { apiRequest } from '../utils/api';

async function productionInput(draft, token, signal) {
  const referenceIds = [];
  for (const image of draft.images) {
    if (image.assetId) {
      referenceIds.push(image.assetId);
    } else {
      if (!image.file) throw new Error('请重新添加本地图片以供导演使用。');
      const body = new FormData();
      body.append('image', image.file);
      const { id } = await apiRequest('/agent/uploads', { authToken: token, signal, method: 'POST', body,
        headers: { 'Idempotency-Key': image.id } });
      if (!id) throw new Error('参考图未上传成功，未提交全托管。');
      referenceIds.push(id);
    }
  }
  return { brief: draft.text, referenceIds, requestId: draft.productionId };
}

// A queue belongs to this open conversation, not to a global agent. Never
// replay a request with an unknown outcome or start another turn on Stop.
export default function useLocalAgentDelivery({ conversation, online, request, startSession, token, userId, workspace, library, onFillPrompt, onProduction }) {
  const { agent, sessionId, running, runId, steering, seq, stale, stopReason, images: vision } = conversation;
  const [queue, setQueue] = useState([]);
  const [sending, setSending] = useState(false);
  const [failure, setFailure] = useState(null);
  const pending = useRef(null);
  const lastPrompt = useRef(null);
  const canSteer = Boolean(steering && runId);
  const mustQueue = (text) => running && (!canSteer || text.startsWith('/'));
  const interrupted = stopReason && stopReason !== 'end_turn';
  const paused = failure?.message || (interrupted ? '上轮未正常结束，待发送消息已暂停。' : '');

  useEffect(() => () => pending.current?.abort(), [token]);

  const deliver = useCallback(async (draft, steer) => {
    if (pending.current || stale || !online) throw new Error('会话正在同步，请稍后再发送。');
    const controller = new AbortController();
    pending.current = controller;
    setSending(true);
    const { signal } = controller;
    try {
      // The local model's welcome screen is also a composer. Bind the draft to
      // the returned session before sending any content or website grant.
      const opened = sessionId ? null : await startSession();
      signal.throwIfAborted();
      if (!sessionId && (!opened?.sessionId || opened.agent !== agent)) {
        throw new Error('本机对话未就绪，消息尚未发送。');
      }
      const targetId = sessionId || opened.sessionId;
      if (opened && !opened.siteTools && draft.siteMode !== 'off' && !draft.text.startsWith('/')) {
        throw new Error('此会话未提供网站工具，请核对本机连接后再发送。');
      }
      const prepared = await prepareAgentImages({ ...draft, catalog: library.items, vision: opened?.images ?? vision, token, userId, signal });
      const message = draft.remember ? await withStudioMemory(prepared.text, token, workspace, signal, draft.siteMode) : prepared.text;
      signal.throwIfAborted();
      const params = { agent, sessionId: targetId, text: message, images: prepared.images };
      // Steering stays in the current turn. Do not revoke, mint or replace its website access.
      if (steer) {
        const result = await request('steer', { ...params, runId });
        if (result?.outcome === 'injected') return true;
        if (result?.outcome === 'promptRequired') {
          signal.throwIfAborted();
          return false;
        }
        throw new Error('未确认插话结果，请同步会话后核对。');
      }
      const access = draft.text.startsWith('/') ? null : { mode: draft.siteMode, files: draft.files, workspace, onFillPrompt };
      if (access?.mode === 'director') {
        access.production = await productionInput(draft, token, signal);
        access.onProduction = (plan) => onProduction(plan, targetId);
        params.text = withDirectorGuide(message, access.production.referenceIds);
        signal.throwIfAborted();
      }
      const result = await request('prompt', params, access);
      // The enqueue acknowledgment can beat the first SSE state change.
      lastPrompt.current = { seq: opened?.seq ?? seq, runId: result?.runId };
      return true;
    } finally {
      pending.current = null;
      setSending(false);
    }
  }, [agent, library.items, onFillPrompt, onProduction, online, request, runId, seq, sessionId, stale, startSession, token, userId, vision, workspace]);

  async function send(draft) {
    if (draft.siteMode === 'director') draft = { ...draft, productionId: crypto.randomUUID() };
    if (pending.current || !online || stale) throw new Error('会话正在同步，请稍后再发送。');
    if (!mustQueue(draft.text) && !queue.length) {
      if (await deliver(draft, running)) return;
    }
    if (!queue.length) setFailure(null);
    setQueue((current) => [...current, { ...draft, id: crypto.randomUUID() }]);
  }

  const remove = useCallback((id) => {
    setQueue((current) => current.filter((draft) => draft.id !== id));
    // Withdrawing a later item must not retry an earlier uncertain request.
    setFailure((current) => current?.id === id ? null : current);
  }, []);
  const sendFirst = useCallback(async () => {
    if (!queue.length || pending.current || running || !online || stale) return;
    try {
      await deliver(queue[0], false);
      setFailure(null);
      remove(queue[0].id);
    } catch (cause) {
      setFailure({ id: queue[0].id, message: cause.message || '发送失败，请先核对当前会话。' });
    }
  }, [deliver, online, queue, remove, running, stale]);
  useEffect(() => {
    if (!queue.length || running || sending || paused || !online || stale) return undefined;
    const previous = lastPrompt.current;
    if (previous && (previous.seq >= seq || (previous.runId && previous.runId !== runId))) return undefined;
    const timer = setTimeout(sendFirst, 0);
    return () => clearTimeout(timer);
  }, [online, paused, queue, runId, running, sendFirst, sending, seq, stale]);

  function stopDelivery() {
    pending.current?.abort();
    if (queue.length) setFailure({ message: '已停止，待发送消息已暂停。' });
  }
  return { send, sending, canSteer, mustQueue, queue, remove, paused, sendFirst, stopDelivery };
}
