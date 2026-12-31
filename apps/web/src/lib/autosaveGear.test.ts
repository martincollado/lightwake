// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  dateOrNull,
  gearForm,
  gearPatch,
  kitPatch,
  paperForm,
  paperPatch,
  wholeOrNull,
} from './autosaveGear.ts';
import type { GearDocument, GearItemDetail } from './gear.ts';

const item = {
  name: 'Drone',
  brand: null,
  model: null,
  serial_number: 'X1',
  aircraft_registration: null,
  drone_class: null,
  weight_g: 249,
  next_service_on: null,
  charge_cycles: null,
  cycle_limit: null,
  status: 'ready',
  purchased_on: null,
  notes: null,
} as unknown as GearItemDetail;
const form = gearForm(item);

test('what does not read is refused, not emptied', () => {
  assert.equal(wholeOrNull('', 1), null);
  assert.equal(wholeOrNull('12 g', 1), undefined);
  assert.equal(wholeOrNull('0', 1), undefined);
  assert.equal(wholeOrNull('0', 0), 0);
  assert.equal(dateOrNull('0202-05-01'), undefined);
  assert.equal(dateOrNull('2027-05-01'), '2027-05-01');
  assert.deepEqual(gearPatch('weight', { ...form, weight: '25o' }, item), {
    ok: false,
    problem: 'positive',
  });
});

test('a piece sends only the field that changed', () => {
  assert.deepEqual(gearPatch('name', { ...form, name: '' }, item), { ok: false, problem: 'name' });
  assert.deepEqual(gearPatch('brand', form, item), { ok: true, patch: {} });
  assert.deepEqual(gearPatch('serial', { ...form, serial: ' ' }, item), {
    ok: true,
    patch: { serial_number: null },
  });
  assert.deepEqual(gearPatch('weight', { ...form, weight: '' }, item), {
    ok: true,
    patch: { weight_g: null },
  });
});

test('a paper and a kit send only the field that changed', () => {
  const doc = { kind: 'insurance', holder: null, valid_until: null } as unknown as GearDocument;
  const paper = paperForm(doc);
  assert.deepEqual(paperPatch('holder', { ...paper, holder: ' Crew ' }, doc), {
    ok: true,
    patch: { holder: 'Crew' },
  });
  assert.deepEqual(paperPatch('validUntil', paper, doc), { ok: true, patch: {} });
  const kit = { name: 'Case', description: null };
  assert.deepEqual(kitPatch('name', { name: ' ', description: '' }, kit), {
    ok: false,
    problem: 'name',
  });
  assert.deepEqual(kitPatch('description', { name: 'Case', description: 'Small' }, kit), {
    ok: true,
    patch: { description: 'Small' },
  });
});
