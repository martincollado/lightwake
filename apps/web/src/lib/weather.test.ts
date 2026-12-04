// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { Api } from './api.ts';
import { CATALOGUE, LOCALES } from './i18n/index.ts';
import type { ProjectWeather, WeatherFinding } from './types.ts';
import {
  ageOf,
  findingText,
  formatFigure,
  formatRain,
  formatTemp,
  formatVisibility,
  formatWind,
  loadDayWeather,
  skyKind,
} from './weather.ts';

test('units follow the locale and unknown values are a dash, never zero', () => {
  assert.equal(formatWind('es', 10), '36 km/h');
  assert.equal(formatWind('en', 10), '22 mph');
  assert.equal(formatTemp('es', 15), '15 °C');
  assert.equal(formatTemp('en', 15), '59 °F');
  assert.equal(formatRain('es', 1.2), '1,2 mm');
  assert.equal(formatVisibility('es', 24000), '24,0 km');
  for (const locale of LOCALES) {
    assert.equal(formatWind(locale, null), '—');
    assert.equal(formatTemp(locale, undefined), '—');
    assert.equal(formatRain(locale, Number.NaN), '—');
  }
});

test('figures are converted from the unit the API sends', () => {
  assert.equal(formatFigure('es', 13, 'm/s'), '47 km/h');
  assert.equal(formatFigure('es', 75, '%'), '75 %');
  assert.equal(formatFigure('en', 0, '°C'), '32 °F');
});

test('the age of a forecast picks minutes, hours or days', () => {
  assert.deepEqual(ageOf(0.2), { unit: 'minutes', n: 12 });
  assert.deepEqual(ageOf(2), { unit: 'hours', n: 2 });
  assert.deepEqual(ageOf(72), { unit: 'days', n: 3 });
});

test('WMO codes map to a coarse sky and unknown ones to none', () => {
  assert.equal(skyKind(0), 'clear');
  assert.equal(skyKind(3), 'cloudy');
  assert.equal(skyKind(45), 'fog');
  assert.equal(skyKind(63), 'rain');
  assert.equal(skyKind(73), 'snow');
  assert.equal(skyKind(96), 'storm');
  assert.equal(skyKind(null), null);
  assert.equal(skyKind(12), null);
});

test('every finding key the API can emit has a sentence in both languages', () => {
  const keys = [
    'cloud_overcast',
    'cloud_low_golden',
    'cloud_high_golden',
    'rain_prob',
    'rain_amount',
    'wind',
    'gusts',
    'wind_sound',
    'visibility',
    'cold',
    'heat',
  ];
  for (const locale of LOCALES) {
    const catalogue = CATALOGUE[locale].weather.finding as Record<string, string>;
    for (const key of keys) {
      const finding: WeatherFinding = {
        severity: 'warn',
        title_key: `weather.finding.${key}`,
        params: {},
        figure: 12,
        unit: key === 'rain_amount' ? 'mm' : '%',
        source: 'open-meteo (best_match)',
      };
      const text = findingText(catalogue, locale, finding);
      assert.ok(text && !text.includes('{'), `${locale}:${key}`);
    }
    const unknown = findingText(catalogue, locale, {
      severity: 'info',
      title_key: 'weather.finding.nope',
      params: {},
      figure: 1,
      unit: '%',
      source: '',
    });
    assert.equal(unknown, null);
  }
});

const day = (status: ProjectWeather['status'], days: ProjectWeather['days']): ProjectWeather => ({
  project: 'p',
  status,
  shoot_from: null,
  shoot_to: null,
  next_day: null,
  network_enabled: true,
  source_name: 'MET Norway',
  attribution: 'Based on data from MET Norway (CC BY 4.0)',
  attribution_url: 'https://api.met.no/doc/License',
  horizon_days: 9,
  days,
});

test('loadDayWeather asks for the next shoot day, falls back to today and never throws', async () => {
  const asked: unknown[] = [];
  const block = { location: { name: 'Faro' }, date: '2026-11-25', status: 'ok' } as never;
  const withDates = {
    weather: async (_slug: string, opts: unknown) => {
      asked.push(opts);
      return day('ok', [{ date: '2026-11-25', locations: [block] }]);
    },
  } as unknown as Api;
  const a = await loadDayWeather(withDates, 'p', '2026-11-22');
  assert.deepEqual(asked, [{ next: true }]);
  assert.equal(a.blocks.get('Faro')?.date, '2026-11-25');
  assert.equal(a.noShootDates, false);

  const noDates = {
    weather: async (_slug: string, opts: { next?: boolean; date?: string }) =>
      opts.next ? day('no_dates', []) : day('ok', [{ date: opts.date ?? '', locations: [block] }]),
  } as unknown as Api;
  const b = await loadDayWeather(noDates, 'p', '2026-11-22');
  assert.equal(b.noShootDates, true);
  assert.equal(b.date, '2026-11-22');

  const broken = {
    weather: async () => {
      throw new Error('boom');
    },
  } as unknown as Api;
  const c = await loadDayWeather(broken, 'p', '2026-11-22');
  assert.equal(c.failed, true);
  assert.equal(c.blocks.size, 0);
});
