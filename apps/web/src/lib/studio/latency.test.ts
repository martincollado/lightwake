// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { beepTimes, prerollStart, streamerProgress } from './countdown.ts';
import { clapLatency, framesAt, lagByCorrelation } from './latency.ts';

function rng(seed: number) {
  let s = seed;
  return () => {
    s = (s * 1664525 + 1013904223) >>> 0;
    return s / 2 ** 32 - 0.5;
  };
}

test('lag of 37 ms found within 1 ms on a noise burst', () => {
  const sr = 48000;
  const r = rng(7);
  const burst = new Float32Array(2400);
  for (let i = 0; i < burst.length; i++) burst[i] = r() * 2;
  const rec = new Float32Array(sr / 2);
  const lag = Math.round(0.037 * sr);
  for (let i = 0; i < rec.length; i++) rec[i] = r() * 0.02;
  for (let i = 0; i < burst.length; i++)
    rec[i + lag] = (rec[i + lag] as number) + (burst[i] as number) * 0.4;
  const found = lagByCorrelation(burst, rec, sr, 0.2);
  assert.ok(Math.abs(found - 0.037) < 0.001, `found ${found}`);
});

test('clap latency is the median', () => {
  const clicks = [1, 2, 3, 4];
  const claps = [1.04, 2.03, 3.5, 4.05];
  assert.ok(Math.abs(clapLatency(clicks, claps) - 0.045) < 1e-9);
  assert.ok(Math.abs(clapLatency([1, 2, 3], [1.1, 2.02, 3.04]) - 0.04) < 1e-9);
  assert.ok(Number.isNaN(clapLatency([], [])));
});

test('framesAt', () => {
  assert.equal(framesAt(0.038, 25), 1);
});

test('beep times', () => {
  assert.deepEqual(beepTimes(10), [7, 8, 9]);
  assert.deepEqual(beepTimes(10, { count: 2, spacing: 0.5 }), [9, 9.5]);
  assert.deepEqual(beepTimes(10, { count: 4, spacing: 1 }), [6, 7, 8, 9]);
  assert.equal(prerollStart(12), 7);
  assert.equal(prerollStart(12, 3), 9);
});

test('streamer progress', () => {
  assert.equal(streamerProgress(7, 10), 0);
  assert.equal(streamerProgress(8, 10), 0);
  assert.equal(streamerProgress(9, 10), 0.5);
  assert.equal(streamerProgress(10, 10), 1);
  assert.equal(streamerProgress(11, 10), 1);
});
