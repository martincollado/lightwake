// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * Pure helpers behind the sidebar. One model feeds the docked sidebar, the board sidebar and the
 * project switcher: the nav groups with their links, the remembered project (cookie) and where a
 * project switch lands. Nothing here touches Astro or the DOM.
 */
import { type NavGroup, type NavItem, type NavKey, navHref, projectEntryHref } from './nav.ts';
import type { ProjectSummary } from './types.ts';

/** The last project the person opened, so workspace pages keep the project navigation. */
export const LAST_PROJECT_COOKIE = 'lw_last_project';
export const LAST_PROJECT_MAX_AGE = 60 * 60 * 24 * 180;

const SLUG = /^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$/;

/** The slug in `/p/<slug>/...`, or null for any other path. */
export function slugFromPath(pathname: string): string | null {
  const match = /^\/p\/([^/]+)(?:\/|$)/.exec(pathname);
  if (!match?.[1]) return null;
  let slug: string;
  try {
    slug = decodeURIComponent(match[1]);
  } catch {
    return null;
  }
  return SLUG.test(slug) ? slug : null;
}

/** Whether a cookie value may be trusted as a slug at all. */
export const isSlug = (value: string | undefined | null): value is string =>
  typeof value === 'string' && SLUG.test(value);

/** Projects that can be switched to: archived ones are out. */
export const visibleProjects = (projects: readonly ProjectSummary[]): ProjectSummary[] =>
  projects.filter((p) => p.status !== 'archived');

/** Whether the project is one the API lists for this person (ADR-038: only the ones they are on). */
export const isListed = (slug: string, projects: readonly ProjectSummary[]): boolean =>
  projects.some((p) => p.slug === slug);

/** The remembered project if the person can still see it (listed and not archived). */
export function resolveRemembered(
  cookie: string | undefined | null,
  projects: readonly ProjectSummary[],
): ProjectSummary | null {
  if (!isSlug(cookie)) return null;
  return visibleProjects(projects).find((p) => p.slug === cookie) ?? null;
}

/** The section of the current page as a project item, longest path first (`/exportar/cliente`). */
export function sectionOf(pathname: string, groups: readonly NavGroup[]): NavItem | null {
  const slug = slugFromPath(pathname);
  if (!slug) return null;
  const rest = pathname.slice(`/p/${pathname.split('/')[2]}`.length).replace(/\/+$/, '');
  if (rest === '') return null;
  const candidates = groups
    .flatMap((g) => g.items)
    .filter((i) => i.scope === 'project' && i.path !== '')
    .sort((a, b) => b.path.length - a.path.length);
  return candidates.find((i) => rest === i.path || rest.startsWith(`${i.path}/`)) ?? null;
}

/**
 * Where switching to `toSlug` lands: the same section when the current page is one, otherwise the
 * canvas (workspace pages, the project index and unknown sub-pages).
 */
export function switchHref(pathname: string, toSlug: string, groups: readonly NavGroup[]): string {
  const section = sectionOf(pathname, groups);
  return section ? navHref(section, toSlug) : projectEntryHref(toSlug);
}

export interface NavLink {
  key: NavKey;
  label: string;
  href: string;
  newTab?: true;
}
export interface NavSection {
  key: string;
  label: string;
  labelled: boolean;
  items: NavLink[];
}

/**
 * The groups with labels and links. With a project every item shows; without one only the global
 * (workspace) items do. `groups` is NAV_GROUPS, or the board's order.
 */
export function buildNavSections(
  groups: readonly NavGroup[],
  slug: string | null,
  label: (key: NavKey) => string,
  groupLabel: (key: NavGroup['key']) => string,
): NavSection[] {
  return groups
    .map((group) => ({
      key: group.key,
      label: groupLabel(group.key),
      labelled: group.labelled,
      items: group.items
        .filter((item) => slug !== null || item.scope === 'global')
        .map((item) => ({
          key: item.key,
          label: label(item.key),
          href: navHref(item, slug),
          ...(item.newTab ? { newTab: item.newTab } : {}),
        })),
    }))
    .filter((group) => group.items.length > 0);
}
