// SPDX-License-Identifier: AGPL-3.0-or-later
// What the settings shell and the phone index draw for an area: its titles, its groups and, per
// entry, label and href. The two areas (Ajustes, Cuenta) differ only in this data, so one shell and
// one index serve both. Icons stay in the Astro component (no lucide in lib/, which node tests load).
import type { Messages } from './i18n/index.ts';
import {
  entryHref,
  SETTINGS_AREAS,
  type SettingsAreaId,
  type SettingsEntry,
  type SettingsGroupId,
} from './settingsNav.ts';

export interface AreaEntryView {
  id: SettingsEntry;
  label: string;
  href: string;
}
export interface AreaGroupView {
  id: SettingsGroupId;
  label: string;
  entries: AreaEntryView[];
}
export interface AreaView {
  id: SettingsAreaId;
  home: string;
  title: string;
  intro: string;
  /** Accessible name of the tab bar. */
  sections: string;
  /** Accessible name of the phone "back" link. */
  back: string;
  groups: AreaGroupView[];
}

export function entryLabels(t: Messages): Record<SettingsEntry, string> {
  return {
    checklists: t.settings.nav.checklists,
    sun: t.settings.nav.sun,
    tides: t.settings.nav.tides,
    narrators: t.settings.nav.narrators,
    assistant: t.settings.nav.assistant,
    keys: t.settings.nav.keys,
    spend: t.settings.nav.spend,
    members: t.access.teams.tabPeople,
    teams: t.access.teams.tabTeams,
    invitations: t.access.teams.tabInvitations,
    access: t.access.teams.tabAccess,
    profile: t.account.nav.profile,
    preferences: t.account.nav.preferences,
    notifications: t.collab.settings.title,
    mcp: t.settings.nav.tokens,
    support: t.account.nav.support,
    plan: t.account.nav.plan,
  };
}

export interface AreaOptions {
  /** Show the plan and billing entry (Cloud edition, workspace owner: `canSeePlan`). */
  plan?: boolean;
  /** Show «Soporte»: every role that can write to support (not a client, who has no bell). */
  support?: boolean;
  /** The workspace owner: the only one who manages teams and invitations, so only they see those tabs. */
  owner?: boolean;
}

/** Tabs only the workspace owner works in; anyone else would find a «only the owner» notice. */
const OWNER_ONLY: readonly SettingsEntry[] = ['teams', 'invitations'];

export function settingsArea(id: SettingsAreaId, t: Messages, options: AreaOptions = {}): AreaView {
  const def = SETTINGS_AREAS[id];
  const labels = entryLabels(t);
  const copy =
    id === 'account'
      ? { ...t.account, groups: t.account.groups as Record<string, string> }
      : { ...t.settings, groups: t.settings.groups as Record<string, string> };
  return {
    id,
    home: def.home,
    title: copy.title,
    intro: copy.intro,
    sections: copy.sections,
    back: copy.back,
    groups: def.groups.map((group) => ({
      id: group.id,
      label: copy.groups[group.id] ?? group.id,
      entries: group.entries
        .filter((entry) => entry !== 'plan' || options.plan)
        .filter((entry) => entry !== 'support' || options.support !== false)
        .filter((entry) => !OWNER_ONLY.includes(entry) || options.owner)
        .map((entry) => ({
          id: entry,
          label: labels[entry],
          href: entryHref(entry),
        })),
    })),
  };
}
