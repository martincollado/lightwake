// SPDX-License-Identifier: AGPL-3.0-or-later
// E40b · «Sitios» complement panel of the canvas: a small map, the chosen site and the list of
// the project's sites. Choosing one tells the host which shots to highlight. It fetches its own
// data through the browser API client; the map (MapLibre) is loaded lazily.
import { ExternalLink, MapPinOff, Sun, X } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useMemo, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import {
  type BoardCopy,
  buildSiteRows,
  fetchSiteSun,
  fetchSites,
  nextSelection,
  type SiteRow,
  selectionPayload,
  sitesPageHref,
} from '../../lib/board.ts';
import { fmt } from '../../lib/i18n/index.ts';
import type { LocationSun, SiteLocation } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { useLiveRefresh } from '../live/useLive.ts';
import { RealityBadge } from '../RealityBadge.tsx';

const SitesMap = lazy(() => import('./SitesMap.tsx'));

export interface SitesPanelProps {
  slug: string;
  locale: 'es' | 'en';
  copy: BoardCopy;
  /** Location id of the chosen site; the host owns it. */
  selectedId: string | null;
  /** The host highlights those shots on the canvas; null clears the highlight. */
  onSelect: (site: { id: string; shotCodes: string[] } | null) => void;
  onClose: () => void;
}

type Load =
  | { state: 'loading' }
  | { state: 'error' }
  | { state: 'ready'; locations: SiteLocation[] };

const iconButton =
  'text-fg-muted hover:bg-surface-2 hover:text-fg inline-flex size-8 items-center justify-center rounded-md outline-none focus-visible:ring-2 focus-visible:ring-accent';

export function SitesPanel({ slug, locale, copy, selectedId, onSelect, onClose }: SitesPanelProps) {
  const [load, setLoad] = useState<Load>({ state: 'loading' });
  const [suns, setSuns] = useState<Record<string, LocationSun | null>>({});
  const [attempt, setAttempt] = useState(0);
  // `attempt` re-runs the load when «Reintentar» is pressed.
  // biome-ignore lint/correctness/useExhaustiveDependencies: attempt is the retry trigger
  useEffect(() => {
    let cancelled = false;
    const api = browserApi();
    setLoad({ state: 'loading' });
    fetchSites(api, slug)
      .then((locations) => {
        if (cancelled) return;
        setLoad({ state: 'ready', locations });
        // The sun line is a nicety: fetched per site with coordinates, each failure just omits it.
        for (const l of locations) {
          if (typeof l.lat !== 'number' || typeof l.lon !== 'number') continue;
          void fetchSiteSun(api, slug, l.id).then((sun) => {
            if (!cancelled) setSuns((prev) => ({ ...prev, [l.id]: sun }));
          });
        }
      })
      .catch(() => {
        if (!cancelled) setLoad({ state: 'error' });
      });
    return () => {
      cancelled = true;
    };
  }, [slug, attempt]);

  // Another actor changed a place or a shot: refresh the list without a loading flash.
  useLiveRefresh(slug, ['sites'], () => {
    fetchSites(browserApi(), slug)
      .then((locations) => setLoad({ state: 'ready', locations }))
      .catch(() => undefined);
  });

  const rows = useMemo(
    () => (load.state === 'ready' ? buildSiteRows(load.locations, suns, locale) : []),
    [load, suns, locale],
  );
  const chosen = rows.find((r) => r.id === selectedId) ?? null;

  const choose = useCallback(
    (id: string | null) => onSelect(selectionPayload(rows, id)),
    [rows, onSelect],
  );

  const kicker =
    rows.length === 1 ? copy.sites.kickerOne : fmt(copy.sites.kicker, { n: rows.length });

  return (
    <aside
      aria-labelledby="sites-panel-title"
      onKeyDown={(event) => {
        if (event.key === 'Escape') {
          event.stopPropagation();
          onClose();
        }
      }}
      className="bg-surface border-border text-fg flex max-h-full w-[21.25rem] flex-col overflow-hidden rounded-xl border"
    >
      <header className="flex items-start justify-between gap-2 px-4 pt-4 pb-3">
        <div className="min-w-0">
          {load.state === 'ready' ? <p className="label-mono">{kicker}</p> : null}
          <h2 id="sites-panel-title" className="text-xl font-medium">
            {copy.sites.title}
          </h2>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <a href={sitesPageHref(slug)} aria-label={copy.sites.openPage} className={iconButton}>
            <ExternalLink className="size-4" aria-hidden="true" />
          </a>
          <button
            type="button"
            onClick={onClose}
            aria-label={copy.common.close}
            className={iconButton}
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>
      </header>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pb-3">
        {load.state === 'loading' ? (
          <p role="status" className="text-fg-muted py-6 text-sm">
            {copy.common.loading}
          </p>
        ) : null}

        {load.state === 'error' ? (
          <div role="alert" className="flex flex-col items-start gap-3 py-4">
            <p className="text-warn text-sm">{copy.sites.loadFailed}</p>
            <button
              type="button"
              onClick={() => setAttempt((n) => n + 1)}
              className="border-control-border hover:bg-surface-2 h-8 rounded-md border px-3 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent"
            >
              {copy.common.retry}
            </button>
          </div>
        ) : null}

        {load.state === 'ready' && rows.length === 0 ? (
          <div className="py-6">
            <p className="font-medium">{copy.sites.emptyTitle}</p>
            <p className="text-fg-muted mt-1 text-sm">{copy.sites.emptyBody}</p>
          </div>
        ) : null}

        {load.state === 'ready' && rows.length > 0 ? (
          <>
            {rows.some((r) => r.hasCoords) ? (
              <Suspense
                fallback={
                  <div className="bg-surface-2 border-border h-44 shrink-0 rounded-lg border" />
                }
              >
                <SitesMap
                  rows={rows}
                  selectedId={selectedId}
                  onPick={choose}
                  locale={locale}
                  copy={copy}
                />
              </Suspense>
            ) : null}

            {chosen ? (
              <p className="label-mono" aria-live="polite">
                {fmt(copy.sites.chosen, { name: chosen.name })}
              </p>
            ) : null}

            <ul aria-label={copy.sites.listLabel} className="flex flex-col gap-2">
              {rows.map((row) => (
                <li key={row.id}>
                  <SiteItem
                    row={row}
                    copy={copy}
                    selected={row.id === selectedId}
                    onClick={() => choose(nextSelection(selectedId, row.id))}
                  />
                </li>
              ))}
            </ul>
          </>
        ) : null}
      </div>

      {load.state === 'ready' && rows.length > 0 ? (
        <p className="label-mono border-border border-t px-4 py-3 text-[0.625rem] leading-relaxed">
          {copy.sites.note}
        </p>
      ) : null}
    </aside>
  );
}

function SiteItem({
  row,
  copy,
  selected,
  onClick,
}: {
  row: SiteRow;
  copy: BoardCopy;
  selected: boolean;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      onClick={onClick}
      data-site-id={row.id}
      className={cn(
        'bg-surface hover:bg-surface-2 flex w-full flex-col gap-2 rounded-lg border p-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent',
        selected ? 'border-fg' : 'border-border',
      )}
    >
      <span className="flex items-baseline justify-between gap-3">
        <span className="min-w-0 truncate font-medium">{row.name}</span>
        <span className="data-mono text-fg-muted shrink-0 text-xs">
          {row.shotCodes.length > 0 ? row.shotCodes.join(' · ') : copy.sites.noShots}
        </span>
      </span>
      <span className="flex items-center justify-between gap-3">
        <RealityBadge status={row.reality} label={copy.reality[row.reality]} />
        {row.hasCoords ? (
          row.golden ? (
            <span className="label-mono inline-flex items-center gap-1.5 text-[0.625rem]">
              <Sun className="size-3.5" aria-hidden="true" />
              {fmt(copy.sites.golden, { time: row.golden })}
            </span>
          ) : null
        ) : (
          <span className="label-mono text-warn inline-flex items-center gap-1.5 text-[0.625rem]">
            <MapPinOff className="size-3.5" aria-hidden="true" />
            {copy.sites.noCoords}
          </span>
        )}
      </span>
    </button>
  );
}
