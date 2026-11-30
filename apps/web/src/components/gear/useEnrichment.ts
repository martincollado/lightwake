// SPDX-License-Identifier: AGPL-3.0-or-later
// The browser side of the AI spec-sheet flow (ADR-031 §6 bis): budget, explicit approval, a
// bounded poll. The decisions live in `lib/gearEnrich.ts` (a pure reducer); this hook only does
// the calls and the timers. Nothing is approved here without `approve()`, which the UI binds to a
// button that shows its cost.
import { useCallback, useEffect, useReducer, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { CatalogModel } from '../../lib/gear.ts';
import {
  type EnrichPhase,
  type EnrichRequest,
  enrichReducer,
  type FlowMode,
  isBudgeted,
  POLL_INTERVAL_MS,
  pollDelay,
  reasonOf,
} from '../../lib/gearEnrich.ts';

const IDLE: EnrichPhase = { kind: 'idle' };

export function useEnrichment(mode: FlowMode) {
  const [phase, dispatch] = useReducer(enrichReducer, IDLE);
  const [pollFailed, setPollFailed] = useState(false);
  const [approveFailed, setApproveFailed] = useState(false);
  const [elapsedS, setElapsedS] = useState(0);
  const phaseRef = useRef(phase);
  phaseRef.current = phase;

  /**
   * Asks for the search. A free match comes back through `onFound` and nothing is budgeted; a miss
   * budgets a generation (still nothing spent) and the phase becomes `budgeted`.
   */
  const start = useCallback(
    async (request: EnrichRequest, onFound?: (found: CatalogModel[]) => void) => {
      setApproveFailed(false);
      dispatch({ type: 'budget' });
      try {
        const out = await browserApi().enrichGear({ mode, ...request });
        if (out.generation) {
          dispatch({ type: 'budgeted', generation: out.generation, estimate: out.estimate });
        } else {
          dispatch({ type: 'reset' });
          onFound?.(out.found);
        }
      } catch (error) {
        if (error instanceof ApiError && error.status === 409) {
          dispatch({ type: 'unavailable', reason: reasonOf(error.context) });
        } else {
          dispatch({ type: 'error' });
        }
      }
    },
    [mode],
  );

  /** The explicit yes. It only moves a budgeted generation forward. */
  const approve = useCallback(async () => {
    const current = phaseRef.current;
    if (!isBudgeted(current)) return;
    setApproveFailed(false);
    setPollFailed(false);
    dispatch({ type: 'approve' });
    try {
      await browserApi().approveEnrichment(current.generation.id);
      dispatch({ type: 'approved', now: Date.now() });
    } catch (error) {
      const reason =
        error instanceof ApiError && error.status === 409 ? reasonOf(error.context) : null;
      setApproveFailed(reason === null);
      dispatch({ type: 'approve-refused', reason });
    }
  }, []);

  /** Throws the budget away (nothing was spent). */
  const discard = useCallback(async () => {
    const current = phaseRef.current;
    if (current.kind !== 'budgeted') {
      dispatch({ type: 'reset' });
      return;
    }
    try {
      await browserApi().discardEnrichment(current.generation.id);
    } catch {
      // A budget that cannot be discarded stays a budget: it spends nothing.
    }
    dispatch({ type: 'discarded' });
  }, []);

  const reset = useCallback(() => {
    setApproveFailed(false);
    setPollFailed(false);
    dispatch({ type: 'reset' });
  }, []);

  // A budget left behind (dialog closed) is discarded, best effort: it costs nothing either way.
  useEffect(
    () => () => {
      const current = phaseRef.current;
      if (current.kind === 'budgeted') {
        void browserApi()
          .discardEnrichment(current.generation.id)
          .catch(() => undefined);
      }
    },
    [],
  );

  const runningId = phase.kind === 'running' ? phase.generationId : null;
  const startedAt = phase.kind === 'running' ? phase.startedAt : 0;

  // The bounded poll: the reducer moves to `timeout` after POLL_TIMEOUT_MS even if the calls fail.
  useEffect(() => {
    if (runningId === null) return;
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const step = async () => {
      try {
        const body = await browserApi().enrichStatus(runningId);
        if (!alive) return;
        setPollFailed(false);
        dispatch({ type: 'poll', body, now: Date.now(), mode });
      } catch {
        if (!alive) return;
        setPollFailed(true);
        dispatch({ type: 'tick', now: Date.now() });
      }
      if (alive) timer = setTimeout(step, pollDelay(Date.now() - startedAt));
    };
    timer = setTimeout(step, POLL_INTERVAL_MS);
    return () => {
      alive = false;
      if (timer) clearTimeout(timer);
    };
  }, [runningId, startedAt, mode]);

  // Seconds on screen while it runs.
  useEffect(() => {
    if (runningId === null) {
      setElapsedS(0);
      return;
    }
    const tick = () => setElapsedS(Math.max(0, Math.round((Date.now() - startedAt) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [runningId, startedAt]);

  return { phase, pollFailed, approveFailed, elapsedS, start, approve, discard, reset };
}
