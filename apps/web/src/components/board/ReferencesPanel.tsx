// SPDX-License-Identifier: AGPL-3.0-or-later
// E40b · «Referencias» complement panel of the canvas (ADR-026 inside the board): search the
// library and the open sources without leaving the canvas, then drag a result onto it, or add it
// with its button. Dropped on a shot, the host notes it on the shot and the canvas links them.
// Same slot and size as the Sitios panel; the full library page stays at /referencias.

import { REFERENCE_DRAG_MIME } from '@lightwake/canvas-ui';
import { ExternalLink, ImageUp, Search, TriangleAlert, X } from 'lucide-react';
import { type DragEvent, useEffect, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { fetchShotDetail } from '../../lib/board.ts';
import { coverState } from '../../lib/cover.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import {
  encodeReferenceDrag,
  isRestricted,
  PROVIDER_IDS,
  type ProviderId,
  type ProviderStatus,
  panelQuery,
  type RefResult,
  referencesClient,
  selectable,
} from '../../lib/references.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';

export type ReferencesPanelCopy = Pick<Messages, 'references' | 'errors'>;

export interface ReferencesPanelProps {
  slug: string;
  copy: ReferencesPanelCopy;
  /** The one shot selected on the canvas, if any: the search starts from it and «add» links to it. */
  shotCode: string | null;
  /** Places the result on the canvas (centre of the view, linked to `shotCode`). */
  onAdd: (payload: string) => Promise<void>;
  onClose: () => void;
}

type Notice = { tone: 'ok' | 'error' | 'info'; text: string };

const iconButton =
  'text-fg-muted hover:bg-surface-2 hover:text-fg inline-flex size-8 items-center justify-center rounded-md outline-none focus-visible:ring-2 focus-visible:ring-accent';

const thumbOf = (r: RefResult) => (r.asset_id ? assetUrl(r.asset_id, 320) : r.thumb_url);

export function ReferencesPanel({ slug, copy, shotCode, onAdd, onClose }: ReferencesPanelProps) {
  const t = copy.references;
  const c = t.canvas;
  const [providers, setProviders] = useState<ProviderStatus[] | null>(null);
  // Viewers get a 403 on the providers list: they can browse the library but not add.
  const [canWrite, setCanWrite] = useState(true);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState<RefResult[]>([]);
  const [searched, setSearched] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [notices, setNotices] = useState<Notice[]>([]);
  const [chosen, setChosen] = useState<RefResult | null>(null);
  const [adding, setAdding] = useState(false);
  const [coverAsset, setCoverAsset] = useState<string | null>(null);
  const [coverBusy, setCoverBusy] = useState(false);
  const [coverNote, setCoverNote] = useState<Notice | null>(null);
  const inputRef = useRef<HTMLInputElement>(null);

  const label = (id: ProviderId) => t.providers[id];
  const describe = (error: unknown, provider: ProviderId) => {
    if (error instanceof ApiError) {
      if (error.status === 429) return fmt(t.rateLimited, { provider: label(provider) });
      if (error.status >= 500) return fmt(t.providerFailed, { provider: label(provider) });
      return copy.errors[error.kind] ?? fmt(t.providerFailed, { provider: label(provider) });
    }
    return fmt(t.providerFailed, { provider: label(provider) });
  };

  async function run(q: string, reachable: ProviderId[]) {
    const term = q.trim();
    // With no words only the library answers (its latest entries).
    const sources = term ? reachable : (['library'] as ProviderId[]);
    setBusy(true);
    setNotices([]);
    const client = referencesClient(browserApi());
    const found: { provider: ProviderId; items: RefResult[] }[] = [];
    const next: Notice[] = [];
    await Promise.all(
      sources.map(async (provider) => {
        try {
          const page = await client.search({ q: term, provider });
          found.push({ provider, items: page.items });
          if (page.status === 'blocked') {
            next.push({ tone: 'info', text: fmt(t.blockedNotice, { provider: label(provider) }) });
          }
        } catch (error) {
          next.push({ tone: 'error', text: describe(error, provider) });
        }
      }),
    );
    found.sort((a, b) => PROVIDER_IDS.indexOf(a.provider) - PROVIDER_IDS.indexOf(b.provider));
    setResults(found.flatMap((f) => f.items));
    setNotices(next);
    setSearched(term);
    setChosen(null);
    setBusy(false);
  }

  // The query the panel filled in itself: a new selection may replace it, never one typed by hand
  // (choosing a shot to drop a found image on must not throw the search away).
  const autoQuery = useRef('');
  const queryRef = useRef(query);
  queryRef.current = query;

  // On open: which sources answer, then a first search from the selected shot (or the library).
  // biome-ignore lint/correctness/useExhaustiveDependencies: runs once per opened shot
  useEffect(() => {
    let cancelled = false;
    const api = browserApi();
    (async () => {
      let status: ProviderStatus[] = [];
      try {
        status = await referencesClient(api).providers();
      } catch (error) {
        if (error instanceof ApiError && error.status === 403) setCanWrite(false);
      }
      if (cancelled) return;
      setProviders(status);
      let first = '';
      if (shotCode) {
        try {
          const detail = await fetchShotDetail(api, slug, shotCode);
          if (detail) first = panelQuery(detail.shot.what);
        } catch {
          // no prefill: the person types
        }
      }
      if (cancelled) return;
      const typed = queryRef.current.trim() !== autoQuery.current.trim();
      if (typed && providers !== null) return;
      autoQuery.current = first;
      setQuery(first);
      await run(first, reachableOf(status));
      inputRef.current?.focus();
    })();
    return () => {
      cancelled = true;
    };
  }, [shotCode]);

  const reachableOf = (status: ProviderStatus[]): ProviderId[] => {
    const ok = selectable(status);
    return ok.includes('library') ? ok : ['library', ...ok];
  };
  const offline = (providers ?? []).some((p) => p.status === 'offline');

  const onDragStart = (r: RefResult) => (e: DragEvent<HTMLButtonElement>) => {
    e.dataTransfer.setData(REFERENCE_DRAG_MIME, encodeReferenceDrag(r, t.untitled));
    e.dataTransfer.effectAllowed = 'copy';
  };

  // The canvas host reports the outcome (saved, linked or why not) in its own notice.
  async function add(r: RefResult) {
    setAdding(true);
    try {
      await onAdd(encodeReferenceDrag(r, t.untitled));
      setChosen(null);
    } catch {
      // already reported by the host
    } finally {
      setAdding(false);
    }
  }

  async function makeCover(assetId: string) {
    setCoverBusy(true);
    setCoverNote(null);
    try {
      await browserApi().setCover(slug, assetId);
      setCoverAsset(assetId);
      setCoverNote({ tone: 'ok', text: c.coverSaved });
    } catch {
      setCoverNote({ tone: 'error', text: c.coverFailed });
    } finally {
      setCoverBusy(false);
    }
  }

  // Which image is the cover now, so the action can say «Portada» instead of offering it again.
  useEffect(() => {
    let cancelled = false;
    browserApi()
      .project(slug)
      .then((doc) => {
        if (!cancelled) setCoverAsset(doc.project.cover_asset_id ?? null);
      })
      .catch(() => {
        // the action still works; it just cannot show the current cover
      });
    return () => {
      cancelled = true;
    };
  }, [slug]);

  const chosenCover = coverState(coverAsset, chosen?.asset_id ?? null);

  return (
    <aside
      aria-labelledby="references-panel-title"
      className="bg-surface border-border text-fg flex max-h-full w-[21.25rem] flex-col overflow-hidden rounded-xl border"
    >
      <header className="flex items-start justify-between gap-2 px-4 pt-4 pb-3">
        <div className="min-w-0">
          <p className="label-mono">{shotCode ? fmt(c.forShot, { code: shotCode }) : c.kicker}</p>
          <h2 id="references-panel-title" className="text-xl font-medium">
            {c.title}
          </h2>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          <a href="/referencias" aria-label={c.openPage} title={c.openPage} className={iconButton}>
            <ExternalLink className="size-4" aria-hidden="true" />
          </a>
          <button
            type="button"
            onClick={onClose}
            aria-label={c.close}
            title={c.close}
            className={iconButton}
          >
            <X className="size-4" aria-hidden="true" />
          </button>
        </div>
      </header>

      <search>
        <form
          className="flex gap-2 px-4 pb-3"
          onSubmit={(e) => {
            e.preventDefault();
            if (providers) void run(query, reachableOf(providers));
          }}
        >
          <label className="sr-only" htmlFor="references-panel-q">
            {t.searchLabel}
          </label>
          <input
            ref={inputRef}
            id="references-panel-q"
            type="search"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t.searchPlaceholder}
            className="border-border bg-bg text-fg placeholder:text-fg-subtle focus-visible:ring-accent h-9 min-w-0 flex-1 rounded-md border px-3 text-sm outline-none focus-visible:ring-2"
          />
          <Button
            type="submit"
            size="sm"
            disabled={busy || providers === null}
            aria-label={t.searchAction}
          >
            <Search className="size-4" aria-hidden="true" />
          </Button>
        </form>
      </search>

      <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-4 pb-4">
        {offline ? <p className="text-fg-muted text-xs">{t.offlineNotice}</p> : null}
        {(providers ?? [])
          .filter((p) => p.status === 'blocked')
          .map((p) => (
            <p key={p.provider} role="status" className="text-fg-muted text-xs">
              {fmt(t.blockedNotice, { provider: label(p.provider) })}
            </p>
          ))}
        {canWrite ? (
          <p className="text-fg-muted text-xs">{c.dragHint}</p>
        ) : (
          <p className="text-fg-muted text-xs">{c.viewOnly}</p>
        )}
        {notices.map((n) => (
          <p
            key={n.text}
            role={n.tone === 'error' ? 'alert' : 'status'}
            className={cn('text-sm', n.tone === 'error' ? 'text-destructive' : 'text-fg-muted')}
          >
            {n.text}
          </p>
        ))}

        {busy ? (
          <p role="status" className="text-fg-muted py-4 text-sm">
            {t.searching}
          </p>
        ) : searched === null ? null : results.length === 0 ? (
          <p className="text-fg-muted py-4 text-sm">{searched ? t.noResults : c.libraryEmpty}</p>
        ) : (
          <>
            {searched ? null : <p className="label-mono">{c.recent}</p>}
            <ul className="grid grid-cols-2 gap-2">
              {results.map((r) => {
                const src = thumbOf(r);
                const title = r.title || t.untitled;
                const active = chosen?.provider === r.provider && chosen.id === r.id;
                return (
                  <li key={`${r.provider}:${r.id}`}>
                    <button
                      type="button"
                      draggable={canWrite}
                      onDragStart={onDragStart(r)}
                      onClick={() => {
                        setChosen(active ? null : r);
                        setCoverNote(null);
                      }}
                      aria-pressed={active}
                      aria-label={canWrite ? fmt(c.dragLabel, { title }) : title}
                      title={title}
                      className={cn(
                        'border-border focus-visible:ring-accent relative block aspect-[4/3] w-full overflow-hidden rounded-md border outline-none focus-visible:ring-2',
                        canWrite && 'cursor-grab active:cursor-grabbing',
                        active && 'ring-accent ring-2',
                      )}
                    >
                      <FrameImage
                        src={src || null}
                        label={t.noImage}
                        loading="lazy"
                        draggable={false}
                      />
                      <span className="label-mono bg-surface/85 absolute bottom-1 left-1 rounded px-1">
                        {r.provider === 'library' ? t.myLibrary : label(r.provider)}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          </>
        )}
      </div>
      {chosen ? (
        <section
          aria-label={t.drawerTitle}
          className="border-border bg-surface-2 flex shrink-0 flex-col gap-2 border-t px-4 py-3"
        >
          <p className="text-sm font-medium">{chosen.title || t.untitled}</p>
          <p className="text-fg-muted text-xs">
            {chosen.author || t.unknownAuthor}
            {' · '}
            {chosen.license.url ? (
              <a className="underline" href={chosen.license.url} target="_blank" rel="noreferrer">
                {chosen.license.name || t.noLicense}
              </a>
            ) : (
              chosen.license.name || t.noLicense
            )}
          </p>
          {isRestricted(chosen.license.code) ? (
            <p className="text-warning flex items-start gap-1 text-xs">
              <TriangleAlert className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
              {t.restricted}
            </p>
          ) : null}
          {chosen.source_url ? (
            <a
              className="text-fg-muted text-xs underline"
              href={chosen.source_url}
              target="_blank"
              rel="noreferrer"
            >
              {chosen.provider === 'pexels' ? t.pexelsCredit : t.viewSource}
            </a>
          ) : null}
          {canWrite ? (
            <Button size="sm" disabled={adding} onClick={() => void add(chosen)}>
              {adding ? c.adding : shotCode ? fmt(c.addLinked, { code: shotCode }) : c.add}
            </Button>
          ) : null}
          {canWrite && chosen.asset_id && chosenCover !== 'unavailable' ? (
            chosenCover === 'current' ? (
              <p className="label-mono flex items-center gap-2">
                <ImageUp className="size-4" aria-hidden="true" />
                {c.isCover}
              </p>
            ) : (
              <Button
                size="sm"
                variant="outline"
                disabled={coverBusy}
                onClick={() => void makeCover(chosen.asset_id as string)}
              >
                <ImageUp className="size-4" aria-hidden="true" />
                {c.useAsCover}
              </Button>
            )
          ) : null}
          {coverNote ? (
            <p
              role={coverNote.tone === 'error' ? 'alert' : 'status'}
              className={cn(
                'text-xs',
                coverNote.tone === 'error' ? 'text-destructive' : 'text-fg-muted',
              )}
            >
              {coverNote.text}
            </p>
          ) : null}
        </section>
      ) : null}
    </aside>
  );
}
