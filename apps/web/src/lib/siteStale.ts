// SPDX-License-Identifier: AGPL-3.0-or-later
// The site sheet's side of a lost race (DESIGN.md §6f · E71): the three-way picture of the FORM
// fields (not of the API row, where the point is two columns and the form has one «place»), and
// the draft to save once the person has chosen field by field.
import { draftFromLocation, parsePlace, type SiteDraft } from './siteForm.ts';
import { type DiffRow, keepMine, threeWayDiff } from './stale.ts';
import type { SiteLocation } from './types.ts';

/** The fields of the form that are compared (the tide station is not stored with the site). */
export const SITE_FIELDS = [
  'name',
  'place',
  'timezone',
  'public',
  'setting',
  'access',
  'notes',
  'mapQuery',
] as const satisfies readonly (keyof SiteDraft)[];

/**
 * A place typed as a map link and the same point as «lat, lon» are the same value, and every point
 * is rounded the same way (6 decimals), whoever's it is.
 */
function canonical(draft: SiteDraft): SiteDraft {
  const point = draft.place.trim() ? parsePlace(draft.place) : null;
  return point ? { ...draft, place: `${point.lat}, ${point.lon}` } : draft;
}

/** The form's view of a stored site. */
const draftOf = (location: SiteLocation): SiteDraft => canonical(draftFromLocation(location));

/** The fields you changed in the form since you read the site, with the values you typed. */
export function mineChanges(base: SiteLocation, draft: SiteDraft): Partial<SiteDraft> {
  const before = draftOf(base);
  const now = canonical(draft);
  const out: Partial<Record<keyof SiteDraft, unknown>> = {};
  for (const key of SITE_FIELDS) if (now[key] !== before[key]) out[key] = now[key];
  return out as Partial<SiteDraft>;
}

/** The table of «Ver cambios»: your changes against theirs, by form field (labels name the fields). */
export function siteRows(
  base: SiteLocation,
  draft: SiteDraft,
  current: SiteLocation,
  labels: Record<string, string>,
): DiffRow[] {
  return threeWayDiff(
    draftOf(base) as unknown as Record<string, unknown>,
    mineChanges(base, draft) as Record<string, unknown>,
    draftOf(current) as unknown as Record<string, unknown>,
    Object.fromEntries(SITE_FIELDS.map((k) => [k, labels[k] ?? k])),
  );
}

/** What «Aplicar y guardar» saves: their site as it is now, plus your side where you chose it. */
export function applyDraft(
  base: SiteLocation,
  draft: SiteDraft,
  current: SiteLocation,
  choices: Record<string, 'mine' | 'theirs'>,
): SiteDraft {
  return keepMine(draftOf(current), mineChanges(base, draft), choices, draftOf(base));
}
