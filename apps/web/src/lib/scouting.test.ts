// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  clockOf,
  compassPoint,
  dropOutcome,
  formatDay,
  formatTaken,
  photoState,
  refusalKind,
  sortDropped,
  spanLabels,
} from './scouting.ts';
import type { ScoutingPhoto } from './types.ts';

test('compassPoint names the eight winds and wraps around north', () => {
  assert.equal(compassPoint(0), 'n');
  assert.equal(compassPoint(312), 'nw');
  assert.equal(compassPoint(359), 'n');
  assert.equal(compassPoint(90), 'e');
  assert.equal(compassPoint(-45), 'nw');
});

test('clockOf and spanLabels read the wall clock the ISO string carries', () => {
  assert.equal(clockOf('2026-11-25T08:30:00+01:00'), '08:30');
  assert.deepEqual(
    spanLabels([{ start: '2026-11-25T08:30:00+01:00', end: '2026-11-25T09:40:00+01:00' }]),
    ['08:30–09:40'],
  );
});

test('formatTaken keeps the camera clock whatever the browser zone is', () => {
  assert.match(formatTaken('es', '2026-11-14T08:41:00') ?? '', /14 nov 2026.*08:41/);
  assert.equal(formatTaken('es', null), null);
  assert.equal(formatTaken('es', 'garbage'), null);
});

test('formatDay writes the day in the language of the page', () => {
  assert.equal(formatDay('es', '2026-11-25'), '25 de noviembre');
  assert.equal(formatDay('en', '2026-11-25'), 'November 25');
});

const base: ScoutingPhoto = {
  id: 'a',
  name: 'a.jpg',
  mime: 'image/jpeg',
  bytes: 1,
  url: '/v1/assets/a',
  created_at: null,
  has_gps: true,
  facts: {} as ScoutingPhoto['facts'],
  taken: {
    local: null,
    utc_offset: null,
    offset_source: null,
    instant: null,
    needs_zone: false,
    timezone: null,
    timezone_source: null,
  },
  sun: null,
  shoot_day: null,
  location: null,
  suggestion: null,
  proposal: null,
};
const place = { id: 'p', slug: 'p', name: 'P', distance_m: 10, shots: [] };

test('photoState is honest: no GPS, pending proposal, attached, near, discarded', () => {
  assert.equal(photoState({ ...base, has_gps: false }), 'noGps');
  assert.equal(
    photoState({ ...base, proposal: { id: 'x', status: 'pending', name: 'S' } }),
    'proposal',
  );
  assert.equal(photoState({ ...base, location: place }), 'placed');
  assert.equal(photoState({ ...base, suggestion: place }), 'near');
  assert.equal(
    photoState({ ...base, proposal: { id: 'x', status: 'discarded', name: 'S' } }),
    'discarded',
  );
  // a pending proposal beats a stale discarded one, and a site beats everything
  assert.equal(
    photoState({ ...base, location: place, proposal: { id: 'x', status: 'pending', name: 'S' } }),
    'placed',
  );
});

test('sortDropped sends images to scouting and keeps PDFs apart', () => {
  const sorted = sortDropped([
    { name: 'a.JPG', type: '' },
    { name: 'b.pdf', type: 'application/pdf' },
    { name: 'c.txt', type: 'text/plain' },
    { name: 'd', type: 'image/png' },
  ]);
  assert.deepEqual(sorted, { images: [0, 3], pdfs: [1], other: [2] });
});

test('refusalKind recognises the known server refusals', () => {
  assert.equal(refusalKind('HEIC/AVIF photos are not supported: export them as JPEG'), 'heic');
  assert.equal(refusalKind('file type not allowed'), 'notImage');
  assert.equal(refusalKind('the photo metadata could not be read'), 'unreadable');
  assert.equal(refusalKind('boom'), 'other');
  assert.equal(refusalKind(null), 'other');
});

test('refusalKind knows empty and oversized files', () => {
  assert.equal(refusalKind('empty file'), 'empty');
  assert.equal(refusalKind('file too large'), 'tooLarge');
});

test('dropOutcome counts proposals once and the photos that left none', () => {
  const photo = (proposal: ScoutingPhoto['proposal']): ScoutingPhoto => ({ ...base, proposal });
  const outcome = dropOutcome([
    { duplicate: false, error: null, photo: photo({ id: 'p1', status: 'pending', name: 'S' }) },
    { duplicate: false, error: null, photo: photo({ id: 'p1', status: 'pending', name: 'S' }) },
    { duplicate: false, error: null, photo: photo(null) },
    { duplicate: true, error: null, photo: photo({ id: 'p2', status: 'discarded', name: 'S' }) },
    { duplicate: false, error: 'empty file', photo: null },
  ]);
  assert.deepEqual(outcome, { proposals: 1, without: 2, refused: 1 });
});
