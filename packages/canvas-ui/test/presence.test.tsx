// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { ProjectCanvas } from "../src/ProjectCanvas";
import type { CanvasPeer, CanvasView } from "../src/types";
import { shotNode } from "./helpers";

function makeApi(view: () => CanvasView, over: Partial<CanvasApi> = {}) {
  const nothing = async () => {};
  const api: CanvasApi = {
    getCanvas: async () => structuredClone(view()),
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

const VIEW: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: { x: 0, y: 0, zoom: 1 } },
  nodes: [
    shotNode({ id: "a", x: 10, y: 20 }, { code: "1.1" }),
    shotNode({ id: "b", x: 300, y: 40 }, { code: "1.2" }),
    shotNode({ id: "c", x: 600, y: 40 }, { code: "1.3" }),
  ],
  edges: [],
};

const peer = (id: string, over: Partial<CanvasPeer> = {}): CanvasPeer => ({
  id,
  user: `user-${id}`,
  name: `Person ${id}`,
  image: null,
  color: 1,
  cursor: null,
  selection: [],
  viewport: null,
  ...over,
});

/** Reduced motion on or off for the test (jsdom has no matchMedia). */
function motion(on: boolean) {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: !on && q.includes("reduce"),
    media: q,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    onchange: null,
    dispatchEvent: () => false,
  }));
}

/** A mouse event d3 accepts in jsdom (its `view` must be the window object d3 sees). */
function mouse(target: EventTarget, type: string, x: number, y: number, button = 0) {
  const ev = new MouseEvent(type, {
    bubbles: true,
    cancelable: true,
    clientX: x,
    clientY: y,
    button,
    buttons: type === "mouseup" ? 0 : 1 << button,
  });
  Object.defineProperty(ev, "view", { value: window });
  act(() => {
    target.dispatchEvent(ev);
  });
}

const nodeEl = (id: string) => document.querySelector(`.react-flow__node[data-id="${id}"]`);

afterEach(() => vi.unstubAllGlobals());

describe("remote cursors", () => {
  it("draws a peer with a cursor, in its colour, counter-scaled; none for cursor null", async () => {
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        peers={[
          peer("p1", { name: "Ada Lovelace", color: 3, cursor: { x: 120, y: 80 } }),
          peer("p2", { cursor: null }),
        ]}
      />,
    );
    const cursor = await screen.findByTestId("remote-cursor");
    expect(screen.getAllByTestId("remote-cursor")).toHaveLength(1);
    expect(cursor).toHaveAttribute("data-peer", "p1");
    // the label carries the first name only, so the pill stays 20 px
    expect(within(cursor).getByText("Ada")).toBeInTheDocument();
    expect(within(cursor).getByLabelText("Ada Lovelace's cursor")).toBeInTheDocument();
    // wire index 3 is the fourth person colour, `--presence-4`
    expect(cursor.style.getPropertyValue("--peer-c")).toBe("var(--presence-4)");
    expect(cursor.style.pointerEvents).toBe("none");
    const label = within(cursor).getByText("Ada");
    expect(label.style.height).toBe("20px");
    expect(label.style.color).toBe("var(--presence-fg)");
  });

  it("hides a cursor that has not moved for 30 s and shows it again when it moves", async () => {
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    try {
      const api = makeApi(() => VIEW);
      const at = (x: number) => [peer("p1", { cursor: { x, y: 5 } })];
      const { rerender } = render(<ProjectCanvas api={api} locale="en" peers={at(10)} />);
      expect(await screen.findByTestId("remote-cursor")).toBeInTheDocument();
      await act(async () => {
        vi.advanceTimersByTime(31_000);
      });
      expect(screen.queryByTestId("remote-cursor")).toBeNull();
      rerender(<ProjectCanvas api={api} locale="en" peers={at(60)} />);
      expect(await screen.findByTestId("remote-cursor")).toBeInTheDocument();
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("remote selections", () => {
  it("rings exactly the selected nodes in the person colours, keeps the other classes, and names them", async () => {
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        highlightShots={["1.1"]}
        peers={[
          peer("p1", { name: "Iker Sanz", color: 2, selection: ["a", "b"] }),
          peer("p2", { color: 5, selection: ["b"] }),
        ]}
      />,
    );
    await waitFor(() => expect(nodeEl("a")).toHaveClass("rj-peer-selected"));
    expect(nodeEl("b")).toHaveClass("rj-peer-selected");
    expect(nodeEl("c")).not.toHaveClass("rj-peer-selected");
    expect(nodeEl("a")).toHaveClass("rj-highlight");
    const rings = (el: Element | null) =>
      (el as HTMLElement).style.getPropertyValue("--rj-peer-rings");
    expect(rings(nodeEl("a"))).toBe("0 0 0 2px var(--presence-3)");
    expect(rings(nodeEl("b"))).toBe("0 0 0 2px var(--presence-3), 0 0 0 4px var(--presence-6)");
    expect((nodeEl("a") as HTMLElement).style.width).toBe("220px");
    // a label with the first name sits outside each selected node, one per person and node
    await waitFor(() => expect(screen.getAllByTestId("peer-selection-label")).toHaveLength(3));
    const labels = screen.getAllByTestId("peer-selection-label");
    expect(labels.filter((l) => l.textContent === "Iker")).toHaveLength(2);
  });
});

describe("a node somebody drags", () => {
  const moving = { id: "a", x: 500, y: 300, fromX: 10, fromY: 20 };

  it("leaves a dashed hole at the origin, a chip «Nora mueve 1.1», and the card at its new place", async () => {
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        peers={[peer("p1", { name: "Nora Vidal", color: 3, selection: ["a"], moving })]}
      />,
    );
    const chip = await screen.findByTestId("peer-move-chip");
    expect(chip).toHaveTextContent("Nora moves 1.1");
    const ghost = screen.getByTestId("peer-move-ghost");
    expect(ghost.style.left).toBe("10px");
    expect(ghost.style.top).toBe("20px");
    expect(ghost.style.borderStyle).toBe("dashed");
    // the card itself is drawn at the held place, in their colour; no second name label for it
    await waitFor(() => expect(nodeEl("a")).toHaveClass("rj-peer-moving"));
    expect((nodeEl("a") as HTMLElement).style.transform).toContain("translate(500px, 300px)");
    expect(screen.queryByTestId("peer-selection-label")).toBeNull();
  });
});

describe("minimap", () => {
  it("shows each person's view as a dashed rectangle in their colour", async () => {
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        peers={[peer("p1", { color: 4, viewport: { x: -200, y: -100, zoom: 0.5 } })]}
      />,
    );
    const rect = await screen.findByTestId("minimap-peer-view");
    expect(rect.getAttribute("stroke")).toBe("var(--presence-5)");
    expect(rect.getAttribute("stroke-dasharray")).toBeTruthy();
    expect(Number(rect.getAttribute("x"))).toBe(400);
  });
});

describe("glide of nodes moved by others", () => {
  it("adds rj-glide to a remotely moved node and drops it later; not on first load", async () => {
    motion(true);
    const view = structuredClone(VIEW);
    let notify: (() => void) | undefined;
    const api = makeApi(() => view, {
      subscribe: (cb) => {
        notify = () => cb({ type: "canvas_changed" } as never);
        return () => {};
      },
    });
    render(<ProjectCanvas api={api} locale="en" />);
    await waitFor(() => expect(nodeEl("a")).toBeTruthy());
    expect(document.querySelector(".rj-glide")).toBeNull();

    view.nodes[0] = { ...view.nodes[0]!, x: 400, y: 400 };
    act(() => notify?.());
    await waitFor(() => expect(nodeEl("a")).toHaveClass("rj-glide"));
    expect(nodeEl("b")).not.toHaveClass("rj-glide");
    await waitFor(() => expect(nodeEl("a")).not.toHaveClass("rj-glide"), { timeout: 1500 });
  });

  it("does not glide a node with a pending local move, nor under reduced motion", async () => {
    motion(true);
    const view = structuredClone(VIEW);
    let notify: (() => void) | undefined;
    const moveNodes = vi.fn(async () => {});
    const api = makeApi(() => view, {
      moveNodes,
      subscribe: (cb) => {
        notify = () => cb({ type: "canvas_changed" } as never);
        return () => {};
      },
    });
    const { unmount } = render(<ProjectCanvas api={api} locale="en" moveDebounceMs={60_000} />);
    await waitFor(() => expect(nodeEl("a")).toBeTruthy());
    // move node a with the keyboard: the move stays pending (long debounce)
    const a = nodeEl("a") as HTMLElement;
    const before = a.style.transform;
    fireEvent.click(a);
    await waitFor(() => expect(a).toHaveClass("selected"));
    fireEvent.keyDown(a, { key: "ArrowRight", shiftKey: true });
    await waitFor(() => expect((nodeEl("a") as HTMLElement).style.transform).not.toBe(before));
    view.nodes[0] = { ...view.nodes[0]!, x: 900, y: 900 };
    view.nodes[1] = { ...view.nodes[1]!, x: 900, y: 100 };
    act(() => notify?.());
    await waitFor(() => expect(nodeEl("b")).toHaveClass("rj-glide"));
    // the other node glides; ours (dragged, move still pending) does not
    expect(nodeEl("a")).not.toHaveClass("rj-glide");
    expect(moveNodes).not.toHaveBeenCalled();
    unmount();

    motion(false);
    render(<ProjectCanvas api={api} locale="en" />);
    await waitFor(() => expect(nodeEl("b")).toBeTruthy());
    view.nodes[1] = { ...view.nodes[1]!, x: 50, y: 500 };
    act(() => notify?.());
    await new Promise((r) => setTimeout(r, 100));
    expect(document.querySelector(".rj-glide")).toBeNull();
  });
});

describe("following", () => {
  const transform = () =>
    (document.querySelector(".react-flow__viewport") as HTMLElement | null)?.style.transform;
  const ada = (x: number) =>
    peer("p1", { user: "ada", name: "Ada Lovelace", color: 1, viewport: { x, y: 5, zoom: 0.5 } });

  it("applies the followed person's view, tracks it, and frames the window in their colour", async () => {
    motion(true);
    const api = makeApi(() => VIEW);
    const { rerender } = render(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[ada(-100)]}
        followingUser="ada"
      />,
    );
    await waitFor(() => expect(transform()).toContain("translate(-100px, 5px) scale(0.5)"));
    const banner = await screen.findByTestId("follow-banner");
    expect(banner).toHaveTextContent("Following Ada");
    expect(banner).toHaveTextContent("sees the board at 50 %");
    expect(screen.getByTestId("follow-frame").style.border).toContain("var(--presence-2)");
    expect(screen.getByRole("button", { name: /Stop following/ })).toHaveTextContent("Esc");
    rerender(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[ada(-250)]}
        followingUser="ada"
      />,
    );
    await waitFor(() => expect(transform()).toContain("translate(-250px, 5px) scale(0.5)"));
  });

  it("follows the person, not the socket: a reconnect with a new peer id keeps following", async () => {
    motion(true);
    const api = makeApi(() => VIEW);
    const { rerender } = render(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[ada(-100)]}
        followingUser="ada"
      />,
    );
    await screen.findByTestId("follow-banner");
    const again = { ...ada(-120), id: "p1-new" };
    rerender(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[again]}
        followingUser="ada"
      />,
    );
    await waitFor(() => expect(transform()).toContain("translate(-120px, 5px)"));
    expect(screen.getByTestId("follow-banner")).toHaveTextContent("Following Ada");
  });

  it("Esc and the button both stop following", async () => {
    motion(true);
    const onFollowChange = vi.fn();
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        defaultMinimap={false}
        peers={[ada(0)]}
        followingUser="ada"
        onFollowChange={onFollowChange}
      />,
    );
    await screen.findByTestId("follow-banner");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onFollowChange).toHaveBeenLastCalledWith(null);
    onFollowChange.mockClear();
    await userEvent.click(screen.getByTestId("follow-stop"));
    expect(onFollowChange).toHaveBeenCalledWith(null);
  });

  it("stops when the person pans the view by hand", async () => {
    motion(true);
    const onFollowChange = vi.fn();
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        defaultMinimap={false}
        peers={[ada(0)]}
        followingUser="ada"
        onFollowChange={onFollowChange}
      />,
    );
    await screen.findByTestId("follow-banner");
    const pane = document.querySelector(".react-flow__pane") as HTMLElement;
    mouse(pane, "mousedown", 100, 100, 1);
    mouse(document, "mousemove", 140, 130, 1);
    mouse(document, "mouseup", 140, 130, 1);
    await waitFor(() => expect(onFollowChange).toHaveBeenCalledWith(null));
  });

  it("says «Ada has left» when they disconnect and lets go on its own after 5 s", async () => {
    motion(true);
    const onFollowChange = vi.fn();
    const api = makeApi(() => VIEW);
    const { rerender } = render(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[ada(0)]}
        followingUser="ada"
        onFollowChange={onFollowChange}
      />,
    );
    await screen.findByTestId("follow-banner");
    vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
    try {
      rerender(
        <ProjectCanvas
          api={api}
          locale="en"
          defaultMinimap={false}
          peers={[]}
          followingUser="ada"
          onFollowChange={onFollowChange}
        />,
      );
      expect(screen.getByTestId("follow-banner")).toHaveTextContent("Ada has left");
      expect(onFollowChange).not.toHaveBeenCalled();
      await act(async () => {
        vi.advanceTimersByTime(5100);
      });
      expect(onFollowChange).toHaveBeenCalledWith(null);
    } finally {
      vi.useRealTimers();
    }
  });
});

describe("onPresence", () => {
  it("sends the cursor on pointer move, null on leave, and the selection when it changes", async () => {
    const onPresence = vi.fn();
    render(<ProjectCanvas api={makeApi(() => VIEW)} locale="en" onPresence={onPresence} />);
    await waitFor(() => expect(nodeEl("a")).toBeTruthy());
    const area = document.querySelector(".react-flow")?.parentElement as HTMLElement;
    fireEvent.pointerMove(area, { clientX: 10, clientY: 20 });
    expect(onPresence).toHaveBeenCalledWith({
      cursor: expect.objectContaining({ x: expect.any(Number) }),
    });
    fireEvent.pointerLeave(area);
    expect(onPresence).toHaveBeenLastCalledWith({ cursor: null });

    onPresence.mockClear();
    fireEvent.click(nodeEl("a") as HTMLElement);
    await waitFor(() => expect(onPresence).toHaveBeenCalledWith({ selection: ["a"] }));
  });
});

describe("the first view", () => {
  it("goes out as soon as the board has settled, before anybody pans, so the person can be followed", async () => {
    const onPresence = vi.fn();
    render(<ProjectCanvas api={makeApi(() => VIEW)} locale="en" onPresence={onPresence} />);
    await waitFor(() => expect(nodeEl("a")).toBeTruthy());
    await waitFor(() =>
      expect(onPresence).toHaveBeenCalledWith({
        viewport: { x: expect.any(Number), y: expect.any(Number), zoom: expect.any(Number) },
        part: null,
      }),
    );
  });
});

describe("a card somebody let go", () => {
  const moving = { id: "a", x: 500, y: 300, fromX: 10, fromY: 20 };

  it("stays where they held it until its stored position arrives, then follows the data", async () => {
    const view = structuredClone(VIEW);
    let notify: (() => void) | undefined;
    const api = makeApi(() => view, {
      subscribe: (cb) => {
        notify = () => cb({ type: "canvas_changed" } as never);
        return () => {};
      },
    });
    const { rerender } = render(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[peer("p1", { moving })]}
      />,
    );
    await screen.findByTestId("peer-move-ghost");
    rerender(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[peer("p1", { moving: null })]}
      />,
    );
    // let go, nothing stored yet: no ghost any more, but the card does not jump back to its origin
    await waitFor(() => expect(screen.queryByTestId("peer-move-ghost")).toBeNull());
    expect((nodeEl("a") as HTMLElement).style.transform).toContain("translate(500px, 300px)");
    expect(nodeEl("a")).toHaveClass("rj-peer-moving");
    // the saved position arrives: the card is where the data says, with nothing held
    view.nodes[0] = { ...view.nodes[0]!, x: 500, y: 300 };
    act(() => notify?.());
    await waitFor(() => expect(nodeEl("a")).not.toHaveClass("rj-peer-moving"));
    expect((nodeEl("a") as HTMLElement).style.transform).toContain("translate(500px, 300px)");
  });

  it("gives up after a moment if the move never arrives", async () => {
    const api = makeApi(() => VIEW);
    const { rerender } = render(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[peer("p1", { moving })]}
      />,
    );
    await screen.findByTestId("peer-move-ghost");
    rerender(
      <ProjectCanvas
        api={api}
        locale="en"
        defaultMinimap={false}
        peers={[peer("p1", { moving: null })]}
      />,
    );
    await waitFor(() => expect(nodeEl("a")).not.toHaveClass("rj-peer-moving"), { timeout: 3000 });
    expect((nodeEl("a") as HTMLElement).style.transform).toContain("translate(10px, 20px)");
  });
});
