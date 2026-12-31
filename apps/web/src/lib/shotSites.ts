// SPDX-License-Identifier: AGPL-3.0-or-later
// M5 · The site picker of the shot sheet without the screen: where a shot is now (primary and plan
// B, read from the project's sites), which API calls a choice means, and the reality body with its
// check date. Pure, so `node --test` covers it.
import type { RealityStatus, ShotLinks, ShotsPlaced, ShotsUndo, SiteLocation } from './types.ts';

export interface ShotSites {
  primary: SiteLocation | null;
  /** Plan B places, by name (the list does not carry their order). */
  alternatives: SiteLocation[];
}

/** Where the shot `code` is, from the project's sites (each one lists the shots that use it). */
export function sitesOfShot(locations: SiteLocation[], code: string): ShotSites {
  let primary: SiteLocation | null = null;
  const alternatives: SiteLocation[] = [];
  for (const location of locations) {
    const link = location.shots.find((shot) => shot.code === code);
    if (!link) continue;
    if (link.role === 'primary') primary = location;
    else alternatives.push(location);
  }
  alternatives.sort((a, b) => a.name.localeCompare(b.name));
  return { primary, alternatives };
}

/** A shot's sites as the API names them, from the ordered names the project document carries. */
export function orderedLinks(
  code: string,
  names: readonly string[],
  locations: readonly Pick<SiteLocation, 'id' | 'name'>[],
): ShotLinks {
  const ids = new Map(locations.map((l) => [l.name, l.id]));
  return {
    code,
    links: names.flatMap((name, i) => {
      const id = ids.get(name);
      return id ? [{ location_id: id, role: i === 0 ? 'primary' : 'alternative' }] : [];
    }),
  };
}

/**
 * What goes to `PUT …/reality` from the shot sheet. A checked state carries the day it was
 * checked: today when the state is new to the shot (or it never had a date), and the date it
 * already had when only the note changes, so fixing a typo does not restamp an old check.
 * «Por comprobar» claims nothing, so it carries no date and any older one is cleared.
 */
export function realityPayload(
  status: RealityStatus,
  note: string,
  today: string,
  saved: { status: string; checked_on: string | null } | null = null,
): { status: RealityStatus; note: string | null; checked_on: string | null } {
  const keep = saved && saved.status === status ? saved.checked_on : null;
  return {
    status,
    note: note.trim() === '' ? null : note.trim(),
    checked_on: status === 'to_check' ? null : (keep ?? today),
  };
}

/** How a use of a site is undone; null when it changed nothing. A copy made by that very call
 * goes back out of the project, where the rest of the team would otherwise keep reading it. */
export function undoOf(out: ShotsPlaced): ShotsUndo | null {
  if (out.previous.length === 0) return null;
  return {
    items: out.previous,
    expected: out.current,
    ...(out.created ? { drop: [out.id] } : {}),
  };
}
