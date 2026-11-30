// SPDX-License-Identifier: AGPL-3.0-or-later
// Geometry of the hourly sun chart (E11): elevation bars coloured by light window, azimuth under
// the hour. Pure maths; the island draws what this returns.
import { type SunSegmentKind, windowKind } from './sun.ts';
import type { SunSample, SunWindow } from './types.ts';

export interface SunBar {
  time: string;
  azimuth: number;
  elevation: number;
  kind: SunSegmentKind;
  x: number;
  y: number;
  width: number;
  height: number;
  /** Where the elevation label sits (above the bar). */
  labelY: number;
}

export interface SunChartOptions {
  width: number;
  /** Height of the bar area (labels and axis are drawn outside of it). */
  height: number;
  /** Fraction of a column left empty between bars, 0..1. */
  gap?: number;
  /** A bar of a sun at or below the horizon is still drawn this tall, so it can be seen. */
  minBar?: number;
}

/** Elevation at or above which an hour is part of the chart: the night limit of the domain. */
export const VISIBLE_FROM_ELEVATION = -6;

/** Samples worth drawing: from the first to the last hour with the sun above the night limit. */
export function visibleSamples(
  samples: readonly SunSample[],
  from = VISIBLE_FROM_ELEVATION,
): SunSample[] {
  const first = samples.findIndex((s) => s.elevation >= from);
  if (first < 0) return [];
  let last = first;
  samples.forEach((s, i) => {
    if (s.elevation >= from) last = i;
  });
  return samples.slice(first, last + 1);
}

/** The colour family of a sample: the domain's `low` is the raking light; `night` stays night. */
export function sampleKind(sample: Pick<SunSample, 'kind'>): SunSegmentKind {
  if (sample.kind === 'night') return 'night';
  if (sample.kind === 'day') return 'day';
  return windowKind(sample.kind) ?? 'day';
}

/**
 * Bars for the samples. The tallest is the day's highest sun; heights are linear in elevation,
 * so the shape is the sun's real arc. Negative elevations are a thin bar at the baseline.
 */
export function barGeometry(samples: readonly SunSample[], options: SunChartOptions): SunBar[] {
  if (samples.length === 0) return [];
  const { width, height, gap = 0.2, minBar = 3 } = options;
  const column = width / samples.length;
  const barWidth = column * (1 - gap);
  const peak = Math.max(1, ...samples.map((s) => s.elevation));
  const room = height - 18; // headroom for the elevation label
  return samples.map((s, i) => {
    const barHeight =
      s.elevation <= 0 ? minBar : Math.max(minBar, Math.round((s.elevation / peak) * room));
    const y = height - barHeight;
    return {
      time: s.time,
      azimuth: s.azimuth,
      elevation: s.elevation,
      kind: sampleKind(s),
      x: Math.round((i * column + (column - barWidth) / 2) * 10) / 10,
      y,
      width: Math.round(barWidth * 10) / 10,
      height: barHeight,
      labelY: y - 5,
    };
  });
}

/** The windows of one family, in order (a day has a morning and an evening golden hour). */
export function windowsOfKind(
  windows: readonly SunWindow[],
  kind: SunSegmentKind,
): { start: string; end: string }[] {
  return windows
    .filter((w) => w.kind !== 'night' && w.kind !== 'day' && windowKind(w.kind) === kind)
    .map(({ start, end }) => ({ start, end }));
}

/** `YYYY-MM-DD` shifted by whole days, as a calendar date (no time zone involved). */
export function shiftDay(day: string, days: number): string {
  const date = new Date(`${day}T00:00:00Z`);
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}
