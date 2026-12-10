// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · per-browser settings (spec §6.3): the calibrated latency lives with the device
// that measured it, so it is kept in localStorage keyed by microphone and output. Pure helpers
// (storage is injected) plus the signals the control room plays and listens for.

export type LatencyMethod = 'loopback' | 'clap';

export interface LatencyRecord {
  seconds: number;
  method: LatencyMethod;
  /** ISO time of the measurement. */
  at: string;
  /** The individual readings (seconds), for the strip of bars. */
  samples: number[];
}

export interface NoiseRecord {
  db: number;
  at: string;
}

export interface StudioPrefs {
  micId: string | null;
  sinkId: string | null;
  countdown: 'beeps' | 'streamer';
  /** «Ritmo propuesto»: the text advances at the take's pace. Off, the reader reads at their own. */
  followPace: boolean;
  beepCount: number;
  beepSpacing: number;
  prerollS: number;
  /** Listening mix, dB; null is off. */
  mixAnimaticDb: number;
  mixReferenceDb: number | null;
  mixLiveDb: number | null;
  latency: Record<string, LatencyRecord>;
  noise: NoiseRecord | null;
}

export const DEFAULT_PREFS: StudioPrefs = {
  micId: null,
  sinkId: null,
  countdown: 'beeps',
  followPace: true,
  beepCount: 3,
  beepSpacing: 1,
  prerollS: 5,
  mixAnimaticDb: -6,
  mixReferenceDb: null,
  mixLiveDb: null,
  latency: {},
  noise: null,
};

export const PREFS_KEY = 'lightwake.studio.prefs.v1';

export interface KeyValueStorage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export function loadPrefs(storage: KeyValueStorage | null): StudioPrefs {
  if (!storage) return { ...DEFAULT_PREFS };
  try {
    const raw = storage.getItem(PREFS_KEY);
    if (!raw) return { ...DEFAULT_PREFS };
    const parsed = JSON.parse(raw) as Partial<StudioPrefs>;
    return { ...DEFAULT_PREFS, ...parsed, latency: { ...(parsed.latency ?? {}) } };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function savePrefs(storage: KeyValueStorage | null, prefs: StudioPrefs): void {
  if (!storage) return;
  try {
    storage.setItem(PREFS_KEY, JSON.stringify(prefs));
  } catch {
    // Storage full or blocked: the settings simply do not persist.
  }
}

/** Latency depends on the pair of devices, so it is stored per microphone and output. */
export function deviceKey(micId: string | null, sinkId: string | null): string {
  return `${micId ?? 'default'}|${sinkId ?? 'default'}`;
}

export function withLatency(
  prefs: StudioPrefs,
  micId: string | null,
  sinkId: string | null,
  record: LatencyRecord,
): StudioPrefs {
  return { ...prefs, latency: { ...prefs.latency, [deviceKey(micId, sinkId)]: record } };
}

export function latencyFor(
  prefs: StudioPrefs,
  micId: string | null,
  sinkId: string | null,
): LatencyRecord | null {
  return prefs.latency[deviceKey(micId, sinkId)] ?? null;
}

/** Median of the readings, so one bad clap does not move the result. */
export function median(values: readonly number[]): number {
  if (values.length === 0) return Number.NaN;
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2
    ? (sorted[mid] as number)
    : ((sorted[mid - 1] as number) + (sorted[mid] as number)) / 2;
}

/**
 * Onsets in a recording: the times (seconds) where the level first jumps above `thresholdDb`
 * after at least `minGapS` of calm. Used to find the claps of the clap test.
 */
export function detectOnsets(
  samples: Float32Array,
  sampleRate: number,
  opts: { thresholdDb?: number; minGapS?: number; max?: number } = {},
): number[] {
  const threshold = 10 ** ((opts.thresholdDb ?? -30) / 20);
  const minGap = Math.round((opts.minGapS ?? 0.4) * sampleRate);
  const out: number[] = [];
  let lastAbove = -Infinity;
  let armed = true;
  for (let i = 0; i < samples.length; i++) {
    const v = Math.abs(samples[i] as number);
    if (v >= threshold) {
      if (armed && i - lastAbove >= minGap) {
        out.push(i / sampleRate);
        if (opts.max && out.length >= opts.max) break;
      }
      lastAbove = i;
      armed = false;
    } else if (i - lastAbove >= minGap) {
      armed = true;
    }
  }
  return out;
}

/** A short noise burst (white, Hann-windowed) for the loopback test: it correlates sharply. */
export function makeBurst(
  sampleRate: number,
  durationS = 0.05,
  seed = 12345,
): Float32Array<ArrayBuffer> {
  const n = Math.max(1, Math.round(sampleRate * durationS));
  const out = new Float32Array(n);
  let state = seed >>> 0;
  for (let i = 0; i < n; i++) {
    state = (Math.imul(state, 1664525) + 1013904223) >>> 0;
    const noise = state / 0x80000000 - 1;
    const window = 0.5 * (1 - Math.cos((2 * Math.PI * i) / Math.max(1, n - 1)));
    out[i] = noise * window * 0.5;
  }
  return out;
}

/** A buffer of `lengthS` seconds with `burst` placed at `atS` (the reference for correlation). */
export function referenceSignal(
  burst: Float32Array,
  sampleRate: number,
  lengthS: number,
  atS: number,
): Float32Array {
  const out = new Float32Array(Math.round(lengthS * sampleRate));
  out.set(
    burst.subarray(0, Math.max(0, out.length - Math.round(atS * sampleRate))),
    Math.round(atS * sampleRate),
  );
  return out;
}

/** Position of a dBFS value on a −60..0 meter, 0..1. */
export function meterFraction(db: number, minDb = -60): number {
  if (!Number.isFinite(db)) return 0;
  return Math.min(1, Math.max(0, (db - minDb) / -minDb));
}

/** Milliseconds, rounded, for display. */
export const toMs = (seconds: number): number => Math.round(seconds * 1000);
