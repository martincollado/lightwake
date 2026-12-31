// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { frameStylePatch, requiredName } from './autosaveFields.ts';

test('a required name is never emptied', () => {
  assert.deepEqual(requiredName('  ', 'Camera'), { ok: false });
  assert.deepEqual(requiredName(' Camera ', 'Camera'), { ok: true, patch: {} });
  assert.deepEqual(requiredName('Sound', 'Camera'), { ok: true, patch: { name: 'Sound' } });
});

test('an own style needs text; a preset does not touch it', () => {
  const row = { preset: 'custom' as const, text: 'Grainy' };
  assert.deepEqual(frameStylePatch({ preset: 'custom', text: ' ' }, row), { ok: false });
  assert.deepEqual(frameStylePatch({ preset: 'custom', text: 'Grainy ' }, row), {
    ok: true,
    patch: {},
  });
  assert.deepEqual(frameStylePatch({ preset: 'wireframe', text: '' }, row), {
    ok: true,
    patch: { frame_style_preset: 'wireframe' },
  });
  assert.deepEqual(frameStylePatch({ preset: 'custom', text: 'Warm' }, row), {
    ok: true,
    patch: { frame_style_preset: 'custom', frame_style: 'Warm' },
  });
});
