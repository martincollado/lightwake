// SPDX-License-Identifier: AGPL-3.0-or-later
// E91 · Reference library with a search tab (ADR-026). The header, the underline tabs and the two
// views: the library (LibraryView) and the search (SearchPanel). Sources are chips (glyph + text),
// thumbnails come straight from the provider CDNs and saving goes through the API (which downloads
// or keeps only the link).
import { Plus, Search } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { Locale, Messages } from '../../lib/i18n/index.ts';
import {
  clearUnavailable,
  instagramOf,
  loadUnavailable,
  markUnavailable,
  saveUnavailable,
  type UnavailableMap,
} from '../../lib/instagram.ts';
import {
  type LibraryReference,
  type ProjectRef,
  type ProviderStatus,
  referencesClient,
} from '../../lib/references.ts';
import type { Role } from '../../lib/types.ts';
import { AddReferenceDialog } from '../references/AddReferenceDialog.tsx';
import { InstagramDetail } from '../references/InstagramDetail.tsx';
import { LibraryView } from '../references/LibraryView.tsx';
import { SearchPanel } from '../references/SearchPanel.tsx';
import { Button } from '../ui/button.tsx';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '../ui/sheet.tsx';
import { UnderlineTabs } from '../ui/UnderlineTabs.tsx';

export type ReferencesCopy = Pick<Messages, 'references' | 'errors'>;

interface Props {
  initialLibrary: LibraryReference[];
  initialProviders: ProviderStatus[];
  projects: ProjectRef[];
  locale: Locale;
  role: Role | null;
  copy: ReferencesCopy;
  initialTab: 'library' | 'search';
  initialQuery: string;
  shot: string | null;
  project: string | null;
}

type Tab = 'library' | 'search';

/** The detail goes in a column from this page width (rem); below it, in a bottom sheet. */
const WIDE_REM = 48;

/** Whether the element is at least `rem` wide: the container decides, never the window. */
function useWide(rem: number) {
  const ref = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const measure = () => {
      const root = Number.parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      setWide(el.clientWidth / root >= rem);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [rem]);
  return { ref, wide };
}

export default function ReferencesPage(props: Props) {
  const t = props.copy.references;
  const canWrite = props.role === 'owner' || props.role === 'editor';
  const [tab, setTab] = useState<Tab>(props.initialTab);
  const [library, setLibrary] = useState(props.initialLibrary);
  const [adding, setAdding] = useState(false);
  const { ref, wide } = useWide(WIDE_REM);
  const [openId, setOpenId] = useState<string | null>(null);
  // «Privada o eliminada» is learned in this browser, after a click, so it is kept here.
  const [unavailable, setUnavailable] = useState<UnavailableMap>(() =>
    typeof window === 'undefined' ? {} : loadUnavailable(window.localStorage),
  );
  const changeUnavailable = useCallback((change: (map: UnavailableMap) => UnavailableMap) => {
    setUnavailable((map) => {
      const next = change(map);
      saveUnavailable(window.localStorage, next);
      return next;
    });
  }, []);
  const markGone = useCallback(
    (id: string) => changeUnavailable((map) => markUnavailable(map, id, new Date())),
    [changeUnavailable],
  );
  const clearGone = useCallback(
    (id: string) => changeUnavailable((map) => (id in map ? clearUnavailable(map, id) : map)),
    [changeUnavailable],
  );
  const opened = library.find((r) => r.id === openId) ?? null;
  const openedInfo = opened ? instagramOf(opened) : null;

  const refreshLibrary = useCallback(async () => {
    try {
      setLibrary(await referencesClient(browserApi()).library());
    } catch {
      // Keep what is on screen; the next save or tab switch tries again.
    }
  }, []);

  const remove = async (reference: LibraryReference): Promise<string | null> => {
    try {
      await browserApi().removeReference(reference.id);
      setLibrary((list) => list.filter((r) => r.id !== reference.id));
      clearGone(reference.id);
      return null;
    } catch {
      return t.removeFailed;
    }
  };

  const open = (next: Tab) => {
    setTab(next);
    if (next === 'library') void refreshLibrary();
  };

  return (
    <div ref={ref} className="@container flex min-w-0 flex-col">
      <header className="flex flex-wrap items-start justify-between gap-x-6 gap-y-3">
        <div className="min-w-0 flex-1 basis-56">
          <h1 className="font-display text-3xl">{t.title}</h1>
          <p className="text-fg-muted mt-2 max-w-3xl text-sm">
            {tab === 'library' ? t.subtitleLibrary : t.subtitleSearch}
          </p>
        </div>
        <div className="flex shrink-0 items-center gap-2">
          <Button
            variant="outline"
            disabled={!canWrite}
            onClick={() => setAdding(true)}
            aria-label={t.addReference}
            className="@max-xl:w-10 @max-xl:px-0"
          >
            <Plus aria-hidden="true" />
            <span className="@max-xl:hidden">{t.addReference}</span>
          </Button>
          <Button
            onClick={() => open('search')}
            aria-label={t.searchReferences}
            className="@max-xl:w-10 @max-xl:px-0"
          >
            <Search aria-hidden="true" />
            <span className="@max-xl:hidden">{t.searchReferences}</span>
          </Button>
        </div>
      </header>

      <UnderlineTabs
        className="mt-5"
        label={t.tabsLabel}
        value={tab}
        onChange={open}
        tabs={[
          { id: 'library', label: t.tabLibrary, count: library.length },
          { id: 'search', label: t.tabSearch },
        ]}
      />

      <div hidden={tab !== 'library'}>
        <LibraryView
          library={library}
          projects={props.projects}
          canWrite={canWrite}
          copy={t}
          onSearch={() => open('search')}
          onAdd={() => setAdding(true)}
          onRemove={remove}
          onOpen={(reference) => setOpenId(reference.id)}
          unavailable={unavailable}
        />
      </div>
      <div hidden={tab !== 'search'}>
        <SearchPanel
          copy={t}
          errors={props.copy.errors}
          locale={props.locale}
          providers={props.initialProviders}
          canWrite={canWrite}
          initialQuery={props.initialQuery}
          initialShot={props.shot}
          project={props.project}
          wide={wide}
          active={tab === 'search'}
          onSaved={refreshLibrary}
        />
      </div>

      <AddReferenceDialog
        open={adding}
        onOpenChange={setAdding}
        copy={t}
        errors={props.copy.errors}
        projects={props.projects}
        onAdded={refreshLibrary}
      />

      <Sheet open={Boolean(opened && openedInfo)} onOpenChange={(next) => !next && setOpenId(null)}>
        <SheetContent
          side={wide ? 'right' : 'bottom'}
          className="bg-surface text-fg data-[side=right]:w-full data-[side=right]:max-w-[34rem] data-[side=bottom]:h-[88dvh]"
        >
          <SheetTitle className="sr-only">{t.drawerTitle}</SheetTitle>
          <SheetDescription className="sr-only">{opened?.title || t.untitled}</SheetDescription>
          {opened && openedInfo ? (
            <InstagramDetail
              key={opened.id}
              reference={opened}
              info={openedInfo}
              projects={props.projects}
              copy={t}
              locale={props.locale}
              unavailableAt={unavailable[opened.id] ?? null}
              canWrite={canWrite}
              onMark={markGone}
              onClear={clearGone}
              onRemove={remove}
              onClose={() => setOpenId(null)}
            />
          ) : null}
        </SheetContent>
      </Sheet>
    </div>
  );
}
