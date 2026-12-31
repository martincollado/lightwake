// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  boundsOf,
  countByFilter,
  ensureSpan,
  formatLatLon,
  framing,
  locationsForShots,
  matchesFilter,
  parseCoords,
  parseShotsParam,
} from './mapGeo.ts';
import type { RealityStatus, SiteLocation } from './types.ts';

const site = (
  id: string,
  over: Partial<SiteLocation> & { codes?: string[]; reality?: RealityStatus } = {},
): SiteLocation => ({
  id,
  slug: id,
  name: id,
  map_query: null,
  lat: null,
  lon: null,
  timezone: 'Europe/Madrid',
  public: true,
  access: null,
  has_tide_source: false,
  notes: null,
  reality: over.reality ?? 'to_check',
  shots: (over.codes ?? []).map((code) => ({
    code,
    what: '',
    start_s: null,
    end_s: null,
    reality: 'to_check' as const,
    role: 'primary',
    frame_asset: null,
  })),
  ...over,
});

test('boundsOf boxes the points and ignores non-finite ones', () => {
  assert.equal(boundsOf([]), null);
  assert.deepEqual(
    boundsOf([
      { lat: 43.2, lon: -3.9 },
      { lat: 43.5, lon: -3.7 },
      { lat: Number.NaN, lon: 0 },
    ]),
    [
      [-3.9, 43.2],
      [-3.7, 43.5],
    ],
  );
});

test('ensureSpan opens a single point to a readable box and keeps a wide one', () => {
  const [[w, s], [e, n]] = ensureSpan([
    [-3.81, 43.76],
    [-3.81, 43.76],
  ]);
  assert.ok(e - w >= 0.0099 && n - s >= 0.0099);
  const wide: [[number, number], [number, number]] = [
    [-4, 43],
    [-3, 44],
  ];
  assert.deepEqual(ensureSpan(wide), wide);
});

test('framing prefers the highlighted locations and skips those without coordinates', () => {
  const a = site('a', { lat: 43.2, lon: -3.9 });
  const b = site('b', { lat: 43.6, lon: -3.5 });
  const c = site('c'); // no coordinates
  const all = framing([a, b, c], new Set());
  assert.deepEqual(all, [
    [-3.9, 43.2],
    [-3.5, 43.6],
  ]);
  const focus = framing([a, b, c], new Set(['b']));
  assert.ok(focus && focus[0][0] < -3.5 && focus[1][0] > -3.5 && focus[1][0] - focus[0][0] < 0.02);
  // highlighting only a location with no coordinates falls back to the located ones
  assert.deepEqual(framing([a, b, c], new Set(['c'])), all);
  assert.equal(framing([c], new Set()), null);
});

test('parseShotsParam keeps well-formed codes, in order, once', () => {
  assert.deepEqual(parseShotsParam('1.1,1.2'), ['1.1', '1.2']);
  assert.deepEqual(parseShotsParam(' 1.1 , 2.10,1.1,,x,3,1.2.3'), ['1.1', '2.10']);
  assert.deepEqual(parseShotsParam(''), []);
  assert.deepEqual(parseShotsParam(null), []);
});

test('locationsForShots finds the locations used and ignores unknown codes', () => {
  const a = site('a', { codes: ['1.1', '1.2'] });
  const b = site('b', { codes: ['1.3'] });
  const c = site('c');
  assert.deepEqual([...locationsForShots([a, b, c], ['1.2'])], ['a']);
  assert.deepEqual([...locationsForShots([a, b, c], ['1.2', '1.3'])].sort(), ['a', 'b']);
  assert.equal(locationsForShots([a, b, c], ['9.9']).size, 0);
});

test('filters and their counts: a highlighted location without coordinates is still listed', () => {
  const a = site('a', { lat: 1, lon: 2, reality: 'safe' });
  const b = site('b', { reality: 'to_check' });
  const c = site('c', { lat: 1, lon: 2, reality: 'to_check' });
  assert.equal(matchesFilter(b, 'no_coords'), true);
  assert.equal(matchesFilter(a, 'to_check'), false);
  assert.deepEqual(countByFilter([a, b, c]), { all: 3, to_check: 2, no_coords: 1 });
  // Indoors coordinates are never missing.
  const inside = site('d', { setting: 'interior' });
  assert.equal(matchesFilter(inside, 'no_coords'), false);
  assert.equal(countByFilter([a, b, c, inside]).no_coords, 1);
});

test('parseCoords reads latitude, longitude and refuses anything it would have to guess', () => {
  assert.deepEqual(parseCoords('43.7623, -3.8100'), { lat: 43.7623, lon: -3.81 });
  assert.deepEqual(parseCoords('(43.7623 ; -3.81)'), { lat: 43.7623, lon: -3.81 });
  assert.deepEqual(parseCoords('43,7623 -3,81'), { lat: 43.7623, lon: -3.81 });
  assert.deepEqual(parseCoords('43.7623° -3.8100°'), { lat: 43.7623, lon: -3.81 });
  assert.deepEqual(parseCoords('43.123456789, -3.1'), { lat: 43.123457, lon: -3.1 });
  assert.equal(parseCoords(''), null);
  assert.equal(parseCoords('43.7623'), null);
  assert.equal(parseCoords('91, 0'), null);
  assert.equal(parseCoords('0, 181'), null);
  assert.equal(parseCoords('Puerto Norte'), null);
  assert.equal(parseCoords('1, 2, 3'), null);
});

test('formatLatLon prints six decimals', () => {
  assert.equal(formatLatLon({ lat: 43.7623, lon: -3.81 }), '43.762300, -3.810000');
});
