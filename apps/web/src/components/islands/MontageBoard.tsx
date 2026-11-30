// SPDX-License-Identifier: AGPL-3.0-or-later
// Fase 6 · Montaje (Pen E30/E30b): the best takes grouped by part of the short, reordered inside
// their part by dragging (pragmatic-drag-and-drop) or with the arrow buttons; five-star rating, a
// visual-metaphor line per take, the total against the script target and «Preparar conformado»,
// which snapshots the order and shows the runner command. The order lives in `shot_takes.montage_pos`.
import {
  draggable,
  dropTargetForElements,
  monitorForElements,
} from '@atlaskit/pragmatic-drag-and-drop/element/adapter';
import {
  ArrowLeftRight,
  Check,
  ChevronLeft,
  ChevronRight,
  CircleDashed,
  Clapperboard,
  Copy as CopyIcon,
  GripVertical,
  Info,
  Loader,
  Plus,
  Star,
  TerminalSquare,
  TriangleAlert,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { fmt, plural } from '../../lib/i18n/index.ts';
import {
  type ConformPackage,
  createConform,
  dropIndex,
  durationGap,
  formatClock,
  groupMontage,
  listTakes,
  type MontageCopy,
  type MontageGroup,
  missingShots,
  montageSeconds,
  moveInGroup,
  nextRating,
  orderFillingGap,
  orderReplacing,
  type PartPlan,
  type PlannedShot,
  type PoolAction,
  patchTake,
  poolAction,
  putMontage,
  repeatedShots,
  sortPool,
  splitTakes,
  type Take,
  type TakePatch,
} from '../../lib/montage.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Input } from '../ui/input.tsx';
import RunnerConnect from './RunnerConnect.tsx';

/** `A001_C004.MOV` → `C004`: the take part of a camera clip name, as editors say it. */
const shortClip = (name: string) =>
  name
    .replace(/\.[^.]+$/, '')
    .split('_')
    .pop() ?? name;

type Status =
  | { kind: 'saving' }
  | { kind: 'saved' }
  | { kind: 'error'; text: string; retry: (() => void) | null }
  | null;

function Stars({
  take,
  copy,
  disabled,
  onRate,
}: {
  take: Take;
  copy: MontageCopy;
  disabled: boolean;
  onRate: (rating: number) => void;
}) {
  return (
    <fieldset className="flex items-center gap-0.5" aria-label={copy.rating}>
      {[1, 2, 3, 4, 5].map((n) => (
        <button
          key={n}
          type="button"
          disabled={disabled}
          aria-label={n === take.rating ? copy.clearRating : fmt(copy.star, { n })}
          aria-pressed={n <= take.rating}
          onClick={() => onRate(nextRating(take.rating, n))}
          className="focus-visible:ring-accent rounded-sm p-0.5 outline-none focus-visible:ring-2 disabled:opacity-50"
        >
          <Star
            className={cn(
              'size-3.5',
              n <= take.rating ? 'fill-accent text-accent' : 'text-control-border',
            )}
            aria-hidden="true"
          />
        </button>
      ))}
      {/* The value in words too: a state is never told by colour alone (DESIGN.md §6). */}
      <span
        className="data-mono text-fg-muted pl-1 text-[0.625rem] whitespace-nowrap"
        aria-hidden="true"
      >
        {take.rating > 0 ? fmt(copy.ratingValue, { n: take.rating }) : copy.unrated}
      </span>
    </fieldset>
  );
}

function Still({ take, copy }: { take: Take; copy: MontageCopy }) {
  return (
    <div className="aspect-video w-full overflow-hidden">
      <FrameImage
        src={take.thumbnail_asset_id ? assetUrl(take.thumbnail_asset_id, 640) : null}
        label={copy.noStill}
        code={take.shot}
        loading="lazy"
      />
    </div>
  );
}

function MontageCard({
  take,
  group,
  index,
  position,
  total,
  copy,
  canEdit,
  hint,
  repeats,
  onMove,
  onRate,
  onBest,
  onMetaphor,
}: {
  take: Take;
  group: MontageGroup;
  index: number;
  position: number;
  total: number;
  copy: MontageCopy;
  canEdit: boolean;
  hint: 'before' | 'after' | null;
  repeats: number;
  onMove: (key: string, from: number, to: number) => void;
  onRate: (id: string, rating: number) => void;
  onBest: (id: string, best: boolean) => void;
  onMetaphor: (id: string, value: string) => void;
}) {
  const cardRef = useRef<HTMLLIElement>(null);
  const handleRef = useRef<HTMLButtonElement>(null);
  const [dragging, setDragging] = useState(false);
  const last = group.takes.length - 1;

  useEffect(() => {
    const card = cardRef.current;
    const handle = handleRef.current;
    if (!card || !handle || !canEdit) return;
    const data = { id: take.id, index, group: group.key };
    const cleanups = [
      draggable({
        element: handle,
        getInitialData: () => data,
        onDragStart: () => setDragging(true),
        onDrop: () => setDragging(false),
      }),
      // Only takes of the same part accept the drop: the montage never mixes parts.
      dropTargetForElements({
        element: card,
        getData: () => data,
        canDrop: ({ source }) => source.data.group === group.key,
      }),
    ];
    return () => {
      for (const cleanup of cleanups) cleanup();
    };
  }, [take.id, index, group.key, canEdit]);

  return (
    <li
      ref={cardRef}
      data-take={take.id}
      className={cn(
        'border-border bg-surface relative flex w-[12.5rem] flex-col overflow-hidden rounded-sm border',
        'focus-within:border-fg-muted',
        dragging && 'opacity-50',
        hint === 'before' && 'shadow-[-3px_0_0_0_var(--fg-muted)]',
        hint === 'after' && 'shadow-[3px_0_0_0_var(--fg-muted)]',
      )}
    >
      <Still take={take} copy={copy} />
      <div className="flex flex-col gap-2 p-2.5">
        <div className="flex items-center justify-between gap-2">
          <span className="flex min-w-0 items-center gap-1.5">
            {canEdit ? (
              <button
                ref={handleRef}
                type="button"
                aria-label={`${copy.dragHandle}. ${fmt(copy.position, { n: position, total })}`}
                className="text-fg-muted hover:text-fg focus-visible:ring-accent hidden cursor-grab rounded-sm outline-none focus-visible:ring-2 md:inline-flex"
                onKeyDown={(event) => {
                  if (event.key === 'ArrowLeft') {
                    event.preventDefault();
                    onMove(group.key, index, index - 1);
                  } else if (event.key === 'ArrowRight') {
                    event.preventDefault();
                    onMove(group.key, index, index + 1);
                  }
                }}
              >
                <GripVertical className="size-3.5" aria-hidden="true" />
              </button>
            ) : null}
            <span className="data-mono text-fg-muted text-[0.625rem]">
              {String(position).padStart(2, '0')}
            </span>
            <span className="data-mono text-[0.8125rem] font-medium">
              {take.shot ?? copy.unassigned}
            </span>
          </span>
          <span className="data-mono text-fg-muted text-[0.6875rem]">
            {formatClock(take.duration_s, true)}
          </span>
        </div>
        <p className="data-mono text-fg-muted truncate text-[0.625rem]" title={take.clip_name}>
          {take.clip_name}
        </p>
        {repeats > 1 ? (
          <p className="text-warn flex items-center gap-1.5 text-[0.6875rem]">
            <CopyIcon className="size-3 shrink-0" aria-hidden="true" />
            {fmt(copy.repeatedCard, { n: repeats })}
          </p>
        ) : null}
        <div className="flex items-center justify-between gap-1">
          <Stars take={take} copy={copy} disabled={!canEdit} onRate={(r) => onRate(take.id, r)} />
          {canEdit ? (
            <div className="hidden items-center gap-0.5 md:flex">
              <Button
                variant="outline"
                size="icon"
                className="size-6"
                aria-label={copy.moveEarlier}
                disabled={index === 0}
                onClick={() => onMove(group.key, index, index - 1)}
              >
                <ChevronLeft className="size-3" aria-hidden="true" />
              </Button>
              <Button
                variant="outline"
                size="icon"
                className="size-6"
                aria-label={copy.moveLater}
                disabled={index === last}
                onClick={() => onMove(group.key, index, index + 1)}
              >
                <ChevronRight className="size-3" aria-hidden="true" />
              </Button>
            </div>
          ) : null}
        </div>
        <Input
          key={`${take.id}:${take.metaphor ?? ''}`}
          defaultValue={take.metaphor ?? ''}
          maxLength={500}
          disabled={!canEdit}
          aria-label={copy.metaphor}
          placeholder={copy.notePlaceholder}
          className="placeholder:text-fg-muted/70 h-7 px-2 text-xs placeholder:italic"
          onBlur={(event) => onMetaphor(take.id, event.target.value)}
        />
        {canEdit ? (
          <button
            type="button"
            className="text-fg-muted hover:text-fg self-end text-xs underline-offset-2 hover:underline"
            aria-label={`${copy.unmarkBest}: ${take.shot ?? copy.unassigned} · ${take.clip_name}`}
            onClick={() => onBest(take.id, false)}
          >
            {copy.removeBest}
          </button>
        ) : null}
      </div>
    </li>
  );
}

function GapCard({ shot, copy }: { shot: PlannedShot; copy: MontageCopy }) {
  return (
    <li
      aria-label={fmt(copy.gapLabel, { code: shot.code })}
      className="border-control-border flex min-h-[16.25rem] w-[12.5rem] flex-col items-center justify-center gap-2 rounded-sm border border-dashed p-3 text-center"
    >
      <CircleDashed className="text-fg-muted size-5" aria-hidden="true" />
      <span className="data-mono text-[0.8125rem] font-medium">{shot.code}</span>
      <span className="label-mono text-fg text-[0.625rem]">{copy.gapTitle}</span>
      <span className="label-mono text-[0.625rem]">
        {shot.target_s !== null
          ? fmt(copy.gapPlanned, { seconds: formatClock(shot.target_s) })
          : copy.gapUntimed}
      </span>
      <span className="text-fg-muted text-xs">{copy.gapHelp}</span>
    </li>
  );
}

function PoolCard({
  take,
  copy,
  canEdit,
  action,
  onRate,
  onChoose,
}: {
  take: Take;
  copy: MontageCopy;
  canEdit: boolean;
  action: PoolAction;
  onRate: (id: string, rating: number) => void;
  onChoose: (take: Take, action: PoolAction) => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const label =
    action.kind === 'use'
      ? copy.useInMontage
      : action.kind === 'replace'
        ? copy.replaceCurrent
        : copy.addToMontage;
  const Icon = action.kind === 'replace' ? ArrowLeftRight : Plus;
  return (
    <li className="border-border bg-surface flex flex-col overflow-hidden rounded-sm border">
      <Still take={take} copy={copy} />
      <div className="flex flex-col gap-1.5 p-2">
        <div className="flex items-baseline justify-between gap-2">
          <span className="data-mono text-xs font-medium">{take.shot ?? copy.unassigned}</span>
          <span className="data-mono text-fg-muted truncate text-[0.625rem]" title={take.clip_name}>
            {take.clip_name}
          </span>
        </div>
        <Stars take={take} copy={copy} disabled={!canEdit} onRate={(r) => onRate(take.id, r)} />
        {action.kind === 'replace' ? (
          <span className="label-mono text-[0.625rem] tracking-[0.5px]">
            {fmt(copy.replaces, { clip: shortClip(action.current.clip_name) })}
          </span>
        ) : null}
        {action.kind === 'use' && take.shot ? (
          <span className="label-mono text-fg text-[0.625rem] tracking-[0.5px]">
            {fmt(copy.fillsGap, { code: take.shot })}
          </span>
        ) : null}
        {canEdit && confirming && action.kind === 'replace' ? (
          <fieldset aria-label={label} className="flex flex-col gap-1.5">
            <p className="text-xs">
              {fmt(copy.replaceConfirm, {
                current: shortClip(action.current.clip_name),
                next: shortClip(take.clip_name),
                code: take.shot ?? copy.unassigned,
              })}
            </p>
            <div className="flex gap-1.5">
              <Button
                size="sm"
                className="h-7 flex-1 text-xs"
                onClick={() => {
                  setConfirming(false);
                  onChoose(take, action);
                }}
              >
                <Icon className="size-3" aria-hidden="true" />
                {label}
              </Button>
              <Button
                variant="ghost"
                size="sm"
                className="h-7 text-xs"
                onClick={() => setConfirming(false)}
              >
                {copy.cancel}
              </Button>
            </div>
          </fieldset>
        ) : canEdit ? (
          <Button
            variant="outline"
            size="sm"
            className={cn('h-7 text-xs', action.kind === 'use' && 'border-fg')}
            onClick={() =>
              action.kind === 'replace' ? setConfirming(true) : onChoose(take, action)
            }
          >
            <Icon className="size-3" aria-hidden="true" />
            {label}
          </Button>
        ) : null}
      </div>
    </li>
  );
}

function StatusLine({ status, copy }: { status: Status; copy: MontageCopy }) {
  return (
    <div role="status" aria-live="polite" className="min-h-5 text-[0.8125rem]">
      {status?.kind === 'saving' ? (
        <span className="text-fg-muted inline-flex items-center gap-1.5">
          <Loader className="size-3.5 animate-spin" aria-hidden="true" />
          {copy.saving}
        </span>
      ) : null}
      {status?.kind === 'saved' ? (
        <span className="text-fg-muted inline-flex items-center gap-1.5">
          <Check className="size-3.5" aria-hidden="true" />
          {copy.saved}
        </span>
      ) : null}
      {status?.kind === 'error' ? (
        <span className="border-warn inline-flex items-center gap-2 rounded-sm border px-2 py-1">
          <TriangleAlert className="text-warn size-3.5" aria-hidden="true" />
          {status.text}
          {status.retry ? (
            <button
              type="button"
              className="text-fg-muted hover:text-fg ml-1 underline"
              onClick={status.retry}
            >
              {copy.retry}
            </button>
          ) : null}
        </span>
      ) : null}
    </div>
  );
}

function ConformPanel({
  pkg,
  copy,
  locale,
  missing,
  repeated,
  onClose,
}: {
  pkg: ConformPackage;
  copy: MontageCopy;
  locale: 'es' | 'en';
  missing: string[];
  repeated: string[];
  onClose: () => void;
}) {
  return (
    <section
      aria-labelledby="conform-h"
      className="border-border bg-surface flex flex-col gap-3.5 rounded-lg border p-6"
    >
      <div className="flex items-center justify-between">
        <h2 id="conform-h" className="font-display text-xl">
          {copy.prepare}
        </h2>
        <Button
          variant="ghost"
          size="icon"
          className="size-8"
          aria-label={copy.close}
          onClick={onClose}
        >
          <X aria-hidden="true" />
        </Button>
      </div>
      <p className="text-fg-muted text-[0.8125rem]">{copy.commandWhere}</p>
      <RunnerConnect action={{ kind: 'conform', packageId: pkg.package_id }} locale={locale} />
      <ul className="text-fg-muted flex flex-col gap-1.5 text-xs">
        <li className="flex items-center gap-2">
          <Check className="size-3.5" aria-hidden="true" />
          {fmt(copy.commandItems, { n: pkg.items })}
        </li>
        {missing.length > 0 ? (
          <li className="text-fg flex items-center gap-2">
            <CircleDashed className="text-warn size-3.5" aria-hidden="true" />
            {plural(locale, copy.conformMissing, missing.length, { codes: missing.join(', ') })}
          </li>
        ) : null}
        {repeated.length > 0 ? (
          <li className="text-fg flex items-center gap-2">
            <CopyIcon className="text-warn size-3.5" aria-hidden="true" />
            {plural(locale, copy.conformRepeated, repeated.length, { codes: repeated.join(', ') })}
          </li>
        ) : null}
        <li className="flex items-center gap-2">
          <Info className="size-3.5" aria-hidden="true" />
          {copy.commandResolve}
        </li>
      </ul>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onClose}>
          {copy.close}
        </Button>
      </div>
    </section>
  );
}

export default function MontageBoard({
  slug,
  initialTakes,
  parts,
  target,
  canEdit,
  locale,
  copy,
}: {
  slug: string;
  initialTakes: Take[];
  parts: PartPlan[];
  target: number | null;
  canEdit: boolean;
  locale: 'es' | 'en';
  copy: MontageCopy;
}) {
  const [takes, setTakes] = useState(initialTakes);
  const [status, setStatus] = useState<Status>(null);
  const [hint, setHint] = useState<{ id: string; side: 'before' | 'after' } | null>(null);
  const [conform, setConform] = useState<ConformPackage | null>(null);
  const [preparing, setPreparing] = useState(false);
  const { montage, pool: unsorted } = splitTakes(takes);
  const pool = sortPool(unsorted);
  const groups = groupMontage(montage, parts);
  const groupsRef = useRef(groups);
  groupsRef.current = groups;

  const reload = useCallback(async () => {
    try {
      setTakes(await listTakes(browserApi(), slug));
      return true;
    } catch {
      setStatus({ kind: 'error', text: copy.loadFailed, retry: () => void reload() });
      return false;
    }
  }, [slug, copy.loadFailed]);

  const patch = useCallback(
    async (id: string, change: TakePatch, refetch = false) => {
      setTakes((rows) => rows.map((t) => (t.id === id ? { ...t, ...change } : t)));
      setStatus({ kind: 'saving' });
      try {
        const saved = await patchTake(browserApi(), slug, id, change);
        setTakes((rows) => rows.map((t) => (t.id === id ? saved : t)));
        if (refetch) await reload();
        setStatus({ kind: 'saved' });
      } catch {
        if (await reload())
          setStatus({
            kind: 'error',
            text: copy.saveFailed,
            retry: () => void patch(id, change, refetch),
          });
      }
    },
    [slug, reload, copy.saveFailed],
  );

  const reorder = useCallback(
    async (ids: string[]) => {
      setTakes((rows) =>
        rows.map((t) => {
          const pos = ids.indexOf(t.id);
          return pos >= 0 ? { ...t, montage_pos: pos } : t;
        }),
      );
      setStatus({ kind: 'saving' });
      try {
        const saved = await putMontage(browserApi(), slug, ids);
        setTakes((rows) => rows.map((t) => saved.find((s) => s.id === t.id) ?? t));
        setStatus({ kind: 'saved' });
      } catch {
        if (await reload())
          setStatus({ kind: 'error', text: copy.saveFailed, retry: () => void reorder(ids) });
      }
    },
    [slug, reload, copy.saveFailed],
  );

  const choose = useCallback(
    (id: string, best: boolean) => {
      const row = takes.find((t) => t.id === id);
      const order = groupsRef.current.flatMap((g) => g.takes.map((t) => t.id));
      if (best && row?.best) void reorder([...order, id]);
      else void patch(id, { best }, true);
    },
    [takes, reorder, patch],
  );

  // «Tomas sin elegir»: fill the gap of the take's shot, swap it for the chosen one, or add it.
  // The order is saved whole afterwards, so the take lands where the gap (or the old take) was.
  const pick = useCallback(
    async (take: Take, action: PoolAction) => {
      // On a retry after a half-done swap the old take may already be out: then fill its gap.
      const stillThere = groupsRef.current.some((g) =>
        g.takes.some((t) => action.kind === 'replace' && t.id === action.current.id),
      );
      const order =
        action.kind === 'replace' && stillThere
          ? orderReplacing(groupsRef.current, action.current.id, take.id)
          : orderFillingGap(groupsRef.current, take.id, action.kind === 'add' ? null : take.shot);
      setStatus({ kind: 'saving' });
      try {
        const api = browserApi();
        if (action.kind === 'replace')
          await patchTake(api, slug, action.current.id, { best: false });
        await patchTake(api, slug, take.id, { best: true });
        await putMontage(api, slug, order);
        await reload();
        setStatus({ kind: 'saved' });
      } catch {
        if (await reload())
          setStatus({ kind: 'error', text: copy.saveFailed, retry: () => void pick(take, action) });
      }
    },
    [slug, reload, copy.saveFailed],
  );

  const move = useCallback(
    (key: string, from: number, to: number) => {
      const before = groupsRef.current.flatMap((g) => g.takes.map((t) => t.id));
      const next = moveInGroup(groupsRef.current, key, from, to);
      if (next.some((id, i) => id !== before[i])) void reorder(next);
    },
    [reorder],
  );

  // One monitor for the whole board: it knows where the pointer fell on the target card.
  useEffect(() => {
    if (!canEdit) return;
    const sideOf = (element: Element, x: number): 'before' | 'after' => {
      const box = element.getBoundingClientRect();
      return x < box.left + box.width / 2 ? 'before' : 'after';
    };
    return monitorForElements({
      onDrag: ({ location }) => {
        const target = location.current.dropTargets[0];
        if (!target) return setHint(null);
        setHint({
          id: String(target.data.id),
          side: sideOf(target.element, location.current.input.clientX),
        });
      },
      onDrop: ({ source, location }) => {
        setHint(null);
        const target = location.current.dropTargets[0];
        if (!target || target.data.group !== source.data.group) return;
        const from = Number(source.data.index);
        const over = Number(target.data.index);
        const side = sideOf(target.element, location.current.input.clientX);
        move(String(source.data.group), from, dropIndex(from, over, side));
      },
    });
  }, [canEdit, move]);

  async function prepare() {
    setPreparing(true);
    try {
      setConform(await createConform(browserApi(), slug));
    } catch (error) {
      const empty = error instanceof ApiError && error.status === 422;
      setStatus({
        kind: 'error',
        text: empty ? copy.prepareEmpty : copy.prepareFailed,
        retry: null,
      });
    } finally {
      setPreparing(false);
    }
  }

  if (takes.length === 0) {
    return (
      <div className="border-control-border bg-surface grid w-full gap-6 rounded-lg border p-6 @3xl:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
        <div className="flex flex-col items-center gap-3.5 text-center @3xl:items-start @3xl:text-left">
          <Clapperboard className="text-fg-muted size-7" aria-hidden="true" />
          <h2 className="font-display text-xl">{copy.emptyTitle}</h2>
          <p className="text-fg-muted text-[0.8125rem]">{copy.emptyBody}</p>
        </div>
        <RunnerConnect action={{ kind: 'rushes', slug }} locale={locale} defaultOpen />
      </div>
    );
  }

  const seconds = montageSeconds(montage);
  const gap = durationGap(seconds, target);
  const missing = missingShots(groups);
  const repeats = repeatedShots(montage);
  const repeated = [...repeats.keys()];
  const positions = new Map(groups.flatMap((g) => g.takes).map((t, i) => [t.id, i + 1]));
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="flex flex-col gap-2">
          <p className="text-fg-muted text-sm">
            {fmt(copy.counter, { best: montage.length, total: takes.length })}
            {missing.length > 0 ? ` · ${plural(locale, copy.missingShots, missing.length)}` : ''}
            {repeated.length > 0
              ? ` · ${plural(locale, copy.repeatedShots, repeated.length, { codes: repeated.join(', ') })}`
              : ''}
          </p>
          <StatusLine status={status} copy={copy} />
        </div>
        <div className="flex flex-wrap items-end gap-6">
          {montage.length > 0 ? (
            <div className="flex w-full flex-col gap-1.5 sm:w-[21.25rem]">
              <div className="flex items-baseline justify-between">
                <span className="data-mono text-[0.8125rem]">
                  {gap
                    ? fmt(copy.total, {
                        total: formatClock(seconds),
                        target: formatClock(gap.target),
                      })
                    : fmt(copy.totalAlone, { total: formatClock(seconds) })}
                </span>
                {gap && (gap.missing > 0 || gap.over > 0) ? (
                  <span className={cn('label-mono text-[0.625rem]', gap.over > 0 && 'text-warn')}>
                    {gap.over > 0
                      ? fmt(copy.over, { gap: formatClock(gap.over) })
                      : fmt(copy.missing, { gap: formatClock(gap.missing) })}
                  </span>
                ) : null}
              </div>
              {gap ? (
                <>
                  <div className="bg-surface-2 h-1.5 w-full overflow-hidden rounded-full">
                    <div
                      className={cn(
                        'h-full rounded-full',
                        gap.over > 0 ? 'bg-warn' : 'bg-fg-muted',
                      )}
                      style={{ width: `${Math.round(gap.ratio * 100)}%` }}
                    />
                  </div>
                  <span className="label-mono text-[0.625rem]">
                    {fmt(copy.targetLegend, { target: formatClock(gap.target) })}
                  </span>
                </>
              ) : null}
            </div>
          ) : null}
          <Button onClick={prepare} disabled={!canEdit || preparing || montage.length === 0}>
            {preparing ? (
              <Loader className="animate-spin" aria-hidden="true" />
            ) : (
              <TerminalSquare aria-hidden="true" />
            )}
            {preparing ? copy.preparing : copy.prepare}
          </Button>
        </div>
      </div>
      {!canEdit ? <p className="text-warn text-sm">{copy.noPermission}</p> : null}
      {canEdit ? <p className="text-fg-muted text-xs md:hidden">{copy.mobileNote}</p> : null}

      {conform ? (
        <ConformPanel
          pkg={conform}
          copy={copy}
          locale={locale}
          missing={missing}
          repeated={repeated}
          onClose={() => setConform(null)}
        />
      ) : null}

      <section aria-labelledby="montage-h" className="flex flex-col gap-3.5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 id="montage-h" className="label-mono text-[0.6875rem]">
            {copy.montageTitle} · {copy.dragHint}
          </h2>
          <p className="label-mono hidden text-[0.625rem] md:block">{copy.keyboardHint}</p>
        </div>
        {groups.length === 0 ? (
          <p className="text-fg-muted text-sm">{copy.montageEmpty}</p>
        ) : (
          groups.map((group) => (
            <section
              key={group.key}
              aria-label={group.part?.name ?? copy.unassigned}
              className="border-border flex flex-col gap-2.5 rounded-lg border p-3.5"
            >
              <div className="flex items-center justify-between gap-2">
                <h3 className="label-mono text-fg text-[0.6875rem]">
                  {group.part ? `${group.part.order} · ${group.part.name}` : copy.unassigned}
                </h3>
                <span className="label-mono text-[0.625rem]">
                  {group.part?.target_s
                    ? fmt(copy.partDuration, {
                        total: formatClock(group.seconds),
                        target: formatClock(group.part.target_s),
                      })
                    : fmt(copy.partDurationAlone, { total: formatClock(group.seconds) })}
                  {group.gaps.length > 0
                    ? ` · ${plural(locale, copy.partGaps, group.gaps.length, { seconds: formatClock(group.gapSeconds) })}`
                    : ''}
                </span>
              </div>
              <ol className="flex flex-wrap gap-3">
                {group.slots.map((slot) =>
                  slot.kind === 'gap' ? (
                    <GapCard key={`gap-${slot.shot.code}`} shot={slot.shot} copy={copy} />
                  ) : (
                    <MontageCard
                      key={slot.take.id}
                      take={slot.take}
                      group={group}
                      index={slot.index}
                      position={positions.get(slot.take.id) ?? slot.index + 1}
                      total={montage.length}
                      copy={copy}
                      canEdit={canEdit}
                      hint={hint?.id === slot.take.id ? hint.side : null}
                      repeats={slot.take.shot ? (repeats.get(slot.take.shot) ?? 1) : 1}
                      onMove={move}
                      onRate={(id, rating) => void patch(id, { rating })}
                      onBest={choose}
                      onMetaphor={(id, value) => {
                        const current = takes.find((t) => t.id === id)?.metaphor ?? '';
                        if (value.trim() !== current)
                          void patch(id, { metaphor: value.trim() || null });
                      }}
                    />
                  ),
                )}
              </ol>
            </section>
          ))
        )}
      </section>

      <section aria-labelledby="pool-h" className="flex flex-col gap-3">
        <div className="flex items-center justify-between gap-2">
          <h2 id="pool-h" className="label-mono text-[0.6875rem]">
            {copy.poolTitle} · {pool.length}
          </h2>
          <p className="label-mono text-[0.625rem]">{copy.poolOrder}</p>
        </div>
        {pool.length === 0 ? (
          <p className="text-fg-muted text-sm">{copy.poolEmpty}</p>
        ) : (
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(11.25rem,1fr))] gap-3">
            {pool.map((take) => (
              <PoolCard
                key={take.id}
                take={take}
                copy={copy}
                canEdit={canEdit}
                action={poolAction(take, montage)}
                onRate={(id, rating) => void patch(id, { rating })}
                onChoose={(t, action) => void pick(t, action)}
              />
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
