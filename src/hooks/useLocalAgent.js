import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { agentSessionIdentity, browserKey, hasPairedComputer, readAgentFile, signCommand, verifySiteEvent } from '../utils/localAgent';
import { siteReceiver } from '../utils/localAgentSite';
import { followLiveEvents } from '../utils/liveEvents';

/** Computers the user connected, and a live feed of what their agents do. */
export default function useLocalAgent({ active, discover, token, userId, onUpdate, onReconnect, role, onChange }) {
  const [bridges, setBridges] = useState(null);
  const [error, setError] = useState('');
  const [listError, setListError] = useState('');
  const turns = useRef(new Map());
  const [grants, setGrants] = useState([]);
  const listening = active || grants.length > 0;
  const discoverOnly = !listening && discover;
  const identity = agentSessionIdentity(token);
  const credentials = useRef({ token, identity, role, userId });
  useLayoutEffect(() => {
    credentials.current = { token, identity, role, userId };
  }, [token, identity, role, userId]);
  useLayoutEffect(() => {
    const current = turns.current;
    return () => {
      for (const turn of current.values()) turn.close();
    };
  }, [userId, role, identity]);

  const callbacks = useRef({ onUpdate, onReconnect });
  const forgetAccess = useCallback((bridgeId) => {
    for (const grant of turns.current.values()) {
      if (grant.bridgeId === bridgeId) grant.close();
    }
  }, []);

  const updateBridges = useCallback((next) => {
    for (const grant of turns.current.values()) {
      if (!next.some((entry) => entry.id === grant.bridgeId)) grant.close();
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

  // Populate the director model list without starting an adapter, authorizing
  // a computer or opening a second event stream for a cloud conversation.
  useEffect(() => {
    if (!token || (!listening && !(discoverOnly && hasPairedComputer(userId)))) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    async function keepListening() {
      void refresh(signal);
      if (!listening) return;
      await followLiveEvents({
        url: `${API_BASE_URL}/local-agent/events`, token, signal,
        onOpen: () => {
          callbacks.current.onReconnect();
          for (const grant of turns.current.values()) grant.sync();
        },
        onEvent(message) {
          if (message?.type === 'bridges') {
            updateBridges(message.bridges);
          } else if (message?.type === 'update' && message.event?.type === 'studioTool') {
            void callbacks.current.receiveTool(message.bridgeId, message.event).catch((cause) => setError(cause.message));
          } else if (message?.type === 'update') callbacks.current.onUpdate(message.bridgeId, message.event);
        },
      });
    }
    void keepListening();
    return () => controller.abort();
  }, [discoverOnly, listening, refresh, token, updateBridges, userId]);

  const send = useCallback(async (bridgeId, method, params, signal) => {
    const key = browserKey(userId, bridgeId);
    if (!key) throw new Error('这个浏览器还没有获得本机授权，请重新连接。');
    const command = await signCommand(key, method, params);
    const latest = credentials.current;
    if (!latest.token || latest.identity !== identity || latest.userId !== userId || latest.role !== role) {
      throw new Error('登录状态已变更，请重新授权。');
    }
    const { result } = await apiRequest(`/local-agent/bridges/${encodeURIComponent(bridgeId)}/call`, {
      method: 'POST', authToken: latest.token, body: JSON.stringify(command), signal,
      requestPolicy: method.startsWith('site') ? { requestLabel: '网站工具回传', timeoutMs: 6000 } : undefined,
    });
    return result;
  }, [identity, role, userId]);

  const call = useCallback(async (bridgeId, method, params, access) => {
    const { agent, sessionId } = params;
    const current = turns.current;
    if (method === 'file') {
      const { file, itemId } = params;
      return readAgentFile(browserKey(userId, bridgeId), file,
        (part) => send(bridgeId, 'file', { agent, sessionId, itemId, ...part }, access.signal),
        access.signal, access.onProgress);
    }
    const authorize = method === 'prompt' || method === 'siteResume';
    if (method === 'cancel' || authorize) {
      for (const grant of current.values()) {
        if (grant.bridgeId === bridgeId && grant.agent === agent && grant.sessionId === sessionId) grant.close();
      }
    }
    if (!authorize || !['read', 'write', 'director'].includes(access?.mode)) return send(bridgeId, method, params);
    const { studioTurn } = await import('../utils/agentTools');
    const id = crypto.randomUUID();
    const controller = new AbortController();
    const { signal } = controller;
    const address = { bridgeId, agent, sessionId, id };
    let reliable = false;
    let syncing = false;
    let check;
    function close() {
      if (signal.aborted) return;
      clearTimeout(timer);
      clearInterval(check);
      controller.abort();
      current.delete(id);
      setGrants((items) => items.filter((entry) => entry.id !== id));
    }
    const timer = setTimeout(close, 4 * 3600000);
    const post = (method, packet) => send(bridgeId, method, { agent, sessionId, ...packet }, signal);
    const sync = () => {
      if (!reliable || syncing || signal.aborted) return;
      syncing = true;
      void post('siteSync', { turn: id }).then((result) => {
        if (result?.active === false) return close();
        for (const event of result?.events || []) {
          void callbacks.current.receiveTool(bridgeId, event).catch((cause) => setError(cause.message));
        }
      }).catch((cause) => {
        // A restarted bridge no longer knows this session. Temporary network
        // failures leave the original tab's grant in place.
        if (cause.status === 422) close();
      }).finally(() => { syncing = false; });
    };
    const invoke = studioTurn({ ...access, getToken: () => credentials.current.token, role, onChange, signal });
    current.set(id, { ...address, close, sync, receive: siteReceiver({ invoke, send: post, signal }) });
    setGrants((items) => [...items, address]);
    try {
      const result = await send(bridgeId, method, { ...params, siteTurn: id, siteMode: access.mode, siteProtocol: 2 });
      reliable = result?.siteProtocol === 2;
      if (reliable && !signal.aborted) check = setInterval(sync, 15000);
      return result;
    } catch (cause) {
      close();
      throw cause;
    }
  }, [onChange, role, send, userId]);

  const receiveTool = useCallback(async (bridgeId, event) => {
    const request = await verifySiteEvent(browserKey(userId, bridgeId), event);
    const grant = request && turns.current.get(request.turn);
    if (!grant || grant.bridgeId !== bridgeId) return;
    if (request.tool === 'end') return grant.close();
    return grant.receive(request);
  }, [userId]);
  useLayoutEffect(() => { callbacks.current = { receiveTool, onUpdate, onReconnect }; }, [receiveTool, onUpdate, onReconnect]);

  return { bridges, error: listError || error, refresh, call, disconnect, forgetAccess, grants };
}
