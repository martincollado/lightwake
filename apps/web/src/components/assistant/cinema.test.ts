// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE } from '../../lib/i18n/index.ts';
import {
  CINEMA_ANIMATIONS,
  nextVerbIndex,
  pickAnimationForTurn,
  pickDifferent,
  resetAnimationMemory,
  STEP_HOLD_MS,
  statusText,
} from './cinema.ts';

/** An RNG that walks a fixed list of values. */
const seq = (...values: number[]) => {
  let i = 0;
  return () => values[i++ % values.length] as number;
};

test('pickDifferent never returns the previous item, whatever the roll', () => {
  for (const roll of [0, 0.25, 0.5, 0.75, 0.999999]) {
    for (const previous of CINEMA_ANIMATIONS) {
      assert.notEqual(
        pickDifferent(CINEMA_ANIMATIONS, previous, () => roll),
        previous,
      );
    }
  }
  assert.equal(
    pickDifferent(['only'], 'only', () => 0.5),
    'only',
  );
  assert.throws(() => pickDifferent([], undefined));
});

test('every animation can come up (the pool is the whole list minus the last one)', () => {
  const seen = new Set<string>();
  for (let i = 0; i < 4; i++) seen.add(pickDifferent(CINEMA_ANIMATIONS, undefined, () => i / 4));
  assert.equal(seen.size, 4);
});

test('turn after turn the animation changes, with a hostile RNG too', () => {
  resetAnimationMemory();
  let previous = pickAnimationForTurn(() => 0);
  for (let i = 0; i < 50; i++) {
    const next = pickAnimationForTurn(i % 2 ? () => 0 : () => 0.99);
    assert.notEqual(next, previous);
    previous = next;
  }
});

test('the verb rotation skips the one on screen and covers the list', () => {
  assert.equal(nextVerbIndex(1, 0), 0);
  const seen = new Set<number>();
  for (let roll = 0; roll < 1; roll += 0.05) {
    const next = nextVerbIndex(5, 2, () => roll);
    assert.notEqual(next, 2);
    seen.add(next);
  }
  assert.deepEqual([...seen].sort(), [0, 1, 3, 4]);
  assert.equal(nextVerbIndex(3, null, seq(0)), 0);
});

test('the real status wins over the verb, and the verb returns after the hold', () => {
  const step = { text: 'Leyendo los planos', at: 1000 };
  const base = { live: null, step, verb: 'Encuadrando…' };
  assert.deepEqual(statusText({ ...base, now: 1000 + STEP_HOLD_MS - 1 }), {
    text: 'Leyendo los planos',
    real: true,
  });
  assert.deepEqual(statusText({ ...base, now: 1000 + STEP_HOLD_MS }), {
    text: 'Encuadrando…',
    real: false,
  });
  // a running tool beats everything, however old the step
  assert.equal(statusText({ ...base, live: 'Usando: tides', now: 99999 }).text, 'Usando: tides');
  assert.equal(statusText({ live: null, step: null, now: 0, verb: 'Rodando…' }).real, false);
});

test('both catalogues carry the same, non-empty, distinct list of verbs', () => {
  const es = CATALOGUE.es.assistant.thinking.verbs;
  const en = CATALOGUE.en.assistant.thinking.verbs;
  assert.ok(es.length >= 12);
  assert.equal(es.length, en.length);
  for (const list of [es, en]) {
    assert.equal(new Set(list).size, list.length);
    for (const verb of list) assert.ok(verb.trim().endsWith('…'), verb);
  }
});
