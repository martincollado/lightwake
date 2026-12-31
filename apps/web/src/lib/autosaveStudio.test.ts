// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { directionPatch, textPatch } from './autosaveStudio.ts';

test('an untouched text is no save', () => {
  assert.deepEqual(textPatch('note', 'a', 'a'), { ok: true, patch: {} });
  assert.deepEqual(textPatch('body', 'b', 'a'), { ok: true, patch: { body: 'b' } });
  assert.deepEqual(directionPatch(' slower ', 'slower'), { ok: true, patch: {} });
});

test('an emptied indication is cleared', () => {
  assert.deepEqual(directionPatch('  ', 'slower'), { ok: true, patch: { direction: null } });
  assert.deepEqual(directionPatch('', null), { ok: true, patch: {} });
});
