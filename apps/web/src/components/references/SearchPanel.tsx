// SPDX-License-Identifier: AGPL-3.0-or-later
// E91b/e · The Buscar tab: query, sources, orientation and colour, result grid, notices and the
// detail of the selected result (a column when the page is wide, a bottom sheet when it is not).
// The calls are the old ones: one `search` per chosen source, paged, merged in provider order.
import {
  Check,
  Info,
  KeyRound,
  Lock,
  Search,
  SearchX,
  ShieldAlert,
  Timer,
  TriangleAlert,
  WifiOff,
  X,
} from 'lucide-react';
import { useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  COLORS,
  countResults,
  ORIENTATIONS,
  PROVIDER_IDS,
  type ProviderId,
  type ProviderStatus,
  type RefResult,
  referencesClient,
  type SearchPage,
  selectable,
} from '../../lib/references.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Select } from '../ui/input.tsx';
import { Sheet, SheetContent, SheetDescription, SheetTitle } from '../ui/sheet.tsx';
import { DetailPanel } from './DetailPanel.tsx';
import { GRID_COLUMNS } from './LibraryView.tsx';
import { Notice, type NoticeTone } from './Notice.tsx';
import { SourcePill } from './ReferenceCard.tsx';

const KEYS_HREF = '/ajustes?s=keys';
const thumbOf = (r: RefResult) => (r.asset_id ? assetUrl(r.asset_id, 640) : r.thumb_url);

interface SearchNotice {
  key: string;
  tone: NoticeTone;
  icon: typeof Info;
  title: string;
  body?: string;
}

export function SearchPanel({
  copy: t,
  errors,
  locale,
  providers,
  canWrite,
  initialQuery,
  initialShot,
  project,
  wide,
  active,
  onSaved,
}: {
  copy: Messages['references'];
  errors: Messages['errors'];
  locale: Locale;
  providers: ProviderStatus[];
  canWrite: boolean;
  initialQuery: string;
  initialShot: string | null;
  project: string | null;
  /** The page is wide enough for the detail as a column. */
  wide: boolean;
  /** This tab is the one showing (the panel stays mounted to keep the search). */
  active: boolean;
  onSaved: () => Promise<void>;
}) {
  const [shot, setShot] = useState(initialShot);
  const [chosen, setChosen] = useState<ProviderId[]>(selectable(providers));
  const [query, setQuery] = useState(initialQuery);
  const [orientation, setOrientation] = useState('');
  const [color, setColor] = useState('');
  const [pages, setPages] = useState<SearchPage[]>([]);
  const [searched, setSearched] = useState(false);
  const [busy, setBusy] = useState(false);
  const [notices, setNotices] = useState<SearchNotice[]>([]);
  const [selected, setSelected] = useState<RefResult | null>(null);
  // Blocked by the provider's anti-bot wall: as listed by the server, or learnt from a search here.
  const [blockedNow, setBlockedNow] = useState<ProviderId[]>([]);
  const blockedIds = new Set<ProviderId>([
    ...providers.filter((p) => p.status === 'blocked').map((p) => p.provider),
    ...blockedNow,
  ]);
  const label = (id: ProviderId) => t.providers[id];
  const offline = providers.some((p) => p.status === 'offline');
  const needsKey = providers.filter((p) => p.status === 'needs_key').map((p) => p.provider);

  const describe = (error: unknown, provider: ProviderId): SearchNotice => {
    const key = `error:${provider}:${error instanceof ApiError ? error.status : 'x'}`;
    if (error instanceof ApiError) {
      if (error.status === 429)
        return {
          key,
          tone: 'warn',
          icon: Timer,
          title: fmt(t.noticeRateTitle, { provider: label(provider) }),
          body: t.noticeRateBody,
        };
      if (error.status === 403)
        return {
          key,
          tone: 'neutral',
          icon: Lock,
          title: t.noticeViewerTitle,
          body: t.noticeViewerBody,
        };
      if (error.status >= 500)
        return {
          key,
          tone: 'error',
          icon: TriangleAlert,
          title: fmt(t.providerFailed, { provider: label(provider) }),
        };
      return {
        key,
        tone: 'error',
        icon: TriangleAlert,
        title: t.noticeFailedTitle,
        body: errors[error.kind] ?? t.saveFailed,
      };
    }
    return { key, tone: 'error', icon: TriangleAlert, title: t.noticeFailedTitle };
  };

  async function run(pageOf: Map<ProviderId, number>, append: boolean) {
    const q = query.trim();
    if (chosen.length === 0) return;
    if (!q && !(chosen.length === 1 && chosen[0] === 'library')) return;
    setBusy(true);
    setNotices([]);
    const client = referencesClient(browserApi());
    const found: SearchPage[] = [];
    const next: SearchNotice[] = [];
    const blocked: ProviderId[] = [];
    await Promise.all(
      chosen.map(async (provider) => {
        try {
          const page = await client.search({
            q,
            provider,
            page: pageOf.get(provider) ?? 1,
            orientation: orientation || undefined,
            color: color || undefined,
          });
          found.push(page);
          if (page.status === 'blocked') blocked.push(provider);
          for (const filterName of page.ignored_filters) {
            next.push({
              key: `ignored:${provider}:${filterName}`,
              tone: 'info',
              icon: Info,
              title: t.noticeIgnoredTitle,
              body: fmt(t.ignoredFilter, {
                provider: label(provider),
                filter: t.filterNames[filterName as keyof typeof t.filterNames] ?? filterName,
              }),
            });
          }
        } catch (error) {
          next.push(describe(error, provider));
        }
      }),
    );
    found.sort((a, b) => PROVIDER_IDS.indexOf(a.provider) - PROVIDER_IDS.indexOf(b.provider));
    setPages((old) => {
      if (!append) return found;
      const merged = new Map(old.map((p) => [p.provider, p]));
      for (const page of found) {
        const before = merged.get(page.provider);
        merged.set(
          page.provider,
          before ? { ...page, items: [...before.items, ...page.items] } : page,
        );
      }
      return PROVIDER_IDS.flatMap((id) => merged.get(id) ?? []);
    });
    if (blocked.length > 0) {
      setBlockedNow((cur) => [...new Set([...cur, ...blocked])]);
      setChosen((cur) => cur.filter((id) => !blocked.includes(id)));
    }
    setNotices(next);
    setSearched(true);
    setBusy(false);
    if (!append) setSelected(null);
  }

  const toggle = (id: ProviderId) =>
    setChosen((cur) => (cur.includes(id) ? cur.filter((p) => p !== id) : [...cur, id]));
  const nextPages = () => {
    const m = new Map<ProviderId, number>();
    for (const page of pages)
      if (page.has_more && chosen.includes(page.provider)) m.set(page.provider, page.page + 1);
    return m;
  };
  const moreAvailable = pages.some((p) => p.has_more && chosen.includes(p.provider));
  const counts = countResults(pages);
  const items = pages.flatMap((p) => p.items);

  // Standing notices: what the instance, the role and the sources say before and after a search.
  const standing: SearchNotice[] = [];
  if (!canWrite)
    standing.push({
      key: 'viewer',
      tone: 'neutral',
      icon: Lock,
      title: t.noticeViewerTitle,
      body: t.noticeViewerBody,
    });
  if (offline)
    standing.push({
      key: 'offline',
      tone: 'info',
      icon: WifiOff,
      title: t.noticeOfflineTitle,
      body: t.noticeOfflineBody,
    });
  for (const id of blockedIds)
    standing.push({
      key: `blocked:${id}`,
      tone: 'warn',
      icon: ShieldAlert,
      title: fmt(t.noticeBlockedTitle, { provider: label(id) }),
      body: t.noticeBlockedBody,
    });
  if (searched)
    for (const id of needsKey)
      standing.push({
        key: `key:${id}`,
        tone: 'info',
        icon: KeyRound,
        title: fmt(t.noticeKeyTitle, { provider: label(id) }),
        body: t.noticeKeyBody,
      });
  const all = [...standing, ...notices.filter((n) => !standing.some((s) => s.key === n.key))];
  const keyProvider = needsKey[0];
  const showDetail = selected !== null;

  const results = (
    <div className="@container min-w-0">
      {busy && items.length === 0 ? (
        <p className="text-fg-muted text-sm" role="status">
          {t.searching}
        </p>
      ) : !searched ? (
        <div className="border-border text-fg-muted flex flex-col items-center gap-3 rounded-[var(--radius)] border border-dashed px-6 py-14 text-center text-sm">
          <Search className="size-5" aria-hidden="true" />
          {t.idle}
        </div>
      ) : items.length === 0 ? (
        <Notice
          tone="neutral"
          icon={SearchX}
          title={t.noticeNoResultsTitle}
          action={
            keyProvider ? (
              <Button asChild variant="outline" size="sm">
                <a href={KEYS_HREF}>{fmt(t.noticeAddProvider, { provider: label(keyProvider) })}</a>
              </Button>
            ) : undefined
          }
        >
          {t.noticeNoResultsBody}
        </Notice>
      ) : (
        <ul
          aria-label={t.resultsLabel}
          className={cn(
            'grid gap-4',
            wide && showDetail ? 'grid-cols-2 @xl:grid-cols-3' : GRID_COLUMNS,
          )}
        >
          {items.map((r) => {
            const on = selected?.provider === r.provider && selected.id === r.id;
            const lic = r.license.name || t.noLicense;
            const thumb = thumbOf(r);
            return (
              <li key={`${r.provider}:${r.id}`} className="min-w-0">
                <button
                  type="button"
                  onClick={() => setSelected(r)}
                  aria-pressed={on}
                  aria-label={fmt(t.thumbOpen, { title: r.title || t.untitled })}
                  className={cn(
                    'bg-surface focus-visible:ring-accent flex h-full w-full min-w-0 flex-col overflow-hidden rounded-[var(--radius)] border text-left outline-none focus-visible:ring-2',
                    on ? 'border-accent border-2' : 'border-border hover:border-control-border',
                  )}
                >
                  <span className="relative block h-44 w-full shrink-0 overflow-hidden">
                    <FrameImage
                      src={thumb || null}
                      label={t.noImage}
                      loading="lazy"
                      referrerPolicy="no-referrer"
                    />
                    <SourcePill>{label(r.provider)}</SourcePill>
                  </span>
                  <span className="flex min-w-0 flex-col gap-1 p-3.5">
                    <span className="line-clamp-2 text-sm leading-snug font-medium">
                      {r.title || t.untitled}
                    </span>
                    <span className="text-fg-muted line-clamp-2 text-xs">
                      {r.author || t.unknownAuthor} · {lic}
                    </span>
                    {r.provider === 'library' ? (
                      <span className="border-border text-fg-muted mt-1.5 inline-flex w-fit items-center gap-1.5 rounded-md border px-2 py-1 text-xs">
                        {t.inLibrary}
                      </span>
                    ) : null}
                  </span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {moreAvailable ? (
        <div className="mt-6 flex justify-center">
          <Button variant="outline" disabled={busy} onClick={() => void run(nextPages(), true)}>
            {busy ? t.searching : t.moreResults}
          </Button>
        </div>
      ) : null}
    </div>
  );

  const detail = selected ? (
    <DetailPanel
      key={`${selected.provider}:${selected.id}`}
      result={selected}
      copy={t}
      errors={errors}
      canWrite={canWrite}
      shot={shot}
      project={project}
      onClose={() => setSelected(null)}
      onSaved={onSaved}
      asSheet={!wide}
    />
  ) : null;

  return (
    <section className="mt-5" aria-label={t.tabSearch}>
      <form
        aria-label={t.searchLabel}
        onSubmit={(e) => {
          e.preventDefault();
          void run(new Map(), false);
        }}
        className="flex flex-wrap items-center gap-3"
      >
        <div className="border-control-border focus-within:ring-accent flex h-11 min-w-0 flex-1 basis-40 items-center gap-3 rounded-md border px-3 focus-within:ring-2">
          <Search className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
          <input
            aria-label={t.searchLabel}
            placeholder={t.searchPlaceholder}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            className="text-fg placeholder:text-fg-muted h-full min-w-0 flex-1 bg-transparent text-sm outline-none"
          />
        </div>
        {shot ? (
          <span className="border-accent bg-accent-soft text-fg inline-flex h-10 items-center gap-1 rounded-md border pr-1 pl-3 text-[0.8125rem]">
            {fmt(t.fromShot, { code: shot })}
            <button
              type="button"
              aria-label={fmt(t.removeContext, { code: shot })}
              onClick={() => setShot(null)}
              className="focus-visible:ring-accent hover:bg-surface-2 inline-flex size-7 items-center justify-center rounded-sm outline-none focus-visible:ring-2"
            >
              <X className="size-3.5" aria-hidden="true" />
            </button>
          </span>
        ) : null}
        <Button type="submit" className="h-11" disabled={busy || !canWrite}>
          <Search aria-hidden="true" />
          {t.searchAction}
        </Button>
      </form>

      <fieldset className="mt-3 flex flex-wrap items-center gap-2 @max-xl:flex-nowrap @max-xl:overflow-x-auto @max-xl:pb-1 @max-xl:[&>*]:shrink-0 @max-xl:[&>*]:whitespace-nowrap">
        <legend className="sr-only">{t.providersLabel}</legend>
        <span className="text-fg-muted text-sm" aria-hidden="true">
          {t.sourcesLabel}
        </span>
        {PROVIDER_IDS.map((id) => {
          const status = providers.find((p) => p.provider === id);
          const state = blockedIds.has(id) ? 'blocked' : (status?.status ?? 'unknown');
          const usable = state === 'ok';
          const on = usable && chosen.includes(id);
          const why =
            state === 'needs_key'
              ? t.needsKey
              : state === 'offline'
                ? t.offlineChip
                : state === 'blocked'
                  ? t.blockedChip
                  : '';
          return (
            <button
              key={id}
              type="button"
              aria-pressed={on}
              disabled={!usable}
              onClick={() => toggle(id)}
              className={cn(
                'focus-visible:ring-accent inline-flex h-9 items-center gap-1.5 rounded-md border px-3 text-[0.8125rem] outline-none focus-visible:ring-2',
                on ? 'border-accent bg-accent-soft text-fg' : 'border-control-border text-fg-muted',
                !usable && 'opacity-80',
              )}
            >
              {on ? (
                <Check className="size-3.5" aria-hidden="true" />
              ) : !usable ? (
                <Info className="size-3.5" aria-hidden="true" />
              ) : null}
              {label(id)}
              {why ? ` · ${why}` : null}
            </button>
          );
        })}
        {keyProvider ? (
          <a
            href={KEYS_HREF}
            className="text-fg-muted hover:text-fg focus-visible:ring-accent rounded-sm px-1 text-sm underline outline-none focus-visible:ring-2"
          >
            {t.addKeyLink}
          </a>
        ) : null}
        <span className="flex-1" />
        <Select
          aria-label={t.orientation.any}
          value={orientation}
          onChange={(e) => setOrientation(e.target.value)}
          className="h-9 w-auto text-[0.8125rem]"
        >
          <option value="">{t.orientation.any}</option>
          {ORIENTATIONS.map((o) => (
            <option key={o} value={o}>
              {t.orientation[o]}
            </option>
          ))}
        </Select>
        <Select
          aria-label={t.color.any}
          value={color}
          onChange={(e) => setColor(e.target.value)}
          className="h-9 w-auto text-[0.8125rem]"
        >
          <option value="">{t.color.any}</option>
          {COLORS.map((c) => (
            <option key={c} value={c}>
              {t.color[c]}
            </option>
          ))}
        </Select>
      </fieldset>

      {searched ? (
        <p role="status" className="data-mono text-fg-muted mt-4 text-xs">
          {plural(locale, t.results, counts.total)}
          {PROVIDER_IDS.filter((id) => counts.perProvider[id] !== undefined).map((id) => (
            <span key={id}>
              {' · '}
              {label(id)} {counts.perProvider[id]}
            </span>
          ))}
        </p>
      ) : null}

      {all.length > 0 ? (
        <div className="mt-4 grid gap-3 @3xl:grid-cols-2">
          {all.map((n) => (
            <Notice key={n.key} tone={n.tone} icon={n.icon} title={n.title}>
              {n.body}
            </Notice>
          ))}
        </div>
      ) : null}

      <div
        className={cn(
          'mt-5 gap-6',
          wide && showDetail ? 'grid grid-cols-[minmax(0,1fr)_21.25rem] items-start' : 'block',
        )}
      >
        {results}
        {wide ? detail : null}
      </div>

      {!wide && active ? (
        <Sheet open={showDetail} onOpenChange={(open) => !open && setSelected(null)}>
          <SheetContent side="bottom" className="bg-surface text-fg">
            <SheetTitle className="sr-only">{t.drawerTitle}</SheetTitle>
            <SheetDescription className="sr-only">{selected?.title || t.untitled}</SheetDescription>
            {detail}
          </SheetContent>
        </Sheet>
      ) : null}
    </section>
  );
}
