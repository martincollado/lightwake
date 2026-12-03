// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { hostname, landingDecision, sharedDomain } from './landingHost.ts';

const base = {
  landingHost: 'lightwake.example.com',
  studioOrigin: 'https://studio.lightwake.example.com',
  method: 'GET',
  search: '',
};
const on = (path: string, extra: Partial<Parameters<typeof landingDecision>[0]> = {}) =>
  landingDecision({ ...base, host: 'lightwake.example.com', path, ...extra });

test('no landing host configured: every request is the studio, as before', () => {
  for (const landingHost of [undefined, null, '', '  ']) {
    assert.deepEqual(on('/', { landingHost }), { kind: 'studio' });
    assert.deepEqual(on('/entrar', { landingHost }), { kind: 'studio' });
  }
});

test('another host (the studio itself) is never the landing', () => {
  assert.deepEqual(on('/', { host: 'studio.lightwake.example.com' }), { kind: 'studio' });
  assert.deepEqual(on('/', { host: null }), { kind: 'studio' });
});

test('the host is compared without port, case or trailing dot', () => {
  assert.equal(hostname('Lightwake.Example.com:8443'), 'lightwake.example.com');
  assert.equal(hostname('lightwake.example.com.'), 'lightwake.example.com');
  assert.equal(hostname('[::1]:4321'), '[::1]');
  assert.deepEqual(on('/', { host: 'LIGHTWAKE.example.com:443' }), { kind: 'landing' });
});

test('the landing serves its own short list', () => {
  for (const path of [
    '/',
    '/lista-de-espera',
    '/legal/privacidad',
    '/ayuda',
    '/ayuda/lienzo',
    '/api/prefs',
    '/healthz',
    '/_astro/x.js',
    '/landing/depth.png',
    '/favicon.svg',
    '/robots.txt',
    '/blog',
    '/blog/marea-baja',
    '/blog/rss.xml',
    '/sitemap.xml',
  ])
    assert.deepEqual(on(path), { kind: 'landing' }, path);
});

test('a prefix only matches whole segments', () => {
  assert.equal(on('/legalese').kind, 'redirect');
  assert.equal(on('/ayudante').kind, 'redirect');
  assert.equal(on('/blogs').kind, 'redirect');
});

test('studio pages go to the studio with a 301, path and query kept', () => {
  assert.deepEqual(on('/entrar'), {
    kind: 'redirect',
    status: 301,
    location: 'https://studio.lightwake.example.com/entrar',
  });
  assert.deepEqual(on('/invitacion/abc', { search: '?x=1&y=2' }), {
    kind: 'redirect',
    status: 301,
    location: 'https://studio.lightwake.example.com/invitacion/abc?x=1&y=2',
  });
  assert.equal(on('/p/marea-baja/lienzo', { method: 'head' }).kind, 'redirect');
  // A route added to the studio tomorrow needs no change here.
  assert.equal(
    (on('/una-ruta-nueva') as { location: string }).location,
    'https://studio.lightwake.example.com/una-ruta-nueva',
  );
});

test('anything that is not GET or HEAD keeps its method with a 308', () => {
  for (const [method, path] of [
    ['POST', '/mcp'],
    ['POST', '/oauth/register'],
    ['PUT', '/api/v1/x'],
    ['DELETE', '/api/v1/x'],
    ['POST', '/billing/webhook'],
  ] as const)
    assert.deepEqual(on(path, { method }), {
      kind: 'redirect',
      status: 308,
      location: `https://studio.lightwake.example.com${path}`,
    });
});

test('the API and OAuth discovery are not served by the landing', () => {
  assert.equal(on('/api/v1/projects').kind, 'redirect');
  assert.equal(on('/api/auth/get-session').kind, 'redirect');
  assert.equal(on('/.well-known/oauth-authorization-server').kind, 'redirect');
});

test("the mobile app's old privacy link lands on the legal page", () => {
  assert.deepEqual(on('/privacidad'), {
    kind: 'redirect',
    status: 301,
    location: '/legal/privacidad',
  });
  assert.deepEqual(on('/privacidad/'), {
    kind: 'redirect',
    status: 301,
    location: '/legal/privacidad',
  });
});

test('a studio origin on the landing host, or a broken one, turns the landing off (no loop)', () => {
  assert.deepEqual(on('/entrar', { studioOrigin: 'https://lightwake.example.com' }), {
    kind: 'studio',
  });
  assert.deepEqual(on('/entrar', { studioOrigin: 'not a url' }), { kind: 'studio' });
});

test('the landing and the studio share a domain only when the studio lives under the landing', () => {
  assert.equal(
    sharedDomain('lightwake.example.com', 'https://studio.lightwake.example.com'),
    'lightwake.example.com',
  );
  assert.equal(
    sharedDomain('www.stg.example.com:443', 'https://studio.stg.example.com'),
    'stg.example.com',
  );
  assert.equal(sharedDomain('www.example.com', 'https://studio.example.org'), null);
  assert.equal(sharedDomain('example.co.uk', 'https://other.co.uk'), null);
  assert.equal(sharedDomain(null, 'https://studio.example.com'), null);
  assert.equal(sharedDomain('landing.localhost', 'http://localhost:4321'), null);
  assert.equal(sharedDomain('127.0.0.1', 'http://studio.127.0.0.1'), null);
  assert.equal(sharedDomain('example.com', 'not a url'), null);
});
