// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  bodyFromDraft,
  checkReality,
  diffBody,
  draftFromLocation,
  emptyDraft,
  isShortMapsLink,
  parseMapsUrl,
  parsePlace,
  realityBody,
  siteRealityPatch,
  withStatus,
} from './siteForm.ts';
import type { SiteLocation } from './types.ts';

const saved: SiteLocation = {
  id: 'a',
  slug: 'faro',
  name: 'Faro',
  map_query: null,
  lat: 43.7623,
  lon: -3.81,
  timezone: 'Europe/Madrid',
  public: true,
  access: 'Libre',
  has_tide_source: false,
  notes: null,
  reality: 'to_check',
  shots: [],
};

test('plain coordinates still parse, and nothing is guessed from a name', () => {
  assert.deepEqual(parsePlace('43.7623, -3.8100'), { lat: 43.7623, lon: -3.81 });
  assert.equal(parsePlace('Faro de Cabo Mayor'), null);
  assert.equal(parsePlace('   '), null);
  assert.equal(parsePlace('95, 0'), null);
});

test('a Google Maps link gives its pin before its viewport', () => {
  const url =
    'https://www.google.com/maps/place/Faro/@43.7999,-3.7000,17z/data=!3m1!4b1!4m6!3m5!1s0x0:0x1!8m2!3d43.7880!4d-3.7960';
  assert.deepEqual(parseMapsUrl(url), { lat: 43.788, lon: -3.796 });
});

test('viewport, q= and ll= forms of Google Maps', () => {
  assert.deepEqual(parseMapsUrl('https://www.google.es/maps/@43.76,-3.81,15z'), {
    lat: 43.76,
    lon: -3.81,
  });
  assert.deepEqual(parseMapsUrl('https://maps.google.com/?q=43.76,-3.81'), {
    lat: 43.76,
    lon: -3.81,
  });
  assert.deepEqual(parseMapsUrl('https://maps.google.com/maps?ll=43.76%2C-3.81&z=12'), {
    lat: 43.76,
    lon: -3.81,
  });
  assert.deepEqual(parsePlace('https://www.google.com/maps/search/?api=1&query=43.76%2C-3.81'), {
    lat: 43.76,
    lon: -3.81,
  });
});

test('OpenStreetMap links', () => {
  assert.deepEqual(parseMapsUrl('https://www.openstreetmap.org/#map=17/43.7623/-3.8100'), {
    lat: 43.7623,
    lon: -3.81,
  });
  assert.deepEqual(parseMapsUrl('https://www.openstreetmap.org/?mlat=43.76&mlon=-3.81'), {
    lat: 43.76,
    lon: -3.81,
  });
});

test('short links, other hosts and bad ranges give null', () => {
  assert.equal(parseMapsUrl('https://maps.app.goo.gl/AbCdEf123'), null);
  assert.equal(isShortMapsLink('https://maps.app.goo.gl/AbCdEf123'), true);
  assert.equal(isShortMapsLink('https://www.google.com/maps/@43,-3,15z'), false);
  assert.equal(parseMapsUrl('https://example.com/maps/@43.76,-3.81,15z'), null);
  assert.equal(parseMapsUrl('https://www.google.com/maps/@143.46,-3.81,15z'), null);
  assert.equal(parseMapsUrl('javascript:alert(1)'), null);
});

test('a new draft is valid once it has a name; a blank place means no coordinates', () => {
  const draft = { ...emptyDraft(), name: '  Faro  ' };
  const result = bodyFromDraft(draft);
  assert.equal(result.ok, true);
  if (result.ok) {
    assert.equal(result.body.name, 'Faro');
    assert.equal(result.body.lat, null);
    assert.equal(result.body.lon, null);
    assert.equal(result.body.timezone, 'Europe/Madrid');
    assert.equal(result.body.access, null);
  }
});

test('the form names what is wrong', () => {
  const result = bodyFromDraft({
    ...emptyDraft(),
    place: 'cerca del puerto',
    timezone: 'Mars/Base',
  });
  assert.equal(result.ok, false);
  if (!result.ok) assert.deepEqual(result.errors, ['name', 'place', 'timezone']);
});

test('a draft of a saved site round-trips to no change', () => {
  const result = bodyFromDraft(draftFromLocation(saved));
  assert.equal(result.ok, true);
  if (result.ok) assert.deepEqual(diffBody(saved, result.body), {});
});

test('diffBody sends only what changed, and the coordinates as a pair', () => {
  const draft = { ...draftFromLocation(saved), name: 'Faro viejo', access: '' };
  const result = bodyFromDraft(draft);
  assert.equal(
    result.ok && JSON.stringify(diffBody(saved, result.body)),
    '{"name":"Faro viejo","access":null}',
  );
  const moved = bodyFromDraft({ ...draftFromLocation(saved), place: '43.5, -3.8' });
  assert.equal(moved.ok && JSON.stringify(diffBody(saved, moved.body)), '{"lat":43.5,"lon":-3.8}');
  const cleared = bodyFromDraft({ ...draftFromLocation(saved), place: '' });
  assert.equal(
    cleared.ok && JSON.stringify(diffBody(saved, cleared.body)),
    '{"lat":null,"lon":null}',
  );
});

test('reality: «por comprobar» claims nothing, any other state needs a source and a day', () => {
  const today = '2026-11-24';
  assert.deepEqual(checkReality({ status: 'to_check', note: '', checkedOn: '' }, today), []);
  assert.deepEqual(checkReality({ status: 'safe', note: '', checkedOn: '' }, today), [
    'source',
    'date',
  ]);
  assert.deepEqual(
    checkReality({ status: 'permit', note: 'Puertos', checkedOn: '2026-12-01' }, today),
    ['future'],
  );
  assert.deepEqual(
    checkReality({ status: 'safe', note: 'Visita 22/11', checkedOn: today }, today),
    [],
  );
});

test('the reality body drops the date of an unverified state', () => {
  assert.deepEqual(realityBody({ status: 'to_check', note: ' ', checkedOn: '2026-11-01' }), {
    status: 'to_check',
    note: null,
    checked_on: null,
  });
  assert.deepEqual(realityBody({ status: 'safe', note: 'Visita', checkedOn: '2026-11-22' }), {
    status: 'safe',
    note: 'Visita',
    checked_on: '2026-11-22',
  });
});

test('the reality that saves itself waits for source and day, and never carries a day over', () => {
  const saved = { status: 'safe' as const, note: 'Visita', checkedOn: '2026-11-22' };
  const today = '2026-11-24';
  assert.deepEqual(siteRealityPatch(saved, saved, today), { ok: true, patch: {} });
  const next = withStatus(saved, 'permit', saved);
  assert.equal(next.checkedOn, '');
  assert.deepEqual(siteRealityPatch(next, saved, today), { ok: false, errors: ['date'] });
  assert.equal(withStatus(next, 'safe', saved).checkedOn, '2026-11-22');
});
