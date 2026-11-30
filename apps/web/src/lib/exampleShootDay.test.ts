// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { existsSync, readFileSync } from 'node:fs';
import { test } from 'node:test';
import {
  applyExampleShootDay,
  EXAMPLE_SHOOT_DAY,
  exampleShootDate,
  exampleShootRequests,
} from './exampleShootDay.ts';

test('the bundled shoot day is the fixture', () => {
  const fixture = new URL('../../../../fixtures/example/rodaje.json', import.meta.url);
  // The web image is built without `fixtures/`, so the check only runs inside the repository.
  if (existsSync(fixture)) {
    assert.deepEqual(EXAMPLE_SHOOT_DAY, JSON.parse(readFileSync(fixture, 'utf8')));
  }
});

test('the date is today plus the offset in the zone of the project, never in the past', () => {
  const now = new Date('2026-11-29T10:00:00Z');
  assert.equal(exampleShootDate(EXAMPLE_SHOOT_DAY, now), '2026-12-02');
  // 23:30 UTC on the 29th is already the 30th in Madrid.
  assert.equal(exampleShootDate(EXAMPLE_SHOOT_DAY, new Date('2026-11-29T23:30:00Z')), '2026-12-03');
  for (const bad of [0, 1, 17]) {
    assert.throws(() => exampleShootDate({ ...EXAMPLE_SHOOT_DAY, dias_desde_hoy: bad }, now));
  }
});

test('the requests carry the range, the places and a window per shot, and no clock time', () => {
  const request = exampleShootRequests(EXAMPLE_SHOOT_DAY, new Date('2026-11-29T10:00:00Z'));
  assert.deepEqual(request.project, {
    timezone: 'Europe/Madrid',
    shoot_from: '2026-12-02',
    shoot_to: '2026-12-02',
  });
  assert.equal(request.locations.length, Object.keys(EXAMPLE_SHOOT_DAY.sitios).length);
  assert.ok(request.locations.every((l) => l.notes.includes('POR_COMPROBAR')));
  const shots = Object.fromEntries(request.shots.map((s) => [s.code, s]));
  assert.deepEqual(shots['1.1']?.window, { dates: ['2026-12-02'], light: ['hora_azul_manana'] });
  const essential = request.shots.filter((s) => s.essential).map((s) => s.code);
  assert.ok(essential.length >= 2 && essential.length <= 3);
});

test('applying it goes through the project, the places and the shots, and never throws', async () => {
  const calls: string[] = [];
  const api = {
    patchProject: async () => void calls.push('project'),
    putLocations: async () => void calls.push('locations'),
    putShots: async () => void calls.push('shots'),
  };
  assert.equal(
    await applyExampleShootDay(api, 'marea-baja', new Date('2026-11-29T10:00:00Z')),
    true,
  );
  assert.deepEqual(calls, ['project', 'locations', 'shots']);
  const broken = {
    ...api,
    putLocations: async () => {
      throw new Error('boom');
    },
  };
  assert.equal(await applyExampleShootDay(broken, 'marea-baja'), false);
});
