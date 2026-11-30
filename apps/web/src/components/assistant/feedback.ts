// SPDX-License-Identifier: AGPL-3.0-or-later
// The rating of an answer (thumbs up or down, and for a down an optional note of what was missing).
// Pure: the row of thumbs only draws what `RateState` says. The server keeps one rating per
// answer; pressing the thumb that is marked takes it back.
import type { Feedback } from './assistantModel.ts';

/** The note's limit: a phrase is enough. */
export const FEEDBACK_NOTE_MAX = 300;

/**
 * What the row shows:
 * - `idle`: nothing is happening (the saved rating, if any, is `feedback`);
 * - `saving`: a call is in flight, the pressed thumb is marked and the row is off;
 * - `error`: the call failed, the thumb is NOT marked and «Reintentar» is offered;
 * - `thanks`: the note was sent (announced once to screen readers).
 */
export type RateState =
  | { kind: 'idle' }
  | { kind: 'saving'; score: 0 | 1 }
  | { kind: 'error'; score: 0 | 1 | null; comment: string | null }
  | { kind: 'thanks' };

export const IDLE: RateState = { kind: 'idle' };

/**
 * The thumb that is drawn marked: the one in flight, else the SAVED one. After a failure it is the
 * saved one too: a change or a take-back that did not go through leaves the stored rating where it
 * was, and the thumb must not look as if it had been lost (nor the new one as if it had been kept).
 */
export function markedThumb(feedback: Feedback | null, state: RateState): 0 | 1 | null {
  if (state.kind === 'saving') return state.score;
  return feedback?.score ?? null;
}

/** A rating belongs to an answer that is on the server and that has something to rate. */
export function canRate(message: { role: string; id: string; withheld: boolean }): boolean {
  return message.role === 'assistant' && !message.withheld && !message.id.startsWith('local-');
}

/** Pressing the marked thumb takes the rating back; any other thumb rates (or changes it). */
export function pressAction(
  feedback: Feedback | null,
  pressed: 0 | 1,
): { type: 'rate'; score: 0 | 1 } | { type: 'clear' } {
  return feedback?.score === pressed ? { type: 'clear' } : { type: 'rate', score: pressed };
}

/** The note box opens under a down rating that is saved and has no note yet. */
export function wantsNote(feedback: Feedback | null, state: RateState, noteOpen: boolean): boolean {
  return noteOpen && feedback?.score === 0 && state.kind !== 'saving';
}

/** The note as it is sent: trimmed, cut to the limit, null when empty. */
export function cleanNote(raw: string): string | null {
  const text = raw.trim().slice(0, FEEDBACK_NOTE_MAX);
  return text === '' ? null : text;
}
