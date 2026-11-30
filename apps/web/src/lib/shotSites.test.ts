// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  addAlternativeOps,
  alternativeChoices,
  realityPayload,
  removeOps,
  setPrimaryOps,
  sitesOfShot,
} from './shotSites.ts';
import type { SiteLocation } from './types.ts';

const site = (id: string, name: string, links: [string, string][] = []): SiteLocation => ({
  id,
  slug: name.toLowerCase(),
  name,
  map_query: null,
  lat: null,
  lon: null,
  timezone: 'Europe/Madrid',
  public: true,
  access: null,
  has_tide_source: false,
  notes: null,
  reality: 'to_check',
  shots: links.map(([code, role]) => ({
    code,
    what: '',
    start_s: null,
    end_s: null,
    reality: 'to_check',
    role,
    frame_asset: null,
  })),
});

const SITES = [
  site('a', 'Faro', [['1.1', 'primary']]),
  site('b', 'Muelle', [
    ['1.1', 'alternative'],
    ['1.2', 'primary'],
  ]),
  site('c', 'Almacén'),
  site('d', 'Playa', [['1.1', 'alternative']]),
];

test('sitesOfShot reads the primary and the plan B places of one shot', () => {
  const now = sitesOfShot(SITES, '1.1');
  assert.equal(now.primary?.id, 'a');
  assert.deepEqual(
    now.alternatives.map((s) => s.id),
    ['b', 'd'],
  );
  assert.deepEqual(sitesOfShot(SITES, '9.9'), { primary: null, alternatives: [] });
  assert.equal(sitesOfShot(SITES, '1.2').primary?.id, 'b');
});

test('changing the primary links the new one and takes the old one off', () => {
  const now = sitesOfShot(SITES, '1.1');
  assert.deepEqual(setPrimaryOps(now, 'c'), [
    { op: 'link', siteId: 'c', role: 'primary' },
    { op: 'unlink', siteId: 'a' },
  ]);
  assert.deepEqual(setPrimaryOps(now, 'a'), []); // same site: nothing to do
  assert.deepEqual(setPrimaryOps(now, ''), [{ op: 'unlink', siteId: 'a' }]);
  const none = sitesOfShot(SITES, '2.1');
  assert.deepEqual(setPrimaryOps(none, 'c'), [{ op: 'link', siteId: 'c', role: 'primary' }]);
  assert.deepEqual(setPrimaryOps(none, ''), []);
});

test('a plan B is added once and never the primary', () => {
  const now = sitesOfShot(SITES, '1.1');
  assert.deepEqual(addAlternativeOps(now, 'c'), [{ op: 'link', siteId: 'c', role: 'alternative' }]);
  assert.deepEqual(addAlternativeOps(now, 'a'), []);
  assert.deepEqual(addAlternativeOps(now, 'b'), []);
  assert.deepEqual(addAlternativeOps(now, ''), []);
  assert.deepEqual(removeOps('b'), [{ op: 'unlink', siteId: 'b' }]);
});

test('only free sites are offered as plan B', () => {
  const now = sitesOfShot(SITES, '1.1');
  assert.deepEqual(
    alternativeChoices(SITES, now).map((s) => s.id),
    ['c'],
  );
});

test('the reality body carries today for a checked state and nothing for «por comprobar»', () => {
  assert.deepEqual(realityPayload('safe', '  barandilla revisada ', '2026-11-24'), {
    status: 'safe',
    note: 'barandilla revisada',
    checked_on: '2026-11-24',
  });
  assert.deepEqual(realityPayload('permit', '', '2026-11-24'), {
    status: 'permit',
    note: null,
    checked_on: '2026-11-24',
  });
  assert.deepEqual(realityPayload('changed', 'x', '2026-11-24').checked_on, '2026-11-24');
  assert.deepEqual(realityPayload('to_check', 'pendiente', '2026-11-24'), {
    status: 'to_check',
    note: 'pendiente',
    checked_on: null,
  });
});

test('a note fixed on an already checked state keeps its check date; a new state gets today', () => {
  const saved = { status: 'safe', checked_on: '2026-11-03' };
  assert.equal(
    realityPayload('safe', 'nota corregida', '2026-11-24', saved).checked_on,
    '2026-11-03',
  );
  assert.equal(realityPayload('permit', 'x', '2026-11-24', saved).checked_on, '2026-11-24');
  // a saved state without a date never had a check: today
  assert.equal(
    realityPayload('safe', 'x', '2026-11-24', { status: 'safe', checked_on: null }).checked_on,
    '2026-11-24',
  );
  // going back to «por comprobar» clears the date whatever was saved
  assert.equal(realityPayload('to_check', '', '2026-11-24', saved).checked_on, null);
});
