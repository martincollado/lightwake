// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  DEFAULT_SECTION,
  entryHref,
  groupOf,
  SECTION_ENTRIES,
  SETTINGS_GROUPS,
  sectionFrom,
} from './settingsNav.ts';

test('the three groups hold the nine entries once each, in the design order', () => {
  assert.deepEqual(
    SETTINGS_GROUPS.map((g) => g.id),
    ['shoot', 'ai', 'access'],
  );
  const all = SETTINGS_GROUPS.flatMap((g) => g.entries);
  assert.equal(all.length, 9);
  assert.equal(new Set(all).size, 9);
  assert.deepEqual(all.slice(0, 3), ['checklists', 'sun', 'tides']);
});

test('sectionFrom falls back to the first section for anything unknown', () => {
  assert.equal(sectionFrom('keys'), 'keys');
  assert.equal(sectionFrom('team'), DEFAULT_SECTION);
  assert.equal(sectionFrom(null), DEFAULT_SECTION);
  for (const id of SECTION_ENTRIES) assert.equal(sectionFrom(id), id);
});

test('entries map to their own page or to ?s=', () => {
  assert.equal(entryHref('keys'), '/ajustes?s=keys');
  assert.equal(entryHref('notifications'), '/ajustes/notificaciones');
  assert.equal(entryHref('team'), '/ajustes/equipo');
});

test('groupOf finds the group of an entry', () => {
  assert.equal(groupOf('spend'), 'ai');
  assert.equal(groupOf('team'), 'access');
});
