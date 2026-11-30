// SPDX-License-Identifier: AGPL-3.0-or-later
// Canvas side panels (Sites complement panel, shot inspector): copy, typed API calls and the pure
// view logic. Only imports types and pure helpers, so node:test can run it.
import type { Api } from './api.ts';
import { formatClock, formatDuration, shotLength } from './format.ts';
import { boardEn } from './i18n/board.en.ts';
import { boardEs } from './i18n/board.es.ts';
import type { LocationSun, ProjectDoc, RealityStatus, Shot, SiteLocation } from './types.ts';

export type BoardCopy = typeof boardEs;
export type BoardLocale = 'es' | 'en';
export const BOARD: Record<BoardLocale, BoardCopy> = { es: boardEs, en: boardEn };
export const boardCopy = (locale: BoardLocale): BoardCopy => BOARD[locale];

const DASH = '—';
const seg = encodeURIComponent;

// ── Typed calls (reuse the existing endpoints) ─────────────────────────────────────────────────

/** `GET /v1/projects/{slug}/locations`. */
export const fetchSites = (api: Api, slug: string): Promise<SiteLocation[]> => api.locations(slug);

/** `GET /v1/projects/{slug}/locations/{id}/sun`; a failure is `null` (the sun line is optional). */
export async function fetchSiteSun(
  api: Api,
  slug: string,
  id: string,
  date?: string,
): Promise<LocationSun | null> {
  try {
    return await api.locationSun(slug, id, date);
  } catch {
    return null;
  }
}

/** `GET /v1/projects/{slug}`: the shot, its part and the sites it uses. Always fresh. */
export interface ShotDetail {
  shot: Shot;
  partName: string | null;
  partOrder: string;
  /** The asset the project uses as its cover, if any. */
  coverAssetId: string | null;
}

export async function fetchShotDetail(
  api: Api,
  slug: string,
  code: string,
): Promise<ShotDetail | null> {
  return shotDetailOf(await api.project(slug), code);
}

export function shotDetailOf(doc: ProjectDoc, code: string): ShotDetail | null {
  const shot = doc.shots.find((s) => s.code === code);
  if (!shot) return null;
  const partOrder = shot.code.split('.')[0] ?? '';
  const part = doc.parts.find((p) => String(p.order) === partOrder);
  return {
    shot,
    partName: part?.name ?? null,
    partOrder,
    coverAssetId: doc.project?.cover_asset_id ?? null,
  };
}

// ── Links ───────────────────────────────────────────────────────────────────────────────────────

export const sitesPageHref = (slug: string): string => `/p/${seg(slug)}/sitios`;
export const shotPageHref = (slug: string, code: string): string =>
  `/p/${seg(slug)}/planos/${seg(code)}`;

// ── Sites panel ─────────────────────────────────────────────────────────────────────────────────

export interface SiteRow {
  id: string;
  name: string;
  shotCodes: string[];
  reality: RealityStatus;
  lat: number | null;
  lon: number | null;
  /** The golden-hour start already formatted in the place's zone, or null when it is not known. */
  golden: string | null;
  hasCoords: boolean;
}

export const hasCoordinates = (l: Pick<SiteLocation, 'lat' | 'lon'>): boolean =>
  typeof l.lat === 'number' &&
  typeof l.lon === 'number' &&
  Number.isFinite(l.lat) &&
  Number.isFinite(l.lon);

/** Shot codes in numeric part/order (`1.2` before `1.10`, `2.1` after both). */
export function sortCodes(codes: readonly string[]): string[] {
  const parts = (code: string) => code.split('.').map((n) => Number.parseInt(n, 10));
  return [...codes].sort((a, b) => {
    const pa = parts(a);
    const pb = parts(b);
    for (let i = 0; i < Math.max(pa.length, pb.length); i++) {
      const x = pa[i] ?? 0;
      const y = pb[i] ?? 0;
      if (Number.isNaN(x) || Number.isNaN(y)) return a.localeCompare(b);
      if (x !== y) return x - y;
    }
    return 0;
  });
}

/** Start of the first golden-hour window of the day (the morning one), formatted in the zone. */
export function goldenStart(
  sun: Pick<LocationSun, 'windows' | 'timezone'> | null | undefined,
  locale: BoardLocale,
): string | null {
  const window = sun?.windows.find((w) => w.kind === 'golden');
  if (!window || !sun) return null;
  const text = formatClock(locale, window.start, sun.timezone);
  return text === DASH ? null : text;
}

/** One row per location, in the order the API gives; `suns` holds what was cheaply fetched. */
export function buildSiteRows(
  locations: readonly SiteLocation[],
  suns: Readonly<Record<string, LocationSun | null>>,
  locale: BoardLocale,
): SiteRow[] {
  return locations.map((l) => ({
    id: l.id,
    name: l.name,
    shotCodes: sortCodes(l.shots.map((s) => s.code)),
    reality: l.reality,
    lat: l.lat,
    lon: l.lon,
    hasCoords: hasCoordinates(l),
    golden: hasCoordinates(l) ? goldenStart(suns[l.id], locale) : null,
  }));
}

/** Clicking the chosen row clears the choice; any other row becomes the choice. */
export const nextSelection = (current: string | null, clicked: string): string | null =>
  current === clicked ? null : clicked;

/** The payload the host gets for a selection (null clears the highlight). */
export function selectionPayload(
  rows: readonly SiteRow[],
  id: string | null,
): { id: string; shotCodes: string[] } | null {
  const row = id ? rows.find((r) => r.id === id) : undefined;
  return row ? { id: row.id, shotCodes: row.shotCodes } : null;
}

// ── Shot inspector ──────────────────────────────────────────────────────────────────────────────

/** `1:39 – 1:49 · 10 s`; an em dash when either end is missing. */
export function formatShotRange(
  start: number | null | undefined,
  end: number | null | undefined,
  secondsLabel: (n: string) => string,
): string {
  if (start == null || end == null) return DASH;
  const length = shotLength(start, end);
  const range = `${formatDuration(start)} – ${formatDuration(end)}`;
  return length === null ? range : `${range} · ${secondsLabel(String(length))}`;
}

export interface ShotField {
  key: 'what' | 'site' | 'light' | 'sound';
  value: string;
}

const clean = (value: string | null | undefined): string | null => {
  const text = value?.trim();
  return text ? text : null;
};

/** QUÉ SE VE / SITIO / LUZ / SONIDO, only those present. The site falls back to the shot's group. */
export function shotFields(shot: Shot): ShotField[] {
  const site = clean(shot.site) ?? clean(shot.locations.join(' · ')) ?? clean(shot.group);
  const fields: Array<[ShotField['key'], string | null]> = [
    ['what', clean(shot.what)],
    ['site', site],
    ['light', clean(shot.light)],
    ['sound', clean(shot.sound)],
  ];
  return fields.flatMap(([key, value]) => (value ? [{ key, value }] : []));
}

/** The id of the frame to show: the current one (`shot.frame`), or null when there is none. */
export const frameAssetId = (shot: Pick<Shot, 'frame'>): string | null => shot.frame?.asset ?? null;

interface FindingLike {
  entity: { kind: string; code?: string; codes?: string[] } | null;
}

/** Findings of the assistant that point at this shot (by `code` or inside `codes`). */
export function countShotFindings(findings: readonly FindingLike[], code: string): number {
  return findings.filter(
    (f) => f.entity?.kind === 'shot' && (f.entity.code === code || f.entity.codes?.includes(code)),
  ).length;
}
