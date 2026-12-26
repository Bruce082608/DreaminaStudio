import { useCallback, useEffect, useRef, useState } from 'react';
import { API_BASE_URL, apiRequest } from '../utils/api';
import { browserKey, signCommand } from '../utils/localAgent';

const RECONNECT_MS = 2000;

/** Computers the user connected, and a live feed of what their agents do. */
export default function useLocalAgent({ active, token, userId, onUpdate, onReconnect }) {
  const [bridges, setBridges] = useState(null);
  const [error, setError] = useState('');
  const callbacks = useRef({ onUpdate, onReconnect });
  useEffect(() => { callbacks.current = { onUpdate, onReconnect }; });

  const refresh = useCallback(async (signal) => {
    try {
      const data = await apiRequest('/local-agent/bridges', { authToken: token, signal });
      setBridges(data.bridges || []);
      setError('');
    } catch (requestError) {
      if (signal?.aborted) return;
      setBridges((current) => current || []);
      setError(requestError.message);
    }
  }, [token]);

  useEffect(() => {
    if (!active || !token) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    async function listen() {
      const response = await fetch(`${API_BASE_URL}/local-agent/events`, {
        headers: { Authorization: `Bearer ${token}` }, signal, cache: 'no-store',
      });
      if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
      callbacks.current.onReconnect();
      const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
      let buffer = '';
      for (;;) {
        const { done, value } = await reader.read();
        if (done) return;
        buffer += value;
        const blocks = buffer.split('\n\n');
        buffer = blocks.pop();
        for (const block of blocks) {
          if (!block.startsWith('data: ')) continue;
          const message = JSON.parse(block.slice(6));
          if (message.type === 'bridges') setBridges(message.bridges);
          else if (message.type === 'update') callbacks.current.onUpdate(message.bridgeId, message.event);
        }
      }
    }
    async function keepListening() {
      await refresh(signal);
      while (!signal.aborted) {
        // The stream ends when the site restarts or the network drops.
        await listen().catch(() => {});
        if (!signal.aborted) await new Promise((resolve) => { setTimeout(resolve, RECONNECT_MS); });
      }
    }
    keepListening();
    return () => controller.abort();
  }, [active, refresh, token]);

  const call = useCallback(async (bridgeId, method, params) => {
    const key = browserKey(userId, bridgeId);
    if (!key) throw new Error('这个浏览器还没有获得本机授权，请重新连接。');
    const command = await signCommand(key, method, params);
    const { result } = await apiRequest(`/local-agent/bridges/${encodeURIComponent(bridgeId)}/call`, {
      method: 'POST', authToken: token, body: JSON.stringify(command),
    });
    return result;
  }, [token, userId]);

  return { bridges, error, refresh, call };
}
