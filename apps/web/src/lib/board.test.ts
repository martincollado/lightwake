// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  boardCopy,
  buildSiteRows,
  countShotFindings,
  formatShotRange,
  frameAssetId,
  goldenStart,
  nextSelection,
  selectionPayload,
  shotDetailOf,
  shotFields,
  shotPageHref,
  sortCodes,
} from './board.ts';
import type { LocationSun, ProjectDoc, Shot, SiteLocation } from './types.ts';

const location = (id: string, patch: Partial<SiteLocation> = {}): SiteLocation => ({
  id,
  slug: id,
  name: `Site ${id}`,
  map_query: null,
  lat: 43.7,
  lon: -3.8,
  timezone: 'Europe/Madrid',
  public: true,
  access: null,
  has_tide_source: false,
  notes: null,
  reality: 'safe',
  shots: [],
  ...patch,
});

const sun = (start: string): LocationSun =>
  ({
    timezone: 'Europe/Madrid',
    windows: [
      { kind: 'blue', start: '2026-11-25T07:00:00+01:00', end: '2026-11-25T07:30:00+01:00' },
      { kind: 'golden', start, end: '2026-11-25T08:30:00+01:00' },
    ],
  }) as unknown as LocationSun;

const shot = (patch: Partial<Shot> = {}): Shot =>
  ({
    code: '2.6',
    start_s: 99,
    end_s: 109,
    group: null,
    what: 'La subasta',
    site: null,
    light: null,
    sound: null,
    locations: [],
    frame: null,
    ...patch,
  }) as Shot;

test('sortCodes orders numerically by part and order', () => {
  assert.deepEqual(sortCodes(['2.1', '1.10', '1.2', '1.1']), ['1.1', '1.2', '1.10', '2.1']);
});

test('goldenStart formats the first golden window in the place zone', () => {
  assert.equal(goldenStart(sun('2026-11-25T07:42:00+01:00'), 'es'), '07:42');
  assert.equal(goldenStart({ windows: [], timezone: 'Europe/Madrid' }, 'es'), null);
  assert.equal(goldenStart(null, 'es'), null);
});

test('buildSiteRows keeps API order, sorts codes and omits the sun without coordinates', () => {
  const rows = buildSiteRows(
    [
      location('a', {
        shots: [{ code: '1.3' }, { code: '1.1' }] as SiteLocation['shots'],
      }),
      location('b', { lat: null, lon: null }),
    ],
    { a: sun('2026-11-25T07:42:00+01:00'), b: sun('2026-11-25T07:42:00+01:00') },
    'es',
  );
  assert.deepEqual(
    rows.map((r) => r.id),
    ['a', 'b'],
  );
  assert.deepEqual(rows[0]?.shotCodes, ['1.1', '1.3']);
  assert.equal(rows[0]?.golden, '07:42');
  assert.equal(rows[1]?.hasCoords, false);
  assert.equal(rows[1]?.golden, null);
});

test('selection toggles and the payload carries the shot codes', () => {
  const rows = buildSiteRows(
    [location('a', { shots: [{ code: '2.6' }] as SiteLocation['shots'] })],
    {},
    'en',
  );
  assert.equal(nextSelection(null, 'a'), 'a');
  assert.equal(nextSelection('a', 'a'), null);
  assert.deepEqual(selectionPayload(rows, 'a'), { id: 'a', shotCodes: ['2.6'] });
  assert.equal(selectionPayload(rows, 'gone'), null);
  assert.equal(selectionPayload(rows, null), null);
});

test('formatShotRange gives range and length, or a dash', () => {
  const s = (n: string) => `${n} s`;
  assert.equal(formatShotRange(99, 109, s), '1:39 – 1:49 · 10 s');
  assert.equal(formatShotRange(null, 109, s), '—');
});

test('shotFields lists only the fields that are present', () => {
  const fields = shotFields(shot({ light: ' Interior ', sound: '', locations: ['Lonja'] }));
  assert.deepEqual(fields, [
    { key: 'what', value: 'La subasta' },
    { key: 'site', value: 'Lonja' },
    { key: 'light', value: 'Interior' },
  ]);
  assert.deepEqual(shotFields(shot({ what: null })), []);
});

test('frameAssetId reads the current frame', () => {
  assert.equal(frameAssetId(shot()), null);
  assert.equal(frameAssetId(shot({ frame: { version: 2, asset: 'x', mime: 'image/png' } })), 'x');
});

test('shotDetailOf finds the shot and its part, or null when removed', () => {
  const doc = {
    parts: [{ order: 2, name: 'La ciudad', subtitle: null, start_s: 62 }],
    shots: [shot()],
  } as unknown as ProjectDoc;
  const detail = shotDetailOf(doc, '2.6');
  assert.equal(detail?.partName, 'La ciudad');
  assert.equal(detail?.partOrder, '2');
  assert.equal(detail?.coverAssetId, null);
  assert.equal(shotDetailOf(doc, '9.9'), null);
  const covered = { ...doc, project: { cover_asset_id: 'a1' } } as unknown as ProjectDoc;
  assert.equal(shotDetailOf(covered, '2.6')?.coverAssetId, 'a1');
});

test('countShotFindings counts findings on this shot only', () => {
  const findings = [
    { entity: { kind: 'shot', code: '2.6' } },
    { entity: { kind: 'shot', codes: ['2.5', '2.6'] } },
    { entity: { kind: 'shot', code: '1.1' } },
    { entity: { kind: 'location', code: '2.6' } },
    { entity: null },
  ];
  assert.equal(countShotFindings(findings, '2.6'), 2);
});

test('links encode the slug and code; both catalogues share one shape', () => {
  assert.equal(shotPageHref('a b', '2.6'), '/p/a%20b/planos/2.6');
  assert.deepEqual(Object.keys(boardCopy('en')), Object.keys(boardCopy('es')));
});
