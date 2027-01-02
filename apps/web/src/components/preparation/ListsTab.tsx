// SPDX-License-Identifier: AGPL-3.0-or-later
// «Before leaving» and the sounds to record: tick, add on Enter, edit in place, reorder by dragging
// or with the arrows, delete with undo. A line that fails to save keeps what was typed.
import {
  draggable,
  dropTargetForElements,
} from '@atlaskit/pragmatic-drag-and-drop/element/adapter';
import { ArrowDown, ArrowUp, GripVertical, Package, Plus, Trash2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { GearItem } from '../../lib/gear.ts';
import { fmt, plural } from '../../lib/i18n/index.ts';
import {
  isOnList,
  listRows,
  moved,
  restoredOrder,
  type ShownList,
  shownLists,
  withLines,
} from '../../lib/preparation.ts';
import type { ChecklistRow } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Input } from '../ui/input.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import { type Ctx, errorText } from './shared.tsx';

type SetRows = (change: (rows: ChecklistRow[]) => ChecklistRow[]) => void;

interface Removed {
  row: ChecklistRow;
  order: string[];
}

/** What became of a new line: on the list, there from before, or not saved. */
type Added = 'added' | 'already' | 'failed';

const iconButton = 'size-11 shrink-0';

export default function ListsTab({
  ctx,
  rows,
  setRows,
  gear,
}: {
  ctx: Ctx;
  rows: ChecklistRow[];
  setRows: SetRows;
  /** The pieces the shots use. */
  gear: GearItem[];
}) {
  const t = ctx.copy.preparation;
  const l = t.lists;
  const [error, setError] = useState<string | null>(null);
  const [removed, setRemoved] = useState<Removed | null>(null);
  const [undoing, setUndoing] = useState(false);
  const [announce, setAnnounce] = useState('');
  const lists = shownLists(ctx.doc.project.kind);

  const run = async (request: () => Promise<unknown>) => {
    setError(null);
    try {
      await ctx.write(request);
      return true;
    } catch (failure) {
      setError(errorText(ctx.copy, failure));
      return false;
    }
  };

  const tick = (row: ChecklistRow, done: boolean) => {
    setRows((now) => now.map((r) => (r.id === row.id ? { ...r, done } : r)));
    void run(() => ctx.api.updateChecklist(ctx.slug, row.id, { done }));
  };

  // On screen at once: ordering before the next read must already count the new line.
  const add = async (list: ShownList, text: string): Promise<Added> => {
    if (isOnList(rows, list, text)) {
      setAnnounce(fmt(l.alreadyHere, { text }));
      return 'already';
    }
    const ok = await run(async () => {
      const { items } = await ctx.api.addChecklist(ctx.slug, list, [text]);
      setRows((now) => withLines(now, items));
    });
    return ok ? 'added' : 'failed';
  };

  const reorder = (list: ShownList, from: number, to: number) => {
    const ids = listRows(rows, list).map((r) => r.id);
    const next = moved(ids, from, to);
    if (next.join() === ids.join()) return;
    setRows((now) =>
      now.map((r) => (next.includes(r.id) ? { ...r, order: next.indexOf(r.id) } : r)),
    );
    setAnnounce(fmt(l.moved, { n: to + 1, total: ids.length }));
    void run(() => ctx.api.orderChecklist(ctx.slug, list, next));
  };

  const remove = async (row: ChecklistRow) => {
    const order = listRows(rows, row.list as ShownList).map((r) => r.id);
    setRemoved(null);
    setRows((now) => now.filter((r) => r.id !== row.id));
    if (await run(() => ctx.api.deleteChecklist(ctx.slug, row.id))) setRemoved({ row, order });
  };

  const restore = async () => {
    if (!removed) return;
    const { row, order } = removed;
    setUndoing(true);
    const ok = await run(async () => {
      const made = await ctx.api.addChecklist(ctx.slug, row.list, [row.text]);
      const back = made.items?.[0];
      if (!back) return;
      if (row.done) await ctx.api.updateChecklist(ctx.slug, back.id, { done: true });
      // Only ids the list still has, or the server refuses the order.
      const current = await ctx.api.checklists(ctx.slug);
      const ids = current.filter((r) => r.list === row.list).map((r) => r.id);
      const wanted = restoredOrder(order, row.id, back.id).filter((id) => ids.includes(id));
      const full = [...wanted, ...ids.filter((id) => !wanted.includes(id))];
      await ctx.api.orderChecklist(ctx.slug, row.list, full);
    });
    setUndoing(false);
    if (ok) setRemoved(null);
  };

  return (
    <div>
      {error ? (
        <p role="alert" className="text-destructive mb-3 text-sm">
          {error}
        </p>
      ) : null}
      <p aria-live="polite" className="sr-only">
        {announce}
      </p>
      <div className={cn('grid items-start gap-6', lists.length > 1 && '@3xl:grid-cols-2')}>
        {lists.map((list) => {
          const lines = listRows(rows, list);
          return (
            <section
              key={list}
              aria-label={l[list]}
              className="border-border bg-surface overflow-hidden rounded-lg border"
            >
              <div className="flex items-center justify-between gap-3 px-4 py-3">
                <h2 className="font-display text-base">{l[list]}</h2>
                <p className="text-fg-muted text-sm">
                  {fmt(l.progress, {
                    done: lines.filter((r) => r.done).length,
                    total: lines.length,
                  })}
                </p>
              </div>
              {list === 'before_leaving' && gear.length > 0 ? (
                <GearRow ctx={ctx} gear={gear} />
              ) : null}
              <ul>
                {lines.map((row, index) => (
                  <Line
                    key={row.id}
                    ctx={ctx}
                    row={row}
                    index={index}
                    total={lines.length}
                    onTick={(done) => tick(row, done)}
                    onText={(text) =>
                      run(() => ctx.api.updateChecklist(ctx.slug, row.id, { text })).then((ok) => {
                        if (ok)
                          setRows((now) => now.map((r) => (r.id === row.id ? { ...r, text } : r)));
                        return ok;
                      })
                    }
                    onMove={(from, to) => reorder(list, from, to)}
                    onRemove={() => void remove(row)}
                  />
                ))}
              </ul>
              {ctx.canEdit ? (
                <AddLine ctx={ctx} list={list} onAdd={(text) => add(list, text)} />
              ) : null}
            </section>
          );
        })}
      </div>
      <p className="text-fg-muted mt-4 text-sm">{lists.length > 1 ? l.footnote : l.footnoteOne}</p>
      {removed ? (
        <UndoToast
          message={l.removed}
          undoLabel={ctx.copy.common.undo}
          closeLabel={t.close}
          busy={undoing}
          onUndo={() => void restore()}
          onClose={() => setRemoved(null)}
        />
      ) : null}
    </div>
  );
}

function GearRow({ ctx, gear }: { ctx: Ctx; gear: GearItem[] }) {
  const l = ctx.copy.preparation.lists;
  const [open, setOpen] = useState(false);
  return (
    <div className="bg-surface-2 border-border border-t px-4 py-1">
      <div className="flex items-center gap-3">
        <Package className="size-4 shrink-0" aria-hidden="true" />
        <p className="min-w-0 flex-1 text-sm">{plural(ctx.locale, l.gear, gear.length)}</p>
        <button
          type="button"
          aria-expanded={open}
          className="text-accent focus-visible:ring-accent min-h-11 rounded-md px-2 text-sm font-semibold outline-none focus-visible:ring-2"
          onClick={() => setOpen(!open)}
        >
          {open ? l.gearHide : l.gearShow}
        </button>
      </div>
      {open ? (
        <ul className="list-disc pb-3 pl-9 text-sm">
          {gear.map((item) => (
            <li key={item.id}>{item.name}</li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

function Line({
  ctx,
  row,
  index,
  total,
  onTick,
  onText,
  onMove,
  onRemove,
}: {
  ctx: Ctx;
  row: ChecklistRow;
  index: number;
  total: number;
  onTick: (done: boolean) => void;
  onText: (text: string) => Promise<boolean>;
  onMove: (from: number, to: number) => void;
  onRemove: () => void;
}) {
  const l = ctx.copy.preparation.lists;
  const [draft, setDraft] = useState<string | null>(null);
  const [over, setOver] = useState(false);
  const item = useRef<HTMLLIElement>(null);
  const handle = useRef<HTMLButtonElement>(null);
  const label = useRef<HTMLButtonElement>(null);
  const saving = useRef(false);
  const move = useRef(onMove);
  move.current = onMove;

  useEffect(() => {
    const element = item.current;
    const grip = handle.current;
    if (!element || !grip) return;
    const offDrag = draggable({
      element,
      dragHandle: grip,
      getInitialData: () => ({ list: row.list, index }),
    });
    const offDrop = dropTargetForElements({
      element,
      canDrop: ({ source }) => source.data.list === row.list,
      onDragEnter: () => setOver(true),
      onDragLeave: () => setOver(false),
      onDrop: ({ source }) => {
        setOver(false);
        move.current(source.data.index as number, index);
      },
    });
    return () => {
      offDrag();
      offDrop();
    };
  }, [row.list, index]);

  const commit = async () => {
    if (draft === null || saving.current) return;
    const text = draft.trim();
    if (!text || text === row.text) return setDraft(null);
    saving.current = true;
    const ok = await onText(text);
    saving.current = false;
    if (ok) setDraft(null);
  };
  const stop = () => {
    setDraft(null);
    requestAnimationFrame(() => label.current?.focus());
  };

  return (
    <li
      ref={item}
      className={cn(
        'group border-border flex min-h-14 items-center gap-1 border-t px-2',
        // On a phone the field keeps its width and the line's buttons go underneath.
        draft !== null && 'max-md:flex-wrap max-md:justify-end max-md:py-1',
        over && 'bg-accent-soft',
      )}
      onBlur={(event) => {
        // Leaving the line, not moving between its field and its buttons.
        if (!event.currentTarget.contains(event.relatedTarget)) void commit();
      }}
    >
      <label className="flex size-11 shrink-0 items-center justify-center">
        <input
          type="checkbox"
          className="size-5 accent-[var(--accent)]"
          aria-label={fmt(l.tick, { text: row.text })}
          checked={row.done}
          disabled={!ctx.canEdit}
          onChange={(event) => onTick(event.target.checked)}
        />
      </label>
      {draft !== null ? (
        <>
          <Input
            autoFocus
            className="h-11 min-w-0 flex-1 max-md:basis-[calc(100%-3rem)]"
            aria-label={l.text}
            maxLength={500}
            value={draft}
            onChange={(event) => setDraft(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === 'Enter') void commit().then(() => label.current?.focus());
              if (event.key === 'Escape') stop();
            }}
          />
          {/* The pointer keeps the focus in the field, so the line is not saved and closed first. */}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={cn(iconButton, 'md:hidden')}
            aria-label={l.up}
            disabled={index === 0}
            onPointerDown={(event) => event.preventDefault()}
            onClick={() => onMove(index, index - 1)}
          >
            <ArrowUp aria-hidden="true" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={cn(iconButton, 'md:hidden')}
            aria-label={l.down}
            disabled={index === total - 1}
            onPointerDown={(event) => event.preventDefault()}
            onClick={() => onMove(index, index + 1)}
          >
            <ArrowDown aria-hidden="true" />
          </Button>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={iconButton}
            aria-label={fmt(l.remove, { text: row.text })}
            onPointerDown={(event) => event.preventDefault()}
            onClick={onRemove}
          >
            <Trash2 aria-hidden="true" />
          </Button>
        </>
      ) : ctx.canEdit ? (
        <button
          ref={label}
          type="button"
          aria-label={fmt(l.edit, { text: row.text })}
          className={cn(
            'focus-visible:ring-accent min-h-11 min-w-0 flex-1 rounded-md px-2 text-left text-sm break-words outline-none focus-visible:ring-2',
            row.done && 'text-fg-muted',
          )}
          onClick={() => setDraft(row.text)}
        >
          {row.text}
        </button>
      ) : (
        <p className={cn('min-w-0 flex-1 px-2 text-sm break-words', row.done && 'text-fg-muted')}>
          {row.text}
        </p>
      )}
      {ctx.canEdit ? (
        <>
          {draft === null ? (
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={cn(
                iconButton,
                'opacity-0 group-hover:opacity-100 focus-visible:opacity-100 max-md:hidden pointer-coarse:opacity-100',
              )}
              aria-label={fmt(l.remove, { text: row.text })}
              onClick={onRemove}
            >
              <Trash2 aria-hidden="true" />
            </Button>
          ) : null}
          <Button
            ref={handle}
            type="button"
            variant="ghost"
            size="icon"
            className={cn(iconButton, 'cursor-grab max-md:hidden')}
            aria-label={fmt(l.move, { text: row.text })}
            onKeyDown={(event) => {
              if (event.key !== 'ArrowUp' && event.key !== 'ArrowDown') return;
              event.preventDefault();
              onMove(index, index + (event.key === 'ArrowUp' ? -1 : 1));
            }}
          >
            <GripVertical aria-hidden="true" />
          </Button>
        </>
      ) : null}
    </li>
  );
}

/** A new line commits on Enter or on leaving the field, once; the text stays if it fails. */
function AddLine({
  ctx,
  list,
  onAdd,
}: {
  ctx: Ctx;
  list: ShownList;
  onAdd: (text: string) => Promise<Added>;
}) {
  const l = ctx.copy.preparation.lists;
  const [text, setText] = useState('');
  const [already, setAlready] = useState<string | null>(null);
  const sending = useRef(false);
  const commit = async () => {
    const sent = text.trim();
    if (!sent || sending.current) return;
    sending.current = true;
    const made = await onAdd(sent);
    sending.current = false;
    if (made === 'failed') return;
    setAlready(made === 'already' ? sent : null);
    setText((now) => (now.trim() === sent ? '' : now));
  };
  return (
    <div className="border-border flex flex-wrap items-center gap-x-1 border-t px-2 py-1.5">
      <span className="flex size-11 shrink-0 items-center justify-center">
        <Plus className="text-fg-muted size-4" aria-hidden="true" />
      </span>
      <input
        data-add-line={list}
        className="focus-visible:ring-accent placeholder:text-fg-muted h-11 min-w-0 flex-1 rounded-md bg-transparent px-2 text-sm outline-none focus-visible:ring-2"
        aria-label={fmt(l.addTo, { list: l[list] })}
        placeholder={l.placeholder}
        maxLength={500}
        value={text}
        onChange={(event) => {
          setText(event.target.value);
          setAlready(null);
        }}
        onBlur={() => void commit()}
        onKeyDown={(event) => event.key === 'Enter' && void commit()}
      />
      {already ? (
        <p className="text-fg-muted basis-full py-1.5 pl-14 text-sm break-words">
          {fmt(l.alreadyHere, { text: already })}
        </p>
      ) : null}
    </div>
  );
}
