// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE, LOCALES } from './i18n/index.ts';
import { activeGroup, settingsArea } from './settingsAreas.ts';

test('both areas draw from the same shell data: titles, groups, labels and hrefs, in every locale', () => {
  for (const locale of LOCALES) {
    const t = CATALOGUE[locale];
    const workspace = settingsArea('workspace', t);
    const account = settingsArea('account', t);
    assert.equal(workspace.title, t.settings.title);
    assert.equal(account.title, t.account.title);
    assert.equal(workspace.home, '/ajustes');
    assert.equal(account.home, '/cuenta');
    for (const area of [workspace, account]) {
      for (const group of area.groups) {
        assert.notEqual(group.label, group.id, `${locale}: group ${group.id} has a label`);
        for (const entry of group.entries) {
          assert.notEqual(entry.label.trim(), '');
          assert.match(entry.href, /^\/(ajustes|cuenta)/);
        }
      }
    }
  }
});

test('Ajustes no longer lists notifications or tokens; Cuenta does', () => {
  const t = CATALOGUE.es;
  const ids = (area: 'workspace' | 'account') =>
    settingsArea(area, t).groups.flatMap((g) => g.entries.map((e) => e.id));
  assert.equal(ids('workspace').includes('notifications'), false);
  assert.equal(ids('workspace').includes('mcp'), false);
  assert.deepEqual(ids('account'), ['profile', 'preferences', 'notifications', 'mcp', 'support']);
});

test('Equipo y plan: people, teams, invitations, sign-in and plan are tabs of Ajustes', () => {
  const t = CATALOGUE.es;
  const people = (options?: { plan?: boolean; owner?: boolean }) =>
    settingsArea('workspace', t, options).groups.find((g) => g.id === 'people');
  // The owner on Cloud sees all five, each one click from any Ajustes tab.
  const owner = people({ plan: true, owner: true });
  assert.equal(owner?.label, 'Equipo y plan');
  assert.deepEqual(
    owner?.entries.map((e) => [e.id, e.href]),
    [
      ['members', '/ajustes/equipo'],
      ['teams', '/ajustes/equipo?tab=teams'],
      ['invitations', '/ajustes/equipo?tab=invitations'],
      ['access', '/ajustes/equipo?tab=access'],
      ['plan', '/ajustes/plan'],
    ],
  );
  assert.equal(owner?.entries.at(-1)?.label, t.account.nav.plan);
  // Anyone else: no plan, and no teams or invitations (only the owner works there).
  assert.deepEqual(
    people()?.entries.map((e) => e.id),
    ['members', 'access'],
  );
  // The plan never shows in Cuenta any more.
  const account = settingsArea('account', t, { plan: true, owner: true });
  assert.equal(
    account.groups.flatMap((g) => g.entries).some((e) => e.id === 'plan'),
    false,
  );
});

test('«Soporte» is drawn for everyone who can write to support, not for a client', () => {
  const t = CATALOGUE.es;
  const ids = (options?: { support?: boolean }) =>
    settingsArea('account', t, options).groups.flatMap((g) => g.entries.map((e) => e.id));
  assert.equal(ids().includes('support'), true);
  assert.equal(ids({ support: false }).includes('support'), false);
  const support = settingsArea('account', t)
    .groups.flatMap((g) => g.entries)
    .find((e) => e.id === 'support');
  assert.equal(support?.href, '/cuenta/soporte');
  assert.equal(support?.label, 'Soporte');
});

test('two levels: each group goes to its first visible tab, and the current entry picks the group', () => {
  const t = CATALOGUE.es;
  const cloudOwner = settingsArea('workspace', t, { plan: true, owner: true });
  assert.deepEqual(
    cloudOwner.groups.map((g) => [g.id, g.href]),
    [
      ['shoot', '/ajustes?s=checklists'],
      ['ai', '/ajustes?s=assistant'],
      ['people', '/ajustes/equipo'],
    ],
  );
  // Plan and the way back from a checkout: the people group, with the plan among its tabs.
  const plan = activeGroup(cloudOwner, 'plan');
  assert.equal(plan?.id, 'people');
  assert.deepEqual(
    plan?.entries.map((e) => e.id),
    ['members', 'teams', 'invitations', 'access', 'plan'],
  );
  assert.equal(activeGroup(cloudOwner, 'spend')?.id, 'ai');
  // Anyone but the owner, on Community: the people group keeps the two tabs they can open.
  const member = settingsArea('workspace', t);
  assert.deepEqual(
    activeGroup(member, 'members')?.entries.map((e) => e.id),
    ['members', 'access'],
  );
  // An entry this person cannot see still lights its own group (the «only the owner» notice).
  assert.equal(activeGroup(member, 'teams')?.id, 'people');
  assert.equal(activeGroup(member, 'plan')?.id, 'people');
  // The widest row is one group: five tabs at most.
  for (const options of [{}, { owner: true }, { plan: true, owner: true }]) {
    for (const group of settingsArea('workspace', t, options).groups) {
      assert.ok(group.entries.length <= 5, `${group.id} has ${group.entries.length} tabs`);
    }
  }
  // Cuenta has one group, so the shell draws only its tabs.
  assert.equal(settingsArea('account', t).groups.length, 1);
  for (const locale of LOCALES) {
    assert.notEqual(CATALOGUE[locale].settings.groupsLabel.trim(), '');
    assert.notEqual(CATALOGUE[locale].account.groupsLabel.trim(), '');
  }
});
