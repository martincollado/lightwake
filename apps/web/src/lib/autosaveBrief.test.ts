// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, test } from 'node:test';
import { blockPatch, briefDraft, readNumber } from './autosaveBrief.ts';
import type { Brief } from './brief.ts';

const brief = {
  client: null,
  product: 'Lamp',
  budget_amount: 1200,
  budget_currency: 'USD',
  key_points: ['one', 'two'],
  reference_ids: [],
  constraints: { max_duration_s: 30, formats: ['16:9'], mandatory: [] },
  deliverables: [{ name: 'Film', format: 'MP4', duration_s: 30, orientation: null }],
} as unknown as Brief;

describe('readNumber', () => {
  test('tells an emptied box from text that is not a number', () => {
    assert.equal(readNumber('  ', 100), null);
    assert.equal(readNumber('1,5', 100), 1.5);
    assert.equal(readNumber('12x', 100), undefined);
    assert.equal(readNumber('-1', 100), undefined);
    assert.equal(readNumber('101', 100), undefined);
  });
});

describe('blockPatch', () => {
  test('sends only what the block owns', () => {
    const made = blockPatch('product', { ...briefDraft('product', brief), text: 'Chair' });
    assert.deepEqual(made, { ok: true, patch: { product: 'Chair' } });
  });
  test('a half-typed number is never saved as empty', () => {
    const draft = briefDraft('budget', brief);
    assert.deepEqual(blockPatch('budget', { ...draft, amount: '12,' }), {
      ok: true,
      patch: { budget_amount: 12, budget_currency: 'USD' },
    });
    assert.deepEqual(blockPatch('budget', { ...draft, amount: '12k' }), { ok: false });
    assert.deepEqual(
      blockPatch('constraints', { ...briefDraft('constraints', brief), maxDuration: 'x' }),
      { ok: false },
    );
    const rows = briefDraft('deliverables', brief).rows.map((r) => ({ ...r, duration: '3s' }));
    assert.deepEqual(blockPatch('deliverables', { ...briefDraft('deliverables', brief), rows }), {
      ok: false,
    });
  });
  test('an empty new row and a trailing line change nothing', () => {
    const draft = briefDraft('deliverables', brief);
    const added = {
      ...draft,
      rows: [...draft.rows, { key: 1, name: '', format: '', duration: '', orientation: null }],
    };
    assert.deepEqual(blockPatch('deliverables', added), blockPatch('deliverables', draft));
    const points = briefDraft('key_points', brief);
    assert.deepEqual(
      blockPatch('key_points', { ...points, text: `${points.text}\n` }),
      blockPatch('key_points', points),
    );
  });
});
