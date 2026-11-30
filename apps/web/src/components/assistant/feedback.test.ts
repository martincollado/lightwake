// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  canRate,
  cleanNote,
  FEEDBACK_NOTE_MAX,
  IDLE,
  markedThumb,
  pressAction,
  wantsNote,
} from './feedback.ts';

const up = { score: 1 as const, comment: null };
const down = { score: 0 as const, comment: 'falta la marea' };

test('the marked thumb is the one in flight, else the saved one, and none after a failure', () => {
  assert.equal(markedThumb(null, IDLE), null);
  assert.equal(markedThumb(up, IDLE), 1); // already rated: it comes back with the thread
  assert.equal(markedThumb(down, IDLE), 0);
  assert.equal(markedThumb(null, { kind: 'saving', score: 0 }), 0);
  assert.equal(markedThumb(up, { kind: 'saving', score: 0 }), 0);
  // a failed first rating is NOT marked: the person must not believe it was kept
  assert.equal(markedThumb(null, { kind: 'error', score: 1, comment: null }), null);
  // a failed change or take-back leaves the SAVED rating where it was, whatever was attempted
  assert.equal(markedThumb(up, { kind: 'error', score: 0, comment: null }), 1);
  assert.equal(markedThumb(up, { kind: 'error', score: null, comment: null }), 1);
  assert.equal(markedThumb(down, { kind: 'error', score: 1, comment: null }), 0);
  assert.equal(markedThumb(up, { kind: 'thanks' }), 1);
});

test('pressing the marked thumb takes the rating back; any other one rates or changes it', () => {
  assert.deepEqual(pressAction(null, 1), { type: 'rate', score: 1 });
  assert.deepEqual(pressAction(up, 1), { type: 'clear' });
  assert.deepEqual(pressAction(up, 0), { type: 'rate', score: 0 });
  assert.deepEqual(pressAction(down, 0), { type: 'clear' });
});

test('the note opens only under a saved down thumb and never while saving', () => {
  assert.equal(wantsNote(down, IDLE, true), true);
  assert.equal(wantsNote(down, IDLE, false), false);
  assert.equal(wantsNote(up, IDLE, true), false);
  assert.equal(wantsNote(null, IDLE, true), false);
  assert.equal(wantsNote(down, { kind: 'saving', score: 0 }, true), false);
});

test('the note is trimmed, cut to its limit and null when empty', () => {
  assert.equal(cleanNote('   '), null);
  assert.equal(cleanNote('  falta la hora  '), 'falta la hora');
  assert.equal(cleanNote('x'.repeat(FEEDBACK_NOTE_MAX + 50))?.length, FEEDBACK_NOTE_MAX);
});

test('only a real, usable answer of the server is rated: never a local echo, a user message or a withheld reply', () => {
  const answer = { role: 'assistant', id: 'a1', withheld: false };
  assert.equal(canRate(answer), true);
  assert.equal(canRate({ ...answer, withheld: true }), false);
  assert.equal(canRate({ ...answer, id: 'local-3' }), false);
  assert.equal(canRate({ ...answer, role: 'user' }), false);
});
