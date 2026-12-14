// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { getMessages } from './i18n/index.ts';
import { loginErrorKey, loginRedirectFor, suspendedPage } from './loginError.ts';

test('no error param means no error state', () => {
  assert.equal(loginErrorKey(null), null);
  assert.equal(loginErrorKey(''), null);
});

test('a refused email gets its own state, also when Better Auth reports a closed sign-up', () => {
  assert.equal(loginErrorKey('not_allowed'), 'not_allowed');
  assert.equal(loginErrorKey('signup_disabled'), 'not_allowed');
  assert.equal(loginErrorKey('SIGNUP_DISABLED'), 'not_allowed');
  // the admission hook (auth.ts) refused to create the login
  assert.equal(loginErrorKey('unable_to_create_user'), 'not_allowed');
});

test('other codes stay generic, the API being down stays its own state', () => {
  assert.equal(loginErrorKey('api_down'), 'api_down');
  assert.equal(loginErrorKey('state_mismatch'), 'failed');
});

test('the middleware sends a 403 to the not-allowed state and a 401 to a plain sign-in', () => {
  assert.equal(loginRedirectFor(403), '/entrar?error=not_allowed');
  assert.equal(loginRedirectFor(401), '/entrar');
});

test('the not-allowed state is worded in both catalogs, apart from the generic one', () => {
  for (const locale of ['es', 'en'] as const) {
    const { errors } = getMessages(locale).login;
    assert.ok(errors.not_allowed.title && errors.not_allowed.body);
    assert.notEqual(errors.not_allowed.body, errors.failed.body);
    assert.notEqual(errors.not_allowed.title, errors.failed.title);
  }
});

test('a suspension has its own page; any other refusal does not', () => {
  assert.equal(
    suspendedPage({ status: 403, code: 'account_suspended' }),
    '/suspendido?motivo=cuenta',
  );
  assert.equal(
    suspendedPage({ status: 403, code: 'workspace_suspended' }),
    '/suspendido?motivo=espacio',
  );
  assert.equal(suspendedPage({ status: 403, code: 'forbidden' }), null);
  assert.equal(suspendedPage({ status: 401, code: 'account_suspended' }), null);
});

test('the suspended page is worded in both catalogs', () => {
  for (const locale of ['es', 'en'] as const) {
    const { suspended } = getMessages(locale);
    assert.ok(suspended.account.title && suspended.workspace.title);
    assert.ok(suspended.contact.includes('{email}'));
  }
});
