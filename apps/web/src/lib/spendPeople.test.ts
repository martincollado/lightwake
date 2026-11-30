// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { personRows } from './spendPeople.ts';
import type { Member } from './types.ts';

const members: Member[] = [
  { id: 'm1', user_id: 'u-ana', email: 'ana@example.com', name: 'Ana', role: 'editor' },
  { id: 'm2', user_id: 'u-bea', email: 'bea@example.com', name: 'Bea', role: 'editor' },
  { id: 'm3', user_id: 'u-cai', email: 'cai@example.com', name: null, role: 'viewer' },
  { id: 'm0', user_id: 'u-own', email: 'own@example.com', name: 'Owner', role: 'owner' },
];
const today = [
  { member_id: 'm1', spent: 4.98 },
  { member_id: 'm2', spent: 1.86 },
];

test('under a daily cap each editor is judged against it; the owner is left out', () => {
  const rows = personRows(members, today, 'per_user_cap', 5);
  assert.deepEqual(
    rows.map((r) => [r.name, r.status, r.cap]),
    [
      ['Ana', 'near', 5],
      ['Bea', 'spends', 5],
      ['cai@example.com', 'readonly', null],
    ],
  );
});

test('a spent cap is full', () => {
  const rows = personRows(members, [{ member_id: 'm1', spent: 5 }], 'per_user_cap', 5);
  assert.equal(rows.find((r) => r.name === 'Ana')?.status, 'full');
});

test('readers never spend, whatever the rule', () => {
  for (const policy of ['owner_only', 'per_user_cap', 'open'] as const) {
    const rows = personRows(members, today, policy, 5);
    assert.equal(rows.find((r) => r.role === 'viewer')?.status, 'readonly');
  }
});

test('without the per-person rule there is no cap to show', () => {
  assert.equal(personRows(members, today, 'open', null)[0]?.status, 'free');
  assert.equal(personRows(members, today, 'owner_only', null)[0]?.cap, null);
});

test('a daily cap that is only about messages leaves the money without limit', () => {
  assert.equal(personRows(members, today, 'per_user_cap', null)[0]?.status, 'noLimit');
});

test('nothing spent today reads as zero', () => {
  assert.equal(personRows(members, [], 'per_user_cap', 5)[0]?.spent, 0);
});
