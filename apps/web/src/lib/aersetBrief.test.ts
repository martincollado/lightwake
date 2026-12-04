// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { aersetBriefUrl, briefNote, isBriefCode, parseBrief, redeemBrief } from './aersetBrief.ts';

const CODE = 'a'.repeat(43);
const raw = {
  source: 'aerset',
  title: '  Rodaje   en la bahía ',
  place: { name: 'Bahía de Santander', lat: 43.4623, lon: -3.81 },
  date: '2026-12-20',
  is_night: false,
  window: { start: '10:00', end: '12:00' },
  max_height_m: 120,
  drones: [{ brand: 'DJI', model: 'Mini 4 Pro' }],
  restrictions: [
    { title: 'Autorización AESA', authority: 'AESA', status: 'REQUIRED', deadline: '2026-12-10' },
  ],
  checked_at: '2026-12-04T10:00:00+00:00',
  disclaimer: 'Orientativo.',
  client: 'Ayuntamiento X',
  crew: ['Ana'],
};

test('a code is 43 url-safe characters and nothing else', () => {
  assert.equal(isBriefCode(CODE), true);
  assert.equal(isBriefCode('short'), false);
  assert.equal(isBriefCode(`${CODE}/..`), false);
  assert.equal(isBriefCode(undefined), false);
});

test('the brief keeps the allow-list and drops everything else', () => {
  const b = parseBrief(raw);
  assert.ok(b);
  assert.equal(b.title, 'Rodaje en la bahía');
  assert.deepEqual(b.place, { name: 'Bahía de Santander', lat: 43.4623, lon: -3.81 });
  assert.equal(b.date, '2026-12-20');
  assert.deepEqual(b.drones, ['DJI Mini 4 Pro']);
  assert.equal(b.restrictions[0]?.deadline, '2026-12-10');
  assert.equal(JSON.stringify(b).includes('Ayuntamiento'), false);
  assert.equal(JSON.stringify(b).includes('Ana'), false);
});

test('what is not a brief, or is malformed, is refused or blanked', () => {
  assert.equal(parseBrief(null), null);
  assert.equal(parseBrief({ ...raw, source: 'other' }), null);
  assert.equal(parseBrief({ ...raw, title: '  ' }), null);
  const b = parseBrief({ ...raw, date: '20/12/2026', place: { name: 'X', lat: 999, lon: 1 } });
  assert.equal(b?.date, null);
  assert.deepEqual(b?.place, { name: 'X', lat: null, lon: null });
});

test('redeeming: 404 is gone, a failure is unavailable, a good answer is the brief', async () => {
  const answer = (status: number, body: unknown = {}) =>
    (async () => new Response(JSON.stringify(body), { status })) as unknown as typeof fetch;
  assert.deepEqual(await redeemBrief(CODE, 'https://x', answer(404)), { kind: 'gone' });
  assert.deepEqual(await redeemBrief(CODE, 'https://x', answer(502)), { kind: 'unavailable' });
  assert.deepEqual(await redeemBrief('nope', 'https://x', answer(200, raw)), { kind: 'gone' });
  const ok = await redeemBrief(CODE, 'https://x', answer(200, raw));
  assert.equal(ok.kind, 'ok');
  const boom = (async () => {
    throw new Error('down');
  }) as unknown as typeof fetch;
  assert.deepEqual(await redeemBrief(CODE, 'https://x', boom), { kind: 'unavailable' });
});

test('the note says whose advice it is and when, and lists the restrictions', () => {
  const b = parseBrief(raw);
  assert.ok(b);
  const note = briefNote(b, { source: 'Según Aerset', night: 'Vuelo nocturno' });
  assert.match(note, /^Según Aerset \(2026-12-04\)/);
  assert.match(note, /- Autorización AESA · AESA · REQUIRED · 2026-12-10/);
  assert.match(note, /10:00–12:00/);
  assert.match(note, /120 m/);
  assert.match(note, /DJI Mini 4 Pro/);
  assert.match(note, /Orientativo\./);
});

test('the Aerset address is https, or plain http only inside the machine or the cluster', () => {
  const was = process.env.AERSET_BRIEF_URL;
  const check = (value: string | undefined) => {
    if (value === undefined) delete process.env.AERSET_BRIEF_URL;
    else process.env.AERSET_BRIEF_URL = value;
    return aersetBriefUrl();
  };
  try {
    assert.equal(check(undefined), null);
    assert.equal(check('https://api.aerset.app/'), 'https://api.aerset.app');
    assert.equal(check('http://api.aerset.app'), null);
    assert.equal(
      check('http://aerset-api-svc.aerset-stg.svc.cluster.local'),
      'http://aerset-api-svc.aerset-stg.svc.cluster.local',
    );
    assert.equal(check('http://localhost:8000'), 'http://localhost:8000');
    assert.equal(check('ftp://x'), null);
    assert.equal(check('not a url'), null);
  } finally {
    if (was === undefined) delete process.env.AERSET_BRIEF_URL;
    else process.env.AERSET_BRIEF_URL = was;
  }
});
