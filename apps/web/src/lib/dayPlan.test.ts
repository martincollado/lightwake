// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  bandsOf,
  checkProgressFile,
  conflictText,
  type DayPlan,
  essentialsOf,
  formatLongDay,
  hiddenCodes,
  isIsoDay,
  lightGroups,
  onlyEssentials,
  type PlanConflict,
  type PlanLocation,
  type PlanShot,
  proposedClock,
  proposedRange,
  visitsWithShots,
} from './dayPlan.ts';
import { CATALOGUE, LOCALES } from './i18n/index.ts';

function must<T>(value: T | undefined): T {
  assert.ok(value !== undefined);
  return value;
}

const shot = (code: string, extra: Partial<PlanShot> = {}): PlanShot => ({
  code,
  what: code,
  site: '',
  scope: 'open',
  location_id: 'a',
  location_name: 'Faro',
  state: 'proposed',
  proposed_at: '2026-11-25T16:00:00+00:00',
  light_kind: 'golden',
  spans: [],
  reality: { status: 'safe', note: null },
  shoot_status: 'pending',
  tide: null,
  permits: [],
  persons: [],
  weather: null,
  ...extra,
});

const place: PlanLocation = {
  id: 'a',
  name: 'Faro',
  lat: 43.76,
  lon: -3.8,
  timezone: 'Europe/Madrid',
  sun: {
    sunrise: '2026-11-25T07:20:00+00:00',
    sunset: '2026-11-25T16:40:00+00:00',
    windows: [
      { kind: 'golden', start: '2026-11-25T15:50:00+00:00', end: '2026-11-25T16:40:00+00:00' },
    ],
  },
  weather: null,
};

const plan = (shots: PlanShot[]): DayPlan => ({
  project: 'p',
  date: '2026-11-25',
  timezone: 'Europe/Madrid',
  status: 'ok',
  dates: [],
  sun: null,
  locations: { a: place },
  visits: [
    { location_id: 'a', location_name: 'Faro', start: null, codes: shots.map((s) => s.code) },
  ],
  shots,
  conflicts: [],
  people: [],
  permits: [],
  tide: { status: 'check' },
  network_enabled: false,
  attribution: null,
  attribution_url: null,
  weather_source_name: null,
});

test('days are real calendar days', () => {
  assert.equal(isIsoDay('2026-11-25'), true);
  assert.equal(isIsoDay('2026-02-30'), false);
  assert.equal(isIsoDay('25-11-2026'), false);
  assert.match(formatLongDay('es', '2026-11-25'), /miércoles/);
  assert.match(formatLongDay('en', '2026-11-25'), /Wednesday/);
});

test('a proposed time is read in the place zone; other states have no clock', () => {
  const p = plan([shot('1.1'), shot('1.2', { state: 'daylight', proposed_at: null })]);
  assert.equal(proposedClock('es', must(p.shots[0]), p), '17:00');
  assert.equal(proposedClock('es', must(p.shots[1]), p), null);
});

test('visits keep the API order and drop unknown codes', () => {
  const p = plan([shot('1.1'), shot('1.2')]);
  must(p.visits[0]).codes.push('9.9');
  assert.deepEqual(
    must(visitsWithShots(p)[0]).shots.map((s) => s.code),
    ['1.1', '1.2'],
  );
});

test('the sun band is drawn only when the place has a sun', () => {
  assert.ok(bandsOf(place).some((b) => b.kind === 'golden'));
  assert.deepEqual(bandsOf({ ...place, sun: null }), []);
});

test('every conflict kind the API sends has a sentence in both languages', () => {
  const kinds = [
    'same_window',
    'reality_to_check',
    'reality_changed',
    'permit_not_granted',
    'permit_denied',
    'permit_other_date',
    'release_missing',
    'tide_check',
    'no_coordinates',
    'no_location',
    // ADR-031: the gear conflicts.
    'gear_unavailable',
    'drone_unknown',
    'drone_registration_missing',
    'drone_registration_expired',
    'drone_pilot_missing',
    'drone_insurance_missing',
    'drone_permit_unlinked',
  ];
  for (const locale of LOCALES) {
    const d = CATALOGUE[locale].dayPlan;
    for (const kind of kinds) {
      const c: PlanConflict = {
        id: kind,
        kind,
        severity: 'warn',
        shots: ['1.1', '2.5'],
        params: {
          window: 'golden',
          place_a: 'A',
          place_b: 'B',
          entity: 'E',
          person: 'P',
          on: 'x',
          condition: 'high',
          name: 'Mavic 3 Pro',
          date: '2026-11-25',
          status: 'in_repair',
        },
      };
      const text = conflictText({ kinds: d.conflict, window: d.window, locale }, c);
      assert.notEqual(text, kind, `${locale} lacks ${kind}`);
      assert.doesNotMatch(text, /\{\w+\}/, `${locale} ${kind} has an unfilled placeholder`);
    }
  }
});

const good = {
  format: 'lightwake-progress/2',
  project: { id: 'id-1', slug: 'marea-baja' },
  shot: ['1.1', '1.2'],
};

test('the progress file is checked before it is sent', () => {
  const ok = checkProgressFile(JSON.stringify(good), 'marea-baja', 'id-1');
  assert.equal(ok.ok, true);
  const reason = (value: unknown, slug = 'marea-baja') => {
    const r = checkProgressFile(
      typeof value === 'string' ? value : JSON.stringify(value),
      slug,
      'id-1',
    );
    return r.ok ? 'ok' : r.reason;
  };
  assert.equal(reason('{nope'), 'json');
  assert.equal(reason({ ...good, format: 'lightwake-progress/1' }), 'format');
  assert.equal(reason({ format: good.format, shot: [] }), 'identity');
  assert.equal(reason(good, 'otro'), 'project');
  assert.equal(reason({ ...good, project: { id: 'id-2', slug: 'marea-baja' } }), 'project');
  assert.equal(reason({ ...good, shot: 'x' }), 'shots');
  assert.equal(reason(null), 'format');
});

test('a gear conflict names the piece, the shoot day by locale and the gear status', () => {
  const d = CATALOGUE.es.dayPlan;
  const c: PlanConflict = {
    id: 'x',
    kind: 'gear_unavailable',
    severity: 'error',
    shots: ['1.2'],
    params: { name: 'Mini 4 Pro', status: 'in_repair' },
  };
  const text = conflictText(
    { kinds: d.conflict, window: d.window, status: CATALOGUE.es.gear.status, locale: 'es' },
    c,
  );
  assert.equal(text, '1.2: Mini 4 Pro no está disponible (En reparación).');
  const dated = conflictText(
    { kinds: d.conflict, window: d.window, locale: 'en' },
    {
      ...c,
      kind: 'drone_registration_expired',
      params: { name: 'Mavic 3 Pro', date: '2026-12-05' },
    },
  );
  assert.match(dated, /Dec 5, 2026/);
});

test('essentialsOf counts what is shot, lists what is pending and finds when the light ends', () => {
  const p = plan([
    shot('1.1', { essential: true, shoot_status: 'shot' }),
    shot('1.2', {
      essential: true,
      spans: [
        { kind: 'golden', start: '2026-11-25T15:50:00+00:00', end: '2026-11-25T16:40:00+00:00' },
      ],
    }),
    shot('1.3', { essential: true, shoot_status: 'discarded' }),
    shot('1.4'),
  ]);
  const view = essentialsOf(p);
  assert.deepEqual(
    { total: view.total, shot: view.shot, pending: view.pending, percent: view.percent },
    { total: 2, shot: 1, pending: ['1.2'], percent: 50 },
  );
  assert.deepEqual(view.lightEnds, {
    code: '1.2',
    at: '2026-11-25T16:40:00+00:00',
    tz: 'Europe/Madrid',
  });
  assert.equal(essentialsOf(plan([shot('1.4')])).percent, 0);
});

test('onlyEssentials keeps the essential shots and drops the visits left empty', () => {
  const p = plan([shot('1.1', { essential: true }), shot('1.2')]);
  const groups = visitsWithShots(p);
  assert.deepEqual(
    onlyEssentials(groups).flatMap((g) => g.shots.map((s) => s.code)),
    ['1.1'],
  );
  assert.deepEqual(onlyEssentials(visitsWithShots(plan([shot('1.2')]))), []);
});

const blue = (code: string, at: string, end: string, extra: Partial<PlanShot> = {}) =>
  shot(code, {
    light_kind: 'blue',
    proposed_at: at,
    spans: [{ kind: 'blue', start: at, end }],
    ...extra,
  });

test('lightGroups joins neighbours with the same light and keeps the order of the plan', () => {
  const p = plan([
    blue('1.1', '2026-11-25T06:50:00+00:00', '2026-11-25T07:25:00+00:00'),
    blue('1.2', '2026-11-25T07:00:00+00:00', '2026-11-25T07:40:00+00:00'),
    shot('1.3', { state: 'daylight', proposed_at: null, light_kind: null }),
    shot('1.4', { state: 'no_sun', proposed_at: null, light_kind: null }),
  ]);
  const groups = lightGroups(p, p.shots);
  assert.deepEqual(
    groups.map((g) => [g.kind, g.at, g.shots.map((s) => s.code)]),
    [
      ['blue', '2026-11-25T06:50:00+00:00', ['1.1', '1.2']],
      ['daylight', null, ['1.3']],
      ['none', null, ['1.4']],
    ],
  );
});

test('lightGroups keeps the morning blue hour apart from the evening one', () => {
  const p = plan([
    blue('1.1', '2026-11-25T06:50:00+00:00', '2026-11-25T07:25:00+00:00'),
    blue('1.2', '2026-11-25T16:40:00+00:00', '2026-11-25T17:15:00+00:00'),
  ]);
  assert.deepEqual(
    lightGroups(p, p.shots).map((g) => g.shots.map((s) => s.code)),
    [['1.1'], ['1.2']],
  );
});

test('proposedRange is the shot light window in its place zone, and null without a proposal', () => {
  const s = blue('1.1', '2026-11-25T06:50:00+00:00', '2026-11-25T07:25:00+00:00');
  const p = plan([s]);
  assert.equal(proposedRange('es', s, p), '07:50–08:25');
  const day = shot('1.2', { state: 'daylight', proposed_at: null });
  assert.equal(proposedRange('es', day, p), null);
});

test('hiddenCodes lists the shots the essentials filter hides', () => {
  const p = plan([shot('1.1', { essential: true }), shot('1.2'), shot('1.3')]);
  assert.deepEqual(hiddenCodes(p), ['1.2', '1.3']);
});
