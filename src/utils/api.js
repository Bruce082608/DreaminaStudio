import { backendFetch } from './desktopSession';

export const API_BASE_URL = (import.meta.env?.VITE_API_BASE_URL || '/api').replace(/\/$/, '');

const RETRYABLE_RESPONSE_STATUSES = new Set([408, 425, 500, 502, 503, 504]);

export const apiRequestPolicies = Object.freeze({
  createAgentRun: Object.freeze({
    requestLabel: '创建任务',
    timeoutMs: 20000,
    maxRetries: 2,
    retryDelayMs: 800,
  }),
  uploadAgentReference: Object.freeze({
    requestLabel: '上传参考图',
    timeoutMs: 120000,
    maxRetries: 2,
    retryDelayMs: 1000,
  }),
  agentRunStatus: Object.freeze({
    requestLabel: '查询任务状态',
    timeoutMs: 12000,
    maxRetries: 2,
    retryDelayMs: 500,
  }),
});

function formatApiErrorDetail(detail, status) {
  if (typeof detail === 'string' && detail.trim()) {
    return detail;
  }

  if (Array.isArray(detail)) {
    const messages = detail
      .map((item) => {
        if (typeof item === 'string') return item;
        if (!item || typeof item !== 'object') return null;
        const field = Array.isArray(item.loc) ? item.loc.at(-1) : null;
        return [field, item.msg].filter(Boolean).join(': ');
      })
      .filter(Boolean);
    if (messages.length) return messages.join('; ');
  }

  if (detail && typeof detail === 'object') {
    return detail.message || detail.error || `服务请求失败（HTTP ${status}）`;
  }

  return `服务请求失败（HTTP ${status}）`;
}

function normalizeRequestPolicy(requestPolicy = {}) {
  return {
    requestLabel: String(requestPolicy.requestLabel || '请求'),
    timeoutMs: Math.max(0, Number(requestPolicy.timeoutMs) || 0),
    maxRetries: Math.max(0, Math.floor(Number(requestPolicy.maxRetries) || 0)),
    retryDelayMs: Math.max(0, Number(requestPolicy.retryDelayMs) || 0),
  };
}

function createAttemptSignal(callerSignal, timeoutMs) {
  const controller = new AbortController();
  let timedOut = false;
  let timeoutId = null;

  const forwardAbort = () => controller.abort(callerSignal?.reason);
  if (callerSignal?.aborted) {
    forwardAbort();
  } else if (callerSignal) {
    callerSignal.addEventListener('abort', forwardAbort, { once: true });
  }

  if (timeoutMs > 0) {
    timeoutId = setTimeout(() => {
      timedOut = true;
      controller.abort();
    }, timeoutMs);
  }

  return {
    signal: controller.signal,
    didTimeOut: () => timedOut,
    cleanup: () => {
      if (timeoutId !== null) clearTimeout(timeoutId);
      callerSignal?.removeEventListener('abort', forwardAbort);
    },
  };
}

function createClientAbortError(requestLabel, cause) {
  const error = new Error(`${requestLabel}已取消。`);
  error.status = 0;
  error.code = 'REQUEST_ABORTED';
  error.cause = cause;
  return error;
}

function createConnectionError(requestLabel, timedOut, maxRetries, cause) {
  const retryMessage = maxRetries > 0 ? `，系统已自动重试 ${maxRetries} 次` : '';
  const error = new Error(
    timedOut
      ? `${requestLabel}超时${retryMessage}。当前网络连接不稳定，请检查网络后重试。`
      : `${requestLabel}失败${retryMessage}。当前网络连接不稳定，请检查网络后重试。`,
  );
  error.status = 0;
  error.code = timedOut ? 'REQUEST_TIMEOUT' : 'NETWORK_ERROR';
  error.cause = cause;
  error.attempts = maxRetries + 1;
  return error;
}

async function waitBeforeRetry(baseDelayMs, retryIndex, callerSignal, requestLabel, retryAfterMs = 0) {
  if (callerSignal?.aborted) throw createClientAbortError(requestLabel, callerSignal.reason);
  const delayMs = Math.max(baseDelayMs * (2 ** retryIndex), retryAfterMs);
  if (delayMs > 0) {
    await new Promise((resolve, reject) => {
      const abort = () => {
        clearTimeout(timer);
        reject(createClientAbortError(requestLabel, callerSignal.reason));
      };
      const timer = setTimeout(() => {
        callerSignal?.removeEventListener('abort', abort);
        resolve();
      }, delayMs);
      callerSignal?.addEventListener('abort', abort, { once: true });
    });
  }
  if (callerSignal?.aborted) {
    throw createClientAbortError(requestLabel, callerSignal.reason);
  }
}

export function retryAfterMilliseconds(value, now = Date.now()) {
  if (!value) return 0;
  const seconds = Number(value);
  if (Number.isFinite(seconds)) return Math.max(0, seconds * 1000);
  const date = Date.parse(value);
  return Number.isFinite(date) ? Math.max(0, date - now) : 0;
}

async function readResponseBody(response, kind, signal) {
  if (signal.aborted) throw new DOMException('Aborted', 'AbortError');
  let abort;
  const cancelled = new Promise((_, reject) => {
    abort = () => reject(new DOMException('Aborted', 'AbortError'));
    signal.addEventListener('abort', abort, { once: true });
  });
  try {
    return await Promise.race([response[kind](), cancelled]);
  } finally {
    signal.removeEventListener('abort', abort);
  }
}

async function fetchApiResponse(path, options = {}, bodyKind = 'json') {
  const {
    authToken,
    requestPolicy,
    signal: callerSignal,
    ...fetchOptions
  } = options;
  const policy = normalizeRequestPolicy(requestPolicy);
  const isFormData = typeof FormData !== 'undefined' && fetchOptions.body instanceof FormData;
  const headers = {
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...fetchOptions.headers,
  };

  if (authToken) {
    headers.Authorization = `Bearer ${authToken}`;
  }

  for (let attempt = 0; attempt <= policy.maxRetries; attempt += 1) {
    const attemptSignal = createAttemptSignal(callerSignal, policy.timeoutMs);
    try {
      const response = await backendFetch(`${API_BASE_URL}${path}`, {
        ...fetchOptions,
        headers,
        signal: attemptSignal.signal,
      });
      if (!response.ok) {
        const errorBody = await readResponseBody(response, 'json', attemptSignal.signal).catch((cause) => {
          if (attemptSignal.signal.aborted) throw cause;
          return null;
        });
        const error = new Error(formatApiErrorDetail(errorBody?.detail, response.status));
        error.status = response.status;
        error.headers = response.headers;
        if (response.status === 409) {
          const requiredCredits = Number(response.headers.get('X-Required-Credits'));
          if (Number.isSafeInteger(requiredCredits) && requiredCredits > 0) error.requiredCredits = requiredCredits;
        }
        error.mfaRequired = response.headers.get('X-MFA-Required') || '';
        error.attempts = attempt + 1;
        error.retryAfterMs = retryAfterMilliseconds(response.headers.get('Retry-After'));
        error.hasRetryAfter = response.headers.has('Retry-After');
        throw error;
      }
      return response.status === 204 || String(fetchOptions.method || '').toUpperCase() === 'HEAD'
        ? null : await readResponseBody(response, bodyKind, attemptSignal.signal);
    } catch (cause) {
      const timedOut = attemptSignal.didTimeOut();
      attemptSignal.cleanup();
      if (callerSignal?.aborted) {
        throw createClientAbortError(policy.requestLabel, cause);
      }
      const retryable = !cause.status || RETRYABLE_RESPONSE_STATUSES.has(cause.status)
        || (cause.status === 429 && cause.hasRetryAfter);
      if (attempt < policy.maxRetries && retryable) {
        await waitBeforeRetry(policy.retryDelayMs, attempt, callerSignal, policy.requestLabel, cause.retryAfterMs);
        continue;
      }
      if (cause.status) throw cause;
      throw createConnectionError(
        policy.requestLabel,
        timedOut,
        policy.maxRetries,
        cause,
      );
    } finally {
      attemptSignal.cleanup();
    }
  }

  throw new Error('请求未完成。');
}

export async function apiRequest(path, options = {}) {
  return fetchApiResponse(path, options, 'json');
}

export async function apiBlobRequest(path, options = {}) {
  return fetchApiResponse(path, options, 'blob');
}
