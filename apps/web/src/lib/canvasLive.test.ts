// SPDX-License-Identifier: AGPL-3.0-or-later
// The canvas listens to the live socket: another actor's change refreshes the board once per
// burst, your own edits and unrelated kinds do not, and the audit-trail stream stands down while
// the socket is open.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { CanvasEvent } from '@lightwake/canvas-ui';
import { createCanvasApi } from './canvasApi.ts';
import { LiveClient } from './live.ts';
import { FakeClock, FakeSocket, you } from './liveTestKit.ts';

class FakeSource {
  static last: FakeSource | null = null;
  listeners = new Map<string, (e: MessageEvent<string>) => void>();
  closed = false;
  readonly url: string;
  constructor(url: string) {
    this.url = url;
    FakeSource.last = this;
  }
  addEventListener(name: string, fn: (e: MessageEvent<string>) => void) {
    this.listeners.set(name, fn);
  }
  close() {
    this.closed = true;
  }
  emit(action: string) {
    this.listeners.get('change')?.({ data: JSON.stringify({ action }) } as MessageEvent<string>);
  }
}

const wait = (ms: number) => new Promise((r) => setTimeout(r, ms));
const okFetch = (async () =>
  new Response('[]', { headers: { 'content-type': 'application/json' } })) as typeof fetch;

function setup(open = true) {
  const sockets: FakeSocket[] = [];
  const live = new LiveClient({
    url: 'ws://x',
    clock: new FakeClock(),
    socket: (url) => {
      const s = new FakeSocket(url);
      sockets.push(s);
      return s;
    },
  });
  live.retain();
  const socket = sockets[0] as FakeSocket;
  if (open) {
    socket.open();
    socket.serve({ type: 'hello', you: you(), peers: [], heartbeat_s: 25 });
  }
  const api = createCanvasApi('p', {
    fetch: okFetch,
    EventSourceImpl: FakeSource as unknown as typeof EventSource,
    debounceMs: 10,
    live,
  });
  const heard: CanvasEvent[] = [];
  const off = api.subscribe((e) => heard.push(e));
  const event = (kind: string, by = 'u2', via = 'web') =>
    socket.serve({ type: 'event', id: kind, kind, ids: null, by, via });
  return { socket, heard, event, off, live };
}

test('a change by another person refreshes the canvas, once for a burst', async () => {
  const { heard, event, off } = setup();
  for (let n = 0; n < 20; n += 1) event('shots');
  event('canvas');
  await wait(60);
  assert.equal(heard.filter((e) => e.type === 'canvas_changed').length, 1);
  off();
});

test('kinds the board does not draw are ignored', async () => {
  const { heard, event, off } = setup();
  event('exports');
  event('generations');
  event('share');
  await wait(60);
  assert.equal(heard.filter((e) => e.type === 'canvas_changed').length, 0);
  off();
});

test('your own writes refresh the board too (a drop, a card of a proposal, a second tab)', async () => {
  const { heard, event, off } = setup();
  event('shots', 'u1', 'web'); // me, from outside the canvas
  await wait(60);
  assert.equal(heard.filter((e) => e.type === 'canvas_changed').length, 1);
  event('canvas', 'u1', 'mcp'); // Claude acting under my account
  await wait(60);
  assert.equal(heard.filter((e) => e.type === 'canvas_changed').length, 2);
  off();
});

test('a reconnection refreshes the board: events may have been missed', async () => {
  const { socket, heard, off } = setup();
  socket.serve({ type: 'resync' });
  await wait(20);
  assert.ok(heard.some((e) => e.type === 'canvas_changed'));
  off();
});

test('the audit stream does not refresh the canvas while the socket is open', async () => {
  const { heard, off } = setup(true);
  FakeSource.last?.emit('shots.upserted');
  await wait(60);
  assert.equal(heard.filter((e) => e.type === 'canvas_changed').length, 0);
  off();
});

test('without an open socket the audit stream still refreshes the canvas', async () => {
  const { heard, off } = setup(false);
  FakeSource.last?.emit('shots.upserted');
  await wait(60);
  assert.equal(heard.filter((e) => e.type === 'canvas_changed').length, 1);
  off();
});

test('unsubscribing stops listening to both', async () => {
  const { heard, event, off } = setup();
  off();
  event('canvas');
  await wait(60);
  assert.equal(heard.length, 0);
  assert.equal(FakeSource.last?.closed, true);
});
