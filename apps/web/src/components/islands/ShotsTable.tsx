// SPDX-License-Identifier: AGPL-3.0-or-later
// E7 · Shots table: filters, search and reorder by dragging (pragmatic-drag-and-drop) or with the
// keyboard on the handle. Reordering calls POST shots/order; the server renumbers the codes, so the
// project is re-read afterwards.
import {
  draggable,
  dropTargetForElements,
  monitorForElements,
} from '@atlaskit/pragmatic-drag-and-drop/element/adapter';
import { GripVertical, Search, X } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { assetUrl, browserApi } from '../../lib/api.ts';
import { countExamples, showExampleBanner } from '../../lib/examples.ts';
import { formatRange } from '../../lib/format.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { isRealityStatus } from '../../lib/reality.ts';
import type { Part, RealityStatus, Shot } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { AnchorPill } from '../assistant/AnchoredFindings.tsx';
import { type EntityRef, SELECT_EVENT } from '../assistant/assistantModel.ts';
import { assistant } from '../assistant/assistantStore.ts';
import { useLiveRefresher } from '../live/useLive.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Input, Select } from '../ui/input.tsx';
import DeleteRows from './DeleteRows.tsx';
import ExampleBanner from './ExampleBanner.tsx';

export type ShotsTableCopy = Pick<
  Messages,
  'shots' | 'enums' | 'common' | 'assistant' | 'deletes' | 'errors' | 'onboarding'
>;

interface Props {
  slug: string;
  initialShots: Shot[];
  parts: Part[];
  copy: ShotsTableCopy;
  canEdit: boolean;
  initialReality?: string | null;
  initialShoot?: string | null;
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
}: {
  shot: Shot;
  index: number;
  copy: ShotsTableCopy;
  draggableRow: boolean;
  onMove: (from: number, to: number) => void;
  slug: string;
  selected: boolean;
  onToggle: (code: string) => void;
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
        if (!(event.target as HTMLElement).closest('a,button,input,select,textarea')) {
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
      <td className="hidden w-8 pl-2 @xl:table-cell">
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
      <td className="hidden w-14 py-2 pr-3 @xl:table-cell">
        {/* E-shots · the 40×24 thumbnail: the active frame, or the cinematic fallback */}
        <div className="h-6 w-10 overflow-hidden rounded-sm">
          <FrameImage
            src={shot.frame ? assetUrl(shot.frame.asset, 320) : null}
            code={shot.code}
            loading="lazy"
          />
        </div>
      </td>
      <td className="data-mono py-2 pl-3 pr-4 text-sm whitespace-nowrap @xl:pl-0">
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
        {shot.group || copy.common.noValue}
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

export default function ShotsTable({
  slug,
  initialShots,
  parts: initialParts,
  copy,
  canEdit,
  initialReality,
  initialShoot,
}: Props) {
  const t = copy.shots;
  const [shots, setShots] = useState<Shot[]>(initialShots);
  const [parts, setParts] = useState<Part[]>(initialParts);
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
    const doc = await browserApi().project(slug);
    setShots(doc.shots);
    setParts(doc.parts);
  });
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
        `${shot.code} ${shot.what ?? ''} ${shot.group ?? ''} ${shot.text ?? ''}`.toLowerCase();
      if (!haystack.includes(query.toLowerCase())) return false;
    }
    return true;
  });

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
    if (!canEdit || filtering) return;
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
    'inline-flex h-9 items-center gap-2 rounded-md border border-control-border bg-surface-2 px-3 text-sm';

  const exampleCount = countExamples(shots);

  return (
    <div>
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
          className="h-9 w-auto text-[0.8125rem]"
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
          className="h-9 w-auto text-[0.8125rem]"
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
          className="h-9 w-auto text-[0.8125rem]"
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
            className="h-9 pl-9"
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
              <td className="hidden w-8 @xl:table-cell" />
              <td className="hidden w-20 py-3 @xl:table-cell" />
              <th className="whitespace-nowrap py-3 pl-3 pr-4 font-normal @xl:pl-0">{t.colCode}</th>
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
            {shown.map((shot) => (
              <ShotRow
                key={shot.code}
                shot={shot}
                index={shots.indexOf(shot)}
                copy={copy}
                slug={slug}
                draggableRow={canEdit && !filtering}
                onMove={reorder}
                selected={selected.includes(shot.code)}
                onToggle={toggle}
              />
            ))}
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
        ) : filtering ? (
          fmt(t.footerFiltered, { shown: shown.length, total: shots.length })
        ) : (
          fmt(t.footer, { shown: shown.length, total: shots.length })
        )}
      </p>
    </div>
  );
}
