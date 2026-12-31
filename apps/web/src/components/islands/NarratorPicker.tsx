// SPDX-License-Identifier: AGPL-3.0-or-later
// E110f / M110f · Who voices a block (or one take of it): the current narrator as a button that
// opens, in place, a searchable list of the workspace's live narrators, «no narrator» (on a take,
// «the block's»), and the way to Ajustes · Narradores. Inline rather than floating, so it works the
// same on a phone. Archived narrators are hidden unless already linked.
import { Check, ChevronsUpDown, Mic, Plus, Sparkles, UserRound } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import type { NarratorBrief } from '../../lib/audio.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { modelLabel, pickable } from '../../lib/narrators.ts';
import { cn } from '../../lib/utils.ts';

export type NarratorCopy = Messages['narrator'];

function Avatar({ n, size = 'md' }: { n: NarratorBrief | null; size?: 'sm' | 'md' }) {
  const Icon = !n ? UserRound : n.kind === 'ai' ? Sparkles : Mic;
  return (
    <span
      className={cn(
        'bg-surface-2 flex shrink-0 items-center justify-center rounded-full',
        size === 'md' ? 'size-7' : 'size-6',
      )}
    >
      <Icon className="text-fg size-3.5" aria-hidden="true" />
    </span>
  );
}

function line(n: NarratorBrief, c: NarratorCopy): string {
  if (n.kind === 'human') return `${c.human} · ${c.booth}`;
  const model = modelLabel(n.ai_model);
  return [c.ai, c.provider, model].filter(Boolean).join(' · ');
}

export default function NarratorPicker({
  current,
  options,
  onPick,
  copy,
  disabled = false,
  take = false,
  inherited,
  inheritedFrom = 'block',
  freeText,
  label,
  noneLabel,
  note,
  trigger,
  triggerClassName,
}: {
  current: NarratorBrief | null | undefined;
  options: NarratorBrief[] | undefined;
  /** null unlinks (a take then falls back to its block's narrator). */
  onPick: (id: string | null) => unknown;
  copy: NarratorCopy;
  disabled?: boolean;
  /** Picking the narrator of one take, not of a block. */
  take?: boolean;
  /** What applies with nobody picked here: the block's or the project's narrator. */
  inherited?: NarratorBrief | null;
  inheritedFrom?: 'block' | 'project';
  /** A name written by hand with no narrator linked (older data, the MCP): shown as it is. */
  freeText?: string | null;
  label?: string;
  /** What the «none» option says, where nothing is inherited. */
  noneLabel?: string;
  /** A warning shown above the list. */
  note?: string;
  /** Replaces the labelled button with a row of its own (the project's narrator). */
  trigger?: React.ReactNode;
  triggerClassName?: string;
}) {
  const c = copy;
  const id = useId();
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const button = useRef<HTMLButtonElement>(null);
  const search = useRef<HTMLInputElement>(null);
  // the search field takes the focus when the list opens (a keyboard user types straight away)
  useEffect(() => {
    if (open) search.current?.focus();
  }, [open]);
  const list = pickable(options, current, query);
  const inheritedName = inherited
    ? fmt(inheritedFrom === 'project' ? c.fromProject : c.fromBlock, { name: inherited.name })
    : null;
  const noneName = inheritedName ?? noneLabel ?? (take ? c.fromBlockNone : c.none);
  const free = !current && freeText ? freeText : null;
  const shown = current ?? (free ? null : (inherited ?? null));

  function pick(value: string | null) {
    setOpen(false);
    setQuery('');
    button.current?.focus();
    if (value !== (current?.id ?? null) || (value === null && free)) void onPick(value);
  }

  const option = (key: string, active: boolean, body: React.ReactNode, onClick: () => void) => (
    <li key={key}>
      <button
        type="button"
        aria-pressed={active}
        onClick={onClick}
        className={cn(
          'focus-visible:ring-accent flex min-h-11 w-full items-center gap-2.5 rounded-md px-2 py-1.5 text-left outline-none focus-visible:ring-2',
          active ? 'bg-accent-soft' : 'hover:bg-surface-2',
        )}
      >
        {body}
        {active ? (
          <Check className="text-accent ml-auto size-4 shrink-0" aria-hidden="true" />
        ) : null}
      </button>
    </li>
  );

  return (
    <div className="grid min-w-0 gap-1.5">
      <span id={`${id}-label`} className={trigger ? 'sr-only' : 'label-mono'}>
        {label ?? (take ? c.takeLabel : c.label)}
      </span>
      <button
        ref={button}
        type="button"
        disabled={disabled}
        aria-expanded={open}
        aria-controls={`${id}-panel`}
        aria-labelledby={trigger ? undefined : `${id}-label ${id}-value`}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'border-control-border focus-visible:ring-accent flex min-h-12 w-full items-center gap-2.5 rounded-md border px-2.5 py-2 text-left outline-none focus-visible:ring-2 disabled:opacity-60',
          triggerClassName,
          open && 'border-accent',
        )}
      >
        {trigger ?? (
          <>
            <Avatar n={shown} />
            <span id={`${id}-value`} className="min-w-0 flex-1">
              <span className="block truncate text-sm font-semibold">
                {current ? current.name : (free ?? noneName)}
                {shown?.archived ? (
                  <span className="text-fg-muted font-normal"> · {c.archived}</span>
                ) : null}
              </span>
              <span className="text-fg-muted block truncate text-xs">
                {current
                  ? current.kind === 'human'
                    ? c.humanLine
                    : line(current, c)
                  : free
                    ? c.freeText
                    : inherited
                      ? line(inherited, c)
                      : c.noneLine}
              </span>
            </span>
            <ChevronsUpDown className="text-fg-muted size-3.5 shrink-0" aria-hidden="true" />
          </>
        )}
      </button>
      {open ? (
        // biome-ignore lint/a11y/noStaticElementInteractions: Escape closes it from any control inside.
        <div
          id={`${id}-panel`}
          className="border-border bg-surface rounded-md border p-1.5"
          onKeyDown={(e) => {
            if (e.key === 'Escape') {
              setOpen(false);
              button.current?.focus();
            }
          }}
        >
          {note ? <p className="text-warn px-2 py-1.5 text-xs">{note}</p> : null}
          <input
            ref={search}
            type="search"
            value={query}
            placeholder={c.search}
            aria-label={c.search}
            onChange={(e) => setQuery(e.target.value)}
            className="border-control-border bg-control placeholder:text-fg-muted focus-visible:ring-accent mb-1 h-10 w-full rounded-md border px-2.5 text-sm outline-none focus-visible:ring-2"
          />
          <ul aria-labelledby={`${id}-label`} className="grid gap-0.5">
            {!query &&
              option(
                'none',
                !current && !free,
                <>
                  <Avatar n={inherited ?? null} size="sm" />
                  <span className="text-fg-muted truncate text-sm">{noneName}</span>
                </>,
                () => pick(null),
              )}
            {list.map((n) =>
              option(
                n.id,
                current?.id === n.id,
                <>
                  <Avatar n={n} size="sm" />
                  <span className="min-w-0">
                    <span className="block truncate text-sm">
                      {n.name}
                      {n.archived ? <span className="text-fg-muted"> · {c.archived}</span> : null}
                    </span>
                    <span className="text-fg-muted block truncate text-xs">{line(n, c)}</span>
                  </span>
                </>,
                () => pick(n.id),
              ),
            )}
          </ul>
          {list.length === 0 ? (
            <p className="text-fg-muted px-2 py-2 text-sm">{query ? c.noMatch : c.empty}</p>
          ) : null}
          <div className="border-border mt-1 flex flex-wrap items-center justify-between gap-2 border-t px-2 pt-1.5 text-sm">
            <a
              href="/ajustes/narradores?nuevo=1"
              className="text-accent inline-flex min-h-11 items-center gap-1.5 hover:underline"
            >
              <Plus className="size-3.5" aria-hidden="true" />
              {c.create}
            </a>
            <a
              href="/ajustes/narradores"
              className="text-fg-muted hover:text-fg inline-flex min-h-11 items-center"
            >
              {c.manage} →
            </a>
          </div>
        </div>
      ) : null}
    </div>
  );
}
