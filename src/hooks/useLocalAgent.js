import { useCallback, useEffect, useRef, useState } from 'react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { browserKey, readAgentFile, signCommand, verifySiteEvent } from '../utils/localAgent';
import { followLiveEvents } from '../utils/liveEvents';

/** Computers the user connected, and a live feed of what their agents do. */
export default function useLocalAgent({ active, token, userId, onUpdate, onReconnect, role, onChange }) {
  const [bridges, setBridges] = useState(null);
  const [error, setError] = useState('');
  const [listError, setListError] = useState('');
  const turns = useRef(new Map());
  useEffect(() => {
    const current = turns.current;
    return () => {
      for (const turn of current.values()) turn.close();
    };
  }, [userId, role, token]);

  const callbacks = useRef({ onUpdate, onReconnect });
  const forgetAccess = useCallback((bridgeId) => {
    for (const grant of turns.current.values()) {
      if (grant.bridgeId === bridgeId) grant.close();
    }
  }, []);

  const updateBridges = useCallback((next) => {
    for (const grant of turns.current.values()) {
      if (!next.some((entry) => entry.id === grant.bridgeId && entry.online)) grant.close();
    }
    setBridges(next);
    setListError('');
  }, []);

  const refresh = useCallback(async (signal) => {
    try {
      const data = await apiRequest('/local-agent/bridges', {
        authToken: token, signal, requestPolicy: { requestLabel: '读取电脑连接', timeoutMs: 10000 },
      });
      if (signal?.aborted) return;
      updateBridges(data.bridges || []);
    } catch (requestError) {
      if (signal?.aborted) return;
      setBridges((current) => current || []);
      setListError(requestError.message);
    }
  }, [token, updateBridges]);

  const disconnect = useCallback(async (bridgeId) => {
    forgetAccess(bridgeId);
    await apiRequest(`/local-agent/bridges/${encodeURIComponent(bridgeId)}/disconnect`, {
      method: 'POST', authToken: token, requestPolicy: { requestLabel: '断开连接', timeoutMs: 12000 },
    });
    setBridges((items) => items.map((item) => item.id === bridgeId ? { ...item, online: false, agents: [] } : item));
  }, [token, forgetAccess]);

  useEffect(() => {
    if (!active || !token) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    async function keepListening() {
      await refresh(signal);
      await followLiveEvents({
        url: `${API_BASE_URL}/local-agent/events`, token, signal,
        onOpen: () => callbacks.current.onReconnect(),
        onEvent(message) {
          if (message?.type === 'bridges') {
            updateBridges(message.bridges);
          } else if (message?.type === 'update' && message.event?.type === 'studioTool') {
            void callbacks.current.receiveTool(message.bridgeId, message.event)
              .catch((cause) => setError('发送网站操作结果失败，重试前请核对网站状态。' + cause.message));
          } else if (message?.type === 'update') callbacks.current.onUpdate(message.bridgeId, message.event);
        },
      });
    }
    void keepListening();
    return () => controller.abort();
  }, [active, refresh, token, updateBridges]);

  const send = useCallback(async (bridgeId, method, params, signal) => {
    const key = browserKey(userId, bridgeId);
    if (!key) throw new Error('这个浏览器还没有获得本机授权，请重新连接。');
    const command = await signCommand(key, method, params);
    const { result } = await apiRequest(`/local-agent/bridges/${encodeURIComponent(bridgeId)}/call`, {
      method: 'POST', authToken: token, body: JSON.stringify(command), signal,
    });
    return result;
  }, [token, userId]);

  const call = useCallback(async (bridgeId, method, params, access) => {
    const { agent, sessionId } = params;
    const current = turns.current;
    if (method === 'file') {
      const { file, itemId } = params;
      return readAgentFile(browserKey(userId, bridgeId), file,
        (part) => send(bridgeId, 'file', { agent, sessionId, itemId, ...part }, access.signal),
        access.signal, access.onProgress);
    }
    if (method === 'cancel' || method === 'prompt') {
      for (const grant of current.values()) {
        if (grant.bridgeId === bridgeId && grant.agent === agent && grant.sessionId === sessionId) grant.close();
      }
    }
    if (method !== 'prompt' || !['read', 'write'].includes(access?.mode)) return send(bridgeId, method, params);
    const { studioTurn } = await import('../utils/agentTools');
    const id = crypto.randomUUID();
    const controller = new AbortController();
    function close() {
      clearTimeout(timer);
      controller.abort();
      current.delete(id);
    }
    const timer = setTimeout(close, 4 * 3600000);
    current.set(id, { bridgeId, agent, sessionId, seen: new Set(), close,
      invoke: studioTurn({ ...access, token, role, onChange, signal: controller.signal }) });
    try {
      return await send(bridgeId, method, { ...params, siteTurn: id });
    } catch (cause) {
      close();
      throw cause;
    }
  }, [onChange, role, send, token, userId]);

  const receiveTool = useCallback(async (bridgeId, event) => {
    const request = await verifySiteEvent(browserKey(userId, bridgeId), event);
    const grant = request && turns.current.get(request.turn);
    if (!grant || grant.bridgeId !== bridgeId || grant.seen.has(request.id)) return;
    if (request.tool === 'end') return grant.close();
    grant.seen.add(request.id);
    const reply = { agent: grant.agent, sessionId: grant.sessionId, turn: request.turn, id: request.id };
    try {
      reply.result = await grant.invoke(request);
    } catch (cause) {
      reply.error = cause.message || '网站请求失败';
    }
    if (turns.current.has(request.turn)) await send(bridgeId, 'siteResult', reply);
  }, [send, userId]);
  useEffect(() => { callbacks.current = { receiveTool, onUpdate, onReconnect }; }, [receiveTool, onUpdate, onReconnect]);

  return { bridges, error: listError || error, refresh, call, disconnect, forgetAccess };
}
