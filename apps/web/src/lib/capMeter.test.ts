// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { capMeter, formatReset, nextReset } from './capMeter.ts';

test('no cap means no bar and no remaining', () => {
  assert.deepEqual(capMeter(5, null), { state: 'nocap', pct: 0, remaining: null });
});

test('a little spent is ok, with a visible sliver', () => {
  const m = capMeter(0.42, 20);
  assert.equal(m.state, 'ok');
  assert.equal(m.remaining, 19.58);
  assert.ok(m.pct >= 1.5 && m.pct < 3);
});

test('nothing spent draws an empty bar', () => {
  assert.equal(capMeter(0, 20).pct, 0);
});

test('from 90 % it is near the cap, at the cap it is full', () => {
  assert.equal(capMeter(19.8, 20).state, 'near');
  assert.equal(capMeter(18, 20).state, 'near');
  assert.equal(capMeter(17.9, 20).state, 'ok');
  assert.deepEqual(capMeter(20, 20), { state: 'full', pct: 100, remaining: 0 });
  assert.equal(capMeter(25, 20).remaining, 0);
});

test('a cap of zero blocks everything from the start', () => {
  assert.equal(capMeter(0, 0).state, 'full');
});

test('the counter restarts on the first of the next UTC month, across the year end', () => {
  assert.equal(
    nextReset(new Date('2026-11-26T10:00:00Z')).toISOString(),
    '2026-12-01T00:00:00.000Z',
  );
  assert.equal(
    nextReset(new Date('2026-12-31T23:59:00Z')).toISOString(),
    '2027-01-01T00:00:00.000Z',
  );
  assert.equal(formatReset('es', new Date('2026-11-26T10:00:00Z')), '1 de diciembre');
  assert.equal(formatReset('en', new Date('2026-11-26T10:00:00Z')), 'December 1');
});
