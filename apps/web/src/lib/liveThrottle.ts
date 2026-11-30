// SPDX-License-Identifier: AGPL-3.0-or-later
// Presence goes out at most ~10 times a second, and the LAST state is never lost (trailing edge).

export interface Clock {
  now(): number;
  setTimeout(fn: () => void, ms: number): unknown;
  clearTimeout(handle: unknown): void;
}

export const realClock: Clock = {
  now: () => Date.now(),
  setTimeout: (fn, ms) => setTimeout(fn, ms),
  clearTimeout: (handle) => clearTimeout(handle as ReturnType<typeof setTimeout>),
};

export interface Throttled<T> {
  /** Merges `patch` into what is waiting and sends now or at the next allowed moment. */
  push(patch: Partial<T>): void;
  /** Drops what is waiting (the socket closed). */
  cancel(): void;
}

/**
 * Leading and trailing throttle that MERGES patches: a cursor move followed by a selection change
 * inside the same window leaves as one message with both. `send` receives only the merged keys.
 */
export function createThrottle<T extends object>(
  send: (patch: Partial<T>) => void,
  intervalMs: number,
  clock: Clock = realClock,
): Throttled<T> {
  let waiting: Partial<T> | null = null;
  let last = Number.NEGATIVE_INFINITY;
  let timer: unknown = null;

  const flush = () => {
    timer = null;
    if (!waiting) return;
    const out = waiting;
    waiting = null;
    last = clock.now();
    send(out);
  };

  return {
    push(patch) {
      waiting = { ...(waiting ?? {}), ...patch };
      if (timer !== null) return;
      const wait = last + intervalMs - clock.now();
      if (wait <= 0) flush();
      else timer = clock.setTimeout(flush, wait);
    },
    cancel() {
      waiting = null;
      if (timer !== null) clock.clearTimeout(timer);
      timer = null;
    },
  };
}
