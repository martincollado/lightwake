// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { ProjectCanvas } from "../src/ProjectCanvas";
import type { CanvasView } from "../src/types";
import { shotNode } from "./helpers";

const nothing = async () => {};
const api = (view: CanvasView): CanvasApi => ({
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
});
const VIEW: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: { x: 0, y: 0, zoom: 1 } },
  nodes: [shotNode({ id: "a", x: 10, y: 20 }, { code: "1.1" })],
  edges: [],
};

const refNode = (kind: "location" | "permit" | "note", over: Record<string, unknown> = {}) =>
  ({
    id: `n-${kind}`,
    kind,
    x: 300,
    y: 40,
    width: 200,
    height: 90,
    content: null,
    origin: "manual",
    proposal: null,
    data: null,
    ...over,
  }) as CanvasView["nodes"][number];

describe("comment tool on reference cards", () => {
  const view = (...nodes: CanvasView["nodes"]): CanvasView => ({ ...VIEW, nodes });

  it("anchors a click on a place to its row (kind and id), not to the spot", async () => {
    const onAt = vi.fn();
    render(
      <ProjectCanvas
        api={api(
          view(
            refNode("location", {
              ref: "loc-1",
              content: { name: "Faro de invierno" },
              data: { name: "Faro de invierno" },
            }),
          ),
        )}
        locale="es"
        commentMode
        onCommentAt={onAt}
      />,
    );
    fireEvent.click(await screen.findByText("Faro de invierno"));
    expect(onAt).toHaveBeenCalledTimes(1);
    expect(onAt).toHaveBeenCalledWith({
      kind: "node",
      type: "location",
      ref: "loc-1",
      label: "Faro de invierno",
    });
  });

  it("anchors a click on a permit to its row", async () => {
    const onAt = vi.fn();
    render(
      <ProjectCanvas
        api={api(
          view(
            refNode("permit", {
              ref: "per-1",
              content: { title: "Ayuntamiento" },
              data: { title: "Ayuntamiento", status: "not_requested" },
            }),
          ),
        )}
        locale="es"
        commentMode
        onCommentAt={onAt}
      />,
    );
    fireEvent.click(await screen.findByText("Ayuntamiento"));
    expect(onAt).toHaveBeenCalledWith({
      kind: "node",
      type: "permit",
      ref: "per-1",
      label: "Ayuntamiento",
    });
  });

  it("does nothing on a free note (it has no row) and nothing without the tool on", async () => {
    const onAt = vi.fn();
    const { rerender } = render(
      <ProjectCanvas
        api={api(view(refNode("note", { content: "una nota libre" })))}
        locale="es"
        commentMode
        onCommentAt={onAt}
      />,
    );
    fireEvent.click(await screen.findByText("una nota libre"));
    expect(onAt).not.toHaveBeenCalled();
    rerender(
      <ProjectCanvas
        api={api(view(refNode("note", { content: "una nota libre" })))}
        locale="es"
        onCommentAt={onAt}
      />,
    );
    fireEvent.click(screen.getByText("una nota libre"));
    expect(onAt).not.toHaveBeenCalled();
  });
});

describe("thread window", () => {
  it("is drawn inside the canvas, anchored, when the host passes one", async () => {
    render(
      <ProjectCanvas
        api={api(VIEW)}
        locale="es"
        threadWindow={{
          anchor: { kind: "shot", code: "1.1" },
          label: "Hilo",
          children: <p>contenido del hilo</p>,
        }}
      />,
    );
    expect(await screen.findByText("contenido del hilo")).toBeTruthy();
    expect(screen.getByTestId("anchored-window").getAttribute("aria-label")).toBe("Hilo");
  });
});

describe("comment tool", () => {
  it("has no comment button without a host that handles comments", async () => {
    render(<ProjectCanvas api={api(VIEW)} locale="es" />);
    await screen.findByLabelText("Mover el lienzo");
    expect(screen.queryByLabelText("Comentar (C)")).toBeNull();
  });

  it("shows the tool pressed while the mode is on and toggles it from the button", async () => {
    const onMode = vi.fn();
    render(
      <ProjectCanvas
        api={api(VIEW)}
        locale="es"
        commentMode
        onCommentModeChange={onMode}
        onCommentAt={() => {}}
      />,
    );
    const button = await screen.findByLabelText("Comentar (C)");
    expect(button).toHaveAttribute("aria-pressed", "true");
    fireEvent.click(button);
    expect(onMode).toHaveBeenLastCalledWith(false);
  });

  it("toggles with the C key, but not while typing", async () => {
    const onMode = vi.fn();
    render(<ProjectCanvas api={api(VIEW)} locale="en" onCommentModeChange={onMode} />);
    await screen.findByLabelText("Comment (C)");
    fireEvent.keyDown(document.body, { key: "c" });
    expect(onMode).toHaveBeenLastCalledWith(true);
    onMode.mockClear();
    const field = document.createElement("textarea");
    document.body.appendChild(field);
    fireEvent.keyDown(field, { key: "c" });
    fireEvent.keyDown(document.body, { key: "c", metaKey: true });
    expect(onMode).not.toHaveBeenCalled();
  });
});
