import assert from 'node:assert/strict';
import test from 'node:test';
import { createBlobCache } from './mediaCache.js';

test('LRU evicts old bytes and never retains oversized files',async()=>{
  const cache=createBlobCache(10,3); let calls=0;
  const load=(key,size)=>cache.get(key,()=>{calls++;return new Blob(['x'.repeat(size)]);});
  await load('a',4); await load('b',4); await load('a',4); await load('c',4);
  assert.equal(calls,3); assert.equal(cache.stats().bytes,8);
  await load('b',4); assert.equal(calls,4);
  await load('large',50); assert.ok(cache.stats().bytes<=10);
});
test('pending requests deduplicate and clearing prevents late repopulation',async()=>{
  const cache=createBlobCache(); let resolve;
  const pending=cache.get('a',()=>new Promise((done)=>{resolve=done;}));
  assert.equal(cache.get('a',()=>{throw new Error('duplicated');}),pending);
  await Promise.resolve(); cache.clear(); resolve(new Blob(['data'])); await pending;
  assert.deepEqual(cache.stats(),{bytes:0,entries:0});
  await assert.rejects(cache.get('failure',()=>{throw new Error('network');}),/network/);
  assert.equal((await cache.get('failure',()=>new Blob(['retry']))).size,5);
});
