// SPDX-License-Identifier: AGPL-3.0-or-later
// Navigation of Ajustes (E90): top tabs in three groups (Rodaje · Asistente e IA · Acceso). On a
// phone the same entries are the index list. One section per URL, so links, reloads and the back
// button work without scripts. Pure, so the grouping and the lookups are tested on their own.

export type SettingsEntry =
  | 'checklists'
  | 'sun'
  | 'tides'
  | 'assistant'
  | 'keys'
  | 'spend'
  | 'tokens'
  | 'notifications'
  | 'team';

export type SettingsGroupId = 'shoot' | 'ai' | 'access';

export interface SettingsGroup {
  id: SettingsGroupId;
  entries: SettingsEntry[];
}

export const SETTINGS_GROUPS: SettingsGroup[] = [
  { id: 'shoot', entries: ['checklists', 'sun', 'tides'] },
  { id: 'ai', entries: ['assistant', 'keys', 'spend'] },
  { id: 'access', entries: ['tokens', 'notifications', 'team'] },
];

/** Entries that live in `/ajustes?s=` (the rest have their own page). */
export const SECTION_ENTRIES = [
  'checklists',
  'sun',
  'tides',
  'assistant',
  'keys',
  'spend',
  'tokens',
] as const;
export type Section = (typeof SECTION_ENTRIES)[number];

export const DEFAULT_SECTION: Section = 'checklists';

export function sectionFrom(value: string | null | undefined): Section {
  return SECTION_ENTRIES.find((id) => id === value) ?? DEFAULT_SECTION;
}

export function entryHref(entry: SettingsEntry): string {
  if (entry === 'notifications') return '/ajustes/notificaciones';
  if (entry === 'team') return '/ajustes/equipo';
  return `/ajustes?s=${entry}`;
}

export function groupOf(entry: SettingsEntry): SettingsGroupId {
  const group = SETTINGS_GROUPS.find((g) => g.entries.includes(entry));
  return group ? group.id : 'shoot';
}
