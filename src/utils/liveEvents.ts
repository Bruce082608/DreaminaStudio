import { backendFetch } from './desktopSession';

// The API sends a comment at least every 15 s. A proxy can keep an old
// socket open after a service restart, in which case fetch never rejects.
const IDLE_LIMIT = 45_000;
const RETRY_DELAY = 2_000;

type StreamOptions<T> = {
  url: string | (() => string);
  token: string;
  signal: AbortSignal;
  onEvent: (value: T, event: string) => void;
  onOpen?: () => void;
  onDisconnect?: (error?: unknown) => void;
  onUnauthorized?: () => void;
};

function dispatch<T>(block: string, deliver: StreamOptions<T>['onEvent']) {
  let event = 'message';
  const data: string[] = [];
  for (const line of block.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim();
    if (line.startsWith('data:')) data.push(line.slice(5).trimStart());
  }
  if (!data.length) return;
  let value: T;
  try {
    value = JSON.parse(data.join('\n'));
  } catch {
    return; // Ignore a malformed record without losing subsequent events.
  }
  deliver(value, event);
}

export async function readLiveEvents<T>(options: StreamOptions<T>, idleLimit = IDLE_LIMIT) {
  const { signal, token, url, onOpen, onEvent, onUnauthorized } = options;
  if (signal.aborted) return;
  const connection = new AbortController();
  let lastReceived = Date.now();
  let watchdog: ReturnType<typeof setTimeout> | undefined;
  const interrupt = () => connection.abort();
  function received() {
    lastReceived = Date.now();
    clearTimeout(watchdog);
    watchdog = setTimeout(interrupt, idleLimit);
  }
  function onVisible() {
    if (!document.hidden && Date.now() - lastReceived >= idleLimit) interrupt();
  }
  signal.addEventListener('abort', interrupt, { once: true });
  if (typeof window !== 'undefined') {
    window.addEventListener('online', interrupt);
    document.addEventListener('visibilitychange', onVisible);
  }
  received();
  try {
    const response = await backendFetch(typeof url === 'function' ? url() : url, {
      headers: { Authorization: `Bearer ${token}` }, cache: 'no-store', signal: connection.signal,
    });
    if (signal.aborted) return;
    if (response.status === 401 || response.status === 403) onUnauthorized?.();
    if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`);
    onOpen?.();
    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (!connection.signal.aborted) {
      const { done, value } = await reader.read();
      if (done || connection.signal.aborted) break;
      received();
      // Normalise CRLF after joining chunks: the CR and LF may arrive separately.
      buffer = (buffer + decoder.decode(value, { stream: true })).replace(/\r\n/g, '\n');
      let boundary = buffer.indexOf('\n\n');
      while (boundary >= 0 && !connection.signal.aborted) {
        dispatch(buffer.slice(0, boundary), onEvent);
        buffer = buffer.slice(boundary + 2);
        boundary = buffer.indexOf('\n\n');
      }
    }
  } finally {
    clearTimeout(watchdog);
    interrupt();
    signal.removeEventListener('abort', interrupt);
    if (typeof window !== 'undefined') {
      window.removeEventListener('online', interrupt);
      document.removeEventListener('visibilitychange', onVisible);
    }
  }
}

export async function followLiveEvents<T>(options: StreamOptions<T>) {
  const { signal, onDisconnect } = options;
  while (!signal.aborted) {
    let failure: unknown;
    try {
      await readLiveEvents(options);
    } catch (error) {
      failure = error;
    }
    if (signal.aborted) return;
    onDisconnect?.(failure);
    await new Promise<void>((resolve) => {
      function finish() {
        clearTimeout(timer);
        signal.removeEventListener('abort', finish);
        resolve();
      }
      const timer = setTimeout(finish, RETRY_DELAY);
      signal.addEventListener('abort', finish, { once: true });
    });
  }
}
