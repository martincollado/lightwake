// SPDX-License-Identifier: AGPL-3.0-or-later
// Level metering: peak, RMS, true peak (4x oversampling) and classification (spec §6.2).

export interface Levels {
  peakDb: number;
  rmsDb: number;
}

export interface Thresholds {
  /** Peak at or above this is clipping. */
  clipDb: number;
  /** Peak above this is too hot. */
  highDb: number;
  /** RMS below this is too quiet. */
  lowRmsDb: number;
}

export const DEFAULT_THRESHOLDS: Thresholds = { clipDb: -0.1, highDb: -3, lowRmsDb: -30 };

const FLOOR_DB = -120;

export function toDb(lin: number): number {
  return lin <= 1e-6 ? FLOOR_DB : Math.max(FLOOR_DB, 20 * Math.log10(lin));
}

export function measure(block: Float32Array): Levels {
  let peak = 0;
  let sum = 0;
  for (let i = 0; i < block.length; i++) {
    const v = block[i] as number;
    const a = v < 0 ? -v : v;
    if (a > peak) peak = a;
    sum += v * v;
  }
  const rms = block.length > 0 ? Math.sqrt(sum / block.length) : 0;
  return { peakDb: toDb(peak), rmsDb: toDb(rms) };
}

const TAPS = 12; // half-width of the interpolation kernel, in input samples
const PHASES = [0.25, 0.5, 0.75];

function kernel(frac: number): Float64Array {
  // Hann-windowed sinc evaluated at offsets k - frac, k = -TAPS+1 .. TAPS.
  const h = new Float64Array(2 * TAPS);
  for (let j = 0; j < 2 * TAPS; j++) {
    const t = j - TAPS + 1 - frac;
    const s = Math.abs(t) < 1e-12 ? 1 : Math.sin(Math.PI * t) / (Math.PI * t);
    const w = 0.5 * (1 + Math.cos((Math.PI * t) / (TAPS + 1)));
    h[j] = s * w;
  }
  return h;
}

const KERNELS = PHASES.map(kernel);

/** True peak in dBFS, estimated with 4x oversampling (windowed-sinc polyphase FIR). */
export function truePeakDb(block: Float32Array): number {
  const n = block.length;
  let peak = 0;
  for (let i = 0; i < n; i++) {
    const a = Math.abs(block[i] as number);
    if (a > peak) peak = a;
  }
  for (const h of KERNELS) {
    for (let i = 0; i < n; i++) {
      let acc = 0;
      for (let j = 0; j < 2 * TAPS; j++) {
        const idx = i + j - TAPS + 1;
        if (idx >= 0 && idx < n) acc += (block[idx] as number) * (h[j] as number);
      }
      const a = Math.abs(acc);
      if (a > peak) peak = a;
    }
  }
  return toDb(peak);
}

export function classify(
  r: Levels,
  t: Thresholds = DEFAULT_THRESHOLDS,
): 'clip' | 'high' | 'low' | 'ok' {
  if (r.peakDb >= t.clipDb) return 'clip';
  if (r.peakDb > t.highDb) return 'high';
  if (r.rmsDb < t.lowRmsDb) return 'low';
  return 'ok';
}
