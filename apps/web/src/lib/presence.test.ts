// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { LivePeer } from './live.ts';
import {
  AGENT_IDLE_MS,
  activityOf,
  agentIdle,
  agentLine,
  agentsOf,
  behalfFirstName,
  describeActivity,
  editorsByField,
  firstName,
  followKey,
  initials,
  isAgent,
  lowerFirst,
  onSheet,
  people,
  presenceVar,
  roster,
  stackOf,
  stackRoster,
  summarizeChanges,
} from './presence.ts';

const peer = (user: string, state: LivePeer['state'] = {}, color = 0): LivePeer => ({
  peer: `${user}-${Math.random()}`,
  user,
  member: null,
  name: user,
  image: null,
  color,
  state,
  kind: 'person',
  agent: null,
  onBehalfOf: null,
  activityAt: null,
});

const copy = {
  canvas: 'Lienzo',
  canvasPart: 'Lienzo · Parte {part}',
  editingSheet: 'Editando la ficha {code}',
  moving: 'Moviendo {what} en el lienzo',
  movingNode: 'Moviendo un nodo en el lienzo',
};
const pages: Record<string, string> = { shots: 'Tabla de planos', day: 'Plan del día' };

test('the server index 0..7 maps to presence-1..presence-8, and wraps safely', () => {
  assert.equal(presenceVar(0), 'var(--presence-1)');
  assert.equal(presenceVar(7), 'var(--presence-8)');
  assert.equal(presenceVar(8), 'var(--presence-1)');
  assert.equal(presenceVar(-1), 'var(--presence-8)');
  assert.equal(presenceVar(Number.NaN), 'var(--presence-1)');
});

test('two tabs of one person are one person, the first one counts', () => {
  const a1 = peer('ana', {}, 2);
  const a2 = peer('ana', {}, 2);
  const bo = peer('bo', {}, 3);
  assert.deepEqual(people([a1, bo, a2]), [a1, bo]);
});

test('initials and first names', () => {
  assert.equal(initials('Lucía Ferrer'), 'LF');
  assert.equal(initials('nora'), 'NO');
  assert.equal(initials('  '), '?');
  assert.equal(firstName('Iker Sanz'), 'Iker');
});

test('what a person is doing: dragging beats typing beats a screen', () => {
  const text = (p: LivePeer) => describeActivity(activityOf(p), copy, (k) => pages[k]);
  assert.equal(
    text(peer('a', { moving: { id: 'n', x: 0, y: 0, fromX: 0, fromY: 0, label: 'V5' } })),
    'Moviendo V5 en el lienzo',
  );
  assert.equal(
    text(peer('a', { moving: { id: 'n', x: 0, y: 0, fromX: 0, fromY: 0 } })),
    'Moviendo un nodo en el lienzo',
  );
  assert.equal(
    text(peer('a', { editing: { kind: 'shot', id: 'V2', field: 'camera' }, page: 'shots' })),
    'Editando la ficha V2',
  );
  assert.equal(text(peer('a', { page: 'canvas', part: 1 })), 'Lienzo · Parte 1');
  assert.equal(text(peer('a', { page: 'canvas' })), 'Lienzo');
  assert.equal(text(peer('a', { page: 'shots' })), 'Tabla de planos');
  assert.equal(text(peer('a', { page: 'day' })), 'Plan del día');
  assert.equal(text(peer('a')), '');
});

test('a sheet knows who is in it and in which field', () => {
  const sheet = { kind: 'shot', id: '2.1' };
  const nora = peer('nora', { editing: { kind: 'shot', id: '2.1', field: 'why' } });
  const iker = peer('iker', { editing: { kind: 'shot', id: '2.1' } });
  const lucia = peer('lucia', { editing: { kind: 'shot', id: '3.1', field: 'why' } });
  const fields = editorsByField([nora, iker, lucia], sheet);
  assert.deepEqual([...fields.keys()], ['why']);
  assert.deepEqual(fields.get('why'), [nora]);
  assert.deepEqual(onSheet([nora, iker, lucia], sheet), [nora, iker]);
});

test('the change pill counts distinct shots and names each author once', () => {
  const names: Record<string, string> = { u1: 'Iker', u2: 'Nora' };
  const out = summarizeChanges(
    [
      { kind: 'shots', ids: ['a', 'b'], by: 'u1' },
      { kind: 'shots', ids: ['b', 'c'], by: 'u2' },
      { kind: 'parts', ids: ['p'], by: 'u1' },
      { kind: 'shots', ids: null, by: 'ghost' },
    ],
    (u) => names[u],
  );
  assert.deepEqual(out, { shots: 3, names: ['Iker', 'Nora'] });
});

test('an agent acting as this same person is named by itself in the change pill', () => {
  const out = summarizeChanges(
    [
      { kind: 'shots', ids: ['a'], by: 'me', agent: 'Claude Code (lightwake)' },
      { kind: 'shots', ids: ['b'], by: 'me', agent: 'Claude Code (lightwake)' },
    ],
    () => undefined, // the person is me: not among the others
  );
  assert.deepEqual(out, { shots: 2, names: ['Claude Code (lightwake)'] });
});

test('the stack shows you first, four at most, and counts the rest for «+n»', () => {
  const p = (user: string) => ({ user });
  const six = ['a', 'b', 'c', 'd', 'e'].map(p);
  const out = stackOf(p('me'), six);
  assert.deepEqual(
    out.shown.map((x) => x.user),
    ['me', 'a', 'b', 'c'],
  );
  assert.equal(out.rest, 2);
  // you are never counted twice, and nobody else: no «+n»
  assert.deepEqual(stackOf(p('me'), [p('me'), p('a')]), { shown: [p('me'), p('a')], rest: 0 });
  assert.deepEqual(stackOf(null, [p('a')]), { shown: [p('a')], rest: 0 });
  assert.equal(stackOf(p('me'), ['a', 'b', 'c'].map(p)).rest, 0);
});

const agent = (
  id: string,
  over: Partial<LivePeer> = {},
  activity: LivePeer['state']['activity'] = {
    status: 'working',
    tool: 'move',
    label: 'Moviendo 3 planos',
    targets: ['a', 'b', 'c'],
  },
): LivePeer => ({
  peer: `agent:${id}:s`,
  user: 'u-lucia',
  member: null,
  name: 'Claude',
  image: null,
  color: 4,
  state: { activity },
  kind: 'agent',
  agent: { kind: 'mcp', client: 'Claude' },
  onBehalfOf: { user: 'u-lucia', member: null, name: 'Lucía Ferrer' },
  activityAt: 1000,
  ...over,
});

test('an agent is not a person: it neither hides nor is hidden by the person it acts for', () => {
  const lucia = peer('u-lucia');
  assert.deepEqual(
    people([agent('1'), lucia]).map((p) => p.peer),
    [lucia.peer],
  );
  assert.deepEqual(
    agentsOf([lucia, agent('1'), agent('1'), agent('2')]).map((p) => p.peer),
    ['agent:1:s', 'agent:2:s'],
  );
  assert.equal(isAgent(agent('1')), true);
  assert.equal(isAgent(lucia), false);
});

test('the list is you, then the agents, then the other people; your own agent stays', () => {
  const me = peer('u-me');
  const ana = peer('u-ana');
  const bo = peer('u-bo');
  const mine = agent('mine', { user: 'u-me' });
  const hers = agent('hers');
  const order = roster(me, [ana, mine, bo, hers]).map((p) => p.peer);
  assert.deepEqual(order, [me.peer, mine.peer, hers.peer, ana.peer, bo.peer]);
  // another tab of you is still not listed twice
  assert.equal(roster(me, [peer('u-me'), ana]).length, 2);
  // without «you» yet
  assert.deepEqual(
    roster(null, [ana, hers]).map((p) => p.peer),
    [hers.peer, ana.peer],
  );
});

test('the stack takes the first four of the roster and counts the rest', () => {
  const all = ['a', 'b', 'c', 'd', 'e', 'f'];
  assert.deepEqual(stackRoster(all, 4), { shown: ['a', 'b', 'c', 'd'], rest: 2 });
  assert.deepEqual(stackRoster(['a'], 4), { shown: ['a'], rest: 0 });
});

test('following an agent uses its peer id, a person their user', () => {
  assert.equal(followKey(agent('1')), 'agent:1:s');
  assert.equal(followKey(peer('u-ana')), 'u-ana');
});

test('an agent is waiting when it says so, never spoke, or is quiet for 30 s', () => {
  const a = agent('1');
  assert.equal(agentIdle(a, 1000 + AGENT_IDLE_MS - 1), false);
  assert.equal(agentIdle(a, 1000 + AGENT_IDLE_MS), true);
  assert.equal(
    agentIdle(agent('1', {}, { status: 'idle', tool: '', label: '', targets: [] }), 1001),
    true,
  );
  assert.equal(agentIdle(agent('1', { activityAt: null }), 1001), true);
});

const agentCopy = {
  working: 'Trabajando',
  workingOn: 'Trabajando · {n} elementos',
  workingOnOne: 'Trabajando · 1 elemento',
  idle: 'En espera',
};

test('the line under an agent: working with how many, or waiting', () => {
  assert.equal(agentLine(agent('1'), 2000, agentCopy), 'Trabajando · 3 elementos');
  assert.equal(
    agentLine(
      agent('1', {}, { status: 'working', tool: 't', label: 'x', targets: ['a', 'a'] }),
      2000,
      agentCopy,
    ),
    'Trabajando · 1 elemento',
  );
  assert.equal(
    agentLine(
      agent('1', {}, { status: 'working', tool: 't', label: 'x', targets: [] }),
      2000,
      agentCopy,
    ),
    'Trabajando',
  );
  assert.equal(agentLine(agent('1'), 99_000, agentCopy), 'En espera');
});

test('whom it acts for is a first name, and the notice line starts in lower case', () => {
  assert.equal(behalfFirstName(agent('1')), 'Lucía');
  assert.equal(behalfFirstName(peer('u')), null);
  assert.equal(lowerFirst('Comprobando permisos de 3 planos'), 'comprobando permisos de 3 planos');
  assert.equal(lowerFirst(''), '');
});
