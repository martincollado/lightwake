// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { cosineHeight, dependsOnDate, tideCurve, tideView } from './tides.ts';
import type { LocationTides, TideExtreme } from './types.ts';

const ex = (type: 'high' | 'low', time: string, height_m: number): TideExtreme => ({
  type,
  at: `2026-11-25T${time}:00+01:00`,
  time,
  tz: 'CET',
  height_m,
});

const DAY = [
  ex('high', '03:19', 4.2),
  ex('low', '09:32', 0.8),
  ex('high', '15:47', 4.4),
  ex('low', '21:47', 0.65),
];

const answer = (patch: Partial<LocationTides>): LocationTides => ({
  date: '2026-11-25',
  location: 'Faro',
  timezone: 'Europe/Madrid',
  status: 'ok',
  check_it: false,
  message: '',
  station: { id: '3', name: 'Puerto Norte', match: 'nearest', distance_km: 4.1 },
  source: { label: 'IHM', attribution: '© IHM', official: true, heights: 'datum' },
  days: [{ date: '2026-11-25', status: 'ok', extremes: DAY }],
  ...patch,
});

test('cosineHeight is flat at the extremes and half way at the middle', () => {
  assert.equal(cosineHeight(1, 5, 0), 1);
  assert.equal(cosineHeight(1, 5, 1), 5);
  assert.ok(Math.abs(cosineHeight(1, 5, 0.5) - 3) < 1e-9);
  assert.equal(cosineHeight(1, 5, -2), 1); // out of range is clamped, not extrapolated
  assert.equal(cosineHeight(1, 5, 9), 5);
});

test('tideView gives the figure only when the answer really has one', () => {
  const view = tideView(answer({}));
  assert.equal(view.kind, 'ok');
  if (view.kind === 'ok') {
    assert.equal(view.extremes.length, 4);
    assert.equal(view.station.name, 'Puerto Norte');
    assert.equal(view.attribution, '© IHM');
  }
});

test('every missing figure is a reason to check, never an empty list passed off as data', () => {
  for (const status of [
    'unconfigured',
    'unavailable',
    'no_data',
    'unknown_station',
    'no_coordinates',
    'no_port_nearby',
  ] as const) {
    assert.deepEqual(tideView(answer({ status, days: undefined, station: null })), {
      kind: 'check',
      reason: status,
    });
  }
  // ok at the top but the day has no extremes, or no port: still «compruébalo»
  const noExtremes = answer({ days: [{ date: '2026-11-25', status: 'ok', extremes: [] }] });
  assert.deepEqual(tideView(noExtremes), { kind: 'check', reason: 'no_data' });
  const noTable = answer({ days: [{ date: '2026-11-25', status: 'no_data', extremes: DAY }] });
  assert.deepEqual(tideView(noTable), { kind: 'check', reason: 'no_data' });
  assert.deepEqual(tideView(answer({ station: null })), { kind: 'check', reason: 'no_data' });
  assert.deepEqual(tideView(null, true), { kind: 'check', reason: 'failed' });
});

test('only the reasons tied to the day offer to try another date', () => {
  assert.equal(dependsOnDate('no_data'), true);
  assert.equal(dependsOnDate('unconfigured'), true);
  assert.equal(dependsOnDate('failed'), true);
  assert.equal(dependsOnDate('no_coordinates'), false);
  assert.equal(dependsOnDate('no_port_nearby'), false);
  assert.equal(dependsOnDate('unknown_station'), false);
});

test('the curve passes through every extreme, high above low, left to right', () => {
  const curve = tideCurve(DAY, { width: 640, height: 200 });
  assert.equal(curve.points.length, 4);
  const [a, b, c, d] = curve.points;
  assert.ok(a && b && c && d);
  assert.ok(a.x < b.x && b.x < c.x && c.x < d.x);
  assert.ok(a.y < b.y && c.y < b.y && c.y < d.y); // a high is drawn higher (smaller y)
  assert.ok(c.y < a.y); // 4.4 m is above 4.2 m
  // the path starts at the first extreme and ends at the last one
  assert.ok(curve.path.startsWith(`M${a.x} ${a.y}`));
  assert.ok(curve.path.endsWith(`L${d.x} ${d.y}`));
  assert.deepEqual(
    curve.ticks.map((t) => t.label),
    ['00:00', '06:00', '12:00', '18:00', '24:00'],
  );
  assert.ok(curve.points.every((p) => p.y <= curve.baseline));
});

test('the x axis follows the local clock of the site', () => {
  // 12:00 local sits at the middle of the day
  const noon = tideCurve([ex('high', '12:00', 3), ex('low', '18:00', 1)], {
    width: 600,
    height: 200,
  });
  assert.equal(noon.points[0]?.x, noon.ticks[2]?.x);
});

test('with fewer than two extremes there are points but no line, and with none nothing', () => {
  const one = tideCurve([ex('high', '03:19', 4.2)], { width: 640, height: 200 });
  assert.equal(one.points.length, 1);
  assert.equal(one.path, '');
  assert.deepEqual(tideCurve([], { width: 640, height: 200 }).points, []);
  const flat = tideCurve([ex('high', '03:00', 2), ex('low', '09:00', 2)], {
    width: 640,
    height: 200,
  });
  assert.ok(flat.path.length > 0 && !flat.path.includes('NaN')); // equal heights do not divide by zero
});
