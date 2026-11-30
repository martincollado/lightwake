// SPDX-License-Identifier: AGPL-3.0-or-later
// The "Thinking" row's cinema animations and playful verbs (DESIGN §6b). Pure helpers: the random
// source and the clock are injected so the tests are deterministic.

export const CINEMA_ANIMATIONS = ['sun-arc', 'clapper', 'film-strip', 'viewfinder'] as const;
export type CinemaAnimation = (typeof CINEMA_ANIMATIONS)[number];

/** A random source in [0, 1), like `Math.random`. */
export type Rng = () => number;

/** The verb changes this often. */
export const VERB_EVERY_MS = 2500;
/** A real step or tool text keeps the line this long after it arrived; then the verbs resume. */
export const STEP_HOLD_MS = 8000;

/** A random item that is not `previous` (with a single item there is no choice). */
export function pickDifferent<T>(
  items: readonly T[],
  previous: T | undefined,
  rng: Rng = Math.random,
): T {
  if (items.length === 0) throw new Error('pickDifferent needs at least one item');
  const pool = items.length > 1 ? items.filter((item) => item !== previous) : items;
  const index = Math.min(pool.length - 1, Math.floor(rng() * pool.length));
  return pool[Math.max(0, index)] as T;
}

/** Index of the next verb: random and never the one on screen. */
export function nextVerbIndex(
  count: number,
  previous: number | null,
  rng: Rng = Math.random,
): number {
  if (count <= 1) return 0;
  const pool = Array.from({ length: count }, (_, i) => i).filter((i) => i !== previous);
  return pick(pool, rng);
}

function pick(pool: number[], rng: Rng): number {
  return pool[Math.min(pool.length - 1, Math.floor(rng() * pool.length))] as number;
}

let lastAnimation: CinemaAnimation | undefined;

/** The animation of a new turn: random, and never the one of the turn before. */
export function pickAnimationForTurn(rng: Rng = Math.random): CinemaAnimation {
  lastAnimation = pickDifferent(CINEMA_ANIMATIONS, lastAnimation, rng);
  return lastAnimation;
}

/** Test hook: forgets the previous turn's animation. */
export function resetAnimationMemory(): void {
  lastAnimation = undefined;
}

export interface StatusInput {
  /** A tool running right now («Usando: tides»). */
  live: string | null;
  /** The latest step the server sent, and when it arrived (same clock as `now`). */
  step: { text: string; at: number } | null;
  now: number;
  verb: string;
}

/** The real status always wins: a running tool, then a recent step; the verb only fills silence. */
export function statusText({ live, step, now, verb }: StatusInput): {
  text: string;
  real: boolean;
} {
  if (live) return { text: live, real: true };
  if (step && now - step.at < STEP_HOLD_MS) return { text: step.text, real: true };
  return { text: verb, real: false };
}
