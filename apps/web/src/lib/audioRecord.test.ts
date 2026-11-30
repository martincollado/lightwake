// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { ToRecord } from './audio.ts';
import { filterRecord, groupByShot, groupBySource, summarize } from './audioRecord.ts';

const items: ToRecord[] = [
  { text: 'Pasos en la grava', source: 'shot', refs: ['1.2', '10.1'] },
  { text: 'Viento en los árboles', source: 'cue', refs: ['1.2'] },
  { text: 'Tono de sala', source: 'extra', refs: [] },
  { text: 'Agua', source: 'shot', refs: ['2.1'] },
];

test('summary counts sounds, distinct shots and sources', () => {
  assert.deepEqual(summarize(items), {
    sounds: 4,
    shots: 3,
    bySource: { shot: 2, cue: 1, extra: 1 },
  });
  assert.equal(summarize([]).sounds, 0);
});

test('filter ignores case and accents and also matches shot codes', () => {
  assert.equal(filterRecord(items, 'ARBOLES').length, 1);
  assert.equal(filterRecord(items, '10.1').length, 1);
  assert.equal(filterRecord(items, '  ').length, 4);
  assert.equal(filterRecord(items, 'zzz').length, 0);
});

test('groups by shot in shot order, loose sounds last', () => {
  const groups = groupByShot(items);
  assert.deepEqual(
    groups.map((g) => [g.code, g.items.length]),
    [
      ['1.2', 2],
      ['2.1', 1],
      ['10.1', 1],
      [null, 1],
    ],
  );
});

test('groups by source and drops the empty ones', () => {
  assert.deepEqual(
    groupBySource(items.filter((i) => i.source !== 'cue')).map((g) => g.source),
    ['shot', 'extra'],
  );
});
