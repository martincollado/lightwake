// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  addMonths,
  countdown,
  emptyPermit,
  fieldPatch,
  groupPeople,
  groupPermits,
  isOnList,
  monthGrid,
  moved,
  parseTab,
  permitBody,
  permitBulk,
  permitDate,
  permitDraft,
  permitRows,
  permitUndo,
  pickDay,
  rangeWords,
  releasesToRequest,
  releaseUndo,
  restoredOrder,
  shootDates,
  shortDay,
  shotsMissingPermit,
  shotsSummary,
  shotsWithOwnDates,
  shownLists,
  todayIn,
  undoneLines,
  unsignedReleases,
  withLines,
} from './preparation.ts';
import type { ChecklistRow, Permit, ProjectPerson, Shot } from './types.ts';

const permit = (id: string, over: Partial<Permit> = {}): Permit => ({
  id,
  updated_at: '2030-01-01T00:00:00Z',
  entity: id,
  scope: null,
  kind: 'place',
  contact: null,
  status: 'not_requested',
  requested_on: null,
  on_date: null,
  notes: null,
  ...over,
});
const shot = (code: string, permits: string[] = [], over: Partial<Shot> = {}): Shot =>
  ({
    code,
    permits,
    reality: { status: 'safe', note: null, checked_on: null },
    window: null,
    ...over,
  }) as Shot;
const person = (id: string, over: Partial<ProjectPerson> = {}): ProjectPerson => ({
  id,
  name: id,
  role: 'character',
  planned: true,
  contact: null,
  notes: null,
  image_release: 'not_requested',
  workspace_level: false,
  shots: [],
  ...over,
});

test('the tab of a link: unknown or missing is the permits', () => {
  assert.equal(parseTab(null), 'permits');
  assert.equal(parseTab('nope'), 'permits');
  assert.equal(parseTab('lists'), 'lists');
});

test('permits fall in three groups, denied first, counting distinct shots', () => {
  const rows = permitRows(
    [
      permit('a'),
      permit('b'),
      permit('c', { status: 'requested' }),
      permit('d', { status: 'granted' }),
      permit('e', { status: 'denied' }),
      permit('f', { status: 'not_needed' }),
    ],
    [shot('1.1', ['a', 'b']), shot('1.2', ['a'])],
  );
  assert.deepEqual(rows[0]?.shots, ['1.1', '1.2']);
  const groups = groupPermits(rows);
  assert.deepEqual(
    groups.map((g) => [g.key, g.rows.map((r) => r.id), g.shots]),
    [
      ['unrequested', ['a', 'b'], 2],
      ['waiting', ['c'], 0],
      ['resolved', ['e', 'd', 'f'], 0],
    ],
  );
  assert.deepEqual(groupPermits([]), []);
});

test('shots that need a permit and have none', () => {
  const needs = { reality: { status: 'permit' as const, note: null, checked_on: null } };
  assert.deepEqual(
    shotsMissingPermit([shot('1.1', [], needs), shot('1.2', ['a'], needs), shot('1.3')]),
    ['1.1'],
  );
});

test('the date of a row follows its status', () => {
  const dates = { requested_on: '2030-01-02', on_date: '2030-01-09' };
  assert.deepEqual(permitDate(permit('a', { status: 'requested', ...dates })), {
    key: 'requestedOn',
    day: '2030-01-02',
  });
  assert.deepEqual(permitDate(permit('a', { status: 'granted', ...dates })), {
    key: 'onDate',
    day: '2030-01-09',
  });
  assert.equal(permitDate(permit('a', dates)), null);
});

test('bulk sends only the status; undo restores it and always says requested_on', () => {
  const before = [
    permit('a'),
    permit('b', { status: 'granted', requested_on: '2030-01-02' }),
    permit('c', { status: 'requested' }),
  ];
  const items = permitBulk(before, 'requested');
  assert.deepEqual(items, [
    { id: 'a', status: 'requested' },
    { id: 'b', status: 'requested' },
  ]);
  const undo = permitUndo(before, items);
  assert.deepEqual(undo, [
    { id: 'a', status: 'not_requested', requested_on: null },
    { id: 'b', status: 'granted', requested_on: '2030-01-02' },
  ]);
  // an absent key would let the server stamp today again
  assert.match(JSON.stringify(undo[0]), /"requested_on":null/);
});

test('releases: only people on camera of this project, never asked; undo puts them back', () => {
  const people = [
    person('a'),
    person('b', { image_release: 'granted' }),
    person('c', { workspace_level: true }),
    person('d', { role: 'crew' }),
    person('e', { image_release: 'requested' }),
    person('f', { image_release: 'not_needed' }),
    person('g', { image_release: 'denied' }),
  ];
  const items = releasesToRequest(people);
  assert.deepEqual(items, [{ id: 'a', image_release: 'requested' }]);
  assert.deepEqual(releaseUndo(people, items), [{ id: 'a', image_release: 'not_requested' }]);
  assert.equal(unsignedReleases(people), 4); // a, c, e, g
});

test('people by what they do', () => {
  const groups = groupPeople([
    person('a', { role: 'client' }),
    person('b', { role: 'crew' }),
    person('c'),
    person('d', { role: 'guide' }),
    person('e', { role: 'contact' }),
  ]);
  assert.deepEqual(
    groups.map((g) => [g.key, g.people.map((p) => p.id)]),
    [
      ['camera', ['c']],
      ['crew', ['b']],
      ['contacts', ['a', 'd', 'e']],
    ],
  );
});

test('the shots column', () => {
  assert.deepEqual(shotsSummary([], 9), { kind: 'none' });
  assert.deepEqual(shotsSummary(['1.1', '1.2'], 2), { kind: 'all' });
  assert.deepEqual(shotsSummary(['1.1'], 1), { kind: 'codes', codes: ['1.1'] });
  assert.deepEqual(shotsSummary(['1', '2', '3', '4', '5', '6', '7'], 9), { kind: 'count', n: 7 });
});

test('lists: a photo project has no sounds, counters only what is shown', () => {
  const line = (id: string, list: string, done: boolean): ChecklistRow => ({
    id,
    list,
    done,
    text: id,
    order: 0,
  });
  const rows = [
    line('a', 'before_leaving', false),
    line('b', 'before_leaving', true),
    line('c', 'sounds', false),
    line('d', 'permits', false),
  ];
  assert.deepEqual(shownLists('photo'), ['before_leaving']);
  assert.equal(undoneLines(rows, 'video'), 2);
  assert.equal(undoneLines(rows, 'photo'), 1);
});

test('reordering and restoring an order', () => {
  assert.deepEqual(moved(['a', 'b', 'c'], 0, 2), ['b', 'c', 'a']);
  assert.deepEqual(moved(['a', 'b'], 0, -1), ['a', 'b']);
  assert.deepEqual(restoredOrder(['a', 'b', 'c'], 'b', 'z'), ['a', 'z', 'c']);
});

test("today is the project's, not the machine's", () => {
  const now = new Date('2030-03-01T23:30:00Z');
  assert.equal(todayIn('UTC', now), '2030-03-01');
  assert.equal(todayIn('Europe/Madrid', now), '2030-03-02');
  assert.equal(todayIn('America/New_York', now), '2030-03-01');
  assert.equal(todayIn('Not/AZone', now), '2030-03-01');
});

test('dates: one end is a single day, and the countdown across a clock change', () => {
  assert.equal(shootDates(null, undefined), null);
  assert.deepEqual(shootDates(null, '2030-01-05'), { from: '2030-01-05', to: '2030-01-05' });
  const dates = { from: '2030-04-05', to: '2030-04-07' };
  assert.deepEqual(countdown(dates, '2030-03-28'), { kind: 'before', days: 8 });
  assert.deepEqual(countdown(dates, '2030-04-05'), { kind: 'today' });
  assert.deepEqual(countdown(dates, '2030-04-07'), { kind: 'during', day: 3 });
  assert.deepEqual(countdown(dates, '2030-04-08'), { kind: 'after', days: 1 });
});

test('date words', () => {
  const range = { from: '2030-01-18', to: '2030-01-20' };
  assert.deepEqual(rangeWords('es', range, '2029-12-31'), {
    from: 'viernes 18',
    to: 'domingo 20 de enero',
  });
  assert.deepEqual(rangeWords('en', range, '2030-01-01'), {
    from: 'Friday 18',
    to: 'Sunday 20 January',
  });
  assert.deepEqual(rangeWords('es', { from: '2030-01-31', to: '2030-02-01' }, '2030-01-01'), {
    from: 'jueves 31 de enero',
    to: 'viernes 1 de febrero',
  });
  assert.equal(
    rangeWords('es', { from: '2035-01-05', to: '2035-01-05' }, '2030-01-01').from,
    'viernes 5 de enero de 2035',
  );
  assert.equal(shortDay('es', '2030-12-28'), '28 dic');
});

test('shots with their own dates', () => {
  assert.deepEqual(
    shotsWithOwnDates([
      shot('1.1', [], { window: { dates: ['2030-01-02'] } }),
      shot('1.2', [], { window: { light: ['golden'] } }),
      shot('1.3'),
    ]),
    ['1.1'],
  );
});

test('picking days: one, then the range, then again', () => {
  assert.deepEqual(pickDay(null, '2030-01-05'), { from: '2030-01-05', to: '2030-01-05' });
  const single = { from: '2030-01-05', to: '2030-01-05' };
  assert.deepEqual(pickDay(single, '2030-01-07'), { from: '2030-01-05', to: '2030-01-07' });
  assert.deepEqual(pickDay(single, '2030-01-02'), { from: '2030-01-02', to: '2030-01-02' });
  assert.deepEqual(pickDay({ from: '2030-01-05', to: '2030-01-07' }, '2030-01-09'), {
    from: '2030-01-09',
    to: '2030-01-09',
  });
});

test('the month grid starts on Monday', () => {
  const weeks = monthGrid('2030-02-10');
  assert.equal(weeks[0]?.indexOf('2030-02-01'), 4); // a Friday
  assert.equal(weeks.flat().filter(Boolean).length, 28);
  assert.ok(weeks.every((w) => w.length === 7));
  assert.equal(addMonths('2030-12-31', 1), '2031-01-01');
});

test('a sheet patches one field: empty text clears, a name cannot be empty', () => {
  const row = { ...emptyPermit(), id: 'p', entity: 'Harbour', contact: 'x@example.com' };
  const base = permitDraft(row);
  assert.deepEqual(fieldPatch('contact', { ...base, contact: '  ' }, base), { contact: null });
  assert.deepEqual(fieldPatch('scope', { ...base, scope: ' quay ' }, base), { scope: 'quay' });
  assert.deepEqual(fieldPatch('shots', { ...base, shots: ['1.1'] }, base), { shots: ['1.1'] });
  assert.deepEqual(fieldPatch('contact', base, base), {});
  assert.equal(fieldPatch('entity', { ...base, entity: ' ' }, base), null);
});

test('a new permit sends no empty dates', () => {
  const body = permitBody({ ...permitDraft(emptyPermit(['1.1'])), entity: ' Harbour ' });
  assert.equal(body.entity, 'Harbour');
  assert.deepEqual(body.shots, ['1.1']);
  assert.ok(!('requested_on' in body) && !('on_date' in body));
});

test('a line just made is on the list at once, and one that was there is not repeated', () => {
  const a = { id: 'a' };
  const b = { id: 'b' };
  assert.deepEqual(withLines([a], [b]), [a, b]);
  assert.deepEqual(withLines([a, b], [{ id: 'b' }]), [a, b]);
});

test('a line is on the list whatever its case, but only on its own list', () => {
  const rows = [{ list: 'before_leaving', text: 'Cargar baterías' }] as const;
  assert.equal(isOnList(rows, 'before_leaving', ' cargar BATERÍAS '), true);
  assert.equal(isOnList(rows, 'before_leaving', 'Cargar'), false);
  assert.equal(isOnList(rows, 'sounds', 'Cargar baterías'), false);
});
