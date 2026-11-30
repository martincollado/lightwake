// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createApi } from './api.ts';
import {
  activeLineIndex,
  type CueMark,
  createStudioApi,
  formatClip,
  formatTc,
  frameUrl,
  layoutTake,
  localizeWarning,
  miniWindow,
  parseTc,
  punchFromSearch,
  punchOverlaps,
  punchSegments,
  punchWindow,
  type StudioTake,
  shotAt,
  slotOffsetS,
  spanRect,
  type TimedShot,
  takeFraction,
  toggleMark,
  tramoFractions,
  wordGaps,
} from './studio-api.ts';
import {
  DEFAULT_PREFS,
  detectOnsets,
  deviceKey,
  latencyFor,
  loadPrefs,
  makeBurst,
  median,
  meterFraction,
  referenceSignal,
  savePrefs,
  withLatency,
} from './studio-prefs.ts';

interface Call {
  url: string;
  method: string;
  body: string | undefined;
}

function mock(reply: unknown = { ok: true }) {
  const calls: Call[] = [];
  const fetchFn = (async (url: string, init?: RequestInit) => {
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body as string | undefined });
    return new Response(JSON.stringify(reply), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    });
  }) as unknown as typeof fetch;
  const api = createApi({ base: 'http://api', fetch: fetchFn });
  return { calls, studio: createStudioApi(api) };
}

test('the client hits the contract routes with the right methods and bodies', async () => {
  const { calls, studio } = mock();
  await studio.view('my-film');
  await studio.split('my-film', 'V7', 120);
  await studio.mergeNext('my-film', 'V7.1');
  await studio.patchCue('my-film', 'V7.2', { tc_in_s: 171.6, speaker: null });
  await studio.requestRetake('my-film', 'V7.2', 'tk1', 'más bajo');
  await studio.choose('my-film', 'V7.2', 'tk1');
  await studio.patchTake('my-film', 'tk1', { note: 'bien' });
  await studio.keepHere('my-film', 'tk1');
  await studio.putVision('my-film', 'texto');
  await studio.history('my-film', 5);
  assert.deepEqual(
    calls.map((c) => `${c.method} ${c.url.replace('http://api/v1/projects/my-film/studio', '')}`),
    [
      'GET ',
      'POST /blocks/V7/split',
      'POST /cues/V7.1/merge-next',
      'PATCH /cues/V7.2',
      'POST /cues/V7.2/retake',
      'PUT /cues/V7.2/chosen',
      'PATCH /takes/tk1',
      'POST /takes/tk1/keep-here',
      'PUT /vision',
      'GET /history?limit=5',
    ],
  );
  assert.deepEqual(JSON.parse(calls[1]?.body ?? ''), { position: 120 });
  assert.deepEqual(JSON.parse(calls[3]?.body ?? ''), { tc_in_s: 171.6, speaker: null });
  assert.deepEqual(JSON.parse(calls[4]?.body ?? ''), { take_id: 'tk1', text: 'más bajo' });
  assert.deepEqual(JSON.parse(calls[8]?.body ?? ''), { body_md: 'texto' });
});

test('addTake posts the recorded take body to the cue', async () => {
  const { calls, studio } = mock();
  await studio.addTake('p', 'V7.2', {
    asset_id: 'a1',
    voice: 'Martin',
    duration_s: 12.5,
    slot_offset_s: -0.7,
    capture: null,
  });
  assert.equal(calls[0]?.url, 'http://api/v1/projects/p/studio/cues/V7.2/takes');
  assert.equal(JSON.parse(calls[0]?.body ?? '').slot_offset_s, -0.7);
});

test('formatTc and parseTc round trip', () => {
  assert.equal(formatTc(171.6), '02:51,6');
  assert.equal(formatTc(181.4, 'en'), '03:01.4');
  assert.equal(formatTc(null), '—');
  assert.equal(parseTc('02:51,6'), 171.6);
  assert.equal(parseTc('171.6'), 171.6);
  assert.equal(parseTc('1:01:01'), 3661);
  assert.equal(parseTc('abc'), null);
  assert.equal(parseTc(''), null);
});

test('formatClip', () => {
  assert.equal(formatClip(10.24), '0:10,2');
  assert.equal(formatClip(75.0, 'en'), '1:15.0');
});

test('slot offset is the recording start minus latency minus the hole start', () => {
  assert.equal(slotOffsetS({ projectStartS: 166.6, latencyS: 0.038, holeStartS: 160 }), 6.562);
  assert.equal(slotOffsetS({ projectStartS: 100, latencyS: 0, holeStartS: 102 }), -2);
});

test('layoutTake wraps at the limit and puts marks after their word', () => {
  const text =
    'Y buscaré la voz del uno, la mano del otro, y hallaré vacío en el templo, vacío en la plaza';
  const marks: CueMark[] = [
    { pos: 1000 + text.indexOf('templo,') + 'templo,'.length, kind: 'pause' },
    { pos: 1000 + text.indexOf('plaza') + 'plaza'.length, kind: 'long_pause' },
  ];
  const lines = layoutTake(text, marks, 1000, 40);
  assert.ok(lines.every((l) => l.chars <= 40));
  const flat = lines.flatMap((l) => l.parts);
  const kinds = flat.filter((p) => p.kind === 'mark').map((p) => (p.kind === 'mark' ? p.mark : ''));
  assert.deepEqual(kinds, ['pause', 'long_pause']);
  const rebuilt = lines
    .map((l) => l.parts.map((p) => (p.kind === 'text' ? p.text : '')).join(''))
    .join(' ');
  assert.equal(rebuilt, text);
});

test('layoutTake turns […] cuts into cut parts', () => {
  const lines = layoutTake('uno […] dos', [], 0);
  assert.deepEqual(
    lines[0]?.parts.map((p) => p.kind),
    ['text', 'cut', 'text'],
  );
});

test('activeLineIndex follows the progress by characters', () => {
  const lines = layoutTake('aaaa bbbb cccc dddd', [], 0, 9);
  assert.equal(lines.length, 2);
  assert.equal(activeLineIndex(lines, 0), 0);
  assert.equal(activeLineIndex(lines, 0.4), 0);
  assert.equal(activeLineIndex(lines, 0.9), 1);
  assert.equal(activeLineIndex(lines, 5), 1);
  assert.equal(activeLineIndex([], 0.5), -1);
});

test('takeFraction clamps to the take', () => {
  assert.equal(takeFraction(100, 110, 120), 0);
  assert.equal(takeFraction(115, 110, 120), 0.5);
  assert.equal(takeFraction(200, 110, 120), 1);
  assert.equal(takeFraction(5, 10, 10), 0);
});

test('wordGaps gives block offsets at the end of each word', () => {
  assert.deepEqual(wordGaps('hola mundo', 50), [
    { word: 'hola', endPos: 54 },
    { word: 'mundo', endPos: 60 },
  ]);
});

test('toggleMark adds, replaces and removes', () => {
  const one = toggleMark([], 10, 'pause');
  assert.deepEqual(one, [{ pos: 10, kind: 'pause' }]);
  const two = toggleMark(one, 10, 'long_pause');
  assert.deepEqual(two, [{ pos: 10, kind: 'long_pause' }]);
  assert.deepEqual(toggleMark(two, 10, 'long_pause'), []);
});

test('prefs persist per device pair and survive a broken store', () => {
  const store = new Map<string, string>();
  const storage = {
    getItem: (k: string) => store.get(k) ?? null,
    setItem: (k: string, v: string) => void store.set(k, v),
  };
  const prefs = withLatency(DEFAULT_PREFS, 'mic1', null, {
    seconds: 0.038,
    method: 'clap',
    at: '2026-11-23T18:42:00Z',
    samples: [0.044, 0.032],
  });
  savePrefs(storage, prefs);
  const back = loadPrefs(storage);
  assert.equal(latencyFor(back, 'mic1', null)?.seconds, 0.038);
  assert.equal(latencyFor(back, 'mic2', null), null);
  assert.equal(deviceKey('a', 'b'), 'a|b');
  assert.deepEqual(loadPrefs({ getItem: () => '{broken', setItem: () => {} }), DEFAULT_PREFS);
  assert.deepEqual(loadPrefs(null), DEFAULT_PREFS);
});

test('median and meterFraction', () => {
  assert.equal(median([3, 1, 2]), 2);
  assert.equal(median([1, 2, 3, 4]), 2.5);
  assert.ok(Number.isNaN(median([])));
  assert.equal(meterFraction(-60), 0);
  assert.equal(meterFraction(0), 1);
  assert.equal(meterFraction(-30), 0.5);
});

test('detectOnsets finds claps and ignores the ringing after them', () => {
  const sr = 1000;
  const samples = new Float32Array(4000);
  for (const at of [500, 1500, 2500]) {
    for (let i = 0; i < 50; i++) samples[at + i] = 0.8 * (1 - i / 50);
  }
  const onsets = detectOnsets(samples, sr, { thresholdDb: -20, minGapS: 0.4 });
  assert.deepEqual(onsets, [0.5, 1.5, 2.5]);
});

test('the reference signal puts the burst where asked', () => {
  const sr = 1000;
  const burst = makeBurst(sr, 0.05);
  const ref = referenceSignal(burst, sr, 1, 0.2);
  assert.equal(ref.length, 1000);
  assert.equal(ref[199], 0);
  assert.ok(ref.slice(200, 250).some((v) => v !== 0));
});

test('frameUrl asks the server for a width', () => {
  assert.equal(frameUrl('a/b', 640), '/api/v1/assets/a%2Fb?w=640');
});

test('shotAt finds the shot, and the nearest one outside every shot', () => {
  const shot = (code: string, a: number, b: number): TimedShot => ({
    code,
    start_s: a,
    end_s: b,
    place: null,
    frame_asset_id: null,
  });
  const shots = [shot('1.1', 10, 20), shot('1.2', 20, 30), shot('2.1', 50, 60)];
  assert.equal(shotAt(shots, 15)?.code, '1.1');
  assert.equal(shotAt(shots, 20)?.code, '1.2');
  assert.equal(shotAt(shots, 5)?.code, '1.1');
  assert.equal(shotAt(shots, 44)?.code, '2.1');
  assert.equal(shotAt(shots, 33)?.code, '1.2');
  assert.equal(shotAt([], 1), null);
});

test('tramo fractions and span rectangles', () => {
  const f = tramoFractions({ startS: 100, tcIn: 105, tcOut: 115, endS: 120 }, 110);
  assert.deepEqual(f, { enter: 0.25, exit: 0.75, now: 0.5 });
  assert.equal(tramoFractions({ startS: 0, tcIn: 1, tcOut: 2, endS: 4 }, 99).now, 1);
  const win = { from: 100, to: 120 };
  assert.deepEqual(spanRect(90, 110, win), { left: 0, width: 50 });
  assert.equal(spanRect(120, 130, win), null);
  assert.deepEqual(miniWindow(2, 10, 11), { from: 0, to: 11 });
});

test('backend warnings are localised by pattern and fall back to the raw text', () => {
  const copy = {
    noTake: '{code} sin toma',
    holeChanged: '{label} toma {n}: cambió el hueco',
    textChanged: 'texto cambiado',
  };
  assert.equal(localizeWarning('V7.2 has no take', copy), 'V7.2 sin toma');
  assert.equal(
    localizeWarning('V7 take 3: the hole changed since it was recorded', copy),
    'V7 toma 3: cambió el hueco',
  );
  assert.equal(
    localizeWarning('the text changed since the cuts were made', copy),
    'texto cambiado',
  );
  assert.equal(localizeWarning('something new', copy), 'something new');
});

const child = (over: Partial<StudioTake>): StudioTake =>
  ({
    id: 'k',
    asset_id: 'ak',
    file_start_s: null,
    punch_in_s: 9.2,
    punch_out_s: 12,
    capture: null,
    children: [],
    ...over,
  }) as StudioTake;

test('punchFromSearch reads a complete forward range and refuses the rest', () => {
  assert.deepEqual(punchFromSearch('?take=V7.2&punch=t4&in=9.2&out=12'), {
    takeId: 't4',
    inS: 9.2,
    outS: 12,
  });
  assert.equal(punchFromSearch('?punch=t4&in=12&out=9'), null);
  assert.equal(punchFromSearch('?punch=t4&in=-1&out=2'), null);
  assert.equal(punchFromSearch('?punch=t4&in=1'), null);
  assert.equal(punchFromSearch('?take=V7.2'), null);
});

test('punchWindow puts the file range where the mother sits on the timeline', () => {
  assert.deepEqual(punchWindow({ file_start_s: 150 }, 9.2, 12), {
    tcIn: 159.2,
    tcOut: 162,
    motherStartS: 150,
  });
  assert.equal(punchWindow({ file_start_s: null }, 1, 2), null);
});

test('punchOverlaps: touching ranges are fine, overlapping ones are not', () => {
  const mother = { children: [child({})] };
  assert.equal(punchOverlaps(mother, 12, 14), false);
  assert.equal(punchOverlaps(mother, 11, 13), true);
  assert.equal(punchOverlaps(mother, 2, 9.2), false);
});

test('punchSegments maps the child file onto the mother range it replaces', () => {
  const recorded = child({ capture: { parent_offset_s: 4.2 } as StudioTake['capture'] });
  const [seg] = punchSegments({ file_start_s: 150, children: [recorded] });
  assert.deepEqual(seg, {
    childId: 'k',
    assetId: 'ak',
    motherIn: 9.2,
    motherOut: 12,
    childAt: 5,
  });
  // without the recorded offset, the placed file starts give it
  const placed = child({ file_start_s: 154.2 });
  assert.equal(punchSegments({ file_start_s: 150, children: [placed] })[0]?.childAt, 5);
});
