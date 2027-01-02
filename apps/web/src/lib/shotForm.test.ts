// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { en } from './i18n/en.ts';
import { es } from './i18n/es.ts';
import {
  fieldText,
  fieldValue,
  realityPatch,
  shotDraft,
  shotPatch,
  vocabularyNames,
} from './shotForm.ts';
import type { Shot } from './types.ts';

const shot = {
  code: '1.1',
  what: 'Harbour',
  text: null,
  why: null,
  spoken: true,
  takes_target: 3,
  reality: { status: 'safe', note: 'Seen', checked_on: '2027-01-02' },
} as unknown as Shot;
const draft = shotDraft(shot);

test('one shot field sends only itself, nullable ones as null', () => {
  assert.deepEqual(shotPatch('what', { ...draft, what: ' ' }, shot, false), {
    ok: true,
    patch: { what: '' },
  });
  assert.deepEqual(shotPatch('why', { ...draft, why: 'Light ' }, shot, false), {
    ok: true,
    patch: { why: 'Light' },
  });
  assert.deepEqual(shotPatch('what', draft, shot, false), { ok: true, patch: {} });
});

test('takes that do not read are refused, emptied ones cleared', () => {
  const takes = (takes_target: string, photo = true) =>
    shotPatch('takes_target', { ...draft, takes_target }, shot, photo);
  assert.deepEqual(takes('3x'), { ok: false });
  assert.deepEqual(takes('100'), { ok: false });
  assert.deepEqual(takes(''), { ok: true, patch: { takes_target: null } });
  assert.deepEqual(takes('5', false), { ok: true, patch: {} });
});

test('a note keeps the check date, a new status dates it today, undo restores it', () => {
  assert.deepEqual(realityPatch({ status: 'safe', note: 'Seen' }, shot.reality, '2027-03-01'), {});
  assert.equal(
    realityPatch({ status: 'safe', note: 'Seen twice' }, shot.reality, '2027-03-01').checked_on,
    '2027-01-02',
  );
  assert.equal(
    realityPatch({ status: 'changed', note: 'Seen' }, shot.reality, '2027-03-01').checked_on,
    '2027-03-01',
  );
  assert.equal(
    realityPatch({ status: 'safe', note: 'Seen', checkedOn: '2027-03-01' }, shot.reality, 'x')
      .checked_on,
    '2027-03-01',
  );
});

test('size, movement and support read as names; what is not a known value stays', () => {
  assert.equal(fieldText(es.enums, 'shot_size', 'close_up'), 'Primer plano');
  assert.equal(fieldText(es.enums, 'movement', 'static'), 'Fijo');
  assert.equal(fieldText(en.enums, 'rig', 'tripod'), 'Tripod');
  assert.equal(fieldText(es.enums, 'movement', 'slow dolly in'), 'slow dolly in');
  assert.equal(fieldText(es.enums, 'movement', 'constructor'), 'constructor');
  assert.equal(fieldText(es.enums, 'camera', 'static'), 'static');
});

test('a typed name is saved as its known value, in any case; another text stays', () => {
  assert.equal(fieldValue(es.enums, 'shot_size', 'Primer plano'), 'close_up');
  assert.equal(fieldValue(es.enums, 'shot_size', 'gran plano general'), 'extreme_wide');
  assert.equal(fieldValue(en.enums, 'rig', 'Tripod'), 'tripod');
  assert.equal(fieldValue(es.enums, 'movement', 'dolly lento'), 'dolly lento');
  assert.equal(fieldValue(es.enums, 'movement', ''), '');
  assert.equal(fieldValue(es.enums, 'camera', 'Fijo'), 'Fijo');
});

test('every name offered reads back as itself', () => {
  for (const { enums } of [es, en])
    for (const key of ['shot_size', 'movement', 'rig'] as const)
      for (const name of vocabularyNames(enums, key))
        assert.equal(fieldText(enums, key, fieldValue(enums, key, name)), name);
});

test('a size longer than the server keeps is refused before it is sent', () => {
  const patch = (shot_size: string) => shotPatch('shot_size', { ...draft, shot_size }, shot, false);
  assert.deepEqual(patch('x'.repeat(16)), { ok: true, patch: { shot_size: 'x'.repeat(16) } });
  assert.deepEqual(patch('x'.repeat(17)), { ok: false });
});
