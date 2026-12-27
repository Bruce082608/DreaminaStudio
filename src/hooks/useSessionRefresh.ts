import { useEffect, useRef, useState } from 'react';
import type { StoredAuth } from '../utils/session';
import { apiRequest } from '../utils/api';
import { clearStoredAuth, writeStoredAuth } from '../utils/session';
import { ACCOUNT_CHANGED_EVENT } from '../utils/notificationFormat';

export default function useSessionRefresh(token: string | undefined, userId: string | undefined, onRefresh: (auth: StoredAuth | null) => void) {
  const [warning, setWarning] = useState('');
  const [attempt, setAttempt] = useState(0);
  const latestToken = useRef(token);
  useEffect(() => { latestToken.current = token; }, [token]);
  useEffect(() => {
    if (!userId || !latestToken.current) return undefined;
    const requestToken = latestToken.current;
    let disposed = false;
    const controller = new AbortController();
    const refresh = async () => {
      try {
        const auth: StoredAuth = await apiRequest('/auth/refresh', { method: 'POST', authToken: requestToken,
          signal: controller.signal, requestPolicy: { timeoutMs: 12000 } });
        if (disposed || latestToken.current !== requestToken) return;
        setWarning(''); writeStoredAuth(auth); onRefresh(auth);
      } catch (error) {
        if (disposed || latestToken.current !== requestToken) return;
        const status = (error as { status?: number }).status;
        if (status === 401 || status === 403) { clearStoredAuth(); onRefresh(null); setWarning(''); }
        else setWarning('连接暂时中断，已保留登录状态和草稿。恢复网络后重试。');
      }
    };
    void refresh();
    const online = () => { if (!disposed) setAttempt((value) => value + 1); };
    window.addEventListener('online', online);
    window.addEventListener(ACCOUNT_CHANGED_EVENT, online);
    return () => {
      disposed = true;
      controller.abort();
      window.removeEventListener('online', online);
      window.removeEventListener(ACCOUNT_CHANGED_EVENT, online);
    };
  }, [userId, attempt, onRefresh]);
  return { warning, retry: () => setAttempt((value) => value + 1) };
}
