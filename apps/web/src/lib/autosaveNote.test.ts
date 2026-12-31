// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { noteBody, noteDraft, notePatch } from './autosaveNote.ts';
import type { CineNote } from './cine.ts';

const note: CineNote = {
  id: 'n1',
  title: 'Lenses',
  body: 'Wide is near.',
  language: 'en',
  topics: ['lens'],
  indexed: true,
  created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
};

test('only the changed field travels', () => {
  const draft = { ...noteDraft(note), title: ' Glass ' };
  assert.deepEqual(notePatch('title', draft, note), { ok: true, patch: { title: 'Glass' } });
  assert.deepEqual(notePatch('topics', { ...draft, topics: 'lens, ' }, note), {
    ok: true,
    patch: {},
  });
});

test('an emptied title or text is not saved', () => {
  assert.deepEqual(notePatch('body', { ...noteDraft(note), body: '  ' }, note), { ok: false });
});

test('the whole note keeps what was not touched', () => {
  assert.deepEqual(noteBody(note, { language: 'es' }), {
    title: 'Lenses',
    body: 'Wide is near.',
    language: 'es',
    topics: ['lens'],
  });
});
