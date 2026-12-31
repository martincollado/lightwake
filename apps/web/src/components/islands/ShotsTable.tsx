// SPDX-License-Identifier: AGPL-3.0-or-later
// E7 · Shots table: filters, search and reorder by dragging (pragmatic-drag-and-drop) or with the
// keyboard on the handle. Reordering calls POST shots/order; the server renumbers the codes, so the
// project is re-read afterwards. Grouped by site (the default) an editor picks shots and changes
// them together from the bar below (lib/bulk.ts); reordering needs the ungrouped list.
import {
  draggable,
  dropTargetForElements,
  monitorForElements,
} from '@atlaskit/pragmatic-drag-and-drop/element/adapter';
import { GripVertical, Search, X } from 'lucide-react';
import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import {
  type Applied,
  addGear,
  addPermit,
  ChangedMeanwhile,
  putSite,
  setReality,
  setShootStatus,
} from '../../lib/bulk.ts';
import { countExamples, showExampleBanner } from '../../lib/examples.ts';
import { formatRange, todayIn } from '../../lib/format.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { leftProjectText, undoRefusedText } from '../../lib/places.ts';
import { isRealityStatus } from '../../lib/reality.ts';
import { groupBySite, type ShotGroup } from '../../lib/shotGroups.ts';
import { staleFrom } from '../../lib/stale.ts';
import type { Part, Permit, RealityStatus, Shot } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { AnchorPill } from '../assistant/AnchoredFindings.tsx';
import { type EntityRef, SELECT_EVENT } from '../assistant/assistantModel.ts';
import { assistant } from '../assistant/assistantStore.ts';
import BulkBar, { type BulkRequest } from '../bulk/BulkBar.tsx';
import { useLiveRefresher } from '../live/useLive.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Input, Select } from '../ui/input.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import DeleteRows from './DeleteRows.tsx';
import ExampleBanner from './ExampleBanner.tsx';

export type ShotsTableCopy = Pick<
  Messages,
  | 'shots'
  | 'enums'
  | 'common'
  | 'assistant'
  | 'deletes'
  | 'errors'
  | 'onboarding'
  | 'bulk'
  | 'shotSites'
  | 'places'
  | 'sitesEdit'
>;

interface Props {
  slug: string;
  initialShots: Shot[];
  parts: Part[];
  copy: ShotsTableCopy;
  canEdit: boolean;
  initialReality?: string | null;
  initialShoot?: string | null;
  initialPermits: Permit[];
  /** Where a reality check is dated; the browser's zone when the project says none. */
  timeZone?: string | null;
  locale: Locale;
}

const partOf = (code: string) => code.split('.')[0] ?? '';

function ShotRow({
  shot,
  index,
  copy,
  draggableRow,
  onMove,
  slug,
  selected,
  onToggle,
  selectable,
  grouped,
}: {
  shot: Shot;
  index: number;
  copy: ShotsTableCopy;
  draggableRow: boolean;
  onMove: (from: number, to: number) => void;
  slug: string;
  selected: boolean;
  onToggle: (code: string) => void;
  selectable: boolean;
  grouped: boolean;
}) {
  const rowRef = useRef<HTMLTableRowElement>(null);
  const handleRef = useRef<HTMLButtonElement>(null);
  const [over, setOver] = useState(false);
  const [dragging, setDragging] = useState(false);

  useEffect(() => {
    const row = rowRef.current;
    const handle = handleRef.current;
    if (!row || !handle || !draggableRow) return;
    const data = { code: shot.code, index };
    const cleanups = [
      draggable({
        element: handle,
        getInitialData: () => data,
        onDragStart: () => setDragging(true),
        onDrop: () => setDragging(false),
      }),
      dropTargetForElements({
        element: row,
        getData: () => data,
        onDragEnter: () => setOver(true),
        onDragLeave: () => setOver(false),
        onDrop: () => setOver(false),
      }),
    ];
    return () => {
      for (const cleanup of cleanups) cleanup();
    };
  }, [shot.code, index, draggableRow]);

  const reality = isRealityStatus(shot.reality.status) ? shot.reality.status : 'to_check';
  const range = formatRange(shot.start_s, shot.end_s);
  const t = copy.shots;

  return (
    <tr
      ref={rowRef}
      data-entity={`shot:${shot.code}`}
      data-selected={selected ? 'true' : undefined}
      onMouseEnter={() => assistant.setHover({ kind: 'shot', code: shot.code })}
      onMouseLeave={() => assistant.setHover(null)}
      onClick={(event) => {
        if (!selectable) return;
        if (!(event.target as HTMLElement).closest('a,button,input,label,select,textarea')) {
          onToggle(shot.code);
        }
      }}
      className={cn(
        'border-t border-border align-middle hover:bg-surface-2/60',
        selected && 'bg-accent-soft/60',
        over && 'bg-accent-soft',
        dragging && 'opacity-50',
      )}
    >
      {selectable ? (
        <td className="w-11 p-0">
          <Check
            label={fmt(copy.bulk.list.selectShot, { code: shot.code })}
            checked={selected}
            onChange={() => onToggle(shot.code)}
          />
        </td>
      ) : null}
      <td className={cn('hidden w-8 pl-2', !grouped && '@xl:table-cell')}>
        {draggableRow ? (
          <button
            ref={handleRef}
            type="button"
            aria-label={fmt(t.drag, { code: shot.code })}
            className="cursor-grab rounded-sm p-1 text-fg-muted hover:text-fg"
            onKeyDown={(event) => {
              if (event.key === 'ArrowUp') {
                event.preventDefault();
                onMove(index, index - 1);
              } else if (event.key === 'ArrowDown') {
                event.preventDefault();
                onMove(index, index + 1);
              }
            }}
          >
            <GripVertical className="size-4" aria-hidden="true" />
          </button>
        ) : null}
      </td>
      <td className="w-14 py-2 pr-3 pl-1">
        {/* E-shots · the 40×24 thumbnail: the active frame, or the cinematic fallback */}
        <div className="h-6 w-10 overflow-hidden rounded-sm">
          <FrameImage
            src={shot.frame ? assetUrl(shot.frame.asset, 320) : null}
            code={shot.code}
            loading="lazy"
          />
        </div>
      </td>
      <td className="data-mono hidden py-2 pr-4 text-sm whitespace-nowrap @xl:table-cell">
        <a
          href={`/p/${encodeURIComponent(slug)}/planos/${encodeURIComponent(shot.code)}`}
          aria-label={fmt(t.open, { code: shot.code })}
          className="hover:text-accent hover:underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:min-w-11 pointer-coarse:items-center"
        >
          {shot.code}
        </a>
        <span className="mt-1 block empty:hidden @4xl:mt-0 @4xl:ml-2 @4xl:inline-block @4xl:align-middle">
          <AnchorPill entity={`shot:${shot.code}`} copy={copy.assistant} />
        </span>
      </td>
      <td className="max-w-[28rem] py-2 pr-3 text-sm @xl:pr-4">
        <div className="data-mono flex flex-wrap items-center gap-2 text-xs text-fg-muted @xl:hidden">
          <a
            href={`/p/${encodeURIComponent(slug)}/planos/${encodeURIComponent(shot.code)}`}
            aria-label={fmt(t.open, { code: shot.code })}
            className="inline-flex min-h-11 min-w-11 items-center hover:text-accent hover:underline"
          >
            {shot.code}
          </a>
          <AnchorPill entity={`shot:${shot.code}`} copy={copy.assistant} />
        </div>
        <span className={shot.is_example ? 'text-fg-muted' : undefined}>
          {shot.what || t.notSet}
        </span>
        {shot.is_example ? (
          <span className="label-mono border-control-border ml-2 inline-block rounded-full border px-2 py-px align-middle text-[0.5625rem]">
            {copy.onboarding.examples.pill}
          </span>
        ) : null}
        <div className="mt-1.5 @xl:hidden">
          <RealityBadge status={reality} label={copy.enums.reality[reality]} />
        </div>
      </td>
      <td className="hidden py-2 pr-4 text-sm text-fg-muted @3xl:table-cell">
        {shot.locations[0] ?? copy.bulk.list.noSite}
      </td>
      <td className="data-mono hidden whitespace-nowrap py-2 pr-4 text-xs text-fg-muted @xl:table-cell">
        {range}
      </td>
      <td className="data-mono hidden py-2 pr-4 text-xs text-info @3xl:table-cell">
        {shot.voice_block ?? copy.common.noValue}
      </td>
      <td className="hidden py-2 pr-4 text-sm @3xl:table-cell">
        {shot.permits.length > 0 ? shot.permits.join(', ') : t.noPermit}
      </td>
      <td className="hidden py-2 pr-3 @xl:table-cell">
        <RealityBadge status={reality} label={copy.enums.reality[reality]} />
      </td>
    </tr>
  );
}

/** A checkbox with a 44 px target around it. */
function Check({
  label,
  checked,
  mixed = false,
  onChange,
}: {
  label: string;
  checked: boolean;
  mixed?: boolean;
  onChange: () => void;
}) {
  const ref = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (ref.current) ref.current.indeterminate = mixed;
  }, [mixed]);
  return (
    <label className="flex size-11 cursor-pointer items-center justify-center">
      <input
        ref={ref}
        type="checkbox"
        aria-label={label}
        className="size-4 cursor-pointer accent-[var(--accent)]"
        checked={checked}
        onChange={onChange}
      />
    </label>
  );
}

export default function ShotsTable({
  slug,
  initialShots,
  parts: initialParts,
  copy,
  canEdit,
  initialReality,
  initialShoot,
  initialPermits,
  timeZone,
  locale,
}: Props) {
  const t = copy.shots;
  const list = useRef<HTMLDivElement>(null);
  const [shots, setShots] = useState<Shot[]>(initialShots);
  const [parts, setParts] = useState<Part[]>(initialParts);
  const [permits, setPermits] = useState<Permit[]>(initialPermits);
  const [groupBy, setGroupBy] = useState<'site' | 'none'>('site');
  const [partFilter, setPartFilter] = useState('');
  const [placeFilter, setPlaceFilter] = useState('');
  const [realityFilter, setRealityFilter] = useState(
    initialReality && isRealityStatus(initialReality) ? initialReality : '',
  );
  const [unshotOnly, setUnshotOnly] = useState(initialShoot === 'pending');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState<{ tone: 'busy' | 'error'; text: string } | null>(null);
  const shotsRef = useRef(shots);
  shotsRef.current = shots;
  // a reorder in flight: a refetch waits for it so it never shows the order before it landed
  const reordering = useRef<Promise<void> | null>(null);
  // The pill's «Actualizar» refetches the table in place instead of reloading the page.
  useLiveRefresher(slug, ['shotsTable'], async () => {
    await reordering.current;
    await reload();
  });
  async function reload() {
    const doc = await browserApi().project(slug);
    setShots(doc.shots);
    setParts(doc.parts);
    setPermits(doc.permits);
  }
  // Rows the person picked (or that the assistant panel pointed at) are the assistant's context.
  const [selected, setSelected] = useState<string[]>([]);

  function pick(codes: string[]) {
    setSelected(codes);
    assistant.setSelection(codes.map((code): EntityRef => ({ kind: 'shot', code })));
  }

  useEffect(() => {
    // A finding clicked in the panel: select that shot and bring its row into view.
    const onSelect = (event: Event) => {
      const detail = (event as CustomEvent<EntityRef>).detail;
      if (detail?.kind !== 'shot' || !detail.code) return;
      setSelected([detail.code]);
      for (const row of document.querySelectorAll('tr[data-entity]')) {
        if ((row as HTMLElement).dataset.entity === `shot:${detail.code}`) {
          row.scrollIntoView?.({ block: 'center' });
        }
      }
    };
    window.addEventListener(SELECT_EVENT, onSelect);
    return () => {
      window.removeEventListener(SELECT_EVENT, onSelect);
      assistant.setSelection([]);
    };
  }, []);

  function toggle(code: string) {
    pick(selected.includes(code) ? selected.filter((c) => c !== code) : [...selected, code]);
  }

  const places = useMemo(
    () => [...new Set(shots.map((s) => s.group).filter((g): g is string => !!g))],
    [shots],
  );
  const filtering =
    partFilter !== '' || placeFilter !== '' || realityFilter !== '' || unshotOnly || query !== '';

  const shown = shots.filter((shot) => {
    if (partFilter && partOf(shot.code) !== partFilter) return false;
    if (placeFilter && shot.group !== placeFilter) return false;
    if (realityFilter && shot.reality.status !== realityFilter) return false;
    if (unshotOnly && shot.shoot_status !== 'pending') return false;
    if (query) {
      const haystack =
        `${shot.code} ${shot.what ?? ''} ${shot.group ?? ''} ${shot.locations.join(' ')} ${shot.text ?? ''}`.toLowerCase();
      if (!haystack.includes(query.toLowerCase())) return false;
    }
    return true;
  });

  const grouped = groupBy === 'site';
  // What a hidden row cannot show is not changed: the bar acts on the chosen rows on screen.
  const chosen = canEdit ? shown.filter((shot) => selected.includes(shot.code)) : [];

  // Bulk changes (lib/bulk.ts): applied at once, one at a time, with their way back.
  const [working, setWorking] = useState(false);
  const [undo, setUndo] = useState<{
    kind: BulkRequest['kind'];
    message: string;
    run: Applied['undo'];
  } | null>(null);
  const [notice, setNotice] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [barHeight, setBarHeight] = useState(0);
  const dismiss = useCallback(() => setUndo(null), []);
  const message = working ? { tone: 'ok' as const, text: copy.bulk.working } : notice;

  const failure = (error: unknown) => {
    if (error instanceof ChangedMeanwhile || staleFrom(error)) return copy.bulk.stale;
    return error instanceof ApiError
      ? (copy.errors[error.kind] ?? copy.bulk.failed)
      : copy.bulk.failed;
  };

  /** One write; the list is re-read either way, so what shows is what the server has. */
  async function write(action: () => Promise<void>, refused?: (error: unknown) => string | null) {
    setWorking(true);
    setNotice(null);
    setUndo(null);
    try {
      await action();
    } catch (error) {
      setNotice({ tone: 'error', text: refused?.(error) ?? failure(error) });
    }
    try {
      await reload();
    } catch {
      setNotice({ tone: 'error', text: copy.bulk.bar.loadFailed });
    }
    setWorking(false);
  }

  function apply(request: BulkRequest) {
    if (working || chosen.length === 0) return;
    const api = browserApi();
    const run = (): Promise<Applied | null> => {
      switch (request.kind) {
        case 'site':
          return putSite(api, slug, chosen, request.site);
        case 'reality':
          return setReality(api, slug, chosen, request.status, todayIn(timeZone));
        case 'permit':
          return addPermit(api, slug, chosen, request.entity);
        case 'shoot':
          return setShootStatus(api, slug, chosen, request.status);
        case 'gear':
          return addGear(api, slug, chosen, request.itemIds);
      }
    };
    void write(async () => {
      const done = await run();
      if (!done) {
        setNotice({ tone: 'ok', text: copy.bulk.nothing });
        return;
      }
      const message = [
        plural(locale, copy.bulk.done[request.kind], done.count),
        leftProjectText(locale, copy.places, done.left),
      ]
        .filter(Boolean)
        .join('. ');
      setUndo({ kind: request.kind, message, run: done.undo });
    });
  }

  const revert = () => {
    if (!undo || working) return;
    void write(
      async () => {
        const undone = await undo.run();
        setNotice({ tone: 'ok', text: undone.kept ? copy.shotSites.undoKept : copy.bulk.undone });
      },
      (error) => (undo.kind === 'site' ? undoRefusedText(copy.places, error) : null),
    );
  };

  async function reorder(from: number, to: number) {
    const current = shotsRef.current;
    if (from === to || to < 0 || to >= current.length) return;
    const next = [...current];
    const [moved] = next.splice(from, 1);
    if (!moved) return;
    next.splice(to, 0, moved);
    setShots(next);
    setStatus({ tone: 'busy', text: t.reordering });
    const api = browserApi();
    const done = (async () => {
      try {
        await api.orderShots(
          slug,
          next.map((s) => s.code),
        );
        const fresh = await api.project(slug);
        setShots(fresh.shots);
        setStatus(null);
      } catch {
        setShots(current);
        setStatus({ tone: 'error', text: t.reorderFailed });
      }
    })();
    reordering.current = done;
    await done;
    if (reordering.current === done) reordering.current = null;
  }

  useEffect(() => {
    if (!canEdit || filtering || grouped) return;
    return monitorForElements({
      onDrop: ({ source, location }) => {
        const target = location.current.dropTargets[0];
        if (!target) return;
        const from = source.data.index;
        const to = target.data.index;
        if (typeof from === 'number' && typeof to === 'number') void reorder(from, to);
      },
    });
  });

  const filterChip =
    'inline-flex h-9 pointer-coarse:h-11 items-center gap-2 rounded-md border border-control-border bg-surface-2 px-3 text-sm';

  const exampleCount = countExamples(shots);
  const groups = grouped ? groupBySite(shown) : [];

  const rowOf = (shot: Shot) => (
    <ShotRow
      key={shot.code}
      shot={shot}
      index={shots.indexOf(shot)}
      copy={copy}
      slug={slug}
      draggableRow={canEdit && !filtering && !grouped}
      onMove={reorder}
      selected={selected.includes(shot.code)}
      onToggle={toggle}
      selectable={canEdit}
      grouped={grouped}
    />
  );

  const groupHeader = (group: ShotGroup) => {
    const codes = group.shots.map((shot) => shot.code);
    const picked = codes.filter((code) => selected.includes(code)).length;
    const name =
      group.kind === 'sited' ? copy.bulk.list.sited : (group.label ?? copy.bulk.list.noPlace);
    const meta =
      group.kind === 'sited'
        ? plural(locale, copy.bulk.list.sitedMeta, codes.length, {
            sites: plural(locale, copy.bulk.list.sites, group.sites),
          })
        : plural(locale, copy.bulk.list.unsitedMeta, codes.length);
    return (
      <tr className="border-t border-border bg-surface-2/60">
        {canEdit ? (
          <td className="w-11 p-0">
            <Check
              label={fmt(copy.bulk.list.selectGroup, { name })}
              checked={picked === codes.length}
              mixed={picked > 0 && picked < codes.length}
              onChange={() =>
                pick(
                  picked === codes.length
                    ? selected.filter((code) => !codes.includes(code))
                    : [...new Set([...selected, ...codes])],
                )
              }
            />
          </td>
        ) : null}
        <th scope="colgroup" colSpan={10} className="min-h-11 py-3 pr-3 pl-1 text-left">
          <span className="mr-3 text-sm font-semibold break-words">{name}</span>
          <span className="text-xs font-normal text-fg-muted">{meta}</span>
        </th>
      </tr>
    );
  };

  return (
    <div ref={list}>
      {showExampleBanner(exampleCount, canEdit) ? (
        <ExampleBanner
          slug={slug}
          examples={exampleCount.examples}
          total={exampleCount.total}
          copy={copy}
        />
      ) : null}
      <div className="flex flex-wrap items-center gap-3">
        <Select
          className="h-9 w-auto text-[0.8125rem] pointer-coarse:h-11"
          aria-label={t.filterPart}
          value={partFilter}
          onChange={(event) => setPartFilter(event.target.value)}
        >
          <option value="">{t.filterAllParts}</option>
          {parts.map((part) => (
            <option key={part.order} value={String(part.order)}>
              {part.order} · {part.name}
            </option>
          ))}
        </Select>
        <Select
          className="h-9 w-auto text-[0.8125rem] pointer-coarse:h-11"
          aria-label={t.filterPlace}
          value={placeFilter}
          onChange={(event) => setPlaceFilter(event.target.value)}
        >
          <option value="">{t.filterAllPlaces}</option>
          {places.map((place) => (
            <option key={place} value={place}>
              {place}
            </option>
          ))}
        </Select>
        <Select
          className="h-9 w-auto text-[0.8125rem] pointer-coarse:h-11"
          aria-label={t.filterReality}
          value={realityFilter}
          onChange={(event) => setRealityFilter(event.target.value)}
        >
          <option value="">{t.filterAllReality}</option>
          {(Object.keys(copy.enums.reality) as RealityStatus[]).map((value) => (
            <option key={value} value={value}>
              {copy.enums.reality[value]}
            </option>
          ))}
        </Select>
        <button
          type="button"
          aria-pressed={unshotOnly}
          onClick={() => setUnshotOnly((on) => !on)}
          className={cn(filterChip, unshotOnly ? 'text-fg' : 'bg-transparent text-fg-muted')}
        >
          {t.filterUnshot}
          {unshotOnly ? <X className="size-3.5" aria-label={t.clearFilter} /> : null}
        </button>
        <Select
          className="h-9 w-auto text-[0.8125rem] pointer-coarse:h-11"
          aria-label={copy.bulk.list.groupBy}
          value={groupBy}
          onChange={(event) => setGroupBy(event.target.value === 'none' ? 'none' : 'site')}
        >
          <option value="site">{copy.bulk.list.bySite}</option>
          <option value="none">{copy.bulk.list.byNone}</option>
        </Select>
        {partFilter ? (
          <DeleteRows
            slug={slug}
            kind="parts"
            refs={[partFilter]}
            name={partFilter}
            shotCount={shots.filter((shot) => partOf(shot.code) === partFilter).length}
            canEdit={canEdit}
            copy={copy}
          />
        ) : null}
        <div className="relative ml-auto w-full @md:w-64">
          <Search
            className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-muted"
            aria-hidden="true"
          />
          <Input
            className="h-9 pl-9 pointer-coarse:h-11"
            type="search"
            placeholder={t.search}
            aria-label={t.search}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
          />
        </div>
      </div>

      <div className="mt-4 overflow-x-auto rounded-lg border border-border bg-surface">
        <table className="w-full border-collapse text-left @xl:min-w-[32rem]">
          <thead>
            <tr className="label-mono text-[0.625rem]">
              {canEdit ? <td className="w-11" /> : null}
              <td className={cn('hidden w-8', !grouped && '@xl:table-cell')} />
              <td className="w-20 py-3" />
              <th className="whitespace-nowrap hidden py-3 pr-4 font-normal @xl:table-cell">
                {t.colCode}
              </th>
              <th className="whitespace-nowrap py-3 pr-4 font-normal">{t.colWhat}</th>
              <th className="whitespace-nowrap hidden py-3 pr-4 font-normal @3xl:table-cell">
                {t.colPlace}
              </th>
              <th className="whitespace-nowrap hidden py-3 pr-4 font-normal @xl:table-cell">
                {t.colTime}
              </th>
              <th className="whitespace-nowrap hidden py-3 pr-4 font-normal @3xl:table-cell">
                {t.colVoice}
              </th>
              <th className="whitespace-nowrap hidden py-3 pr-4 font-normal @3xl:table-cell">
                {t.colPermit}
              </th>
              <th className="whitespace-nowrap hidden py-3 pr-3 font-normal @xl:table-cell">
                {t.colReality}
              </th>
            </tr>
          </thead>
          <tbody>
            {grouped
              ? groups.map((group) => (
                  <Fragment key={group.key}>
                    {groupHeader(group)}
                    {group.shots.map(rowOf)}
                  </Fragment>
                ))
              : shown.map(rowOf)}
          </tbody>
        </table>
        {shown.length === 0 ? (
          <p className="p-6 text-center text-sm text-fg-muted">
            {shots.length === 0 ? t.emptyBody : t.emptyFiltered}
          </p>
        ) : null}
      </div>

      <p className="mt-3 text-xs text-fg-muted" aria-live="polite">
        {status ? (
          <span className={status.tone === 'error' ? 'text-destructive' : undefined}>
            {status.text}
          </span>
        ) : grouped && canEdit ? (
          fmt(copy.bulk.list.footer, { shown: shown.length, total: shots.length })
        ) : filtering ? (
          fmt(t.footerFiltered, { shown: shown.length, total: shots.length })
        ) : canEdit ? (
          fmt(t.footer, { shown: shown.length, total: shots.length })
        ) : (
          `${shown.length} / ${shots.length}`
        )}
      </p>

      {chosen.length === 0 && message ? (
        <p
          role={message.tone === 'error' ? 'alert' : 'status'}
          className={cn('mt-2 text-sm', message.tone === 'error' && 'text-destructive')}
        >
          {message.text}
        </p>
      ) : null}
      {/* Room to scroll the last rows above the bar. */}
      {barHeight > 0 ? <div style={{ height: barHeight + 72 }} aria-hidden="true" /> : null}
      {chosen.length > 0 ? (
        <BulkBar
          slug={slug}
          count={chosen.length}
          permits={permits}
          busy={working}
          notice={message}
          onApply={apply}
          onClear={() => pick([])}
          onHeight={setBarHeight}
          within={list}
          locale={locale}
          copy={copy}
        />
      ) : null}
      {undo ? (
        <UndoToast
          key={undo.message}
          message={undo.message}
          undoLabel={copy.bulk.undo}
          closeLabel={copy.common.close}
          busy={working}
          onUndo={revert}
          onClose={dismiss}
          offset={barHeight}
        />
      ) : null}
    </div>
  );
}
