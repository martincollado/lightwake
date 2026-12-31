// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  addGear,
  addPermit,
  type BulkApi,
  ChangedMeanwhile,
  putSite,
  readUntil,
  setReality,
  setShootStatus,
} from './bulk.ts';
import { groupBySite } from './shotGroups.ts';
import type { ProjectDoc, Shot, ShotPatch } from './types.ts';

const shot = (code: string, over: Partial<Shot> = {}) =>
  ({
    code,
    updated_at: 'r1',
    group: null,
    locations: [],
    permits: [],
    shoot_status: 'pending',
    reality: { status: 'to_check', note: `note ${code}`, checked_on: null },
    ...over,
  }) as unknown as Shot;

/** A project in memory: each write of the batch moves the revision of the shots it names. */
function fake(shots: Shot[]) {
  const writes: ShotPatch[][] = [];
  const calls: string[] = [];
  let revision = 1;
  const doc = { shots, permits: [{ entity: 'Port' }, { entity: 'Town' }] } as unknown as ProjectDoc;
  const api: BulkApi = {
    project: async () => structuredClone(doc),
    putShots: async (_, patches) => {
      writes.push(patches);
      revision += 1;
      for (const { code, expected_updated_at: _e, ...patch } of patches) {
        const target = doc.shots.find((s) => s.code === code);
        if (target) Object.assign(target, patch, { updated_at: `r${revision}` });
      }
    },
    putShotsPlace: async (_, body) => {
      calls.push(`place ${body.codes.join(',')}`);
      return { previous: [{ code: '1.1', links: [] }], current: [] } as never;
    },
    setShotLocations: async () => {
      calls.push('unplace');
      return { changed: ['1.1'], dropped: [], kept: [] };
    },
    addShotsGear: async () => ({ added: [{ code: '1.1', item_ids: ['cam'] }] }),
    removeShotsGear: async (_, items) => {
      calls.push(`remove ${JSON.stringify(items)}`);
    },
  };
  return { api, doc, writes, calls };
}

const all = (doc: ProjectDoc) => structuredClone(doc.shots);

test('reality sends only reality, each note kept, and only to the shots that change', async () => {
  const safe = { status: 'safe' as const, note: null, checked_on: '2026-01-02' };
  const { api, doc, writes } = fake([shot('1.1'), shot('1.2', { reality: safe })]);
  const done = await setReality(api, 'p', all(doc), 'safe', '2027-03-04');
  assert.equal(done?.count, 1);
  assert.deepEqual(writes[0], [
    {
      code: '1.1',
      reality: { status: 'safe', note: 'note 1.1', checked_on: '2027-03-04' },
      expected_updated_at: 'r1',
    },
  ]);
  await done?.undo();
  assert.deepEqual(writes[1]?.[0]?.reality, {
    status: 'to_check',
    note: 'note 1.1',
    checked_on: null,
  });
  assert.equal(writes[1]?.[0]?.expected_updated_at, 'r2');
});

test('nothing is written when a shot changed or is gone', async () => {
  const { api, doc, writes, calls } = fake([shot('1.1'), shot('1.2')]);
  const seen = all(doc);
  (doc.shots[1] as Shot).updated_at = 'r9';
  await assert.rejects(setShootStatus(api, 'p', seen, 'shot'), ChangedMeanwhile);
  await assert.rejects(putSite(api, 'p', seen, { role: 'primary' }), ChangedMeanwhile);
  await assert.rejects(addGear(api, 'p', seen, ['cam']), ChangedMeanwhile);
  doc.shots.pop();
  await assert.rejects(setReality(api, 'p', seen, 'safe', 'd'), ChangedMeanwhile);
  assert.deepEqual([writes, calls], [[], []]);
});

test('a permit is added to what the shot has, and its undo refuses a later change', async () => {
  const { api, doc, writes } = fake([shot('1.1', { permits: ['Town'] })]);
  const done = await addPermit(api, 'p', all(doc), 'Port');
  assert.deepEqual(writes[0]?.[0]?.permits, ['Town', 'Port']);
  (doc.shots[0] as Shot).permits = ['Port'];
  await assert.rejects(done?.undo() as Promise<unknown>, ChangedMeanwhile);
  assert.equal(writes.length, 1);
});

test('a shot that already has the value is no change', async () => {
  const { api, doc, writes } = fake([shot('1.1', { permits: ['Port'] })]);
  assert.equal(await addPermit(api, 'p', all(doc), 'Port'), null);
  assert.equal(await setShootStatus(api, 'p', all(doc), 'pending'), null);
  assert.equal(writes.length, 0);
});

test('gear is undone by taking off only what was added', async () => {
  const { api, doc, calls } = fake([shot('1.1'), shot('1.2')]);
  const done = await addGear(api, 'p', all(doc), ['cam']);
  assert.equal(done?.count, 1);
  await done?.undo();
  assert.deepEqual(calls, ['remove [{"code":"1.1","item_ids":["cam"]}]']);
});

test('shots without a site are grouped by their place, then the rest together', () => {
  const groups = groupBySite([
    shot('1.1', { locations: ['Pier'] }),
    shot('1.2', { group: 'Harbour' }),
    shot('1.3'),
    shot('1.4', { group: 'Harbour' }),
    shot('1.5', { locations: ['Pier', 'Cove'] }),
  ]);
  assert.deepEqual(
    groups.map((g) => [g.kind, g.label, g.shots.map((s) => s.code), g.sites]),
    [
      ['unsited', 'Harbour', ['1.2', '1.4'], 0],
      ['unsited', null, ['1.3'], 0],
      ['sited', null, ['1.1', '1.5'], 1],
    ],
  );
});

test('undoing a site takes back the copy that call made', async () => {
  const links = [{ code: '1.1', links: [] }];
  for (const created of [true, false]) {
    const { api, doc } = fake([shot('1.1')]);
    const sent: unknown[] = [];
    api.putShotsPlace = async () =>
      ({ id: 'loc', created, previous: links, current: links }) as never;
    api.setShotLocations = async (_, body) => {
      sent.push(body);
      const kept = created ? [] : [{ location_id: 'loc', reason: 'linked' as const }];
      return { changed: ['1.1'], dropped: [], kept };
    };
    const done = await putSite(api, 'p', all(doc), { role: 'primary' });
    assert.equal((await done?.undo())?.kept, !created);
    assert.deepEqual(sent, [
      { items: links, expected: links, ...(created ? { drop: ['loc'] } : {}) },
    ]);
  }
});

test('the list is read again until it shows the write', async () => {
  const { api, doc } = fake([shot('1.1')]);
  const before = structuredClone(doc);
  const done = await setShootStatus(api, 'p', all(doc), 'shot');
  const reads = [before, before, structuredClone(doc)];
  let calls = 0;
  const got = await readUntil(
    async () => reads[calls++] as ProjectDoc,
    done?.shows,
    async () => {},
  );
  assert.equal(calls, 3);
  assert.equal(got.shots[0]?.shoot_status, 'shot');
});
