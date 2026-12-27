import assert from 'node:assert/strict';
import test from 'node:test';
import { followLiveEvents, readLiveEvents } from './liveEvents.ts';

function options() {
  return { url: '/events', token: 'fixture', signal: new AbortController().signal };
}

test('live feeds join split UTF-8 and CRLF, ignore heartbeats and recover after malformed JSON', async t => {
  const bytes = new TextEncoder().encode(
    ': heartbeat\r\n\r\ndata: invalid\n\nevent: banner\r\ndata: {}\r\n\r\ndata: {"text":\ndata: "任务完成"}\n\n',
  );
  t.mock.method(globalThis, 'fetch', async () => new Response(new ReadableStream({
    start(stream) {
      for (const byte of bytes) stream.enqueue(new Uint8Array([byte]));
      stream.close();
    },
  })));
  const received: unknown[] = [];
  await readLiveEvents({ ...options(), onEvent: (data, type) => received.push([type, data]) });
  assert.deepEqual(received, [['banner', {}], ['message', { text: '任务完成' }]]);
});

test('a missing heartbeat closes only the stale connection, leaving the subscription reusable', async t => {
  const subscription = options();
  t.mock.method(globalThis, 'fetch', async (_: string, init: RequestInit) => new Response(new ReadableStream({
    start(stream) {
      stream.enqueue(new TextEncoder().encode(': heartbeat\n\n'));
      init.signal!.addEventListener('abort', () => stream.error(init.signal!.reason), { once: true });
    },
  })));
  await assert.rejects(readLiveEvents({ ...subscription, onEvent: assert.fail }, 35), { name: 'AbortError' });
  assert.equal(subscription.signal.aborted, false);
});

test('a reconnect sends the updated cursor and unmounting stops further requests', async t => {
  const controller = new AbortController();
  let cursor = 0;
  const urls: string[] = [];
  t.mock.method(globalThis, 'fetch', async (url: string) => {
    urls.push(url);
    return new Response(`data: {"id":${urls.length}}\n\n`);
  });
  await followLiveEvents<{ id: number }>({
    ...options(), signal: controller.signal, url: () => `/events?after=${cursor}`,
    onEvent(value) {
      cursor = value.id;
      if (value.id === 2) controller.abort();
    },
  });
  assert.deepEqual(urls, ['/events?after=0', '/events?after=1']);
});
