// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { initialSnapshot, type LivePeer } from './live.ts';
import {
  blocksEditing,
  connectionView,
  OFFLINE_AFTER_MS,
  RECONNECTED_FOR_MS,
} from './liveConnection.ts';

const person = (user: string): LivePeer => ({
  peer: user,
  user,
  member: null,
  name: user,
  image: null,
  color: 0,
  state: {},
  kind: 'person',
  agent: null,
  onBehalfOf: null,
  activityAt: null,
});
const snap = (over: Partial<ReturnType<typeof initialSnapshot>>) => ({
  ...initialSnapshot(),
  ...over,
});

test('a socket that never worked stays quiet, connecting or denied', () => {
  assert.deepEqual(connectionView(snap({ status: 'connecting' }), 0), { kind: 'quiet' });
  assert.deepEqual(connectionView(snap({ status: 'reconnecting', offlineSince: null }), 0), {
    kind: 'quiet',
  });
  assert.deepEqual(connectionView(snap({ status: 'denied' }), 0), { kind: 'quiet' });
  assert.deepEqual(connectionView(snap({ status: 'idle' }), 0), { kind: 'quiet' });
});

test('open: EN VIVO counts people, two tabs of one person once, you included', () => {
  const s = snap({
    status: 'open',
    you: person('me'),
    peers: [person('a'), person('a'), person('b')],
  });
  assert.deepEqual(connectionView(s, 0), { kind: 'live', people: 3 });
  assert.deepEqual(connectionView(snap({ status: 'open' }), 0), { kind: 'live', people: 1 });
});

test('lost: RECONECTANDO with the attempt, then SIN CONEXIÓN at 30 s', () => {
  const lost = snap({ status: 'reconnecting', offlineSince: 1000, attempt: 2 });
  assert.deepEqual(connectionView(lost, 1000 + 5000), { kind: 'reconnecting', attempt: 2 });
  assert.deepEqual(connectionView(snap({ ...lost, attempt: 0 }), 2000), {
    kind: 'reconnecting',
    attempt: 1,
  });
  assert.deepEqual(connectionView(lost, 1000 + OFFLINE_AFTER_MS - 1), {
    kind: 'reconnecting',
    attempt: 2,
  });
  assert.deepEqual(connectionView(lost, 1000 + OFFLINE_AFTER_MS), { kind: 'offline' });
});

test('back: RECONECTADO for a few seconds, then EN VIVO again', () => {
  const back = snap({ status: 'open', you: person('me'), reconnectedAt: 5000 });
  assert.deepEqual(connectionView(back, 5000 + 1), { kind: 'reconnected', changes: null });
  const counted = snap({ ...back, missed: { count: 3, kinds: ['shots'], by: [], until: '' } });
  assert.deepEqual(connectionView(counted, 5000 + 1), { kind: 'reconnected', changes: 3 });
  assert.deepEqual(connectionView(back, 5000 + RECONNECTED_FOR_MS), { kind: 'live', people: 1 });
});

test('access removed while connected: YA NO TIENES ACCESO; never-opened denial is quiet', () => {
  assert.deepEqual(connectionView(snap({ status: 'denied', deniedAfterOpen: true }), 0), {
    kind: 'denied',
  });
});

test('editing is blocked only once offline for long or without access', () => {
  assert.equal(blocksEditing({ kind: 'offline' }), true);
  assert.equal(blocksEditing({ kind: 'denied' }), true);
  assert.equal(blocksEditing({ kind: 'reconnecting', attempt: 3 }), false);
  assert.equal(blocksEditing({ kind: 'live', people: 2 }), false);
});

test('«En vivo · n» counts people, not the agents that act for them', () => {
  const agent: LivePeer = { ...person('u-lucia'), peer: 'agent:1:s', kind: 'agent' };
  const view = connectionView(
    snap({ status: 'open', you: person('u-me'), peers: [person('u-ana'), agent] }),
    0,
  );
  assert.deepEqual(view, { kind: 'live', people: 2 });
});
