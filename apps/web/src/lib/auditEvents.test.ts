// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  auditEnv,
  buildAuditRow,
  callerOf,
  cleanIp,
  INSERT_SQL,
  loginMethod,
  recordAuditEvent,
} from './auditEvents.ts';

test('the sign-in method comes from the endpoint path', () => {
  assert.equal(loginMethod('/callback/google'), 'google');
  assert.equal(loginMethod('/callback/github'), 'github');
  assert.equal(loginMethod('/oauth2/callback/oidc'), 'oidc');
  assert.equal(loginMethod('/magic-link/verify'), 'magic_link');
  assert.equal(loginMethod('/one-tap/callback'), 'one_tap');
  assert.equal(loginMethod('/review-login/sign-in'), 'store_review');
  assert.equal(loginMethod('/sign-in/social'), null);
  assert.equal(loginMethod('/get-session'), null);
});

test('the row is validated: address, lengths, emails and credentials never reach it', () => {
  const { params } = buildAuditRow(
    {
      action: 'auth.login',
      outcome: 'failure',
      actorId: 'u-1',
      ip: 'not an ip',
      userAgent: `ua\0${'x'.repeat(999)}`,
      requestId: 'r'.repeat(100),
      metadata: { method: 'google', reason: 'bad for ana@example.com', access_token: 'secret' },
    },
    new Date('2026-12-14T10:00:00Z'),
    'stg',
  );
  const [
    ,
    at,
    product,
    env,
    category,
    action,
    outcome,
    actorType,
    actorId,
    requestId,
    ip,
    ua,
    meta,
  ] = params;
  assert.deepEqual(
    [product, env, category, action, outcome],
    ['lightwake', 'stg', 'security', 'auth.login', 'failure'],
  );
  assert.equal(at instanceof Date, true);
  assert.deepEqual([actorType, actorId, ip], ['user', 'u-1', null]);
  assert.equal(String(ua).length, 256);
  assert.equal(String(requestId).length, 64);
  const metadata = JSON.parse(String(meta));
  assert.deepEqual(metadata, { method: 'google', reason: 'bad for [email]' });
});

test('an anonymous event has no actor; addresses are parsed', () => {
  const { params } = buildAuditRow({
    action: 'auth.login',
    outcome: 'failure',
    ip: '[2001:db8::1]',
  });
  assert.equal(params[7], 'anonymous');
  assert.equal(params[8], null);
  assert.equal(params[10], '2001:db8::1');
  assert.equal(cleanIp('203.0.113.9'), '203.0.113.9');
  assert.equal(cleanIp('-'), null);
  assert.equal(cleanIp(null), null);
});

test('the environment label defaults to dev and only takes a short slug', () => {
  assert.equal(
    auditEnv(() => undefined),
    'dev',
  );
  assert.equal(
    auditEnv(() => ' PRO '),
    'pro',
  );
  assert.equal(
    auditEnv(() => 'has space'),
    'dev',
  );
});

test('an insert-only statement: no RETURNING, no SELECT', () => {
  assert.match(INSERT_SQL, /^INSERT INTO audit_events/);
  assert.doesNotMatch(INSERT_SQL, /RETURNING|SELECT/i);
});

test('writing never throws, and a failure is one warning line', async () => {
  const warnings: string[] = [];
  const original = console.warn;
  console.warn = (m: string) => warnings.push(m);
  try {
    const calls: unknown[][] = [];
    await recordAuditEvent(
      {
        query: async (sql, params) => {
          calls.push([sql, params]);
        },
      },
      { action: 'auth.logout', outcome: 'success', actorId: 'u-1' },
    );
    assert.equal(calls.length, 1);
    await recordAuditEvent(
      {
        query: async () => {
          throw new Error('permission denied');
        },
      },
      { action: 'auth.logout', outcome: 'success' },
    );
    assert.equal(warnings.length, 1);
    assert.match(warnings[0] ?? '', /audit_write_failed action=auth.logout/);
  } finally {
    console.warn = original;
  }
});

test('a valid incoming request id is kept, a strange one is not', () => {
  const ok = new Headers({ 'x-request-id': 'abc-12345678', 'user-agent': 'ua' });
  assert.deepEqual(callerOf(ok, '203.0.113.1'), {
    ip: '203.0.113.1',
    userAgent: 'ua',
    requestId: 'abc-12345678',
  });
  assert.equal(callerOf(new Headers({ 'x-request-id': 'bad id' }), null).requestId, null);
});

test('the first sign-in of a new login says new_user, the next ones do not', async () => {
  const { consumeNewUser, noteNewUser } = await import('./authAudit.ts');
  noteNewUser({ id: 'u-new' });
  assert.equal(consumeNewUser('u-new'), true);
  assert.equal(consumeNewUser('u-new'), false);
  assert.equal(consumeNewUser('u-old'), false);
});
