// SPDX-License-Identifier: AGPL-3.0-or-later
// Round-trip latency measurement (spec §6.3).

/**
 * Lag, in seconds, at which `rec` best matches `out` (normalised cross-correlation).
 * Searches 0..maxLagS and refines the peak with a parabola for sub-sample accuracy.
 */
export function lagByCorrelation(
  out: Float32Array,
  rec: Float32Array,
  sampleRate: number,
  maxLagS = 0.5,
): number {
  const n = out.length;
  if (n === 0 || rec.length < n) return Number.NaN;
  let eOut = 0;
  for (let i = 0; i < n; i++) eOut += (out[i] as number) ** 2;
  if (eOut === 0) return Number.NaN;
  // Prefix sums of rec^2 for the windowed energy.
  const pre = new Float64Array(rec.length + 1);
  for (let i = 0; i < rec.length; i++) pre[i + 1] = (pre[i] as number) + (rec[i] as number) ** 2;
  const maxLag = Math.min(Math.floor(maxLagS * sampleRate), rec.length - n);
  const score = new Float64Array(maxLag + 1);
  let best = 0;
  let bestScore = -Infinity;
  for (let lag = 0; lag <= maxLag; lag++) {
    let dot = 0;
    for (let i = 0; i < n; i++) dot += (out[i] as number) * (rec[i + lag] as number);
    const eRec = (pre[lag + n] as number) - (pre[lag] as number);
    const s = eRec > 0 ? dot / Math.sqrt(eOut * eRec) : 0;
    score[lag] = s;
    if (s > bestScore) {
      bestScore = s;
      best = lag;
    }
  }
  let frac = 0;
  if (best > 0 && best < maxLag) {
    const a = score[best - 1] as number;
    const b = score[best] as number;
    const c = score[best + 1] as number;
    const d = a - 2 * b + c;
    if (d < 0) frac = (0.5 * (a - c)) / d;
  }
  return (best + frac) / sampleRate;
}

/** Median of (clap - click) over the pairs, in seconds. */
export function clapLatency(clickTimes: number[], clapTimes: number[]): number {
  const n = Math.min(clickTimes.length, clapTimes.length);
  if (n === 0) return Number.NaN;
  const d: number[] = [];
  for (let i = 0; i < n; i++) d.push((clapTimes[i] as number) - (clickTimes[i] as number));
  d.sort((a, b) => a - b);
  const m = n >> 1;
  return n % 2 ? (d[m] as number) : ((d[m - 1] as number) + (d[m] as number)) / 2;
}

export function framesAt(seconds: number, fps: number): number {
  return Math.round(seconds * fps);
}
