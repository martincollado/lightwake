// SPDX-License-Identifier: AGPL-3.0-or-later
/**
 * The one navigation config. The docked sidebar (every normal page) and the floating board
 * sidebar (canvas-first shell) both render NAV_GROUPS, so they cannot drift.
 */
export type NavKey =
  | 'summary'
  | 'activity'
  | 'chain'
  | 'canvas'
  | 'montage'
  | 'brief'
  | 'shots'
  | 'sites'
  | 'day'
  | 'sound'
  | 'texts'
  | 'permits'
  | 'projectSettings'
  | 'export'
  | 'delivery'
  | 'spend'
  | 'settings'
  | 'references'
  | 'craft'
  | 'gear';

export interface NavItem {
  key: NavKey;
  /** Path under `/p/<slug>` ('' is the project index), or an app-level path when `scope` is global. */
  path: string;
  /** Icon name, resolved to a lucide component by the renderer (see NavIcon.astro). */
  icon: NavKey;
  /** Project items live under `/p/<slug>`; global items (references, settings) do not. */
  scope: 'project' | 'global';
}

export type NavGroupKey = 'board' | 'project' | 'after' | 'bottom';

export interface NavGroup {
  key: NavGroupKey;
  /** Whether the group shows a small mono label. The bottom group is unlabelled and pushed down. */
  labelled: boolean;
  items: NavItem[];
}

const project = (key: NavKey, path: string): NavItem => ({
  key,
  path,
  icon: key,
  scope: 'project',
});

export const NAV_GROUPS: readonly NavGroup[] = [
  {
    key: 'board',
    labelled: true,
    items: [
      project('canvas', '/lienzo'),
      project('chain', '/cadena'),
      project('summary', ''),
      project('activity', '/actividad'),
    ],
  },
  {
    key: 'project',
    labelled: true,
    items: [
      project('brief', '/brief'),
      project('shots', '/planos'),
      project('sites', '/sitios'),
      project('day', '/dia'),
      project('sound', '/sonido'),
      project('texts', '/textos'),
      project('permits', '/permisos'),
      project('projectSettings', '/ajustes'),
    ],
  },
  {
    key: 'after',
    labelled: true,
    items: [
      project('montage', '/montaje'),
      project('delivery', '/exportar/cliente'),
      project('export', '/exportar'),
    ],
  },
  {
    key: 'bottom',
    labelled: false,
    items: [
      project('spend', '/gasto'),
      { key: 'references', path: '/referencias', icon: 'references', scope: 'global' },
      { key: 'craft', path: '/saber-de-cine', icon: 'craft', scope: 'global' },
      { key: 'gear', path: '/material', icon: 'gear', scope: 'global' },
      { key: 'settings', path: '/ajustes', icon: 'settings', scope: 'global' },
    ],
  },
];

export function navHref(item: NavItem, slug: string | null): string {
  if (item.scope === 'global') return item.path;
  return `/p/${encodeURIComponent(slug ?? '')}${item.path}`;
}

/** Where opening a project goes: the canvas. */
export const projectEntryHref = (slug: string): string => `/p/${encodeURIComponent(slug)}/lienzo`;

/**
 * The canvas board's order: «Referencias» opens a panel over the canvas like «Sitios», so on the
 * board it sits right after it instead of down with the global pages. Everywhere else NAV_GROUPS
 * keeps it at the bottom.
 */
export function boardNavGroups(groups: readonly NavGroup[] = NAV_GROUPS): NavGroup[] {
  const references = groups.flatMap((g) => g.items).find((i) => i.key === 'references');
  if (!references) return [...groups];
  return groups.map((g) => {
    const items = g.items.filter((i) => i.key !== 'references');
    const at = items.findIndex((i) => i.key === 'sites');
    if (at >= 0) items.splice(at + 1, 0, references);
    return { ...g, items };
  });
}
