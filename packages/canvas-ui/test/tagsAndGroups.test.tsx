// SPDX-License-Identifier: AGPL-3.0-or-later
// «Etiquetar» (T) and «Arrange by node type / by tags»: what reaches the server, and that both are
// one undo step each (an arrange also takes back the group frames it created).
import { fireEvent, within as inside, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { applyOp, arrangeEntry, createHistory, specOf, tagEntry } from "../src/history";
import { ProjectCanvas } from "../src/ProjectCanvas";
import { boardTags, normalizeTag, tagState } from "../src/TagBar";
import type { CanvasNode, CanvasView, NewNode, NodeBox, NodeTags } from "../src/types";
import { shotNode } from "./helpers";

const frame = (id: string, key: string, over: Partial<CanvasNode> = {}): CanvasNode => ({
  ...shotNode({ id, x: 0, y: 0, width: 400, height: 600 }),
  kind: "group",
  content: { group: key },
  data: null,
  ...over,
});

/** A server in memory, like the real one for what these tests need. */
function makeServer(start: CanvasView, over: Partial<CanvasApi> = {}) {
  const view = structuredClone(start);
  let seq = 0;
  const api: CanvasApi = {
    getCanvas: async () => structuredClone(view),
    placeNodes: vi.fn(async (nodes: NewNode[]) =>
      nodes.map((n) => {
        const id = `new-${++seq}`;
        view.nodes.push({ ...n, id, origin: "manual", proposal: null });
        return id;
      }),
    ),
    addEdges: vi.fn(async () => []),
    moveNodes: vi.fn(async (moves: NodeBox[]) => {
      for (const m of moves) {
        const n = view.nodes.find((x) => x.id === m.id);
        if (n) Object.assign(n, { x: m.x, y: m.y });
      }
    }),
    removeNode: vi.fn(async (id: string) => {
      view.nodes = view.nodes.filter((n) => n.id !== id);
    }),
    removeEdge: vi.fn(async () => {}),
    setTags: vi.fn(async (items: NodeTags[]) => {
      for (const t of items) {
        const n = view.nodes.find((x) => x.id === t.id);
        if (n) n.tags = [...t.tags];
      }
    }),
    // «by tags»: one frame per first tag (and one for the untagged), cards moved into columns
    layout: vi.fn(async (mode) => {
      view.nodes = view.nodes.filter((n) => n.kind !== "group");
      if (mode !== "tags") return;
      const keys = [
        ...new Set(view.nodes.map((n) => (n.tags?.[0] ? `tag:${n.tags[0]}` : "untagged"))),
      ];
      keys.forEach((k, i) => {
        view.nodes.push(frame(`f-${++seq}`, k, { x: i * 500 }));
      });
      view.nodes.forEach((n, i) => {
        if (n.kind !== "group") Object.assign(n, { x: 1000 + i * 300, y: 900 });
      });
    }),
    ask: async () => ({ id: "p", summary: "", criteria: [], estimated_cost: null, changes: [] }),
    acceptProposal: async () => {},
    discardProposal: async () => {},
    subscribe: () => () => {},
    ...over,
  };
  return { api, view };
}

const START: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: null },
  nodes: [
    shotNode({ id: "a", x: 10, y: 20, ref: "shot-a", tags: ["niebla"] }, { code: "1.1" }),
    shotNode({ id: "b", x: 300, y: 20, ref: "shot-b" }, { code: "1.2" }),
    shotNode({ id: "c", x: 600, y: 20, ref: "shot-c" }, { code: "1.3" }),
  ],
  edges: [],
};

const undoBtn = () => screen.getByRole("button", { name: "Undo" }) as HTMLButtonElement;
const redoBtn = () => screen.getByRole("button", { name: "Redo" }) as HTMLButtonElement;

describe("tag helpers", () => {
  it("normalizes like the server and reads the state of a tag on the selection", () => {
    expect(normalizeTag("  Luz   DE  tarde ")).toBe("luz de tarde");
    expect(normalizeTag("x".repeat(60))).toHaveLength(40);
    const sel = [
      { id: "a", tags: ["niebla", "mar"] },
      { id: "b", tags: ["mar"] },
    ];
    expect(tagState(sel, "mar")).toBe(true);
    expect(tagState(sel, "niebla")).toBe("mixed");
    expect(tagState(sel, "sol")).toBe(false);
    expect(boardTags([{ tags: ["b", "a"] }, { tags: ["a"] }, {}])).toEqual(["a", "b"]);
  });

  it("a removed card comes back with its tags", () => {
    expect(specOf(START.nodes[0] as CanvasNode).node.tags).toEqual(["niebla"]);
    expect(specOf(START.nodes[1] as CanvasNode).node.tags).toBeUndefined();
  });
});

describe("arrange and tag steps", () => {
  it("an arrange step drops the frames it created on undo and puts back the ones it dropped", async () => {
    const before: CanvasView = {
      ...START,
      nodes: [...START.nodes, frame("old", "kind:shot")],
    };
    const after: CanvasView = {
      ...START,
      nodes: [
        { ...(START.nodes[0] as CanvasNode), x: 999 },
        START.nodes[1] as CanvasNode,
        START.nodes[2] as CanvasNode,
        frame("f1", "tag:niebla"),
        // a card someone else placed meanwhile is not the arrange's to take back
        { ...shotNode({ id: "agent" }), kind: "note", content: "x", data: null },
      ],
    };
    const entry = arrangeEntry(before, after);
    expect(entry?.action).toBe("arrange");
    expect(entry?.count).toBe(1);
    expect(entry?.undo.kind).toBe("steps");

    const s = makeServer(after);
    const history = createHistory();
    await applyOp(entry?.undo as never, s.api, history, await s.api.getCanvas());
    expect(s.view.nodes.map((n) => n.id).sort()).toEqual(["a", "agent", "b", "c", "new-1"]);
    expect(s.view.nodes.find((n) => n.id === "new-1")?.content).toEqual({ group: "kind:shot" });
    expect(s.view.nodes.find((n) => n.id === "a")?.x).toBe(10);

    await applyOp(entry?.redo as never, s.api, history, await s.api.getCanvas());
    const keys = s.view.nodes.filter((n) => n.kind === "group").map((n) => n.content);
    expect(keys).toEqual([{ group: "tag:niebla" }]); // the old frame went again, the new came back
    expect(s.view.nodes.find((n) => n.id === "a")?.x).toBe(999);
  });

  it("a tag step sets the exact tags back and forth", async () => {
    const entry = tagEntry(
      [
        { id: "a", tags: ["niebla"] },
        { id: "b", tags: [] },
      ],
      [
        { id: "a", tags: ["niebla"] },
        { id: "b", tags: ["niebla"] },
      ],
    );
    expect(entry?.count).toBe(1);
    const s = makeServer(START);
    const history = createHistory();
    await applyOp(entry?.redo as never, s.api, history, await s.api.getCanvas());
    expect(s.view.nodes.find((n) => n.id === "b")?.tags).toEqual(["niebla"]);
    await applyOp(entry?.undo as never, s.api, history, await s.api.getCanvas());
    expect(s.view.nodes.find((n) => n.id === "b")?.tags).toEqual([]);
    expect(tagEntry([{ id: "a", tags: ["x"] }], [{ id: "a", tags: ["x"] }])).toBeNull();
  });
});

describe("on the board", () => {
  it("«Arrange by tags» sends the order inside, says what came out, and ⌘Z leaves no frame", async () => {
    const s = makeServer(START);
    render(<ProjectCanvas api={s.api} locale="en" />);
    await userEvent.click(await screen.findByRole("button", { name: "Arrange" }));
    await userEvent.click(await screen.findByRole("menuitemradio", { name: "As they are" }));
    // the menu stays open: the arrange is the next click
    await userEvent.click(await screen.findByRole("menuitem", { name: /Arrange by tags/ }));
    await waitFor(() => expect(s.api.layout).toHaveBeenCalledWith("tags", undefined, "as_is"));
    expect(await screen.findByTestId("arranged-note")).toHaveTextContent(
      /Arranged by tags: 2 groups, 3 nodes/,
    );
    expect(await screen.findAllByTestId("group-frame")).toHaveLength(2);
    await waitFor(() => expect(undoBtn().disabled).toBe(false));

    fireEvent.click(undoBtn());
    await waitFor(() => expect(redoBtn().disabled).toBe(false));
    expect(s.view.nodes.filter((n) => n.kind === "group")).toHaveLength(0);
    expect(s.view.nodes.find((n) => n.id === "a")).toMatchObject({ x: 10, y: 20 });

    fireEvent.click(redoBtn());
    await waitFor(() => expect(undoBtn().disabled).toBe(false));
    expect(s.view.nodes.filter((n) => n.kind === "group")).toHaveLength(2);
    expect(s.api.layout).toHaveBeenCalledTimes(1); // redo replays, not the engine
  });

  it("T opens «Tag» on the selection; a new tag is one undo step", async () => {
    const s = makeServer(START);
    const { container } = render(<ProjectCanvas api={s.api} locale="en" />);
    await screen.findAllByTestId("tag-chips");
    // select the three shots
    const cards = container.querySelectorAll(".react-flow__node");
    expect(cards).toHaveLength(3);
    // React Flow adds to the selection while its multi-select key is held
    fireEvent.keyDown(document, { key: "Control" });
    fireEvent.keyDown(document, { key: "Meta" });
    for (const el of cards) fireEvent.click(el);
    fireEvent.keyUp(document, { key: "Control" });
    fireEvent.keyUp(document, { key: "Meta" });
    await screen.findByTestId("batch-bar");

    fireEvent.keyDown(window, { key: "t" });
    const pop = await screen.findByRole("dialog", { name: "Tag the selection" });
    // «niebla» is on one of the three: mixed
    expect(inside(pop).getByRole("checkbox", { name: /^niebla/ })).toHaveAttribute(
      "aria-checked",
      "mixed",
    );
    await userEvent.type(inside(pop).getByRole("textbox", { name: "Tag" }), "Amanecer{Enter}");
    await waitFor(() => expect(s.api.setTags).toHaveBeenCalledTimes(1));
    expect(s.view.nodes.map((n) => n.tags ?? [])).toEqual([
      ["niebla", "amanecer"],
      ["amanecer"],
      ["amanecer"],
    ]);
    await waitFor(() => expect(undoBtn().title).toMatch(/^Undo: tag 3 nodes/));

    // clicking a mixed tag gives it to all
    await userEvent.click(inside(pop).getByRole("checkbox", { name: /^niebla/ }));
    await waitFor(() => expect(s.api.setTags).toHaveBeenCalledTimes(2));
    expect(s.view.nodes.every((n) => n.tags?.includes("niebla"))).toBe(true);

    fireEvent.keyDown(inside(pop).getByRole("textbox", { name: "Tag" }), { key: "Escape" });
    await waitFor(() =>
      expect(screen.queryByRole("dialog", { name: "Tag the selection" })).toBeNull(),
    );

    fireEvent.click(undoBtn());
    await waitFor(() => expect(s.api.setTags).toHaveBeenCalledTimes(3));
    expect(s.view.nodes.map((n) => n.tags ?? [])).toEqual([
      ["niebla", "amanecer"],
      ["amanecer"],
      ["amanecer"],
    ]);
  });

  it("two tags given in a row, before the board reloads, are both kept", async () => {
    let slow = Promise.resolve();
    const s = makeServer(START);
    const store = s.api.setTags as (items: NodeTags[]) => Promise<void>;
    s.api.setTags = vi.fn(async (items: NodeTags[]) => {
      slow = new Promise((r) => setTimeout(r, 40));
      await slow;
      await store(items);
    });
    const { container } = render(<ProjectCanvas api={s.api} locale="en" />);
    await screen.findAllByTestId("tag-chips");
    fireEvent.click(container.querySelectorAll(".react-flow__node")[1] as Element);
    fireEvent.keyDown(window, { key: "t" });
    const pop = await screen.findByRole("dialog", { name: "Tag the selection" });
    expect(inside(pop).getByText(/add to the node/)).toBeTruthy();
    const field = inside(pop).getByRole("textbox", { name: "Tag" });
    fireEvent.change(field, { target: { value: "uno" } });
    fireEvent.keyDown(field, { key: "Enter" });
    fireEvent.change(field, { target: { value: "dos" } });
    fireEvent.keyDown(field, { key: "Enter" });
    await waitFor(() => expect(s.api.setTags).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(s.view.nodes.find((n) => n.id === "b")?.tags).toEqual(["uno", "dos"]),
    );
    // and the second undo step only takes «dos» back
    await waitFor(() => expect(undoBtn().disabled).toBe(false));
    fireEvent.click(undoBtn());
    await waitFor(() => expect(s.api.setTags).toHaveBeenCalledTimes(3));
    await waitFor(() => expect(s.view.nodes.find((n) => n.id === "b")?.tags).toEqual(["uno"]));
  });
});
