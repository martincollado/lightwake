// SPDX-License-Identifier: AGPL-3.0-or-later
// Undo and redo on the board: the toolbar buttons, ⌘Z / ⇧⌘Z / Ctrl+Y, and what reaches the server.
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { ProjectCanvas } from "../src/ProjectCanvas";
import type { CanvasView, NewEdge, NewNode, NodeBox } from "../src/types";
import { shotNode } from "./helpers";

/** Opens a toolbar menu and picks an entry by its visible name. */
async function pick(menu: string, entry: string) {
  await userEvent.click(await screen.findByRole("button", { name: menu }));
  await userEvent.click(await screen.findByRole("menuitem", { name: entry }));
}

/** A server in memory: writes change `view`, reads return a copy, new rows get fresh ids. */
function makeServer(start: CanvasView, over: Partial<CanvasApi> = {}) {
  const view = structuredClone(start);
  let seq = 0;
  const moveNodes = vi.fn(async (moves: NodeBox[]) => {
    for (const m of moves) {
      const n = view.nodes.find((x) => x.id === m.id);
      if (!n) throw new Error("404");
      Object.assign(n, { x: m.x, y: m.y }, m.width ? { width: m.width } : {});
      if (m.height) n.height = m.height;
    }
  });
  const api: CanvasApi = {
    getCanvas: async () => structuredClone(view),
    placeNodes: vi.fn(async (nodes: NewNode[]) =>
      nodes.map((n) => {
        const id = `new-${++seq}`;
        // the row's data comes back from the server, as the real view sends it
        const data = start.nodes.find((x) => x.ref && x.ref === n.ref)?.data ?? n.data;
        // the server nudges a card off another one
        view.nodes.push({ ...n, id, data, x: n.x + 7, origin: "manual", proposal: null });
        return id;
      }),
    ),
    addEdges: vi.fn(async (edges: NewEdge[]) =>
      edges.map((e) => {
        const id = `edge-${++seq}`;
        view.edges.push({
          id,
          source: e.source,
          target: e.target,
          kind: e.kind ?? "free",
          label: e.label ?? null,
          proposal: null,
        });
        return id;
      }),
    ),
    moveNodes,
    removeNode: vi.fn(async (id) => {
      view.nodes = view.nodes.filter((n) => n.id !== id);
      view.edges = view.edges.filter((e) => e.source !== id && e.target !== id);
    }),
    removeEdge: vi.fn(async (id) => {
      view.edges = view.edges.filter((e) => e.id !== id);
    }),
    layout: vi.fn(async () => {
      view.nodes = view.nodes.map((n, i) => ({ ...n, x: 500 + 300 * i, y: 500, height: 224 }));
    }),
    ask: async () => ({ id: "p", summary: "", criteria: [], estimated_cost: null, changes: [] }),
    acceptProposal: async () => {},
    discardProposal: async () => {},
    subscribe: () => () => {},
    ...over,
  };
  return { api, view, moveNodes };
}

const START: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: null },
  nodes: [
    shotNode({ id: "a", x: 10, y: 20, height: 200, ref: "shot-a" }, { code: "1.1" }),
    shotNode({ id: "b", x: 30, y: 40, height: 190, ref: "shot-b" }, { code: "1.2" }),
  ],
  edges: [{ id: "e1", source: "a", target: "b", kind: "sequence", label: null, proposal: null }],
};

const undoBtn = () => screen.getByRole("button", { name: "Undo" }) as HTMLButtonElement;
const redoBtn = () => screen.getByRole("button", { name: "Redo" }) as HTMLButtonElement;
const boxes = (v: CanvasView) => v.nodes.map((n) => [n.id, n.x, n.y, n.height]);

describe("undo and redo", () => {
  it("«Arrange» is one step: undo puts every box back, redo arranges again", async () => {
    const s = makeServer(START);
    render(<ProjectCanvas api={s.api} locale="en" />);
    await screen.findByRole("button", { name: "Undo" });
    expect(undoBtn().disabled).toBe(true);
    expect(redoBtn().disabled).toBe(true);

    await pick("Arrange", "Arrange in a compact grid");
    await waitFor(() => expect(undoBtn().disabled).toBe(false));
    expect(undoBtn().title).toMatch(/^Undo: arrange the board \((⌘Z|Ctrl\+Z)\)$/);
    const arranged = boxes(s.view);

    fireEvent.click(undoBtn());
    await waitFor(() => expect(redoBtn().disabled).toBe(false));
    expect(boxes(s.view)).toEqual([
      ["a", 10, 20, 200],
      ["b", 30, 40, 190],
    ]);
    expect(s.moveNodes).toHaveBeenCalledTimes(1); // one write for the whole board
    expect(undoBtn().disabled).toBe(true);

    fireEvent.click(redoBtn());
    await waitFor(() => expect(undoBtn().disabled).toBe(false));
    expect(boxes(s.view)).toEqual(arranged);
    expect(s.api.layout).toHaveBeenCalledTimes(1); // redo replays the boxes, not the engine
  });

  it("⌘Z and Ctrl+Y work on the board, but not while typing in a field", async () => {
    const s = makeServer(START);
    render(
      <>
        <input aria-label="Name" />
        <ProjectCanvas api={s.api} locale="en" />
      </>,
    );
    await pick("Arrange", "Arrange by time");
    await waitFor(() => expect(undoBtn().disabled).toBe(false));

    const field = screen.getByRole("textbox", { name: "Name" });
    fireEvent.keyDown(field, { key: "z", metaKey: true });
    await act(async () => {});
    expect(s.moveNodes).not.toHaveBeenCalled(); // the field keeps its own undo

    fireEvent.keyDown(window, { key: "z", metaKey: true });
    await waitFor(() => expect(s.view.nodes[0]?.x).toBe(10));
    fireEvent.keyDown(window, { key: "y", ctrlKey: true });
    await waitFor(() => expect(s.view.nodes[0]?.x).toBe(500));
    fireEvent.keyDown(window, { key: "z", ctrlKey: true });
    await waitFor(() => expect(s.view.nodes[0]?.x).toBe(10));
    fireEvent.keyDown(window, { key: "Z", metaKey: true, shiftKey: true });
    await waitFor(() => expect(s.view.nodes[0]?.x).toBe(500));
  });

  it("a removed card comes back where it was, with its edge, and redo removes it again", async () => {
    const s = makeServer(START);
    render(<ProjectCanvas api={s.api} locale="en" />);
    await screen.findByRole("button", { name: "Undo" });
    // select the card and delete it with the keyboard
    const card = document.querySelector('[data-id="a"]') as HTMLElement;
    fireEvent.click(card);
    fireEvent.keyDown(card, { key: "Backspace" });
    await waitFor(() => expect(s.view.nodes.map((n) => n.id)).toEqual(["b"]));
    await waitFor(() => expect(undoBtn().disabled).toBe(false));
    expect(undoBtn().title).toMatch(/^Undo: remove a node/);

    fireEvent.click(undoBtn());
    await waitFor(() => expect(s.view.nodes).toHaveLength(2));
    const back = s.view.nodes.find((n) => n.id !== "b");
    expect(s.api.placeNodes).toHaveBeenCalledWith([
      expect.objectContaining({ kind: "shot", ref: "shot-a", x: 10, y: 20 }),
    ]);
    expect([back?.x, back?.y]).toEqual([10, 20]); // put exactly back after the server's nudge
    await waitFor(() =>
      expect(s.view.edges).toEqual([expect.objectContaining({ source: back?.id, target: "b" })]),
    );

    // redo takes the card that came back (new id) off again
    await waitFor(() => expect(redoBtn().disabled).toBe(false));
    fireEvent.click(redoBtn());
    await waitFor(() => expect(s.view.nodes.map((n) => n.id)).toEqual(["b"]));
    expect(s.api.removeNode).toHaveBeenLastCalledWith(back?.id);
  });

  it("a write that fails says so and leaves the step where it was", async () => {
    let fail = true;
    const s = makeServer(START);
    const realMove = s.api.moveNodes;
    s.api.moveNodes = vi.fn(async (m: NodeBox[]) => {
      if (fail) throw new Error("500");
      await realMove(m);
    });
    render(<ProjectCanvas api={s.api} locale="en" />);
    await pick("Arrange", "Arrange by sites");
    await waitFor(() => expect(undoBtn().disabled).toBe(false));

    fireEvent.click(undoBtn());
    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "Could not undo. The board was reloaded; try again.",
    );
    expect(undoBtn().disabled).toBe(false); // still there to try again
    expect(redoBtn().disabled).toBe(true);

    fail = false;
    fireEvent.click(undoBtn());
    await waitFor(() => expect(s.view.nodes[0]?.x).toBe(10));
    await waitFor(() => expect(screen.queryByRole("alert")).toBeNull());
  });

  it("arranging the selection is off until something is selected", async () => {
    render(<ProjectCanvas api={makeServer(START).api} locale="en" />);
    await userEvent.click(await screen.findByRole("button", { name: "Arrange" }));
    const item = await screen.findByRole("menuitem", { name: "Arrange selection" });
    expect(item).toHaveAttribute("aria-disabled", "true");
  });

  it("says so when the layout fails, and keeps nothing to undo", async () => {
    const layout = vi.fn(async () => {
      throw new Error("500");
    });
    render(<ProjectCanvas api={makeServer(START, { layout }).api} locale="en" />);
    await pick("Arrange", "Arrange by sites");
    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "Could not arrange the board",
    );
    expect(undoBtn().disabled).toBe(true);
  });
});
