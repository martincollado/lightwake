// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { teamProjectsMap } from './teamsData.ts';
import type { ProjectAccess, ProjectSummary, Team } from './types.ts';

const project = (id: string, slug: string, title: string): ProjectSummary => ({
  id,
  slug,
  title,
  subtitle: null,
  kind: 'video',
  privacy: 'private',
  status: 'idea',
  current_stage: 'vision',
  angle: null,
});
const teams: Team[] = [
  { id: 't1', name: 'Rodaje', members: [] },
  { id: 't2', name: 'Prácticas', members: [] },
];
const access = (entries: ProjectAccess['entries']): ProjectAccess => ({
  project: 'x',
  entries,
  people: [],
});

test('each team lists the projects it can open, sorted by title, with its role', () => {
  const map = teamProjectsMap(
    teams,
    [project('p1', 'faro', 'Faro'), project('p2', 'archivo', 'Archivo')],
    {
      faro: access([
        { id: 'e1', role: 'editor', kind: 'team', team_id: 't1', team: 'Rodaje' },
        { id: 'e2', role: 'editor', kind: 'member', member_id: 'm1' },
      ]),
      archivo: access([{ id: 'e3', role: 'viewer', kind: 'team', team_id: 't1', team: 'Rodaje' }]),
    },
  );
  assert.deepEqual(
    map.t1?.map((p) => [p.slug, p.role, p.entryId]),
    [
      ['archivo', 'viewer', 'e3'],
      ['faro', 'editor', 'e1'],
    ],
  );
  assert.deepEqual(map.t2, []);
});

test('a project whose access could not be read adds nothing', () => {
  const map = teamProjectsMap(teams, [project('p1', 'faro', 'Faro')], {});
  assert.deepEqual(map.t1, []);
});
