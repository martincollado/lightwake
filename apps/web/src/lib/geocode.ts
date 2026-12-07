// SPDX-License-Identifier: AGPL-3.0-or-later
// Cloud · Finding a site's coordinates from a name or an address, for the site form. Pure logic and
// one request function (the fetch is injected, so `node --test` covers it with no network). The
// service is Cloud's `GET /cloud/geocode`; Community has none and keeps the manual path. Anything
// that is not a clean 200 means «search unavailable, place it by hand»: it never blocks a save.
import { type LatLon, round6 } from './mapGeo.ts';

export interface GeocodeCandidate {
  name: string;
  /** The rest of the address (town, region), to tell two places of the same name apart. */
  detail: string;
  lat: number;
  lon: number;
  kind: string;
  source: string;
}

export interface GeocodeResult {
  candidates: GeocodeCandidate[];
  attribution: string;
}

export const DEFAULT_ATTRIBUTION = '© OpenStreetMap contributors';
export const GEOCODE_LIMIT = 5;
const MIN_QUERY = 3;
const MAX_QUERY = 200;

const inRange = (lat: number, lon: number) =>
  Number.isFinite(lat) && Number.isFinite(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180;

/** The centre of some points (the project's sites), or null when there are none. */
export function centroidOf(
  points: readonly { lat: number | null; lon: number | null }[],
): LatLon | null {
  const valid = points.filter(
    (p): p is LatLon => p.lat !== null && p.lon !== null && inRange(p.lat, p.lon),
  );
  if (valid.length === 0) return null;
  const lat = valid.reduce((sum, p) => sum + p.lat, 0) / valid.length;
  // Longitudes are averaged on the circle, so a project that straddles ±180° does not land opposite.
  const x = valid.reduce((sum, p) => sum + Math.cos((p.lon * Math.PI) / 180), 0);
  const y = valid.reduce((sum, p) => sum + Math.sin((p.lon * Math.PI) / 180), 0);
  const lon = x === 0 && y === 0 ? (valid[0]?.lon ?? 0) : (Math.atan2(y, x) * 180) / Math.PI;
  return { lat: round6(lat), lon: round6(lon) };
}

/** The text to search, trimmed and capped, or null when it is too short to mean anything. */
export function cleanQuery(text: string): string | null {
  const q = text.trim().replace(/\s+/g, ' ').slice(0, MAX_QUERY);
  return q.length >= MIN_QUERY ? q : null;
}

/** `/cloud/geocode?q=…&near=lat,lon&limit=5&lang=es`; `near` is left out when there is none. */
export function geocodePath(query: string, near: LatLon | null, lang: string): string {
  const params = new URLSearchParams({ q: query });
  if (near && inRange(near.lat, near.lon)) params.set('near', `${near.lat},${near.lon}`);
  params.set('limit', String(GEOCODE_LIMIT));
  params.set('lang', lang === 'en' ? 'en' : 'es');
  return `/cloud/geocode?${params.toString()}`;
}

/** What the service answered, with anything malformed dropped (a bad row never breaks the form). */
export function parseGeocodeResponse(json: unknown): GeocodeResult | null {
  if (typeof json !== 'object' || json === null) return null;
  const body = json as { candidates?: unknown; attribution?: unknown };
  if (!Array.isArray(body.candidates)) return null;
  const candidates: GeocodeCandidate[] = [];
  for (const row of body.candidates) {
    if (typeof row !== 'object' || row === null) continue;
    const r = row as Record<string, unknown>;
    const name = typeof r.name === 'string' ? r.name.trim() : '';
    const lat = typeof r.lat === 'number' ? r.lat : Number.NaN;
    const lon = typeof r.lon === 'number' ? r.lon : Number.NaN;
    if (!name || !inRange(lat, lon)) continue;
    candidates.push({
      name,
      detail: typeof r.detail === 'string' ? r.detail.trim() : '',
      lat: round6(lat),
      lon: round6(lon),
      kind: typeof r.kind === 'string' ? r.kind : '',
      source: typeof r.source === 'string' ? r.source : '',
    });
  }
  const attribution =
    typeof body.attribution === 'string' && body.attribution.trim()
      ? body.attribution.trim()
      : DEFAULT_ATTRIBUTION;
  return { candidates: dedupe(candidates).slice(0, GEOCODE_LIMIT), attribution };
}

const EARTH_KM = 6371;
/** Great-circle distance in km. */
export function distanceKm(a: LatLon, b: LatLon): number {
  const rad = (d: number) => (d * Math.PI) / 180;
  const h =
    Math.sin(rad(b.lat - a.lat) / 2) ** 2 +
    Math.cos(rad(a.lat)) * Math.cos(rad(b.lat)) * Math.sin(rad(b.lon - a.lon) / 2) ** 2;
  return 2 * EARTH_KM * Math.asin(Math.min(1, Math.sqrt(h)));
}

const normalize = (text: string): string =>
  text
    .normalize('NFD')
    .replace(/\p{M}/gu, '')
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, ' ')
    .trim();

/** The same name within 150 m is one place listed twice (a node and a way of the same building). */
function dedupe(list: GeocodeCandidate[]): GeocodeCandidate[] {
  const out: GeocodeCandidate[] = [];
  for (const c of list) {
    const twin = out.some(
      (o) => normalize(o.name) === normalize(c.name) && distanceKm(o, c) < 0.15,
    );
    if (!twin) out.push(c);
  }
  return out;
}

/** The whole name of the candidate appears in what was asked (`Faro de Cabo Mayor, Santander`). */
function nameMatches(query: string, candidate: GeocodeCandidate): boolean {
  const q = ` ${normalize(query)} `;
  const n = normalize(candidate.name);
  return n.length >= MIN_QUERY && q.includes(` ${n} `);
}

/** A site of the project, as far as ranking needs it (coordinates may be missing). */
export interface SitePoint {
  id?: string;
  name: string;
  lat: number | null;
  lon: number | null;
}

/** The project's site closest to a point, with the distance; null when no site has coordinates. */
export function nearestSite(
  point: LatLon,
  sites: readonly SitePoint[],
): { name: string; km: number } | null {
  let best: { name: string; km: number } | null = null;
  for (const s of sites) {
    if (s.lat === null || s.lon === null || !inRange(s.lat, s.lon)) continue;
    const km = distanceKm(point, { lat: s.lat, lon: s.lon });
    if (best === null || km < best.km) best = { name: s.name, km };
  }
  return best;
}

/** Distance bands (km): the same walk, the same town, the same region, the same country. */
const PROXIMITY_BANDS_KM = [2, 15, 100, 600];
const bandOf = (km: number) => {
  const i = PROXIMITY_BANDS_KM.findIndex((limit) => km <= limit);
  return i === -1 ? PROXIMITY_BANDS_KM.length : i;
};

/**
 * Orders candidates so the building next to where the project already shoots comes first.
 * Distance is to the NEAREST site (a project can span cities, so the centroid would mislead).
 * Distance is bucketed into bands and the provider's order decides inside a band: 1.2 km against
 * 1.4 km is noise, and the provider's text relevance is the better signal there. The sort is
 * stable. Two safeguards keep a good textual hit from being buried: with no site that has
 * coordinates the provider's order is returned untouched, and when only the provider's first
 * candidate carries its whole name in the query (`Faro de Cabo Mayor, Santander`) it stays first
 * however far it is. Nothing is invented: only the order changes.
 */
export function rankByProximity(
  candidates: readonly GeocodeCandidate[],
  sites: readonly SitePoint[],
  query = '',
): GeocodeCandidate[] {
  const base = [...candidates];
  if (base.length < 2) return base;
  const bands = new Map<GeocodeCandidate, number>();
  for (const c of base) {
    const near = nearestSite(c, sites);
    if (near === null) return base; // no site to measure from
    bands.set(c, bandOf(near.km));
  }
  const [first, ...rest] = base;
  const pinned =
    first !== undefined &&
    query !== '' &&
    nameMatches(query, first) &&
    !rest.some((c) => nameMatches(query, c));
  const order = new Map(base.map((c, i) => [c, i]));
  const key = (c: GeocodeCandidate) => (pinned && c === first ? -1 : (bands.get(c) ?? 0));
  return base.sort((a, b) => key(a) - key(b) || (order.get(a) ?? 0) - (order.get(b) ?? 0));
}

export type GeocodeOutcome =
  | { kind: 'none' }
  /** One place to show on the map at once; `others` stay one tap away behind «No es este». */
  | { kind: 'one'; candidate: GeocodeCandidate; others: GeocodeCandidate[] }
  | { kind: 'many'; candidates: GeocodeCandidate[] };

/**
 * One clear hit: a single candidate, or a first one that is the only one whose name is in the
 * query (apart from copies a kilometre away or less). Otherwise the person picks.
 */
export function chooseOutcome(
  query: string,
  candidates: readonly GeocodeCandidate[],
): GeocodeOutcome {
  const [first, ...rest] = candidates;
  if (!first) return { kind: 'none' };
  if (rest.length === 0) return { kind: 'one', candidate: first, others: [] };
  if (nameMatches(query, first)) {
    const rivals = rest.filter((c) => nameMatches(query, c) && distanceKm(first, c) > 1);
    if (rivals.length === 0) return { kind: 'one', candidate: first, others: rest };
  }
  return { kind: 'many', candidates: [...candidates] };
}

/**
 * What to do with a search answer: rank by proximity first, then decide on the RANKED list, so
 * the auto-filled proposal, the «No es este» alternatives and the shown list all agree.
 */
export function outcomeForSites(
  query: string,
  candidates: readonly GeocodeCandidate[],
  sites: readonly SitePoint[],
): GeocodeOutcome {
  return chooseOutcome(query, rankByProximity(candidates, sites, query));
}

/**
 * The one automatic search: a NEW site, the name just left, no coordinates yet, and not tried
 * already in this dialog. Never per keystroke (the fallback service forbids autocomplete).
 */
export function shouldAutoSearch(input: {
  isNew: boolean;
  name: string;
  place: string;
  alreadyTried: boolean;
}): boolean {
  return (
    input.isNew &&
    !input.alreadyTried &&
    input.place.trim() === '' &&
    cleanQuery(input.name) !== null
  );
}

export type SearchStatus = 'ok' | 'unavailable';
export type SearchAnswer = { status: 'ok'; result: GeocodeResult } | { status: 'unavailable' };

/**
 * Asks Cloud. Any non-200, bad body or network error is `unavailable`; an abort (a newer search
 * took over) is re-thrown so the caller can ignore the stale answer.
 */
export async function searchPlaces(
  request: (path: string, signal: AbortSignal) => Promise<unknown>,
  query: string,
  near: LatLon | null,
  lang: string,
  signal: AbortSignal,
): Promise<SearchAnswer> {
  try {
    const json = await request(geocodePath(query, near, lang), signal);
    const result = parseGeocodeResponse(json);
    return result ? { status: 'ok', result } : { status: 'unavailable' };
  } catch (error) {
    if (signal.aborted || (error instanceof DOMException && error.name === 'AbortError'))
      throw error;
    return { status: 'unavailable' };
  }
}

/** What a host passes the site form: the workspace to ask on behalf of, only in the Cloud edition. */
export function cloudGeocode(
  me: { edition?: string | null; workspace?: { id: string } | null } | null | undefined,
): { workspaceId: string } | null {
  return me?.edition === 'cloud' && me.workspace?.id ? { workspaceId: me.workspace.id } : null;
}
