// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · The tide card without the screen: what the answer of `GET …/tides` means for the reader
// (a figure, or a reason to check the table), and the approximate curve drawn from the extremes.
// Pure, so `node --test` covers it. Nothing here makes a figure up: the curve only joins the
// extremes the table gave, and only between the first and the last of the day.
import type { LocationTides, TideExtreme, TideStatus } from './types.ts';

/** Why there is no figure: a status of the API, or the call itself failed. */
export type TideReason = Exclude<TideStatus, 'ok'> | 'failed';

export type TideView =
  | {
      kind: 'ok';
      extremes: TideExtreme[];
      station: NonNullable<LocationTides['station']>;
      attribution: string | null;
    }
  | { kind: 'check'; reason: TideReason };

/** The reasons that do not depend on the date: changing the day cannot fix them. */
const DATE_FREE: readonly TideReason[] = ['no_coordinates', 'no_port_nearby', 'unknown_station'];

export const dependsOnDate = (reason: TideReason): boolean => !DATE_FREE.includes(reason);

/** A figure only when the API says `ok`, the day has extremes and the port is named. */
export function tideView(data: LocationTides | null, failed = false): TideView {
  if (!data) return { kind: 'check', reason: failed ? 'failed' : 'unavailable' };
  if (data.status !== 'ok') return { kind: 'check', reason: data.status };
  const day = data.days?.find((d) => d.date === data.date) ?? data.days?.[0];
  if (day?.status !== 'ok' || day.extremes.length === 0 || !data.station) {
    return { kind: 'check', reason: 'no_data' };
  }
  return {
    kind: 'ok',
    extremes: day.extremes,
    station: data.station,
    attribution: data.source?.attribution ?? null,
  };
}

export interface TidePoint {
  type: TideExtreme['type'];
  time: string;
  height_m: number;
  x: number;
  y: number;
}

export interface TideCurve {
  /** SVG path of the approximate curve; empty with fewer than two extremes. */
  path: string;
  points: TidePoint[];
  /** Hour ticks of the day, left to right. */
  ticks: { x: number; label: string }[];
  baseline: number;
}

export interface TideCurveOptions {
  width: number;
  height: number;
  /** Room left at the sides and at the top and bottom for labels. */
  padX?: number;
  padTop?: number;
  padBottom?: number;
  /** Minutes between the samples of the curve. */
  stepMinutes?: number;
}

const DAY_MS = 24 * 3_600_000;
const LOW_LABEL_ROOM = 20;

/** Height between two extremes at fraction `f` (0..1): half a cosine, flat at both ends. */
export function cosineHeight(from: number, to: number, f: number): number {
  const clamped = Math.min(1, Math.max(0, f));
  return from + (to - from) * ((1 - Math.cos(Math.PI * clamped)) / 2);
}

const round1 = (n: number) => Math.round(n * 10) / 10;

/** Minutes since the local midnight of an extreme (`HH:MM`), or null when the text is not a time. */
function minutesOfDay(time: string): number | null {
  const match = /^(\d{2}):(\d{2})$/.exec(time);
  return match ? Number(match[1]) * 60 + Number(match[2]) : null;
}

/**
 * The tide of a day as an approximate curve. The x axis is the local day from 00:00 to 24:00
 * (placed from the first extreme's own clock time, so it follows the site's zone); the y axis spans
 * the day's lowest to highest water. Between two neighbouring extremes the height follows a
 * cosine, which is how a tide table is usually interpolated by hand: it is an approximation, and
 * outside the first and last extreme there is no line because the table did not give one.
 */
export function tideCurve(extremes: TideExtreme[], options: TideCurveOptions): TideCurve {
  const { width, height, padX = 16, padTop = 22, padBottom = 28, stepMinutes = 10 } = options;
  const sorted = [...extremes].sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  const first = sorted[0];
  const baseline = height - padBottom;
  const empty: TideCurve = { path: '', points: [], ticks: [], baseline };
  if (!first) return empty;
  const minutes = minutesOfDay(first.time);
  const firstMs = Date.parse(first.at);
  if (minutes === null || !Number.isFinite(firstMs)) return empty;
  const midnight = firstMs - minutes * 60_000;
  const innerW = width - 2 * padX;
  // The lowest water sits above the axis, so its label fits between the curve and the hour ticks.
  const innerH = baseline - LOW_LABEL_ROOM - padTop;
  const heights = sorted.map((e) => e.height_m);
  const low = Math.min(...heights);
  const high = Math.max(...heights);
  const span = high - low || 1;
  const xOf = (ms: number) => padX + Math.min(1, Math.max(0, (ms - midnight) / DAY_MS)) * innerW;
  const yOf = (h: number) => padTop + (1 - (h - low) / span) * innerH;

  const points: TidePoint[] = sorted.map((e) => ({
    type: e.type,
    time: e.time,
    height_m: e.height_m,
    x: round1(xOf(Date.parse(e.at))),
    y: round1(yOf(e.height_m)),
  }));

  const segments: string[] = [];
  for (let i = 0; i + 1 < sorted.length; i += 1) {
    const a = sorted[i];
    const b = sorted[i + 1];
    if (!a || !b) continue;
    const t0 = Date.parse(a.at);
    const t1 = Date.parse(b.at);
    const steps = Math.max(2, Math.ceil((t1 - t0) / (stepMinutes * 60_000)));
    for (let s = i === 0 ? 0 : 1; s <= steps; s += 1) {
      const f = s / steps;
      const ms = t0 + (t1 - t0) * f;
      const h = cosineHeight(a.height_m, b.height_m, f);
      segments.push(`${segments.length === 0 ? 'M' : 'L'}${round1(xOf(ms))} ${round1(yOf(h))}`);
    }
  }

  const ticks = [0, 6, 12, 18, 24].map((hour) => ({
    x: round1(padX + (hour / 24) * innerW),
    label: `${String(hour).padStart(2, '0')}:00`,
  }));
  return { path: segments.join(' '), points, ticks, baseline };
}
