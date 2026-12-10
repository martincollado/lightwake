// SPDX-License-Identifier: AGPL-3.0-or-later
// Navigation of the two settings areas (E90): Ajustes (the workspace: Rodaje · IA y colaboradores) and
// Cuenta (what belongs to the person: profile, preferences, notifications, MCP connections, what they
// wrote to support, and on Cloud the owner's plan and billing). Both are
// rendered by the same shell and phone index; this file only says which entries exist, how they
// group and where they live. One section per URL, so links, reloads and the back button work
// without scripts. Pure, so the grouping and the lookups are tested on their own.

export type WorkspaceEntry =
  | 'checklists'
  | 'sun'
  | 'tides'
  | 'narrators'
  | 'assistant'
  | 'keys'
  | 'spend'
  | 'team';
export type AccountEntry = 'profile' | 'preferences' | 'notifications' | 'mcp' | 'support' | 'plan';
export type SettingsEntry = WorkspaceEntry | AccountEntry;

export type SettingsAreaId = 'workspace' | 'account';
export type SettingsGroupId = 'shoot' | 'ai' | 'you';

export interface SettingsGroup {
  id: SettingsGroupId;
  entries: SettingsEntry[];
}

export interface SettingsAreaDef {
  id: SettingsAreaId;
  /** Bare URL of the area: the phone index, and the first section on a wide container. */
  home: string;
  groups: SettingsGroup[];
}

export const SETTINGS_AREAS: Record<SettingsAreaId, SettingsAreaDef> = {
  workspace: {
    id: 'workspace',
    home: '/ajustes',
    groups: [
      { id: 'shoot', entries: ['checklists', 'sun', 'tides', 'narrators'] },
      { id: 'ai', entries: ['assistant', 'keys', 'spend', 'team'] },
    ],
  },
  account: {
    id: 'account',
    home: '/cuenta',
    groups: [
      { id: 'you', entries: ['profile', 'preferences', 'notifications', 'mcp', 'support', 'plan'] },
    ],
  },
};

/** Entries that live in `/ajustes?s=` (the rest have their own page). */
export const SECTION_ENTRIES = [
  'checklists',
  'sun',
  'tides',
  'assistant',
  'keys',
  'spend',
] as const;
export type Section = (typeof SECTION_ENTRIES)[number];

export const DEFAULT_SECTION: Section = 'checklists';

export function sectionFrom(value: string | null | undefined): Section {
  return SECTION_ENTRIES.find((id) => id === value) ?? DEFAULT_SECTION;
}

/** `?s=` value of the profile, so that bare `/cuenta` can be the phone index (see Ajustes). */
export const PROFILE_SECTION = 'perfil';

/**
 * Where a section that used to live in Ajustes lives now, or null when it did not move. Checked
 * BEFORE `sectionFrom`, which would silently show the first section for an unknown one.
 */
export function movedSection(value: string | null | undefined): string | null {
  return value === 'tokens' ? entryHref('mcp') : null;
}

/**
 * Where Stripe sends people back to (`/ajustes?checkout=success|cancelled`, set in the Cloud
 * configuration) lands on the plan page, which shows the result. Checked before `sectionFrom`.
 */
export function checkoutRedirect(value: string | null | undefined): string | null {
  return value === 'success' || value === 'cancelled'
    ? `${entryHref('plan')}?checkout=${value}`
    : null;
}

export function entryHref(entry: SettingsEntry): string {
  switch (entry) {
    case 'team':
      return '/ajustes/equipo';
    case 'narrators':
      return '/ajustes/narradores';
    case 'profile':
      return `/cuenta?s=${PROFILE_SECTION}`;
    case 'preferences':
      return '/cuenta/preferencias';
    case 'notifications':
      return '/cuenta/notificaciones';
    case 'mcp':
      return '/cuenta/mcp';
    case 'support':
      return '/cuenta/soporte';
    case 'plan':
      return '/cuenta/plan';
    default:
      return `/ajustes?s=${entry}`;
  }
}

export function areaOf(entry: SettingsEntry): SettingsAreaId {
  return (Object.values(SETTINGS_AREAS).find((area) =>
    area.groups.some((g) => g.entries.includes(entry)),
  )?.id ?? 'workspace') as SettingsAreaId;
}

export function groupOf(entry: SettingsEntry): SettingsGroupId {
  for (const area of Object.values(SETTINGS_AREAS)) {
    const group = area.groups.find((g) => g.entries.includes(entry));
    if (group) return group.id;
  }
  return 'shoot';
}
