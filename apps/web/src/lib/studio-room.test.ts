// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { AudioTimeline, AudioVoice } from './audio.ts';
import { voiceWindow } from './audioPlayback.ts';
import { mixWarnings } from './mixWarnings.ts';
import { endedRow, paseClips, paseLanes, paseRows, rowAt, stepRow, subtitleParts } from './pase.ts';
import { layoutTake, type StudioTake, type StudioView } from './studio-api.ts';
import { DEFAULT_PREFS, loadPrefs, PREFS_KEY } from './studio-prefs.ts';
import {
  deletePreview,
  formatProjectTc,
  formatTakeClock,
  heardLineIndex,
  lineTones,
  speechWindow,
  takeSourceKind,
} from './studio-room.ts';

const take = (over: Partial<StudioTake> = {}): StudioTake => ({
  id: 't',
  number: 1,
  source: 'recorded',
  placement: 'measured',
  voice: 'Martin',
  asset_id: 'a1',
  duration_s: 6,
  slot_offset_s: 0,
  speech_start_s: null,
  speech_end_s: null,
  file_start_s: 10,
  placed: { start_s: 15, end_s: 21 },
  active: false,
  needs_review: false,
  lossy: false,
  latency_estimated: false,
  capture: { preroll_s: 5 },
  measurements: null,
  note: null,
  director_note: null,
  direction_given: null,
  created_at: '2026-12-01T10:00:00Z',
  children: [],
  ...over,
});

test('project timecode at 25 fps', () => {
  assert.equal(formatProjectTc(72.32), '00:01:12:08');
  assert.equal(formatProjectTc(74.84), '00:01:14:21');
  assert.equal(formatProjectTc(75.12), '00:01:15:03');
  assert.equal(formatProjectTc(0), '00:00:00:00');
  assert.equal(formatProjectTc(3661.96), '01:01:01:24');
  // a frame never reads 25: 0.999 s is frame 24, 1 s is the next second
  assert.equal(formatProjectTc(0.999), '00:00:00:24');
  assert.equal(formatProjectTc(1), '00:00:01:00');
  assert.equal(formatProjectTc(-3), '00:00:00:00');
  assert.equal(formatProjectTc(Number.NaN), '--:--:--:--');
  assert.equal(formatProjectTc(1, 24), '00:00:01:00');
});

test('take clock', () => {
  assert.equal(formatTakeClock(2.4), '00:02,4');
  assert.equal(formatTakeClock(2.4, 'en'), '00:02.4');
  assert.equal(formatTakeClock(-1), '00:00,0');
});

test('speech window: measured, top-level fields, then pre-roll + duration', () => {
  assert.deepEqual(
    speechWindow(take({ measurements: { speech_start_s: 5.2, speech_end_s: 11 } })),
    {
      start: 5.2,
      end: 11,
      measured: true,
    },
  );
  assert.deepEqual(speechWindow(take({ speech_start_s: 5.4, speech_end_s: 10 })), {
    start: 5.4,
    end: 10,
    measured: true,
  });
  assert.deepEqual(speechWindow(take()), { start: 5, end: 11, measured: false });
  assert.deepEqual(speechWindow(take({ capture: null })), { start: 0, end: 6, measured: false });
});

test('the heard line follows the speech window, not the TCR', () => {
  const lines = layoutTake('uno dos tres cuatro cinco seis siete ocho', [], 0, 9);
  assert.ok(lines.length >= 3);
  const t = take({ measurements: { speech_start_s: 2, speech_end_s: 10 } });
  assert.equal(heardLineIndex(lines, t, 0), 0); // before the voice enters
  assert.equal(heardLineIndex(lines, t, 2.1), 0);
  assert.equal(heardLineIndex(lines, t, 9.9), lines.length - 1);
  assert.equal(heardLineIndex(lines, t, 30), lines.length - 1);
  // the same position reads another line when the voice enters later
  const late = take({ measurements: { speech_start_s: 6, speech_end_s: 14 } });
  assert.equal(heardLineIndex(lines, late, 6), 0);
  assert.equal(heardLineIndex([], t, 1), -1);
});

test('pace off: no line advances and none is highlighted', () => {
  assert.deepEqual(lineTones({ lines: 3, followPace: false, paced: 2, running: true }), [
    'plain',
    'plain',
    'plain',
  ]);
  assert.deepEqual(lineTones({ lines: 3, followPace: false, paced: 0, running: false }), [
    'plain',
    'plain',
    'plain',
  ]);
  assert.deepEqual(lineTones({ lines: 3, followPace: true, paced: 1, running: true }), [
    'done',
    'current',
    'ahead',
  ]);
  // not running: the first line leads
  assert.deepEqual(lineTones({ lines: 3, followPace: true, paced: 2, running: false }), [
    'current',
    'ahead',
    'ahead',
  ]);
});

test('followPace defaults to on and a stored v1 object without it picks the default up', () => {
  assert.equal(DEFAULT_PREFS.followPace, true);
  assert.equal(PREFS_KEY, 'lightwake.studio.prefs.v1');
  const storage = {
    getItem: () => JSON.stringify({ countdown: 'streamer', micId: 'x' }),
    setItem: () => undefined,
  };
  const prefs = loadPrefs(storage);
  assert.equal(prefs.followPace, true);
  assert.equal(prefs.countdown, 'streamer');
  const off = loadPrefs({ ...storage, getItem: () => JSON.stringify({ followPace: false }) });
  assert.equal(off.followPace, false);
});

test('source badge and delete preview', () => {
  assert.equal(takeSourceKind(take({ source: 'generated' })), 'ai');
  assert.equal(takeSourceKind(take({ source: 'uploaded' })), 'mic');
  assert.equal(takeSourceKind(take({ source: 'recorded' })), 'mic');
  const child = take({ id: 'c', number: null });
  const t2 = take({ id: 't2', number: 2, active: true, children: [child] });
  const t4 = take({ id: 't4', number: 4 });
  const t1 = take({ id: 't1', number: 1 });
  const cue = { takes: [t1, t2, t4] };
  const p = deletePreview(cue, t2);
  assert.equal(p.wasChosen, true);
  assert.equal(p.successor?.number, 4);
  assert.equal(p.punchChildren.length, 1);
  assert.equal(p.last, false);
  const only = deletePreview({ takes: [t1] }, t1);
  assert.equal(only.last, true);
  assert.equal(only.successor, null);
});

test('a voice clip with a trimmed window sits at file start + src_in', () => {
  const plain = { file_start_s: 10, start_s: 12.2, end_s: 16.2 };
  assert.deepEqual(voiceWindow(plain), { start_s: 12.2, end_s: 16.2, offset_s: 2.2 });
  const trimmed = { ...plain, src_in_s: 4.92, src_length_s: 4.1 };
  const w = voiceWindow(trimmed);
  assert.ok(Math.abs(w.start_s - 14.92) < 1e-9);
  assert.ok(Math.abs(w.end_s - 19.02) < 1e-9);
  assert.equal(w.offset_s, 4.92);
});

const audio = (): AudioTimeline =>
  ({
    fps: 25,
    duration_s: 30,
    content_end_s: 27,
    lanes: ['voice', 'music'],
    shots: [],
    voice: [
      {
        id: 'b1',
        code: 'V1',
        text: '',
        lead_s: null,
        duck_db: null,
        alternative_of: null,
        shots: [],
        hole: null,
        placed: { start_s: 5, end_s: 9 },
        active_take_id: 't',
        takes: [],
        clips: [
          {
            take_id: 't',
            asset_id: 'a1',
            cue: 'V1.1',
            file_start_s: 0,
            start_s: 5,
            end_s: 9,
            src_in_s: 4.9,
            src_length_s: 4.2,
          },
          { take_id: 'u', asset_id: null, cue: 'V1.2', file_start_s: 0, start_s: 10, end_s: 12 },
        ],
      } as AudioVoice,
    ],
    ducks: [],
    cues: [],
    music: {
      segments: [
        {
          id: 's1',
          piece_id: 'p',
          piece: 'Tema A',
          asset_id: 'm1',
          source_start_s: 0,
          source_end_s: 20,
          start_s: 0,
          end_s: 20,
          gain_db: 0,
          fade_in_s: 0,
          fade_out_s: 0,
          note: null,
        },
      ],
      audible: [],
    },
    spans: [],
    markers: [],
    mix: {
      duck_db: -12,
      ramp_before_s: 0.5,
      ramp_after_s: 0.5,
      out_ramp_in_s: 0,
      out_ramp_out_s: 0,
      limiter: 0,
      voice_lufs: null,
      mix_lufs: -14,
      true_peak_db: -1,
    },
    mix_report: null,
    pieces: [],
    to_record: [],
  }) as AudioTimeline;

test('the pase plan: voice at its trimmed window, music, and «solo voz» drops the music', () => {
  const full = paseClips(audio(), 'mix');
  assert.deepEqual(full.map((c) => c.lane).sort(), ['music', 'voice']);
  const voice = full.find((c) => c.lane === 'voice');
  assert.ok(voice);
  assert.ok(Math.abs(voice.start_s - 4.9) < 1e-9);
  assert.ok(Math.abs(voice.end_s - 9.1) < 1e-9);
  assert.equal(voice.offset_s, 4.9);
  const only = paseClips(audio(), 'voice');
  assert.deepEqual(
    only.map((c) => c.lane),
    ['voice'],
  );
  assert.equal(paseLanes('mix'), null);
  assert.deepEqual([...(paseLanes('voice')?.solo ?? [])], ['voice']);
});

const cueOf = (code: string, text: string, tcIn: number, tcOut: number, takes: StudioTake[]) => ({
  id: code,
  code,
  order: 0,
  index: 1,
  total: 1,
  text_start: 0,
  text_end: text.length,
  text,
  lines: 1,
  speaker: null,
  direction: null,
  marks: [],
  retake_request: null,
  tc_in_s: tcIn,
  tc_out_s: tcOut,
  tc_estimated: false,
  state: 'chosen' as const,
  takes,
});

const studioView = (): StudioView => ({
  project: { slug: 'p', title: 'P', fps: 25 },
  vision: null,
  summary: { cues: 4, chosen: 3, retake: 0, recorded: 0, block_take: 0, empty: 1 },
  blocks: [
    {
      id: 'b',
      code: 'V1',
      text: '',
      note: null,
      author: null,
      alternative_of: null,
      hole: null,
      block_takes: [],
      warnings: [],
      cues: [
        cueOf('V1.1', 'uno', 0, 4, [
          take({ id: 'a', active: true, placed: { start_s: 0, end_s: 4 } }),
        ]),
        cueOf('V1.2', 'dos', 5, 9, [
          take({
            id: 'b',
            active: true,
            source: 'generated',
            number: 2,
            placed: { start_s: 5, end_s: 9 },
          }),
        ]),
        cueOf('V1.3', 'tres', 10, 12, []),
      ],
    },
  ],
});

test('pase rows say which take sounds: recorded, AI or missing', () => {
  const rows = paseRows(studioView());
  assert.deepEqual(
    rows.map((r) => [r.code, r.kind, r.takeNumber]),
    [
      ['V1.1', 'recorded', 1],
      ['V1.2', 'ai', 2],
      ['V1.3', 'missing', null],
    ],
  );
  assert.equal(rowAt(rows, 6)?.code, 'V1.2');
  assert.equal(rowAt(rows, 11)?.code, 'V1.3'); // a missing take still has its TCR slot
  assert.equal(rowAt(rows, 4.5)?.code, 'V1.1'); // between rows: the last that started
  assert.equal(stepRow(rows, 6, 1)?.code, 'V1.3');
  assert.equal(stepRow(rows, 6.5, -1)?.code, 'V1.2'); // played >1 s: restarts the one being heard
  assert.equal(stepRow(rows, 5.5, -1)?.code, 'V1.1'); // just entered: the one before
  assert.equal(stepRow(rows, 11, 1), null);
});

test('a block take is not placed on each cue, and a loop restarts the cue that ended', () => {
  const view = studioView();
  const block = view.blocks[0] as StudioView['blocks'][number];
  for (const c of block.cues) c.takes = [];
  block.block_takes = [take({ id: 'bt', active: true, placed: { start_s: 0, end_s: 12 } })];
  const rows = paseRows(view);
  assert.ok(rows.every((r) => r.shared && r.startS === null));
  assert.equal(rowAt(rows, 6)?.code, 'V1.2'); // by each cue's TCR, not always the first
  assert.equal(endedRow(rows, 3.9, 4.1)?.code, 'V1.1');
  assert.equal(endedRow(rows, 4.2, 4.6), null); // a gap is not an ended cue
});

test('subtitle: spoken part bright, the rest dimmed', () => {
  const t = take({ file_start_s: 10, measurements: { speech_start_s: 2, speech_end_s: 6 } });
  const cue = { text: 'vacío en la plaza y vacío ay Dios' };
  assert.deepEqual(subtitleParts(cue, t, 11), { spoken: '', rest: cue.text });
  const mid = subtitleParts(cue, t, 14);
  assert.equal(mid.spoken + mid.rest, cue.text);
  assert.ok(mid.spoken.length > 0 && mid.rest.length > 0);
  assert.ok(mid.spoken.endsWith('plaza') || mid.spoken.endsWith('la'));
  assert.deepEqual(subtitleParts(cue, t, 99), { spoken: cue.text, rest: '' });
});

test('mix silence warnings: coded objects, coded strings and the tail fallback', () => {
  const base = { duration_s: 168, content_end_s: 164.9 };
  const a = mixWarnings({
    ...base,
    mix_report: {
      package_id: 'p',
      at: null,
      dry_run: false,
      voice_vs_bed: [],
      measurements: {},
      warnings: [
        { code: 'mix.head_silence', seconds: 2.3, first: 'V5.1' },
        'mix.tail_silence: 3.1 s of silence at the end',
        'something else',
      ],
    },
  });
  assert.equal(a.head?.seconds, 2.3);
  assert.equal(a.head?.first, 'V5.1');
  assert.equal(a.tail?.seconds, 3.1);
  assert.equal(a.tail?.at_s, 164.9);
  assert.deepEqual(a.other, ['something else']);
  const none = mixWarnings({ ...base, mix_report: null });
  assert.deepEqual(none, { head: null, tail: null, other: [] });
});
