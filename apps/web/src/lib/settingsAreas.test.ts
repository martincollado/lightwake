// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE, LOCALES } from './i18n/index.ts';
import { settingsArea } from './settingsAreas.ts';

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

test('the plan entry is drawn only when the viewer may see it', () => {
  const t = CATALOGUE.es;
  const ids = (options?: { plan?: boolean }) =>
    settingsArea('account', t, options).groups.flatMap((g) => g.entries.map((e) => e.id));
  assert.equal(ids().includes('plan'), false);
  assert.equal(ids({ plan: false }).includes('plan'), false);
  assert.deepEqual(ids({ plan: true }), [
    'profile',
    'preferences',
    'notifications',
    'mcp',
    'support',
    'plan',
  ]);
  const plan = settingsArea('account', t, { plan: true })
    .groups.flatMap((g) => g.entries)
    .find((e) => e.id === 'plan');
  assert.equal(plan?.href, '/cuenta/plan');
  assert.equal(plan?.label, t.account.nav.plan);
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
