// SPDX-License-Identifier: AGPL-3.0-or-later
// What the settings shell and the phone index draw for an area: its titles, its groups and, per
// entry, label and href. The two areas (Ajustes, Cuenta) differ only in this data, so one shell and
// one index serve both. Icons stay in the Astro component (no lucide in lib/, which node tests load).
import type { Messages } from './i18n/index.ts';
import {
  entryHref,
  groupOf,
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
  /** Where the group's tab goes: its first entry this person can see. */
  href: string;
  entries: AreaEntryView[];
}
export interface AreaView {
  id: SettingsAreaId;
  home: string;
  title: string;
  intro: string;
  /** Accessible name of the tab bar. */
  sections: string;
  /** Accessible name of the row of groups, above the tabs (only drawn with more than one group). */
  groupsLabel: string;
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
    groupsLabel: copy.groupsLabel,
    back: copy.back,
    groups: def.groups
      .map((group) => {
        const entries = group.entries
          .filter((entry) => entry !== 'plan' || options.plan)
          .filter((entry) => entry !== 'support' || options.support !== false)
          .filter((entry) => !OWNER_ONLY.includes(entry) || options.owner)
          .map((entry) => ({
            id: entry,
            label: labels[entry],
            href: entryHref(entry),
          }));
        return {
          id: group.id,
          label: copy.groups[group.id] ?? group.id,
          href: entries[0]?.href ?? def.home,
          entries,
        };
      })
      .filter((group) => group.entries.length > 0),
  };
}

/**
 * The group the current entry belongs to. An entry this person does not see (a member who opens the
 * owner's teams tab and finds the «only the owner» notice) still lights its own group; only a group
 * with nothing visible falls back to the first one.
 */
export function activeGroup(area: AreaView, current: SettingsEntry): AreaGroupView | undefined {
  const own = groupOf(current);
  return area.groups.find((group) => group.id === own) ?? area.groups[0];
}
