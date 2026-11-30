// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { LivePeer } from './live.ts';
import {
  activityOf,
  describeActivity,
  editorsByField,
  firstName,
  initials,
  onSheet,
  people,
  presenceVar,
  stackOf,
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
