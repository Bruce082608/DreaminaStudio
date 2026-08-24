import assert from 'node:assert/strict';
import test from 'node:test';
import { apiRequest, apiRequestPolicies } from './api.js';

function jsonResponse(body, status = 200) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

test('task creation retries with the same idempotency key', async (context) => {
  const originalFetch = globalThis.fetch;
  const receivedKeys = [];
  let attempts = 0;
  context.after(() => {
    globalThis.fetch = originalFetch;
  });

  globalThis.fetch = async (_url, options) => {
    attempts += 1;
    receivedKeys.push(options.headers['Idempotency-Key']);
    if (attempts < 3) throw new TypeError('Failed to fetch');
    return jsonResponse({ id: 'agent-test' });
  };

  const result = await apiRequest('/agent/runs', {
    method: 'POST',
    headers: { 'Idempotency-Key': 'stable-key' },
    body: JSON.stringify({ idea: 'test' }),
    requestPolicy: {
      ...apiRequestPolicies.createAgentRun,
      timeoutMs: 50,
      retryDelayMs: 0,
    },
  });

  assert.equal(result.id, 'agent-test');
  assert.equal(attempts, 3);
  assert.deepEqual(receivedKeys, ['stable-key', 'stable-key', 'stable-key']);
});

test('request timeout retries finitely and returns a Chinese error', async (context) => {
  const originalFetch = globalThis.fetch;
  let attempts = 0;
  context.after(() => {
    globalThis.fetch = originalFetch;
  });

  globalThis.fetch = (_url, options) => {
    attempts += 1;
    return new Promise((_resolve, reject) => {
      options.signal.addEventListener('abort', () => {
        const error = new Error('aborted');
        error.name = 'AbortError';
        reject(error);
      }, { once: true });
    });
  };

  await assert.rejects(
    apiRequest('/agent/runs/agent-test', {
      requestPolicy: {
        ...apiRequestPolicies.agentRunStatus,
        timeoutMs: 5,
        maxRetries: 1,
        retryDelayMs: 0,
      },
    }),
    (error) => {
      assert.equal(error.status, 0);
      assert.equal(error.code, 'REQUEST_TIMEOUT');
      assert.match(error.message, /查询任务状态超时/);
      assert.match(error.message, /已自动重试 1 次/);
      return true;
    },
  );
  assert.equal(attempts, 2);
});

test('network failures do not expose the browser Failed to fetch message', async (context) => {
  const originalFetch = globalThis.fetch;
  let attempts = 0;
  context.after(() => {
    globalThis.fetch = originalFetch;
  });

  globalThis.fetch = async () => {
    attempts += 1;
    throw new TypeError('Failed to fetch');
  };

  await assert.rejects(
    apiRequest('/agent/uploads', {
      method: 'POST',
      requestPolicy: {
        ...apiRequestPolicies.uploadAgentReference,
        maxRetries: 1,
        retryDelayMs: 0,
      },
    }),
    (error) => {
      assert.equal(error.status, 0);
      assert.equal(error.code, 'NETWORK_ERROR');
      assert.match(error.message, /上传参考图失败/);
      assert.doesNotMatch(error.message, /Failed to fetch/);
      return true;
    },
  );
  assert.equal(attempts, 2);
});

test('retryable HTTP failures are retried before succeeding', async (context) => {
  const originalFetch = globalThis.fetch;
  let attempts = 0;
  context.after(() => {
    globalThis.fetch = originalFetch;
  });

  globalThis.fetch = async () => {
    attempts += 1;
    if (attempts === 1) return jsonResponse({ detail: '服务暂时不可用' }, 503);
    return jsonResponse({ status: 'generating' });
  };

  const result = await apiRequest('/agent/runs/agent-test', {
    requestPolicy: {
      ...apiRequestPolicies.agentRunStatus,
      retryDelayMs: 0,
    },
  });

  assert.equal(result.status, 'generating');
  assert.equal(attempts, 2);
});

test('business errors are not retried and keep the backend message', async (context) => {
  const originalFetch = globalThis.fetch;
  let attempts = 0;
  context.after(() => {
    globalThis.fetch = originalFetch;
  });

  globalThis.fetch = async () => {
    attempts += 1;
    return jsonResponse({ detail: '积分不足' }, 400);
  };

  await assert.rejects(
    apiRequest('/agent/runs', {
      method: 'POST',
      requestPolicy: {
        ...apiRequestPolicies.createAgentRun,
        retryDelayMs: 0,
      },
    }),
    (error) => {
      assert.equal(error.status, 400);
      assert.equal(error.message, '积分不足');
      return true;
    },
  );
  assert.equal(attempts, 1);
});
