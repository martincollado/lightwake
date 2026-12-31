// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { narratorDraft, narratorPatch } from './autosaveNarrator.ts';
import type { Narrator } from './narrators.ts';

const ana = {
  id: 'n1',
  name: 'Ana',
  kind: 'ai',
  ai_voice_id: 'abc123',
  ai_model: null,
  notes: null,
  archived: false,
  projects: 0,
} as unknown as Narrator;
const draft = narratorDraft(ana);

test('an emptied name is not saved and an unchanged one sends nothing', () => {
  assert.deepEqual(narratorPatch('name', { ...draft, name: '  ' }, ana), {
    ok: false,
    problem: 'name',
  });
  assert.deepEqual(narratorPatch('name', { ...draft, name: 'Ana ' }, ana), {
    ok: true,
    patch: {},
  });
});

test('an AI voice needs a well-formed id; a person drops it', () => {
  const speech = (over: object) => ({ ...draft, speech: { ...draft.speech, ...over } });
  assert.deepEqual(narratorPatch('speech', speech({ voice: '' }), ana), {
    ok: false,
    problem: 'voiceMissing',
  });
  assert.deepEqual(narratorPatch('speech', speech({ voice: 'a-b' }), ana), {
    ok: false,
    problem: 'voiceInvalid',
  });
  assert.deepEqual(narratorPatch('speech', speech({ kind: 'human' }), ana), {
    ok: true,
    patch: { kind: 'human', ai_voice_id: null, ai_model: null },
  });
  assert.deepEqual(narratorPatch('speech', speech({}), ana), { ok: true, patch: {} });
});
