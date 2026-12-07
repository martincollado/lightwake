// SPDX-License-Identifier: AGPL-3.0-or-later
import type { CanvasApi, CanvasEvent } from "../src/api";
import type { SketchContent } from "../src/sketch/model";
import type {
  AskContext,
  CanvasView,
  LayoutMode,
  NewEdge,
  NewNode,
  NodeTags,
  Proposal,
  ShotData,
} from "../src/types";
import { buildExampleView } from "./exampleView";

const delay = (ms = 120) => new Promise((r) => setTimeout(r, ms));
let seq = 0;
const uid = (p: string) => `${p}-${++seq}`;

/** In-memory CanvasApi for the demo and for host-app development without a backend. */
export class FakeCanvasApi implements CanvasApi {
  private view: CanvasView = buildExampleView();
  private listeners = new Set<(e: CanvasEvent) => void>();
  private proposals = new Map<string, Proposal>();
  /** Log of calls, handy to watch batching in the browser console. */
  readonly calls: { method: string; args: unknown }[] = [];

  private log(method: string, args: unknown) {
    this.calls.push({ method, args });
    console.info(`[FakeCanvasApi] ${method}`, args);
  }

  async getCanvas(): Promise<CanvasView> {
    await delay(60);
    return structuredClone(this.view);
  }

  async placeNodes(nodes: NewNode[]): Promise<string[]> {
    this.log("placeNodes", nodes);
    await delay();
    const ids: string[] = [];
    for (const n of nodes) {
      const id = uid("node");
      ids.push(id);
      this.view.nodes.push({
        ...n,
        id,
        origin: n.origin ?? "manual",
        proposal: null,
      });
    }
    return ids;
  }

  async addEdges(edges: NewEdge[]): Promise<string[]> {
    this.log("addEdges", edges);
    await delay();
    const ids: string[] = [];
    for (const e of edges) {
      const id = uid("edge");
      ids.push(id);
      this.view.edges.push({
        id,
        source: e.source,
        target: e.target,
        kind: e.kind ?? "free",
        label: e.label ?? null,
        proposal: null,
      });
    }
    return ids;
  }

  async moveNodes(moves: { id: string; x: number; y: number }[]): Promise<void> {
    this.log("moveNodes", moves);
    for (const m of moves) {
      const n = this.view.nodes.find((x) => x.id === m.id);
      if (n) {
        n.x = m.x;
        n.y = m.y;
      }
    }
  }

  async saveSketch(id: string, content: SketchContent): Promise<void> {
    this.log("saveSketch", { id, strokes: content.strokes.length });
    await delay();
    const n = this.view.nodes.find((x) => x.id === id);
    if (n) n.content = { ...structuredClone(content) };
  }

  async removeNode(id: string): Promise<void> {
    this.log("removeNode", id);
    await delay();
    // Canvas only: the shot row (not modelled here) would stay untouched.
    this.view.nodes = this.view.nodes.filter((n) => n.id !== id);
    this.view.edges = this.view.edges.filter((e) => e.source !== id && e.target !== id);
  }

  async removeEdge(id: string): Promise<void> {
    this.log("removeEdge", id);
    await delay();
    this.view.edges = this.view.edges.filter((e) => e.id !== id);
  }

  async setTags(items: NodeTags[]): Promise<void> {
    this.log("setTags", items);
    await delay();
    for (const item of items) {
      const n = this.view.nodes.find((x) => x.id === item.id);
      if (n) n.tags = [...item.tags];
    }
  }

  async layout(mode: LayoutMode): Promise<void> {
    this.log("layout", mode);
    await delay();
    // The demo has no engine (the real one lives in the server): shots in a plain grid.
    this.view.nodes
      .filter((n) => n.kind === "shot")
      .forEach((n, i) => {
        n.x = (i % 4) * 260;
        n.y = Math.floor(i / 4) * 260;
      });
  }

  async ask(request: string, context: AskContext): Promise<Proposal> {
    this.log("ask", { request, context });
    await delay(700);
    const id = uid("proposal");
    const anchor =
      context.kind === "selection"
        ? this.view.nodes.find((n) => n.id === context.ids[0])
        : this.view.nodes.find((n) => n.kind === "shot");
    const x = (anchor?.x ?? 0) + 280;
    const y = (anchor?.y ?? 0) + 260;
    const anchorCode = (anchor?.data as ShotData | null)?.code ?? "1.1";
    this.view.nodes.push(
      {
        id: `${id}-shot`,
        kind: "shot",
        x,
        y,
        width: 220,
        height: 190,
        content: null,
        origin: "ai",
        proposal: id,
        data: {
          code: `${anchorCode}b`,
          what: "Plan B: the lighthouse from the lower path, tide pulling out",
          reality: "to_check",
          start_s: null,
          end_s: null,
          frame_asset: null,
          essential: false,
        },
      },
      {
        id: `${id}-note`,
        kind: "note",
        x,
        y: y + 250,
        width: 220,
        height: 90,
        content: "Ask the keeper whether the lighthouse path opens before dawn.",
        origin: "ai",
        proposal: id,
        data: null,
      },
    );
    if (anchor) {
      this.view.edges.push({
        id: `${id}-edge`,
        source: anchor.id,
        target: `${id}-shot`,
        kind: "alternative",
        label: "alternative",
        proposal: id,
      });
    }
    const proposal: Proposal = {
      id,
      summary: `About "${request}": I propose a plan B that does not depend on the upper path, and I leave ${anchorCode} as it is until checked.`,
      criteria: [
        "Light with a time: every exterior shot gets a window the sun engine can compute.",
        "The place before the frame: a frame without a real place stays 'to check'.",
      ],
      estimated_cost: 0.21,
      changes: [
        {
          op: "create_shot",
          data: { node: `${id}-shot` },
          why: `Alternative of ${anchorCode}, to check`,
          paid: false,
          title: `New shot ${anchorCode}b`,
        },
        {
          op: "create_note",
          data: { node: `${id}-note` },
          why: "A question to settle before shooting",
          paid: false,
          title: "Note on the path",
        },
        {
          op: "generate_frame",
          data: {},
          why: `Frame for ${anchorCode}b, approved separately`,
          paid: true,
          title: `Frame for ${anchorCode}b`,
          cost: 0.21,
        },
      ],
    };
    this.proposals.set(id, proposal);
    return structuredClone(proposal);
  }

  async acceptProposal(id: string, only?: number[]): Promise<void> {
    this.log("acceptProposal", { id, only });
    await delay();
    const p = this.proposals.get(id);
    if (!p) return;
    const keep = new Set(
      p.changes.flatMap((c, i) => (!c.paid && (only ? only.includes(i) : true) ? [i] : [])),
    );
    const keptNodes = new Set(
      [...keep]
        .map((i) => p.changes[i]?.data.node)
        .filter((n): n is string => typeof n === "string"),
    );
    this.view.nodes = this.view.nodes.flatMap((n) => {
      if (n.proposal !== id) return [n];
      return keptNodes.has(n.id) ? [{ ...n, proposal: null }] : [];
    });
    this.view.edges = this.view.edges.flatMap((e) => {
      if (e.proposal !== id) return [e];
      const ok = this.view.nodes.some((n) => n.id === e.target);
      return ok ? [{ ...e, proposal: null }] : [];
    });
    this.proposals.delete(id);
  }

  async discardProposal(id: string): Promise<void> {
    this.log("discardProposal", id);
    await delay();
    this.view.nodes = this.view.nodes.filter((n) => n.proposal !== id);
    this.view.edges = this.view.edges.filter((e) => e.proposal !== id);
    this.proposals.delete(id);
  }

  subscribe(onEvent: (event: CanvasEvent) => void): () => void {
    this.listeners.add(onEvent);
    return () => this.listeners.delete(onEvent);
  }
}
