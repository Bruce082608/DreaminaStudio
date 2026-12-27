import { useCallback, useEffect, useRef, useState } from 'react';
import { apiRequest } from '../utils/api';

const PAGE_SIZE = 50;
const EMPTY = [];

export default function useAdminTasks({ active, token, status, user, search }) {
  const query = search.trim();
  const filters = new URLSearchParams({ limit: String(PAGE_SIZE + 1) });
  if (status !== 'all') filters.set('status', status);
  if (user !== 'all') filters.set('user_id', user);
  if (query) filters.set('q', query);
  const filterKey = filters.toString();
  const [paging, setPaging] = useState(null);
  const cursors = paging?.key === filterKey ? paging.cursors : EMPTY;
  const before = cursors.at(-1);
  if (before) filters.set('before', before);
  const url = '/admin/agent/runs?' + filters;
  const [snapshot, setSnapshot] = useState(null);
  const [revision, setRevision] = useState(0);
  const request = useRef(0);
  const current = snapshot?.url === url ? snapshot : null;
  const runs = current?.runs || EMPTY;
  const hasNext = Boolean(current?.hasNext);

  useEffect(() => {
    if (!active || !token) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    let loading = false;
    async function load() {
      if (loading || document.hidden) return;
      loading = true;
      const version = ++request.current;
      try {
        const result = await apiRequest(url, { authToken: token, signal,
          requestPolicy: { timeoutMs: 12000, requestLabel: '读取任务' } });
        if (signal.aborted || request.current !== version) return;
        if (!Array.isArray(result)) throw new Error('任务记录读取失败，请重试。');
        setSnapshot({ url, runs: result.slice(0, PAGE_SIZE), hasNext: result.length > PAGE_SIZE, error: '' });
      } catch (error) {
        if (signal.aborted || request.current !== version) return;
        setSnapshot((last) => ({ ...(last?.url === url ? last : {}), url, error: error.message }));
      } finally {
        loading = false;
      }
    }
    const initial = setTimeout(load, query ? 280 : 0);
    // Search scans older prompts too. Only the live, newest page needs polling.
    const timer = !query && !before ? setInterval(load, 5000) : null;
    document.addEventListener('visibilitychange', load);
    return () => {
      controller.abort();
      clearTimeout(initial);
      clearInterval(timer);
      document.removeEventListener('visibilitychange', load);
    };
  }, [active, token, url, query, before, revision]);

  const refresh = useCallback(() => setRevision((value) => value + 1), []);
  function replace(run) {
    request.current += 1;
    setSnapshot((last) => !last?.runs ? last : {
      ...last, runs: last.runs.map(item => item.id === run.id ? run : item),
    });
    refresh();
  }
  return {
    runs, loading: active && !current, error: current?.error || '', hasNext,
    number: cursors.length + 1, replace, refresh,
    first: () => setPaging(null),
    next: () => { if (hasNext) setPaging({ key: filterKey, cursors: [...cursors, runs.at(-1).id] }); },
    previous: () => setPaging({ key: filterKey, cursors: cursors.slice(0, -1) }),
  };
}
