// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { archiveHref, pageParam, postDate, readingMinutes } from './view.ts';

test('dates in the frame locale, Madrid time', () => {
  assert.equal(postDate('2026-12-31T23:30:00Z', 'es'), '1 de enero de 2027');
  assert.equal(postDate('2026-12-01T10:00:00Z', 'en'), 'December 1, 2026');
  assert.equal(postDate('nope', 'es'), '');
});

test('reading minutes only when sane', () => {
  assert.equal(readingMinutes({ readingMinutes: 6 }), 6);
  assert.equal(readingMinutes({ readingMinutes: 0 }), null);
  assert.equal(readingMinutes({ readingMinutes: 2.5 }), null);
  assert.equal(readingMinutes({ readingMinutes: null }), null);
});

test('page param and archive links', () => {
  assert.equal(pageParam('3'), 3);
  for (const bad of [null, '0', '-1', 'x', '1000', '01']) assert.equal(pageParam(bad), 1);
  assert.equal(archiveHref({}), '/blog');
  assert.equal(archiveHref({ category: 'casos', page: 2 }), '/blog?categoria=casos&page=2');
});
