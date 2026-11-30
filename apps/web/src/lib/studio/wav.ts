// SPDX-License-Identifier: AGPL-3.0-or-later
// 24-bit PCM mono WAV encoding (voice studio, spec §7.1).

const MAX24 = 8388607;
const MIN24 = -8388608;
export const WAV_HEADER_BYTES = 44;

/** Float sample in [-1, 1] to a signed 24-bit integer, clamped. NaN becomes 0. */
export function floatTo24(x: number): number {
  if (Number.isNaN(x)) return 0;
  const v = Math.round(x * 8388608);
  return Math.min(MAX24, Math.max(MIN24, v));
}

/** RIFF/WAVE header for PCM mono 24 bit with `dataBytes` of samples after it. */
export function wavHeader24(dataBytes: number, sampleRate: number): ArrayBuffer {
  const buf = new ArrayBuffer(WAV_HEADER_BYTES);
  const dv = new DataView(buf);
  const str = (o: number, s: string) => {
    for (let i = 0; i < s.length; i++) dv.setUint8(o + i, s.charCodeAt(i));
  };
  str(0, 'RIFF');
  dv.setUint32(4, 36 + dataBytes, true);
  str(8, 'WAVE');
  str(12, 'fmt ');
  dv.setUint32(16, 16, true);
  dv.setUint16(20, 1, true); // PCM
  dv.setUint16(22, 1, true); // mono
  dv.setUint32(24, sampleRate, true);
  dv.setUint32(28, sampleRate * 3, true); // byte rate
  dv.setUint16(32, 3, true); // block align
  dv.setUint16(34, 24, true); // bits per sample
  str(36, 'data');
  dv.setUint32(40, dataBytes, true);
  return buf;
}

/** Little-endian 24-bit PCM bytes of a block of float samples. */
export function pcm24(samples: Float32Array): Uint8Array<ArrayBuffer> {
  const out = new Uint8Array(samples.length * 3);
  let o = 0;
  for (let i = 0; i < samples.length; i++) {
    const v = floatTo24(samples[i] as number);
    out[o] = v & 0xff;
    out[o + 1] = (v >> 8) & 0xff;
    out[o + 2] = (v >> 16) & 0xff;
    o += 3;
  }
  return out;
}

/** Whole samples a WAV file of `fileBytes` holds after its header (a crash can cut one short). */
export function wavDataBytes(fileBytes: number): number {
  const data = Math.max(0, fileBytes - WAV_HEADER_BYTES);
  return data - (data % 3);
}

/** RIFF/WAVE, PCM, mono, 24 bit, with the real data sizes in the header. */
export function encodeWav24(chunks: Float32Array[], sampleRate: number): ArrayBuffer {
  let total = 0;
  for (const c of chunks) total += c.length;
  const dataBytes = total * 3;
  const out = new Uint8Array(WAV_HEADER_BYTES + dataBytes);
  out.set(new Uint8Array(wavHeader24(dataBytes, sampleRate)), 0);
  let o = WAV_HEADER_BYTES;
  for (const c of chunks) {
    out.set(pcm24(c), o);
    o += c.length * 3;
  }
  return out.buffer;
}
