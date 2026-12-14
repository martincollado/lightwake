// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · Listening to the timeline: the pure part. Turns the timeline view into a plan (which file
// starts when, from where in it, with which gain automation) that the Web Audio engine
// (`audioEngine.ts`) schedules, plus the peaks maths for the waveforms and the transport clock.
// The mix maths is the runner's: cosine ducking and no-music spans from `musicGain`, cue gain from
// the measured level, linear fades. Nothing here touches the browser.
import { type AudioTimeline, type AudioVoiceClip, LANES, type Lane, musicGain } from './audio.ts';

/** A point of gain automation in timeline seconds (linear gain, 1 = unity). */
export interface GainPoint {
  t: number;
  g: number;
}

export interface ScheduledClip {
  key: string;
  lane: Lane;
  assetId: string;
  /** Timeline second where it starts sounding, and where it stops. */
  start_s: number;
  end_s: number;
  /** Where in the file the sound at `start_s` is. */
  offset_s: number;
  gain: GainPoint[];
  /**
   * May the browser use the Opus listening rendition? Only for effects and ambiences: the worker
   * loudness-normalises the voice and music renditions, which would undo the mix's own levels,
   * so those play from the original file.
   */
  listening: boolean;
}

export type Auditioned =
  | { kind: 'voice'; id: string }
  | { kind: 'cue'; id: string }
  | { kind: 'segment'; id: string }
  | { kind: 'take'; blockId: string; takeId: string };

export const dbToGain = (db: number): number => 10 ** (db / 20);

/** The click guard on voice clips and cues without fades. */
const EDGE_S = 0.01;
/** Resolution of the sampled music envelope. */
const GRID_S = 0.25;

const round = (v: number) => Math.round(v * 1e4) / 1e4;

/** Linear fade in and out around a constant level, as a list of points over [start, end]. */
export function fadePoints(
  start: number,
  end: number,
  fadeIn: number,
  fadeOut: number,
  level = 1,
): GainPoint[] {
  const len = Math.max(0, end - start);
  const fi = Math.min(Math.max(fadeIn, 0), len);
  const fo = Math.min(Math.max(fadeOut, 0), len - fi);
  const pts: GainPoint[] = [{ t: start, g: fi > 0 ? 0 : level }];
  if (fi > 0) pts.push({ t: start + fi, g: level });
  if (fo > 0) pts.push({ t: end - fo, g: level });
  pts.push({ t: end, g: fo > 0 ? 0 : level });
  return dedupe(pts);
}

function dedupe(points: GainPoint[]): GainPoint[] {
  const out: GainPoint[] = [];
  for (const p of points.sort((a, b) => a.t - b.t)) {
    const last = out[out.length - 1];
    if (last && Math.abs(last.t - p.t) < 1e-6) out[out.length - 1] = p;
    else out.push({ t: round(p.t), g: round(p.g) });
  }
  return out;
}

/** Gain of an automation at `t` (linear between points, flat outside). */
export function gainAt(points: readonly GainPoint[], t: number): number {
  if (points.length === 0) return 1;
  const first = points[0] as GainPoint;
  if (t <= first.t) return first.g;
  for (let i = 1; i < points.length; i++) {
    const a = points[i - 1] as GainPoint;
    const b = points[i] as GainPoint;
    if (t <= b.t) return b.t === a.t ? b.g : a.g + ((b.g - a.g) * (t - a.t)) / (b.t - a.t);
  }
  return (points[points.length - 1] as GainPoint).g;
}

/** The music segment's own fades times the ducking and no-music envelope, sampled. */
function musicPoints(
  view: Pick<AudioTimeline, 'ducks' | 'spans' | 'mix'>,
  start: number,
  end: number,
  fadeIn: number,
  fadeOut: number,
  gainDb: number,
  ducking: boolean,
): GainPoint[] {
  const base = fadePoints(start, end, fadeIn, fadeOut, dbToGain(gainDb));
  if (!ducking) return base;
  const times = new Set<number>(base.map((p) => p.t));
  for (let t = Math.ceil(start / GRID_S) * GRID_S; t < end; t += GRID_S) times.add(round(t));
  return [...times]
    .sort((a, b) => a - b)
    .map((t) => ({ t, g: round(gainAt(base, t) * musicGain(view, t)) }));
}

/**
 * Where a voice clip sounds: with the trimmed source window (`src_in_s`, `src_length_s`) the clip sits
 * at `file_start_s + src_in_s` and plays that stretch of the file; without it (older servers) the
 * placed `start_s`..`end_s` is the window. The recording's pre-roll and tail never sound.
 */
export function voiceWindow(
  c: Pick<AudioVoiceClip, 'file_start_s' | 'start_s' | 'end_s' | 'src_in_s' | 'src_length_s'>,
): { start_s: number; end_s: number; offset_s: number } {
  if (c.src_in_s != null && c.src_length_s != null) {
    const start = c.file_start_s + c.src_in_s;
    return { start_s: start, end_s: start + c.src_length_s, offset_s: Math.max(0, c.src_in_s) };
  }
  return {
    start_s: c.start_s,
    end_s: c.end_s,
    offset_s: Math.max(0, round(c.start_s - c.file_start_s)),
  };
}

/** The click guard at the edges of a muted stretch (the domain mix's punch-in crossfade). */
const PUNCH_FADE_S = 0.01;

/** `points` silenced over the timeline ranges `mutes`, with a short ramp at each edge. */
export function muteRanges(
  points: readonly GainPoint[],
  mutes: readonly (readonly [number, number])[],
): GainPoint[] {
  let out = [...points];
  const lo = out[0]?.t ?? 0;
  const hi = out[out.length - 1]?.t ?? 0;
  for (const [from, to] of mutes) {
    const a = Math.max(from, lo);
    const b = Math.min(to, hi);
    if (b <= a) continue;
    const f = Math.min(PUNCH_FADE_S, (b - a) / 2);
    const before = gainAt(out, a - f);
    const after = gainAt(out, b + f);
    out = [
      ...out.filter((p) => p.t < a - f || p.t > b + f),
      { t: a - f, g: before },
      { t: a, g: 0 },
      { t: b, g: 0 },
      { t: b + f, g: after },
    ].sort((x, y) => x.t - y.t);
  }
  return dedupe(out);
}

const num = (v: number | null | undefined, fallback = 0) => (v == null ? fallback : v);

/** Every clip of the timeline that has a file, in timeline time. Clips without one are skipped. */
export function buildPlan(
  view: Pick<AudioTimeline, 'voice' | 'cues' | 'music' | 'ducks' | 'spans' | 'mix'>,
  { ducking = true }: { ducking?: boolean } = {},
): ScheduledClip[] {
  const out: ScheduledClip[] = [];
  // a punch-in plays over its mother, which is silent there (as `guide_mix.build_plan` does)
  const punched = new Map<string, [number, number][]>();
  for (const block of view.voice) {
    for (const c of block.clips ?? []) {
      if (!c.punch_of || !c.asset_id || c.end_s <= c.start_s) continue;
      punched.set(c.punch_of, [...(punched.get(c.punch_of) ?? []), [c.start_s, c.end_s]]);
    }
  }
  for (const block of view.voice) {
    if (block.placed === null) continue;
    for (const [i, c] of (block.clips ?? []).entries()) {
      if (!c.asset_id) continue;
      const win = voiceWindow(c);
      if (win.end_s <= win.start_s) continue;
      const mutes = c.punch_of ? [] : (punched.get(c.take_id) ?? []);
      out.push({
        key: `voice:${block.id}:${i}`,
        lane: 'voice',
        assetId: c.asset_id,
        start_s: win.start_s,
        end_s: win.end_s,
        offset_s: win.offset_s,
        gain: muteRanges(fadePoints(win.start_s, win.end_s, EDGE_S, EDGE_S), mutes),
        listening: false,
      });
    }
  }
  for (const c of view.cues) {
    if (!c.asset_id || c.end_s <= c.start_s) continue;
    out.push({
      key: `cue:${c.id}`,
      lane: c.lane,
      assetId: c.asset_id,
      start_s: c.start_s,
      end_s: c.end_s,
      offset_s: 0,
      listening: true,
      gain: fadePoints(
        c.start_s,
        c.end_s,
        Math.max(c.fade_in_s, EDGE_S),
        Math.max(c.fade_out_s, EDGE_S),
        dbToGain(num(c.gain_db)),
      ),
    });
  }
  for (const g of view.music.segments) {
    if (!g.asset_id || g.end_s <= g.start_s) continue;
    out.push({
      key: `segment:${g.id}`,
      lane: 'music',
      assetId: g.asset_id,
      start_s: g.start_s,
      end_s: g.end_s,
      offset_s: g.source_start_s,
      gain: musicPoints(view, g.start_s, g.end_s, g.fade_in_s, g.fade_out_s, g.gain_db, ducking),
      listening: false,
    });
  }
  return out.sort((a, b) => a.start_s - b.start_s || a.key.localeCompare(b.key));
}

/** The clips of one item, for listening to just that (music without the ducking). */
export function auditionPlan(view: AudioTimeline, what: Auditioned): ScheduledClip[] {
  switch (what.kind) {
    case 'voice': {
      const block = view.voice.find((v) => v.id === what.id);
      return block ? buildPlan({ ...view, voice: [block], cues: [], music: noMusic }) : [];
    }
    case 'cue': {
      const cue = view.cues.find((c) => c.id === what.id);
      return cue ? buildPlan({ ...view, voice: [], cues: [cue], music: noMusic }) : [];
    }
    case 'segment': {
      const segment = view.music.segments.find((s) => s.id === what.id);
      return segment
        ? buildPlan(
            { ...view, voice: [], cues: [], music: { segments: [segment], audible: [] } },
            { ducking: false },
          )
        : [];
    }
    case 'take': {
      const take = view.voice
        .find((v) => v.id === what.blockId)
        ?.takes.find((t) => t.id === what.takeId);
      if (!take?.asset_id || take.duration_s <= 0) return [];
      return [
        {
          key: `take:${take.id}`,
          lane: 'voice',
          assetId: take.asset_id,
          start_s: 0,
          end_s: take.duration_s,
          offset_s: 0,
          gain: fadePoints(0, take.duration_s, EDGE_S, EDGE_S),
          listening: false,
        },
      ];
    }
  }
}

const noMusic = { segments: [], audible: [] };

/** Where an audition starts on the ruler: its first clip (a take plays from 0). */
export const planStart = (plan: readonly ScheduledClip[]): number =>
  plan.reduce((min, c) => Math.min(min, c.start_s), Number.POSITIVE_INFINITY);
export const planEnd = (plan: readonly ScheduledClip[]): number =>
  plan.reduce((max, c) => Math.max(max, c.end_s), 0);

/** What still sounds from `from` on: clips already over are dropped, a running one is cut. */
export function trimPlan(plan: readonly ScheduledClip[], from: number): ScheduledClip[] {
  const out: ScheduledClip[] = [];
  for (const c of plan) {
    if (c.end_s <= from) continue;
    if (c.start_s >= from) {
      out.push(c);
      continue;
    }
    out.push({
      ...c,
      start_s: from,
      offset_s: c.offset_s + (from - c.start_s),
      gain: [{ t: from, g: gainAt(c.gain, from) }, ...c.gain.filter((p) => p.t > from)],
    });
  }
  return out;
}

// ── Mute and solo ───────────────────────────────────────────────────────────

export interface LaneState {
  muted: ReadonlySet<Lane>;
  solo: ReadonlySet<Lane>;
}

/** With any solo on, only the soloed lanes sound; mute always wins. */
export function laneAudible(lane: Lane, { muted, solo }: LaneState): boolean {
  if (muted.has(lane)) return false;
  return solo.size === 0 || solo.has(lane);
}

export function toggled<T>(set: ReadonlySet<T>, value: T): Set<T> {
  const next = new Set(set);
  if (!next.delete(value)) next.add(value);
  return next;
}

/** Lanes that have at least one clip with a file (the rest show «sin audio»). */
export function lanesWithAudio(plan: readonly ScheduledClip[]): Set<Lane> {
  return new Set(plan.map((c) => c.lane).filter((l) => LANES.includes(l)));
}

// ── Peaks ───────────────────────────────────────────────────────────────────

export const PEAKS_PER_S = 40;

/** Max absolute sample per bucket across the channels. */
export function computePeaks(
  channels: readonly Float32Array[],
  sampleRate: number,
  perSecond = PEAKS_PER_S,
): Float32Array {
  const length = channels[0]?.length ?? 0;
  const size = Math.max(1, Math.floor(sampleRate / perSecond));
  const buckets = Math.ceil(length / size);
  const peaks = new Float32Array(buckets);
  for (const ch of channels) {
    for (let b = 0; b < buckets; b++) {
      const to = Math.min(length, (b + 1) * size);
      let max = peaks[b] as number;
      for (let i = b * size; i < to; i++) {
        const v = Math.abs(ch[i] as number);
        if (v > max) max = v;
      }
      peaks[b] = max;
    }
  }
  return peaks;
}

/** `bars` values (max of the peaks under each) for the file window [fromS, toS]. */
export function windowPeaks(
  peaks: Float32Array,
  fromS: number,
  toS: number,
  bars: number,
  perSecond = PEAKS_PER_S,
): Float32Array {
  const out = new Float32Array(Math.max(0, bars));
  if (bars <= 0 || toS <= fromS) return out;
  const span = (toS - fromS) * perSecond;
  for (let i = 0; i < bars; i++) {
    const a = Math.floor(fromS * perSecond + (i * span) / bars);
    const b = Math.max(a + 1, Math.ceil(fromS * perSecond + ((i + 1) * span) / bars));
    let max = 0;
    for (let k = Math.max(0, a); k < Math.min(peaks.length, b); k++) {
      const v = peaks[k] as number;
      if (v > max) max = v;
    }
    out[i] = max;
  }
  return out;
}

// ── Transport clock ─────────────────────────────────────────────────────────

/** `m:ss.t`, or `h:mm:ss.t` from one hour; negatives and NaN read as zero. */
export function formatTransport(seconds: number): string {
  const safe = Number.isFinite(seconds) && seconds > 0 ? seconds : 0;
  const tenths = Math.floor(safe * 10);
  const total = Math.floor(tenths / 10);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, '0');
  const t = tenths % 10;
  return h > 0 ? `${h}:${String(m).padStart(2, '0')}:${s}.${t}` : `${m}:${s}.${t}`;
}

/** Clamp a click on the ruler (pixels from the start of the time area) to a time. */
export function seekTime(x: number, pxPerSecond: number, duration: number): number {
  if (!(pxPerSecond > 0)) return 0;
  return Math.min(Math.max(0, x / pxPerSecond), Math.max(0, duration));
}

/**
 * Where to scroll so the playhead stays in sight: null when it already is. Smooth following keeps
 * it at 40% of the visible area; with reduced motion it only jumps a page when it leaves the area.
 */
export function followScroll(
  playheadX: number,
  scrollLeft: number,
  visible: number,
  { reduced, margin = 48 }: { reduced: boolean; margin?: number },
): number | null {
  const inView = playheadX >= scrollLeft + margin && playheadX <= scrollLeft + visible - margin;
  if (reduced) return inView ? null : Math.max(0, playheadX - visible * 0.2);
  const target = Math.max(0, playheadX - visible * 0.4);
  return playheadX - scrollLeft > visible * 0.4 || !inView ? target : null;
}
