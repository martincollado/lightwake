// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it, vi } from "vitest";
import {
  addedEntry,
  applyOp,
  createHistory,
  HISTORY_LIMIT,
  HistoryIdsMissing,
  moveEntry,
  refreshPlace,
  removedEntry,
  specOf,
} from "../src/history";
import type { CanvasView } from "../src/types";
import { shotNode } from "./helpers";

const VIEW: CanvasView = {
  canvas: { id: "c", name: "Ideas", viewport: null },
  nodes: [
    shotNode({ id: "a", x: 0, y: 0, ref: "row-a" }),
    shotNode({ id: "b", x: 300, y: 0, ref: "row-b" }),
    { ...shotNode({ id: "g", x: 0, y: 400 }), kind: "note", content: "hi", data: null },
  ],
  edges: [
    { id: "e1", source: "a", target: "b", kind: "sequence", label: null, proposal: null },
    { id: "e2", source: "b", target: "g", kind: "free", label: null, proposal: null },
  ],
};

const move = (n: number) => moveEntry("move", [{ id: "a", x: 0, y: 0 }], [{ id: "a", x: n, y: 0 }]);

describe("the stacks", () => {
  it("keeps at least 50 steps and drops the oldest past the limit", () => {
    const h = createHistory();
    expect(HISTORY_LIMIT).toBeGreaterThanOrEqual(50);
    for (let i = 1; i <= HISTORY_LIMIT + 5; i++) h.push(move(i) as never);
    expect(h.sizes().undo).toBe(HISTORY_LIMIT);
    for (let i = 0; i < HISTORY_LIMIT; i++) h.commitUndo();
    expect(h.sizes()).toEqual({ undo: 0, redo: HISTORY_LIMIT });
    // the oldest kept is step 6
    expect(h.peekRedo()?.redo).toEqual({ kind: "boxes", boxes: [{ id: "a", x: 6, y: 0 }] });
  });

  it("undo moves a step to redo and back; a new step clears redo", () => {
    const h = createHistory();
    h.push(move(1) as never);
    h.push(move(2) as never);
    h.commitUndo();
    expect(h.sizes()).toEqual({ undo: 1, redo: 1 });
    h.commitRedo();
    expect(h.sizes()).toEqual({ undo: 2, redo: 0 });
    h.commitUndo();
    h.push(move(3) as never);
    expect(h.sizes()).toEqual({ undo: 2, redo: 0 });
  });

  it("follows a node through each new id it gets", () => {
    const h = createHistory();
    h.alias("a", "a2");
    h.alias("a", "a3"); // placed back again: the chain goes on from what `a` is now
    expect(h.resolve("a")).toBe("a3");
    expect(h.resolve("a2")).toBe("a3");
    expect(h.resolve("x")).toBe("x");
  });
});

describe("building steps", () => {
  it("a drag that did not move anything is no step", () => {
    expect(moveEntry("move", [{ id: "a", x: 1, y: 1 }], [{ id: "a", x: 1, y: 1 }])).toBeNull();
  });

  it("a drag of several cards is one step with only the cards that moved", () => {
    const e = moveEntry(
      "move",
      [
        { id: "a", x: 0, y: 0 },
        { id: "b", x: 10, y: 0 },
      ],
      [
        { id: "a", x: 50, y: 0 },
        { id: "b", x: 10, y: 0 },
      ],
    );
    expect(e).toMatchObject({ action: "move", count: 1 });
    expect(e?.undo).toEqual({ kind: "boxes", boxes: [{ id: "a", x: 0, y: 0 }] });
  });

  it("removing a node keeps it and every edge that goes with it", () => {
    const e = removedEntry(VIEW, ["b"]);
    expect(e?.count).toBe(1);
    expect(e?.undo).toMatchObject({
      kind: "place",
      nodes: [{ id: "b", node: { kind: "shot", ref: "row-b", x: 300, y: 0 } }],
      edges: [{ id: "e1" }, { id: "e2" }],
    });
    expect(e?.redo).toEqual({ kind: "remove", nodes: ["b"], edges: ["e1", "e2"] });
  });

  it("an added edge alone is a «connect» step", () => {
    expect(addedEntry(VIEW, [], ["e1"])).toMatchObject({ action: "connect", count: 1 });
  });
});

function fakeApi(view: CanvasView) {
  const v = structuredClone(view);
  let n = 0;
  return {
    view: v,
    moveNodes: vi.fn(async () => {}),
    placeNodes: vi.fn(async (nodes: unknown[]) => nodes.map(() => `p${++n}`)),
    removeNode: vi.fn(async () => {}),
    addEdges: vi.fn(async (edges: unknown[]) => edges.map(() => `q${++n}`)),
    removeEdge: vi.fn(async () => {}),
  };
}

describe("what goes back", () => {
  it("places back the content as the host stores it, not what the card paints", () => {
    const stored = { text: "hi", assets: ["photo-1"] };
    const note = { ...VIEW.nodes[2], storedContent: stored } as CanvasView["nodes"][number];
    expect(specOf(note).node.content).toEqual(stored);
    expect(specOf(VIEW.nodes[2] as CanvasView["nodes"][number]).node.content).toBe("hi");
  });

  it("a note added empty and typed into comes back with its text after undo and redo", () => {
    const empty = { ...VIEW, nodes: [{ ...(VIEW.nodes[2] as object), content: "" }] } as CanvasView;
    const added = addedEntry(empty, ["g"], []);
    if (!added || added.redo.kind !== "place") throw new Error("expected a place step");
    expect(added.redo.nodes[0]?.node.content).toBe("");
    const h = createHistory();
    // the board as it is when ⌘Z removes the note: the text was typed since
    const typed = {
      ...VIEW,
      nodes: [{ ...(VIEW.nodes[2] as object), content: "typed" }],
    } as CanvasView;
    const fresh = refreshPlace(added.redo, h, typed);
    if (fresh.kind !== "place") throw new Error("expected a place step");
    expect(fresh.nodes[0]).toEqual({
      id: "g",
      node: expect.objectContaining({ content: "typed" }),
    });
  });

  it("keeps the old spec of a node that is not on the board", () => {
    const added = addedEntry(VIEW, ["g"], []);
    if (!added) throw new Error("expected a step");
    const h = createHistory();
    expect(refreshPlace(added.redo, h, { ...VIEW, nodes: [] })).toEqual(added.redo);
  });
});

describe("applying steps", () => {
  it("boxes skip a node someone else removed meanwhile", async () => {
    const api = fakeApi(VIEW);
    const now = { ...VIEW, nodes: VIEW.nodes.filter((x) => x.id !== "b") };
    await applyOp(
      {
        kind: "boxes",
        boxes: [
          { id: "a", x: 1, y: 2 },
          { id: "b", x: 3, y: 4 },
        ],
      },
      api,
      createHistory(),
      now,
    );
    expect(api.moveNodes).toHaveBeenCalledWith([{ id: "a", x: 1, y: 2 }]);
  });

  it("placing back ties the new ids so later steps reach the node", async () => {
    const api = fakeApi(VIEW);
    const h = createHistory();
    const e = removedEntry(VIEW, ["b"]);
    const without: CanvasView = {
      ...VIEW,
      nodes: VIEW.nodes.filter((x) => x.id !== "b"),
      edges: [],
    };
    await applyOp(e?.undo as never, api, h, without);
    expect(h.resolve("b")).toBe("p1");
    // exact box after the server's free-spot nudge
    expect(api.moveNodes).toHaveBeenCalledWith([
      { id: "p1", x: 300, y: 0, width: 220, height: 190 },
    ]);
    expect(api.addEdges).toHaveBeenCalledWith([
      { source: "a", target: "p1", kind: "sequence", label: null },
      { source: "p1", target: "g", kind: "free", label: null },
    ]);
    expect(h.resolve("e1")).toBe("q2");

    // redo (remove again) acts on the new ids; the edges go with the node, not one by one
    const back: CanvasView = {
      ...VIEW,
      nodes: [...without.nodes, { ...VIEW.nodes[1]!, id: "p1" }],
      edges: [
        { id: "q2", source: "a", target: "p1", kind: "sequence", label: null, proposal: null },
      ],
    };
    await applyOp(e?.redo as never, api, h, back);
    expect(api.removeNode).toHaveBeenCalledWith("p1");
    expect(api.removeEdge).not.toHaveBeenCalled();
  });

  it("is idempotent: what is already back is not placed twice", async () => {
    const api = fakeApi(VIEW);
    await applyOp(removedEntry(VIEW, ["b"])?.undo as never, api, createHistory(), VIEW);
    expect(api.placeNodes).not.toHaveBeenCalled();
    expect(api.addEdges).not.toHaveBeenCalled();
  });

  it("refuses to go on when the host does not say which ids it created", async () => {
    const api = { ...fakeApi(VIEW), placeNodes: vi.fn(async () => undefined) };
    const without = { ...VIEW, nodes: VIEW.nodes.filter((x) => x.id !== "b"), edges: [] };
    await expect(
      applyOp(removedEntry(VIEW, ["b"])?.undo as never, api, createHistory(), without),
    ).rejects.toBeInstanceOf(HistoryIdsMissing);
  });
});
