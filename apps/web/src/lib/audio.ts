// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · Audio timeline: the shape of `GET /v1/projects/{ref}/audio` and the pure geometry the
// island draws with. Times are seconds. The server computes the voice placement, ducking spans,
// cue gain and the sounds to record; here we only turn them into pixels (and sample the music
// envelope with the same cosine ramps as the runner, `lightwake_domain.audio`).

export type Lane = 'voice' | 'real_sound' | 'ambience_1' | 'music' | 'ambience_2';
export const LANES: readonly Lane[] = ['voice', 'real_sound', 'ambience_1', 'music', 'ambience_2'];

export type CueKind = 'effect' | 'ambience' | 'room_tone';
export type SpanKind = 'no_music' | 'real_sound_only' | 'silence';
export type MarkerKind = 'part' | 'moment' | 'title' | 'note';

export interface AudioTake {
  id: string;
  voice: string;
  duration_s: number;
  active: boolean;
  /** The stored recording; null when the take has no file yet. */
  asset_id?: string | null;
}

/**
 * One placed voice clip of a block. `file_start_s` is where its FILE starts on the timeline;
 * `start_s`..`end_s` is the voice window inside it (what sounds and what ducks the music).
 */
export interface AudioVoiceClip {
  take_id: string;
  asset_id: string | null;
  cue: string | null;
  /** The mother take this clip punches into; the mother is silent over its range. */
  punch_of?: string | null;
  file_start_s: number;
  start_s: number;
  end_s: number;
  /**
   * The trimmed source window (later API): where in the FILE the sound starts and how long it
   * lasts. Absent on older servers, then `start_s`..`end_s` is the window.
   */
  src_in_s?: number;
  src_length_s?: number;
  /** Where that piece starts on the project clock (`file_start_s + src_in_s`). */
  play_start_s?: number;
  fade_in_s?: number;
  fade_out_s?: number;
}

/** A narrator of the workspace as a block or cue shows it (E110f). */
export interface NarratorBrief {
  id: string;
  name: string;
  kind: 'human' | 'ai';
  ai_model: string | null;
  archived: boolean;
}

export interface AudioVoice {
  id: string;
  code: string;
  text: string;
  lead_s: number | null;
  duck_db: number | null;
  alternative_of: string | null;
  shots: string[];
  hole: { start_s: number; end_s: number } | null;
  placed: { start_s: number; end_s: number } | null;
  active_take_id: string | null;
  takes: AudioTake[];
  clips?: AudioVoiceClip[];
  /** Who wrote the text, not who speaks it (ADR-058). Optional: an older API omits it. */
  author?: string | null;
  narrator?: NarratorBrief | null;
  /** The narrator that applies (its own, else the project's) and where it comes from (ADR-058). */
  voice_narrator?: NarratorBrief | null;
  narrator_source?: 'cue' | 'block' | 'project' | null;
  /** The takes of this block that have a narrator of their own. */
  cue_narrators?: { code: string; narrator: NarratorBrief }[];
}

export interface AudioDuck {
  block: string;
  start_s: number;
  end_s: number;
  duck_db: number;
  ramp_from_s: number;
  ramp_to_s: number;
}

export interface AudioCue {
  id: string;
  code: string;
  kind: CueKind;
  lane: Lane;
  name: string;
  start_s: number;
  end_s: number;
  target_lufs: number;
  max_gain_db: number;
  fade_in_s: number;
  fade_out_s: number;
  record_real: boolean;
  anchor_shot: string | null;
  has_asset: boolean;
  asset_id?: string | null;
  measured_lufs: number | null;
  gain_db: number | null;
  gain_capped: boolean | null;
  note: string | null;
}

/** Every music piece of the project (active or not): the versions you can audition and activate. */
export interface MusicVersion {
  id: string;
  name: string;
  active: boolean;
  asset_id: string | null;
  generation_id: string | null;
  playable: boolean;
  created_at: string | null;
}

/** A generated sound effect waiting for its cue; `active` when the cue already uses it. */
export interface CueVersion {
  asset_id: string;
  generation_id: string;
  active: boolean;
  created_at: string | null;
}

export interface AudioSegment {
  id: string;
  piece_id: string;
  piece: string;
  asset_id?: string | null;
  source_start_s: number;
  source_end_s: number;
  start_s: number;
  end_s: number;
  gain_db: number;
  fade_in_s: number;
  fade_out_s: number;
  note: string | null;
}

export interface AudioSpan {
  id: string;
  kind: SpanKind;
  start_s: number;
  end_s: number;
  name: string | null;
}

export interface AudioMarker {
  id: string;
  time_s: number;
  kind: MarkerKind;
  color: string;
  name: string;
  note: string | null;
  highlighted: boolean;
}

export interface AudioMix {
  duck_db: number;
  ramp_before_s: number;
  ramp_after_s: number;
  out_ramp_in_s: number;
  out_ramp_out_s: number;
  limiter: number;
  voice_lufs: number | null;
  mix_lufs: number;
  true_peak_db: number;
}

export interface MixReport {
  package_id: string;
  at: string | null;
  dry_run: boolean;
  voice_vs_bed: {
    block: string;
    voice_lufs: number;
    bed_lufs: number;
    voice_minus_bed_db: number;
  }[];
  measurements: Record<string, number>;
  /** Plain strings, or coded ones such as `{ code: 'mix.head_silence', seconds: 2.3 }`. */
  warnings: MixWarningRaw[];
}

export type MixWarningRaw =
  | string
  | { code: string; seconds?: number; at_s?: number; first?: string; [extra: string]: unknown };

export interface ToRecord {
  text: string;
  source: 'shot' | 'cue' | 'extra';
  refs: string[];
}

export interface MixCheck {
  duration_s: number;
  first_sound_s: number;
  last_sound_s: number;
  head_silence_s: number;
  tail_silence_s: number;
  warnings: { code: string; seconds: number }[];
}

export interface AudioTimeline {
  fps: number;
  duration_s: number;
  content_end_s: number | null;
  lanes: Lane[];
  /** Timed shots; place and the active frame feed the animatic monitor (E110i). */
  shots: {
    code: string;
    start_s: number;
    end_s: number;
    place?: string | null;
    frame_asset_id?: string | null;
  }[];
  voice: AudioVoice[];
  ducks: AudioDuck[];
  cues: AudioCue[];
  music: {
    segments: AudioSegment[];
    audible: { segment_id: string; start_s: number; end_s: number }[];
  };
  spans: AudioSpan[];
  markers: AudioMarker[];
  mix: AudioMix;
  mix_report: MixReport | null;
  /** Head and tail silence of the planned mix; null when nothing sounds. */
  mix_check?: MixCheck | null;
  /** The stored reference-mix audio, when the runner uploaded one. */
  mix_file?: { asset_id: string; duration_s: number | null } | null;
  pieces: { id: string; name: string }[];
  music_versions?: MusicVersion[];
  /** Keyed by cue id. */
  cue_versions?: Record<string, CueVersion[]>;
  to_record: ToRecord[];
  /** The live narrators a picker offers; absent on an older API. */
  narrators?: NarratorBrief[];
  /** Who narrates what no block or take names, and the revision its write is guarded with. */
  default_narrator?: NarratorBrief | null;
  project_updated_at?: string;
}

export interface CuePatch {
  target_lufs?: number;
  max_gain_db?: number;
  fade_in_s?: number;
  fade_out_s?: number;
  record_real?: boolean;
  note?: string | null;
}

export interface SegmentBody {
  piece_id?: string;
  source_start_s: number;
  source_end_s: number;
  start_s: number;
  gain_db: number;
  fade_in_s: number;
  fade_out_s: number;
  note?: string | null;
}

export type SegmentPatch = Partial<Omit<SegmentBody, 'piece_id'>>;

// ── Geometry ────────────────────────────────────────────────────────────────

/** Zoom steps in pixels per second. */
export const ZOOM_STEPS = [4, 6, 8, 12, 16, 24, 32] as const;
export const DEFAULT_ZOOM = 2; // index into ZOOM_STEPS (8 px/s)

/** Tick spacing in seconds: the smallest nice step that keeps labels about 64 px apart. */
export function tickStep(pxPerSecond: number, minGapPx = 64): number {
  const steps = [1, 2, 5, 10, 15, 30, 60, 120, 300];
  return steps.find((s) => s * pxPerSecond >= minGapPx) ?? 600;
}

export function ticks(durationS: number, step: number): number[] {
  const out: number[] = [];
  for (let t = 0; t <= durationS; t += step) out.push(t);
  return out;
}

export interface Box {
  left: number;
  width: number;
}

/** Pixel box of a time range, never thinner than `minWidth` so short cues stay clickable. */
export function box(startS: number, endS: number, pxPerSecond: number, minWidth = 14): Box {
  return {
    left: Math.round(startS * pxPerSecond),
    width: Math.max(minWidth, Math.round((endS - startS) * pxPerSecond)),
  };
}

// ── Music envelope (same maths as lightwake_domain.audio.Envelope) ─────────────

export function cosineRamp(
  t: number,
  start: number,
  end: number,
  before: number,
  after: number,
): number {
  if (t >= start && t <= end) return 1;
  if (t < start) {
    return before > 0 && t > start - before
      ? 0.5 * (1 + Math.cos((Math.PI * (start - t)) / before))
      : 0;
  }
  return after > 0 && t < end + after ? 0.5 * (1 + Math.cos((Math.PI * (t - end)) / after)) : 0;
}

/** Music gain (0..1) at `t`: ducking under the placed voices, silence in no-music spans. */
export function musicGain(view: Pick<AudioTimeline, 'ducks' | 'spans' | 'mix'>, t: number): number {
  const { mix } = view;
  let db = 0;
  for (const d of view.ducks) {
    const ramp = cosineRamp(t, d.start_s, d.end_s, mix.ramp_before_s, mix.ramp_after_s);
    db = Math.min(db, d.duck_db * ramp);
  }
  let out = 0;
  for (const s of view.spans) {
    if (s.kind !== 'no_music') continue;
    out = Math.max(out, cosineRamp(t, s.start_s, s.end_s, mix.out_ramp_in_s, mix.out_ramp_out_s));
  }
  return 10 ** (db / 20) * (1 - out);
}

/** SVG polyline points for the envelope, `height` px tall (gain 1 on top, 0 at the bottom). */
export function envelopePoints(
  view: Pick<AudioTimeline, 'ducks' | 'spans' | 'mix' | 'duration_s'>,
  pxPerSecond: number,
  height: number,
  stepS = 0.5,
): string {
  const pts: string[] = [];
  for (let t = 0; t <= view.duration_s + stepS; t += stepS) {
    const x = Math.round(t * pxPerSecond * 10) / 10;
    const y = Math.round((1 - musicGain(view, t)) * height * 10) / 10;
    pts.push(`${x},${y}`);
  }
  return pts.join(' ');
}

/** Marker colours are Resolve's names; unknown ones fall back to the note colour. */
export type MarkerTone = 'info' | 'warn' | 'destructive' | 'purple' | 'muted';
export function markerTone(color: string): MarkerTone {
  switch (color.toLowerCase()) {
    case 'blue':
      return 'info';
    case 'yellow':
      return 'warn';
    case 'red':
      return 'destructive';
    case 'purple':
      return 'purple';
    default:
      return 'muted';
  }
}
