// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  BLOCKS,
  type Brief,
  deliverableLine,
  formatCost,
  fromLines,
  isWritten,
  patchFor,
  proposalKey,
  proposedBlocks,
  readStoredProposal,
  toLines,
} from './brief.ts';
import { CATALOGUE, LOCALES } from './i18n/index.ts';

const empty = (extra: Partial<Brief> = {}): Brief => ({
  id: null,
  exists: false,
  project_id: 'p',
  client: null,
  self_initiated: false,
  product: '',
  piece_type: '',
  due_date: null,
  launch_date: null,
  budget_amount: null,
  budget_currency: null,
  objective: '',
  key_points: [],
  audience: '',
  tone: '',
  reference_ids: [],
  constraints: { max_duration_s: null, formats: [], mandatory: [] },
  deliverables: [],
  raw_text: null,
  raw_text_at: null,
  updated_at: null,
  updated_by: null,
  updated_by_name: null,
  written: [],
  total_fields: 11,
  ...extra,
});

test('there are eleven blocks and every locale names each of them', () => {
  assert.equal(BLOCKS.length, 11);
  for (const locale of LOCALES) {
    for (const block of BLOCKS)
      assert.ok(CATALOGUE[locale].brief.fields[block], `${locale} ${block}`);
  }
});

test('a block is written when the server says so', () => {
  const brief = empty({ written: ['due_date', 'budget'] });
  assert.equal(isWritten(brief, 'due'), true);
  assert.equal(isWritten(brief, 'budget'), true);
  assert.equal(isWritten(brief, 'objective'), false);
});

test('only the blocks the assistant has something for are proposed, in page order', () => {
  assert.deepEqual(proposedBlocks({ objective: 'x', client: 'Marca', due_date: '2026-12-12' }), [
    'client',
    'due',
    'objective',
  ]);
  assert.deepEqual(proposedBlocks({}), []);
});

test('accepting a constraints proposal keeps what was already written', () => {
  const brief = empty({ constraints: { max_duration_s: null, formats: ['16:9'], mandatory: [] } });
  const patch = patchFor('constraints', { constraints: { max_duration_s: 60 } }, brief);
  assert.deepEqual(patch, {
    constraints: { max_duration_s: 60, formats: ['16:9'], mandatory: [] },
  });
});

test('a budget proposal keeps the currency already written, else defaults to euros', () => {
  assert.deepEqual(patchFor('budget', { budget_amount: 4800 }, empty({ budget_currency: 'USD' })), {
    budget_amount: 4800,
    budget_currency: 'USD',
  });
  assert.deepEqual(patchFor('budget', { budget_amount: 4800 }, empty()), {
    budget_amount: 4800,
    budget_currency: 'EUR',
  });
  assert.deepEqual(patchFor('budget', { budget_amount: 1, budget_currency: 'GBP' }, empty()), {
    budget_amount: 1,
    budget_currency: 'GBP',
  });
});

test('deliverables from a proposal are completed to the full shape', () => {
  const patch = patchFor(
    'deliverables',
    { deliverables: [{ name: 'Teaser', duration_s: 15 }] },
    empty(),
  );
  assert.deepEqual(patch.deliverables, [
    { name: 'Teaser', format: '', duration_s: 15, orientation: null },
  ]);
});

test('a block that was not proposed adds nothing to the patch', () => {
  assert.deepEqual(patchFor('objective', { tone: 'calm' }, empty()), {});
});

test('a deliverable reads as one line with the orientation as a word', () => {
  const es = CATALOGUE.es.enums.orientation;
  assert.equal(
    deliverableLine(
      { name: 'Principal', format: 'MP4', duration_s: 60, orientation: 'landscape' },
      es,
    ),
    'Principal · MP4 · 60 s · Horizontal',
  );
  assert.equal(
    deliverableLine({ name: '', format: '', duration_s: null, orientation: null }, es),
    '',
  );
});

test('lines of a list field round-trip and drop the blank ones', () => {
  assert.deepEqual(toLines(' uno\n\n dos \n'), ['uno', 'dos']);
  assert.equal(fromLines(['uno', 'dos']), 'uno\ndos');
});

test('the price of a call is shown in dollars, with more digits when it is tiny', () => {
  assert.match(formatCost('en', 0.0312), /\$0\.03/);
  assert.match(formatCost('en', 0.004), /0\.004/);
  assert.match(formatCost('es', 1.5), /1,50\s\$/);
});

test('a stored proposal is read back, and garbage is not', () => {
  const raw = JSON.stringify({
    fields: { objective: 'x' },
    decided: {},
    generatedAt: 't',
    cost: null,
    offline: true,
  });
  assert.deepEqual(readStoredProposal(raw)?.fields, { objective: 'x' });
  assert.equal(readStoredProposal('{'), null);
  assert.equal(readStoredProposal(null), null);
  assert.equal(readStoredProposal('[]'), null);
  assert.equal(proposalKey('faro'), 'lightwake-brief-proposal:faro');
});

test('the web type and the API agree on the brief (contracts/brief.v1.keys.json)', () => {
  const contract = JSON.parse(
    readFileSync(new URL('../../../api/contracts/brief.v1.keys.json', import.meta.url), 'utf8'),
  ) as { brief: string[] };
  // the empty fixture is typed `Brief`: a field the API adds without the type fails to compile,
  // and a field the type adds without the API fails here
  assert.deepEqual(Object.keys(empty()).sort(), contract.brief);
});
