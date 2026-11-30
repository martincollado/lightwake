// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  googleButtonConfig,
  hasGoogleClientId,
  oneTapErrorKey,
  prefersRedirectSignIn,
} from './one-tap.ts';

test('the Google button needs a client ID', () => {
  assert.equal(hasGoogleClientId(null), false);
  assert.equal(hasGoogleClientId('  '), false);
  assert.equal(hasGoogleClientId('123.apps.googleusercontent.com'), true);
});

test('the button follows the page theme and the width limits of Google', () => {
  assert.equal(googleButtonConfig('dark', 440, 'es').theme, 'filled_black');
  assert.equal(googleButtonConfig('light', 440, 'en').theme, 'outline');
  assert.equal(googleButtonConfig('dark', 440, 'es').width, 400);
  assert.equal(googleButtonConfig('dark', 120, 'es').width, 200);
  assert.equal(googleButtonConfig('dark', 0, 'es').width, 320);
  assert.equal(googleButtonConfig('dark', 327, 'en').locale, 'en');
});

test('a refused account gets the same not-allowed state as the redirect flow', () => {
  assert.equal(oneTapErrorKey(403), 'not_allowed');
  assert.equal(oneTapErrorKey(401), 'not_allowed'); // the admission hook refused the login
  assert.equal(oneTapErrorKey(400), 'failed');
  assert.equal(oneTapErrorKey(undefined), 'failed');
});

test("a touch device signs in with the redirect, not with Google's popup button", () => {
  const media = (coarse: boolean) => (query: string) => ({
    matches: query === '(pointer: coarse)' && coarse,
  });
  assert.equal(prefersRedirectSignIn(media(true)), true);
  assert.equal(prefersRedirectSignIn(media(false)), false);
  assert.equal(prefersRedirectSignIn(undefined), false);
});
