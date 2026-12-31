// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { planScript, samePlan, scriptWrites, splitScript } from './pasteScript.ts';

const block = (code: string, text = '') => ({ code, text, updated_at: `rev-${code}` });
const summary = (script: string, blocks: ReturnType<typeof block>[]) =>
  planScript(script, blocks).rows.map((r) => `${r.code} ${r.kind} ${r.text}`);

test('blank lines split, single breaks stay, CRLF and space-only lines are handled', () => {
  const script = '\r\n  The lamp is lit.  \r\nIt rains.\r\n\r\n \t \r\n\r\nNobody answers.\r\n\r\n';
  assert.deepEqual(
    splitScript(script).map((p) => p.text),
    ['The lamp is lit.\nIt rains.', 'Nobody answers.'],
  );
  assert.deepEqual(splitScript(' \n \n'), []);
});

test('paragraphs fill the blocks without text, in code order, and never the others', () => {
  const blocks = [block('V10'), block('V2', 'Kept'), block('V1'), block('V3', '  ')];
  const plan = planScript('a\n\nb\n\nc', blocks);
  assert.deepEqual(summary('a\n\nb\n\nc', blocks), ['V1 fill a', 'V3 fill b', 'V10 fill c']);
  assert.deepEqual(plan.locked, ['V2']);
  assert.deepEqual(plan.empty, []);
});

test('extra paragraphs become new blocks after the last code', () => {
  assert.deepEqual(summary('a\n\nb\n\nc', [block('V1'), block('V4', 'x')]), [
    'V1 fill a',
    'V5 new b',
    'V6 new c',
  ]);
  assert.deepEqual(summary('a', []), ['V1 new a']);
});

test('fewer paragraphs than empty blocks leaves the rest listed', () => {
  assert.deepEqual(planScript('a', [block('V1'), block('V2'), block('V3')]).empty, ['V2', 'V3']);
});

test('a prefix targets its block, reserved before the unprefixed ones', () => {
  const blocks = [block('V1'), block('V2'), block('V3', 'Kept')];
  assert.deepEqual(summary('first\n\nv1: second\n\nV3. third', blocks), [
    'V1 fill second',
    'V2 fill first',
    'V3 skipped third',
  ]);
  const plan = planScript('V1: a\n\nV1: b\n\nV3: c', blocks);
  assert.deepEqual(
    plan.rows.map((r) => r.reason),
    [undefined, 'repeated', 'has-text'],
  );
  assert.deepEqual(plan.empty, ['V2']);
});

test('a prefix may name a block that does not exist; new codes step over it', () => {
  assert.deepEqual(summary('V3: c\n\na\n\nb\n\nd', [block('V1'), block('V2')]), [
    'V1 fill a',
    'V2 fill b',
    'V3 new c',
    'V4 new d',
  ]);
});

test('only a real prefix is read as one', () => {
  for (const text of ['V3.2 is a cue', 'V3.ending', 'V0: zero', 'Verse 1: no']) {
    assert.deepEqual(splitScript(text), [{ target: null, text }]);
  }
  assert.deepEqual(splitScript('V3:\nbelow'), [{ target: 3, text: 'below' }]);
  assert.deepEqual(splitScript('V3:'), []);
});

test('the write carries code, text and the revision of existing blocks only', () => {
  const blocks = [block('V1'), block('V2', 'Kept')];
  assert.deepEqual(scriptWrites(planScript('a\n\nb\n\nV2: c', blocks), blocks), [
    { code: 'V1', text: 'a', expected_updated_at: 'rev-V1' },
    { code: 'V3', text: 'b' },
  ]);
});

test('a plan changes when a target block gets text meanwhile', () => {
  const before = planScript('a', [block('V1'), block('V2')]);
  assert.ok(samePlan(before, planScript('a', [block('V1'), block('V2')])));
  assert.ok(!samePlan(before, planScript('a', [block('V1', 'taken'), block('V2')])));
});
