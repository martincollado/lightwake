// SPDX-License-Identifier: AGPL-3.0-or-later
// E91a/c/d · The library: filter bar (text, source, project, shot, sort), tag chips with counts, a
// grid of cards that follows the container's width, "Ver más" by pages of 12 and the empty state.
// The API lists everything (GET /v1/references takes only a single `tag`), so filtering, sorting
// and paging happen here over the loaded list.
import { ImageIcon, Images, Plus, Search } from 'lucide-react';
import { useMemo, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { UnavailableMap } from '../../lib/instagram.ts';
import {
  EMPTY_FILTER,
  filterLibrary,
  isFiltered,
  LIBRARY_PAGE_SIZE,
  type LibraryFilter,
  type LibraryReference,
  type LibrarySort,
  type LibrarySource,
  libraryProjects,
  libraryShots,
  PROVIDER_IDS,
  type ProjectRef,
  tagCounts,
  tagLabel,
} from '../../lib/references.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Select } from '../ui/input.tsx';
import { ReferenceCard } from './ReferenceCard.tsx';

/** Columns follow the page container: 4 at ~58 rem of content (1440 px), 6 from 80 rem (1920 px). */
export const GRID_COLUMNS =
  'grid-cols-[repeat(2,minmax(0,1fr))] @xl:grid-cols-[repeat(3,minmax(0,1fr))] @3xl:grid-cols-[repeat(4,minmax(0,1fr))] @5xl:grid-cols-[repeat(5,minmax(0,1fr))] @7xl:grid-cols-[repeat(6,minmax(0,1fr))]';

const selectClass = 'h-10 w-auto min-w-0 max-w-full';

export function LibraryView({
  library,
  projects,
  canWrite,
  copy: t,
  onSearch,
  onAdd,
  onRemove,
  onOpen,
  unavailable,
}: {
  library: LibraryReference[];
  projects: ProjectRef[];
  canWrite: boolean;
  copy: Messages['references'];
  onSearch: () => void;
  onAdd: () => void;
  onRemove: (reference: LibraryReference) => Promise<string | null>;
  /** Opens the detail of an Instagram reference. */
  onOpen: (reference: LibraryReference) => void;
  /** Instagram posts that did not load the last time they were asked for, by reference id. */
  unavailable: UnavailableMap;
}) {
  const [filter, setFilter] = useState<LibraryFilter>(EMPTY_FILTER);
  const [visible, setVisible] = useState(LIBRARY_PAGE_SIZE);
  const update = (patch: Partial<LibraryFilter>) => {
    setFilter((f) => ({ ...f, ...patch }));
    setVisible(LIBRARY_PAGE_SIZE);
  };

  const tags = useMemo(() => tagCounts(library), [library]);
  const projectOptions = useMemo(() => libraryProjects(library, projects), [library, projects]);
  const shotOptions = useMemo(() => libraryShots(library), [library]);
  const shown = useMemo(
    () => filterLibrary(library, projects, filter),
    [library, projects, filter],
  );
  const filtered = isFiltered(filter);
  const sourceName = (id: LibrarySource) =>
    id === 'instagram' ? t.instagram.source : t.providers[id];

  if (library.length === 0) {
    return (
      <div className="border-border bg-surface/40 mt-5 flex flex-col items-center rounded-[var(--radius)] border border-dashed px-6 py-16 text-center">
        <span className="bg-surface-2 text-fg-muted flex size-14 items-center justify-center rounded-full">
          <Images className="size-6" aria-hidden="true" />
        </span>
        <h2 className="font-display mt-5 text-xl">{t.emptyTitle}</h2>
        <p className="text-fg-muted mt-2 max-w-md text-sm">{t.emptyBody}</p>
        <div className="mt-5 flex flex-wrap justify-center gap-2">
          <Button onClick={onSearch}>
            <Search aria-hidden="true" />
            {t.searchReferences}
          </Button>
          <Button variant="outline" disabled={!canWrite} onClick={onAdd}>
            <Plus aria-hidden="true" />
            {t.addReference}
          </Button>
        </div>
      </div>
    );
  }

  const parts: string[] = [];
  if (filter.text.trim()) parts.push(fmt(t.partText, { text: filter.text.trim() }));
  if (filter.source) parts.push(fmt(t.partSource, { name: sourceName(filter.source) }));
  const project = projects.find((p) => p.slug === filter.project);
  if (project) parts.push(fmt(t.partProject, { name: project.title }));
  if (filter.shot) parts.push(fmt(t.partShot, { code: filter.shot }));
  if (filter.tag) parts.push(fmt(t.partTag, { name: tagLabel(filter.tag) }));

  const page = shown.slice(0, visible);
  const remaining = shown.length - page.length;
  const sortLabels: Record<LibrarySort, string> = {
    recent: t.sortRecent,
    oldest: t.sortOldest,
    title: t.sortTitle,
  };

  return (
    <section className="mt-5" aria-label={t.tabLibrary}>
      <div className="flex flex-wrap items-center gap-2">
        <div className="relative min-w-0 basis-full @3xl:basis-80 @3xl:max-w-md @3xl:flex-1">
          <Search
            className="text-fg-muted pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
            aria-hidden="true"
          />
          <input
            type="search"
            aria-label={t.libraryFilter}
            placeholder={t.libraryFilter}
            value={filter.text}
            onChange={(e) => update({ text: e.target.value })}
            className="border-control-border text-fg placeholder:text-fg-muted focus-visible:ring-accent h-10 w-full rounded-md border bg-transparent pr-3 pl-9 text-sm outline-none focus-visible:ring-2"
          />
        </div>
        <Select
          aria-label={t.filterSource}
          value={filter.source}
          onChange={(e) => update({ source: e.target.value as LibraryFilter['source'] })}
          className={selectClass}
        >
          <option value="">{t.filterSource}</option>
          {[...PROVIDER_IDS, 'instagram' as const].map((id) => (
            <option key={id} value={id}>
              {sourceName(id)}
            </option>
          ))}
        </Select>
        <Select
          aria-label={t.filterProject}
          value={filter.project}
          onChange={(e) => update({ project: e.target.value })}
          className={selectClass}
          disabled={projectOptions.length === 0}
        >
          <option value="">{t.filterProject}</option>
          {projectOptions.map((p) => (
            <option key={p.slug} value={p.slug}>
              {p.title}
            </option>
          ))}
        </Select>
        <Select
          aria-label={t.filterShot}
          value={filter.shot}
          onChange={(e) => update({ shot: e.target.value })}
          className={selectClass}
          disabled={shotOptions.length === 0}
        >
          <option value="">{t.filterShot}</option>
          {shotOptions.map((code) => (
            <option key={code} value={code}>
              {fmt(t.shotChip, { code })}
            </option>
          ))}
        </Select>
        <Select
          aria-label={t.sortLabel}
          value={filter.sort}
          onChange={(e) => update({ sort: e.target.value as LibrarySort })}
          className={cn(selectClass, '@3xl:ml-auto')}
        >
          {(Object.keys(sortLabels) as LibrarySort[]).map((key) => (
            <option key={key} value={key}>
              {sortLabels[key]}
            </option>
          ))}
        </Select>
      </div>

      {tags.length > 0 ? (
        <fieldset className="mt-3 flex flex-wrap gap-2">
          <legend className="sr-only">{t.tagsLabel}</legend>
          <TagChip active={filter.tag === ''} onClick={() => update({ tag: '' })}>
            {t.tagAll} <span className="data-mono text-fg-muted">{library.length}</span>
          </TagChip>
          {tags.map(({ tag, count }) => (
            <TagChip
              key={tag}
              active={filter.tag === tag}
              onClick={() => update({ tag: filter.tag === tag ? '' : tag })}
            >
              {tagLabel(tag)} <span className="data-mono text-fg-muted">{count}</span>
            </TagChip>
          ))}
        </fieldset>
      ) : null}

      {filtered ? (
        <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-1">
          <Button variant="ghost" size="sm" onClick={() => update(EMPTY_FILTER)}>
            {t.clearFilters}
          </Button>
          <p role="status" className="data-mono text-fg-muted text-xs">
            {[fmt(t.resultLine, { shown: shown.length, total: library.length }), ...parts].join(
              ' · ',
            )}
          </p>
        </div>
      ) : null}

      {shown.length === 0 ? (
        <div className="border-border mt-5 flex flex-col items-center rounded-[var(--radius)] border border-dashed px-6 py-12 text-center">
          <ImageIcon className="text-fg-muted size-6" aria-hidden="true" />
          <h2 className="mt-3 font-medium">{t.emptyFilteredTitle}</h2>
          <p className="text-fg-muted mt-1 text-sm">{t.emptyFilteredBody}</p>
        </div>
      ) : (
        <>
          <ul className={cn('mt-5 grid gap-4', GRID_COLUMNS)}>
            {page.map((r) => (
              <li key={r.id} className="min-w-0">
                <ReferenceCard
                  reference={r}
                  projects={projects}
                  copy={t}
                  onRemove={canWrite ? onRemove : undefined}
                  onOpen={onOpen}
                  unavailable={r.id in unavailable}
                />
              </li>
            ))}
          </ul>
          {remaining > 0 ? (
            <div className="mt-6 flex flex-wrap items-center justify-center gap-4">
              <p className="text-fg-muted hidden text-sm @3xl:block">
                {fmt(t.shownOf, { shown: page.length, total: shown.length })}
              </p>
              <Button variant="outline" onClick={() => setVisible((v) => v + LIBRARY_PAGE_SIZE)}>
                <span className="@3xl:hidden">{fmt(t.showMoreRemaining, { n: remaining })}</span>
                <span className="hidden @3xl:inline">{t.showMore}</span>
              </Button>
            </div>
          ) : null}
        </>
      )}
    </section>
  );
}

function TagChip({
  active,
  onClick,
  children,
}: {
  active: boolean;
  onClick: () => void;
  children: React.ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        'focus-visible:ring-accent inline-flex h-8 items-center gap-2 rounded-md border px-3 text-[0.8125rem] outline-none focus-visible:ring-2',
        active
          ? 'border-accent bg-accent-soft text-fg'
          : 'border-control-border text-fg-muted hover:text-fg',
      )}
    >
      {children}
    </button>
  );
}
