// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError, createApi } from './api.ts';
import { type PageVisibility, type PageWindow, pollWhileVisible, sessionGone } from './bellPoll.ts';

class FakePage implements PageVisibility {
  visibilityState: DocumentVisibilityState = 'visible';
  readonly listeners = new Set<() => void>();
  addEventListener(_: 'visibilitychange', l: () => void) {
    this.listeners.add(l);
  }
  removeEventListener(_: 'visibilitychange', l: () => void) {
    this.listeners.delete(l);
  }
  set(state: DocumentVisibilityState) {
    this.visibilityState = state;
    for (const l of this.listeners) l();
  }
}

class FakeWindow implements PageWindow {
  readonly timers = new Map<number, () => void>();
  readonly focus = new Set<() => void>();
  private next = 1;
  addEventListener(_: 'focus', l: () => void) {
    this.focus.add(l);
  }
  removeEventListener(_: 'focus', l: () => void) {
    this.focus.delete(l);
  }
  setInterval(handler: () => void) {
    const id = this.next++;
    this.timers.set(id, handler);
    return id;
  }
  clearInterval(id: unknown) {
    this.timers.delete(id as number);
  }
  /** One minute goes by: every live interval fires once. */
  tick() {
    for (const h of this.timers.values()) h();
  }
}

function setup(state: DocumentVisibilityState = 'visible') {
  const page = new FakePage();
  page.visibilityState = state;
  const win = new FakeWindow();
  let calls = 0;
  const stop = pollWhileVisible(() => calls++, page, win, 60_000);
  return { page, win, stop, calls: () => calls };
}

test('a visible page polls once a minute', () => {
  const { win, calls } = setup();
  win.tick();
  win.tick();
  assert.equal(calls(), 2);
});

test('a hidden page does not poll, and catches up once when it comes back', () => {
  const { page, win, calls } = setup();
  page.set('hidden');
  win.tick();
  win.tick();
  assert.equal(calls(), 0);
  page.set('visible');
  assert.equal(calls(), 1);
  win.tick();
  assert.equal(calls(), 2);
  assert.equal(win.timers.size, 1, 'coming back never stacks a second interval');
});

test('a page that opens in the background waits until it is shown', () => {
  const { page, win, calls } = setup('hidden');
  win.tick();
  assert.equal(calls(), 0);
  page.set('visible');
  win.tick();
  assert.equal(calls(), 2);
});

test('focus refreshes a visible page only', () => {
  const { page, win, calls } = setup();
  for (const f of win.focus) f();
  assert.equal(calls(), 1);
  page.set('hidden');
  for (const f of win.focus) f();
  assert.equal(calls(), 1);
});

test('stopping removes the timer and every listener', () => {
  const { page, win, stop, calls } = setup();
  stop();
  win.tick();
  page.set('hidden');
  page.set('visible');
  assert.equal(calls(), 0);
  assert.equal(win.timers.size, 0);
  assert.equal(page.listeners.size, 0);
  assert.equal(win.focus.size, 0);
});

test('only a 401 means the session is gone', () => {
  assert.equal(sessionGone(new ApiError({ status: 401 })), true);
  for (const status of [0, 403, 404, 429, 500, 503]) {
    assert.equal(sessionGone(new ApiError({ status })), false, `status ${status}`);
  }
  assert.equal(sessionGone(new Error('boom')), false);
});

test('the api\'s real answer to an expired session counts as gone', async () => {
  // What /api/v1/notifications/unread-count answers pro today for a dead session cookie.
  const api = createApi({
    base: '/api',
    fetch: async () =>
      new Response(JSON.stringify({ detail: 'invalid or expired session' }), {
        status: 401,
        headers: { 'content-type': 'application/json' },
      }),
  });
  await assert.rejects(api.unreadCount(), (error: unknown) => sessionGone(error));
});
