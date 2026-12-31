// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { describe, test } from 'node:test';
import {
  type BriefDraft,
  blockPatch,
  briefDraft,
  briefFieldPatch,
  readNumber,
} from './autosaveBrief.ts';
import type { Brief, BriefPatch } from './brief.ts';
import { Autosave } from './useAutosave.ts';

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
    assert.deepEqual(blockPatch('budget', { ...draft, amount: '12k' }), {
      ok: false,
      field: 'amount',
    });
    assert.deepEqual(
      blockPatch('constraints', { ...briefDraft('constraints', brief), maxDuration: 'x' }),
      { ok: false, field: 'maxDuration' },
    );
    const rows = briefDraft('deliverables', brief).rows.map((r) => ({ ...r, duration: '3s' }));
    assert.deepEqual(blockPatch('deliverables', { ...briefDraft('deliverables', brief), rows }), {
      ok: false,
      field: 'rows',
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

test('a number fixed after other changes leaves nothing pending', async () => {
  const sent: BriefPatch[] = [];
  const stored = { ...brief };
  const auto = new Autosave<BriefDraft, Brief, BriefPatch>({
    row: stored,
    draftOf: (row) => briefDraft('budget', row),
    patchOf: (field, draft, row) => {
      const made = briefFieldPatch('budget', field, draft, row);
      return made.ok ? made : { ok: false, message: 'bad' };
    },
    revisionOf: () => undefined,
    save: async (patch) => {
      sent.push(patch);
      return { ...stored, ...patch } as Brief;
    },
    reload: async () => stored,
    describe: () => 'failed',
  });
  auto.set('amount', '12k');
  auto.set('currency', 'GBP', true);
  assert.equal(await auto.flush(), false);
  assert.equal(sent.length, 0);
  auto.set('amount', '50');
  assert.equal(await auto.flush(), true);
  assert.deepEqual(sent, [{ budget_amount: 50, budget_currency: 'GBP' }]);
});
