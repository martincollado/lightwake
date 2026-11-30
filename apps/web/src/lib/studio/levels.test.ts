// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { classify, DEFAULT_THRESHOLDS, measure, truePeakDb } from './levels.ts';
import { noiseFloorDb } from './noise.ts';

test('classify edges', () => {
  assert.equal(classify({ peakDb: -0.1, rmsDb: -10 }), 'clip');
  assert.equal(classify({ peakDb: -0.11, rmsDb: -10 }), 'high');
  assert.equal(classify({ peakDb: -3, rmsDb: -10 }), 'ok');
  assert.equal(classify({ peakDb: -2.99, rmsDb: -10 }), 'high');
  assert.equal(classify({ peakDb: -10, rmsDb: -30 }), 'ok');
  assert.equal(classify({ peakDb: -10, rmsDb: -30.01 }), 'low');
  assert.equal(classify({ peakDb: -1, rmsDb: -40 }, { ...DEFAULT_THRESHOLDS, highDb: 0 }), 'low');
});

test('measure peak and rms', () => {
  const b = new Float32Array(100).fill(0.5);
  const r = measure(b);
  assert.ok(Math.abs(r.peakDb - -6.0206) < 1e-3);
  assert.ok(Math.abs(r.rmsDb - -6.0206) < 1e-3);
});

test('true peak catches an inter-sample peak', () => {
  // fs/4 sine at 45 degrees: every sample is +-0.7071, the continuous peak is 1.0
  const n = 128;
  const b = new Float32Array(n);
  for (let i = 0; i < n; i++) b[i] = Math.sin((Math.PI / 2) * i + Math.PI / 4);
  const samplePeak = measure(b).peakDb;
  const tp = truePeakDb(b);
  assert.ok(Math.abs(samplePeak - -3.01) < 0.01);
  assert.ok(tp > -0.3 && tp < 0.3, `true peak ${tp}`);
});

test('noise floor of known RMS', () => {
  const x = new Float32Array(48000);
  for (let i = 0; i < x.length; i++) x[i] = i % 2 ? 0.001 : -0.001; // RMS 0.001 = -60 dBFS
  assert.ok(Math.abs(noiseFloorDb(x) - -60) < 0.01);
  assert.equal(noiseFloorDb(new Float32Array(10)), -120);
});
