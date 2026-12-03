// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  codeMatches,
  field,
  hashCode,
  isReservedTestEmail,
  isReviewEmail,
  normaliseCode,
  reviewLoginConfig,
  safeCallback,
} from './reviewLogin.ts';

const CODE = 'K7QF2-M9XRT-B4WZH-P3NDV';
const vars = (over: Record<string, string | undefined> = {}) => {
  const all: Record<string, string | undefined> = {
    REVIEW_LOGIN_EMAIL: 'Revision@Demo.Lightwake.TEST',
    REVIEW_LOGIN_CODE_SHA256: hashCode(CODE),
    REVIEW_LOGIN_EXPIRES: '2099-01-01T00:00:00Z',
    ...over,
  };
  return (name: string) => all[name];
};

test('off when nothing is configured', () => {
  assert.equal(
    reviewLoginConfig(() => undefined),
    null,
  );
});

test('reads a complete configuration, email lower-cased', () => {
  const config = reviewLoginConfig(vars());
  assert.ok(config);
  assert.equal(config.email, 'revision@demo.lightwake.test');
  assert.equal(config.expires.toISOString(), '2099-01-01T00:00:00.000Z');
});

test('refuses an address outside the reserved test domains', () => {
  assert.equal(reviewLoginConfig(vars({ REVIEW_LOGIN_EMAIL: 'reviewer@gmail.com' })), null);
  assert.equal(reviewLoginConfig(vars({ REVIEW_LOGIN_EMAIL: 'test' })), null);
});

test('refuses a partial or malformed configuration', () => {
  assert.equal(reviewLoginConfig(vars({ REVIEW_LOGIN_CODE_SHA256: undefined })), null);
  assert.equal(reviewLoginConfig(vars({ REVIEW_LOGIN_CODE_SHA256: 'abc' })), null);
  assert.equal(reviewLoginConfig(vars({ REVIEW_LOGIN_EXPIRES: 'soon' })), null);
});

test('the code is typed without caring about case, spaces or dashes', () => {
  assert.equal(normaliseCode(' k7qf2 m9xrt-b4wzh p3ndv '), 'K7QF2M9XRTB4WZHP3NDV');
  const config = reviewLoginConfig(vars());
  assert.ok(config);
  assert.equal(codeMatches(config, 'k7qf2m9xrtb4wzhp3ndv'), true);
  assert.equal(codeMatches(config, 'K7QF2-M9XRT-B4WZH-P3NDW'), false);
  assert.equal(codeMatches(config, ''), false);
});

test('only the configured account, and only before it expires', () => {
  const config = reviewLoginConfig(vars());
  assert.equal(isReviewEmail(config, ' REVISION@demo.lightwake.test '), true);
  assert.equal(isReviewEmail(config, 'someone@demo.lightwake.test'), false);
  assert.equal(
    isReviewEmail(config, 'revision@demo.lightwake.test', new Date('2099-01-02')),
    false,
  );
  assert.equal(isReviewEmail(null, 'revision@demo.lightwake.test'), false);
});

test('a callback is only ever a path on this origin', () => {
  assert.equal(safeCallback('/oauth/authorize?client_id=x'), '/oauth/authorize?client_id=x');
  assert.equal(safeCallback('https://evil.example/'), '/');
  assert.equal(safeCallback('//evil.example/'), '/');
  assert.equal(safeCallback('/\\evil.example/'), '/');
  assert.equal(safeCallback(undefined), '/');
});

test('body fields are bounded strings', () => {
  assert.equal(field({ email: 'a@b.test' }, 'email', 320), 'a@b.test');
  assert.equal(field({ email: 42 }, 'email', 320), '');
  assert.equal(field({ code: 'x'.repeat(65) }, 'code', 64), '');
  assert.equal(field(null, 'email', 320), '');
});

test('reserved test domains are never mailed, configured or not, expired or not', () => {
  assert.equal(isReservedTestEmail('revision@demo.lightwake.test'), true);
  assert.equal(isReservedTestEmail(' X@Y.EXAMPLE '), true);
  assert.equal(isReservedTestEmail('a@b.invalid'), true);
  assert.equal(isReservedTestEmail('martin@lightwake.app'), false);
  assert.equal(isReservedTestEmail('test'), false);
});
