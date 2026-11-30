// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  allPinImageIds,
  PIN_STYLE,
  pinDataUri,
  pinImageId,
  pinStyleFor,
  pinSvg,
} from './mapPins.ts';
import {
  labelFont,
  mapTheme,
  OPENFREEMAP_STYLE_URL,
  PNOA_ATTRIBUTION,
  pinCollection,
  pnoaSource,
  spanishLabels,
} from './mapStyle.ts';
import { REALITY_STATUSES } from './reality.ts';

test('every reality status has its own colour token AND its own glyph', () => {
  const tokens = new Set<string>();
  const glyphs = new Set<string>();
  for (const status of REALITY_STATUSES) {
    const style = pinStyleFor(status);
    tokens.add(style.token);
    glyphs.add(style.glyph);
  }
  assert.equal(tokens.size, REALITY_STATUSES.length);
  assert.equal(glyphs.size, REALITY_STATUSES.length);
  assert.deepEqual(PIN_STYLE.to_check, { token: '--warn', glyph: 'alert' });
});

test('pin images cover each status in both states with unique ids', () => {
  const all = allPinImageIds();
  assert.equal(all.length, REALITY_STATUSES.length * 2);
  assert.equal(new Set(all.map((i) => i.id)).size, all.length);
  assert.equal(pinImageId('safe', 'focus'), 'rd-pin-safe-focus');
});

test('the focus pin draws the accent ring, the normal one does not; the body takes the colour', () => {
  const normal = pinSvg({ color: '#56d980', glyph: 'check', state: 'normal', ring: '#4fb6bf' });
  const focus = pinSvg({ color: '#56d980', glyph: 'check', state: 'focus', ring: '#4fb6bf' });
  assert.ok(!normal.includes('#4fb6bf'));
  assert.ok(focus.includes('#4fb6bf'));
  assert.ok(normal.includes('fill="#56d980"'));
  assert.ok(normal.includes('<path transform="translate(20,18)"'));
  assert.ok(pinDataUri(normal).startsWith('data:image/svg+xml'));
});

test('the PNOA source carries the IGN attribution and the KVP tile template', () => {
  const source = pnoaSource();
  assert.equal(source.attribution, PNOA_ATTRIBUTION);
  assert.match(source.attribution, /Instituto Geográfico Nacional/);
  const url = source.tiles[0] ?? '';
  assert.ok(url.startsWith('https://www.ign.es/wmts/pnoa-ma?'));
  assert.ok(url.includes('request=GetTile') && url.includes('{z}') && url.includes('{x}'));
  assert.equal(source.maxzoom, 20);
});

test('the base styles are OpenFreeMap, never MapTiler', () => {
  for (const url of Object.values(OPENFREEMAP_STYLE_URL)) {
    assert.ok(url.startsWith('https://tiles.openfreemap.org/styles/'));
    assert.ok(!/maptiler/i.test(url));
  }
});

test('mapTheme follows data-theme and defaults to dark', () => {
  assert.equal(mapTheme('light'), 'light');
  assert.equal(mapTheme('dark'), 'dark');
  assert.equal(mapTheme(undefined), 'dark');
});

test('spanishLabels puts name:es first on layers that print names and leaves the rest', () => {
  const style = {
    layers: [
      { id: 'a', layout: { 'text-field': ['get', 'name:latin'] } },
      { id: 'b', layout: { 'text-field': '{ref}' } },
      { id: 'c', paint: {} },
    ],
  };
  const out = spanishLabels(style);
  assert.deepEqual(out.layers[0].layout['text-field'][1], ['get', 'name:es']);
  assert.equal(out.layers[1].layout['text-field'], '{ref}');
  assert.deepEqual(out.layers[2], { id: 'c', paint: {} });
});

test('labelFont prefers a bold stack and falls back to a safe one', () => {
  assert.deepEqual(
    labelFont([
      { type: 'symbol', layout: { 'text-font': ['Noto Sans Regular'] } },
      { type: 'symbol', layout: { 'text-font': ['Noto Sans Bold'] } },
    ]),
    ['Noto Sans Bold'],
  );
  assert.deepEqual(labelFont([{ type: 'line' }]), ['Noto Sans Regular']);
  assert.deepEqual(labelFont(null), ['Noto Sans Regular']);
});

test('pinCollection leaves out locations without coordinates instead of planting them at 0,0', () => {
  const collection = pinCollection([
    { id: 'a', name: 'A', lat: 43.7, lon: -3.8, icon: 'x' },
    { id: 'b', name: 'B', lat: null, lon: null, icon: 'x' },
    { id: 'c', name: 'C', lat: Number.NaN, lon: 1, icon: 'x' },
  ]);
  assert.equal(collection.features.length, 1);
  assert.deepEqual(collection.features[0]?.geometry.coordinates, [-3.8, 43.7]);
});
