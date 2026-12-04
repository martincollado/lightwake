// SPDX-License-Identifier: AGPL-3.0-or-later
// Live part of the top bar of every project page (DESIGN.md §6f): the connection indicator, the avatar
// stack with «Ahora en el proyecto», and on the server-rendered pages the floating «Hay cambios ·
// Actualizar» pill. A page never reloads under the person's hands: it asks.
import { Loader, Pencil, RefreshCw } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { affects, isOthers, raisesPill } from '../../lib/liveMap.ts';
import type { NavKey } from '../../lib/nav.ts';
import { summarizeChanges } from '../../lib/presence.ts';
import ConnectionBadge from './ConnectionBadge.tsx';
import PresenceStack from './PresenceStack.tsx';
import { useConnection, useLive } from './useLive.ts';

interface ChangeEvent {
  /** Order of arrival, so a refresh can drop exactly what it has shown. */
  n: number;
  kind: string;
  ids: string[] | null;
  by: string | null;
  /** The agent's name when one made it (ADR-052). */
  agent: string | null;
}

interface Changes {
  events: ChangeEvent[];
  /** The order number of the last «events may have been missed» (0: none). */
  resync: number;
}

export default function LiveBar({
  slug,
  page,
  copy,
  nav,
  avatars = true,
  floating = 'header',
}: {
  slug: string;
  page: NavKey;
  copy: Messages['live'];
  /** Names of the screens (`nav.*`), for «Tabla de planos» in the people list. */
  nav: Record<string, string>;
  avatars?: boolean;
  /** Where the pill floats: under the page header (a sticky bar) or over the screen (the canvas). */
  floating?: 'header' | 'screen';
}) {
  const { client, live } = useLive(slug);
  const connection = useConnection(live);
  const [changes, setChanges] = useState<Changes | null>(null);
  const [refreshing, setRefreshing] = useState(false);
  const seq = useRef(0);

  useEffect(() => {
    if (!client) return;
    const offEvent = client.onEvent((event) => {
      const me = client.getSnapshot().you?.user ?? null;
      if (raisesPill(page, event.kind) && isOthers(event, me))
        setChanges((c) => ({
          events: [
            ...(c?.events ?? []),
            {
              n: ++seq.current,
              kind: event.kind,
              ids: event.ids,
              by: event.by,
              agent: event.agent?.name ?? null,
            },
          ].slice(-200),
          resync: c?.resync ?? 0,
        }));
    });
    // the server says it dropped events (a socket that fell behind): say so rather than show a page
    // that may be old. A reconnection is told apart, by `onMissed`, with what really changed.
    const offResync = client.onResync((reason) => {
      if (reason === 'server')
        setChanges((c) => ({ events: c?.events ?? [], resync: ++seq.current }));
    });
    const offMissed = client.onMissed((missed) => {
      // no answer (no clock, an error): anything may have changed, as before
      if (!missed || (missed.count > 0 && missed.kinds.length === 0)) {
        setChanges((c) => ({ events: c?.events ?? [], resync: ++seq.current }));
        return;
      }
      // a count of 0 raises nothing; otherwise the pill refreshes exactly the kinds of this page
      const kinds = missed.kinds.filter((kind) => affects(page, kind));
      if (kinds.length > 0)
        setChanges((c) => ({
          events: [
            ...(c?.events ?? []),
            ...kinds.map((kind) => ({ n: ++seq.current, kind, ids: null, by: null, agent: null })),
          ].slice(-200),
          resync: c?.resync ?? 0,
        }));
    });
    return () => {
      offEvent();
      offResync();
      offMissed();
    };
  }, [client, page]);

  // which screen we are on, for the others' list; sent again whenever a new socket says hello
  const you = live.you?.peer;
  useEffect(() => {
    if (you) client?.sendPresence({ page });
  }, [client, page, you]);

  const summary = useMemo(
    () =>
      summarizeChanges(
        changes?.events ?? [],
        (u) => live.peers.find((p) => p.kind === 'person' && p.user === u)?.name,
      ),
    [changes, live.peers],
  );
  const editing = Boolean(live.you?.state.editing);

  /**
   * «Actualizar»: islands that can fetch their data again do it in place (the shots table, the sites
   * map); only a page that is just server-rendered, or one whose change nobody refetches, reloads.
   * What arrives while it refetches stays for the next press.
   */
  async function refreshNow() {
    if (!changes || editing || refreshing) return;
    const upTo = seq.current;
    // without events (a gap after a reconnection) nobody knows what changed: every island refetches
    const kinds = [...new Set(changes.events.map((e) => e.kind))];
    setRefreshing(true);
    const done = client ? await client.refreshInPlace(kinds, changes.resync > 0) : false;
    if (!done) {
      window.location.reload();
      return;
    }
    setChanges((c) => {
      if (!c) return null;
      const events = c.events.filter((e) => e.n > upTo);
      const resync = c.resync > upTo ? c.resync : 0;
      return events.length > 0 || resync > 0 ? { events, resync } : null;
    });
    setRefreshing(false);
  }
  const pageLabel = (key: string) => nav[key];
  const meta = [
    summary.shots > 0
      ? summary.shots === 1
        ? copy.pill.shotsOne
        : fmt(copy.pill.shots, { n: summary.shots })
      : null,
    summary.names.length > 0 ? summary.names.join(` ${copy.pill.and} `) : null,
  ].filter((part): part is string => part !== null);

  return (
    <div data-livebar className="flex flex-wrap items-center justify-end gap-3">
      {changes ? (
        <div
          className={`border-accent bg-accent-soft ${floating === 'screen' ? 'fixed top-44' : 'absolute top-full mt-3'} left-1/2 z-40 flex -translate-x-1/2 items-center gap-3 rounded-full border-[1.5px] py-1.5 pr-1.5 pl-4 shadow-xl`}
          data-testid="live-pill"
          role="status"
        >
          {refreshing ? (
            <Loader className="text-accent size-4 motion-safe:animate-spin" aria-hidden="true" />
          ) : editing ? (
            <Pencil className="text-accent size-4" aria-hidden="true" />
          ) : (
            <RefreshCw className="text-accent size-4" aria-hidden="true" />
          )}
          <span className="font-display whitespace-nowrap text-sm font-semibold">
            {refreshing ? copy.pill.refreshing : copy.pill.changes}
          </span>
          {!refreshing ? (
            <span className="text-fg-muted max-w-[16rem] truncate whitespace-nowrap text-sm">
              {editing ? copy.pill.editStays : meta.join(' · ')}
            </span>
          ) : null}
          {!refreshing ? (
            <button
              type="button"
              disabled={editing}
              title={editing ? copy.pill.editStays : undefined}
              onClick={() => void refreshNow()}
              className="bg-accent text-bg focus-visible:ring-accent hover:opacity-90 h-8 rounded-full px-4 text-sm font-medium outline-none focus-visible:ring-2 disabled:opacity-50"
            >
              {copy.pill.refresh}
            </button>
          ) : null}
        </div>
      ) : null}
      <ConnectionBadge
        view={connection}
        copy={copy.connection}
        onRetry={() => client?.retryNow()}
      />
      {avatars && live.status === 'open' ? (
        <div className="max-md:hidden">
          <PresenceStack
            me={live.you}
            peers={live.peers}
            copy={copy.presence}
            pageLabel={pageLabel}
            canFollow={page === 'canvas'}
            following={live.following}
            onFollow={(key) => client?.setFollowing(key)}
          />
        </div>
      ) : null}
    </div>
  );
}
