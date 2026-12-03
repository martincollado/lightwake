// SPDX-License-Identifier: AGPL-3.0-or-later
// Other people on the board (DESIGN.md §6f · E70): cursors with their label, labels on what they
// select, the node they move with its ghost, their view on the minimap, and the follow frame and
// banner. The avatar stack and the «Ahora en el proyecto» list live in the host's header.
import { Panel, useViewportStore, ViewportPortal } from "@xyflow/react";
import { Move, Sparkles } from "lucide-react";
import { type CSSProperties, useEffect, useRef, useState } from "react";
import { format, type Messages } from "./i18n";
import type { CanvasPeer } from "./types";

/** The CSS colour of a person: wire index 0..7 -> the host's `--presence-1` … `--presence-8`. */
export const presenceColor = (peer: Pick<CanvasPeer, "color">) =>
  `var(--presence-${Math.min(7, Math.max(0, Math.trunc(peer.color) || 0)) + 1})`;

/**
 * What «following» is keyed by: a person (two tabs are one), or the peer id of an agent, whose user is
 * the person it acts for and so says nothing about it.
 */
export const followKeyOf = (p: Pick<CanvasPeer, "id" | "user" | "agent">) =>
  p.agent ? p.id : p.user;

/** One entry per peer id (the host may repeat a socket while it reconnects). */
export function uniquePeers(peers: readonly CanvasPeer[]): CanvasPeer[] {
  const seen = new Set<string>();
  return peers.filter((p) => !seen.has(p.id) && Boolean(seen.add(p.id)));
}

export function firstName(name: string): string {
  return name.trim().split(/\s+/)[0] ?? name;
}

export function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  const letters = parts.length > 1 ? [parts[0], parts[parts.length - 1]] : [parts[0]];
  return letters
    .map((w) => (w ? Array.from(w)[0] : ""))
    .join("")
    .toUpperCase();
}

/** A cursor that has not moved for this long is hidden (DESIGN.md §6f). */
export const CURSOR_IDLE_MS = 30_000;

/** The 20 px pill with a first name, on the person's colour, text in `presence-fg`. */
function NameTag({
  color,
  children,
  testId,
}: {
  color: string;
  children: React.ReactNode;
  testId?: string;
}) {
  return (
    <span
      data-testid={testId}
      className="rj-peer-label"
      style={{
        display: "inline-flex",
        alignItems: "center",
        gap: 4,
        height: 20,
        padding: "0 8px",
        borderRadius: 10,
        whiteSpace: "nowrap",
        background: color,
        color: "var(--presence-fg)",
        fontFamily: "var(--font-text)",
        fontSize: 11,
        fontWeight: 600,
        lineHeight: "20px",
      }}
    >
      {children}
    </span>
  );
}

/** Other people's pointers, drawn in flow space at a constant screen size and kept inside the board. */
export function PeerCursors({
  peers,
  messages,
  animate,
}: {
  peers: readonly CanvasPeer[];
  messages: Messages;
  animate: boolean;
}) {
  const tx = useViewportStore((s) => s.transform[0]);
  const ty = useViewportStore((s) => s.transform[1]);
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const seen = useRef(new Map<string, { key: string; at: number }>());
  const [, tick] = useState(0);
  useEffect(() => {
    const t = setInterval(() => tick((n) => n + 1), 2000);
    return () => clearInterval(t);
  }, []);
  const now = Date.now();
  return (
    <ViewportPortal>
      {uniquePeers(peers).map((p) => {
        if (p.agent) return null; // an agent's pointer is the centre of its targets (AgentLayer)
        if (!p.cursor) {
          seen.current.delete(p.id);
          return null;
        }
        const key = `${p.cursor.x},${p.cursor.y}`;
        const rec = seen.current.get(p.id);
        if (!rec || rec.key !== key) seen.current.set(p.id, { key, at: now });
        if (rec && rec.key === key && now - rec.at > CURSOR_IDLE_MS) return null;
        // clamp to the board edge (screen space), then back to flow space
        let x = p.cursor.x;
        let y = p.cursor.y;
        if (width > 0 && height > 0) {
          const sx = Math.min(Math.max(x * zoom + tx, 0), width - 14);
          const sy = Math.min(Math.max(y * zoom + ty, 0), height - 44);
          x = (sx - tx) / zoom;
          y = (sy - ty) / zoom;
        }
        return (
          <div
            key={p.id}
            data-testid="remote-cursor"
            data-peer={p.id}
            style={
              {
                "--peer-c": presenceColor(p),
                position: "absolute",
                left: 0,
                top: 0,
                transform: `translate(${x}px, ${y}px) scale(${1 / zoom})`,
                transformOrigin: "0 0",
                transition: animate ? "transform 90ms linear" : "none",
                pointerEvents: "none",
                zIndex: 1000,
              } as CSSProperties
            }
          >
            <svg
              width="14"
              height="20"
              viewBox="0 0 14 20"
              role="img"
              aria-label={format(messages.presence.cursorOf, { name: p.name })}
              style={{ display: "block", color: "var(--peer-c)" }}
            >
              <path
                d="M1 1 L1 16 L4.6 12.8 L7.4 19 L9.8 18 L7 11.8 L12.6 11.8 Z"
                fill="currentColor"
                stroke="var(--bg)"
                strokeWidth="1.2"
                strokeLinejoin="round"
              />
            </svg>
            <div style={{ marginTop: -4, marginLeft: 10 }}>
              <NameTag color="var(--peer-c)">{firstName(p.name)}</NameTag>
            </div>
          </div>
        );
      })}
    </ViewportPortal>
  );
}

/** A node's rectangle in absolute flow coordinates; the canvas supplies it from its own nodes. */
export type BoxOf = (id: string) => { x: number; y: number; w: number; h: number } | null;

/** The name of the person on the top-left corner, outside the card, of every node they selected. */
export function PeerSelectionLabels({ peers, box }: { peers: readonly CanvasPeer[]; box: BoxOf }) {
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  return (
    <ViewportPortal>
      {uniquePeers(peers).flatMap((p) =>
        [...new Set(p.selection)]
          .filter((id) => p.moving?.id !== id)
          .map((id, i) => {
            const b = box(id);
            if (!b) return null;
            return (
              <div
                key={`${p.id}:${id}`}
                data-testid="peer-selection-label"
                data-peer={p.id}
                data-node={id}
                style={{
                  position: "absolute",
                  left: 0,
                  top: 0,
                  // outside the card, up and to the left; stacked when several people chose it
                  transform: `translate(${b.x}px, ${b.y}px) scale(${1 / zoom}) translate(${i * 6}px, ${-26 - i * 22}px)`,
                  transformOrigin: "0 0",
                  pointerEvents: "none",
                  zIndex: 900,
                }}
              >
                <NameTag color={presenceColor(p)}>{firstName(p.name)}</NameTag>
              </div>
            );
          }),
      )}
    </ViewportPortal>
  );
}

/**
 * A node somebody drags right now: its place of origin stays as a dashed hole in their colour at
 * 50 %, and a chip «Nora mueve V5» rides on the card (which the canvas draws at its new place).
 */
export function PeerMoves({
  peers,
  messages,
  labelOf,
  box,
}: {
  peers: readonly CanvasPeer[];
  messages: Messages;
  labelOf: (nodeId: string) => string | null;
  box: BoxOf;
}) {
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  return (
    <ViewportPortal>
      {uniquePeers(peers).map((p) => {
        const mv = p.moving;
        if (!mv) return null;
        const b = box(mv.id);
        if (!b) return null;
        const c = presenceColor(p);
        const what = labelOf(mv.id) ?? mv.label ?? messages.presence.movesNode;
        return (
          <div key={p.id} data-testid="peer-move" data-peer={p.id} data-node={mv.id}>
            <div
              data-testid="peer-move-ghost"
              style={{
                position: "absolute",
                left: mv.fromX,
                top: mv.fromY,
                width: b.w,
                height: b.h,
                border: "2px dashed",
                borderColor: `color-mix(in srgb, ${c} 50%, transparent)`,
                borderRadius: "var(--radius)",
                pointerEvents: "none",
              }}
            />
            <div
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                transform: `translate(${mv.x}px, ${mv.y}px) scale(${1 / zoom}) translate(0, -26px)`,
                transformOrigin: "0 0",
                pointerEvents: "none",
                zIndex: 900,
              }}
            >
              <NameTag color={c} testId="peer-move-chip">
                <Move size={12} aria-hidden="true" />
                {format(messages.presence.moves, { name: firstName(p.name), what })}
              </NameTag>
            </div>
          </div>
        );
      })}
    </ViewportPortal>
  );
}

/** React Flow's MiniMap defaults; the overlay has to frame the world exactly as the map does. */
const MAP_W = 200;
const MAP_H = 150;
const MAP_OFFSET_SCALE = 5;

/**
 * Everyone's window as a dashed rectangle in their colour, over the MiniMap (which takes no
 * children): the same Panel, the same size and the same viewBox maths as `MiniMap` (nodes plus
 * our own view, scaled to 200 x 150 with a 5 px margin), pointer-transparent.
 */
export function PeerMinimapViews({
  peers,
  rects,
  style,
}: {
  peers: readonly CanvasPeer[];
  /** Every node's rectangle in absolute flow coordinates. */
  rects: readonly { x: number; y: number; w: number; h: number }[];
  /** Same margins as the MiniMap it sits on. */
  style?: CSSProperties;
}) {
  const tx = useViewportStore((s) => s.transform[0]);
  const ty = useViewportStore((s) => s.transform[1]);
  const zoom = useViewportStore((s) => s.transform[2]) || 1;
  const width = useViewportStore((s) => s.width);
  const height = useViewportStore((s) => s.height);
  const view = { x: -tx / zoom, y: -ty / zoom, w: width / zoom, h: height / zoom };
  let [x0, y0, x1, y1] = [view.x, view.y, view.x + view.w, view.y + view.h];
  for (const r of rects) {
    x0 = Math.min(x0, r.x);
    y0 = Math.min(y0, r.y);
    x1 = Math.max(x1, r.x + r.w);
    y1 = Math.max(y1, r.y + r.h);
  }
  const bw = x1 - x0;
  const bh = y1 - y0;
  const scale = Math.max(bw / MAP_W, bh / MAP_H) || 1;
  const vw = scale * MAP_W;
  const vh = scale * MAP_H;
  const offset = MAP_OFFSET_SCALE * scale;
  const box = [
    x0 - (vw - bw) / 2 - offset,
    y0 - (vh - bh) / 2 - offset,
    vw + offset * 2,
    vh + offset * 2,
  ];
  return (
    <Panel
      position="bottom-right"
      style={{ ...style, width: MAP_W, height: MAP_H, pointerEvents: "none" }}
    >
      <svg
        width={MAP_W}
        height={MAP_H}
        viewBox={box.join(" ")}
        aria-hidden="true"
        data-testid="minimap-peer-views"
      >
        {uniquePeers(peers).map((p) => {
          const v = p.viewport;
          if (!v || v.zoom <= 0) return null;
          return (
            <rect
              key={p.id}
              data-testid="minimap-peer-view"
              x={-v.x / v.zoom}
              y={-v.y / v.zoom}
              width={width / v.zoom}
              height={height / v.zoom}
              fill="none"
              stroke={presenceColor(p)}
              strokeWidth={2}
              strokeDasharray="4 3"
              vectorEffect="non-scaling-stroke"
            />
          );
        })}
      </svg>
    </Panel>
  );
}

/** 3 px frame inside the whole window, in the followed person's colour. */
export function FollowFrame({ peer }: { peer: Pick<CanvasPeer, "color"> }) {
  return (
    <div
      data-testid="follow-frame"
      aria-hidden="true"
      style={{
        position: "fixed",
        inset: 0,
        border: `3px solid ${presenceColor(peer)}`,
        pointerEvents: "none",
        zIndex: 60,
      }}
    />
  );
}

/** «Siguiendo a Lucía · ve la Parte 2 al 82 %  [Dejar de seguir  Esc]» — or «Lucía se ha ido». */
export function FollowBanner({
  peer,
  messages,
  sees,
  gone,
  top,
  left,
  right,
  onStop,
}: {
  peer: Pick<CanvasPeer, "name" | "image" | "color" | "agent">;
  messages: Messages;
  /** What they are looking at, already formatted; null while they have no view. */
  sees: string | null;
  gone: boolean;
  top: number;
  left: number;
  right: number;
  onStop: () => void;
}) {
  const m = messages.presence;
  const c = presenceColor(peer);
  const agent = peer.agent ?? null;
  return (
    <div
      className="pointer-events-none absolute z-30 flex justify-center"
      style={{ top, left, right }}
    >
      <div
        role="status"
        data-testid="follow-banner"
        className="pointer-events-auto flex h-[46px] items-center gap-3 rounded-full bg-[var(--surface)] pr-1.5 pl-1.5 text-[13px] text-[var(--fg)]"
        style={{ border: `2px solid ${c}`, maxWidth: 540 }}
      >
        <span
          aria-hidden="true"
          className={`flex size-8 shrink-0 items-center justify-center overflow-hidden text-[11px] font-semibold ${agent ? "rounded-[8px]" : "rounded-full"}`}
          style={{ background: c, color: "var(--presence-fg)" }}
        >
          {agent ? (
            <Sparkles size={16} data-testid="follow-agent-avatar" />
          ) : peer.image ? (
            <img
              src={peer.image}
              alt=""
              referrerPolicy="no-referrer"
              className="size-full object-cover"
            />
          ) : (
            initials(peer.name)
          )}
        </span>
        <span className="min-w-0 truncate">
          {gone ? (
            <span className="font-semibold">{format(m.gone, { name: firstName(peer.name) })}</span>
          ) : (
            <>
              <span className="font-semibold">
                {agent
                  ? agent.behalf
                    ? format(messages.agent.followingAgent, {
                        name: peer.name,
                        behalf: firstName(agent.behalf),
                      })
                    : format(m.following, { name: peer.name })
                  : format(m.following, { name: firstName(peer.name) })}
              </span>
              {sees ? <span className="text-[var(--fg-muted)]"> · {sees}</span> : null}
            </>
          )}
        </span>
        <button
          type="button"
          data-testid="follow-stop"
          onClick={onStop}
          className="flex h-8 shrink-0 items-center gap-2 rounded-[var(--radius-sm)] border border-[var(--control-border)] px-3 text-[13px] hover:bg-[var(--surface-2)]"
        >
          {m.stopFollowing}
          <kbd className="rounded-[4px] bg-[var(--surface-2)] px-1.5 font-[family-name:var(--font-mono)] text-[10px] text-[var(--fg-muted)]">
            {m.escKey}
          </kbd>
        </button>
      </div>
    </div>
  );
}
