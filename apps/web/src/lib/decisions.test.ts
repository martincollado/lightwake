// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { type DecisionInput, decisionsOf } from './decisions.ts';

const shot = (code: string, group: string | null = null, permits: string[] = []) => ({
  code,
  group,
  permits,
  shoot_status: 'pending',
});

const input = (over: Partial<DecisionInput> = {}): DecisionInput => ({
  shots: [shot('1.1', 'Harbour', ['Port']), shot('1.2', 'Harbour'), shot('1.3', 'Cliff', ['Port'])],
  pending: {},
  chain: null,
  voices: null,
  shootFrom: null,
  ...over,
});

test('nothing pending is no decision, and «not shot» waits for a shooting date', () => {
  assert.deepEqual(decisionsOf(input()), { rows: [], later: 3 });
  assert.deepEqual(decisionsOf(input({ shootFrom: '2027-05-01' })), {
    rows: [{ kind: 'shoot', n: 3 }],
    later: 0,
  });
});

test('shots without a site are counted by the place they are written for', () => {
  const { rows } = decisionsOf(input({ pending: { no_site: ['1.1', '1.2', '1.3'] } }));
  assert.deepEqual(rows, [
    {
      kind: 'site',
      n: 3,
      places: [
        { label: 'Harbour', n: 2 },
        { label: 'Cliff', n: 1 },
      ],
    },
  ]);
});

test('permits say how many shots they hold up', () => {
  const { rows } = decisionsOf(input({ pending: { permits_not_requested: ['Port', 'Town'] } }));
  assert.deepEqual(rows, [{ kind: 'permits', n: 2, shots: 2, first: 'Port' }]);
});

test('an unknown chain key or pending list is ignored', () => {
  const chain = {
    stages: [
      {
        items: [
          { key: 'something_new', params: { code: 'V9' } },
          { key: 'texts_voice_block_incomplete', params: { code: 'V2' } },
        ],
      },
    ],
  };
  const pending = { not_shot: ['1.1'], another_list: ['1.1'] } as never;
  assert.deepEqual(decisionsOf(input({ chain, pending })).rows, [
    { kind: 'script', n: 1, codes: ['V2'] },
  ]);
});

test('a voice is missing only where the API says nobody speaks', () => {
  const voices = [
    { voice_narrator: null },
    { voice_narrator: { id: 'n' } },
    { voice_narrator: null, alternative_of: 'V1' },
    {},
  ];
  assert.deepEqual(decisionsOf(input({ voices })).rows, [{ kind: 'voice', n: 1, total: 3 }]);
});
