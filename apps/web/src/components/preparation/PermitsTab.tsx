// SPDX-License-Identifier: AGPL-3.0-or-later
// The permits, grouped by what is left to do. The status changes in the row; several at once from
// the bar, with undo. On a phone a long press starts the selection.
import { ChevronDown, ChevronRight, Ellipsis, Plus, Send, Stamp, X } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { fmt, plural } from '../../lib/i18n/index.ts';
import {
  groupPermits,
  PERMIT_STATUSES,
  type PermitItem,
  type PermitRow,
  permitBulk,
  permitDate,
  permitUndo,
  shortDay,
  shotsMissingPermit,
} from '../../lib/preparation.ts';
import type { PermitStatus } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { AnchorPill } from '../assistant/AnchoredFindings.tsx';
import BulkShell from '../bulk/BulkShell.tsx';
import { Button } from '../ui/button.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import { type Ctx, errorText, StatusIcon, StatusSelect, shotsText } from './shared.tsx';

const LONG_PRESS_MS = 500;

const columns =
  'grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 md:grid-cols-[2.25rem_minmax(0,1fr)_auto] @xl:grid-cols-[2.25rem_minmax(0,1fr)_auto_2.25rem] @3xl:grid-cols-[2.25rem_minmax(0,1.7fr)_minmax(0,0.8fr)_minmax(9.5rem,1fr)_11rem_5.5rem_2rem]';

/** A tap that lands on the row itself, not on one of its controls or on a menu drawn elsewhere. */
const onRow = (event: React.MouseEvent) =>
  event.currentTarget.contains(event.target as Node) &&
  !(event.target as Element).closest('button, a, input, label');

export default function PermitsTab({
  ctx,
  rows,
  onOpen,
  onNew,
}: {
  ctx: Ctx;
  rows: PermitRow[];
  onOpen: (id: string, focusContact?: boolean) => void;
  onNew: (preset?: string[]) => void;
}) {
  const t = ctx.copy.preparation;
  const p = t.permits;
  const statuses = ctx.copy.enums.permitStatus;
  const { locale } = ctx;
  const [selected, setSelected] = useState<ReadonlySet<string>>(new Set());
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  const [bulkBusy, setBulkBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [undo, setUndo] = useState<{ message: string; items: PermitItem[] } | null>(null);
  const [barHeight, setBarHeight] = useState(0);
  const list = useRef<HTMLDivElement>(null);
  const press = useRef<{
    timer?: ReturnType<typeof setTimeout>;
    x: number;
    y: number;
    long: boolean;
  }>({ x: 0, y: 0, long: false });
  useEffect(() => () => clearTimeout(press.current.timer), []);

  // A row someone else deleted is no longer selected.
  const chosen = rows.filter((r) => selected.has(r.id));
  const groups = groupPermits(rows);
  const missing = shotsMissingPermit(ctx.doc.shots);

  const toggle = (id: string) =>
    setSelected((now) => {
      const next = new Set(now);
      if (!next.delete(id)) next.add(id);
      return next;
    });

  const change = async (row: PermitRow, status: PermitStatus) => {
    setError(null);
    setUndo(null);
    setBusy((now) => new Set(now).add(row.id));
    try {
      await ctx.write(() =>
        ctx.api.updatePermit(ctx.slug, row.id, { status, expected_updated_at: row.updated_at }),
      );
    } catch (failure) {
      const stale = (failure as { code?: string }).code === 'stale';
      setError(stale ? p.changedElsewhere : errorText(ctx.copy, failure));
    } finally {
      setBusy((now) => {
        const next = new Set(now);
        next.delete(row.id);
        return next;
      });
    }
  };

  const bulk = async (items: PermitItem[]) => {
    await ctx.write(() => ctx.api.updatePermits(ctx.slug, items));
  };

  const apply = async (status: PermitStatus) => {
    const items = permitBulk(chosen, status);
    if (items.length === 0) return setSelected(new Set());
    const back = permitUndo(chosen, items);
    setError(null);
    setUndo(null);
    setBulkBusy(true);
    try {
      await bulk(items);
      setSelected(new Set());
      setUndo({
        message: plural(locale, p.changed, items.length, { status: statuses[status] }),
        items: back,
      });
    } catch (failure) {
      setError(errorText(ctx.copy, failure));
    } finally {
      setBulkBusy(false);
    }
  };

  const undoBulk = async () => {
    if (!undo) return;
    setBulkBusy(true);
    try {
      await bulk(undo.items);
      setUndo(null);
    } catch (failure) {
      setError(errorText(ctx.copy, failure));
    } finally {
      setBulkBusy(false);
    }
  };

  const cancelPress = () => clearTimeout(press.current.timer);

  const row = (permit: PermitRow) => {
    const picked = selected.has(permit.id);
    const date = permitDate(permit);
    const dateText = date ? fmt(p[date.key], { day: shortDay(locale, date.day) }) : null;
    const count = permit.shots.length ? plural(locale, t.shotCount, permit.shots.length) : null;
    return (
      // biome-ignore lint/a11y/useKeyWithClickEvents: the name and the arrow are the controls; the row is a larger target for the pointer
      <li
        key={permit.id}
        data-entity={`permit:${permit.entity}`}
        className={cn(
          columns,
          'border-border min-h-18 cursor-pointer border-t px-3 py-2 max-md:select-none @xl:px-4',
          picked ? 'bg-accent-soft' : 'hover:bg-surface-2',
          permit.status === 'denied' && 'shadow-[inset_3px_0_0_var(--destructive)]',
        )}
        onPointerDown={(event) => {
          press.current.long = false;
          if (event.pointerType !== 'touch' || !ctx.canEdit) return;
          press.current.x = event.clientX;
          press.current.y = event.clientY;
          press.current.timer = setTimeout(() => {
            press.current.long = true;
            toggle(permit.id);
          }, LONG_PRESS_MS);
        }}
        onPointerMove={(event) => {
          const moved = Math.hypot(
            event.clientX - press.current.x,
            event.clientY - press.current.y,
          );
          if (moved > 10) cancelPress();
        }}
        onPointerUp={cancelPress}
        onPointerCancel={cancelPress}
        onPointerLeave={cancelPress}
        onContextMenu={(event) => press.current.long && event.preventDefault()}
        onClickCapture={(event) => {
          if (!press.current.long) return;
          press.current.long = false;
          event.preventDefault();
          event.stopPropagation();
        }}
        onClick={(event) => {
          if (!onRow(event)) return;
          if (selected.size > 0 && window.matchMedia('(max-width: 767.98px)').matches)
            toggle(permit.id);
          else onOpen(permit.id);
        }}
      >
        {ctx.canEdit ? (
          <label className="flex size-11 items-center justify-center max-md:sr-only max-md:focus-within:not-sr-only">
            <input
              type="checkbox"
              className="size-5 accent-[var(--accent)]"
              aria-label={fmt(t.select, { name: permit.entity })}
              checked={picked}
              onChange={() => toggle(permit.id)}
            />
          </label>
        ) : (
          <span className="max-md:hidden" />
        )}
        <div className="min-w-0">
          <div className="flex flex-wrap items-center gap-x-2">
            <button
              type="button"
              className="focus-visible:ring-accent min-h-8 rounded-sm text-left font-semibold break-words outline-none focus-visible:ring-2 @max-xl:basis-full pointer-coarse:min-h-11"
              aria-label={fmt(t.open, { name: permit.entity })}
              onClick={() => onOpen(permit.id)}
            >
              {permit.entity}
            </button>
            <span data-anchor-slot className="@max-xl:order-2">
              <AnchorPill entity={`permit:${permit.entity}`} copy={ctx.copy.assistant} />
            </span>
            {/* On a phone this line sits under the name, with the assistant's mark beside it. */}
            <span className="text-fg-muted text-sm @xl:hidden">
              {dateText ?? count ?? permit.scope}
            </span>
          </div>
          {permit.scope ? (
            <p className="text-fg-muted hidden text-sm @xl:block">{permit.scope}</p>
          ) : null}

          <p className="data-mono text-fg-muted hidden text-xs @xl:block @3xl:hidden">
            {[permit.shots.join(' · '), permit.contact, dateText].filter(Boolean).join('  —  ')}
          </p>
        </div>
        <p className="data-mono text-fg-muted hidden text-xs @3xl:block">
          {shotsText(ctx, permit.shots, 0)}
        </p>
        <div className="hidden min-w-0 text-sm @3xl:block">
          {permit.contact ? (
            <p className="truncate" title={permit.contact}>
              {permit.contact}
            </p>
          ) : ctx.canEdit ? (
            <Button
              type="button"
              variant="ghost"
              className="text-fg-muted -ml-2 h-auto min-h-9 px-2 whitespace-normal"
              onClick={() => onOpen(permit.id, true)}
            >
              <Plus aria-hidden="true" />
              {t.addContact}
            </Button>
          ) : (
            <span className="text-fg-muted">—</span>
          )}
        </div>
        <StatusSelect
          value={permit.status}
          labels={statuses}
          label={fmt(p.statusOf, { name: permit.entity })}
          disabled={busy.has(permit.id) || bulkBusy}
          onChange={ctx.canEdit ? (status) => void change(permit, status) : undefined}
          className="h-11 justify-self-end @3xl:w-full"
        />
        <p className="text-fg-muted hidden text-xs @3xl:block">{dateText}</p>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="hidden size-9 @xl:inline-flex"
          aria-label={fmt(t.open, { name: permit.entity })}
          onClick={() => onOpen(permit.id)}
        >
          <ChevronRight aria-hidden="true" />
        </Button>
      </li>
    );
  };

  const others = (
    <>
      {PERMIT_STATUSES.map((status) => (
        <DropdownMenuItem
          key={status}
          className="pointer-coarse:h-11"
          onSelect={() => void apply(status)}
        >
          <StatusIcon status={status} />
          {statuses[status]}
        </DropdownMenuItem>
      ))}
    </>
  );

  const missingRow =
    missing.length > 0 ? (
      <div className="flex flex-wrap items-center gap-3 p-4">
        <Stamp className="size-5 shrink-0" aria-hidden="true" />
        <div className="min-w-0 flex-1 basis-48">
          <p className="font-semibold">{plural(locale, p.missing, missing.length)}</p>
          <p className="text-fg-muted text-sm">
            {new Intl.ListFormat(locale, { type: 'conjunction' }).format(missing)}
          </p>
        </div>
        {ctx.canEdit ? (
          <Button type="button" variant="secondary" onClick={() => onNew(missing)}>
            {p.missingAdd}
          </Button>
        ) : null}
      </div>
    ) : null;

  return (
    <div ref={list} style={{ paddingBottom: barHeight ? barHeight + 16 : undefined }}>
      {error ? (
        <p role="alert" className="text-destructive mb-3 text-sm">
          {error}
        </p>
      ) : null}
      {rows.length === 0 ? (
        <div className="border-border bg-surface rounded-lg border">
          <div className="p-6">
            <h2 className="font-display text-lg">{p.emptyTitle}</h2>
            <p className="text-fg-muted mt-1 text-sm">{p.emptyBody}</p>
          </div>
          {missingRow ? <div className="border-border border-t">{missingRow}</div> : null}
        </div>
      ) : (
        <div className="flex flex-col gap-4 md:gap-0">
          {missingRow ? (
            <div className="border-border bg-surface rounded-lg border md:mb-4">{missingRow}</div>
          ) : null}
          <div className="md:border-border md:bg-surface flex flex-col gap-4 md:gap-0 md:overflow-hidden md:rounded-lg md:border">
            {groups.map((group) => (
              <section key={group.key} aria-label={p.groups[group.key]}>
                <h2 className="md:bg-surface-2 flex flex-wrap items-baseline gap-x-3 pb-2 text-sm md:px-4 md:py-3">
                  <span className="max-md:text-fg-muted font-semibold">{p.groups[group.key]}</span>
                  <span className="text-fg-muted max-md:sr-only">
                    {plural(locale, p.count, group.rows.length)}
                    {group.key === 'unrequested' && group.shots > 0
                      ? ` · ${plural(locale, p.affects, group.shots)}`
                      : ''}
                  </span>
                </h2>
                <ul className="max-md:border-border max-md:bg-surface max-md:overflow-hidden max-md:rounded-lg max-md:border max-md:[&>li:first-child]:border-t-0">
                  {group.rows.map(row)}
                </ul>
              </section>
            ))}
          </div>
        </div>
      )}
      {chosen.length > 0 ? (
        <Bar
          ctx={ctx}
          count={chosen.length}
          busy={bulkBusy}
          within={list}
          onHeight={setBarHeight}
          onClear={() => setSelected(new Set())}
          onRequested={() => void apply('requested')}
          others={others}
        />
      ) : null}
      {undo ? (
        <UndoToast
          message={undo.message}
          undoLabel={ctx.copy.common.undo}
          closeLabel={t.close}
          busy={bulkBusy}
          onUndo={() => void undoBulk()}
          onClose={() => setUndo(null)}
          offset={barHeight}
        />
      ) : null}
    </div>
  );
}

function Bar({
  ctx,
  count,
  busy,
  within,
  onHeight,
  onClear,
  onRequested,
  others,
}: {
  ctx: Ctx;
  count: number;
  busy: boolean;
  within: React.RefObject<HTMLElement | null>;
  onHeight: (height: number) => void;
  onClear: () => void;
  onRequested: () => void;
  others: React.ReactNode;
}) {
  const p = ctx.copy.preparation.permits;
  const root = useRef<HTMLElement>(null);
  return (
    <BulkShell
      ref={root}
      label={p.barLabel}
      busy={busy}
      within={within}
      onHeight={onHeight}
      onEscape={onClear}
    >
      <div className="flex items-center gap-2 p-3">
        <p role="status" className="mr-auto pl-1 text-sm font-semibold">
          <span className="hidden @xl:inline">{plural(ctx.locale, p.selected, count)}</span>
          <span className="@xl:hidden">{plural(ctx.locale, p.selectedShort, count)}</span>
        </p>
        <Button type="button" className="min-h-11" disabled={busy} onClick={onRequested}>
          <Send className="hidden @xl:block" aria-hidden="true" />
          <span className="hidden @xl:inline">{p.markRequested}</span>
          <span className="@xl:hidden">{p.markRequestedShort}</span>
        </Button>
        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              variant="outline"
              className="min-h-11 max-md:min-w-11 max-md:border-0 max-md:px-0"
              disabled={busy}
              aria-label={p.otherStatus}
            >
              <ChevronDown className="hidden @xl:block" aria-hidden="true" />
              <span className="hidden @xl:inline">{p.otherStatus}</span>
              <Ellipsis className="@xl:hidden" aria-hidden="true" />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="end" side="top">
            {others}
            <DropdownMenuItem className="@xl:hidden pointer-coarse:h-11" onSelect={onClear}>
              <X aria-hidden="true" />
              {p.clearSelection}
            </DropdownMenuItem>
          </DropdownMenuContent>
        </DropdownMenu>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="hidden size-11 @xl:inline-flex"
          aria-label={p.clearSelection}
          onClick={onClear}
        >
          <X aria-hidden="true" />
        </Button>
      </div>
    </BulkShell>
  );
}
