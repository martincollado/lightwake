// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { capPatch, checklistPatch, mergeCaps, sunPatch, sunText } from './autosaveSettings.ts';

const lists = { before_leaving: ['Batteries'], sounds: [], permits: [] };

test('a list sends its clean lines, and nothing when only blanks changed', () => {
  assert.deepEqual(
    checklistPatch('before_leaving', { ...lists, before_leaving: ['Batteries', '  '] }, lists),
    { ok: true, patch: {} },
  );
  assert.deepEqual(checklistPatch('sounds', { ...lists, sounds: [' Room tone ', ''] }, lists), {
    ok: true,
    patch: { sounds: ['Room tone'] },
  });
  assert.equal(checklistPatch('sounds', { ...lists, sounds: ['x'.repeat(301)] }, lists).ok, false);
});

const sun = { night: -6, blue: -4, golden: 6, low: 10 };

test('sun limits save only when the four are in order, and only what changed', () => {
  assert.deepEqual(sunPatch({ ...sunText(sun), golden: '5,5' }, sun), {
    ok: true,
    patch: { golden: 5.5 },
  });
  assert.deepEqual(sunPatch(sunText(sun), sun), { ok: true, patch: {} });
  assert.deepEqual(sunPatch({ ...sunText(sun), golden: '' }, sun), {
    ok: false,
    problem: 'invalid',
  });
  assert.deepEqual(sunPatch({ ...sunText(sun), golden: '-5' }, sun), {
    ok: false,
    problem: 'order',
  });
});

test('a cap is a whole number; emptied it goes back to the default', () => {
  const caps = { default: 10, writer: 5 };
  assert.deepEqual(capPatch('writer', '5', caps), { ok: true, patch: {} });
  assert.deepEqual(capPatch('writer', '', caps), { ok: true, patch: { writer: null } });
  assert.deepEqual(capPatch('director', '3', caps), { ok: true, patch: { director: 3 } });
  assert.equal(capPatch('writer', '1.5', caps).ok, false);
  assert.deepEqual(mergeCaps(caps, { writer: null, director: 3 }), { default: 10, director: 3 });
});
