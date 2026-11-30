// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { invitationExpiry, invitationTone } from './invitationState.ts';

const now = new Date('2026-11-26T12:00:00Z');
const at = (hours: number) => new Date(now.getTime() + hours * 3_600_000).toISOString();

test('six days left reads as days and is neutral', () => {
  const state = invitationExpiry(at(6 * 24 - 1), now);
  assert.deepEqual(state, { kind: 'days', days: 6 });
  assert.equal(invitationTone(state), 'neutral');
});

test('under a day (and exactly a day) is soon, a warning', () => {
  assert.deepEqual(invitationExpiry(at(5), now), { kind: 'soon' });
  assert.deepEqual(invitationExpiry(at(24), now), { kind: 'soon' });
  assert.equal(invitationTone({ kind: 'soon' }), 'warn');
});

test('just over a day rounds up to two days', () => {
  assert.deepEqual(invitationExpiry(at(25), now), { kind: 'days', days: 2 });
});

test('a past, missing or invalid date is expired and warns', () => {
  for (const value of [at(-1), at(0), null, undefined, 'nope']) {
    const state = invitationExpiry(value, now);
    assert.deepEqual(state, { kind: 'expired' });
    assert.equal(invitationTone(state), 'warn');
  }
});
