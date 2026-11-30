// SPDX-License-Identifier: AGPL-3.0-or-later
// Comment pins over the canvas (DESIGN.md §6g · E76). A thread hangs from a row (a shot) or from an
// empty spot, never from the canvas: the host feeds the pins by props, this layer only draws them
// and says what was clicked. State is shape, not colour: open (initials), selected (accent ring),
// unread (accent dot), resolved (grey with a check), draft (dashed with a plus). A shot with several
// threads shows ONE pill «n hilos» instead of a pile of pins. The colour is the author's (`presence-N`)
// and never means a state.
import { useViewportStore, ViewportPortal } from "@xyflow/react";
import { Check, MessageSquare, Plus } from "lucide-react";
import { format, type Messages } from "./i18n";

/** Node kinds whose canvas card stands for a domain row a thread can hang from (besides shots). */
export type NodeAnchorType = "location" | "permit" | "document" | "voice_block" | "part";
export const NODE_ANCHOR_TYPES: readonly NodeAnchorType[] = [
  "location",
  "permit",
  "document",
  "voice_block",
  "part",
];

export type PinAnchor =
  | { kind: "shot"; code: string }
  /** A card of a place, permit, document, voice block or part: `ref` is the row's id. */
  | { kind: "node"; type: NodeAnchorType; ref: string; label?: string }
  | { kind: "canvas"; x: number; y: number };

export interface CommentPin {
  /** The thread id. */
  id: string;
  anchor: PinAnchor;
  /** Initials of the author, shown inside the drop. */
  initials: string;
  /** The author's colour slot, 1..8 (`--presence-N`). */
  color: number;
  /** Comments in the thread; shown only above one. */
  count: number;
  status: "open" | "resolved";
  /** Something in this thread the person has not read. */
  unread: boolean;
}

/** A card's rectangle in flow coordinates, by shot code; null when the shot is not on this canvas. */
export type ShotBox = (code: string) => { x: number; y: number; w: number; h: number } | null;

/** A reference card's rectangle in flow coordinates, by node kind and row id; null when it is not here. */
export type RefBox = (
  type: NodeAnchorType,
  ref: string,
) => { x: number; y: number; w: number; h: number } | null;

export interface PinDraft {
  anchor: PinAnchor;
}

/** What is drawn: one drop per thread, or one pill per shot with more than one thread. */
export type PinItem =
  | { type: "pin"; pin: CommentPin; anchor: PinAnchor }
  | { type: "pill"; key: string; anchor: PinAnchor; pins: CommentPin[]; unread: number };

/** The row a pin hangs from, as one string; null for an empty-canvas spot (it has no row). */
export function rowKey(anchor: PinAnchor): string | null {
  if (anchor.kind === "shot") return `shot:${anchor.code}`;
  if (anchor.kind === "node") return `${anchor.type}:${anchor.ref}`;
  return null;
}

/** A row (shot, place, permit...) with 2+ threads becomes one pill; the rest stay as drops. Order is stable. */
export function groupPins(pins: readonly CommentPin[]): PinItem[] {
  const byRow = new Map<string, CommentPin[]>();
  for (const pin of pins) {
    const key = rowKey(pin.anchor);
    if (key) byRow.set(key, [...(byRow.get(key) ?? []), pin]);
  }
  const out: PinItem[] = [];
  const done = new Set<string>();
  for (const pin of pins) {
    const key = rowKey(pin.anchor);
    const group = key ? (byRow.get(key) ?? []) : [];
    if (!key || group.length === 1) out.push({ type: "pin", pin, anchor: pin.anchor });
    else if (!done.has(key)) {
      done.add(key);
      out.push({
        type: "pill",
        key,
        anchor: pin.anchor,
        pins: group,
        unread: group.filter((p) => p.unread).length,
      });
    }
  }
  return out;
}

/** The point in flow coordinates a pin sits at: the top-right corner of its card, or the spot. */
export function pinPoint(
  anchor: PinAnchor,
  shotBox: ShotBox,
  nodeBox?: RefBox,
): { x: number; y: number } | null {
  if (anchor.kind === "canvas") return { x: anchor.x, y: anchor.y };
  const box = anchor.kind === "shot" ? shotBox(anchor.code) : nodeBox?.(anchor.type, anchor.ref);
  return box ? { x: box.x + box.w, y: box.y } : null;
}

const DROP = 30;

function Drop({
  pin,
  selected,
  messages,
  onOpen,
}: {
  pin: CommentPin;
  selected: boolean;
  messages: Messages;
  onOpen: (id: string) => void;
}) {
  const resolved = pin.status === "resolved";
  const label = resolved
    ? messages.comments.pinResolved
    : pin.unread
      ? messages.comments.pinUnread
      : messages.comments.pin;
  return (
    <button
      type="button"
      data-testid="comment-pin"
      data-status={pin.status}
      data-selected={selected ? "" : undefined}
      aria-label={`${label} · ${pin.initials}`}
      aria-pressed={selected}
      onClick={(e) => {
        e.stopPropagation();
        onOpen(pin.id);
      }}
      className="nodrag nopan relative inline-flex items-center justify-center font-semibold outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
      style={{
        width: DROP,
        height: DROP,
        fontSize: 11,
        borderRadius: `${DROP / 2}px ${DROP / 2}px ${DROP / 2}px 3px`,
        background: resolved ? "var(--surface-2)" : `var(--presence-${pin.color})`,
        color: resolved ? "var(--fg-muted)" : "var(--presence-fg)",
        border: resolved ? "1px solid var(--border)" : "none",
        boxShadow: selected ? "0 0 0 3px var(--accent)" : undefined,
      }}
    >
      {resolved ? (
        <Check size={14} aria-hidden="true" />
      ) : (
        <span aria-hidden="true">{pin.initials}</span>
      )}
      {!resolved && pin.count > 1 ? (
        <span
          aria-hidden="true"
          className="absolute -right-1.5 -top-1.5 inline-flex size-4 items-center justify-center rounded-full font-mono"
          style={{
            background: "var(--surface)",
            color: "var(--fg)",
            fontSize: 9,
            border: "1px solid var(--border)",
          }}
        >
          {pin.count}
        </span>
      ) : null}
      {pin.unread && !resolved ? (
        <span
          aria-hidden="true"
          className="absolute -left-1 -top-1 size-2.5 rounded-full"
          style={{ background: "var(--accent)" }}
        />
      ) : null}
    </button>
  );
}

function Pill({
  item,
  messages,
  onOpen,
}: {
  item: Extract<PinItem, { type: "pill" }>;
  messages: Messages;
  onOpen: (id: string) => void;
}) {
  const open = item.pins.filter((p) => p.status === "open");
  const resolvedOnly = open.length === 0;
  const Icon = resolvedOnly ? Check : MessageSquare;
  const text = resolvedOnly
    ? format(messages.comments.pillResolved, { n: item.pins.length })
    : format(messages.comments.pill, { n: open.length });
  return (
    <button
      type="button"
      data-testid="comment-pill"
      onClick={(e) => {
        e.stopPropagation();
        const target = open[0] ?? item.pins[0];
        if (target) onOpen(target.id);
      }}
      className="nodrag nopan inline-flex items-center gap-1.5 whitespace-nowrap rounded-full px-2.5 font-mono outline-none focus-visible:ring-2 focus-visible:ring-[var(--accent)]"
      style={{
        height: 26,
        fontSize: 11,
        background: "var(--surface)",
        color: "var(--fg)",
        border: `1px solid ${item.unread > 0 ? "var(--accent)" : "var(--border)"}`,
      }}
    >
      <Icon size={12} aria-hidden="true" />
      {text}
      {item.unread > 0 ? (
        <>
          <span
            aria-hidden="true"
            className="size-1.5 rounded-full"
            style={{ background: "var(--accent)" }}
          />
          <span style={{ color: "var(--accent)" }}>
            {format(messages.comments.pillNew, { n: item.unread })}
          </span>
        </>
      ) : null}
    </button>
  );
}

function DraftDrop({ messages }: { messages: Messages }) {
  return (
    <span
      data-testid="comment-draft"
      role="img"
      aria-label={messages.comments.draft}
      className="inline-flex items-center justify-center"
      style={{
        width: DROP,
        height: DROP,
        borderRadius: `${DROP / 2}px ${DROP / 2}px ${DROP / 2}px 3px`,
        border: "2px dashed var(--accent)",
        color: "var(--accent)",
      }}
    >
      <Plus size={14} aria-hidden="true" />
    </span>
  );
}

/** Pins in flow space, counter-scaled so they keep their size at any zoom. */
export function CommentPins({
  pins,
  draft,
  selectedId,
  visible = true,
  shotBox,
  nodeBox,
  messages,
  onOpen,
}: {
  pins: readonly CommentPin[];
  draft?: PinDraft | null;
  selectedId?: string | null;
  /** «Pines en el lienzo»: off draws none (a draft always shows, you are writing it). */
  visible?: boolean;
  shotBox: ShotBox;
  nodeBox?: RefBox;
  messages: Messages;
  onOpen: (id: string) => void;
}) {
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  const place = (anchor: PinAnchor, child: React.ReactNode, key: string, raised = false) => {
    const at = pinPoint(anchor, shotBox, nodeBox);
    if (!at) return null;
    return (
      <div
        key={key}
        className="absolute"
        style={{
          left: at.x,
          top: at.y,
          transform: `translate(-50%, -100%) scale(${1 / zoom})`,
          transformOrigin: "50% 100%",
          // the flow's portal lets clicks through to the pane: the pins are the exception
          pointerEvents: "auto",
          zIndex: raised ? 1100 : 1000,
        }}
      >
        {child}
      </div>
    );
  };
  return (
    <ViewportPortal>
      {visible
        ? groupPins(pins).map((item) =>
            item.type === "pin"
              ? place(
                  item.anchor,
                  <Drop
                    pin={item.pin}
                    selected={item.pin.id === selectedId}
                    messages={messages}
                    onOpen={onOpen}
                  />,
                  item.pin.id,
                  item.pin.id === selectedId,
                )
              : place(
                  item.anchor,
                  <Pill item={item} messages={messages} onOpen={onOpen} />,
                  `pill-${item.key}`,
                ),
          )
        : null}
      {draft ? place(draft.anchor, <DraftDrop messages={messages} />, "draft", true) : null}
    </ViewportPortal>
  );
}
