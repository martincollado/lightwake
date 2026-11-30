// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { findingsForEntity, groupByEntity, sortFindings } from './anchors.ts';
import type { Finding } from './assistantModel.ts';
import { screenFor } from './assistantScreen.ts';

const f = (id: string, severity: Finding['severity'], code?: string): Finding => ({
  id,
  severity,
  title: id,
  figure: null,
  source: 's',
  entity: code ? { kind: 'shot', code } : null,
});

test('a finding that names several shots anchors on each of their rows', () => {
  const overlap: Finding = {
    id: 'o',
    severity: 'warning',
    title: 'o',
    figure: null,
    source: 's',
    entity: { kind: 'shots', codes: ['1.1', '2.3'] },
  };
  const named: Finding = { ...overlap, id: 'l', entity: { kind: 'location', name: 'Lonja X' } };
  const groups = groupByEntity([overlap, named]);
  assert.deepEqual([...groups.keys()].sort(), ['location:Lonja X', 'shot:1.1', 'shot:2.3']);
});

test('findings group by entity key, warnings before notes, unanchored ones skipped', () => {
  const groups = groupByEntity([
    f('n', 'note', '2.3'),
    f('w', 'warning', '2.3'),
    f('x', 'note'),
    f('o', 'note', '1.1'),
  ]);
  assert.deepEqual([...groups.keys()].sort(), ['shot:1.1', 'shot:2.3']);
  const ids = findingsForEntity([f('n', 'note', '2.3'), f('w', 'warning', '2.3')], 'shot:2.3');
  assert.deepEqual(
    ids.map((x) => x.id),
    ['w', 'n'],
  );
  assert.deepEqual(findingsForEntity([], 'shot:9'), []);
  assert.deepEqual(
    sortFindings([f('a', 'note'), f('b', 'warning')]).map((x) => x.id),
    ['b', 'a'],
  );
});

test('screen derives from the sidebar section, and from the project when there is none', () => {
  assert.equal(screenFor('sites', true), 'locations');
  assert.equal(screenFor('shots', true), 'shots');
  assert.equal(screenFor('summary', true), 'project');
  assert.equal(screenFor('settings', false), 'settings');
  assert.equal(screenFor(undefined, true), 'project');
  assert.equal(screenFor(undefined, false), 'projects');
});
