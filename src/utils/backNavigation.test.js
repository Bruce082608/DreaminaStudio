import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';

import { closeOpenOverlay, handleBackPress, registerBackHandler, runBackHandlers } from './backNavigation.js';

let cleanups = [];
let overlays = [];

function on(layer, name, log, consumes = true) {
  cleanups.push(registerBackHandler(() => {
    log.push(name);
    return consumes;
  }, { layer }));
}

function overlay({ tagName = 'DIV', inert = false, width = 300 } = {}) {
  const element = {
    tagName,
    events: [],
    closed: false,
    closest: () => (inert ? {} : null),
    contains: () => false,
    getBoundingClientRect: () => ({ width, height: width }),
    dispatchEvent(event) {
      element.events.push(event.type);
      return !event.defaultPrevented;
    },
    close() { element.closed = true; },
  };
  return element;
}

beforeEach(() => {
  cleanups = [];
  overlays = [];
  globalThis.document = { activeElement: null, querySelectorAll: () => overlays };
  globalThis.window = { getComputedStyle: () => ({ display: 'block', visibility: 'visible' }) };
  globalThis.KeyboardEvent = class { constructor(type, init) { this.type = `${type}:${init.key}`; } };
});

afterEach(() => {
  cleanups.forEach((cleanup) => cleanup());
  closeOpenOverlay();
  delete globalThis.document;
  delete globalThis.window;
  delete globalThis.KeyboardEvent;
});

test('a page handler registered after an overlay still runs after it', async () => {
  const log = [];
  on('overlay', 'preview', log);
  on('page', 'page', log);
  assert.equal(await handleBackPress(), true);
  assert.deepEqual(log, ['preview']);
});

test('the layers below overlays run from the innermost out', async () => {
  const log = [];
  for (const layer of ['page', 'view', 'drawer', 'drawer-view']) on(layer, layer, log, false);
  assert.equal(await handleBackPress(), false);
  assert.deepEqual(log, ['drawer-view', 'drawer', 'view', 'page']);
});

test('an open menu takes the press with Escape before any page step', async () => {
  const log = [];
  on('page', 'page', log);
  const menu = overlay();
  overlays = [menu];
  assert.equal(await handleBackPress(), true);
  assert.deepEqual(menu.events, ['keydown:Escape']);
  assert.deepEqual(log, []);
});

test('closing and hidden overlays do not take the press', async () => {
  const log = [];
  on('page', 'page', log);
  overlays = [overlay({ inert: true }), overlay({ width: 0 })];
  assert.equal(await handleBackPress(), true);
  assert.deepEqual(log, ['page']);
});

test('a modal dialog gets the cancel event it would get from Escape', () => {
  const dialog = overlay({ tagName: 'DIALOG' });
  overlays = [dialog];
  assert.equal(closeOpenOverlay(), true);
  assert.deepEqual(dialog.events, ['cancel']);
  assert.equal(dialog.closed, true);
});

test('an overlay that ignores Escape does not swallow the next press', async () => {
  const log = [];
  on('page', 'page', log);
  overlays = [overlay()];
  assert.equal(await handleBackPress(), true);
  assert.equal(await handleBackPress(), true);
  assert.deepEqual(log, ['page']);
});

test('a failing handler passes the press on', async () => {
  const log = [];
  on('drawer', 'below', log);
  cleanups.push(registerBackHandler(() => { throw new Error('broken'); }, { layer: 'drawer' }));
  assert.equal(await runBackHandlers('drawer'), true);
  assert.deepEqual(log, ['below']);
});
