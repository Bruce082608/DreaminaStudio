import { useEffect, useRef } from 'react';
import type { RefObject } from 'react';
import type { RunSummary } from '../types/studio';
import { API_BASE_URL, apiRequest, apiRequestPolicies } from '../utils/api';
import { activeRunStatuses } from '../utils/appConstants';

const IN_FLIGHT_RECONCILE_INTERVAL = 15000;
const IN_FLIGHT_RECONCILE_HEALTHY_INTERVAL = 45000;
interface Options {
  authToken: string; projects: RunSummary[]; activeRunIdRef: RefObject<string>; sseHealthyRef: RefObject<boolean>;
  timers: RefObject<ReturnType<typeof setTimeout>[]>; poll: (id: string) => void; remove: (id: string) => void;
  merge: (run: RunSummary) => void; syncActive?: (run: RunSummary) => void;
  refreshBilling: () => Promise<unknown>; billingError: (message: string) => void;
}
export default function useRunEvents(options: Options) {
  const { authToken, activeRunIdRef, sseHealthyRef, timers } = options;
  const callbacks = useRef(options);
  useEffect(() => { callbacks.current = options; });
  useEffect(() => {
    if (!authToken) return undefined;
    let cancelled = false;
    const reconciliationController = new AbortController();
    let activeController: AbortController | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let finishReconnect: (() => void) | null = null;

    function handleRunEvent(payload: RunSummary & { deleted?: boolean }) {
      if (!payload?.id) return;
      if (payload.deleted) {
        callbacks.current.remove(payload.id);
        return;
      }
      if (payload.id === activeRunIdRef.current) {
        timers.current.forEach((timer) => clearTimeout(timer));
        timers.current = [];
        const hasScenes = Array.isArray((payload as RunSummary & { scenes?: unknown[] }).scenes);
        if (
          callbacks.current.syncActive
          && hasScenes
          && ['generating', 'reconciling', 'completed', 'cancelled'].includes(payload.status)
        ) {
          callbacks.current.syncActive(payload);
          if (['completed', 'cancelled'].includes(payload.status)) {
            callbacks.current.refreshBilling().catch((error: Error) => callbacks.current.billingError(error.message));
          }
          return;
        }
        callbacks.current.poll(payload.id);
        return;
      }
      callbacks.current.merge(payload);
      if (['completed', 'failed', 'cancelled'].includes(payload.status)) {
        callbacks.current.refreshBilling().catch((error: Error) => callbacks.current.billingError(error.message));
      }
    }

    // Events published while the stream was reconnecting (or while the tab
    // was asleep) are lost, and the reconnect snapshot only lists runs that
    // are still running. Re-read every card that still looks in flight so a
    // finished task shows up without a page refresh.
    let reconciling = false;
    let lastReconcileAt = 0;
    async function reconcileInFlightRuns() {
      if (cancelled || reconciling) return;
      const inFlight = callbacks.current.projects.filter((project) => (
        activeRunStatuses.has(project.status) && project.id !== activeRunIdRef.current
      ));
      lastReconcileAt = Date.now();
      if (inFlight.length === 0) return;
      reconciling = true;
      try {
        await Promise.all(inFlight.slice(0, 20).map(async (project) => {
          try {
            const latest = await apiRequest(`/agent/runs/${encodeURIComponent(project.id)}`, {
              authToken: authToken,
              signal: reconciliationController.signal,
              requestPolicy: apiRequestPolicies.agentRunStatus,
            });
            if (!cancelled && latest?.id) handleRunEvent(latest);
          } catch {
            // Keep the card as is; the next pass or event will retry.
          }
        }));
      } finally {
        reconciling = false;
      }
    }

    const reconcileTimer = window.setInterval(() => {
      if (document.hidden) return;
      const interval = sseHealthyRef.current
        ? IN_FLIGHT_RECONCILE_HEALTHY_INTERVAL
        : IN_FLIGHT_RECONCILE_INTERVAL;
      if (Date.now() - lastReconcileAt >= interval) reconcileInFlightRuns();
    }, IN_FLIGHT_RECONCILE_INTERVAL);

    function handleVisibilityChange() {
      if (!document.hidden) reconcileInFlightRuns();
    }
    document.addEventListener('visibilitychange', handleVisibilityChange);

    async function connect() {
      while (!cancelled) {
        activeController = new AbortController();
        try {
          const response = await fetch(`${API_BASE_URL}/agent/events`, {
            headers: { Authorization: `Bearer ${authToken}` },
            signal: activeController.signal,
            cache: 'no-store',
          });
          if (!response.ok || !response.body) {
            throw new Error(`事件流连接失败：${response.status}`);
          }
          sseHealthyRef.current = true;
          reconcileInFlightRuns();
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = '';
          while (!cancelled) {
            const { done, value } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true }).replace(/\r\n/g, '\n');
            let boundary = buffer.indexOf('\n\n');
            while (boundary >= 0) {
              const block = buffer.slice(0, boundary);
              buffer = buffer.slice(boundary + 2);
              const data = block
                .split('\n')
                .filter((line) => line.startsWith('data:'))
                .map((line) => line.slice(5).trim())
                .join('\n');
              if (data) {
                try {
                  handleRunEvent(JSON.parse(data));
                } catch {
                  // Ignore malformed events and keep the stream alive.
                }
              }
              boundary = buffer.indexOf('\n\n');
            }
          }
        } catch (streamError) {
          if (!cancelled && (streamError as Error).name !== 'AbortError') {
            // Fall back to frequent polling until the stream reconnects.
          }
        }
        sseHealthyRef.current = false;
        if (!cancelled) {
          await new Promise<void>((resolve) => {
            finishReconnect = resolve;
            reconnectTimer = window.setTimeout(resolve, 2000);
          });
        }
      }
    }

    connect();

    return () => {
      cancelled = true;
      sseHealthyRef.current = false;
      window.clearInterval(reconcileTimer);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      if (reconnectTimer) window.clearTimeout(reconnectTimer);
      if (activeController) activeController.abort();
      reconciliationController.abort();
      finishReconnect?.();
    };
  }, [authToken, activeRunIdRef, sseHealthyRef, timers]);

}
