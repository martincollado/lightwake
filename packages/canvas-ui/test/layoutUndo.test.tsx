// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { ProjectCanvas } from "../src/ProjectCanvas";
import type { CanvasView } from "../src/types";
import { shotNode } from "./helpers";

/** Opens a toolbar menu and picks an entry by its visible name. */
async function pick(menu: string, entry: string) {
  await userEvent.click(await screen.findByRole("button", { name: menu }));
  await userEvent.click(await screen.findByRole("menuitem", { name: entry }));
}

function makeApi(view: CanvasView, over: Partial<CanvasApi> = {}) {
  const nothing = async () => {};
  const api: CanvasApi = {
    getCanvas: async () => structuredClone(view),
    placeNodes: nothing,
    addEdges: nothing,
    moveNodes: nothing,
    removeNode: nothing,
    removeEdge: nothing,
    layout: nothing,
    ask: async () => ({ id: "p", summary: "", criteria: [], estimated_cost: null, changes: [] }),
    acceptProposal: nothing,
    discardProposal: nothing,
    subscribe: () => () => {},
    ...over,
  };
  return api;
}

const START: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: null },
  nodes: [
    shotNode({ id: "a", x: 10, y: 20, height: 200 }, { code: "1.1" }),
    shotNode({ id: "b", x: 30, y: 40, height: 190 }, { code: "1.2" }),
  ],
  edges: [],
};

describe("arrange and undo", () => {
  it("sends the mode, and «undo arrange» puts back the old positions and sizes", async () => {
    const view = structuredClone(START);
    const layout = vi.fn(async () => {
      // the server's layout: new places and the stored size
      view.nodes[0] = { ...view.nodes[0]!, x: 500, y: 500, height: 224 };
      view.nodes[1] = { ...view.nodes[1]!, x: 800, y: 500, height: 224 };
    });
    const moveNodes = vi.fn(async () => {});
    render(<ProjectCanvas api={makeApi(view, { layout, moveNodes })} locale="en" />);
    const undo = await screen.findByRole("button", { name: "Undo arrange" });
    expect((undo as HTMLButtonElement).disabled).toBe(true);

    await pick("Arrange", "Arrange in a compact grid");
    await waitFor(() => expect(layout).toHaveBeenCalledWith("grid", undefined));
    await waitFor(() => expect((undo as HTMLButtonElement).disabled).toBe(false));

    fireEvent.click(undo);
    await waitFor(() => expect(moveNodes).toHaveBeenCalledTimes(1));
    expect(moveNodes).toHaveBeenCalledWith([
      { id: "a", x: 10, y: 20, width: 220, height: 200 },
      { id: "b", x: 30, y: 40, width: 220, height: 190 },
    ]);
    await waitFor(() => expect((undo as HTMLButtonElement).disabled).toBe(true)); // one step
  });

  it("does not restore a node deleted after the layout", async () => {
    const view = structuredClone(START);
    const layout = vi.fn(async () => {});
    const moveNodes = vi.fn(async () => {});
    render(<ProjectCanvas api={makeApi(view, { layout, moveNodes })} locale="en" />);
    await pick("Arrange", "Arrange by time");
    const undo = screen.getByRole("button", { name: "Undo arrange" });
    await waitFor(() => expect((undo as HTMLButtonElement).disabled).toBe(false));
    view.nodes = view.nodes.filter((n) => n.id !== "b");
    fireEvent.click(undo);
    await waitFor(() => expect(moveNodes).toHaveBeenCalled());
    expect(moveNodes).toHaveBeenCalledWith([{ id: "a", x: 10, y: 20, width: 220, height: 200 }]);
  });

  it("arranging the selection is off until something is selected", async () => {
    render(<ProjectCanvas api={makeApi(structuredClone(START))} locale="en" />);
    await userEvent.click(await screen.findByRole("button", { name: "Arrange" }));
    const item = await screen.findByRole("menuitem", { name: "Arrange selection" });
    expect(item).toHaveAttribute("aria-disabled", "true");
  });

  it("says so when the layout fails, and keeps nothing to undo", async () => {
    const layout = vi.fn(async () => {
      throw new Error("500");
    });
    render(<ProjectCanvas api={makeApi(structuredClone(START), { layout })} locale="en" />);
    await pick("Arrange", "Arrange by sites");
    expect(await screen.findByRole("alert")).toHaveProperty(
      "textContent",
      "Could not arrange the board",
    );
    expect(
      (screen.getByRole("button", { name: "Undo arrange" }) as HTMLButtonElement).disabled,
    ).toBe(true);
  });
});
