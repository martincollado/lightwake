// SPDX-License-Identifier: AGPL-3.0-or-later
// Weather helpers: units by locale, the age of a forecast, the day to ask for and the glyph of a
// WMO code. The API always speaks SI (m/s, °C, mm, m); conversion is only for display.

import type { Api } from './api.ts';
import { type FormatLocale, formatNumber } from './format.ts';
import { fmt } from './i18n/index.ts';
import type { WeatherBlock, WeatherFinding } from './types.ts';

const DASH = '—';

/** Display units per locale. One table, so changing a convention is a one-line edit. */
export const UNITS: Record<FormatLocale, { temperature: 'C' | 'F'; wind: 'kmh' | 'mph' }> = {
  es: { temperature: 'C', wind: 'kmh' },
  en: { temperature: 'F', wind: 'mph' },
};

export function formatTemp(locale: FormatLocale, celsius: number | null | undefined): string {
  if (celsius == null || !Number.isFinite(celsius)) return DASH;
  const f = UNITS[locale].temperature === 'F';
  return `${formatNumber(locale, Math.round(f ? (celsius * 9) / 5 + 32 : celsius))} °${f ? 'F' : 'C'}`;
}

export function formatWind(locale: FormatLocale, ms: number | null | undefined): string {
  if (ms == null || !Number.isFinite(ms)) return DASH;
  const mph = UNITS[locale].wind === 'mph';
  return `${formatNumber(locale, Math.round(ms * (mph ? 2.236936 : 3.6)))} ${mph ? 'mph' : 'km/h'}`;
}

export function formatPercent(locale: FormatLocale, value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return DASH;
  return `${formatNumber(locale, Math.round(value))} %`;
}

export function formatRain(locale: FormatLocale, mm: number | null | undefined): string {
  if (mm == null || !Number.isFinite(mm)) return DASH;
  return locale === 'en'
    ? `${formatNumber(locale, mm / 25.4, 2)} in`
    : `${formatNumber(locale, mm, 1)} mm`;
}

export function formatVisibility(locale: FormatLocale, m: number | null | undefined): string {
  if (m == null || !Number.isFinite(m)) return DASH;
  return locale === 'en'
    ? `${formatNumber(locale, m / 1609.344, 1)} mi`
    : `${formatNumber(locale, m / 1000, 1)} km`;
}

/** A finding's figure in the display unit (the API sends SI plus the unit it is in). */
export function formatFigure(locale: FormatLocale, figure: number, unit: string): string {
  switch (unit) {
    case 'm/s':
      return formatWind(locale, figure);
    case '°C':
      return formatTemp(locale, figure);
    case 'mm':
      return formatRain(locale, figure);
    case 'm':
      return formatVisibility(locale, figure);
    case '%':
      return formatPercent(locale, figure);
    default:
      return `${formatNumber(locale, figure, 1)} ${unit}`;
  }
}

/** The sentence of a finding, or null when the catalogue does not know the key. */
export function findingText(
  catalogue: Record<string, string>,
  locale: FormatLocale,
  finding: WeatherFinding,
): string | null {
  const key = finding.title_key.replace(/^weather\.finding\./, '');
  const template = catalogue[key];
  return template
    ? fmt(template, { figure: formatFigure(locale, finding.figure, finding.unit) })
    : null;
}

export type AgeUnit = 'minutes' | 'hours' | 'days';

/** How long ago a forecast was fetched, as a count and the unit to say it in. */
export function ageOf(ageHours: number): { unit: AgeUnit; n: number } {
  if (ageHours < 1) return { unit: 'minutes', n: Math.max(1, Math.round(ageHours * 60)) };
  if (ageHours < 48) return { unit: 'hours', n: Math.round(ageHours) };
  return { unit: 'days', n: Math.round(ageHours / 24) };
}

export interface DayWeather {
  /** Blocks of the day, by location name. Empty when nothing could be loaded. */
  blocks: Map<string, WeatherBlock>;
  date: string | null;
  /** The project has no shoot dates, so today was asked for. */
  noShootDates: boolean;
  /** The request itself failed (distinct from a provider that is offline, which is a status). */
  failed: boolean;
  horizonDays: number;
}

/**
 * Loads the forecast for the next shoot day of the project (the last one when they are all past),
 * or for today when the project has no shoot dates. Never throws: a failure is `failed`.
 */
export async function loadDayWeather(api: Api, slug: string, today: string): Promise<DayWeather> {
  const out: DayWeather = {
    blocks: new Map(),
    date: null,
    noShootDates: false,
    failed: false,
    horizonDays: 16,
  };
  try {
    let res = await api.weather(slug, { next: true });
    if (res.status === 'no_dates') {
      out.noShootDates = true;
      res = await api.weather(slug, { date: today });
    }
    out.horizonDays = res.horizon_days;
    const day = res.days[0];
    if (day) {
      out.date = day.date;
      for (const block of day.locations) out.blocks.set(block.location.name, block);
    }
  } catch {
    out.failed = true;
  }
  return out;
}

export type SkyKind = 'clear' | 'cloudy' | 'fog' | 'rain' | 'snow' | 'storm';

/** WMO weather code to a coarse sky kind (codes 0 to 99; unknown codes are no glyph at all). */
export function skyKind(code: number | null | undefined): SkyKind | null {
  if (code == null) return null;
  if (code <= 1) return 'clear';
  if (code <= 3) return 'cloudy';
  if (code === 45 || code === 48) return 'fog';
  if (code >= 95 && code <= 99) return 'storm';
  if ((code >= 71 && code <= 77) || code === 85 || code === 86) return 'snow';
  if ((code >= 51 && code <= 67) || (code >= 80 && code <= 82)) return 'rain';
  return null;
}
