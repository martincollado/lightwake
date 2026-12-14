// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { SPACES, studioCrumbs, studioHref } from './studioPaths.ts';

test('the three spaces open the Cabina, the Sala on Tomas and the Pase', () => {
  assert.deepEqual(
    SPACES.map(({ screen }) => studioHref('faro', screen)),
    ['/p/faro/estudio', '/p/faro/estudio/sala?tab=tomas', '/p/faro/estudio/pase'],
  );
});

test('the take travels with the link and the slug is encoded', () => {
  assert.equal(studioHref('a b', 'direction', 't1'), '/p/a%20b/estudio/sala?take=t1&tab=direccion');
  assert.equal(studioHref('faro', 'pase', null), '/p/faro/estudio/pase');
});

test('the studio breadcrumb goes back to the project and to Sonido', () => {
  assert.deepEqual(studioCrumbs('faro'), { project: '/p/faro', sound: '/p/faro/sonido' });
});
