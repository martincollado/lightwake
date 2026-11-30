// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { es } from './i18n/es.ts';
import { parseTakes, photoRows } from './photoFields.ts';

const labels = {
  orientation: es.shot.orientation,
  takes: es.shot.takesTarget,
  delivery: es.shot.deliveryTarget,
  orientations: es.enums.orientation,
  targets: es.enums.deliveryTarget,
};

test('parseTakes accepts 1 to 99 and nothing else', () => {
  assert.equal(parseTakes('7'), 7);
  assert.equal(parseTakes(' 99 '), 99);
  for (const bad of ['', '0', '100', '2.5', 'x', '-3']) assert.equal(parseTakes(bad), null, bad);
});

test('photoRows lists only what is set, with the translated labels', () => {
  const none = { orientation: null, takes_target: null, delivery_target: null, delivery: null };
  assert.deepEqual(photoRows(none, labels), []);
  const full = {
    orientation: 'portrait' as const,
    takes_target: 5,
    delivery_target: 'instagram_story' as const,
    delivery: '9:16',
  };
  assert.deepEqual(photoRows(full, labels), [
    ['Orientación', 'Vertical'],
    ['Tomas', '5'],
    ['Entrega', 'Instagram (story) · 9:16'],
  ]);
  assert.deepEqual(photoRows({ ...none, delivery: '30×40 cm' }, labels), [['Entrega', '30×40 cm']]);
});
