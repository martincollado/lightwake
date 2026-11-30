// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { type CanvasHandle, ProjectCanvas, REFERENCE_DRAG_MIME } from "../src/ProjectCanvas";
import type { CanvasView } from "../src/types";

const VIEW: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: null },
  nodes: [],
  edges: [],
};

function api(over: Partial<CanvasApi> = {}): CanvasApi {
  const nothing = async () => {};
  return {
    getCanvas: async () => structuredClone(VIEW),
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
}

describe("references from the host's panel", () => {
  it("adding one asks the host to save it, then places an image node with its credit", async () => {
    const placeNodes = vi.fn(async () => {});
    const onDropReference = vi.fn(async () => ({ asset: "a1", caption: "Photo by Ana" }));
    let handle: CanvasHandle | null = null;
    render(
      <ProjectCanvas
        api={api({ placeNodes })}
        locale="en"
        onDropReference={onDropReference}
        onReady={(h) => {
          handle = h;
        }}
      />,
    );
    await waitFor(() => expect(handle).not.toBeNull());
    await handle!.addReference('{"provider":"wikimedia","id":"x"}');

    expect(onDropReference).toHaveBeenCalledWith('{"provider":"wikimedia","id":"x"}', {
      shotCode: null,
    });
    expect(placeNodes).toHaveBeenCalledWith([
      expect.objectContaining({ kind: "image", content: { asset: "a1", caption: "Photo by Ana" } }),
    ]);
  });

  it("places nothing when the host has nothing to place (refused or failed save)", async () => {
    const placeNodes = vi.fn(async () => {});
    let handle: CanvasHandle | null = null;
    render(
      <ProjectCanvas
        api={api({ placeNodes })}
        locale="en"
        onDropReference={async () => null}
        onReady={(h) => {
          handle = h;
        }}
      />,
    );
    await waitFor(() => expect(handle).not.toBeNull());
    await handle!.addReference("{}");
    expect(placeNodes).not.toHaveBeenCalled();
  });

  it("accepts a drag of its own type and drops it where the pointer is", async () => {
    const onDropReference = vi.fn(async () => ({ asset: "a1", caption: "" }));
    const { container } = render(
      <ProjectCanvas api={api()} locale="en" onDropReference={onDropReference} />,
    );
    const board = await waitFor(() => {
      const el = container.querySelector(".react-flow");
      if (!el) throw new Error("no board yet");
      return el;
    });
    const dataTransfer = {
      types: [REFERENCE_DRAG_MIME],
      getData: (type: string) => (type === REFERENCE_DRAG_MIME ? "payload" : ""),
      dropEffect: "none",
      files: [],
    };
    const over = fireEvent.dragOver(board, { dataTransfer });
    expect(over).toBe(false); // default prevented: the browser allows the drop
    fireEvent.drop(board, { dataTransfer, clientX: 10, clientY: 10 });
    await waitFor(() =>
      expect(onDropReference).toHaveBeenCalledWith("payload", { shotCode: null }),
    );
  });
});
