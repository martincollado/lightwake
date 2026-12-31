// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio (E50–E53): the shape of `GET /v1/projects/{ref}/studio`, the typed client for its
// routes and the pure helpers the islands draw with. Times are seconds on the project timeline
// (absolute) unless a field says otherwise; the server computes cue codes, states and placement.

import type { Api } from './api.ts';
import type { NarratorBrief } from './audio.ts';

export type CueState = 'retake' | 'chosen' | 'recorded' | 'block_take' | 'empty';
export type TakeSource = 'generated' | 'uploaded' | 'recorded';
export type Placement = 'measured' | 'rule';
export type MarkKind = 'pause' | 'long_pause' | 'breath';

export interface CueMark {
  /** Character offset into the BLOCK text. */
  pos: number;
  kind: MarkKind;
}

export interface TakeCapture {
  method: 'worklet' | 'mediarecorder';
  lossy: boolean;
  sample_rate: number;
  bit_depth: number;
  channels: number;
  settings: Record<string, unknown>;
  device_label: string;
  user_agent: string;
  latency_s: number;
  latency_method: 'loopback' | 'clap' | 'estimated';
  hole_duration_s: number;
  preroll_s: number;
  /** Punch-in child: its file start minus its mother's file start, as recorded. */
  parent_offset_s?: number;
}

export interface TakeMeasurements {
  peak_dbfs?: number;
  true_peak_dbfs?: number;
  lufs?: number;
  noise_floor_dbfs?: number;
  clipped_samples?: number;
  speech_start_s?: number;
  speech_end_s?: number;
  measured_at?: string;
}

export interface StudioTake {
  id: string;
  number: number | null;
  source: TakeSource;
  placement: Placement;
  voice: string;
  asset_id: string | null;
  /** The generation behind an AI take (`source === 'generated'`); absent on older servers. */
  generation_id?: string | null;
  /** What of the file plays in the mix (voice window + handle); absent on older servers. */
  play?: {
    src_in_s: number;
    length_s: number;
    start_s: number;
    fade_in_s: number;
    fade_out_s: number;
  } | null;
  duration_s: number;
  slot_offset_s: number | null;
  speech_start_s: number | null;
  speech_end_s: number | null;
  file_start_s: number | null;
  placed: { start_s: number; end_s: number } | null;
  active: boolean;
  needs_review: boolean;
  lossy: boolean;
  latency_estimated: boolean;
  capture: Partial<TakeCapture> | null;
  measurements: TakeMeasurements | null;
  note: string | null;
  director_note: string | null;
  direction_given: string | null;
  created_at: string;
  /** Set by the server when the cuts changed after this take was recorded. */
  stale?: 'recorded_before_split' | 'recorded_before_merge' | null;
  punch_in_s?: number | null;
  punch_out_s?: number | null;
  children: StudioTake[];
}

export interface StudioCue {
  id: string;
  /** Revision of the stored cue (null while it only exists as the whole-text cue of a block). */
  updated_at?: string | null;
  code: string;
  order: number;
  index: number;
  total: number;
  text_start: number;
  text_end: number;
  text: string;
  lines: number;
  speaker: string | null;
  direction: string | null;
  marks: CueMark[];
  retake_request: string | null;
  /** This take's own narrator (overrides the block's). */
  narrator_id?: string | null;
  narrator?: NarratorBrief | null;
  /** Who records it: its own narrator, else the block's, else the project's (ADR-058). */
  voice_narrator?: NarratorBrief | null;
  narrator_source?: 'cue' | 'block' | 'project' | null;
  tc_in_s: number | null;
  tc_out_s: number | null;
  tc_estimated: boolean;
  state: CueState;
  takes: StudioTake[];
}

export interface StudioShot {
  code: string;
  start_s: number | null;
  end_s: number | null;
  place: string | null;
  frame_asset_id: string | null;
}

/** A span on a mix lane (music A4, ambience A3/A5), in absolute project seconds. */
export interface StudioSpan {
  start_s: number;
  end_s: number;
  label: string;
  lane?: 'A3' | 'A5';
}

export interface StudioBlock {
  id: string;
  code: string;
  text: string;
  note: string | null;
  author: string | null;
  narrator_id?: string | null;
  narrator?: NarratorBrief | null;
  voice_narrator?: NarratorBrief | null;
  narrator_source?: 'cue' | 'block' | 'project' | null;
  alternative_of: string | null;
  hole: { start_s: number; end_s: number } | null;
  cues: StudioCue[];
  block_takes: StudioTake[];
  warnings: string[];
  resolution?: string;
  shots?: StudioShot[];
}

export interface StudioSummary {
  cues: number;
  chosen: number;
  retake: number;
  recorded: number;
  block_take: number;
  empty: number;
}

export interface StudioView {
  project: { slug: string; title: string; fps: number; duration_s?: number };
  music?: StudioSpan[];
  ambience?: StudioSpan[];
  vision: { body_md: string; updated_at: string } | null;
  summary: StudioSummary;
  blocks: StudioBlock[];
  /** The live narrators a picker offers; absent on an older API. */
  narrators?: NarratorBrief[];
}

export interface HistoryEntry {
  at: string;
  actor_email?: string | null;
  actor?: string | null;
  action: string;
  target: string;
  detail?: unknown;
}

export interface CuePatch {
  /** The `updated_at` the sheet read: a newer cue answers 409 `stale` (ADR-038 §3). */
  expected_updated_at?: string | null;
  tc_in_s?: number | null;
  tc_out_s?: number | null;
  speaker?: string | null;
  /** Link the take to a narrator; null falls back to the block's. */
  narrator_id?: string | null;
  direction?: string | null;
  marks?: CueMark[];
}

export interface TakePatch {
  note?: string | null;
  director_note?: string | null;
  placement?: Placement;
}

export interface RecordedTakeBody {
  asset_id: string;
  voice: string;
  duration_s: number;
  slot_offset_s: number | null;
  capture: TakeCapture | null;
  source?: TakeSource;
  punch_of_take_id?: string;
  punch_in_s?: number;
  punch_out_s?: number;
}

const seg = (value: string) => encodeURIComponent(value);

type StudioTransport = Pick<Api, 'raw' | 'uploadAsset'>;

/** Typed client for the studio routes. Every mutation answers with the fresh view. */
export function createStudioApi(api: StudioTransport) {
  const base = (ref: string) => `/v1/projects/${seg(ref)}/studio`;
  async function json<T>(path: string, init?: RequestInit): Promise<T> {
    const response = await api.raw(path, init);
    if (response.status === 204) return undefined as T;
    return (await response.json()) as T;
  }
  const send = (method: string, body?: unknown): RequestInit => ({
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  return {
    view: (ref: string) => json<StudioView>(base(ref)),
    history: (ref: string, limit = 20) =>
      json<HistoryEntry[]>(`${base(ref)}/history?limit=${limit}`),
    split: (ref: string, block: string, position: number) =>
      json<StudioView>(`${base(ref)}/blocks/${seg(block)}/split`, send('POST', { position })),
    mergeNext: (ref: string, cue: string) =>
      json<StudioView>(`${base(ref)}/cues/${seg(cue)}/merge-next`, send('POST')),
    patchCue: (ref: string, cue: string, patch: CuePatch) =>
      json<StudioView>(`${base(ref)}/cues/${seg(cue)}`, send('PATCH', patch)),
    requestRetake: (ref: string, cue: string, takeId: string, text: string) =>
      json<StudioView>(
        `${base(ref)}/cues/${seg(cue)}/retake`,
        send('POST', { take_id: takeId, text }),
      ),
    addTake: (ref: string, cue: string, body: RecordedTakeBody) =>
      json<StudioView>(`${base(ref)}/cues/${seg(cue)}/takes`, send('POST', body)),
    choose: (ref: string, cue: string, takeId: string) =>
      json<StudioView>(`${base(ref)}/cues/${seg(cue)}/chosen`, send('PUT', { take_id: takeId })),
    /**
     * CONTRACT (studio take delete): `DELETE /v1/projects/{ref}/studio/takes/{take_id}` answers with
     * the fresh view; owner and editors only. Adjust the path here if it changes.
     */
    deleteTake: (ref: string, takeId: string) =>
      json<StudioView>(`${base(ref)}/takes/${seg(takeId)}`, send('DELETE')),
    patchTake: (ref: string, takeId: string, patch: TakePatch) =>
      json<StudioView>(`${base(ref)}/takes/${seg(takeId)}`, send('PATCH', patch)),
    keepHere: (ref: string, takeId: string) =>
      json<StudioView>(`${base(ref)}/takes/${seg(takeId)}/keep-here`, send('POST')),
    putVision: (ref: string, bodyMd: string) =>
      json<StudioView>(`${base(ref)}/vision`, send('PUT', { body_md: bodyMd })),
    /** The WAV goes up intact through the existing asset route (kind "voice"). */
    uploadVoice: (ref: string, wav: Blob, name = 'take.wav') =>
      api.uploadAsset(ref, new File([wav], name, { type: wav.type || 'audio/wav' }), 'voice'),
  };
}

export type StudioApi = ReturnType<typeof createStudioApi>;

// ── Navigation over the pautado ─────────────────────────────────────────────────

export interface FlatCue {
  cue: StudioCue;
  block: StudioBlock;
}

export function flattenCues(view: StudioView): FlatCue[] {
  return view.blocks.flatMap((block) => block.cues.map((cue) => ({ cue, block })));
}

export function findCue(view: StudioView, code: string | null | undefined): FlatCue | null {
  const all = flattenCues(view);
  return all.find((f) => f.cue.code === code) ?? null;
}

/** The cue to open: the one asked for, else the first that wants a take, else the first. */
export function pickCue(view: StudioView, code: string | null | undefined): FlatCue | null {
  const found = findCue(view, code);
  if (found) return found;
  const all = flattenCues(view);
  return (
    all.find((f) => f.cue.state === 'retake') ??
    all.find((f) => f.cue.state === 'empty') ??
    all[0] ??
    null
  );
}

export function siblingCue(view: StudioView, code: string, step: 1 | -1): FlatCue | null {
  const all = flattenCues(view);
  const at = all.findIndex((f) => f.cue.code === code);
  if (at === -1) return null;
  return all[at + step] ?? null;
}

/** Takes of a cue, newest first. */
export function takesNewestFirst(cue: StudioCue): StudioTake[] {
  return [...cue.takes].sort((a, b) => (b.number ?? 0) - (a.number ?? 0));
}

export function nextTakeNumber(cue: StudioCue): number {
  return cue.takes.reduce((max, take) => Math.max(max, take.number ?? 0), 0) + 1;
}

export function activeTake(cue: StudioCue): StudioTake | null {
  return cue.takes.find((take) => take.active) ?? null;
}

// ── Time ────────────────────────────────────────────────────────────────────────

/** `02:51,6` (minutes:seconds, one decimal). `locale` picks the decimal separator. */
export function formatTc(seconds: number | null | undefined, locale: 'es' | 'en' = 'es'): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '—';
  const tenths = Math.round(Math.max(0, seconds) * 10);
  const m = Math.floor(tenths / 600);
  const s = Math.floor((tenths % 600) / 10);
  const d = tenths % 10;
  const sep = locale === 'es' ? ',' : '.';
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}${sep}${d}`;
}

/** A clip length such as `0:10,2` (minutes, seconds, one decimal). */
export function formatClip(seconds: number | null | undefined, locale: 'es' | 'en' = 'es'): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) return '—';
  const tenths = Math.round(Math.max(0, seconds) * 10);
  const sep = locale === 'es' ? ',' : '.';
  return `${Math.floor(tenths / 600)}:${String(Math.floor((tenths % 600) / 10)).padStart(2, '0')}${sep}${tenths % 10}`;
}

/** Parses `2:51,6`, `02:51.6`, `171.6` or `171,6` into seconds; null when it is not a time. */
export function parseTc(input: string): number | null {
  const text = input.trim().replace(',', '.');
  if (text === '') return null;
  const parts = text.split(':');
  if (parts.length > 3) return null;
  let total = 0;
  for (const part of parts) {
    if (!/^\d+(\.\d+)?$/.test(part)) return null;
    total = total * 60 + Number(part);
  }
  return Math.round(total * 1000) / 1000;
}

/** Where sample 0 of a recording falls, relative to the hole start, latency already removed. */
export function slotOffsetS(input: {
  projectStartS: number;
  latencyS: number;
  holeStartS: number;
}): number {
  return Math.round((input.projectStartS - input.latencyS - input.holeStartS) * 1000) / 1000;
}

/** Project time at a context time, for a clock that read `startProjectS` at `startCtxTime`. */
export function projectTimeAt(ctxTime: number, startCtxTime: number, startProjectS: number) {
  return startProjectS + (ctxTime - startCtxTime);
}

/** The end of the recording: the exit TCR plus the tail (spec §7.1, three seconds). */
export function recordingEndS(tcOutS: number, tailS = 3): number {
  return tcOutS + tailS;
}

// ── Take text (teleprompter) ────────────────────────────────────────────────────

export type TextPart =
  | { kind: 'text'; text: string }
  | { kind: 'cut' }
  | { kind: 'mark'; mark: MarkKind };

export interface TextLine {
  parts: TextPart[];
  /** Characters of spoken text in the line (marks do not count). */
  chars: number;
}

/**
 * Splits a take's text into screen lines of at most `maxChars` characters (never inside a word),
 * and puts its marks where they fall. `textStart` is the cue's offset into the block text, so a
 * mark's `pos` (a block offset) becomes `pos - textStart` here. "[…]" cuts become a `cut` part.
 */
export function layoutTake(
  text: string,
  marks: readonly CueMark[],
  textStart: number,
  maxChars = 40,
): TextLine[] {
  const local = marks
    .map((m) => ({ at: m.pos - textStart, kind: m.kind }))
    .filter((m) => m.at >= 0 && m.at <= text.length)
    .sort((a, b) => a.at - b.at);
  // Word spans with their offsets; a mark rides on the last word that ends at or before it.
  const words: Word[] = [];
  for (const match of text.matchAll(/\S+/g)) {
    const start = match.index ?? 0;
    words.push({ text: match[0], start, end: start + match[0].length, marks: [] });
  }
  for (const m of local) {
    const owner = [...words].reverse().find((w) => w.end <= m.at);
    owner?.marks.push(m.kind);
  }
  const lines: TextLine[] = [];
  let current: Word[] = [];
  const lineLen = (ws: Word[]) =>
    ws.reduce((n, w) => n + w.text.length, 0) + Math.max(0, ws.length - 1);
  for (const word of words) {
    if (current.length > 0 && lineLen([...current, word]) > maxChars) {
      lines.push(buildLine(current));
      current = [];
    }
    current.push(word);
  }
  if (current.length > 0) lines.push(buildLine(current));
  return lines;
}

interface Word {
  text: string;
  start: number;
  end: number;
  marks: MarkKind[];
}

function buildLine(ws: Word[]): TextLine {
  const parts: TextPart[] = [];
  let chars = 0;
  const push = (s: string) => {
    s.split('[…]').forEach((piece, i) => {
      if (i > 0) parts.push({ kind: 'cut' });
      if (!piece) return;
      const last = parts[parts.length - 1];
      if (last?.kind === 'text') last.text += piece;
      else parts.push({ kind: 'text', text: piece });
    });
  };
  ws.forEach((w, i) => {
    push(i === 0 ? w.text : ` ${w.text}`);
    chars += w.text.length + (i === 0 ? 0 : 1);
    for (const mark of w.marks) parts.push({ kind: 'mark', mark });
  });
  return { parts, chars };
}

/** Index of the line being read, given how far through the take we are (0..1). */
export function activeLineIndex(lines: readonly TextLine[], fraction: number): number {
  if (lines.length === 0) return -1;
  const total = lines.reduce((n, l) => n + l.chars, 0);
  if (total === 0) return 0;
  const at = Math.min(Math.max(fraction, 0), 0.999999) * total;
  let seen = 0;
  for (let i = 0; i < lines.length; i++) {
    seen += (lines[i] as TextLine).chars;
    if (at < seen) return i;
  }
  return lines.length - 1;
}

/** How far through a take `now` is, by its TCR (0 before the entry, 1 after the exit). */
export function takeFraction(now: number, tcIn: number, tcOut: number): number {
  if (tcOut <= tcIn) return 0;
  return Math.min(1, Math.max(0, (now - tcIn) / (tcOut - tcIn)));
}

/** The gaps between words where a cue can be cut: offsets are into the block text. */
export function wordGaps(text: string, textStart: number): { word: string; endPos: number }[] {
  const out: { word: string; endPos: number }[] = [];
  for (const match of text.matchAll(/\S+/g)) {
    const start = match.index ?? 0;
    out.push({ word: match[0], endPos: textStart + start + match[0].length });
  }
  return out;
}

/** Marks: toggles `kind` at `pos`, replacing another kind that was there. */
export function toggleMark(marks: readonly CueMark[], pos: number, kind: MarkKind): CueMark[] {
  const existing = marks.find((m) => m.pos === pos);
  const rest = marks.filter((m) => m.pos !== pos);
  if (existing && existing.kind === kind) return rest;
  return [...rest, { pos, kind }].sort((a, b) => a.pos - b.pos);
}

/** The capture object stored with a recorded take (contract: `capture`). */
export function buildCapture(input: {
  method: 'worklet' | 'mediarecorder';
  lossy: boolean;
  sampleRate: number;
  settings: Record<string, unknown>;
  deviceLabel: string;
  userAgent: string;
  latencyS: number;
  latencyMethod: 'loopback' | 'clap' | 'estimated';
  holeDurationS: number;
  prerollS: number;
}): TakeCapture {
  return {
    method: input.method,
    lossy: input.lossy,
    sample_rate: input.sampleRate,
    bit_depth: input.lossy ? 0 : 24,
    channels: 1,
    settings: input.settings,
    device_label: input.deviceLabel,
    user_agent: input.userAgent,
    latency_s: input.latencyS,
    latency_method: input.latencyMethod,
    hole_duration_s: input.holeDurationS,
    preroll_s: input.prerollS,
  };
}

// ── Stage: the frame under the playhead ─────────────────────────────────────────

/** A frame through the same-origin proxy, scaled by the server (`?w=`, ADR-028). */
export function frameUrl(assetId: string, width = 960): string {
  return `/api/v1/assets/${encodeURIComponent(assetId)}?w=${width}`;
}

export interface TimedShot extends StudioShot {
  start_s: number;
  end_s: number;
}

/** Every shot of the project that has a time, in order. */
export function timedShots(view: StudioView): TimedShot[] {
  return view.blocks
    .flatMap((b) => b.shots ?? [])
    .filter((s): s is TimedShot => s.start_s !== null && s.end_s !== null)
    .sort((a, b) => a.start_s - b.start_s);
}

/** The shot at `t`; outside every shot (pre-roll, tail) the nearest one, so the stage never goes blank. */
export function shotAt(shots: readonly TimedShot[], t: number): TimedShot | null {
  let best: TimedShot | null = null;
  let bestDistance = Number.POSITIVE_INFINITY;
  for (const shot of shots) {
    if (t >= shot.start_s && t < shot.end_s) return shot;
    const distance = t < shot.start_s ? shot.start_s - t : t - shot.end_s;
    if (distance < bestDistance) {
      best = shot;
      bestDistance = distance;
    }
  }
  return best;
}

// ── Recording range (tramo) and the mini timeline ───────────────────────────────

export interface Tramo {
  startS: number;
  tcIn: number;
  tcOut: number;
  endS: number;
}

/** Fractions (0..1) of the range: where the take starts and ends, and where `now` is. */
export function tramoFractions(tramo: Tramo, now: number) {
  const total = Math.max(1e-6, tramo.endS - tramo.startS);
  const at = (t: number) => Math.min(1, Math.max(0, (t - tramo.startS) / total));
  return { enter: at(tramo.tcIn), exit: at(tramo.tcOut), now: at(now) };
}

/** Position of a span inside a window as percentages, or null when it does not overlap. */
export function spanRect(
  startS: number,
  endS: number,
  window: { from: number; to: number },
): { left: number; width: number } | null {
  const total = window.to - window.from;
  if (total <= 0 || endS <= window.from || startS >= window.to) return null;
  const a = Math.max(startS, window.from);
  const b = Math.min(endS, window.to);
  return { left: ((a - window.from) / total) * 100, width: ((b - a) / total) * 100 };
}

/** The slice of the timeline the mini view shows around a cue: pre-roll before, tail after. */
export function miniWindow(
  tcIn: number,
  tcOut: number,
  durationS?: number,
  preS = 5,
  tailS = 3,
): { from: number; to: number } {
  const from = Math.max(0, tcIn - preS);
  const to = Math.max(from + 1, durationS ? Math.min(durationS, tcOut + tailS) : tcOut + tailS);
  return { from, to };
}

// ── Backend warnings (plain English strings) in the interface language ──────────

export interface WarningCopy {
  noTake: string;
  holeChanged: string;
  textChanged: string;
}

/** Known server warnings by pattern; anything else is shown as the server wrote it. */
export function localizeWarning(raw: string, copy: WarningCopy): string {
  const fill = (text: string, values: Record<string, string>) =>
    text.replace(/\{(\w+)\}/g, (_, k: string) => values[k] ?? '');
  if (raw === 'the text changed since the cuts were made') return copy.textChanged;
  const none = /^(V\d+(?:\.\d+)?) has no take$/.exec(raw);
  if (none) return fill(copy.noTake, { code: none[1] as string });
  const hole = /^(V\d+(?:\.\d+)?) take (\d+): the hole changed since it was recorded$/.exec(raw);
  if (hole) return fill(copy.holeChanged, { label: hole[1] as string, n: hole[2] as string });
  return raw;
}

// ── Punch-in (spec §8.1) ────────────────────────────────────────────────────────

/** A range of a take's FILE (seconds from its start) to record again. */
export interface PunchRequest {
  takeId: string;
  inS: number;
  outS: number;
}

/** `?punch=<take id>&in=9.2&out=12` → the request, or null when it is incomplete or backwards. */
export function punchFromSearch(search: string): PunchRequest | null {
  const q = new URLSearchParams(search);
  const takeId = q.get('punch');
  const inS = Number(q.get('in'));
  const outS = Number(q.get('out'));
  if (!takeId || q.get('in') === null || q.get('out') === null) return null;
  if (!Number.isFinite(inS) || !Number.isFinite(outS) || inS < 0 || outS <= inS) return null;
  return { takeId, inS, outS };
}

/** The punch range on the project timeline, from where the mother's file sits now. */
export function punchWindow(
  mother: Pick<StudioTake, 'file_start_s'>,
  inS: number,
  outS: number,
): { tcIn: number; tcOut: number; motherStartS: number } | null {
  if (mother.file_start_s === null) return null;
  const f = mother.file_start_s;
  return { tcIn: f + inS, tcOut: f + outS, motherStartS: f };
}

/** True when [inS, outS) touches the range of one of the take's punch-ins. */
export function punchOverlaps(mother: Pick<StudioTake, 'children'>, inS: number, outS: number) {
  return mother.children.some(
    (c) =>
      c.punch_in_s != null && c.punch_out_s != null && inS < c.punch_out_s && c.punch_in_s < outS,
  );
}

export interface PunchSegment {
  childId: string;
  assetId: string;
  /** Mother file time where the child takes over and gives back. */
  motherIn: number;
  motherOut: number;
  /** Child file time that sounds at `motherIn`. */
  childAt: number;
}

/** How the mother and her punch-ins compose for listening: the child replaces her range. */
export function punchSegments(
  mother: Pick<StudioTake, 'file_start_s' | 'children'>,
): PunchSegment[] {
  const out: PunchSegment[] = [];
  for (const c of mother.children) {
    if (c.punch_in_s == null || c.punch_out_s == null || !c.asset_id) continue;
    const rel =
      c.capture?.parent_offset_s ??
      (c.file_start_s !== null && mother.file_start_s !== null
        ? c.file_start_s - mother.file_start_s
        : null);
    if (rel === null || rel === undefined) continue;
    out.push({
      childId: c.id,
      assetId: c.asset_id,
      motherIn: c.punch_in_s,
      motherOut: c.punch_out_s,
      childAt: Math.max(0, Math.round((c.punch_in_s - rel) * 1000) / 1000),
    });
  }
  return out.sort((a, b) => a.motherIn - b.motherIn);
}
