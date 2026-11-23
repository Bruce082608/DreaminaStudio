import { useCallback, useEffect, useRef, useState } from 'react';
import { apiRequest, apiRequestPolicies } from '../utils/api';

export default function useHistory(token, projects, pageSize) {
  const [category, setCategory] = useState('all');
  const [query, setQuery] = useState('');
  const [state, setState] = useState({ items: [], counts: {}, total: 0, nextCursor: null, loading: true, loadingMore: false, error: '' });
  const request = useRef(null);
  const pendingRefresh = useRef(false);
  const pagination = useRef({ pages: 1, cursor: null });
  const fetchPage = useCallback((cursor, signal) => {
    const params = new URLSearchParams({ limit: String(pageSize), category, q: query });
    if (cursor) params.set('cursor', cursor);
    return apiRequest('/agent/history?' + params, { authToken: token, signal, requestPolicy: apiRequestPolicies.agentRunStatus });
  }, [token, pageSize, category, query]);
  const refresh = useCallback(async function refreshHistory() {
    if (request.current) {
      pendingRefresh.current = true;
      return;
    }
    pendingRefresh.current = false;
    const controller = new AbortController();
    request.current = { controller, loadingMore: false };
    const { signal } = controller;
    try {
      let result = await fetchPage(null, signal);
      const items = new Map(result.items.map((item) => [item.id, item]));
      for (let index = 1; index < pagination.current.pages && result.nextCursor && !signal.aborted; index += 1) {
        result = await fetchPage(result.nextCursor, signal);
        result.items.forEach((item) => items.set(item.id, item));
      }
      if (signal.aborted) return;
      pagination.current.cursor = result.nextCursor;
      setState({ ...result, items: [...items.values()], loading: false, loadingMore: false, error: '' });
    } catch (error) {
      if (!signal.aborted) setState((current) => ({ ...current,
        items: current.loading ? [] : current.items, loading: false, loadingMore: false, error: error.message }));
    } finally {
      if (request.current?.controller === controller) {
        request.current = null;
        if (pendingRefresh.current) void refreshHistory();
      }
    }
  }, [fetchPage]);
  useEffect(() => {
    // Only typing in the search box is debounced; opening the page loads at once.
    const timer = setTimeout(refresh, query ? 250 : 0);
    return () => {
      clearTimeout(timer);
      request.current?.controller.abort();
      request.current = null;
      pendingRefresh.current = false;
    };
  }, [refresh, query]);
  const revision = projects.map((run) => `${run.id}:${run.status}:${Boolean(run.autoRetry?.enabled)}`).sort().join('|');
  const previousRevision = useRef(revision);
  useEffect(() => {
    if (previousRevision.current === revision) return undefined;
    previousRevision.current = revision;
    const timer = setTimeout(refresh, 750);
    return () => clearTimeout(timer);
  }, [revision, refresh]);
  useEffect(() => {
    const visible = () => { if (!document.hidden && !request.current) refresh(); };
    const timer = setInterval(visible, 45000);
    window.addEventListener('focus', visible);
    return () => { clearInterval(timer); window.removeEventListener('focus', visible); };
  }, [refresh]);
  const loadMore = useCallback(async () => {
    const cursor = pagination.current.cursor;
    if (!cursor || request.current?.loadingMore) return;
    if (request.current) {
      // Finish the user's pagination first, then retry any background refresh.
      request.current.controller.abort();
      pendingRefresh.current = true;
    }
    const controller = new AbortController();
    request.current = { controller, loadingMore: true };
    setState((current) => ({ ...current, loadingMore: true, error: '' }));
    try {
      const result = await fetchPage(cursor, controller.signal);
      if (controller.signal.aborted) return;
      pagination.current = { pages: pagination.current.pages + 1, cursor: result.nextCursor };
      setState((current) => {
        const existing = new Set(current.items.map((item) => item.id));
        return { ...current, ...result, loadingMore: false,
          items: [...current.items, ...result.items.filter((item) => !existing.has(item.id))] };
      });
    } catch (error) {
      if (!controller.signal.aborted) setState((current) => ({ ...current, loadingMore: false, error: error.message }));
    } finally {
      if (request.current?.controller === controller) {
        request.current = null;
        if (pendingRefresh.current) void refresh();
      }
    }
  }, [fetchPage, refresh]);
  function changeFilter(nextCategory, nextQuery) {
    if (nextCategory === category && nextQuery === query) return;
    request.current?.controller.abort();
    request.current = null;
    pendingRefresh.current = false;
    pagination.current = { pages: 1, cursor: null };
    setCategory(nextCategory);
    setQuery(nextQuery);
    // Keep overlapping cards mounted while the server applies the new filter.
    setState((current) => ({ ...current, nextCursor: null, loading: true, loadingMore: false, error: '' }));
  }
  return { ...state, category, query, changeFilter, loadMore, refresh, revision };
}
