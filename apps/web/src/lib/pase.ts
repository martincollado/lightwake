// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · Pase (screening): the pure side. The plan the Web Audio engine plays (chosen
// takes at their placed positions with the trimmed window, plus music), which lanes sound for
// «Mezcla completa» and «Solo voz», the rows of the take list, which cue is under the playhead
// and the subtitle with its spoken part. Nothing here touches the browser.

import type { AudioTimeline } from './audio.ts';
import { buildPlan, type LaneState, type ScheduledClip } from './audioPlayback.ts';
import { activeTake, flattenCues, type StudioCue, type StudioView } from './studio-api.ts';
import { speechWindow } from './studio-room.ts';

export type PaseMode = 'mix' | 'voice';

/**
 * The clips of the screening. «Mezcla completa» is the whole timeline plan; «Solo voz» keeps the
 * voice clips only, so the music never even gets scheduled.
 */
export function paseClips(audio: AudioTimeline, mode: PaseMode): ScheduledClip[] {
  const plan = buildPlan(audio);
  return mode === 'voice' ? plan.filter((c) => c.lane === 'voice') : plan;
}

/** Lane gates for the engine: `Solo voz` solos the voice lane, the full mix leaves all open. */
export function paseLanes(mode: PaseMode): LaneState | null {
  return mode === 'voice' ? { muted: new Set(), solo: new Set(['voice']) } : null;
}

export type SoundKind = 'recorded' | 'ai' | 'missing';

export interface PaseRow {
  code: string;
  cueId: string;
  kind: SoundKind;
  /** Number of the take that sounds, when there is one. */
  takeNumber: number | null;
  voice: string | null;
  /** The sound is a take of the whole block shared by several cues: it has no window of its own. */
  shared: boolean;
  /** Where its voice sits on the timeline, when known. */
  startS: number | null;
  endS: number | null;
  /** Project time the cue is read at (its TCR), the fallback to place a row. */
  tcInS: number | null;
  tcOutS: number | null;
}

/** One row per cue: which take sounds (recorded, AI) or that silence does. */
export function paseRows(view: StudioView): PaseRow[] {
  return flattenCues(view).map(({ cue, block }) => {
    const own = activeTake(cue);
    const take = own ?? block.block_takes.find((x) => x.active) ?? null;
    // a block take spans every cue of its block: its placement is the block's, not each cue's
    const shared = own === null && take !== null && block.cues.length > 1;
    const placed = shared ? null : (take?.placed ?? null);
    return {
      code: cue.code,
      cueId: cue.id,
      kind:
        take === null || !take.asset_id
          ? 'missing'
          : take.source === 'generated'
            ? 'ai'
            : 'recorded',
      takeNumber: take?.number ?? null,
      voice: take?.voice ?? null,
      shared,
      startS: placed?.start_s ?? null,
      endS: placed?.end_s ?? null,
      tcInS: cue.tc_in_s,
      tcOutS: cue.tc_out_s,
    };
  });
}

/** The window of a row on the timeline: where its voice sits, else its TCR. */
export function rowWindow(row: PaseRow): { from: number; to: number } | null {
  const from = row.startS ?? row.tcInS;
  const to = row.endS ?? row.tcOutS;
  return from !== null && to !== null && to > from ? { from, to } : null;
}

/** The row under the playhead; between rows, the last one that already started. */
export function rowAt(rows: readonly PaseRow[], t: number): PaseRow | null {
  let before: PaseRow | null = null;
  let beforeFrom = Number.NEGATIVE_INFINITY;
  for (const row of rows) {
    const w = rowWindow(row);
    if (!w) continue;
    if (t >= w.from && t < w.to) return row;
    if (w.from <= t && w.from > beforeFrom) {
      before = row;
      beforeFrom = w.from;
    }
  }
  return before;
}

/** The row whose window the playhead left between `prev` and `now` (for looping it). */
export function endedRow(rows: readonly PaseRow[], prev: number, now: number): PaseRow | null {
  for (const row of rows) {
    const w = rowWindow(row);
    if (w && w.from <= prev && prev < w.to && now >= w.to) return row;
  }
  return null;
}

/** Where the previous or next take starts, from `t`; null at the edges. */
export function stepRow(rows: readonly PaseRow[], t: number, step: 1 | -1): PaseRow | null {
  const timed = rows
    .map((row) => ({ row, w: rowWindow(row) }))
    .filter((x): x is { row: PaseRow; w: { from: number; to: number } } => x.w !== null)
    .sort((a, b) => a.w.from - b.w.from);
  if (step === 1) return timed.find((x) => x.w.from > t + 1e-3)?.row ?? null;
  // «previous» restarts the one being heard when it has played for more than a second
  const earlier = timed.filter((x) => x.w.from < t - 1);
  return earlier[earlier.length - 1]?.row ?? null;
}

/** The subtitle: the part of the cue text already spoken (bright) and the rest (dimmed). */
export function subtitleParts(
  cue: Pick<StudioCue, 'text'>,
  take: Parameters<typeof speechWindow>[0] & { file_start_s: number | null },
  t: number,
): { spoken: string; rest: string } {
  const text = cue.text.trim();
  const w = speechWindow(take);
  const fileStart = take.file_start_s ?? 0;
  const fraction = w.end > w.start ? (t - fileStart - w.start) / (w.end - w.start) : 0;
  if (fraction <= 0) return { spoken: '', rest: text };
  if (fraction >= 1) return { spoken: text, rest: '' };
  // cut at the end of the last word that fits in the spoken share of the characters
  const target = fraction * text.length;
  let cut = 0;
  for (const m of text.matchAll(/\S+/g)) {
    const end = (m.index ?? 0) + m[0].length;
    if (end <= target + 1e-9 || cut === 0) cut = end;
    if (end > target) break;
  }
  return { spoken: text.slice(0, cut), rest: text.slice(cut) };
}
