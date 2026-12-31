// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { boardNavGroups, NAV_GROUPS } from './nav.ts';
import {
  buildNavSections,
  isListed,
  isSlug,
  resolveRemembered,
  sectionOf,
  slugFromPath,
  switchHref,
  visibleProjects,
} from './navModel.ts';
import type { ProjectSummary } from './types.ts';

const project = (slug: string, status = 'active'): ProjectSummary => ({
  id: slug,
  slug,
  title: slug,
  subtitle: null,
  kind: 'video',
  privacy: 'private',
  status,
  current_stage: 'plan',
  angle: null,
});

test('slugFromPath reads /p/<slug> only', () => {
  assert.equal(slugFromPath('/p/mi-proyecto/planos'), 'mi-proyecto');
  assert.equal(slugFromPath('/p/mi-proyecto'), 'mi-proyecto');
  assert.equal(slugFromPath('/referencias'), null);
  assert.equal(slugFromPath('/p/'), null);
  assert.equal(slugFromPath('/p/%E0%A4%A'), null);
  assert.equal(slugFromPath('/p/a b/planos'), null);
});

test('isSlug rejects empty and odd values', () => {
  assert.equal(isSlug(undefined), false);
  assert.equal(isSlug(''), false);
  assert.equal(isSlug('../x'), false);
  assert.equal(isSlug('corto-2026'), true);
});

test('resolveRemembered keeps visible projects and drops archived or unknown ones', () => {
  const list = [project('a'), project('b', 'archived')];
  assert.equal(resolveRemembered('a', list)?.slug, 'a');
  assert.equal(resolveRemembered('b', list), null);
  assert.equal(resolveRemembered('gone', list), null);
  assert.equal(resolveRemembered(undefined, list), null);
  assert.deepEqual(
    visibleProjects(list).map((p) => p.slug),
    ['a'],
  );
});

test('isListed is true only for a project the API listed for the person (ADR-038)', () => {
  const list = [project('a'), project('b', 'archived')];
  assert.equal(isListed('a', list), true);
  assert.equal(isListed('b', list), true); // archived is still theirs, just not switchable
  assert.equal(isListed('hidden', list), false);
  assert.equal(isListed('a', []), false);
});

test('sectionOf matches the longest project path', () => {
  // Entrega has no row of its own: it is a tab of Exportar.
  assert.equal(sectionOf('/p/a/exportar/cliente', NAV_GROUPS)?.key, 'export');
  assert.equal(sectionOf('/p/a/gasto', NAV_GROUPS), null);
  assert.equal(sectionOf('/p/a/exportar', NAV_GROUPS)?.key, 'export');
  assert.equal(sectionOf('/p/a/planos/3', NAV_GROUPS)?.key, 'shots');
  assert.equal(sectionOf('/p/a', NAV_GROUPS), null);
  assert.equal(sectionOf('/referencias', NAV_GROUPS), null);
});

test('switchHref keeps the section when it exists, else the canvas', () => {
  assert.equal(switchHref('/p/a/planos', 'b', NAV_GROUPS), '/p/b/planos');
  assert.equal(switchHref('/p/a/exportar/cliente', 'b', NAV_GROUPS), '/p/b/exportar');
  assert.equal(switchHref('/p/a/gasto', 'b', NAV_GROUPS), '/p/b/lienzo');
  assert.equal(switchHref('/p/a/inventado', 'b', NAV_GROUPS), '/p/b/lienzo');
  assert.equal(switchHref('/referencias', 'b', NAV_GROUPS), '/p/b/lienzo');
  assert.equal(switchHref('/p/a', 'b', NAV_GROUPS), '/p/b/lienzo');
});

const label = (k: string) => k;
const groupLabel = (k: string) => k;

test('with a project the sections hold every item, one model for both sidebars', () => {
  const docked = buildNavSections(NAV_GROUPS, 'a', label, groupLabel);
  const keys = docked.flatMap((g) => g.items.map((i) => i.key)).sort();
  assert.deepEqual(keys, NAV_GROUPS.flatMap((g) => g.items.map((i) => i.key)).sort());
  assert.equal(docked.flatMap((g) => g.items).find((i) => i.key === 'shots')?.href, '/p/a/planos');
  assert.equal(
    docked.flatMap((g) => g.items).find((i) => i.key === 'references')?.href,
    '/referencias',
  );
  const board = buildNavSections(boardNavGroups(), 'a', label, groupLabel);
  assert.equal(board.flatMap((g) => g.items).length, docked.flatMap((g) => g.items).length);
});

test('without a project only workspace items remain', () => {
  const sections = buildNavSections(NAV_GROUPS, null, label, groupLabel);
  assert.deepEqual(
    sections.flatMap((g) => g.items.map((i) => i.key)),
    ['references', 'places', 'craft', 'gear', 'settings', 'help'],
  );
});

test('only the help row opens in a new tab, so the studio stays where it was', () => {
  const items = buildNavSections(NAV_GROUPS, 'a', label, groupLabel).flatMap((g) => g.items);
  assert.deepEqual(
    items.filter((i) => i.newTab).map((i) => [i.key, i.href]),
    [['help', '/ayuda']],
  );
});
