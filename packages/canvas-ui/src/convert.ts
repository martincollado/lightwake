// SPDX-License-Identifier: AGPL-3.0-or-later
import { chooseSides, handleId } from "./edges/geometry";
import type { RjEdge } from "./edges/ShotEdge";
import { groupKeyOf } from "./history";
import type { RjNode } from "./nodes/shell";
import type { CanvasEdge, CanvasNode } from "./types";

const PINNED_HEIGHT = new Set(["part", "group", "heading", "view", "image", "shot", "sketch"]);

export function toRfNode(
  n: CanvasNode,
  pending?: { x: number; y: number },
  /** The sketch being drawn on: not draggable, so React Flow drops its `nopan` and fingers can pan over it. */
  editing = false,
): RjNode {
  const backdrop = n.kind === "part" || groupKeyOf(n) !== null;
  return {
    id: n.id,
    type: n.kind,
    position: { x: pending?.x ?? n.x, y: pending?.y ?? n.y },
    data: { node: n },
    // Frames sit behind the cards they contain.
    zIndex: n.kind === "part" || n.kind === "group" ? -1 : undefined,
    // The stored box is what the layout reserved, so cards render AT it: width always; height
    // pinned for the cards whose text is clamped (shots, images) and for frames and views, and a
    // floor (minHeight) for the rest, whose text the layout estimated generously. A card that
    // grew with its text or caption would cover its neighbour.
    style: {
      width: n.width,
      ...(PINNED_HEIGHT.has(n.kind) ? { height: n.height } : { minHeight: n.height }),
    },
    // Ghost nodes cannot be dragged or connected until accepted.
    // Part frames and the frames of «Arrange by kind / by tags» are backdrops: not selectable or
    // draggable, so React Flow lets pointer events through to the pane (a marquee over a frame
    // selects its cards instead of moving the frame alone).
    selectable: !backdrop,
    draggable: !editing && n.proposal == null && !backdrop,
    connectable: n.proposal == null,
    deletable: n.proposal == null,
  };
}

export interface EdgeContext {
  nodes: Map<string, CanvasNode>;
  /** Pixel offset per edge id for parallel edges (see `parallelOffsets`). */
  offsets: Record<string, number>;
  /** Ids of the selected nodes (focus mode). */
  selectedNodeIds: ReadonlySet<string>;
}

const FALLBACK_BOX = { x: 0, y: 0, width: 220, height: 190 };

export function toRfEdge(e: CanvasEdge, ctx: EdgeContext): RjEdge {
  const src = ctx.nodes.get(e.source);
  const tgt = ctx.nodes.get(e.target);
  const sides = chooseSides(src ?? FALLBACK_BOX, tgt ?? FALLBACK_BOX);
  const hasSelection = ctx.selectedNodeIds.size > 0;
  const touches = ctx.selectedNodeIds.has(e.source) || ctx.selectedNodeIds.has(e.target);
  return {
    id: e.id,
    type: "rj",
    source: e.source,
    target: e.target,
    sourceHandle: handleId(sides.source),
    targetHandle: handleId(sides.target),
    selectable: true,
    deletable: false,
    data: {
      kind: e.kind,
      proposal: e.proposal,
      note: e.label,
      offset: ctx.offsets[e.id] ?? 0,
      focused: hasSelection && touches,
      dimmed: hasSelection && !touches,
    },
  };
}
