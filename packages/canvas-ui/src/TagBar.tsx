// SPDX-License-Identifier: AGPL-3.0-or-later
// «Etiquetar» (E104a): free tags on the selected nodes. The first tag of a node decides its column
// when the board is arranged by tags; every change is one undo step.
import { LayoutGrid, Plus, Tag, Trash2 } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { format, type Messages } from "./i18n";
import type { NodeTags } from "./types";

export const TAG_MAX_LEN = 40;

/** As the server stores it: trimmed, inner spaces collapsed, lowercase, at most 40 characters. */
export function normalizeTag(raw: string): string {
  return raw.trim().replace(/\s+/g, " ").toLowerCase().slice(0, TAG_MAX_LEN).trim();
}

/** How many nodes carry each tag on the board. */
export function tagCounts(nodes: readonly { tags?: string[] }[]): Map<string, number> {
  const count = new Map<string, number>();
  for (const n of nodes) for (const t of n.tags ?? []) count.set(t, (count.get(t) ?? 0) + 1);
  return count;
}

/** The tags on the board, most used first (then by name). */
export function boardTags(nodes: readonly { tags?: string[] }[]): string[] {
  return [...tagCounts(nodes).entries()]
    .sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]))
    .map(([t]) => t);
}

/** All of the selection has the tag, some of it, or none. */
export function tagState(selection: readonly NodeTags[], tag: string): boolean | "mixed" {
  const have = selection.filter((s) => s.tags.includes(tag)).length;
  if (have === 0) return false;
  return have === selection.length ? true : "mixed";
}

export function TagChips({ tags, label }: { tags: readonly string[]; label: string }) {
  if (tags.length === 0) return null;
  return (
    <ul
      aria-label={label}
      data-testid="tag-chips"
      className="pointer-events-none absolute bottom-0 left-2 flex max-w-[calc(100%-1rem)] translate-y-1/2 gap-1 overflow-hidden"
    >
      {tags.map((t) => (
        <li
          key={t}
          className="flex shrink-0 items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border)] bg-[var(--surface-2)] px-1.5 py-0.5 font-[family-name:var(--font-mono)] text-[9px] leading-none uppercase tracking-[1px] text-[var(--fg-muted)]"
        >
          <Tag size={9} aria-hidden="true" />
          {t}
        </li>
      ))}
    </ul>
  );
}

function BarAction({
  icon,
  label,
  kbd,
  onClick,
  danger,
  pressed,
}: {
  icon: ReactNode;
  label: string;
  kbd?: string;
  onClick?: () => void;
  danger?: boolean;
  pressed?: boolean;
}) {
  return (
    <button
      type="button"
      disabled={!onClick}
      onClick={onClick}
      aria-pressed={pressed}
      className={`inline-flex items-center gap-1.5 rounded-[var(--radius-sm)] px-2.5 py-1.5 text-[0.75rem] disabled:opacity-40 ${
        danger
          ? "text-[var(--destructive)]"
          : pressed
            ? "bg-[var(--surface-2)] text-[var(--fg)]"
            : "text-[var(--fg)] hover:bg-[var(--surface-2)]"
      }`}
    >
      <span aria-hidden="true">{icon}</span>
      {label}
      {kbd && (
        <kbd className="rounded-[3px] border border-[var(--border)] px-1 font-[family-name:var(--font-mono)] text-[0.5625rem] text-[var(--fg-muted)]">
          {kbd}
        </kbd>
      )}
    </button>
  );
}

/** A selection that is not (only) shots: tag it, arrange it, take it off the board. */
export function SelectionBar(p: {
  messages: Messages;
  count: number;
  tagging: boolean;
  onTag?: () => void;
  onArrange: () => void;
  onRemove: () => void;
}) {
  const m = p.messages;
  return (
    <div
      role="toolbar"
      aria-label={m.selection.label}
      data-testid="selection-bar"
      className="pointer-events-auto flex items-center gap-1 rounded-[var(--radius)] border border-[var(--control-border)] bg-[var(--surface)] px-2 py-1.5"
    >
      <span className="px-2 font-[family-name:var(--font-mono)] text-[0.625rem] uppercase tracking-[1.5px] text-[var(--accent)]">
        {format(p.count === 1 ? m.selection.selected.one : m.selection.selected.many, {
          n: p.count,
        })}
      </span>
      {p.onTag && (
        <BarAction
          icon={<Tag size={14} />}
          label={m.tags.action}
          kbd="T"
          pressed={p.tagging}
          onClick={p.onTag}
        />
      )}
      <BarAction
        icon={<LayoutGrid size={14} />}
        label={m.selection.arrange}
        onClick={p.onArrange}
      />
      <BarAction
        danger
        icon={<Trash2 size={14} />}
        label={m.selection.remove}
        onClick={p.onRemove}
      />
    </div>
  );
}

export interface TagPopoverProps {
  messages: Messages;
  /** The selected nodes that take tags, with the tags they have now. */
  selection: NodeTags[];
  /** Every tag on the board, most used first. */
  known: string[];
  /** How many nodes on the board carry each tag. */
  counts?: ReadonlyMap<string, number>;
  onAdd: (tag: string) => void;
  onRemove: (tag: string) => void;
  onClose: () => void;
  error?: boolean;
}

/** Find or create a tag; each row says whether all, some or none of the selection has it. */
export function TagPopover(p: TagPopoverProps) {
  const m = p.messages.tags;
  const [query, setQuery] = useState("");
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => input.current?.focus(), []);
  const q = normalizeTag(query);
  const rows = useMemo(() => {
    const onSelection = p.selection.flatMap((s) => s.tags);
    const all = [...new Set([...p.known, ...onSelection])];
    return q ? all.filter((t) => t.includes(q)) : all;
  }, [p.known, p.selection, q]);
  const canCreate = q !== "" && !rows.includes(q);

  const toggle = (tag: string) => {
    if (tagState(p.selection, tag) === true) p.onRemove(tag);
    else p.onAdd(tag);
  };
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      p.onClose();
    } else if (e.key === "Enter" && e.target === input.current) {
      e.preventDefault();
      if (q) {
        p.onAdd(q);
        setQuery("");
      } else p.onClose();
    }
  };

  return (
    <div
      role="dialog"
      aria-label={m.label}
      data-testid="tag-popover"
      onKeyDown={onKeyDown}
      className="pointer-events-auto w-72 max-w-[calc(100vw-1rem)] rounded-[var(--radius)] border border-[var(--border)] bg-[var(--surface)] font-[family-name:var(--font-text)] text-[0.8125rem] text-[var(--fg)] shadow-[0_10px_30px_rgba(0,0,0,0.4)]"
    >
      <div className="border-b border-[var(--border)] p-2">
        <input
          ref={input}
          aria-label={m.input}
          placeholder={m.placeholder}
          value={query}
          maxLength={TAG_MAX_LEN + 10}
          onChange={(e) => setQuery(e.target.value)}
          className="h-8 w-full rounded-[var(--radius-sm)] border border-[var(--control-border)] bg-[var(--bg)] px-2 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
        />
      </div>
      <div className="max-h-64 overflow-y-auto p-1">
        {canCreate && (
          <button
            type="button"
            onClick={() => {
              p.onAdd(q);
              setQuery("");
            }}
            className="flex min-h-9 w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 text-left text-[var(--accent)] hover:bg-[var(--surface-2)]"
          >
            <Plus size={14} aria-hidden="true" />
            {format(m.create, { tag: q })}
          </button>
        )}
        {rows.length > 0 ? (
          <>
            <p className="px-2.5 pt-2 pb-1 font-[family-name:var(--font-mono)] text-[0.625rem] uppercase tracking-[1.5px] text-[var(--fg-muted)]">
              {m.onBoard}
            </p>
            {rows.map((tag) => {
              const state = tagState(p.selection, tag);
              return (
                <button
                  key={tag}
                  type="button"
                  role="checkbox"
                  aria-checked={state}
                  onClick={() => toggle(tag)}
                  className="flex min-h-9 w-full items-center gap-2 rounded-[var(--radius-sm)] px-2.5 text-left hover:bg-[var(--surface-2)]"
                >
                  <span
                    aria-hidden="true"
                    className={`flex size-4 items-center justify-center rounded-[3px] border text-[10px] leading-none ${
                      state === false
                        ? "border-[var(--control-border)]"
                        : "border-[var(--accent)] bg-[var(--accent)] text-[var(--bg)]"
                    }`}
                  >
                    {state === true ? "✓" : state === "mixed" ? "–" : ""}
                  </span>
                  <span className="flex-1 font-[family-name:var(--font-mono)] text-[0.6875rem] uppercase tracking-[1px]">
                    {tag}
                  </span>
                  {p.counts?.has(tag) && (
                    <span className="font-[family-name:var(--font-mono)] text-[0.6875rem] tabular-nums text-[var(--fg-muted)]">
                      {p.counts.get(tag)}
                    </span>
                  )}
                </button>
              );
            })}
          </>
        ) : (
          !canCreate && <p className="px-2.5 py-2 text-[var(--fg-muted)]">{m.none}</p>
        )}
      </div>
      <p className="border-t border-[var(--border)] px-3 py-2 font-[family-name:var(--font-mono)] text-[0.5625rem] uppercase tracking-[1.5px] text-[var(--fg-muted)]">
        {format(p.selection.length === 1 ? m.hint.one : m.hint.many, { n: p.selection.length })}
      </p>
      {p.error && (
        <p role="alert" className="px-3 pb-2 text-[0.75rem] text-[var(--warn)]">
          {m.failed}
        </p>
      )}
    </div>
  );
}
