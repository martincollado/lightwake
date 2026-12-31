// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError } from './api.ts';
import { en } from './i18n/en.ts';
import { es } from './i18n/es.ts';
import {
  addLabel,
  draftFromPlace,
  emptyPlaceDraft,
  filterPlaces,
  foldName,
  lacksAddress,
  leftProjectText,
  newPlaceBody,
  outdoorOf,
  pickBody,
  pickerKey,
  pickerList,
  placeBody,
  placeStatus,
  undoRefusedText,
} from './places.ts';
import { sitesOfShot } from './shotSites.ts';
import type { Place, SiteLocation, SiteSetting } from './types.ts';

const place = (id: string, name: string, setting: SiteSetting = 'interior'): Place => ({
  id,
  name,
  setting,
  map_query: null,
  lat: null,
  lon: null,
  timezone: 'Europe/Madrid',
  access: null,
  tide_station: null,
  notes: null,
  project_count: 0,
  updated_at: '2026-01-01T00:00:00Z',
});

const site = (
  id: string,
  name: string,
  links: [string, string][] = [],
  extra: Partial<SiteLocation> = {},
): SiteLocation => ({
  id,
  slug: id,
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
  ...extra,
});

const PLACES = [place('p1', 'Sótano'), place('p2', 'Muelle viejo', 'exterior')];
const SITES = [
  site('a', 'Faro', [['1.1', 'primary']]),
  site('b', 'Muelle viejo', [], { place_linked: true, setting: 'exterior' }),
  site('c', 'Almacén', [['1.1', 'alternative']]),
];

test('names are compared without case, accents or doubled spaces', () => {
  assert.equal(foldName('  Sótano   GRANDE '), 'sotano grande');
});

test('an empty query lists «My sites», then the project, and nothing twice', () => {
  const list = pickerList(PLACES, SITES, sitesOfShot(SITES, '2.1'), 'primary', '');
  assert.deepEqual(
    list.options.map((o) => `${o.group}:${o.name}`),
    ['mine:Sótano', 'project:Faro', 'project:Muelle viejo', 'project:Almacén'],
  );
  assert.equal(list.canAdd, false);
  assert.equal(list.exact, -1);
});

test('what the shot already has in that role is not offered', () => {
  const current = sitesOfShot(SITES, '1.1');
  assert.ok(!pickerList(PLACES, SITES, current, 'primary', '').options.some((o) => o.id === 'a'));
  const planB = pickerList(PLACES, SITES, current, 'alternative', '');
  assert.ok(!planB.options.some((o) => o.id === 'a' || o.id === 'c'));
  const taken = pickerList(PLACES, SITES, current, 'primary', 'faro');
  assert.equal(taken.taken, true);
  assert.equal(taken.canAdd, false);
});

test('typing filters; «Add» is offered only without an exact match', () => {
  const current = sitesOfShot(SITES, '2.1');
  const partial = pickerList(PLACES, SITES, current, 'primary', 'sot');
  assert.deepEqual(
    partial.options.map((o) => o.name),
    ['Sótano'],
  );
  assert.equal(partial.canAdd, true);
  const exact = pickerList(PLACES, SITES, current, 'primary', 'SOTANO ');
  assert.equal(exact.exact, 0);
  assert.equal(exact.canAdd, false);
  assert.equal(pickerList(PLACES, SITES, current, 'primary', 'Patio').canAdd, true);
});

test('Enter picks the highlight, adds a new name, and never adds a half-typed existing one', () => {
  const current = sitesOfShot(SITES, '2.1');
  const fresh = pickerList(PLACES, SITES, current, 'primary', 'Patio');
  assert.deepEqual(pickerKey('Enter', -1, fresh), { do: 'add' });
  const partial = pickerList(PLACES, SITES, current, 'primary', 'sot');
  assert.deepEqual(pickerKey('Enter', -1, partial), { do: 'highlight', active: 0 });
  assert.deepEqual(pickerKey('Enter', 0, partial), { do: 'pick', index: 0 });
  const empty = pickerList(PLACES, SITES, current, 'primary', '');
  assert.deepEqual(pickerKey('Enter', -1, empty), { do: 'nothing' });
  assert.deepEqual(pickerKey('ArrowDown', -1, empty), { do: 'highlight', active: 0 });
  assert.deepEqual(pickerKey('ArrowUp', 0, empty), { do: 'highlight', active: 3 });
  assert.deepEqual(pickerKey('ArrowDown', 3, empty), { do: 'highlight', active: 0 });
});

test('a choice becomes the body of the call; a primary replaces the old one', () => {
  const mine = { group: 'mine' as const, id: 'p1', name: 'Sótano', setting: null };
  assert.deepEqual(pickBody('primary', mine), { role: 'primary', replace: true, place_id: 'p1' });
  assert.deepEqual(pickBody('alternative', mine), { role: 'alternative', place_id: 'p1' });
  assert.deepEqual(pickBody('primary', { ...mine, group: 'project', id: 'b' }), {
    role: 'primary',
    replace: true,
    location_id: 'b',
  });
  assert.deepEqual(newPlaceBody('primary', ' Patio ', 'exterior'), {
    role: 'primary',
    replace: true,
    new: { name: 'Patio', setting: 'exterior' },
  });
});

test('interior sites have no outdoor conditions; unknown keeps them', () => {
  const named = [{ name: 'Faro' }, { name: 'Sótano' }, { name: 'Almacén' }];
  assert.deepEqual(
    outdoorOf(named, [
      { name: 'Faro', setting: 'exterior' },
      { name: 'Sótano', setting: 'interior' },
      { name: 'Almacén', setting: null },
    ]).map((l) => l.name),
    ['Faro', 'Almacén'],
  );
});

test('«Add address» goes once the site says where it is', () => {
  assert.equal(lacksAddress({ lat: null, lon: null, map_query: null }), true);
  assert.equal(lacksAddress({ lat: 43, lon: -3, map_query: null }), false);
  assert.equal(lacksAddress({ lat: null, lon: null, map_query: 'Calle Mayor 1' }), false);
});

test('the list filters by type and name and says what is known of each place', () => {
  assert.deepEqual(
    filterPlaces(PLACES, 'exterior', '').map((p) => p.id),
    ['p2'],
  );
  assert.deepEqual(
    filterPlaces(PLACES, 'all', 'sotano').map((p) => p.id),
    ['p1'],
  );
  assert.equal(placeStatus(place('x', 'x')), 'noAddress');
  assert.equal(placeStatus({ ...place('x', 'x'), map_query: 'a' }), 'addressSet');
  assert.equal(placeStatus({ ...place('x', 'x'), lat: 1, lon: 2 }), 'onMap');
});

test('the form sends what was filled when adding and what changed when editing', () => {
  const added = placeBody({ ...emptyPlaceDraft(), name: ' Patio ', timezone: '' }, null);
  assert.deepEqual(added, { ok: true, body: { name: 'Patio', setting: 'interior' } });
  const stored = { ...place('p', 'Patio'), map_query: 'Calle Mayor 1' };
  assert.deepEqual(placeBody(draftFromPlace(stored), stored), { ok: true, body: {} });
  assert.deepEqual(placeBody({ ...draftFromPlace(stored), mapQuery: '' }, stored), {
    ok: true,
    body: { map_query: null },
  });
  assert.deepEqual(placeBody({ ...draftFromPlace(stored), place: '43.4, -3.8' }, stored), {
    ok: true,
    body: { lat: 43.4, lon: -3.8 },
  });
  assert.deepEqual(placeBody(emptyPlaceDraft(), null), { ok: false, error: 'name' });
  assert.deepEqual(placeBody({ ...emptyPlaceDraft(), name: 'a', place: 'nope' }, null), {
    ok: false,
    error: 'place',
  });
});

test('a blank time zone is left as it is, never sent as null', () => {
  const before = place('p', 'Faro');
  const made = placeBody({ ...draftFromPlace(before), timezone: ' ' }, before);
  assert.deepEqual(made, { ok: true, body: {} });
});

test('only a place with notes or access is marked as carrying details', () => {
  const places = [{ ...place('p', 'Faro'), notes: 'llave' }, place('q', 'Patio')];
  const { options } = pickerList(places, [], { primary: null, alternatives: [] }, 'primary', '');
  assert.deepEqual(
    options.map((o) => o.details),
    [true, false],
  );
});

test('a site that left the project is named, several are counted, none says nothing', () => {
  const kitchen = { id: 'a', name: 'Kitchen' };
  assert.equal(
    leftProjectText('es', es.places, [kitchen]),
    '«Kitchen» también ha salido del proyecto.',
  );
  assert.equal(
    leftProjectText('en', en.places, [kitchen, { id: 'b', name: 'Yard' }]),
    '2 sites also left the project.',
  );
  assert.equal(leftProjectText('es', es.places, []), null);
  // an API that does not send the field yet
  assert.equal(leftProjectText('es', es.places, undefined), null);
});

test('the add button says how many shots a bulk choice reaches', () => {
  assert.equal(addLabel('es', es.shotSites, 'primary'), 'Añadir a este plano');
  assert.equal(addLabel('es', es.shotSites, 'primary', 1), 'Añadir a este plano');
  assert.equal(addLabel('es', es.shotSites, 'primary', 2), 'Añadir a 2 planos');
  assert.equal(addLabel('en', en.shotSites, 'primary', 2), 'Add to 2 shots');
  assert.equal(addLabel('en', en.shotSites, 'alternative'), 'Add as plan B');
});

test('a refused undo says why only when the site is no longer there', () => {
  const gone = new ApiError({ status: 404, code: 'not_found' });
  assert.equal(undoRefusedText(es.places, gone), es.places.undoGone);
  assert.equal(undoRefusedText(es.places, new ApiError({ status: 500 })), null);
  assert.equal(undoRefusedText(es.places, new Error('offline')), null);
});
