import assert from 'node:assert/strict';
import test from 'node:test';
import { agentSessionIdentity } from './localAgent.js';
import { siteReceiver } from './localAgentSite.js';

test('a normal login refresh keeps a grant, but a changed account, version or opaque token does not', () => {
  const identity = (email, tv, nonce) => agentSessionIdentity(Buffer.from(JSON.stringify({ email, tv, nonce })).toString('base64url') + '.sig');
  const initial = identity('user@example.com', 0, 'first');
  assert.equal(identity('user@example.com', 0, 'next'), initial);
  assert.notEqual(identity('user@example.com', 1, 'next'), initial);
  assert.notEqual(identity('other@example.com', 0, 'next'), initial);
  assert.notEqual(agentSessionIdentity(null), initial);
  assert.notEqual(agentSessionIdentity('unknown'), agentSessionIdentity('other'));
});

test('dropped claims, duplicate events and lost confirmations execute a write only once', async () => {
  const attempts = new Map();
  let writes = 0;
  const receive = siteReceiver({
    signal: new AbortController().signal, wait: async () => {},
    invoke: async () => ({ saved: ++writes }),
    send: async (method, packet) => {
      if (!attempts.has(method)) {
        attempts.set(method, structuredClone(packet));
        throw Object.assign(new Error('network disconnected'), { status: method === 'siteClaim' ? 0 : 503 });
      }
      assert.deepEqual(packet, attempts.get(method));
      return { claim: packet.claim, deadline: Date.now() + 60000 };
    },
  });
  const request = { turn: 'turn', id: 'id', claimRequired: true };
  await Promise.all([receive(request), receive(request)]);
  await receive(request);
  assert.equal(writes, 1);
  assert.deepEqual(attempts.get('siteResult'), { ...attempts.get('siteClaim'), result: { saved: 1 } });
});

test('rejects mismatched or expired claims and cancels delivery on revocation', async () => {
  let writes = 0;
  const controller = new AbortController();
  const request = { turn: 'turn', id: 'id', claimRequired: true };
  const invoke = async () => { writes++; };
  const receiver = (send) => siteReceiver({ signal: controller.signal, invoke, send });
  await assert.rejects(receiver(async () => ({ claim: 'wrong' }))(request), /接收确认无效/);
  await receiver(async (method, packet) => {
    if (method === 'siteClaim') return { claim: packet.claim, deadline: Date.now() - 100 };
    assert.match(packet.error, /未执行/);
  })(request);
  await receiver(async (method, packet) => {
    controller.abort();
    return { claim: packet.claim, deadline: Date.now() + 60000 };
  })(request);
  assert.equal(writes, 0);
});

test('a longer disconnect retains the original result until the bridge confirms it', async (t) => {
  t.mock.timers.enable({ apis: ['Date'], now: 100000 });
  const results = [];
  let invoked = 0;
  const receive = siteReceiver({
    signal: new AbortController().signal,
    wait: async (ms) => t.mock.timers.tick(ms),
    invoke: async () => ({ value: ++invoked }),
    send: async (method, packet) => {
      if (method === 'siteClaim') return { claim: packet.claim, deadline: 160000 };
      results.push(packet.result.value);
      if (Date.now() < 120000) throw Object.assign(new Error('offline'), { status: 0 });
      return {};
    },
  });
  await receive({ turn: 'current', id: 'read', claimRequired: true });
  assert.equal(invoked, 1);
  assert.deepEqual(results, [1, 1, 1, 1, 1, 1]);
});
