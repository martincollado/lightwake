// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { AudioTimeline } from './audio.ts';
import {
  auditionPlan,
  buildPlan,
  computePeaks,
  dbToGain,
  fadePoints,
  followScroll,
  formatTransport,
  gainAt,
  laneAudible,
  muteRanges,
  planEnd,
  planStart,
  seekTime,
  toggled,
  trimPlan,
  windowPeaks,
} from './audioPlayback.ts';

const mix = {
  duck_db: -12,
  ramp_before_s: 2,
  ramp_after_s: 2,
  out_ramp_in_s: 2,
  out_ramp_out_s: 2,
  limiter: 0.89,
  voice_lufs: null,
  mix_lufs: -16,
  true_peak_db: -1.5,
};

const view = {
  mix,
  ducks: [{ block: 'V1', start_s: 20, end_s: 30, duck_db: -12, ramp_from_s: 18, ramp_to_s: 32 }],
  spans: [],
  voice: [
    {
      id: 'b1',
      code: 'V1',
      text: '',
      lead_s: null,
      duck_db: null,
      alternative_of: null,
      shots: ['1.1'],
      hole: { start_s: 20, end_s: 30 },
      placed: { start_s: 21, end_s: 29 },
      active_take_id: 't1',
      takes: [{ id: 't1', voice: 'Narrator', duration_s: 8, active: true, asset_id: 'a-voice' }],
      clips: [
        {
          take_id: 't1',
          asset_id: 'a-voice',
          cue: null,
          file_start_s: 20.5,
          start_s: 21,
          end_s: 29,
        },
      ],
    },
    {
      id: 'b2',
      code: 'V2',
      text: '',
      lead_s: null,
      duck_db: null,
      alternative_of: null,
      shots: [],
      hole: null,
      placed: null,
      active_take_id: null,
      takes: [],
      clips: [
        { take_id: 'x', asset_id: 'a-other', cue: null, file_start_s: 0, start_s: 40, end_s: 44 },
      ],
    },
  ],
  cues: [
    {
      id: 'c1',
      code: 'C1',
      kind: 'ambience',
      lane: 'ambience_1',
      name: 'viento',
      start_s: 0,
      end_s: 10,
      target_lufs: -36,
      max_gain_db: 12,
      fade_in_s: 2,
      fade_out_s: 2,
      record_real: false,
      anchor_shot: null,
      has_asset: true,
      asset_id: 'a-wind',
      measured_lufs: -40,
      gain_db: 4,
      gain_capped: false,
      note: null,
    },
    {
      id: 'c2',
      code: 'C2',
      kind: 'effect',
      lane: 'real_sound',
      name: 'paso',
      start_s: 5,
      end_s: 6,
      target_lufs: -36,
      max_gain_db: 12,
      fade_in_s: 0,
      fade_out_s: 0,
      record_real: true,
      anchor_shot: null,
      has_asset: false,
      asset_id: null,
      measured_lufs: null,
      gain_db: null,
      gain_capped: null,
      note: null,
    },
  ],
  music: {
    audible: [],
    segments: [
      {
        id: 's1',
        piece_id: 'p',
        piece: 'Arreglo',
        asset_id: 'a-music',
        source_start_s: 10,
        source_end_s: 50,
        start_s: 0,
        end_s: 40,
        gain_db: -6,
        fade_in_s: 4,
        fade_out_s: 4,
        note: null,
      },
    ],
  },
} satisfies Pick<AudioTimeline, 'voice' | 'cues' | 'music' | 'ducks' | 'spans' | 'mix'>;

const full = { ...view, fps: 25, duration_s: 60 } as unknown as AudioTimeline;
const near = (a: number, b: number, eps = 1e-3) => assert.ok(Math.abs(a - b) < eps, `${a} ~ ${b}`);

test('plan has voice, cue and music with files and skips the rest', () => {
  const plan = buildPlan(view);
  assert.deepEqual(
    plan.map((c) => [c.key, c.lane, c.assetId]),
    [
      ['cue:c1', 'ambience_1', 'a-wind'],
      ['segment:s1', 'music', 'a-music'],
      ['voice:b1:0', 'voice', 'a-voice'],
    ],
  ); // c2 has no file; b2 is not placed so its clips stay silent
  const voice = plan.find((c) => c.lane === 'voice');
  assert.equal(voice?.offset_s, 0.5); // the voice window starts 0.5 s into its file
  assert.equal(voice?.start_s, 21);
});

test('only effects and ambiences may use the normalised Opus rendition', () => {
  const plan = buildPlan(view);
  const by = (lane: string) => plan.filter((c) => c.lane === lane).map((c) => c.listening);
  assert.deepEqual(by('ambience_1'), [true]);
  assert.deepEqual(by('voice'), [false]);
  assert.deepEqual(by('music'), [false]);
  const [take] = auditionPlan(full, { kind: 'take', blockId: 'b1', takeId: 't1' });
  assert.equal(take?.listening, false);
});

test('cue gain follows the measured level and its fades', () => {
  const cue = buildPlan(view).find((c) => c.key === 'cue:c1');
  assert.ok(cue);
  near(gainAt(cue.gain, 0), 0);
  near(gainAt(cue.gain, 1), dbToGain(4) / 2);
  near(gainAt(cue.gain, 5), dbToGain(4));
  near(gainAt(cue.gain, 10), 0);
});

test('music is ducked under the voice and fades with its own gain', () => {
  const seg = buildPlan(view).find((c) => c.key === 'segment:s1');
  assert.ok(seg);
  near(gainAt(seg.gain, 2), dbToGain(-6) / 2, 0.02); // halfway into the 4 s fade in
  near(gainAt(seg.gain, 10), dbToGain(-6), 0.01); // before the duck ramp starts at 18
  near(gainAt(seg.gain, 25), dbToGain(-6) * dbToGain(-12), 0.01); // under the voice
  near(gainAt(seg.gain, 40), 0);
  const raw = buildPlan(view, { ducking: false }).find((c) => c.key === 'segment:s1');
  assert.ok(raw);
  near(gainAt(raw.gain, 25), dbToGain(-6));
});

test('trimming a running clip moves its offset and keeps its gain', () => {
  const plan = buildPlan(view);
  const trimmed = trimPlan(plan, 5);
  assert.ok(!trimmed.some((c) => c.key === 'voice:b1:0' && c.start_s < 21));
  const wind = trimmed.find((c) => c.key === 'cue:c1');
  assert.ok(wind);
  assert.equal(wind.start_s, 5);
  assert.equal(wind.offset_s, 5);
  near(wind.gain[0]?.g ?? -1, dbToGain(4));
  const seg = trimmed.find((c) => c.key === 'segment:s1');
  assert.equal(seg?.offset_s, 15); // source_start 10 + 5 s in
  assert.equal(trimPlan(plan, 100).length, 0);
});

test('audition plays one item alone, a take from its start', () => {
  assert.deepEqual(
    auditionPlan(full, { kind: 'voice', id: 'b1' }).map((c) => c.key),
    ['voice:b1:0'],
  );
  assert.deepEqual(auditionPlan(full, { kind: 'cue', id: 'c2' }), []);
  const seg = auditionPlan(full, { kind: 'segment', id: 's1' });
  near(gainAt(seg[0]?.gain ?? [], 25), dbToGain(-6)); // no ducking in an audition
  const [take] = auditionPlan(full, { kind: 'take', blockId: 'b1', takeId: 't1' });
  assert.equal(take?.start_s, 0);
  assert.equal(take?.end_s, 8);
  assert.equal(planStart(auditionPlan(full, { kind: 'voice', id: 'b1' })), 21);
  assert.equal(planEnd(buildPlan(view)), 40);
});

test('fades never exceed the clip and a zero fade keeps full level', () => {
  assert.deepEqual(fadePoints(0, 2, 0, 0), [
    { t: 0, g: 1 },
    { t: 2, g: 1 },
  ]);
  const pts = fadePoints(0, 2, 5, 5);
  assert.ok(pts.every((p) => p.t >= 0 && p.t <= 2));
});

test('mute and solo: solo narrows, mute wins', () => {
  const none = { muted: new Set<never>(), solo: new Set<never>() };
  assert.equal(laneAudible('voice', none), true);
  assert.equal(laneAudible('voice', { muted: new Set(['voice']), solo: new Set() }), false);
  const solo = { muted: new Set<'music'>(), solo: new Set(['voice'] as const) };
  assert.equal(laneAudible('music', solo), false);
  assert.equal(laneAudible('voice', solo), true);
  assert.equal(
    laneAudible('voice', { muted: new Set(['voice']), solo: new Set(['voice']) }),
    false,
  );
  assert.deepEqual([...toggled(new Set(['a']), 'a')], []);
  assert.deepEqual([...toggled(new Set(['a']), 'b')], ['a', 'b']);
});

test('peaks: max per bucket across channels, windowed into bars', () => {
  const left = new Float32Array(100);
  const right = new Float32Array(100);
  left[5] = 0.5;
  right[5] = -0.8; // sample rate 100, 10 per second: 10 samples a bucket
  right[95] = 0.2;
  const peaks = computePeaks([left, right], 100, 10);
  assert.equal(peaks.length, 10);
  near(peaks[0] ?? 0, 0.8);
  near(peaks[9] ?? 0, 0.2);
  const bars = windowPeaks(peaks, 0, 10, 5, 10 / 10);
  assert.equal(bars.length, 5);
  assert.equal(computePeaks([], 44100).length, 0);
  const wide = windowPeaks(peaks, 0, 1, 20, 10); // more bars than buckets: each reads one
  assert.equal(wide.length, 20);
  near(wide[0] ?? 0, 0.8);
  assert.equal(windowPeaks(peaks, 5, 5, 4).length, 4);
});

test('transport clock', () => {
  assert.equal(formatTransport(0), '0:00.0');
  assert.equal(formatTransport(75.46), '1:15.4');
  assert.equal(formatTransport(3725.2), '1:02:05.2');
  assert.equal(formatTransport(-3), '0:00.0');
  assert.equal(formatTransport(Number.NaN), '0:00.0');
});

test('seeking clamps to the timeline', () => {
  assert.equal(seekTime(80, 8, 60), 10);
  assert.equal(seekTime(-5, 8, 60), 0);
  assert.equal(seekTime(9000, 8, 60), 60);
  assert.equal(seekTime(10, 0, 60), 0);
});

test('follow scroll: smooth keeps 40%, reduced motion only pages', () => {
  assert.equal(followScroll(100, 0, 1000, { reduced: false }), null);
  assert.equal(followScroll(600, 0, 1000, { reduced: false }), 200);
  assert.equal(followScroll(600, 0, 1000, { reduced: true }), null);
  assert.equal(followScroll(1200, 0, 1000, { reduced: true }), 1000);
  assert.equal(followScroll(50, 500, 1000, { reduced: true }), 0);
});

test('a punch-in silences its mother over its range', () => {
  const block = view.voice[0] as (typeof view.voice)[number];
  const punched = {
    ...view,
    voice: [
      {
        ...block,
        clips: [
          ...(block.clips ?? []),
          {
            take_id: 'p1',
            punch_of: 't1',
            asset_id: 'a-punch',
            cue: null,
            file_start_s: 24,
            start_s: 24,
            end_s: 26,
          },
        ],
      },
    ],
  };
  const plan = buildPlan(punched);
  const mother = plan.find((c) => c.key === 'voice:b1:0');
  const punch = plan.find((c) => c.key === 'voice:b1:1');
  assert.ok(mother && punch);
  assert.equal(gainAt(mother.gain, 25), 0);
  assert.equal(gainAt(mother.gain, 22), 1);
  assert.equal(gainAt(mother.gain, 27), 1);
  assert.equal(gainAt(punch.gain, 25), 1); // the punch itself is never muted
});

test('muteRanges leaves points outside the clip alone', () => {
  const pts = fadePoints(0, 10, 0, 0);
  assert.deepEqual(muteRanges(pts, [[20, 30]]), pts);
  assert.equal(gainAt(muteRanges(pts, [[-5, 3]]), 1), 0);
});
