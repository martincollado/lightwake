// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError, errorFromResponse } from './api.ts';
import {
  defaultChoices,
  guarded,
  keepMine,
  overwriteNeedsConfirm,
  patchKeeping,
  staleDiff,
  staleFrom,
  threeWayDiff,
} from './stale.ts';

const problem = (body: object, status = 409) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { 'content-type': 'application/problem+json' },
  });

test('a stale problem keeps the current row as real JSON', async () => {
  const error = await errorFromResponse(
    problem({
      code: 'stale',
      status: 409,
      current: { code: '1.1', what: 'Otra', updated_at: 'T2' },
    }),
  );
  assert.equal(error.kind, 'conflict');
  assert.deepEqual(staleFrom(error), {
    current: { code: '1.1', what: 'Otra', updated_at: 'T2' },
    updatedAt: 'T2',
  });
});

test('another conflict (a name taken) is not stale', async () => {
  const error = await errorFromResponse(problem({ code: 'conflict', status: 409 }));
  assert.equal(staleFrom(error), null);
  assert.equal(staleFrom(new Error('x')), null);
  assert.equal(staleFrom(new ApiError({ status: 409, code: 'stale' })), null); // no row, no banner
});

test('guarded adds the revision only when it is known', () => {
  assert.deepEqual(guarded({ what: 'a' }, 'T1'), { what: 'a', expected_updated_at: 'T1' });
  assert.deepEqual(guarded({ what: 'a' }, undefined), { what: 'a' });
  assert.deepEqual(guarded({ what: 'a' }, null), { what: 'a' });
});

test('the diff lists what I touched that is different now', () => {
  const diff = staleDiff(
    { code: '1.1', what: 'Mía', camera: 'A7', expected_updated_at: 'T1', essential: true },
    { code: '1.1', what: 'Suya', camera: 'A7', essential: false, updated_at: 'T2' },
    { what: 'Qué', essential: 'Esencial' },
  );
  assert.deepEqual(diff, [
    { key: 'what', label: 'Qué', mine: 'Mía', theirs: 'Suya' },
    { key: 'essential', label: 'Esencial', mine: '✓', theirs: '✗' },
  ]);
});

test('empty and missing values read as a dash', () => {
  assert.deepEqual(staleDiff({ notes: '' }, { notes: 'algo' }), [
    { key: 'notes', label: 'notes', mine: '—', theirs: 'algo' },
  ]);
  assert.deepEqual(staleDiff({ notes: null }, {}), []);
});

const labels = { objective: 'Objetivo', lens: 'Lente', notes: 'Notas de dirección', when: 'Hora' };

test('three-way: conflict, only mine, only theirs, and the same edit twice are told apart', () => {
  const base = {
    objective: '35 mm',
    lens: 'Prime 35',
    notes: 'Niebla baja si el viento lo permite',
    when: '08:12',
  };
  const theirs = {
    objective: '24 mm',
    lens: 'Prime 35',
    notes: 'Niebla baja; empezar con el faro en sombra',
    when: '08:30',
  };
  // I changed objective (they too, differently), lens (they did not) and `when` to what they set
  const mine = { objective: '50 mm', lens: 'Zoom', when: '08:30' };
  const rows = threeWayDiff(base, mine, theirs, labels);
  assert.deepEqual(
    rows.map((r) => [r.key, r.status]),
    [
      ['objective', 'conflict'],
      ['lens', 'mine'],
      ['notes', 'theirs'],
    ],
  );
  assert.equal(rows[0]?.mine, '50 mm');
  assert.equal(rows[0]?.theirs, '24 mm');
  assert.equal(rows[0]?.base, '35 mm');
  assert.deepEqual(defaultChoices(rows), { objective: 'mine', lens: 'mine', notes: 'theirs' });
});

test('three-way: an empty value is shown as a dash, and a field nobody touched is left out', () => {
  const rows = threeWayDiff(
    { lens: 'Prime 35', notes: '' },
    { lens: '' },
    { lens: 'Prime 35', notes: 'Algo' },
    labels,
  );
  assert.deepEqual(
    rows.map((r) => [r.key, r.mine, r.theirs, r.status]),
    [
      ['lens', '—', '—', 'mine'],
      ['notes', '—', 'Algo', 'theirs'],
    ],
  );
});

test('three-way without a base: every field that differs is a conflict', () => {
  const rows = threeWayDiff(null, { lens: 'A', notes: 'B' }, { lens: 'A', notes: 'C' }, labels);
  assert.deepEqual(
    rows.map((r) => [r.key, r.status]),
    [['notes', 'conflict']],
  );
});

test('overwriting asks first only when it would lose a field only they changed', () => {
  const only = threeWayDiff({ lens: 'a' }, { lens: 'b' }, { lens: 'a' }, labels);
  assert.equal(overwriteNeedsConfirm(only), false);
  const lose = threeWayDiff({ notes: 'a' }, {}, { notes: 'c' }, labels);
  assert.equal(overwriteNeedsConfirm(lose), true);
});

test('applying keeps their row and your side only where you chose it', () => {
  const theirs = { what: 'Suya', camera: 'A7', light: 'Sol' };
  const mine = { what: 'Mía', camera: 'FX3', light: 'Azul' };
  // you took theirs for «what», yours for «camera»; «light» was not in the table (it matched)
  assert.deepEqual(keepMine(theirs, mine, { what: 'theirs', camera: 'mine' }), {
    what: 'Suya',
    camera: 'FX3',
    light: 'Azul',
  });
  assert.deepEqual(keepMine(theirs, {}, {}), theirs);
});

test('a patch drops the fields where you chose theirs, and nothing else', () => {
  const patch = { tc_in_s: 3, speaker: 'Ana', marks: [] as number[] };
  assert.deepEqual(patchKeeping(patch, { tc_in_s: 'theirs', speaker: 'mine' }), {
    speaker: 'Ana',
    marks: [],
  });
  assert.deepEqual(patchKeeping(patch, { tc_in_s: 'theirs' }), { speaker: 'Ana', marks: [] });
  assert.deepEqual(patchKeeping({ speaker: 'x' }, { speaker: 'theirs' }), {});
});

test('a field only they changed, flipped to «Lo mío», goes back to what you had read', () => {
  const base = { what: 'Orig', camera: 'A7' };
  const theirs = { what: 'Suya', camera: 'A7' };
  // you changed nothing in «what»; choosing «Lo mío» there means putting the original back
  assert.deepEqual(keepMine(theirs, { camera: 'FX3' }, { what: 'mine', camera: 'mine' }, base), {
    what: 'Orig',
    camera: 'FX3',
  });
  // without a base the flip cannot be honoured (theirs stays), so callers always pass it
  assert.deepEqual(keepMine(theirs, {}, { what: 'mine' }), theirs);
  assert.deepEqual(
    patchKeeping({ speaker: 'Ana' }, { tc_in_s: 'mine', speaker: 'mine' }, { tc_in_s: 3 }),
    {
      speaker: 'Ana',
      tc_in_s: 3,
    },
  );
  // theirs wins by default, and a flip to «Lo mío» for a field you did not touch only counts when asked
  assert.deepEqual(patchKeeping({ speaker: 'Ana' }, { tc_in_s: 'theirs' }, { tc_in_s: 3 }), {
    speaker: 'Ana',
  });
});
