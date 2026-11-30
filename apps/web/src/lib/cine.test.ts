// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  cineClient,
  cleanQuery,
  formatTopics,
  hasPendingIndex,
  isNoteSource,
  noteInput,
  parseTabState,
  parseTopics,
  safeUrl,
  tabQuery,
} from './cine.ts';

test('cleanQuery trims, collapses spaces and enforces the minimum and maximum', () => {
  assert.equal(cleanQuery('  rule   of thirds '), 'rule of thirds');
  assert.equal(cleanQuery(' a '), null);
  assert.equal(cleanQuery('x'.repeat(400))?.length, 300);
});

test('safeUrl keeps only http(s) links', () => {
  assert.equal(safeUrl('https://x.org/a'), 'https://x.org/a');
  assert.equal(safeUrl('javascript:alert(1)'), null);
  assert.equal(safeUrl(null), null);
});

test('search calls /v1/cine/search with the query and limit', async () => {
  const seen: string[] = [];
  const api = {
    raw: async (path: string) => {
      seen.push(path);
      return new Response(JSON.stringify({ query: 'fog', mode: 'lexical', results: [] }));
    },
  } as unknown as Parameters<typeof cineClient>[0];
  const out = await cineClient(api).search('fog & mist', 5);
  assert.equal(seen[0], '/v1/cine/search?q=fog+%26+mist&limit=5');
  assert.equal(out.mode, 'lexical');
});

test('parseTopics trims, drops empties and repeats, keeps first spelling', () => {
  assert.deepEqual(parseTopics(' drone ,  golden  hour,, Drone ;light\nlenses'), [
    'drone',
    'golden hour',
    'light',
    'lenses',
  ]);
  assert.deepEqual(parseTopics('  '), []);
  assert.equal(formatTopics(['a', 'b']), 'a, b');
});

test('parseTabState reads the tab and note from the query string', () => {
  assert.deepEqual(parseTabState(''), { tab: 'search', note: null });
  assert.deepEqual(parseTabState('?tab=notes'), { tab: 'notes', note: null });
  assert.deepEqual(parseTabState('?tab=notes&note=abc'), { tab: 'notes', note: 'abc' });
  assert.deepEqual(parseTabState('?note=abc'), { tab: 'notes', note: 'abc' });
  assert.deepEqual(parseTabState('?tab=other'), { tab: 'search', note: null });
});

test('tabQuery round-trips through parseTabState', () => {
  assert.equal(tabQuery('search'), '');
  assert.equal(tabQuery('notes'), '?tab=notes');
  assert.deepEqual(parseTabState(tabQuery('notes', 'a b')), { tab: 'notes', note: 'a b' });
});

test('isNoteSource tells private notes from corpus documents', () => {
  assert.equal(isNoteSource({ kind: 'note' }), true);
  assert.equal(isNoteSource({ kind: 'document' }), false);
  assert.equal(isNoteSource({}), false);
});

test('hasPendingIndex is true while any note is not indexed', () => {
  assert.equal(hasPendingIndex([]), false);
  assert.equal(hasPendingIndex([{ indexed: true }, { indexed: false }]), true);
});

test('noteInput needs a title and body and parses the topics', () => {
  assert.equal(noteInput({ title: ' ', body: 'x', language: 'es', topics: '' }), null);
  assert.deepEqual(noteInput({ title: ' T ', body: ' B ', language: 'en', topics: 'a, b' }), {
    title: 'T',
    body: 'B',
    language: 'en',
    topics: ['a', 'b'],
  });
});

test('note client calls the notes endpoints', async () => {
  const seen: string[] = [];
  const api = {
    raw: async (path: string, init?: RequestInit) => {
      seen.push(`${init?.method ?? 'GET'} ${path}`);
      return new Response(init?.method === 'DELETE' ? null : '[]', {
        status: init?.method === 'DELETE' ? 204 : 200,
      });
    },
  } as unknown as Parameters<typeof cineClient>[0];
  const c = cineClient(api);
  await c.listNotes();
  await c.deleteNote('a/b');
  assert.deepEqual(seen, ['GET /v1/cine/notes', 'DELETE /v1/cine/notes/a%2Fb']);
});
