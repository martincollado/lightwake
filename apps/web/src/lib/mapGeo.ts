// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure geometry and parsing for the map (E10). Imports no map library: `node --test` runs it.
import type { SiteLocation } from './types.ts';

export interface LatLon {
  lat: number;
  lon: number;
}

/** `[[west, south], [east, north]]`, the shape MapLibre's `fitBounds` takes. */
export type Bounds = [[number, number], [number, number]];

export const hasCoords = (
  location: Pick<SiteLocation, 'lat' | 'lon'>,
): location is { lat: number; lon: number } =>
  typeof location.lat === 'number' &&
  typeof location.lon === 'number' &&
  Number.isFinite(location.lat) &&
  Number.isFinite(location.lon);

/** The box around some points, or null when there are none. Non-finite points are ignored. */
export function boundsOf(points: readonly LatLon[]): Bounds | null {
  const valid = points.filter((p) => Number.isFinite(p.lat) && Number.isFinite(p.lon));
  if (valid.length === 0) return null;
  let west = 180;
  let east = -180;
  let south = 90;
  let north = -90;
  for (const p of valid) {
    west = Math.min(west, p.lon);
    east = Math.max(east, p.lon);
    south = Math.min(south, p.lat);
    north = Math.max(north, p.lat);
  }
  return [
    [west, south],
    [east, north],
  ];
}

/** Grows a box so that a single point (or a very tight cluster) still has a readable extent. */
export function ensureSpan(bounds: Bounds, minSpanDeg = 0.01): Bounds {
  const [[west, south], [east, north]] = bounds;
  const grow = (low: number, high: number, limit: number): [number, number] => {
    if (high - low >= minSpanDeg) return [low, high];
    const mid = (low + high) / 2;
    const half = minSpanDeg / 2;
    return [Math.max(-limit, mid - half), Math.min(limit, mid + half)];
  };
  const [w, e] = grow(west, east, 180);
  const [s, n] = grow(south, north, 90);
  return [
    [w, s],
    [e, n],
  ];
}

/** What the map frames: the highlighted locations if any have coordinates, else all located. */
export function framing(
  locations: readonly SiteLocation[],
  highlighted: ReadonlySet<string>,
): Bounds | null {
  const located = locations.filter(hasCoords);
  const focus = located.filter((l) => highlighted.has(l.id));
  const box = boundsOf(
    (focus.length > 0 ? focus : located).map((l) => ({
      lat: l.lat as number,
      lon: l.lon as number,
    })),
  );
  return box ? ensureSpan(box) : null;
}

const SHOT_CODE = /^\d{1,4}\.\d{1,4}$/;

/** `?shots=1.1,1.2` → `['1.1', '1.2']`. Blank, malformed and repeated codes are dropped. */
export function parseShotsParam(raw: string | null | undefined): string[] {
  if (!raw) return [];
  const out: string[] = [];
  for (const part of raw.split(',')) {
    const code = part.trim();
    if (SHOT_CODE.test(code) && !out.includes(code)) out.push(code);
  }
  return out;
}

/** Ids of the locations used by any of those shots. A code that matches nothing adds nothing. */
export function locationsForShots(
  locations: readonly SiteLocation[],
  codes: readonly string[],
): Set<string> {
  const wanted = new Set(codes);
  return new Set(locations.filter((l) => l.shots.some((s) => wanted.has(s.code))).map((l) => l.id));
}

export type ListFilter = 'all' | 'to_check' | 'no_coords';

export function matchesFilter(location: SiteLocation, filter: ListFilter): boolean {
  if (filter === 'to_check') return location.reality === 'to_check';
  // Indoors nothing is missing.
  if (filter === 'no_coords') return !hasCoords(location) && location.setting !== 'interior';
  return true;
}

export function countByFilter(locations: readonly SiteLocation[]): Record<ListFilter, number> {
  return {
    all: locations.length,
    to_check: locations.filter((l) => matchesFilter(l, 'to_check')).length,
    no_coords: locations.filter((l) => matchesFilter(l, 'no_coords')).length,
  };
}

/** Rounds to the 6 decimals the database keeps (about 10 cm). */
export const round6 = (value: number): number => Math.round(value * 1e6) / 1e6;

const NUMBER = String.raw`[-+]?\d+(?:[.,]\d+)?`;
const PAIR = new RegExp(
  String.raw`^\(?\s*(${NUMBER})\s*°?\s*(?:[,;]|\s)\s*(${NUMBER})\s*°?\s*\)?$`,
);

/**
 * Reads «43.7623, -3.8100»: latitude first, `,` `;` or a space between them, optional
 * parentheses and degree signs, a decimal comma when `;` or a space separates the two. Out of
 * range or not a pair gives null: a coordinate is never guessed.
 */
export function parseCoords(input: string): LatLon | null {
  const text = input.trim();
  if (!text) return null;
  const match = PAIR.exec(text);
  if (!match) return null;
  const toNumber = (value: string | undefined) => Number((value ?? '').replace(',', '.'));
  const lat = toNumber(match[1]);
  const lon = toNumber(match[2]);
  if (!Number.isFinite(lat) || !Number.isFinite(lon)) return null;
  if (lat < -90 || lat > 90 || lon < -180 || lon > 180) return null;
  return { lat: round6(lat), lon: round6(lon) };
}

/** The text a field shows for a point: `43.762300, -3.810000`. */
export const formatLatLon = (point: LatLon): string =>
  `${point.lat.toFixed(6)}, ${point.lon.toFixed(6)}`;
