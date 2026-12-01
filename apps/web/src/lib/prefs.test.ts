// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import test from 'node:test';
import { resolveLocale } from './i18n/index.ts';
import { hasSessionCookie, wantsAccountLanguage } from './prefs.ts';

test('hasSessionCookie: plain and __Secure- prefixed Better Auth cookie', () => {
  assert.equal(hasSessionCookie('rd_theme=dark; better-auth.session_token=abc.def'), true);
  assert.equal(hasSessionCookie('__Secure-better-auth.session_token=abc'), true);
  assert.equal(hasSessionCookie('rd_lang=en; x=better-auth.session_tokenish'), false);
  assert.equal(hasSessionCookie('rd_theme=dark'), false);
  assert.equal(hasSessionCookie(null), false);
});

test('wantsAccountLanguage: only a session without an explicit locale cookie', () => {
  assert.equal(wantsAccountLanguage({ hasSession: true }), true);
  assert.equal(wantsAccountLanguage({ localeCookie: 'en', hasSession: true }), false);
  assert.equal(wantsAccountLanguage({ localeCookie: 'xx', hasSession: true }), true);
  assert.equal(wantsAccountLanguage({ hasSession: false }), false);
});

test('precedence: cookie > account > Accept-Language > Spanish', () => {
  // The reported bug: Spanish account, English browser, no cookie.
  assert.equal(resolveLocale({ account: 'es', acceptLanguage: 'en-GB' }), 'es');
  assert.equal(resolveLocale({ cookie: 'en', account: 'es', acceptLanguage: 'es' }), 'en');
  assert.equal(resolveLocale({ account: null, acceptLanguage: 'en-GB' }), 'en');
  assert.equal(resolveLocale({ account: 'fr', acceptLanguage: 'fr' }), 'es');
});
