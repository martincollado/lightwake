// SPDX-License-Identifier: AGPL-3.0-or-later
// «Primeros pasos» (DESIGN.md §6j, E93c): six steps derived from the project's real rows. Nothing is
// stored per step. Two are approximations, because the data does not say more:
//   - «template»: there is no template-origin field, so it counts as done once the project has any
//     structure (parts, shots or documents). A blank project that got its parts by hand also passes.
//   - «brief»: done when the guided chain's first stage (vision: the idea in one sentence) is done.
// «team» is optional: it never blocks completion.
import type { StageState } from './chain.ts';

export const STEP_KEYS = ['template', 'brief', 'shots', 'sites', 'team', 'guide'] as const;
export type StepKey = (typeof STEP_KEYS)[number];

export interface FirstStepsInput {
  parts: number;
  shots: number;
  /** Shots still marked as template examples. */
  examples: number;
  documents: number;
  locations: number;
  /** The chain's vision stage is done. */
  briefDone: boolean;
  /** People on the project besides the viewer; null when it could not be read. */
  collaborators: number | null;
  /** The chain's guide stage is done (a guide was exported and is current). */
  guideDone: boolean;
}

export interface Step {
  key: StepKey;
  done: boolean;
  optional: boolean;
  /** Which sub-line to show and its number, resolved by the catalogue. */
  detail: { kind: 'done' | 'todo' | 'examples' | 'noShots' | 'sites'; n: number };
}

export function deriveSteps(input: FirstStepsInput): Step[] {
  const sub = (kind: Step['detail']['kind'], n = 0): Step['detail'] => ({ kind, n });
  return [
    {
      key: 'template',
      done: input.parts > 0 || input.shots > 0 || input.documents > 0,
      optional: false,
      detail: sub('done'),
    },
    {
      key: 'brief',
      done: input.briefDone,
      optional: false,
      detail: sub(input.briefDone ? 'done' : 'todo'),
    },
    {
      key: 'shots',
      // Done when the examples are gone and real shots exist.
      done: input.examples === 0 && input.shots > 0,
      optional: false,
      detail:
        input.examples > 0
          ? sub('examples', input.examples)
          : input.shots === 0
            ? sub('noShots')
            : sub('done'),
    },
    {
      key: 'sites',
      done: input.locations > 0,
      optional: false,
      detail: input.locations > 0 ? sub('sites', input.locations) : sub('todo'),
    },
    {
      key: 'team',
      done: (input.collaborators ?? 0) > 0,
      optional: true,
      detail: sub((input.collaborators ?? 0) > 0 ? 'done' : 'todo'),
    },
    {
      key: 'guide',
      done: input.guideDone,
      optional: false,
      detail: sub(input.guideDone ? 'done' : 'todo'),
    },
  ];
}

/** The step to explain: the first one not done (an optional one counts, it is only skippable). */
export function currentStep(steps: readonly Step[]): Step | null {
  return steps.find((step) => !step.done) ?? null;
}

export function progress(steps: readonly Step[]): { done: number; total: number } {
  return { done: steps.filter((s) => s.done).length, total: steps.length };
}

/** Complete once every non-optional step is done: the card then goes away on its own. */
export function isComplete(steps: readonly Step[]): boolean {
  return steps.every((s) => s.done || s.optional);
}

/** The inputs from the project document and the chain; `collaborators` is read apart. */
export function inputFrom(
  doc: {
    parts: readonly unknown[];
    shots: readonly { is_example?: boolean }[];
    documents: readonly unknown[];
    locations: readonly unknown[];
  },
  stages: readonly Pick<StageState, 'stage' | 'status'>[],
  collaborators: number | null,
): FirstStepsInput {
  const done = (stage: StageState['stage']) =>
    stages.find((s) => s.stage === stage)?.status === 'done';
  return {
    parts: doc.parts.length,
    shots: doc.shots.length,
    examples: doc.shots.filter((s) => s.is_example === true).length,
    documents: doc.documents.length,
    locations: doc.locations.length,
    briefDone: done('vision'),
    collaborators,
    guideDone: done('guide'),
  };
}

/** Storage key for «Ocultar», per person and project (localStorage: there is no prefs endpoint). */
export function hiddenKey(userId: string, slug: string): string {
  return `lw.firstSteps.hidden:${userId}:${slug}`;
}

export function isHidden(raw: string | null): boolean {
  return raw === '1';
}
