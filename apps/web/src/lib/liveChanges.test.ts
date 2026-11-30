// SPDX-License-Identifier: AGPL-3.0-or-later
// «RECONECTADO · N CAMBIOS NUEVOS» (DESIGN.md §6f · E75): after a reconnection the client asks the
// server what OTHER people changed while it was away, in the SERVER's clock, with a fake clock and
// a fake fetch.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { ProjectChanges } from './collab.ts';
import { LiveClient, type ResyncReason } from './live.ts';
import { connectionView } from './liveConnection.ts';
import { pickRefreshers } from './liveMap.ts';
import { FakeClock, FakeSocket, you } from './liveTestKit.ts';

const SERVER_NOW = 1_800_000_000_000;

function setup(fetchChanges?: (since: string) => Promise<ProjectChanges>) {
  const clock = new FakeClock();
  const sockets: FakeSocket[] = [];
  const client = new LiveClient({
    url: 'ws://x/api/v1/projects/p/live',
    clock,
    random: () => 1,
    fetchChanges,
    socket: (url) => {
      const s = new FakeSocket(url);
      sockets.push(s);
      return s;
    },
  });
  const last = () => sockets[sockets.length - 1] as FakeSocket;
  // the server's clock runs 2 hours ahead of ours: `since` must be in ITS time
  const serverTime = () => SERVER_NOW + (clock.now() - 1_000_000);
  const hello = (withClock = true) => {
    last().open();
    last().serve({
      type: 'hello',
      you: you(),
      peers: [],
      heartbeat_s: 25,
      ...(withClock ? { t: serverTime() } : {}),
    });
  };
  /** Down for `ms`, then back (the retry fires on its own backoff). */
  const outage = (ms: number) => {
    last().drop();
    clock.advance(ms);
    hello();
  };
  return { clock, client, sockets, last, hello, outage, serverTime };
}

const answer = (over: Partial<ProjectChanges> = {}): ProjectChanges => ({
  count: 3,
  kinds: ['shots', 'comments'],
  by: [{ member_id: 'm1', name: 'Iker' }],
  until: '2026-11-24T10:00:00Z',
  ...over,
});
const flush = () => new Promise((r) => setImmediate(r));

test('on reconnect it asks since the last frame seen, in the server clock', async () => {
  const asked: string[] = [];
  const { client, clock, last, hello, serverTime } = setup(async (since) => {
    asked.push(since);
    return answer();
  });
  client.retain();
  hello();
  clock.advance(10_000);
  last().serve({ type: 'ping', t: serverTime() }); // the last frame before the loss
  const lastFrame = serverTime();
  last().drop();
  clock.advance(5_000);
  hello();
  await flush();
  assert.deepEqual(asked, [new Date(lastFrame).toISOString()]);
  assert.equal(client.getSnapshot().missed?.count, 3);
});

test('an event received counts as the last frame seen', async () => {
  const asked: string[] = [];
  const { client, clock, last, hello, serverTime } = setup(async (since) => {
    asked.push(since);
    return answer({ count: 0, kinds: [] });
  });
  client.retain();
  hello();
  clock.advance(7_000);
  last().serve({ type: 'event', id: 'e', kind: 'shots', ids: null, by: 'x', via: 'web' });
  const lastFrame = serverTime();
  last().drop();
  clock.advance(1_000);
  hello();
  await flush();
  assert.deepEqual(asked, [new Date(lastFrame).toISOString()]);
});

test('the first hello asks nothing, and the badge counts what the server said', async () => {
  let calls = 0;
  const { client, clock, hello, outage } = setup(async () => {
    calls += 1;
    return answer({ count: 3 });
  });
  const hearing: (ProjectChanges | null)[] = [];
  client.onMissed((m) => hearing.push(m));
  client.retain();
  hello();
  assert.equal(calls, 0);
  outage(2_000);
  const before = client.getSnapshot();
  assert.equal(connectionView(before, clock.now()).kind, 'reconnected');
  assert.deepEqual(connectionView(before, clock.now()), { kind: 'reconnected', changes: null });
  await flush();
  assert.equal(calls, 1);
  const snap = client.getSnapshot();
  assert.deepEqual(connectionView(snap, clock.now()), { kind: 'reconnected', changes: 3 });
  assert.equal(snap.reconnectedAt, clock.now(), 'the RECONECTADO window restarts with the number');
  assert.deepEqual(
    hearing.map((m) => m?.count),
    [3],
  );
});

test('zero changes: plain RECONECTADO and a count of 0 for the page', async () => {
  const { client, clock, hello, outage } = setup(async () => answer({ count: 0, kinds: [] }));
  const hearing: (ProjectChanges | null)[] = [];
  client.onMissed((m) => hearing.push(m));
  client.retain();
  hello();
  outage(1_000);
  await flush();
  assert.deepEqual(connectionView(client.getSnapshot(), clock.now()), {
    kind: 'reconnected',
    changes: 0,
  });
  assert.equal(hearing[0]?.count, 0);
});

test('the kinds drive the refresh: only the islands that show them', async () => {
  const { client, hello, outage } = setup(async () => answer({ kinds: ['comments'] }));
  const ran: string[] = [];
  client.registerRefresher(['shotsTable'], () => void ran.push('table'));
  client.registerRefresher(['comments'], () => void ran.push('comments'));
  let kinds: string[] = [];
  client.onMissed((m) => {
    kinds = m?.kinds ?? [];
  });
  client.retain();
  hello();
  outage(1_000);
  await flush();
  assert.equal(await client.refreshInPlace(kinds), true);
  assert.deepEqual(ran, ['comments']);
  // a kind nobody shows still means a reload, as with live events
  assert.equal(pickRefreshers(['project'], [{ areas: ['comments' as const] }]), null);
});

test('resync handlers still run at hello, with the reason', async () => {
  const { client, hello, outage, last } = setup(async () => answer());
  const reasons: ResyncReason[] = [];
  client.onResync((r) => reasons.push(r));
  client.retain();
  hello();
  outage(1_000);
  last().serve({ type: 'resync' });
  await flush();
  assert.deepEqual(reasons, ['reconnect', 'server']);
});

test("an error is silent: the page hears null and keeps today's behaviour", async () => {
  const { client, clock, hello, outage } = setup(async () => {
    throw new Error('boom');
  });
  const hearing: (ProjectChanges | null)[] = [];
  client.onMissed((m) => hearing.push(m));
  client.retain();
  hello();
  outage(1_000);
  await flush();
  assert.deepEqual(hearing, [null]);
  assert.equal(client.getSnapshot().missed, null);
  assert.deepEqual(connectionView(client.getSnapshot(), clock.now()), {
    kind: 'reconnected',
    changes: null,
  });
});

test('a nonsense answer or a fetch that throws at once is the same silent fallback', async () => {
  const bad = setup((async () => ({ count: 'many' })) as never);
  const heard: unknown[] = [];
  bad.client.onMissed((m) => heard.push(m));
  bad.client.retain();
  bad.hello();
  bad.outage(1_000);
  await flush();
  const thrower = setup(() => {
    throw new Error('sync');
  });
  thrower.client.onMissed((m) => heard.push(m));
  thrower.client.retain();
  thrower.hello();
  thrower.outage(1_000);
  assert.deepEqual(heard, [null, null]);
});

test('without a fetcher, or without a server clock, there is nothing to ask: null at once', () => {
  const none = setup();
  const heard: unknown[] = [];
  none.client.onMissed((m) => heard.push(m));
  none.client.retain();
  none.hello();
  none.outage(1_000);
  let asked = 0;
  const old = setup(async () => {
    asked += 1;
    return answer();
  });
  old.client.onMissed((m) => heard.push(m));
  old.client.retain();
  old.hello(false); // an older server: no `t`
  old.last().drop();
  old.clock.advance(1_000);
  old.hello(false);
  assert.deepEqual(heard, [null, null]);
  assert.equal(asked, 0);
});

test('a second loss before the answer keeps the first gap and drops the stale answer', async () => {
  const asked: { since: string; resolve: (c: ProjectChanges) => void }[] = [];
  const { client, clock, last, hello, serverTime } = setup(
    (since) =>
      new Promise<ProjectChanges>((resolve) => {
        asked.push({ since, resolve });
      }),
  );
  const heard: (number | undefined)[] = [];
  client.onMissed((m) => heard.push(m?.count));
  client.retain();
  hello();
  const firstGapStart = serverTime();
  last().drop();
  clock.advance(1_000);
  hello(); // first reconnection: asks...
  last().drop(); // ...and the socket drops again before the answer
  clock.advance(2_000);
  hello();
  assert.equal(asked.length, 2);
  assert.equal(asked[0]?.since, new Date(firstGapStart).toISOString());
  assert.equal(asked[1]?.since, new Date(firstGapStart).toISOString(), 'still from the first loss');
  asked[0]?.resolve(answer({ count: 1 })); // too late: ignored
  await flush();
  assert.deepEqual(heard, []);
  asked[1]?.resolve(answer({ count: 5 }));
  await flush();
  assert.deepEqual(heard, [5]);
  assert.equal(client.getSnapshot().missed?.count, 5);
});

test('a shutdown while the answer is on its way drops it', async () => {
  let resolve: (c: ProjectChanges) => void = () => {};
  const { client, clock, last, hello } = setup(
    () =>
      new Promise<ProjectChanges>((r) => {
        resolve = r;
      }),
  );
  const heard: unknown[] = [];
  client.onMissed((m) => heard.push(m));
  const release = client.retain();
  hello();
  last().drop();
  clock.advance(1_000);
  hello();
  release();
  clock.advance(1_500); // the beat before it closes
  resolve(answer());
  await flush();
  assert.deepEqual(heard, []);
  assert.equal(client.getSnapshot().missed, null);
});
