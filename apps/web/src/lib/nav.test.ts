// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  boardNavGroups,
  NAV_GROUPS,
  type NavKey,
  navHref,
  projectEntryHref,
  RAIL_PARENT,
  railKey,
} from './nav.ts';

const ALL_KEYS: NavKey[] = [
  'summary',
  'activity',
  'chain',
  'canvas',
  'montage',
  'brief',
  'shots',
  'sites',
  'day',
  'sound',
  'texts',
  'permits',
  'projectSettings',
  'export',
  'delivery',
  'spend',
  'settings',
  'references',
  'places',
  'craft',
  'gear',
  'help',
];

const items = NAV_GROUPS.flatMap((g) => g.items);

test('every NavKey has one rail row, except the pages that open from another screen', () => {
  const withoutRow = Object.keys(RAIL_PARENT);
  assert.deepEqual(withoutRow.sort(), ['delivery', 'spend']);
  assert.deepEqual(
    items.map((i) => i.key).sort(),
    ALL_KEYS.filter((k) => !withoutRow.includes(k)).sort(),
  );
  // the parent of a page without a row is itself a row
  for (const parent of Object.values(RAIL_PARENT)) assert.ok(items.some((i) => i.key === parent));
});

test('Entrega lights Exportar and the project Gasto lights Resumen; the rest light themselves', () => {
  assert.equal(railKey('delivery'), 'export');
  assert.equal(railKey('spend'), 'summary');
  assert.equal(railKey('sound'), 'sound');
  assert.equal(railKey(undefined), undefined);
});

test('paths are unique within their scope', () => {
  for (const scope of ['project', 'global'] as const) {
    const paths = items.filter((i) => i.scope === scope).map((i) => i.path);
    assert.equal(new Set(paths).size, paths.length);
  }
});

test('groups are ordered board, project, after, bottom', () => {
  assert.deepEqual(
    NAV_GROUPS.map((g) => g.key),
    ['board', 'project', 'after', 'bottom'],
  );
  assert.equal(NAV_GROUPS[3]?.labelled, false);
});

test('the bottom group is the workspace: gear before settings, help last', () => {
  const bottom = NAV_GROUPS[3]?.items.map((i) => i.key);
  assert.deepEqual(bottom, ['references', 'places', 'craft', 'gear', 'settings', 'help']);
  const help = items.find((i) => i.key === 'help');
  assert.ok(help);
  assert.equal(help.scope, 'global');
  assert.equal(navHref(help, 'faro'), '/ayuda');
  const gear = items.find((i) => i.key === 'gear');
  assert.ok(gear);
  assert.equal(gear.scope, 'global');
  assert.equal(navHref(gear, null), '/material');
});

test('hrefs resolve against the project slug', () => {
  const canvas = items.find((i) => i.key === 'canvas');
  const settings = items.find((i) => i.key === 'settings');
  assert.ok(canvas && settings);
  assert.equal(navHref(canvas, 'a b'), '/p/a%20b/lienzo');
  assert.equal(navHref(settings, 'x'), '/ajustes');
  assert.equal(projectEntryHref('mi-corto'), '/p/mi-corto/lienzo');
});

test('on the canvas board, Referencias sits right after Sitios and leaves the bottom group', () => {
  const groups = boardNavGroups();
  const project = groups.find((g) => g.key === 'project')?.items.map((i) => i.key) ?? [];
  const bottom = groups.find((g) => g.key === 'bottom')?.items.map((i) => i.key) ?? [];
  assert.equal(project[project.indexOf('sites') + 1], 'references');
  assert.ok(!bottom.includes('references'));
  // the docked sidebar keeps the shared order
  assert.ok(NAV_GROUPS.find((g) => g.key === 'bottom')?.items.some((i) => i.key === 'references'));
});

test('Activity sits in the board group right after the summary, as in the approved design', () => {
  const board = NAV_GROUPS[0]?.items.map((i) => i.key);
  assert.deepEqual(board, ['canvas', 'chain', 'summary', 'activity']);
  const activity = items.find((i) => i.key === 'activity');
  assert.equal(activity && navHref(activity, 'faro'), '/p/faro/actividad');
});

test('Después del rodaje is Montaje and Exportar: Entrega is a tab of Exportar', () => {
  const after = NAV_GROUPS.find((g) => g.key === 'after')?.items.map((i) => i.key);
  assert.deepEqual(after, ['montage', 'export']);
});
