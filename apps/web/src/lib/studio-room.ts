// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · the three spaces (Cabina, Sala de control, Pase): the pure helpers they share.
// Counter timecode, which line is being read or heard, the delete preview and the source badge.
// Nothing here touches the browser.

import { activeLineIndex, type StudioCue, type StudioTake, type TextLine } from './studio-api.ts';

// ── Timecode ────────────────────────────────────────────────────────────────────

/**
 * The project timecode `HH:MM:SS:FF` at `fps` (25 by default, the project's). Frames are floored
 * with a small epsilon, so 74.84 s is frame 21 and never rolls to a «25».
 */
export function formatProjectTc(seconds: number | null | undefined, fps = 25): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds) || fps <= 0) {
    return '--:--:--:--';
  }
  const rate = Math.round(fps);
  const total = Math.max(0, Math.floor(Math.max(0, seconds) * rate + 1e-6));
  const frames = total % rate;
  const wholeSeconds = Math.floor(total / rate);
  const two = (n: number) => String(n).padStart(2, '0');
  return `${two(Math.floor(wholeSeconds / 3600))}:${two(Math.floor((wholeSeconds % 3600) / 60))}:${two(wholeSeconds % 60)}:${two(frames)}`;
}

/** `6,4 s`-style seconds with one decimal and the locale's separator. */
export function formatSeconds1(seconds: number, locale: 'es' | 'en' = 'es'): string {
  const text = (Math.round(Math.max(0, seconds) * 10) / 10).toFixed(1);
  return locale === 'es' ? text.replace('.', ',') : text;
}

/** `00:02,4` (minutes:seconds,tenths) for the take counter; negative reads as zero. */
export function formatTakeClock(seconds: number, locale: 'es' | 'en' = 'es'): string {
  const tenths = Math.floor(Math.max(0, seconds) * 10 + 1e-6);
  const m = Math.floor(tenths / 600);
  const s = Math.floor((tenths % 600) / 10);
  const sep = locale === 'es' ? ',' : '.';
  return `${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}${sep}${tenths % 10}`;
}

// ── The room counter state ──────────────────────────────────────────────────────

export type CounterState = 'standby' | 'preroll' | 'recording' | 'listening' | 'playing';

// ── What a take says, and when ──────────────────────────────────────────────────

/**
 * The FILE-relative window where the voice is: the measured speech window when the worker found
 * one, else the pre-roll to pre-roll + duration (what the take was recorded to say). Seconds from
 * the start of the take's file.
 */
export function speechWindow(
  take: Pick<
    StudioTake,
    'speech_start_s' | 'speech_end_s' | 'measurements' | 'capture' | 'duration_s'
  >,
): { start: number; end: number; measured: boolean } {
  const start = take.measurements?.speech_start_s ?? take.speech_start_s ?? null;
  const end = take.measurements?.speech_end_s ?? take.speech_end_s ?? null;
  if (start !== null && end !== null && end > start) return { start, end, measured: true };
  const pre = take.capture?.preroll_s ?? 0;
  return { start: pre, end: pre + Math.max(0, take.duration_s), measured: false };
}

/**
 * Index of the line being HEARD at `position` (seconds of the take's file), driven by the voice
 * window and not by the cue's TCR. Before the voice enters it is the first line; after it, the last.
 */
export function heardLineIndex(
  lines: readonly TextLine[],
  take: Parameters<typeof speechWindow>[0],
  position: number,
): number {
  if (lines.length === 0) return -1;
  const w = speechWindow(take);
  const fraction = w.end > w.start ? (position - w.start) / (w.end - w.start) : 0;
  return activeLineIndex(lines, fraction);
}

export type LineTone = 'current' | 'done' | 'ahead' | 'plain';

/**
 * How each line of the take text is drawn. «Ritmo propuesto» on: the line at the take's pace is
 * `current`, the earlier ones `done`, the later ones `ahead` (before the take starts, the first
 * line is current). Off: no line advances by time and none is highlighted: every line is `plain`.
 */
export function lineTones(input: {
  lines: number;
  followPace: boolean;
  /** Index of the line at the take's pace (-1 when there is none). */
  paced: number;
  /** The recording is running (or a take is playing): before that the first line leads. */
  running: boolean;
}): LineTone[] {
  if (!input.followPace) return Array.from({ length: input.lines }, () => 'plain' as const);
  const at = input.running ? input.paced : 0;
  return Array.from({ length: input.lines }, (_, i) =>
    i === at ? 'current' : i < at ? 'done' : 'ahead',
  );
}

// ── Source of a take ────────────────────────────────────────────────────────────

/** The badge of a take: AI when it was generated, MICRO for anything recorded or uploaded. */
export const takeSourceKind = (take: Pick<StudioTake, 'source'>): 'ai' | 'mic' =>
  take.source === 'generated' ? 'ai' : 'mic';

// ── Delete preview (E110d) ──────────────────────────────────────────────────────

export interface DeletePreview {
  /** The take goes, with its punch-ins. */
  take: StudioTake;
  punchChildren: StudioTake[];
  wasChosen: boolean;
  /** The most recent take that stays; it becomes the chosen one when the deleted one was. */
  successor: StudioTake | null;
  /** Deleting the only take sends the cue back to «sin grabar». */
  last: boolean;
  generated: boolean;
}

export function deletePreview(cue: Pick<StudioCue, 'takes'>, take: StudioTake): DeletePreview {
  const rest = cue.takes
    .filter((x) => x.id !== take.id && x.number !== null)
    .sort((a, b) => (b.number ?? 0) - (a.number ?? 0));
  return {
    take,
    punchChildren: take.children,
    wasChosen: take.active,
    successor: rest[0] ?? null,
    last: rest.length === 0,
    generated: take.source === 'generated',
  };
}

/**
 * What to tell the person after a delete, from the FRESH view: the take that now sounds for the
 * cue, or null when the cue has no take left.
 */
export function soundsNow(cue: Pick<StudioCue, 'takes'> | undefined): StudioTake | null {
  return cue?.takes.find((x) => x.active) ?? null;
}
