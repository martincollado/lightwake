// SPDX-License-Identifier: AGPL-3.0-or-later
// Turns the API's sun answer into the segments of the "mini sun" day bar (DESIGN.md §2 colours).
import type { Sun } from './types.ts';

export type SunSegmentKind = 'night' | 'blue' | 'golden' | 'raking' | 'day';

export interface SunSegment {
  kind: SunSegmentKind;
  /** Start and width as a percentage of the 24 h bar. */
  left: number;
  width: number;
}

/** Minutes since local midnight of an instant in the given IANA zone (UTC when unknown). */
export function minutesOfDay(iso: string, timeZone?: string | null): number {
  const date = new Date(iso);
  let parts: Intl.DateTimeFormatPart[];
  try {
    parts = new Intl.DateTimeFormat('en-GB', {
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
      ...(timeZone ? { timeZone } : { timeZone: 'UTC' }),
    }).formatToParts(date);
  } catch {
    parts = new Intl.DateTimeFormat('en-GB', {
      hour: '2-digit',
      minute: '2-digit',
      hourCycle: 'h23',
      timeZone: 'UTC',
    }).formatToParts(date);
  }
  const h = Number(parts.find((p) => p.type === 'hour')?.value ?? 0);
  const m = Number(parts.find((p) => p.type === 'minute')?.value ?? 0);
  return h * 60 + m;
}

/** Maps the free `kind` string of a window to a colour family. Unknown kinds are not drawn. */
export function windowKind(kind: string): SunSegmentKind | null {
  const k = kind.toLowerCase();
  if (k.includes('blue')) return 'blue';
  if (k.includes('gold')) return 'golden';
  if (k.includes('rak') || k.includes('graz') || k.includes('low')) return 'raking';
  return null;
}

const pct = (minutes: number) => Math.min(100, Math.max(0, (minutes / 1440) * 100));

export function sunSegments(sun: Sun, timeZone?: string | null): SunSegment[] {
  const rise = minutesOfDay(sun.sunrise, timeZone);
  const set = minutesOfDay(sun.sunset, timeZone);
  const segments: SunSegment[] = [{ kind: 'night', left: 0, width: 100 }];
  if (set > rise) {
    segments.push({ kind: 'day', left: pct(rise), width: pct(set) - pct(rise) });
  }
  for (const window of sun.windows) {
    const kind = windowKind(window.kind);
    if (!kind) continue;
    const start = minutesOfDay(window.start, timeZone);
    const end = minutesOfDay(window.end, timeZone);
    if (end <= start) continue;
    segments.push({ kind, left: pct(start), width: pct(end) - pct(start) });
  }
  return segments;
}
