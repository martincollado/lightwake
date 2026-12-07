// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CloudError } from './billing.ts';
import { cloudRequest } from './cloudApi.ts';
import {
  centroidOf,
  chooseOutcome,
  cleanQuery,
  cloudGeocode,
  type GeocodeCandidate,
  geocodePath,
  nearestSite,
  outcomeForSites,
  parseGeocodeResponse,
  rankByProximity,
  searchPlaces,
  shouldAutoSearch,
} from './geocode.ts';

const cand = (name: string, lat: number, lon: number, detail = ''): GeocodeCandidate => ({
  name,
  detail,
  lat,
  lon,
  kind: 'building',
  source: 'photon',
});

test('the path carries q, limit and lang, and near only when there is one', () => {
  assert.equal(
    geocodePath('Faro de Cabo Mayor', { lat: 43.49, lon: -3.79 }, 'es'),
    '/cloud/geocode?q=Faro+de+Cabo+Mayor&near=43.49%2C-3.79&limit=5&lang=es',
  );
  assert.equal(geocodePath('a b', null, 'en'), '/cloud/geocode?q=a+b&limit=5&lang=en');
  assert.equal(geocodePath('x y z', null, 'fr'), '/cloud/geocode?q=x+y+z&limit=5&lang=es');
});

test('a query needs three characters and is tidied', () => {
  assert.equal(cleanQuery('  ab '), null);
  assert.equal(cleanQuery('  Faro   de  Mayor '), 'Faro de Mayor');
  assert.equal(cleanQuery('x'.repeat(500))?.length, 200);
});

test('the centroid of the sites, null with none, safe across the antimeridian', () => {
  assert.equal(centroidOf([]), null);
  assert.deepEqual(
    centroidOf([
      { lat: 43, lon: -3 },
      { lat: 45, lon: -5 },
    ]),
    { lat: 44, lon: -4 },
  );
  const wrap = centroidOf([
    { lat: 0, lon: 179 },
    { lat: 0, lon: -179 },
  ]);
  assert.ok(wrap && Math.abs(Math.abs(wrap.lon) - 180) < 0.001);
  assert.equal(centroidOf([{ lat: Number.NaN, lon: 1 }]), null);
  assert.equal(centroidOf([{ lat: null, lon: null }]), null);
});

test('the response keeps good rows, drops bad ones, rounds, dedupes and defaults the attribution', () => {
  const out = parseGeocodeResponse({
    candidates: [
      {
        name: 'Faro',
        detail: 'Santander',
        lat: 43.4989123456,
        lon: -3.7901,
        kind: 'x',
        source: 'p',
      },
      { name: 'faro', detail: 'Santander', lat: 43.49891, lon: -3.79011 },
      { name: '', lat: 1, lon: 1 },
      { name: 'Roto', lat: 'x', lon: 1 },
      { name: 'Fuera', lat: 91, lon: 0 },
      null,
    ],
  });
  assert.ok(out);
  assert.equal(out.candidates.length, 1);
  assert.equal(out.candidates[0]?.lat, 43.498912);
  assert.equal(out.attribution, '© OpenStreetMap contributors');
  assert.equal(parseGeocodeResponse({}), null);
  assert.equal(parseGeocodeResponse('no'), null);
});

test('nothing, one, or a clearly matching first hit is decided; a doubtful list is offered', () => {
  assert.deepEqual(chooseOutcome('Faro', []), { kind: 'none' });
  const one = chooseOutcome('faro mayor', [cand('Faro de Cabo Mayor', 43.49, -3.79)]);
  assert.equal(one.kind, 'one');
  const first = cand('Faro de Cabo Mayor', 43.49, -3.79, 'Santander');
  const far = cand('Faro de Cabo Mayor', 40.0, -4.0, 'Otro');
  const clear = chooseOutcome('Faro de Cabo Mayor, Santander', [first, cand('Playa', 43.5, -3.8)]);
  assert.equal(clear.kind, 'one');
  assert.equal(clear.kind === 'one' ? clear.others.length : -1, 1);
  const twins = chooseOutcome('Faro de Cabo Mayor', [first, far]);
  assert.equal(twins.kind, 'many');
  const vague = chooseOutcome('cabo', [first, cand('Cabo Menor', 43.4, -3.7)]);
  assert.equal(vague.kind, 'many');
  // accents and case do not matter
  const accents = chooseOutcome('CASTILLO DE SAN JOSE', [
    cand('Castillo de San José', 28.9, -13.5),
    cand('Otro', 28.1, -13.1),
  ]);
  assert.equal(accents.kind, 'one');
});

test('one automatic search: new site, name left, no coordinates, not tried yet', () => {
  const base = { isNew: true, name: 'Faro de Cabo Mayor', place: '', alreadyTried: false };
  assert.equal(shouldAutoSearch(base), true);
  assert.equal(shouldAutoSearch({ ...base, isNew: false }), false);
  assert.equal(shouldAutoSearch({ ...base, place: '43.4, -3.7' }), false);
  assert.equal(shouldAutoSearch({ ...base, alreadyTried: true }), false);
  assert.equal(shouldAutoSearch({ ...base, name: 'ab' }), false);
});

const okRequest = (body: unknown) => async () => body;
const signal = () => new AbortController().signal;

test('a 200 is parsed; a bad body, a CloudError and a network error are «unavailable»', async () => {
  const ok = await searchPlaces(
    okRequest({ candidates: [{ name: 'A', lat: 1, lon: 2 }], attribution: '© OSM' }),
    'abc',
    null,
    'es',
    signal(),
  );
  assert.equal(ok.status === 'ok' && ok.result.attribution, '© OSM');
  assert.deepEqual(await searchPlaces(okRequest({ nope: 1 }), 'abc', null, 'es', signal()), {
    status: 'unavailable',
  });
  for (const status of [401, 429, 503]) {
    const answer = await searchPlaces(
      async () => {
        throw new CloudError(status);
      },
      'abc',
      null,
      'es',
      signal(),
    );
    assert.deepEqual(answer, { status: 'unavailable' });
  }
  const offline = await searchPlaces(
    async () => {
      throw new TypeError('network');
    },
    'abc',
    null,
    'es',
    signal(),
  );
  assert.deepEqual(offline, { status: 'unavailable' });
});

test('an aborted search is re-thrown so the stale answer is dropped', async () => {
  const controller = new AbortController();
  const pending = searchPlaces(
    (_path, sig) =>
      new Promise((_resolve, reject) =>
        sig.addEventListener('abort', () => reject(new DOMException('x', 'AbortError'))),
      ),
    'abc',
    null,
    'es',
    controller.signal,
  );
  controller.abort();
  await assert.rejects(pending, { name: 'AbortError' });
});

test('through cloudRequest it is a same-origin GET with the workspace header and the signal', async () => {
  const seen: { path: string; init: RequestInit }[] = [];
  const fetchFn = (async (path: string, init: RequestInit) => {
    seen.push({ path, init });
    return new Response(JSON.stringify({ candidates: [{ name: 'A', lat: 1, lon: 2 }] }), {
      status: 200,
    });
  }) as typeof fetch;
  const controller = new AbortController();
  const answer = await searchPlaces(
    (path, sig) => cloudRequest(path, 'ws-1', { signal: sig }, fetchFn),
    'faro',
    null,
    'es',
    controller.signal,
  );
  assert.equal(answer.status, 'ok');
  assert.equal(seen[0]?.path, '/cloud/geocode?q=faro&limit=5&lang=es');
  assert.equal(seen[0]?.init.credentials, 'same-origin');
  assert.equal(seen[0]?.init.method, 'GET');
  assert.deepEqual(seen[0]?.init.headers, { 'x-workspace-id': 'ws-1' });
  assert.equal(seen[0]?.init.signal, controller.signal);
});

test('only the Cloud edition gets the search', () => {
  assert.deepEqual(cloudGeocode({ edition: 'cloud', workspace: { id: 'w1' } }), {
    workspaceId: 'w1',
  });
  assert.equal(cloudGeocode({ edition: 'community', workspace: { id: 'w1' } }), null);
  assert.equal(cloudGeocode({ edition: 'enterprise', workspace: { id: 'w1' } }), null);
  assert.equal(cloudGeocode({ workspace: { id: 'w1' } }), null);
  assert.equal(cloudGeocode(null), null);
});

const site = (name: string, lat: number | null, lon: number | null) => ({ name, lat, lon });
const names = (list: readonly GeocodeCandidate[]) => list.map((c) => c.name);

test('ranking: with no site that has a point, the provider order is kept', () => {
  const list = [cand('A', 40, -3), cand('B', 43.5, -3.8), cand('C', 41, 2)];
  assert.deepEqual(names(rankByProximity(list, [])), ['A', 'B', 'C']);
  assert.deepEqual(names(rankByProximity(list, [site('Sin punto', null, null)])), ['A', 'B', 'C']);
  assert.equal(nearestSite({ lat: 0, lon: 0 }, [site('x', null, 1)]), null);
});

test('ranking: with one site, the candidate next to it comes first; the input is not mutated', () => {
  const faro = site('Faro de Cabo Mayor', 43.4936, -3.7889);
  const list = [
    cand('Lejos', 40.4, -3.7),
    cand('Cerca', 43.4999, -3.7999),
    cand('Medio', 43.3, -3.9),
  ];
  assert.deepEqual(names(rankByProximity(list, [faro])), ['Cerca', 'Medio', 'Lejos']);
  assert.deepEqual(names(list), ['Lejos', 'Cerca', 'Medio']);
  const near = nearestSite(list[1] as GeocodeCandidate, [faro]);
  assert.equal(near?.name, 'Faro de Cabo Mayor');
  assert.ok(near && near.km > 0.5 && near.km < 1.5);
});

test('ranking: distance is to the NEAREST site, not to the centre of far-apart sites', () => {
  // Santander and Faro (Portugal) are far apart; their midpoint is in the middle of nowhere.
  const sites = [site('Santander', 43.46, -3.81), site('Faro', 37.02, -7.93)];
  const list = [
    cand('Mitad', 40.2, -5.9),
    cand('Cerca de Faro', 37.021, -7.93),
    cand('Cerca de Santander', 43.47, -3.8),
  ];
  const ranked = names(rankByProximity(list, sites));
  assert.deepEqual(ranked.slice(0, 2).sort(), ['Cerca de Faro', 'Cerca de Santander']);
  assert.equal(ranked[2], 'Mitad');
  // both near ones sit in the first band: the provider's order decides between them
  assert.deepEqual(ranked.slice(0, 2), ['Cerca de Faro', 'Cerca de Santander']);
});

test('ranking: ties and candidates in the same band keep the provider order (stable)', () => {
  const s = [site('Base', 43.46, -3.81)];
  const twin = [
    cand('Uno', 43.47, -3.81),
    cand('Dos', 43.47, -3.81),
    cand('Tres', 43.4605, -3.8105),
  ];
  assert.deepEqual(names(rankByProximity(twin, s)), ['Uno', 'Dos', 'Tres']);
  // 1.2 km against 1.4 km is noise: the provider's better text match stays ahead
  const noise = [cand('Mejor texto', 43.471, -3.81), cand('Algo mas cerca', 43.469, -3.81)];
  assert.deepEqual(names(rankByProximity(noise, s)), ['Mejor texto', 'Algo mas cerca']);
});

test("ranking: the provider's only whole-name match is not buried by a nearer, vaguer one", () => {
  const s = [site('Base', 43.46, -3.81)];
  const list = [cand('Faro de Cabo Mayor', 40.0, -4.0), cand('Playa cercana', 43.46, -3.8)];
  assert.deepEqual(names(rankByProximity(list, s, 'Faro de Cabo Mayor, Santander')), [
    'Faro de Cabo Mayor',
    'Playa cercana',
  ]);
  // without that match in the query, proximity wins
  assert.deepEqual(names(rankByProximity(list, s, 'faro')), [
    'Playa cercana',
    'Faro de Cabo Mayor',
  ]);
});

test('the auto-fill decision uses the ranked list: the nearer twin is the one proposed', () => {
  const s = [site('Faro', 43.4936, -3.7889)];
  const far = cand('Faro de Cabo Mayor', 40.0, -4.0, 'Otro');
  const near = cand('Faro de Cabo Mayor', 43.4936, -3.7889, 'Santander');
  const out = outcomeForSites('Faro de Cabo Mayor', [far, near], s);
  // two rivals more than a km apart: the person still picks, but the nearer one is first
  assert.equal(out.kind, 'many');
  assert.equal(out.kind === 'many' ? out.candidates[0]?.detail : '', 'Santander');
  const vague = outcomeForSites(
    'Cabo',
    [cand('Cabo Menor', 40, -4), cand('Cabo Mayor', 43.49, -3.79)],
    s,
  );
  assert.equal(vague.kind === 'many' ? vague.candidates[0]?.name : '', 'Cabo Mayor');
});
