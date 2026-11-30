// SPDX-License-Identifier: AGPL-3.0-or-later
// M5 · The site picker of the shot sheet without the screen: where a shot is now (primary and plan
// B, read from the project's sites), which API calls a choice means, and the reality body with its
// check date. Pure, so `node --test` covers it.
import type { RealityStatus, SiteLocation } from './types.ts';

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

/** One call of the link API: `PUT` makes (or moves) the link, `DELETE` takes it off. */
export type LinkOp =
  | { op: 'link'; siteId: string; role: 'primary' | 'alternative' }
  | { op: 'unlink'; siteId: string };

/**
 * The calls that make `nextId` the shot's primary site (empty = no site). The server's rule is
 * that linking a primary pushes the old one to plan B; the picker means «change the site», so the
 * old primary is taken off afterwards, and a plan B list only changes when the user changes it.
 */
export function setPrimaryOps(current: ShotSites, nextId: string): LinkOp[] {
  const old = current.primary;
  if (!nextId) return old ? [{ op: 'unlink', siteId: old.id }] : [];
  if (old?.id === nextId) return [];
  const ops: LinkOp[] = [{ op: 'link', siteId: nextId, role: 'primary' }];
  if (old) ops.push({ op: 'unlink', siteId: old.id });
  return ops;
}

/** Adding a plan B is one link; the primary and the places already linked are not offered. */
export function addAlternativeOps(current: ShotSites, siteId: string): LinkOp[] {
  if (!siteId || current.primary?.id === siteId) return [];
  if (current.alternatives.some((site) => site.id === siteId)) return [];
  return [{ op: 'link', siteId, role: 'alternative' }];
}

export const removeOps = (siteId: string): LinkOp[] => [{ op: 'unlink', siteId }];

/** Sites that can still be added as plan B: not the primary and not already a plan B. */
export function alternativeChoices(locations: SiteLocation[], current: ShotSites): SiteLocation[] {
  const taken = new Set([current.primary?.id, ...current.alternatives.map((s) => s.id)]);
  return locations.filter((site) => !taken.has(site.id));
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
