// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  areaOf,
  checkoutRedirect,
  DEFAULT_SECTION,
  entryHref,
  groupOf,
  movedSection,
  SECTION_ENTRIES,
  SETTINGS_AREAS,
  sectionFrom,
  teamTabFrom,
} from './settingsNav.ts';

test('Ajustes has three groups, Rodaje, IA y gasto and Equipo y plan, in the design order', () => {
  const { groups } = SETTINGS_AREAS.workspace;
  assert.deepEqual(
    groups.map((g) => g.id),
    ['shoot', 'ai', 'people'],
  );
  assert.deepEqual(groups[0]?.entries, ['checklists', 'sun', 'tides', 'narrators']);
  assert.deepEqual(groups[1]?.entries, ['assistant', 'keys', 'spend']);
  assert.deepEqual(groups[2]?.entries, ['members', 'teams', 'invitations', 'access', 'plan']);
});

test('teamTabFrom reads the team page tab, people by default', () => {
  assert.equal(teamTabFrom('invitations'), 'invitations');
  assert.equal(teamTabFrom('access'), 'access');
  assert.equal(teamTabFrom('language'), 'members');
  assert.equal(teamTabFrom(null), 'members');
});

test('Cuenta holds what is personal, and no entry belongs to both areas', () => {
  const account = SETTINGS_AREAS.account.groups.flatMap((g) => g.entries);
  assert.deepEqual(account, ['profile', 'preferences', 'notifications', 'mcp', 'support']);
  const all = Object.values(SETTINGS_AREAS).flatMap((a) => a.groups.flatMap((g) => g.entries));
  assert.equal(new Set(all).size, all.length);
  assert.equal(areaOf('mcp'), 'account');
  assert.equal(areaOf('members'), 'workspace');
  assert.equal(areaOf('plan'), 'workspace');
});

test('sectionFrom falls back to the first section for anything unknown', () => {
  assert.equal(sectionFrom('keys'), 'keys');
  assert.equal(sectionFrom('members'), DEFAULT_SECTION);
  assert.equal(sectionFrom(null), DEFAULT_SECTION);
  // The tokens moved out: they are no longer a section of /ajustes.
  assert.equal(sectionFrom('tokens'), DEFAULT_SECTION);
  for (const id of SECTION_ENTRIES) assert.equal(sectionFrom(id), id);
});

test('the sections that moved to Cuenta are found before sectionFrom hides them', () => {
  assert.equal(movedSection('tokens'), '/cuenta/mcp');
  assert.equal(movedSection('keys'), null);
  assert.equal(movedSection(null), null);
});

test('entries map to their own page, to ?s= or to Cuenta', () => {
  assert.equal(entryHref('keys'), '/ajustes?s=keys');
  assert.equal(entryHref('members'), '/ajustes/equipo');
  assert.equal(entryHref('invitations'), '/ajustes/equipo?tab=invitations');
  assert.equal(entryHref('narrators'), '/ajustes/narradores');
  assert.equal(entryHref('notifications'), '/cuenta/notificaciones');
  assert.equal(entryHref('mcp'), '/cuenta/mcp');
  assert.equal(entryHref('preferences'), '/cuenta/preferencias');
  assert.equal(entryHref('plan'), '/ajustes/plan');
  // Bare /cuenta is the phone index, so the profile has its own `?s=`.
  assert.equal(entryHref('profile'), '/cuenta?s=perfil');
});

test('groupOf finds the group of an entry', () => {
  assert.equal(groupOf('spend'), 'ai');
  assert.equal(groupOf('teams'), 'people');
  assert.equal(groupOf('mcp'), 'you');
});

test('Stripe returns to /ajustes?checkout=…, which moves to the plan page before sectionFrom', () => {
  assert.equal(checkoutRedirect('success'), '/ajustes/plan?checkout=success');
  assert.equal(checkoutRedirect('cancelled'), '/ajustes/plan?checkout=cancelled');
  assert.equal(checkoutRedirect('other'), null);
  assert.equal(checkoutRedirect(null), null);
  assert.equal(areaOf('plan'), 'workspace');
});
