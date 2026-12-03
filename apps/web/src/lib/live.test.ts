// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { LiveClient, type LiveEvent, liveUrl, PRESENCE_INTERVAL_MS } from './live.ts';
import { FakeClock, FakeSocket, other, you } from './liveTestKit.ts';

function setup() {
  const clock = new FakeClock();
  const sockets: FakeSocket[] = [];
  const client = new LiveClient({
    url: 'ws://x/api/v1/projects/p/live',
    clock,
    random: () => 1,
    socket: (url) => {
      const s = new FakeSocket(url);
      sockets.push(s);
      return s;
    },
  });
  const last = () => sockets[sockets.length - 1] as FakeSocket;
  const hello = (s: FakeSocket = last(), peers: object[] = []) => {
    s.open();
    s.serve({ type: 'hello', you: you(), peers, heartbeat_s: 25 });
  };
  return { clock, sockets, client, last, hello };
}

test('the first holder opens the socket and hello fills who is here', () => {
  const { client, sockets, hello } = setup();
  client.retain();
  assert.equal(client.getSnapshot().status, 'connecting');
  assert.equal(sockets.length, 1);
  hello(undefined, [other('bo')]);
  const snap = client.getSnapshot();
  assert.equal(snap.status, 'open');
  assert.equal(snap.you?.name, 'Ana');
  assert.deepEqual(
    snap.peers.map((p) => p.peer),
    ['bo'],
  );
});

test('two holders share one socket, and the last release closes it after a beat', () => {
  const { client, sockets, clock, last, hello } = setup();
  const a = client.retain();
  const b = client.retain();
  assert.equal(sockets.length, 1);
  hello();
  a();
  clock.advance(2000);
  assert.equal(last().closedWith, null);
  b();
  clock.advance(500);
  assert.equal(last().closedWith, null); // not yet: a swap of islands must not drop it
  clock.advance(600);
  assert.equal(last().closedWith, 1000);
  assert.equal(client.getSnapshot().status, 'idle');
});

test('joined, presence and left keep the peer list', () => {
  const { client, last, hello } = setup();
  client.retain();
  hello();
  last().serve({ type: 'joined', peer: other('bo') });
  last().serve({ type: 'presence', peer: 'bo', state: { cursor: { x: 1, y: 2 } } });
  last().serve({ type: 'presence', peer: 'bo', state: { selection: ['n1'] } });
  const bo = client.getSnapshot().peers[0];
  assert.deepEqual(bo?.state, { cursor: { x: 1, y: 2 }, selection: ['n1'] }); // merged
  last().serve({ type: 'left', peer: 'bo' });
  assert.equal(client.getSnapshot().peers.length, 0);
});

test('data events reach every handler', () => {
  const { client, last, hello } = setup();
  client.retain();
  hello();
  const heard: LiveEvent[] = [];
  client.onEvent((e) => heard.push(e));
  last().serve({ type: 'event', id: 'e1', kind: 'shots', ids: ['a'], by: 'u9', via: 'mcp' });
  last().serve({ type: 'event', id: 'e2', kind: 'canvas', ids: null, by: null, via: null });
  assert.deepEqual(
    heard.map((e) => [e.kind, e.ids, e.by, e.via]),
    [
      ['shots', ['a'], 'u9', 'mcp'],
      ['canvas', null, null, null],
    ],
  );
});

test('a ping is answered with a pong', () => {
  const { client, last, hello } = setup();
  client.retain();
  hello();
  last().serve({ type: 'ping', t: 1 });
  assert.deepEqual(last().sent, [{ type: 'pong' }]);
});

test('a lost connection reconnects with backoff and asks for a resync on hello', () => {
  const { client, sockets, clock, last, hello } = setup();
  client.retain();
  hello();
  let resyncs = 0;
  client.onResync(() => {
    resyncs += 1;
  });
  last().drop(1006);
  assert.equal(client.getSnapshot().status, 'reconnecting');
  assert.equal(client.getSnapshot().peers.length, 0);
  clock.advance(499);
  assert.equal(sockets.length, 1);
  clock.advance(1);
  assert.equal(sockets.length, 2); // first retry after 500 ms
  last().drop(1006); // fails again: waits longer
  clock.advance(999);
  assert.equal(sockets.length, 2);
  clock.advance(1);
  assert.equal(sockets.length, 3);
  assert.equal(resyncs, 0);
  hello();
  assert.equal(client.getSnapshot().status, 'open');
  assert.equal(resyncs, 1); // refetch what you show: events were missed
  last().drop(1013);
  clock.advance(500);
  assert.equal(sockets.length, 4); // the backoff started over after a good connection
});

test('the first hello is not a resync', () => {
  const { client, hello } = setup();
  let resyncs = 0;
  client.onResync(() => {
    resyncs += 1;
  });
  client.retain();
  hello();
  assert.equal(resyncs, 0);
});

test('a server resync message calls the handlers', () => {
  const { client, last, hello } = setup();
  client.retain();
  hello();
  let resyncs = 0;
  client.onResync(() => {
    resyncs += 1;
  });
  last().serve({ type: 'resync' });
  assert.equal(resyncs, 1);
});

test('4401, 4403 and 4404 are final: no reconnect loop', () => {
  for (const code of [4401, 4403, 4404]) {
    const { client, sockets, clock, last } = setup();
    client.retain();
    last().drop(code);
    assert.equal(client.getSnapshot().status, 'denied');
    clock.advance(60_000);
    assert.equal(sockets.length, 1, `code ${code} must not retry`);
  }
});

test('a silent connection is closed by the watchdog after 2.5 heartbeats', () => {
  const { client, clock, last, hello, sockets } = setup();
  client.retain();
  hello();
  clock.advance(25_000 * 2.5 - 1);
  assert.equal(last().closedWith, null);
  clock.advance(2);
  assert.equal(last().closedWith, 1000); // closed, so onclose schedules the reconnect
  clock.advance(1000);
  assert.equal(sockets.length, 2);
});

test('presence is throttled and the last state is sent', () => {
  const { client, clock, last, hello } = setup();
  client.retain();
  hello();
  for (let n = 0; n < 30; n += 1) client.sendPresence({ cursor: { x: n, y: n } });
  assert.equal(last().sent.length, 1); // the first goes out at once
  assert.deepEqual(last().sent[0], { type: 'presence', cursor: { x: 0, y: 0 } });
  clock.advance(PRESENCE_INTERVAL_MS);
  assert.equal(last().sent.length, 2); // everything else collapses into one trailing message
  assert.deepEqual(last().sent[1], { type: 'presence', cursor: { x: 29, y: 29 } });
  clock.advance(1000);
  assert.equal(last().sent.length, 2);
});

test('presence is not sent before the socket is open', () => {
  const { client, last } = setup();
  client.retain();
  client.sendPresence({ cursor: { x: 1, y: 1 } });
  assert.deepEqual(last().sent, []);
});

test('liveUrl follows the page, or the override used in development', () => {
  assert.equal(
    liveUrl('mi proyecto', { protocol: 'https:', host: 'lightwake.example.com' }),
    'wss://lightwake.example.com/api/v1/projects/mi%20proyecto/live',
  );
  assert.equal(
    liveUrl('p', { protocol: 'http:', host: 'localhost:4321' }),
    'ws://localhost:4321/api/v1/projects/p/live',
  );
  assert.equal(
    liveUrl('p', { protocol: 'http:', host: 'localhost:4321' }, 'ws://localhost:8100/'),
    'ws://localhost:8100/v1/projects/p/live',
  );
});

test('lastChangedBy names the other person who touched a kind, never yourself', () => {
  const { client, clock, last, hello } = setup();
  client.retain();
  hello(undefined, [other('bo', { user: 'u-bo' })]);
  last().serve({ type: 'event', id: '1', kind: 'shots', ids: null, by: 'u-bo', via: 'web' });
  clock.advance(10);
  last().serve({ type: 'event', id: '2', kind: 'shots', ids: null, by: 'u1', via: 'web' }); // me
  assert.equal(client.lastChangedBy(['shots']), 'u-bo');
  assert.equal(client.lastChangedBy(['locations']), null);
});

test('a lost socket records when and how many retries; the next hello records the return', () => {
  const { client, clock, sockets, last, hello } = setup();
  client.retain();
  hello();
  assert.equal(client.getSnapshot().offlineSince, null);
  const lostAt = clock.now();
  last().drop();
  let snap = client.getSnapshot();
  assert.equal(snap.status, 'reconnecting');
  assert.equal(snap.offlineSince, lostAt);
  assert.equal(snap.attempt, 1);
  clock.advance(500);
  assert.equal(sockets.length, 2);
  clock.advance(3000);
  last().drop();
  snap = client.getSnapshot();
  assert.equal(snap.attempt, 2);
  assert.equal(snap.offlineSince, lostAt, 'the time of the first loss is kept across retries');
  clock.advance(5000);
  hello();
  snap = client.getSnapshot();
  assert.equal(snap.status, 'open');
  assert.equal(snap.attempt, 0);
  assert.equal(snap.offlineSince, null);
  assert.equal(snap.reconnectedAt, clock.now());
});

test('Reintentar connects at once instead of waiting for the backoff', () => {
  const { client, sockets, last, hello } = setup();
  client.retain();
  hello();
  last().drop();
  assert.equal(sockets.length, 1);
  client.retryNow();
  assert.equal(sockets.length, 2);
  client.retryNow(); // already trying: no second socket
  assert.equal(sockets.length, 2);
});

test('being refused after the socket worked is told apart from never getting in', () => {
  const a = setup();
  a.client.retain();
  a.hello();
  a.last().drop(4403);
  assert.equal(a.client.getSnapshot().status, 'denied');
  assert.equal(a.client.getSnapshot().deniedAfterOpen, true);

  const b = setup();
  b.client.retain();
  b.last().open();
  b.last().drop(4403);
  assert.equal(b.client.getSnapshot().deniedAfterOpen, false);
});

test('following is one value for the whole page and ends when the socket is refused', () => {
  const { client, last, hello } = setup();
  client.retain();
  hello();
  client.setFollowing('u-bo');
  assert.equal(client.getSnapshot().following, 'u-bo');
  client.setFollowing(null);
  assert.equal(client.getSnapshot().following, null);
  client.setFollowing('u-bo');
  last().drop(4404);
  assert.equal(client.getSnapshot().following, null);
});

test('after a reconnection the sheet you were typing in is still yours and is told again', () => {
  const { client, clock, sockets, last, hello } = setup();
  client.retain();
  hello();
  client.sendPresence({ page: 'shots', editing: { kind: 'shot', id: '2.1', field: 'why' } });
  last().drop();
  client.sendPresence({ editing: { kind: 'shot', id: '2.1', field: 'light' } }); // typed while offline
  clock.advance(500);
  assert.equal(sockets.length, 2);
  const before = last().sent.length;
  hello();
  const snap = client.getSnapshot();
  assert.deepEqual(snap.you?.state.editing, { kind: 'shot', id: '2.1', field: 'light' });
  clock.advance(200);
  const resent = last()
    .sent.slice(before)
    .find((m) => m.type === 'presence');
  assert.deepEqual(resent?.editing, { kind: 'shot', id: '2.1', field: 'light' });
  assert.equal(resent?.page, 'shots');
  assert.equal('cursor' in (resent ?? {}), false, 'a stale cursor is not replayed');
});

test('«Actualizar» refetches the islands that can and falls back to a reload when none can', async () => {
  const { client } = setup();
  const ran: string[] = [];
  assert.equal(await client.refreshInPlace(['shots']), false); // a page of only server-rendered data
  const off = client.registerRefresher(['shotsTable'], async () => {
    ran.push('table');
  });
  client.registerRefresher(['sitesMap'], () => {
    ran.push('map');
  });
  assert.equal(await client.refreshInPlace(['frames']), true);
  assert.deepEqual(ran, ['table']);
  ran.length = 0;
  assert.equal(await client.refreshInPlace(['project']), false); // nobody shows the project itself
  assert.deepEqual(ran, []);
  // events may have been missed: every island asks again, not only those named
  assert.equal(await client.refreshInPlace(['frames'], true), true);
  assert.deepEqual(ran.sort(), ['map', 'table']);
  off(); // an island that unmounts stops answering
  ran.length = 0;
  assert.equal(await client.refreshInPlace(['frames']), false);
});

test('an island that fails to refetch makes the page reload', async () => {
  const { client } = setup();
  client.registerRefresher(['shotsTable'], async () => {
    throw new Error('network');
  });
  assert.equal(await client.refreshInPlace(['shots']), false);
});

test('the view announced before the socket opens is in the first message after hello', () => {
  const { client, last, hello } = setup();
  client.retain();
  // the canvas has settled while the socket is still connecting
  client.sendPresence({ viewport: { x: -40, y: 12, zoom: 0.8 }, part: 2 });
  hello(undefined, [other('bo')]);
  const sent = last().sent;
  assert.equal(sent.length, 1);
  assert.deepEqual(sent[0], {
    type: 'presence',
    viewport: { x: -40, y: 12, zoom: 0.8 },
    part: 2,
  });
});

test('a new socket tells again where the view is', () => {
  const { client, last, hello, sockets, clock } = setup();
  client.retain();
  hello();
  client.sendPresence({ viewport: { x: 1, y: 2, zoom: 1 } });
  clock.advance(PRESENCE_INTERVAL_MS * 2);
  last().drop();
  const second = sockets.length;
  // the retry timer is not needed here: connect again by hand
  client.retryNow();
  assert.equal(sockets.length, second + 1);
  hello();
  clock.advance(PRESENCE_INTERVAL_MS * 2);
  assert.deepEqual(last().sent.at(-1), { type: 'presence', viewport: { x: 1, y: 2, zoom: 1 } });
});

const agentInfo = (id: string, extra: object = {}) => ({
  peer: `agent:${id}:s1`,
  kind: 'agent',
  name: 'Claude',
  agent: { kind: 'mcp', client: 'Claude' },
  onBehalfOf: { user: 'u-lucia', member: null, name: 'Lucía Ferrer' },
  user: 'u-lucia',
  color: 4,
  image: null,
  ...extra,
});

test('an agent arrives as a peer with its kind, its person and its activity', () => {
  const { client, last, hello } = setup();
  client.retain();
  hello(undefined, [
    agentInfo('g1', {
      state: { activity: { status: 'working', tool: 'move', label: 'Moviendo', targets: ['a'] } },
    }),
  ]);
  const [a] = client.getSnapshot().peers;
  assert.equal(a?.kind, 'agent');
  assert.equal(a?.onBehalfOf?.name, 'Lucía Ferrer');
  assert.deepEqual(a?.agent, { kind: 'mcp', client: 'Claude' });
  assert.equal(a?.state.activity?.label, 'Moviendo');
  assert.notEqual(a?.activityAt, null);
  last().serve({ type: 'joined', peer: agentInfo('g2') });
  assert.equal(client.getSnapshot().peers[1]?.activityAt, null); // no beacon yet
});

test('a peer without kind is a person, as before', () => {
  const { client, hello } = setup();
  client.retain();
  hello(undefined, [other('bo')]);
  const [bo] = client.getSnapshot().peers;
  assert.equal(bo?.kind, 'person');
  assert.equal(bo?.agent, null);
  assert.equal(bo?.onBehalfOf, null);
});

test('presence of an agent replaces its activity and stamps the beacon time', () => {
  const { client, clock, last, hello } = setup();
  client.retain();
  hello(undefined, [agentInfo('g1')]);
  clock.advance(5000);
  last().serve({
    type: 'presence',
    peer: 'agent:g1:s1',
    state: { activity: { status: 'working', tool: 't', label: 'Leyendo', targets: ['n1', 'n2'] } },
  });
  const a = client.getSnapshot().peers[0];
  assert.equal(a?.state.activity?.label, 'Leyendo');
  assert.equal(a?.activityAt, clock.now());
  last().serve({ type: 'presence', peer: 'agent:g1:s1', state: { cursor: { x: 1, y: 1 } } });
  assert.equal(client.getSnapshot().peers[0]?.activityAt, clock.now()); // unrelated state: kept
});

test('wire strings are bounded plain text: a long label, 40 targets, a non-string target', () => {
  const { client, hello } = setup();
  client.retain();
  hello(undefined, [
    agentInfo('g1', {
      name: 'x'.repeat(100),
      state: {
        activity: {
          status: 'weird',
          tool: 't',
          label: '<img src=x onerror=alert(1)>'.repeat(30),
          targets: [...Array.from({ length: 40 }, (_, i) => `n${i}`), 7, null],
        },
      },
    }),
  ]);
  const a = client.getSnapshot().peers[0];
  assert.equal(a?.name.length, 40);
  assert.equal(a?.state.activity?.status, 'idle');
  assert.equal(a?.state.activity?.label.length, 200);
  assert.equal(a?.state.activity?.targets.length, 20);
});

test('a data event may carry the agent that caused it', () => {
  const { client, last, hello } = setup();
  client.retain();
  hello();
  const seen: LiveEvent[] = [];
  client.onEvent((e) => seen.push(e));
  last().serve({
    type: 'event',
    id: '1',
    kind: 'shots',
    ids: ['s1'],
    by: 'u-lucia',
    via: 'mcp',
    agent: { peer: 'agent:g1:s1', name: 'Claude' },
  });
  last().serve({ type: 'event', id: '2', kind: 'shots', ids: null, by: 'u', via: null });
  assert.deepEqual(seen[0]?.agent, { peer: 'agent:g1:s1', name: 'Claude' });
  assert.equal(seen[1]?.agent, null);
});

test('following an agent is keyed by its peer id', () => {
  const { client, hello } = setup();
  client.retain();
  hello(undefined, [agentInfo('g1')]);
  client.setFollowing('agent:g1:s1');
  assert.equal(client.getSnapshot().following, 'agent:g1:s1');
});
