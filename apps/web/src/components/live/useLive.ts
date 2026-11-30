// SPDX-License-Identifier: AGPL-3.0-or-later
// React side of the live socket (ADR-038 §3). One socket per page: every island that calls these
// hooks for the same project shares it, and the last one to unmount lets it close.
import { useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react';
import { initialSnapshot, type LiveClient, type LiveSnapshot, liveFor } from '../../lib/live.ts';
import { type ConnectionView, connectionView } from '../../lib/liveConnection.ts';
import { areaAffected, createCoalescer, type LiveArea } from '../../lib/liveMap.ts';

const IDLE: LiveSnapshot = initialSnapshot();
const noopSubscribe = () => () => {};
const idle = () => IDLE;

/** The shared client for a project, opened while the component is mounted (browser only). */
export function useLive(slug: string | null | undefined): {
  client: LiveClient | null;
  live: LiveSnapshot;
} {
  const client = useMemo(
    () => (slug && typeof window !== 'undefined' ? liveFor(slug) : null),
    [slug],
  );
  useEffect(() => client?.retain(), [client]);
  const live = useSyncExternalStore(
    client ? client.subscribe : noopSubscribe,
    client ? client.getSnapshot : idle,
    idle,
  );
  return { client, live };
}

/**
 * Calls `refresh` with the areas that need fetching again when something `interest` shows changes,
 * whoever did it (a second tab or the MCP under your own account counts, and the refresh is silent:
 * no loading flash). A burst (an import of 100 shots) is one call; after a reconnection everything
 * is refreshed once.
 */
export function useLiveRefresh(
  slug: string | null | undefined,
  interest: readonly LiveArea[],
  refresh: (areas: ReadonlySet<LiveArea>) => void,
  windowMs = 400,
): void {
  const { client } = useLive(slug);
  const refreshRef = useRef(refresh);
  refreshRef.current = refresh;
  const key = interest.join(',');
  useEffect(() => {
    if (!client) return;
    const areas = key.split(',').filter(Boolean) as LiveArea[];
    const coalescer = createCoalescer((hit) => refreshRef.current(hit), windowMs);
    const offEvent = client.onEvent((event) => coalescer.add(event.kind, areas));
    const offResync = client.onResync(() => refreshRef.current(new Set(areas)));
    return () => {
      offEvent();
      offResync();
      coalescer.cancel();
    };
  }, [client, key, windowMs]);
}

/**
 * Tells the page this island can fetch its data again, so the pill's «Actualizar» refetches in place
 * instead of reloading (it is only asked for when the person chooses to). `run` should reject when
 * it fails: the page then reloads.
 */
export function useLiveRefresher(
  slug: string | null | undefined,
  areas: readonly LiveArea[],
  run: () => Promise<void> | void,
): void {
  const { client } = useLive(slug);
  const runRef = useRef(run);
  runRef.current = run;
  const key = areas.join(',');
  useEffect(() => {
    if (!client) return;
    return client.registerRefresher(key.split(',').filter(Boolean) as LiveArea[], () =>
      runRef.current(),
    );
  }, [client, key]);
}

/** Says «I am editing this sheet» while `editing` is set (the pill never reloads under an editor). */
export function useEditingPresence(
  slug: string | null | undefined,
  editing: { kind: string; id: string } | null,
): void {
  const { client } = useLive(slug);
  const kind = editing?.kind;
  const id = editing?.id;
  useEffect(() => {
    if (!client || !kind || !id) return;
    client.sendPresence({ editing: { kind, id } });
    return () => client.sendPresence({ editing: null });
  }, [client, kind, id]);
}

export { areaAffected };

/** A clock for countdown-like views: ticks every `ms` while `active`, so a quiet page re-renders never. */
export function useNow(active: boolean, ms = 1000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const t = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(t);
  }, [active, ms]);
  return now;
}

/** The connection indicator of this page's socket (E75), re-evaluated each second while it matters. */
export function useConnection(live: LiveSnapshot): ConnectionView {
  const ticking = live.status === 'reconnecting' || live.reconnectedAt !== null;
  const now = useNow(ticking);
  return connectionView(live, ticking ? now : Date.now());
}
