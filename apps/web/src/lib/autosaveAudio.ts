// SPDX-License-Identifier: AGPL-3.0-or-later
// What a change on a sound cue or a music segment means. Values that only make sense together
// (the two fades; the cut of the source and the fades inside it) are one field.
import type { AudioCue, AudioSegment, CuePatch, SegmentPatch } from './audio.ts';

/** A finite number inside the range, or null: nothing is guessed from an empty box. */
export function within(text: string, min = -Infinity, max = Infinity): number | null {
  if (text.trim() === '') return null;
  const n = Number(text);
  return Number.isFinite(n) && n >= min && n <= max ? n : null;
}

export type AudioProblem = 'numbers' | 'fades';

type Mapped<P> = { ok: true; patch: P } | { ok: false; problem: AudioProblem };

const changed = <P extends object>(next: P, row: object): Mapped<Partial<P>> => ({
  ok: true,
  patch: Object.fromEntries(
    Object.entries(next).filter(([key, value]) => value !== (row as Record<string, unknown>)[key]),
  ) as Partial<P>,
});

export interface CueDraft {
  target: string;
  cap: string;
  record: boolean;
  note: string;
  fades: { in: string; out: string };
}

export const cueDraft = (cue: AudioCue): CueDraft => ({
  target: String(cue.target_lufs),
  cap: String(cue.max_gain_db),
  record: cue.record_real,
  note: cue.note ?? '',
  fades: { in: String(cue.fade_in_s), out: String(cue.fade_out_s) },
});

export function cuePatch(field: keyof CueDraft, draft: CueDraft, cue: AudioCue): Mapped<CuePatch> {
  switch (field) {
    case 'target': {
      const target_lufs = within(draft.target, -70, 0);
      return target_lufs === null
        ? { ok: false, problem: 'numbers' }
        : changed({ target_lufs }, cue);
    }
    case 'cap': {
      const max_gain_db = within(draft.cap, 0, 40);
      return max_gain_db === null
        ? { ok: false, problem: 'numbers' }
        : changed({ max_gain_db }, cue);
    }
    case 'record':
      return changed({ record_real: draft.record }, cue);
    case 'note':
      return changed({ note: draft.note.trim() || null }, cue);
    default: {
      const fade_in_s = within(draft.fades.in, 0);
      const fade_out_s = within(draft.fades.out, 0);
      if (fade_in_s === null || fade_out_s === null) return { ok: false, problem: 'numbers' };
      if (fade_in_s + fade_out_s > cue.end_s - cue.start_s + 1e-6) {
        return { ok: false, problem: 'fades' };
      }
      return changed({ fade_in_s, fade_out_s }, cue);
    }
  }
}

export interface SegmentDraft {
  start: string;
  gain: string;
  note: string;
  cut: { from: string; to: string; fadeIn: string; fadeOut: string };
}

export const segmentDraft = (s: AudioSegment | null): SegmentDraft => ({
  start: String(s?.start_s ?? 0),
  gain: String(s?.gain_db ?? 0),
  note: s?.note ?? '',
  cut: {
    from: String(s?.source_start_s ?? 0),
    to: String(s?.source_end_s ?? 30),
    fadeIn: String(s?.fade_in_s ?? 0),
    fadeOut: String(s?.fade_out_s ?? 0),
  },
});

export function segmentPatch(
  field: keyof SegmentDraft,
  draft: SegmentDraft,
  row: object,
): Mapped<SegmentPatch> {
  switch (field) {
    case 'start': {
      const start_s = within(draft.start, 0);
      return start_s === null ? { ok: false, problem: 'numbers' } : changed({ start_s }, row);
    }
    case 'gain': {
      const gain_db = within(draft.gain, -60, 24);
      return gain_db === null ? { ok: false, problem: 'numbers' } : changed({ gain_db }, row);
    }
    case 'note':
      return changed({ note: draft.note.trim() || null }, row);
    default: {
      const source_start_s = within(draft.cut.from, 0);
      const source_end_s = within(draft.cut.to, 0);
      const fade_in_s = within(draft.cut.fadeIn, 0);
      const fade_out_s = within(draft.cut.fadeOut, 0);
      if (
        source_start_s === null ||
        source_end_s === null ||
        fade_in_s === null ||
        fade_out_s === null ||
        source_end_s <= source_start_s
      ) {
        return { ok: false, problem: 'numbers' };
      }
      if (fade_in_s + fade_out_s > source_end_s - source_start_s + 1e-6) {
        return { ok: false, problem: 'fades' };
      }
      return changed({ source_start_s, source_end_s, fade_in_s, fade_out_s }, row);
    }
  }
}
