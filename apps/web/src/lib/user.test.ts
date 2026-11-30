// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { initials, toSessionUser } from './user.ts';

test('toSessionUser keeps the Google photo and trims fields', () => {
  assert.deepEqual(
    toSessionUser({ name: ' Ana Pérez ', email: ' a@example.com ', image: ' https://lh3/x ' }),
    { name: 'Ana Pérez', email: 'a@example.com', image: 'https://lh3/x' },
  );
});

test('toSessionUser falls back to the email local part and a null image', () => {
  assert.deepEqual(toSessionUser({ name: '', email: 'ana@example.com', image: '' }), {
    name: 'ana',
    email: 'ana@example.com',
    image: null,
  });
});

test('toSessionUser is null without a user or an email', () => {
  assert.equal(toSessionUser(null), null);
  assert.equal(toSessionUser({ name: 'A', email: '  ' }), null);
});

test('initials: two words, one word, email fallback', () => {
  assert.equal(initials({ name: 'martin collado ruiz', email: 'm@example.com' }), 'MR');
  assert.equal(initials({ name: 'Ana', email: 'a@example.com' }), 'A');
  assert.equal(initials({ name: '', email: 'zeta@example.com' }), 'Z');
});
