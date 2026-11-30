// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { encodeWav24, floatTo24, pcm24, wavDataBytes, wavHeader24 } from './wav.ts';

test('floatTo24 clamps and rounds', () => {
  assert.equal(floatTo24(0), 0);
  assert.equal(floatTo24(1), 8388607);
  assert.equal(floatTo24(2), 8388607);
  assert.equal(floatTo24(-1), -8388608);
  assert.equal(floatTo24(-5), -8388608);
  assert.equal(floatTo24(0.5), 4194304);
  assert.equal(floatTo24(Number.NaN), 0);
});

test('encodeWav24 header is 48k / 24-bit / mono with real sizes', () => {
  const buf = encodeWav24([new Float32Array([0, 1, -1]), new Float32Array([0.5])], 48000);
  assert.equal(buf.byteLength, 44 + 4 * 3);
  const dv = new DataView(buf);
  const tag = (o: number) => String.fromCharCode(...new Uint8Array(buf, o, 4));
  assert.equal(tag(0), 'RIFF');
  assert.equal(dv.getUint32(4, true), 36 + 12);
  assert.equal(tag(8), 'WAVE');
  assert.equal(tag(12), 'fmt ');
  assert.equal(dv.getUint32(16, true), 16);
  assert.equal(dv.getUint16(20, true), 1);
  assert.equal(dv.getUint16(22, true), 1);
  assert.equal(dv.getUint32(24, true), 48000);
  assert.equal(dv.getUint32(28, true), 144000);
  assert.equal(dv.getUint16(32, true), 3);
  assert.equal(dv.getUint16(34, true), 24);
  assert.equal(tag(36), 'data');
  assert.equal(dv.getUint32(40, true), 12);
  // sample 1 = +full scale 0x7FFFFF little endian; sample 2 = 0x800000
  assert.deepEqual([...new Uint8Array(buf, 47, 3)], [0xff, 0xff, 0x7f]);
  assert.deepEqual([...new Uint8Array(buf, 50, 3)], [0x00, 0x00, 0x80]);
});

test('a streamed file (header first, PCM appended) equals the one-shot WAV', () => {
  const a = new Float32Array([0, 0.25, -0.25]);
  const b = new Float32Array([1, -1]);
  const whole = new Uint8Array(encodeWav24([a, b], 48000));
  const streamed = new Uint8Array(44 + 5 * 3);
  streamed.set(new Uint8Array(wavHeader24(5 * 3, 48000)), 0);
  streamed.set(pcm24(a), 44);
  streamed.set(pcm24(b), 44 + 9);
  assert.deepEqual(streamed, whole);
});

test('wavDataBytes keeps whole 24-bit samples of a file cut by a crash', () => {
  assert.equal(wavDataBytes(44), 0);
  assert.equal(wavDataBytes(10), 0);
  assert.equal(wavDataBytes(44 + 3001), 3000);
});
