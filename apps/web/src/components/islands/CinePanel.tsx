// SPDX-License-Identifier: AGPL-3.0-or-later
// Film craft: a query panel over the open-licence cinematography corpus. Same layout and states
// as the reference search (ADR-026): search bar, mono result count, quiet idle / empty / error
// lines. Every result carries its citation (author, licence, link to the source).
import { CircleDashed, NotebookPen, Search, TriangleAlert } from 'lucide-react';
import { lazy, Suspense, useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import {
  type CineResult,
  type CineSearch,
  type CineTab,
  cineClient,
  cleanQuery,
  isNoteSource,
  MAX_QUERY,
  parseTabState,
  safeUrl,
  tabQuery,
} from '../../lib/cine.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave } from '../../lib/leaveGuard.ts';
import { tabClass, tabListClass } from '../../lib/tabs.ts';
import { Button } from '../ui/button.tsx';

const CineNotes = lazy(() => import('./CineNotes.tsx'));

export type CineCopy = Pick<Messages, 'craft' | 'errors' | 'common'>;

interface Props {
  locale: Locale;
  copy: CineCopy;
}

export default function CinePanel({ locale, copy }: Props) {
  const t = copy.craft;
  const [tab, setTab] = useState<CineTab>('search');
  const [noteId, setNoteId] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const [data, setData] = useState<CineSearch | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const noteLeaving: LeaveRef = useRef(null);

  async function run() {
    const q = cleanQuery(query);
    if (!q) {
      setError(t.tooShort);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      setData(await cineClient(browserApi()).search(q));
    } catch (e) {
      setData(null);
      setError(e instanceof ApiError ? (copy.errors[e.kind] ?? t.failed) : t.failed);
    } finally {
      setBusy(false);
    }
  }

  // The tab and the open note live in the URL (`?tab=notes&note=<id>`), so they are linkable.
  useEffect(() => {
    const read = () => {
      const state = parseTabState(window.location.search);
      setTab(state.tab);
      setNoteId(state.note);
    };
    read();
    window.addEventListener('popstate', read);
    return () => window.removeEventListener('popstate', read);
  }, []);

  const go = useCallback((next: CineTab, note: string | null = null, push = true) => {
    const url = `${window.location.pathname}${tabQuery(next, note)}`;
    if (push) window.history.pushState(null, '', url);
    else window.history.replaceState(null, '', url);
    setTab(next);
    setNoteId(note);
  }, []);

  const openNote = useCallback((id: string | null) => go('notes', id, false), [go]);

  /** The open note is saved before its tab leaves the screen. */
  const switchTab = async (next: CineTab) => {
    if (await mayLeave(noteLeaving)) go(next);
  };

  const tabs: { id: CineTab; label: string }[] = [
    { id: 'search', label: t.tabSearch },
    { id: 'notes', label: t.tabNotes },
  ];

  function onTabKey(e: React.KeyboardEvent) {
    if (e.key !== 'ArrowLeft' && e.key !== 'ArrowRight' && e.key !== 'Home' && e.key !== 'End') {
      return;
    }
    e.preventDefault();
    const next: CineTab =
      e.key === 'Home'
        ? 'search'
        : e.key === 'End'
          ? 'notes'
          : tab === 'search'
            ? 'notes'
            : 'search';
    void switchTab(next);
    document.getElementById(`craft-tab-${next}`)?.focus();
  }

  return (
    <div className="min-w-0">
      <h1 className="font-display text-3xl">{t.title}</h1>
      <div
        role="tablist"
        aria-label={t.tabsLabel}
        onKeyDown={onTabKey}
        className={`${tabListClass} mt-4`}
      >
        {tabs.map((x) => (
          <button
            key={x.id}
            id={`craft-tab-${x.id}`}
            type="button"
            role="tab"
            aria-selected={tab === x.id}
            aria-controls={`craft-panel-${x.id}`}
            tabIndex={tab === x.id ? 0 : -1}
            onClick={() => void switchTab(x.id)}
            className={tabClass(tab === x.id)}
          >
            {x.label}
          </button>
        ))}
      </div>
      {tab === 'notes' ? (
        <div id="craft-panel-notes" role="tabpanel" aria-labelledby="craft-tab-notes">
          <Suspense
            fallback={
              <p className="text-fg-muted mt-5 text-sm" role="status">
                {t.notesLoading}
              </p>
            }
          >
            <CineNotes
              locale={locale}
              copy={copy}
              noteId={noteId}
              onOpen={openNote}
              leaving={noteLeaving}
            />
          </Suspense>
        </div>
      ) : null}
      <section
        id="craft-panel-search"
        role="tabpanel"
        aria-labelledby="craft-tab-search"
        hidden={tab !== 'search'}
        className="mt-5"
      >
        <form
          aria-label={t.searchLabel}
          onSubmit={(e) => {
            e.preventDefault();
            void run();
          }}
          className="border-control-border focus-within:ring-accent flex items-center gap-3 rounded-lg border px-4 py-2 focus-within:ring-2"
        >
          <Search className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
          <input
            aria-label={t.searchLabel}
            placeholder={t.searchPlaceholder}
            maxLength={MAX_QUERY}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="text-fg placeholder:text-fg-muted h-8 min-w-0 flex-1 bg-transparent text-sm outline-none"
          />
          <Button type="submit" size="sm" disabled={busy}>
            {t.searchAction}
          </Button>
        </form>

        <div aria-live="polite" className="mt-3 space-y-1">
          {error ? (
            <p className="text-destructive flex items-start gap-2 text-sm">
              <TriangleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              {error}
            </p>
          ) : null}
          {data?.mode === 'lexical' ? (
            <p className="text-fg-muted flex items-start gap-2 text-sm" role="status">
              <CircleDashed className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <span>{t.lexicalNote}</span>
            </p>
          ) : null}
          {data?.translated ? (
            <p className="text-fg-muted text-[0.8125rem]">
              {fmt(t.alsoSearched, { text: data.translated })}
            </p>
          ) : null}
        </div>

        {data && !busy ? (
          <p className="label-mono mt-3">{plural(locale, t.results, data.results.length)}</p>
        ) : null}

        <div className="mt-3">
          {busy ? (
            <p className="text-fg-muted text-sm" role="status">
              {t.searching}
            </p>
          ) : !data ? (
            error ? null : (
              <div className="border-border rounded-lg border p-8 text-center">
                <p className="font-medium">{t.emptyTitle}</p>
                <p className="text-fg-muted mx-auto mt-1 max-w-xl text-sm">{t.emptyBody}</p>
              </div>
            )
          ) : data.results.length === 0 ? (
            <p className="text-fg-muted text-sm">{t.noResults}</p>
          ) : (
            <ul className="space-y-4">
              {data.results.map((r) => (
                <ResultCard
                  key={r.chunk_id}
                  result={r}
                  copy={copy}
                  onOpenNote={(id) => go('notes', id)}
                />
              ))}
            </ul>
          )}
        </div>
      </section>
    </div>
  );
}

function ResultCard({
  result,
  copy,
  onOpenNote,
}: {
  result: CineResult;
  copy: CineCopy;
  onOpenNote: (id: string) => void;
}) {
  const t = copy.craft;
  const [open, setOpen] = useState(false);
  const { source } = result;
  const licenseUrl = safeUrl(source.license_url);
  const sourceUrl = safeUrl(source.url);
  return (
    <li className="border-border bg-surface rounded-lg border p-4">
      <h2 className="text-sm font-medium">
        {result.section ? `${result.section} · ` : ''}
        {source.title}
      </h2>
      <p className={`text-fg mt-2 text-sm whitespace-pre-line ${open ? '' : 'line-clamp-4'}`}>
        {result.text}
      </p>
      {result.text.length > 280 ? (
        <button
          type="button"
          aria-expanded={open}
          onClick={() => setOpen(!open)}
          className="text-accent mt-1 rounded text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          {open ? t.showLess : t.showMore}
        </button>
      ) : null}
      {isNoteSource(source) ? (
        <p className="label-mono mt-3 flex flex-wrap items-center gap-x-3">
          <span className="bg-accent-soft text-accent inline-flex items-center gap-1 rounded-full px-2 py-0.5">
            <NotebookPen className="size-3" aria-hidden="true" />
            {t.notesBadge}
          </span>
          <button
            type="button"
            aria-label={fmt(t.openNoteLabel, { title: source.title })}
            onClick={() => onOpenNote(source.id)}
            className="text-accent rounded underline-offset-2 outline-none hover:underline focus-visible:ring-2 focus-visible:ring-accent"
          >
            {t.openNote}
          </button>
        </p>
      ) : (
        <p className="label-mono mt-3 flex flex-wrap items-center gap-x-2">
          <span>{source.author || t.unknownAuthor}</span>
          <span aria-hidden="true">·</span>
          {licenseUrl ? (
            <a
              href={licenseUrl}
              target="_blank"
              rel="noopener noreferrer"
              aria-label={fmt(t.licenseLink, { license: source.license ?? '' })}
              className="text-accent underline-offset-2 hover:underline"
            >
              {source.license}
            </a>
          ) : (
            <span>{source.license}</span>
          )}
          {sourceUrl ? (
            <>
              <span aria-hidden="true">·</span>
              <a
                href={sourceUrl}
                target="_blank"
                rel="noopener noreferrer"
                className="text-accent underline-offset-2 hover:underline"
              >
                {t.viewSource}
              </a>
            </>
          ) : null}
        </p>
      )}
    </li>
  );
}
