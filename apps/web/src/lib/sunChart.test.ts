// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { barGeometry, sampleKind, shiftDay, visibleSamples, windowsOfKind } from './sunChart.ts';
import type { SunSample } from './types.ts';

const sample = (hour: number, elevation: number, kind: string, azimuth = 100): SunSample => ({
  time: `${String(hour).padStart(2, '0')}:00`,
  hour,
  azimuth,
  elevation,
  kind,
});

const DAY: SunSample[] = [
  sample(6, -20, 'night'),
  sample(7, -9, 'night'),
  sample(8, -4, 'golden'),
  sample(9, 5, 'golden'),
  sample(10, 13, 'day'),
  sample(12, 26, 'day'),
  sample(17, 6, 'low'),
  sample(18, -4, 'golden'),
  sample(19, -12, 'night'),
];

test('visibleSamples keeps the span from the first to the last hour above the night limit', () => {
  assert.deepEqual(
    visibleSamples(DAY).map((s) => s.time),
    ['08:00', '09:00', '10:00', '12:00', '17:00', '18:00'],
  );
  assert.deepEqual(visibleSamples([sample(1, -30, 'night')]), []);
  assert.deepEqual(visibleSamples([]), []);
});

test('barGeometry scales to the highest sun and lays bars out evenly', () => {
  const bars = barGeometry(visibleSamples(DAY), { width: 600, height: 200, gap: 0.2 });
  assert.equal(bars.length, 6);
  const tallest = bars.reduce((a, b) => (b.height > a.height ? b : a));
  assert.equal(tallest.elevation, 26);
  assert.equal(tallest.height, 200 - 18);
  assert.equal(tallest.y, 18); // top of the bar leaves room for its label
  // linear: 13° is half of 26°
  const half = bars.find((b) => b.elevation === 13);
  assert.equal(half?.height, Math.round((13 / 26) * 182));
  // the sun below the horizon is a thin line on the baseline, never a negative height
  const low = bars.find((b) => b.elevation === -4);
  assert.equal(low?.height, 3);
  assert.equal((low?.y ?? 0) + (low?.height ?? 0), 200);
  // columns are 100 px wide, the bar is 80 px, centred
  assert.equal(bars[0]?.x, 10);
  assert.equal(bars[0]?.width, 80);
  assert.equal(bars[1]?.x, 110);
  for (const bar of bars) assert.ok(bar.x >= 0 && bar.x + bar.width <= 600);
});

test('barGeometry of nothing is nothing', () => {
  assert.deepEqual(barGeometry([], { width: 100, height: 100 }), []);
});

test('sampleKind maps the domain windows to colour families', () => {
  assert.equal(sampleKind({ kind: 'low' }), 'raking');
  assert.equal(sampleKind({ kind: 'golden' }), 'golden');
  assert.equal(sampleKind({ kind: 'blue' }), 'blue');
  assert.equal(sampleKind({ kind: 'night' }), 'night');
  assert.equal(sampleKind({ kind: 'day' }), 'day');
  assert.equal(sampleKind({ kind: 'something-new' }), 'day');
});

test('windowsOfKind lists morning and evening windows of a family', () => {
  const windows = [
    { kind: 'night', start: 'a', end: 'b' },
    { kind: 'golden', start: '1', end: '2' },
    { kind: 'day', start: '2', end: '3' },
    { kind: 'golden', start: '4', end: '5' },
    { kind: 'low', start: '3', end: '4' },
  ];
  assert.deepEqual(windowsOfKind(windows, 'golden'), [
    { start: '1', end: '2' },
    { start: '4', end: '5' },
  ]);
  assert.deepEqual(windowsOfKind(windows, 'raking'), [{ start: '3', end: '4' }]);
  assert.deepEqual(windowsOfKind(windows, 'blue'), []);
});

test('shiftDay moves a calendar day across month, year and leap boundaries', () => {
  assert.equal(shiftDay('2026-11-30', 1), '2026-12-01');
  assert.equal(shiftDay('2026-01-01', -1), '2025-12-31');
  assert.equal(shiftDay('2028-02-28', 1), '2028-02-29');
});
