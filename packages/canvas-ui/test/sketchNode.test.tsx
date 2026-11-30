// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, fireEvent, render, screen } from "@testing-library/react";
import { type ReactNode, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CanvasUiContext, type CanvasUiContextValue } from "../src/context";
import { defaultMessages } from "../src/i18n";
import { SAVE_DEBOUNCE_MS, SketchBody } from "../src/nodes/SketchNode";
import type { SketchContent } from "../src/sketch/model";
import { forgetPen } from "../src/sketch/pen";
import type { CanvasNode } from "../src/types";

const stored: SketchContent = {
  v: 1,
  h: 750,
  title: "Pier",
  strokes: [{ c: "info", w: 6, p: [100, 100, 50, 400, 120, 50] }],
};

const sketchNode = (content: unknown = stored): CanvasNode => ({
  id: "s1",
  kind: "sketch",
  x: 0,
  y: 0,
  width: 360,
  height: 298,
  content: content as CanvasNode["content"],
  origin: "manual",
  proposal: null,
  data: null,
});

interface HarnessProps {
  node?: CanvasNode;
  save?: (id: string, c: SketchContent) => Promise<void>;
  canDraw?: boolean;
  startEditing?: boolean;
  selected?: boolean;
  onEdit?: (id: string | null) => void;
}

function Harness({
  node = sketchNode(),
  save,
  canDraw = true,
  startEditing = false,
  selected = false,
  onEdit,
}: HarnessProps): ReactNode {
  const [editing, setEditing] = useState<string | null>(startEditing ? node.id : null);
  const value: CanvasUiContextValue = {
    locale: "en",
    messages: defaultMessages("en"),
    compact: false,
    tool: "select",
    getAssetUrl: (id) => id,
    editingSketch: editing,
    onEditSketch: (id) => {
      onEdit?.(id);
      setEditing(id);
    },
    onSaveSketch: save,
    canDrawSketch: canDraw,
  };
  return (
    <CanvasUiContext.Provider value={value}>
      <SketchBody node={node} selected={selected} />
    </CanvasUiContext.Provider>
  );
}

let rectSpy: ReturnType<typeof vi.spyOn>;
beforeEach(() => {
  forgetPen();
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  // A 1000 x 750 surface at the origin: client pixels are sketch units.
  rectSpy = vi
    .spyOn(Element.prototype, "getBoundingClientRect")
    .mockReturnValue({ left: 0, top: 0, width: 1000, height: 750 } as DOMRect);
});
afterEach(() => {
  rectSpy.mockRestore();
  vi.useRealTimers();
});

const surface = () => screen.getByTestId("sketch-surface");
const livePaths = () => surface().querySelectorAll("path:not([data-testid])");
const ptr = (type: string, x: number, y: number, extra: Record<string, unknown> = {}) => ({
  pointerType: type,
  pointerId: type === "touch" ? 2 : 1,
  clientX: x,
  clientY: y,
  pressure: 0.5,
  buttons: 1,
  ...extra,
});

/** A pen stroke along the given points, with a pressure per point. */
function penStroke(points: [number, number, number][]) {
  const [first, ...rest] = points as [[number, number, number], ...[number, number, number][]];
  fireEvent.pointerDown(surface(), ptr("pen", first[0], first[1], { pressure: first[2] }));
  for (const [x, y, p] of rest) {
    fireEvent.pointerMove(surface(), ptr("pen", x, y, { pressure: p }));
  }
  const last = points[points.length - 1] as [number, number, number];
  fireEvent.pointerUp(surface(), ptr("pen", last[0], last[1], { buttons: 0 }));
}

describe("viewing a sketch", () => {
  it("paints the stored strokes on paper, with its title", () => {
    render(<Harness />);
    expect(screen.getByTestId("sketch-node")).toHaveTextContent("Sketch · Pier");
    expect(screen.getByRole("img", { name: "Pier" }).querySelectorAll("path")).toHaveLength(1);
  });

  it("shows an empty page for content it does not know", () => {
    render(<Harness node={sketchNode(null)} />);
    expect(screen.getByText("Empty sketch")).toBeInTheDocument();
  });

  it("offers Draw only on a selected sketch where drawing is allowed (not on phones)", () => {
    const { unmount } = render(<Harness selected canDraw={false} save={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Draw" })).toBeNull();
    unmount();
    const onEdit = vi.fn();
    render(<Harness selected save={vi.fn()} onEdit={onEdit} />);
    fireEvent.click(screen.getByRole("button", { name: "Draw" }));
    expect(onEdit).toHaveBeenCalledWith("s1");
    expect(screen.getByRole("toolbar", { name: "Drawing tools" })).toBeInTheDocument();
  });

  it("never opens the editor when the host cannot save", () => {
    render(<Harness startEditing />);
    expect(screen.queryByTestId("sketch-surface")).toBeNull();
  });
});

describe("drawing", () => {
  it("a pen stroke keeps its pressure, is saved once after the debounce, with every stroke", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    penStroke([
      [200, 300, 0.2],
      [260, 320, 0.8],
      [330, 350, 0.9],
    ]);
    penStroke([
      [200, 500, 0.5],
      [300, 520, 0.5],
    ]);
    expect(livePaths()).toHaveLength(3); // the stored one and the two new ones
    expect(save).not.toHaveBeenCalled(); // nothing is sent while the person draws
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    expect(save).toHaveBeenCalledTimes(1);
    const [id, content] = save.mock.calls[0] as [string, SketchContent];
    expect(id).toBe("s1");
    expect(content.strokes).toHaveLength(3);
    const drawn = content.strokes[1] as SketchContent["strokes"][number];
    expect(drawn.c).toBe("fg");
    expect(drawn.p).toEqual([200, 300, 20, 260, 320, 80, 330, 350, 90]);
  });

  it("uses the coalesced samples of a fast stroke", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    fireEvent.pointerDown(surface(), ptr("pen", 100, 400, { pressure: 0.5 }));
    const move = new PointerEvent("pointermove", {
      bubbles: true,
      ...ptr("pen", 160, 400),
    });
    (move as unknown as { getCoalescedEvents: () => unknown[] }).getCoalescedEvents = () => [
      ptr("pen", 120, 400),
      ptr("pen", 140, 400),
      ptr("pen", 160, 400),
    ];
    fireEvent(surface(), move);
    fireEvent.pointerUp(surface(), ptr("pen", 160, 400, { buttons: 0 }));
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const content = save.mock.calls[0]?.[1] as SketchContent;
    expect(content.strokes[1]?.p).toHaveLength(12); // the press plus three coalesced samples
  });

  it("palm rejection: once a pen was seen, touch does not draw; before that, a finger does", () => {
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    fireEvent.pointerDown(surface(), ptr("touch", 500, 500));
    fireEvent.pointerMove(surface(), ptr("touch", 560, 520));
    fireEvent.pointerUp(surface(), ptr("touch", 560, 520, { buttons: 0 }));
    expect(livePaths()).toHaveLength(2); // finger-only device: it drew
    penStroke([
      [100, 600, 0.5],
      [180, 620, 0.5],
    ]);
    expect(livePaths()).toHaveLength(3);
    fireEvent.pointerDown(surface(), ptr("touch", 500, 100));
    fireEvent.pointerMove(surface(), ptr("touch", 560, 120));
    fireEvent.pointerUp(surface(), ptr("touch", 560, 120, { buttons: 0 }));
    expect(livePaths()).toHaveLength(3); // the pen is around: the touch left the drawing alone
  });

  it("a mouse draws with the primary button only", () => {
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    fireEvent.pointerDown(surface(), ptr("mouse", 500, 500, { button: 2 }));
    fireEvent.pointerUp(surface(), ptr("mouse", 500, 500, { button: 2, buttons: 0 }));
    expect(livePaths()).toHaveLength(1);
    fireEvent.pointerDown(surface(), ptr("mouse", 500, 500, { button: 0 }));
    fireEvent.pointerMove(surface(), ptr("mouse", 600, 520));
    fireEvent.pointerUp(surface(), ptr("mouse", 600, 520, { buttons: 0 }));
    expect(livePaths()).toHaveLength(2);
  });
});

describe("eraser and undo", () => {
  it("the eraser removes a stroke it touches and Undo brings it back", () => {
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    expect(livePaths()).toHaveLength(1);
    fireEvent.click(screen.getByRole("button", { name: "Eraser" }));
    fireEvent.pointerDown(surface(), ptr("mouse", 250, 110));
    fireEvent.pointerUp(surface(), ptr("mouse", 250, 110, { buttons: 0 }));
    expect(livePaths()).toHaveLength(0);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(livePaths()).toHaveLength(1);
    expect(screen.getByRole("button", { name: "Undo" })).toBeDisabled();
  });

  it("the pen's own eraser (buttons 32) erases without changing tool", () => {
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    fireEvent.pointerDown(surface(), ptr("pen", 250, 110, { buttons: 32 }));
    fireEvent.pointerUp(surface(), ptr("pen", 250, 110, { buttons: 0 }));
    expect(livePaths()).toHaveLength(0);
    expect(screen.getByRole("button", { name: "Pen" })).toHaveAttribute("aria-pressed", "true");
  });

  it("a colour is picked from the four token inks", () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    fireEvent.click(screen.getByRole("button", { name: "Red" }));
    penStroke([
      [100, 600, 0.5],
      [180, 620, 0.5],
    ]);
    const red = [...surface().querySelectorAll("path")].at(-2);
    expect(red).toHaveAttribute("fill", "var(--sketch-ink-destructive)");
  });
});

describe("on a tablet (coarse pointer)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const stubPointer = (coarse: boolean) =>
    vi.stubGlobal(
      "matchMedia",
      (query: string) =>
        ({
          matches: query.includes("coarse") ? coarse : false,
          addEventListener: () => {},
          removeEventListener: () => {},
        }) as unknown as MediaQueryList,
    );

  it("puts the tool bar at the bottom of the screen, outside the node, with 44 px buttons", () => {
    stubPointer(true);
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    const bar = screen.getByRole("toolbar", { name: "Drawing tools" });
    expect(screen.getByTestId("sketch-node")).not.toContainElement(bar);
    expect(bar.className).toContain("fixed");
    expect(bar.className).toContain("bottom-4");
    expect(screen.getByRole("button", { name: "Pen" }).className).toContain(
      "pointer-coarse:size-11",
    );
    expect(screen.getByRole("button", { name: "Done" }).className).toContain("pointer-coarse:h-11");
  });

  it("floats the tool bar above the sketch with a mouse", () => {
    stubPointer(false);
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    const bar = screen.getByRole("toolbar", { name: "Drawing tools" });
    expect(screen.getByTestId("sketch-node")).toContainElement(bar);
    expect(bar.className).toContain("bottom-full");
  });
});

describe("a very long stroke", () => {
  it("goes on in a new stroke at the point cap instead of stopping under the pen", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    fireEvent.pointerDown(surface(), ptr("pen", 0, 300));
    const n = 1500 + 200;
    for (let i = 1; i < n; i++) {
      fireEvent.pointerMove(
        surface(),
        ptr("pen", (i * 3) % 1000, 300 + (Math.floor((i * 3) / 1000) % 2) * 40),
      );
    }
    fireEvent.pointerUp(surface(), ptr("pen", 10, 300, { buttons: 0 }));
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const content = save.mock.calls.at(-1)?.[1] as SketchContent;
    expect(content.strokes.length).toBeGreaterThanOrEqual(3); // the stored one and at least two pieces
    for (const s of content.strokes) expect(s.p.length / 3).toBeLessThanOrEqual(1500);
  });
});

describe("leaving", () => {
  it("Esc flushes the pending save, then closes the editor and nothing else sees the key", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const onEdit = vi.fn();
    const outside = vi.fn();
    window.addEventListener("keydown", outside);
    render(<Harness startEditing save={save} onEdit={onEdit} />);
    penStroke([
      [100, 600, 0.5],
      [180, 620, 0.5],
    ]);
    await act(async () => {
      fireEvent.keyDown(document.body, { key: "Escape" });
    });
    expect(save).toHaveBeenCalledTimes(1);
    expect(onEdit).toHaveBeenCalledWith(null);
    expect(outside).not.toHaveBeenCalled();
    expect(screen.queryByTestId("sketch-surface")).toBeNull();
    // the card shows what was drawn, without waiting for the board to refetch
    expect(screen.getByRole("img", { name: "Pier" }).querySelectorAll("path")).toHaveLength(2);
    window.removeEventListener("keydown", outside);
  });

  it("Done saves and closes; a failed save keeps the editor open and says so", async () => {
    const save = vi.fn().mockRejectedValueOnce(new Error("offline")).mockResolvedValue(undefined);
    const onEdit = vi.fn();
    render(<Harness startEditing save={save} onEdit={onEdit} />);
    penStroke([
      [100, 600, 0.5],
      [180, 620, 0.5],
    ]);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Done" }));
    });
    expect(onEdit).not.toHaveBeenCalled();
    expect(screen.getByRole("alert")).toHaveTextContent("Could not save the sketch");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Done" }));
    });
    expect(save).toHaveBeenCalledTimes(2);
    expect(onEdit).toHaveBeenCalledWith(null);
  });

  it("the title is edited in place and saved with the drawing", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    fireEvent.change(screen.getByLabelText("Sketch title"), { target: { value: "Harbour" } });
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    expect((save.mock.calls[0]?.[1] as SketchContent).title).toBe("Harbour");
  });
});
