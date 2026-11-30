// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { tokenUse } from './tokenUse.ts';

const now = new Date('2026-11-26T12:00:00Z');
const ago = (minutes: number) => new Date(now.getTime() - minutes * 60_000).toISOString();

test('no date means never used', () => {
  assert.deepEqual(tokenUse(null, now), { kind: 'never' });
  assert.deepEqual(tokenUse(undefined, now), { kind: 'never' });
  assert.deepEqual(tokenUse('nope', now), { kind: 'never' });
});

test('minutes, hours and days ago are recent', () => {
  assert.deepEqual(tokenUse(ago(4), now), { kind: 'recent', elapsed: { unit: 'minutes', n: 4 } });
  assert.deepEqual(tokenUse(ago(180), now), { kind: 'recent', elapsed: { unit: 'hours', n: 3 } });
  assert.deepEqual(tokenUse(ago(5 * 1440), now), {
    kind: 'recent',
    elapsed: { unit: 'days', n: 5 },
  });
});

test('one day ago reads as yesterday', () => {
  assert.deepEqual(tokenUse(ago(1440 + 30), now), { kind: 'yesterday' });
});

test('after thirty days it falls back to the date', () => {
  assert.deepEqual(tokenUse(ago(30 * 1440), now), {
    kind: 'recent',
    elapsed: { unit: 'days', n: 30 },
  });
  assert.deepEqual(tokenUse(ago(31 * 1440), now), { kind: 'old' });
});
