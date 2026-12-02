// SPDX-License-Identifier: AGPL-3.0-or-later
// Locale-aware formatters. Times of the edit are seconds; shoot hours carry the place's IANA zone.

export type FormatLocale = 'es' | 'en';

const DASH = '—';

/** Seconds as `m:ss` (or `h:mm:ss` from one hour). Null or invalid gives an em dash. */
export function formatDuration(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || seconds < 0) {
    return DASH;
  }
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = total % 60;
  const ss = String(s).padStart(2, '0');
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${ss}` : `${m}:${ss}`;
}

/** `0:00–0:14`, or an em dash when either end is missing. */
export function formatRange(start: number | null | undefined, end: number | null | undefined) {
  if (start == null || end == null) return DASH;
  return `${formatDuration(start)}–${formatDuration(end)}`;
}

/** Length of a shot in seconds, or null if it cannot be known. */
export function shotLength(start: number | null | undefined, end: number | null | undefined) {
  if (start == null || end == null || end < start) return null;
  return Math.round((end - start) * 10) / 10;
}

/** A date such as `mié 25 nov` / `Wed Nov 25`. A bare `YYYY-MM-DD` is read as a calendar day. An
 *  instant is read in `timeZone` when given (pair it with `formatClock` in the same zone, or the day
 *  and the hour can disagree around midnight), else in the runtime's zone. */
export function formatDate(
  locale: FormatLocale,
  value: string | Date | null | undefined,
  timeZone?: string | null,
): string {
  if (!value) return DASH;
  const isBareDay = typeof value === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(value);
  const date = isBareDay ? new Date(`${value}T00:00:00Z`) : new Date(value);
  if (Number.isNaN(date.getTime())) return DASH;
  return new Intl.DateTimeFormat(locale, {
    weekday: 'short',
    day: 'numeric',
    month: 'short',
    ...(isBareDay ? { timeZone: 'UTC' } : timeZone ? { timeZone } : {}),
  })
    .format(date)
    .replace(/\./g, '');
}

/** A calendar day with its year, `5 dic 2026` / `Dec 5, 2026`, from a bare `YYYY-MM-DD`. */
export function formatDay(locale: FormatLocale, value: string | null | undefined): string {
  if (!value || !/^\d{4}-\d{2}-\d{2}$/.test(value)) return DASH;
  const date = new Date(`${value}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return DASH;
  return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeZone: 'UTC' })
    .format(date)
    .replace(/\./g, '');
}

/** A full date with year, for history lists. */
export function formatDateTime(locale: FormatLocale, value: string | null | undefined): string {
  if (!value) return DASH;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return DASH;
  return new Intl.DateTimeFormat(locale, { dateStyle: 'medium', timeStyle: 'short' }).format(date);
}

/** Wall-clock time in a place's IANA zone: 24 h in Spanish, 12 h in English. */
export function formatClock(
  locale: FormatLocale,
  value: string | null | undefined,
  timeZone?: string | null,
): string {
  if (!value) return DASH;
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return DASH;
  try {
    return new Intl.DateTimeFormat(locale, {
      hour: '2-digit',
      minute: '2-digit',
      ...(timeZone ? { timeZone } : {}),
    }).format(date);
  } catch {
    return new Intl.DateTimeFormat(locale, { hour: '2-digit', minute: '2-digit' }).format(date);
  }
}

/** `0,21 $` in Spanish and `$0.21` in English. */
export function formatMoney(locale: FormatLocale, amount: number, currency = 'USD'): string {
  return new Intl.NumberFormat(locale, {
    style: 'currency',
    currency,
    currencyDisplay: 'narrowSymbol',
  }).format(amount);
}

export function formatNumber(locale: FormatLocale, value: number, digits = 0): string {
  return new Intl.NumberFormat(locale, {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  }).format(value);
}

/** Degrees with a rounded value, e.g. `26°`. */
export function formatDegrees(locale: FormatLocale, value: number | null | undefined): string {
  if (value == null || !Number.isFinite(value)) return DASH;
  return `${formatNumber(locale, Math.round(value))}°`;
}

/** `43.7623° N, 3.8100° W` in mono data rows. */
export function formatCoords(lat: number | null, lon: number | null): string {
  if (lat == null || lon == null) return DASH;
  const ns = lat >= 0 ? 'N' : 'S';
  const ew = lon >= 0 ? 'E' : 'W';
  return `${Math.abs(lat).toFixed(4)}° ${ns}, ${Math.abs(lon).toFixed(4)}° ${ew}`;
}

/** Whole days from `now` until `iso`, never negative. Null when there is no date. */
export function daysUntil(iso: string | null | undefined, now: Date = new Date()): number | null {
  if (!iso) return null;
  const target = new Date(iso).getTime();
  if (Number.isNaN(target)) return null;
  return Math.max(0, Math.ceil((target - now.getTime()) / 86_400_000));
}

/** Today as `YYYY-MM-DD` in the given zone (the day the sun is asked for). */
export function todayIn(timeZone?: string | null, now: Date = new Date()): string {
  try {
    const parts = new Intl.DateTimeFormat('en-CA', {
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
      ...(timeZone ? { timeZone } : {}),
    }).format(now);
    return parts;
  } catch {
    return now.toISOString().slice(0, 10);
  }
}
