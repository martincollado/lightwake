// SPDX-License-Identifier: AGPL-3.0-or-later
// Undo and redo of the board (⌘Z / ⇧⌘Z). Pure: the stacks hold data, never closures, and every
// step is applied through the same `CanvasApi` the board writes with, so what an undo puts back is
// stored on the server like any other change. Only what the person did here is recorded (drags,
// «Arrange», placing and removing nodes and edges): others' and agents' changes are never undone.
import type { CanvasApi } from "./api";
import type { CanvasEdge, CanvasNode, CanvasView, EdgeKind, NewNode, NodeBox } from "./types";

/** A node as it was, enough to place it back (its original id ties it to other steps). */
export interface NodeSpec {
  id: string;
  node: NewNode;
}
/** An edge as it was. */
export interface EdgeSpec {
  id: string;
  source: string;
  target: string;
  kind: EdgeKind;
  label: string | null;
}

export type HistoryOp =
  /** Puts nodes where they were (and at the size they had, when given). */
  | { kind: "boxes"; boxes: NodeBox[] }
  /** Places nodes and edges back (only those not on the board any more). */
  | { kind: "place"; nodes: NodeSpec[]; edges: EdgeSpec[] }
  /** Takes nodes and edges off the board (never a domain row). */
  | { kind: "remove"; nodes: string[]; edges: string[] };

/** What a step was, for the tooltip («Deshacer: mover 3 nodos»). */
export type HistoryAction = "move" | "arrange" | "add" | "remove" | "connect" | "disconnect";

export interface HistoryEntry {
  action: HistoryAction;
  /** How many nodes (or edges) the step touched. */
  count: number;
  undo: HistoryOp;
  redo: HistoryOp;
}

/** At least 50 steps per page visit (asked for); a few more cost nothing. */
export const HISTORY_LIMIT = 100;

export interface History {
  push(entry: HistoryEntry): void;
  /** The step an undo would take back, without taking it. */
  peekUndo(): HistoryEntry | undefined;
  peekRedo(): HistoryEntry | undefined;
  /** The undo of the top step was stored: it moves to the redo stack. */
  commitUndo(): void;
  commitRedo(): void;
  /** The id a node or edge has now (a node placed back gets a new one from the server). */
  resolve(id: string): string;
  /** `old` (or what it resolves to) now lives on as `now`. */
  alias(old: string, now: string): void;
  sizes(): { undo: number; redo: number };
  clear(): void;
}

export function createHistory(limit = HISTORY_LIMIT): History {
  let undo: HistoryEntry[] = [];
  let redo: HistoryEntry[] = [];
  const aliases = new Map<string, string>();
  const resolve = (id: string) => {
    let cur = id;
    for (let i = 0; i < 1000 && aliases.has(cur); i++) cur = aliases.get(cur) as string;
    return cur;
  };
  return {
    push(entry) {
      undo.push(entry);
      if (undo.length > limit) undo = undo.slice(undo.length - limit);
      redo = []; // a new step forks the timeline
    },
    peekUndo: () => undo[undo.length - 1],
    peekRedo: () => redo[redo.length - 1],
    commitUndo() {
      const e = undo.pop();
      if (e) redo.push(e);
    },
    commitRedo() {
      const e = redo.pop();
      if (e) undo.push(e);
    },
    resolve,
    alias(old, now) {
      const cur = resolve(old);
      if (cur !== now) aliases.set(cur, now);
    },
    sizes: () => ({ undo: undo.length, redo: redo.length }),
    clear() {
      undo = [];
      redo = [];
      aliases.clear();
    },
  };
}

// ── Building steps ──────────────────────────────────────────────────────────

/** What placing `n` again needs: its kind, box, content and, for a domain card, its row. */
export function specOf(n: CanvasNode): NodeSpec {
  return {
    id: n.id,
    node: {
      kind: n.kind,
      x: n.x,
      y: n.y,
      width: n.width,
      height: n.height,
      content: n.storedContent !== undefined ? n.storedContent : n.content,
      data: null,
      ...(n.ref ? { ref: n.ref } : {}),
    },
  };
}
export function edgeSpecOf(e: CanvasEdge): EdgeSpec {
  return { id: e.id, source: e.source, target: e.target, kind: e.kind, label: e.label };
}

/** Boxes that changed between two readings of the same nodes (ids present in both). */
export function changedBoxes(
  before: readonly NodeBox[],
  after: readonly NodeBox[],
): { before: NodeBox[]; after: NodeBox[] } {
  const was = new Map(before.map((b) => [b.id, b]));
  const out = { before: [] as NodeBox[], after: [] as NodeBox[] };
  for (const a of after) {
    const b = was.get(a.id);
    if (!b) continue;
    const moved =
      Math.abs(a.x - b.x) > 0.5 ||
      Math.abs(a.y - b.y) > 0.5 ||
      (a.width !== undefined && b.width !== undefined && Math.abs(a.width - b.width) > 0.5) ||
      (a.height !== undefined && b.height !== undefined && Math.abs(a.height - b.height) > 0.5);
    if (moved) {
      out.before.push(b);
      out.after.push(a);
    }
  }
  return out;
}

/** A move (a drag of one or many nodes, or «Arrange»): one step, or none when nothing moved. */
export function moveEntry(
  action: "move" | "arrange",
  before: readonly NodeBox[],
  after: readonly NodeBox[],
): HistoryEntry | null {
  const d = changedBoxes(before, after);
  if (d.after.length === 0) return null;
  return {
    action,
    count: d.after.length,
    undo: { kind: "boxes", boxes: d.before },
    redo: { kind: "boxes", boxes: d.after },
  };
}

/** Nodes and edges that were added (read from the board after the write). */
export function addedEntry(
  view: CanvasView,
  nodeIds: readonly string[],
  edgeIds: readonly string[],
): HistoryEntry | null {
  const nodes = view.nodes.filter((n) => nodeIds.includes(n.id) && !n.proposal).map(specOf);
  const edges = view.edges.filter((e) => edgeIds.includes(e.id) && !e.proposal).map(edgeSpecOf);
  if (nodes.length === 0 && edges.length === 0) return null;
  return {
    action: nodes.length > 0 ? "add" : "connect",
    count: nodes.length || edges.length,
    undo: { kind: "remove", nodes: nodes.map((n) => n.id), edges: edges.map((e) => e.id) },
    redo: { kind: "place", nodes, edges },
  };
}

/**
 * Nodes (and the edges that go with them, which the server drops with the node) or edges about to
 * be removed: read from the board BEFORE the write, so the step can put them back.
 */
export function removedEntry(
  view: CanvasView,
  nodeIds: readonly string[],
  edgeIds: readonly string[] = [],
): HistoryEntry | null {
  const gone = new Set(nodeIds);
  const nodes = view.nodes.filter((n) => gone.has(n.id) && !n.proposal).map(specOf);
  const edges = view.edges
    .filter(
      (e) => !e.proposal && (edgeIds.includes(e.id) || gone.has(e.source) || gone.has(e.target)),
    )
    .map(edgeSpecOf);
  if (nodes.length === 0 && edges.length === 0) return null;
  return {
    action: nodes.length > 0 ? "remove" : "disconnect",
    count: nodes.length || edges.length,
    undo: { kind: "place", nodes, edges },
    redo: { kind: "remove", nodes: nodes.map((n) => n.id), edges: edges.map((e) => e.id) },
  };
}

/**
 * The nodes of a "place" side as they are on the board now (`current`, read just before the paired
 * "remove" side runs): a note's text typed after it was added comes back with it on the next step.
 * Nodes not on the board keep the spec they had.
 */
export function refreshPlace(
  op: HistoryOp,
  history: Pick<History, "resolve">,
  current: CanvasView,
): HistoryOp {
  if (op.kind !== "place") return op;
  const byId = new Map(current.nodes.map((n) => [n.id, n]));
  const nodes = op.nodes.map((spec) => {
    const now = byId.get(history.resolve(spec.id));
    return now && !now.proposal ? { id: spec.id, node: specOf(now).node } : spec;
  });
  const edgesById = new Map(current.edges.map((e) => [e.id, e]));
  const edges = op.edges.map((spec) => {
    const now = edgesById.get(history.resolve(spec.id));
    return now ? { ...spec, kind: now.kind, label: now.label } : spec;
  });
  return { kind: "place", nodes, edges };
}

// ── Applying steps ──────────────────────────────────────────────────────────

/** The host's place/connect did not say which ids it created: the step cannot be tied back. */
export class HistoryIdsMissing extends Error {}

/**
 * Applies one side of a step against the board as stored now (`current`, read just before), so it
 * is idempotent: what is already gone is not removed again, what is already back is not placed
 * twice, and a node someone else removed meanwhile is skipped. Throws on the first failed write;
 * the caller leaves the stacks as they were (a retry picks up where this stopped).
 */
export async function applyOp(
  op: HistoryOp,
  api: Pick<CanvasApi, "moveNodes" | "placeNodes" | "removeNode" | "addEdges" | "removeEdge">,
  history: Pick<History, "resolve" | "alias">,
  current: CanvasView,
): Promise<void> {
  const nodesNow = new Set(current.nodes.map((n) => n.id));
  const edgesNow = new Set(current.edges.map((e) => e.id));
  const r = (id: string) => history.resolve(id);

  if (op.kind === "boxes") {
    const moves = op.boxes.map((b) => ({ ...b, id: r(b.id) })).filter((b) => nodesNow.has(b.id));
    if (moves.length > 0) await api.moveNodes(moves);
    return;
  }

  if (op.kind === "remove") {
    const nodes = op.nodes.map(r).filter((id) => nodesNow.has(id));
    const dropping = new Set(nodes);
    // an edge of a node being removed goes with it on the server
    const edges = op.edges
      .map(r)
      .filter((id) => edgesNow.has(id))
      .filter((id) => {
        const e = current.edges.find((x) => x.id === id);
        return !e || (!dropping.has(e.source) && !dropping.has(e.target));
      });
    for (const id of edges) await api.removeEdge(id);
    for (const id of nodes) await api.removeNode(id);
    return;
  }

  // place: nodes first (they get new ids), then the edges between what is on the board
  const missing = op.nodes.filter((n) => !nodesNow.has(r(n.id)));
  if (missing.length > 0) {
    const ids = await api.placeNodes(missing.map((n) => n.node));
    if (!Array.isArray(ids) || ids.length !== missing.length) throw new HistoryIdsMissing();
    missing.forEach((n, i) => {
      history.alias(n.id, ids[i] as string);
      nodesNow.add(ids[i] as string);
    });
    // the server nudges a card off another one: put each exactly where it was
    await api.moveNodes(
      missing.map((n, i) => ({
        id: ids[i] as string,
        x: n.node.x,
        y: n.node.y,
        width: n.node.width,
        height: n.node.height,
      })),
    );
  }
  const edges = op.edges.filter(
    (e) => !edgesNow.has(r(e.id)) && nodesNow.has(r(e.source)) && nodesNow.has(r(e.target)),
  );
  if (edges.length > 0) {
    const ids = await api.addEdges(
      edges.map((e) => ({
        source: r(e.source),
        target: r(e.target),
        kind: e.kind,
        label: e.label,
      })),
    );
    if (!Array.isArray(ids) || ids.length !== edges.length) throw new HistoryIdsMissing();
    edges.forEach((e, i) => history.alias(e.id, ids[i] as string));
  }
}
