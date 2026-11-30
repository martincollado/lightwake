// SPDX-License-Identifier: AGPL-3.0-or-later

export interface Move {
  id: string;
  x: number;
  y: number;
  width?: number;
  height?: number;
}

export interface MoveBatcher {
  /** Queue a position; the latest value per node wins. Resets the debounce timer. */
  queue(move: Move): void;
  /** Send everything pending now. */
  flush(): void;
  /** Positions not yet sent (so a refresh does not make nodes jump back). */
  pending(): ReadonlyMap<string, Move>;
  dispose(): void;
}

/**
 * Debounced, batched node moves: dragging a selection of 20 shots produces one
 * `moveNodes` call with 20 entries, sent `delayMs` after the last movement.
 */
export function createMoveBatcher(
  send: (moves: Move[]) => void | Promise<void>,
  delayMs = 400,
): MoveBatcher {
  const queue = new Map<string, Move>();
  let timer: ReturnType<typeof setTimeout> | null = null;

  const flush = () => {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
    if (queue.size === 0) return;
    const batch = [...queue.values()];
    queue.clear();
    void send(batch);
  };

  return {
    queue(move) {
      queue.set(move.id, move);
      if (timer) clearTimeout(timer);
      timer = setTimeout(flush, delayMs);
    },
    flush,
    pending: () => queue,
    dispose: flush,
  };
}
