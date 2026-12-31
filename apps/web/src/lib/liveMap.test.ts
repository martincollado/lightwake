// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  affects,
  areaAffected,
  createCoalescer,
  isOthers,
  LIVE_KINDS,
  type LiveArea,
  PAGE_KINDS,
  pickRefreshers,
  raisesPill,
} from './liveMap.ts';
import { FakeClock } from './liveTestKit.ts';
import { NAV_GROUPS } from './nav.ts';

test('every page the nav has declares what it shows', () => {
  for (const group of NAV_GROUPS) {
    for (const item of group.items) assert.ok(item.key in PAGE_KINDS, item.key);
  }
});

test('only known kinds appear in the map', () => {
  for (const kinds of Object.values(PAGE_KINDS)) {
    for (const kind of kinds) assert.ok((LIVE_KINDS as readonly string[]).includes(kind), kind);
  }
});

test('a page reacts to the kinds it shows and ignores the rest', () => {
  assert.equal(affects('permits', 'permits'), true);
  assert.equal(affects('permits', 'music'), false);
  assert.equal(affects('sound', 'music'), true);
  assert.equal(affects('spend', 'generations'), true);
  assert.equal(affects('spend', 'shots'), false);
  assert.equal(affects('settings', 'shots'), false);
  assert.equal(affects(undefined, 'shots'), false);
});

test('a restore or a project change touches every project page', () => {
  for (const page of [
    'montage',
    'shots',
    'sites',
    'day',
    'sound',
    'texts',
    'permits',
    'export',
    'spend',
  ] as const) {
    assert.equal(affects(page, 'snapshots'), true, page);
    assert.equal(affects(page, 'project'), true, page);
  }
});

test('the pill is for what OTHERS did', () => {
  assert.equal(isOthers({ kind: 'shots', by: 'u1', via: 'web' }, 'u1'), false); // my own edit
  assert.equal(isOthers({ kind: 'shots', by: 'u2', via: 'web' }, 'u1'), true);
  assert.equal(isOthers({ kind: 'shots', by: 'u1', via: 'mcp' }, 'u1'), true); // Claude on my account
  assert.equal(isOthers({ kind: 'exports', by: 'system', via: 'system' }, 'u1'), true); // the worker
});

test('areas map the kinds an island refetches for', () => {
  assert.equal(areaAffected('canvas', 'canvas'), true);
  assert.equal(areaAffected('canvas', 'exports'), false);
  assert.equal(areaAffected('shot', 'gear'), true);
  assert.equal(areaAffected('studio', 'cues'), true);
});

test('a burst of events refreshes each area once', () => {
  const clock = new FakeClock();
  const runs: LiveArea[][] = [];
  const c = createCoalescer((areas) => runs.push([...areas].sort()), 300, {
    set: (fn, ms) => clock.setTimeout(fn, ms),
    clear: (h) => clock.clearTimeout(h),
  });
  for (let n = 0; n < 50; n += 1) c.add('shots', ['canvas', 'shot']);
  c.add('exports', ['canvas', 'shot']); // touches neither island
  assert.deepEqual(runs, []);
  clock.advance(300);
  assert.deepEqual(runs, [['canvas', 'shot']]);
  c.add('cues', ['canvas', 'studio']);
  clock.advance(300);
  assert.deepEqual(runs[1], ['studio']);
});

const table = { areas: ['shotsTable'] as LiveArea[], name: 'table' };
const map = { areas: ['sitesMap'] as LiveArea[], name: 'map' };

test('the shots table and the sites map answer to what their pages show', () => {
  // everything the shots page shows except the project itself is the table's
  for (const kind of PAGE_KINDS.shots.filter((k) => k !== 'project'))
    assert.equal(areaAffected('shotsTable', kind), true, kind);
  assert.equal(areaAffected('shotsTable', 'project'), false);
  // and the sites page's, the map's
  for (const kind of PAGE_KINDS.sites.filter((k) => k !== 'project'))
    assert.equal(areaAffected('sitesMap', kind), true, kind);
  assert.equal(areaAffected('sitesMap', 'project'), false);
});

test('«Actualizar» refetches in place only what an island shows, and reloads otherwise', () => {
  // a table that covers the changed kinds: only the table refetches
  assert.deepEqual(pickRefreshers(['frames', 'gear'], [table, map]), [table]);
  // a kind both show (the map counts shots per site): both refetch
  assert.deepEqual(pickRefreshers(['shots'], [table, map]), [table, map]);
  // the project itself (title, dates) lives in the server-rendered header: reload
  assert.equal(pickRefreshers(['shots', 'project'], [table, map]), null);
  // a page with no island that can refetch (permits, the day plan): reload
  assert.equal(pickRefreshers(['permits'], []), null);
  // a kind no registered island shows: reload
  assert.equal(pickRefreshers(['music'], [table]), null);
});

test('after a gap nobody knows what changed, so every island refetches', () => {
  assert.deepEqual(pickRefreshers([], [table, map]), [table, map]);
  assert.equal(pickRefreshers([], []), null);
});

test('comment threads and the bell refresh on their own events', () => {
  assert.ok(areaAffected('comments', 'comments'));
  assert.ok(areaAffected('comments', 'shots'), 'a deleted shot archives its threads');
  assert.ok(areaAffected('findings', 'permits'), 'a permit asked for clears its notice');
  assert.ok(!areaAffected('findings', 'canvas'));
  assert.ok(areaAffected('notifications', 'notification'));
  assert.ok(!areaAffected('notifications', 'canvas'));
  assert.ok(affects('summary', 'comments'));
  assert.ok(!affects('summary', 'notification'), 'the bell is not a page change');
});

test('the canvas raises no pill for what it already redraws, other pages still ask', () => {
  // the board refetches shots, notes and the canvas itself on every event: nothing to ask for
  for (const kind of ['shots', 'canvas', 'parts', 'locations', 'brief'])
    assert.equal(raisesPill('canvas', kind), false, kind);
  // a row the page lists but the board does not redraw still asks
  assert.equal(affects('canvas', 'gear'), true);
  assert.equal(raisesPill('canvas', 'gear'), true);
  // the shots table is server-rendered around its island: the pill stays
  assert.equal(raisesPill('shots', 'shots'), true);
  assert.equal(raisesPill('canvas', 'exports'), false);
  assert.equal(raisesPill(undefined, 'shots'), false);
});
