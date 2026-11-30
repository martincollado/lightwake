// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  type AudioTimeline,
  box,
  cosineRamp,
  envelopePoints,
  markerTone,
  musicGain,
  tickStep,
  ticks,
} from './audio.ts';

const mix = {
  duck_db: -11,
  ramp_before_s: 2.5,
  ramp_after_s: 3,
  out_ramp_in_s: 2,
  out_ramp_out_s: 2.5,
  limiter: 0.89,
  voice_lufs: null,
  mix_lufs: -16,
  true_peak_db: -1.5,
};
const view: Pick<AudioTimeline, 'ducks' | 'spans' | 'mix' | 'duration_s'> = {
  duration_s: 60,
  mix,
  ducks: [
    { block: 'V1', start_s: 15, end_s: 24, duck_db: -11, ramp_from_s: 12.5, ramp_to_s: 27 },
    { block: 'V2', start_s: 18, end_s: 20, duck_db: -16, ramp_from_s: 15.5, ramp_to_s: 23 },
  ],
  spans: [
    { id: 'a', kind: 'no_music', start_s: 40, end_s: 50, name: null },
    { id: 'b', kind: 'silence', start_s: 52, end_s: 55, name: null },
  ],
};

test('cosineRamp is 1 inside, 0 beyond and 0.5 halfway down the ramp', () => {
  assert.equal(cosineRamp(5, 5, 8, 2, 3), 1);
  assert.ok(Math.abs(cosineRamp(4, 5, 8, 2, 3) - 0.5) < 1e-12);
  assert.equal(cosineRamp(2.9, 5, 8, 2, 3), 0);
  assert.equal(cosineRamp(20, 5, 8, 2, 3), 0);
});

test('musicGain ducks under the voices (deepest wins) and goes silent in no-music spans', () => {
  assert.equal(musicGain(view, 0), 1);
  assert.ok(Math.abs(musicGain(view, 16) - 10 ** (-11 / 20)) < 1e-12);
  assert.ok(Math.abs(musicGain(view, 19) - 10 ** (-16 / 20)) < 1e-12);
  assert.equal(musicGain(view, 45), 0);
  assert.equal(musicGain(view, 53), 1); // silence spans do not cut the music bed
  assert.ok(musicGain(view, 39) > 0 && musicGain(view, 39) < 1);
});

test('envelopePoints samples from zero with y=0 at full gain', () => {
  const pts = envelopePoints(view, 8, 20, 10).split(' ');
  assert.equal(pts[0], '0,0');
  assert.ok(pts.length >= 7);
});

test('tickStep keeps labels apart as the zoom changes', () => {
  assert.equal(tickStep(8), 10);
  assert.equal(tickStep(32), 2);
  assert.equal(tickStep(4), 30);
  assert.deepEqual(ticks(25, 10), [0, 10, 20]);
});

test('box never gets thinner than the minimum width', () => {
  assert.deepEqual(box(10, 20, 8), { left: 80, width: 80 });
  assert.deepEqual(box(10, 10.2, 8), { left: 80, width: 14 });
});

test('markerTone maps Resolve colours', () => {
  assert.equal(markerTone('Blue'), 'info');
  assert.equal(markerTone('yellow'), 'warn');
  assert.equal(markerTone('Red'), 'destructive');
  assert.equal(markerTone('Purple'), 'purple');
  assert.equal(markerTone('Green'), 'muted');
});
