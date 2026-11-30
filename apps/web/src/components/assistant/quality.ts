// SPDX-License-Identifier: AGPL-3.0-or-later
// «Calidad y trazas» of Settings, Assistant: the state of the traces and the thumbs of the last days.
// Counts only. `lens` and `instructions` come from the API for the owner and are null for anyone else.
import type { Specialist } from './assistantModel.ts';

export interface Quality {
  days: number;
  traces: boolean;
  answers: number;
  up: number;
  down: number;
  lensUrl: string | null | undefined;
  instructions: { source: 'litellm' | 'lightwake'; specialists: Specialist[] } | null;
}

const SPECIALISTS: readonly Specialist[] = [
  'writer',
  'director',
  'location_scout',
  'art_director',
  'sound_editor',
  'first_ad',
];

const int = (v: unknown): number =>
  typeof v === 'number' && Number.isFinite(v) && v >= 0 ? Math.floor(v) : 0;

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);

/** `{days, traces, answers, up, down, lens, instructions}`; null when it is not that shape. */
export function parseQuality(raw: unknown): Quality | null {
  if (!isObject(raw) || typeof raw.traces !== 'boolean') return null;
  const lens = isObject(raw.lens) ? raw.lens : null;
  const instructions = isObject(raw.instructions) ? raw.instructions : null;
  return {
    days: int(raw.days) || 7,
    traces: raw.traces,
    answers: int(raw.answers),
    up: int(raw.up),
    down: int(raw.down),
    lensUrl: lens ? (typeof lens.url === 'string' && lens.url ? lens.url : null) : undefined,
    instructions: instructions
      ? {
          source: instructions.source === 'litellm' ? 'litellm' : 'lightwake',
          specialists: Array.isArray(instructions.specialists)
            ? instructions.specialists.filter((s): s is Specialist =>
                SPECIALISTS.includes(s as Specialist),
              )
            : [],
        }
      : null,
  };
}

/** What the card says about the figures: nothing to count, no rating yet, or the share of useful. */
export type Figures =
  | { kind: 'off' }
  | { kind: 'none' }
  | { kind: 'some'; up: number; down: number; rated: number; answers: number; usefulPct: number };

export function figuresOf(q: Quality): Figures {
  if (!q.traces) return { kind: 'off' };
  const rated = q.up + q.down;
  if (rated === 0) return { kind: 'none' };
  return {
    kind: 'some',
    up: q.up,
    down: q.down,
    rated,
    answers: Math.max(q.answers, rated),
    usefulPct: Math.round((q.up / rated) * 100),
  };
}
