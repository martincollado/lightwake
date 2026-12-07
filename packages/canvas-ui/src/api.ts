// SPDX-License-Identifier: AGPL-3.0-or-later
import type { SketchChange, SketchContent } from "./sketch/model";
import type {
  AskContext,
  CanvasView,
  FromSentenceResult,
  LayoutMode,
  LayoutWithin,
  NewEdge,
  NewNode,
  NodeBox,
  NodeTags,
  Proposal,
  SentenceStep,
} from "./types";

export type CanvasEvent =
  | { type: "canvas_changed" }
  | { type: "proposal_ready"; proposal: Proposal }
  | { type: "proposal_closed"; id: string };

/**
 * Injected data layer. The component never calls `fetch`: the host app implements
 * this against its REST API and SSE stream.
 */
export interface CanvasApi {
  getCanvas(name?: string): Promise<CanvasView>;
  /**
   * Places nodes. Resolves with the ids of the new nodes, in the order sent: undo and redo need them
   * to tie a node placed back to the steps that name it (a host that gives none gets no undo of it).
   */
  placeNodes(nodes: NewNode[]): Promise<string[] | void>;
  /** Adds edges; resolves with their ids, in the order sent (as `placeNodes`). */
  addEdges(edges: NewEdge[]): Promise<string[] | void>;
  /** Called with debounced, batched position updates. */
  moveNodes(moves: NodeBox[]): Promise<void>;
  /** Removes the node from the canvas only. It never deletes the domain row. */
  removeNode(id: string): Promise<void>;
  /** Removes the edge only. Nodes and domain rows are untouched. */
  removeEdge(id: string): Promise<void>;
  /**
   * Saves the strokes of a sketch node (the whole drawing; the server validates it and tells the
   * other viewers). Optional: without it the canvas shows sketches but does not offer to draw.
   */
  saveSketch?(id: string, content: SketchContent): Promise<void>;
  /**
   * Merges what one editor changed into the drawing as stored now and returns the stored drawing
   * (the server keeps what others drew meanwhile). Preferred over `saveSketch` when present.
   */
  mergeSketch?(id: string, change: SketchChange): Promise<unknown>;
  /**
   * The server arranges the board (one engine for API, MCP and web). `ids`: the nodes of
   * mode=selection; `within`: the order inside each group of mode=kinds or mode=tags.
   */
  layout(mode: LayoutMode, ids?: string[], within?: LayoutWithin): Promise<void>;
  /**
   * Sets the exact tags of each node (idempotent). Optional: without it the canvas shows tags but
   * does not offer «Etiquetar».
   */
  setTags?(items: NodeTags[]): Promise<void>;
  ask(request: string, context: AskContext): Promise<Proposal>;
  /**
   * E25. One sentence for an empty project: the host sends it to the Writer and streams its steps;
   * the whole structure comes back as ONE pending proposal. Optional: without it the empty
   * canvas shows no sentence box.
   */
  fromSentence?(
    sentence: string,
    handlers: { onStep: (step: SentenceStep) => void },
  ): Promise<FromSentenceResult>;
  /** `only` = indexes into `proposal.changes` to apply. Omitted = all unpaid ones. */
  acceptProposal(id: string, only?: number[]): Promise<void>;
  discardProposal(id: string): Promise<void>;
  /** Subscribe to server events (SSE). Returns an unsubscribe function. */
  subscribe(onEvent: (event: CanvasEvent) => void): () => void;
}
