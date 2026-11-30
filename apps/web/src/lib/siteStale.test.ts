// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { draftFromLocation } from './siteForm.ts';
import { applyDraft, mineChanges, siteRows } from './siteStale.ts';
import type { SiteLocation } from './types.ts';

const site = (over: Partial<SiteLocation> = {}): SiteLocation =>
  ({
    id: 'l1',
    name: 'Faro',
    lat: 43.7623,
    lon: -3.81,
    timezone: 'Europe/Madrid',
    public: true,
    access: null,
    notes: null,
    map_query: null,
    updated_at: 'T1',
    ...over,
  }) as SiteLocation;

const labels = {
  name: 'Nombre',
  place: 'Lugar',
  timezone: 'Zona',
  public: 'Público',
  access: 'Acceso',
  notes: 'Notas',
  mapQuery: 'Búsqueda',
};

test('only the fields changed in the form are yours, and a map link is the same point', () => {
  const base = site();
  const draft = {
    ...draftFromLocation(base),
    notes: 'Aparcar abajo',
    place: 'https://www.google.com/maps/@43.7623,-3.81,15z',
  };
  assert.deepEqual(mineChanges(base, draft), { notes: 'Aparcar abajo' });
});

test('the table puts the point on one row and marks a clash', () => {
  const base = site();
  const draft = { ...draftFromLocation(base), name: 'Faro viejo', notes: 'Mía' };
  const current = site({ name: 'Faro nuevo', lat: 43.5, lon: -3.9, updated_at: 'T2' });
  const rows = siteRows(base, draft, current, labels);
  assert.deepEqual(
    rows.map((r) => [r.key, r.status]),
    [
      ['name', 'conflict'], // both changed the name
      ['place', 'theirs'], // lat and lon are one row, only they moved it
      ['notes', 'mine'],
    ],
  );
});

test('applying saves their site with your side only where you chose it', () => {
  const base = site();
  const draft = { ...draftFromLocation(base), name: 'Faro viejo', notes: 'Mía' };
  const current = site({ name: 'Faro nuevo', lat: 43.5, lon: -3.9, updated_at: 'T2' });
  const merged = applyDraft(base, draft, current, { name: 'theirs', notes: 'mine' });
  assert.equal(merged.name, 'Faro nuevo');
  assert.equal(merged.notes, 'Mía');
  assert.equal(merged.place, '43.5, -3.9'); // their point, untouched by you
});

test('a field only they changed, flipped to «Lo mío», puts your version back', () => {
  const base = site();
  const draft = { ...draftFromLocation(base), notes: 'Mía' };
  const current = site({ name: 'Faro nuevo', updated_at: 'T2' });
  const merged = applyDraft(base, draft, current, { name: 'mine', notes: 'mine' });
  assert.equal(merged.name, 'Faro'); // what you had read
  assert.equal(merged.notes, 'Mía');
});

test('coordinates with more than six decimals are not a change of yours', () => {
  const base = site({ lat: 43.76231234, lon: -3.81009999 });
  const draft = draftFromLocation(base);
  assert.deepEqual(mineChanges(base, draft), {});
  const current = site({ lat: 43.76231234, lon: -3.81009999, updated_at: 'T2' });
  assert.deepEqual(siteRows(base, draft, current, labels), []);
});
