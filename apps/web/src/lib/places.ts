// SPDX-License-Identifier: AGPL-3.0-or-later
// «My sites» without the screen: the person's own places, how the quick picker of the shot sheet
// groups and filters them next to the project's sites, which call a choice means, and the body of
// the add/edit form. Pure, so the unit tests cover it.
import { ApiError } from './api.ts';
import { fmt, type Locale, type Messages, plural } from './i18n/index.ts';
import type { ShotSites } from './shotSites.ts';
import { DEFAULT_TIMEZONE, isKnownTimezone, parsePlace } from './siteForm.ts';
import type {
  DroppedSite,
  Place,
  PlaceWrite,
  ShotPlaceBody,
  SiteLocation,
  SiteSetting,
} from './types.ts';

/** Lower case, no accents, single spaces: how names are compared while typing. */
export const foldName = (text: string): string =>
  text.normalize('NFD').replace(/\p{M}/gu, '').toLowerCase().replace(/\s+/g, ' ').trim();

export const matchesName = (name: string, query: string): boolean =>
  foldName(name).includes(foldName(query));

export type Role = 'primary' | 'alternative';

/** One row of the picker: a place of «My sites» or a site already in the project. */
export interface PlaceOption {
  group: 'mine' | 'project';
  id: string;
  name: string;
  setting: SiteSetting | null;
  /** A place of mine with notes or access: using it shows them to the project. */
  details?: boolean;
}

export interface PickerList {
  /** «My sites» first, then «In this project»: the order the keyboard walks. */
  options: PlaceOption[];
  /** The option whose name is what was typed, or -1. */
  exact: number;
  /** The typed name is a place this shot already has: nothing to pick, nothing to add. */
  taken: boolean;
  /** «Add «X»» is offered: something was typed and no place has that name. */
  canAdd: boolean;
}

/**
 * What the picker lists for `query`. A place that is already in the project (a linked site with its
 * name) shows only under «In this project», and what the shot already has in that role is left out.
 */
export function pickerList(
  places: readonly Place[],
  locations: readonly SiteLocation[],
  current: ShotSites,
  role: Role,
  query: string,
): PickerList {
  const usedIds = new Set(
    (role === 'primary' ? [current.primary] : [current.primary, ...current.alternatives]).flatMap(
      (site) => (site ? [site.id] : []),
    ),
  );
  const linkedNames = new Set(locations.filter((l) => l.place_linked).map((l) => foldName(l.name)));
  const all: PlaceOption[] = [
    ...places
      .filter((p) => !linkedNames.has(foldName(p.name)))
      .map((p) => ({
        group: 'mine' as const,
        id: p.id,
        name: p.name,
        setting: p.setting,
        details: Boolean(p.notes?.trim() || p.access?.trim()),
      })),
    ...locations
      .filter((l) => !usedIds.has(l.id))
      .map((l) => ({
        group: 'project' as const,
        id: l.id,
        name: l.name,
        setting: l.setting ?? null,
      })),
  ];
  const typed = foldName(query);
  const options = typed ? all.filter((o) => foldName(o.name).includes(typed)) : all;
  const exact = typed ? options.findIndex((o) => foldName(o.name) === typed) : -1;
  const taken =
    typed !== '' &&
    exact < 0 &&
    locations.some((l) => usedIds.has(l.id) && foldName(l.name) === typed);
  return { options, exact, taken, canAdd: typed !== '' && exact < 0 && !taken };
}

export type PickerKey = 'ArrowDown' | 'ArrowUp' | 'Enter';

export type PickerStep =
  | { do: 'highlight'; active: number }
  | { do: 'pick'; index: number }
  | { do: 'add' }
  | { do: 'nothing' };

/**
 * The keys of the combobox. Enter picks the highlighted row; with none, it adds a name that matches
 * nothing. A half-typed name of an existing place is never added by Enter: it highlights it.
 */
export function pickerKey(key: PickerKey, active: number, list: PickerList): PickerStep {
  const n = list.options.length;
  if (key === 'Enter') {
    if (active >= 0 && active < n) return { do: 'pick', index: active };
    if (list.canAdd) return n === 0 ? { do: 'add' } : { do: 'highlight', active: 0 };
    return { do: 'nothing' };
  }
  if (n === 0) return { do: 'highlight', active: -1 };
  if (key === 'ArrowDown') return { do: 'highlight', active: active + 1 >= n ? 0 : active + 1 };
  return { do: 'highlight', active: active <= 0 ? n - 1 : active - 1 };
}

/** What puts a chosen row on the shot. A primary replaces the old one (no plan B). */
export function pickBody(role: Role, option: PlaceOption): ShotPlaceBody {
  const site = option.group === 'mine' ? { place_id: option.id } : { location_id: option.id };
  return { role, ...replacing(role), ...site };
}

export const newPlaceBody = (role: Role, name: string, setting: SiteSetting): ShotPlaceBody => ({
  role,
  ...replacing(role),
  new: { name: name.trim(), setting },
});

const replacing = (role: Role) => (role === 'primary' ? { replace: true } : {});

/** «Add address» is offered while the site says nothing about where it is. */
export const lacksAddress = (site: Pick<SiteLocation, 'lat' | 'lon' | 'map_query'>): boolean =>
  (site.lat == null || site.lon == null) && !site.map_query?.trim();

/** Says that sites left the project too; null when none did. */
export function leftProjectText(
  locale: Locale,
  copy: Messages['places'],
  dropped: readonly DroppedSite[] | undefined,
): string | null {
  const [first] = dropped ?? [];
  if (!first) return null;
  return dropped?.length === 1
    ? fmt(copy.leftProject.one, { name: first.name })
    : plural(locale, copy.leftProject, dropped?.length ?? 0);
}

/** Why an undo that brings a site back was refused, or null when the error is something else: the
 * server answers «not found» when the site was edited or deleted since. */
export function undoRefusedText(copy: Messages['places'], error: unknown): string | null {
  return error instanceof ApiError && error.kind === 'not_found' ? copy.undoGone : null;
}

/** The button that adds the typed name: `shots` is how many a bulk choice reaches. */
export function addLabel(
  locale: Locale,
  copy: Messages['shotSites'],
  role: Role,
  shots = 1,
): string {
  if (role !== 'primary') return copy.addAsPlanB;
  return shots > 1 ? plural(locale, copy.addToShots, shots) : copy.addToShot;
}

// «My sites», the page.

export type SettingFilter = 'all' | SiteSetting;

export function filterPlaces(
  places: readonly Place[],
  filter: SettingFilter,
  query: string,
): Place[] {
  return places.filter(
    (p) => (filter === 'all' || p.setting === filter) && matchesName(p.name, query),
  );
}

export function placeStatus(place: Place): 'onMap' | 'addressSet' | 'noAddress' {
  if (place.lat != null && place.lon != null) return 'onMap';
  return place.map_query?.trim() ? 'addressSet' : 'noAddress';
}

export interface PlaceDraft {
  name: string;
  setting: SiteSetting;
  mapQuery: string;
  /** «lat, lon» or a map link; empty means no point. */
  place: string;
  timezone: string;
  access: string;
  notes: string;
}

export const emptyPlaceDraft = (): PlaceDraft => ({
  name: '',
  setting: 'interior',
  mapQuery: '',
  place: '',
  timezone: DEFAULT_TIMEZONE,
  access: '',
  notes: '',
});

export const draftFromPlace = (place: Place): PlaceDraft => ({
  name: place.name,
  setting: place.setting,
  mapQuery: place.map_query ?? '',
  place: place.lat != null && place.lon != null ? `${place.lat}, ${place.lon}` : '',
  timezone: place.timezone ?? '',
  access: place.access ?? '',
  notes: place.notes ?? '',
});

const orNull = (text: string): string | null => (text.trim() === '' ? null : text.trim());

/**
 * The body of the form. Creating sends only what was filled in; editing (`before`) sends only what
 * changed, and null clears.
 */
export function placeBody(
  draft: PlaceDraft,
  before: Place | null,
): { ok: true; body: Partial<PlaceWrite> } | { ok: false; error: 'name' | 'place' | 'timezone' } {
  if (!draft.name.trim()) return { ok: false, error: 'name' };
  const point = draft.place.trim() ? parsePlace(draft.place) : null;
  if (draft.place.trim() && !point) return { ok: false, error: 'place' };
  if (draft.timezone.trim() && !isKnownTimezone(draft.timezone.trim())) {
    return { ok: false, error: 'timezone' };
  }
  const next: PlaceWrite = {
    name: draft.name.trim(),
    setting: draft.setting,
    map_query: orNull(draft.mapQuery),
    lat: point?.lat ?? null,
    lon: point?.lon ?? null,
    timezone: orNull(draft.timezone),
    access: orNull(draft.access),
    notes: orNull(draft.notes),
  };
  const out: Partial<Record<keyof PlaceWrite, unknown>> = {};
  for (const key of Object.keys(next) as (keyof PlaceWrite)[]) {
    // A place always has a time zone (it cannot be cleared): left blank, it stays as it is.
    if (key === 'timezone' && next.timezone === null) continue;
    if (before ? next[key] !== (before[key] ?? null) : next[key] !== null) out[key] = next[key];
  }
  // Latitude and longitude travel together (the API refuses half a pair).
  if ('lat' in out || 'lon' in out) {
    out.lat = next.lat;
    out.lon = next.lon;
  }
  return { ok: true, body: out as Partial<PlaceWrite> };
}

/**
 * The places of a shot where sun, tides, weather and drones mean something: all but those said to
 * be indoors. Unknown counts as outdoors, as it always did. The project document names its
 * places, so the sites are matched by name.
 */
export function outdoorOf<T extends { name: string }>(
  locations: readonly T[],
  sites: readonly Pick<SiteLocation, 'name' | 'setting'>[],
): T[] {
  const indoor = new Set(sites.filter((s) => s.setting === 'interior').map((s) => s.name));
  return locations.filter((l) => !indoor.has(l.name));
}
