// SPDX-License-Identifier: AGPL-3.0-or-later
// E10/E11 · The site form without the screen: reading a place from pasted text (coordinates or a
// map link), the draft of every field, what changed, and the reality rule («no inventar datos de
// realidad»). Pure, so `node --test` covers it. Nothing here guesses a place from a name: a place is a
// map click, a dragged pin or pasted text. Cloud adds a search (lib/geocode.ts) that only proposes;
// the proposal lands in `place` like any other text and the user's Save is what confirms it.
import { type LatLon, parseCoords, round6 } from './mapGeo.ts';
import type { RealityStatus, SiteLocation, SiteSetting, SiteWrite } from './types.ts';

const NUM = String.raw`[-+]?\d+(?:\.\d+)?`;
const inRange = (lat: number, lon: number): LatLon | null =>
  Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180
    ? { lat: round6(lat), lon: round6(lon) }
    : null;

const pairFrom = (match: RegExpExecArray | null, a = 1, b = 2): LatLon | null =>
  match ? inRange(Number(match[a]), Number(match[b])) : null;

const MAP_HOSTS = [
  /(^|\.)google\.[a-z.]+$/,
  /^maps\.app\.goo\.gl$/,
  /^goo\.gl$/,
  /(^|\.)openstreetmap\.org$/,
];

/** Short links (`maps.app.goo.gl/…`) hide the point behind a redirect: this app does not follow it. */
export function isShortMapsLink(input: string): boolean {
  try {
    const host = new URL(input.trim()).hostname.toLowerCase();
    return host === 'maps.app.goo.gl' || host === 'goo.gl';
  } catch {
    return false;
  }
}

/**
 * The point of a Google Maps or OpenStreetMap link. The pin (`!3d<lat>!4d<lon>`, `?q=`, `?ll=`,
 * `mlat/mlon`) wins over the viewport (`@lat,lon,zoom`, `#map=z/lat/lon`), which is only where the
 * map happened to be centred. Short links and anything else give null.
 */
export function parseMapsUrl(input: string): LatLon | null {
  let url: URL;
  try {
    url = new URL(input.trim());
  } catch {
    return null;
  }
  if (url.protocol !== 'https:' && url.protocol !== 'http:') return null;
  const host = url.hostname.toLowerCase();
  if (!MAP_HOSTS.some((re) => re.test(host))) return null;
  let decoded = input;
  try {
    decoded = decodeURIComponent(input);
  } catch {
    // keep the raw text
  }
  const pin = pairFrom(new RegExp(`!3d(${NUM})!4d(${NUM})`).exec(decoded));
  if (pin) return pin;
  for (const key of ['q', 'query', 'll', 'destination', 'daddr']) {
    const value = url.searchParams.get(key);
    if (value) {
      const point = parseCoords(value);
      if (point) return point;
    }
  }
  const lat = url.searchParams.get('mlat');
  const lon = url.searchParams.get('mlon');
  if (lat && lon) {
    const point = inRange(Number(lat), Number(lon));
    if (point) return point;
  }
  const view = pairFrom(new RegExp(`@(${NUM}),(${NUM})`).exec(decoded));
  if (view) return view;
  return pairFrom(new RegExp(`#map=\\d+(?:\\.\\d+)?/(${NUM})/(${NUM})`).exec(decoded));
}

/** «43.7623, -3.81» or a map link; null when it is neither (nothing is guessed). */
export function parsePlace(input: string): LatLon | null {
  const text = input.trim();
  if (!text) return null;
  return parseCoords(text) ?? parseMapsUrl(text);
}

/** Every editable field of a site, as the form holds it (all strings but `public`). */
export interface SiteDraft {
  name: string;
  /** «lat, lon» or a map link; empty means no coordinates. */
  place: string;
  timezone: string;
  public: boolean;
  /** null: nobody has said, and saving the form says nothing about it. */
  setting: SiteSetting | null;
  access: string;
  notes: string;
  mapQuery: string;
  tideStation: string;
}

export const DEFAULT_TIMEZONE = 'Europe/Madrid';

export const emptyDraft = (): SiteDraft => ({
  name: '',
  place: '',
  timezone: DEFAULT_TIMEZONE,
  public: true,
  setting: null,
  access: '',
  notes: '',
  mapQuery: '',
  tideStation: '',
});

export function draftFromLocation(location: SiteLocation, tideStation = ''): SiteDraft {
  return {
    name: location.name,
    place: location.lat != null && location.lon != null ? `${location.lat}, ${location.lon}` : '',
    timezone: location.timezone,
    public: location.public,
    setting: location.setting ?? null,
    access: location.access ?? '',
    notes: location.notes ?? '',
    mapQuery: location.map_query ?? '',
    tideStation,
  };
}

export type DraftError = 'name' | 'place' | 'timezone';

/** True when the runtime knows the IANA zone (the API checks again and stays the authority). */
export function isKnownTimezone(zone: string): boolean {
  try {
    new Intl.DateTimeFormat('en', { timeZone: zone });
    return true;
  } catch {
    return false;
  }
}

const orNull = (text: string): string | null => (text.trim() === '' ? null : text.trim());

/** The body to send, or the fields that are wrong. A blank place is «no coordinates». */
export function bodyFromDraft(
  draft: SiteDraft,
): { ok: true; body: SiteWrite } | { ok: false; errors: DraftError[] } {
  const errors: DraftError[] = [];
  if (!draft.name.trim()) errors.push('name');
  const point = draft.place.trim() ? parsePlace(draft.place) : null;
  if (draft.place.trim() && !point) errors.push('place');
  if (!isKnownTimezone(draft.timezone.trim())) errors.push('timezone');
  if (errors.length > 0) return { ok: false, errors };
  return {
    ok: true,
    body: {
      name: draft.name.trim(),
      lat: point?.lat ?? null,
      lon: point?.lon ?? null,
      timezone: draft.timezone.trim(),
      public: draft.public,
      ...(draft.setting ? { setting: draft.setting } : {}),
      access: orNull(draft.access),
      notes: orNull(draft.notes),
      map_query: orNull(draft.mapQuery),
    },
  };
}

/** Only what differs from the saved site, so a PATCH never rewrites a field the user did not touch. */
export function diffBody(location: SiteLocation, body: SiteWrite): Partial<SiteWrite> {
  const before: SiteWrite = {
    name: location.name,
    lat: location.lat,
    lon: location.lon,
    timezone: location.timezone,
    public: location.public,
    setting: location.setting ?? null,
    access: location.access,
    notes: location.notes,
    map_query: location.map_query,
  };
  const out: Partial<Record<keyof SiteWrite, unknown>> = {};
  for (const key of Object.keys(body) as (keyof SiteWrite)[]) {
    if (body[key] !== before[key]) out[key] = body[key];
  }
  // Latitude and longitude travel together (the API refuses half a pair).
  if ('lat' in out || 'lon' in out) {
    out.lat = body.lat;
    out.lon = body.lon;
  }
  return out as Partial<SiteWrite>;
}

export interface RealityDraft {
  status: RealityStatus;
  note: string;
  checkedOn: string;
}

export type RealityError = 'source' | 'date' | 'future';

/**
 * «No inventar datos de realidad»: «por comprobar» needs nothing, because it claims nothing; any
 * other state says where it comes from (the note) and when it was checked.
 */
export function checkReality(draft: RealityDraft, today: string): RealityError[] {
  if (draft.status === 'to_check') return [];
  const errors: RealityError[] = [];
  if (!draft.note.trim()) errors.push('source');
  if (!draft.checkedOn) errors.push('date');
  else if (draft.checkedOn > today) errors.push('future');
  return errors;
}

/** What goes to `PUT …/reality`: an unverified state sends no date and keeps no stale claim. */
export function realityBody(draft: RealityDraft): {
  status: RealityStatus;
  note: string | null;
  checked_on: string | null;
} {
  const verified = draft.status !== 'to_check';
  return {
    status: draft.status,
    note: orNull(draft.note),
    checked_on: verified && draft.checkedOn ? draft.checkedOn : null,
  };
}

/** The reality form that saves itself: one change of the three, or why it cannot be saved yet. */
export function siteRealityPatch(
  draft: RealityDraft,
  saved: RealityDraft,
  today: string,
):
  | { ok: true; patch: Partial<ReturnType<typeof realityBody>> }
  | { ok: false; errors: RealityError[] } {
  const next = realityBody(draft);
  const before = realityBody(saved);
  if (
    next.status === before.status &&
    next.note === before.note &&
    next.checked_on === before.checked_on
  )
    return { ok: true, patch: {} };
  const errors = checkReality(draft, today);
  return errors.length > 0 ? { ok: false, errors } : { ok: true, patch: next };
}

/** A new state needs its own day of checking: the old one is kept only by the state it dated. */
export function withStatus(
  draft: RealityDraft,
  status: RealityDraft['status'],
  saved: RealityDraft,
): RealityDraft {
  return { ...draft, status, checkedOn: status === saved.status ? saved.checkedOn : '' };
}
