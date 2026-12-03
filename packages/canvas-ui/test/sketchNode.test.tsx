// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { type ReactNode, useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { CanvasUiContext, type CanvasUiContextValue } from "../src/context";
import { defaultMessages } from "../src/i18n";
import { SAVE_DEBOUNCE_MS, SketchBody } from "../src/nodes/SketchNode";
import { applyChange, diffSketch, type SketchContent } from "../src/sketch/model";
import { forgetPen } from "../src/sketch/pen";
import type { CanvasNode } from "../src/types";

const stored: SketchContent = {
  v: 1,
  h: 750,
  title: "Pier",
  strokes: [{ c: "info", w: 6, p: [100, 100, 50, 400, 120, 50] }],
  paper: "paper",
  texts: [],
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
  /** Resolving to nothing means the server stored exactly what was sent. */
  save?: (id: string, c: SketchContent, base: SketchContent) => Promise<SketchContent | void>;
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
    onSaveSketch: save ? async (id, c, base) => (await save(id, c, base)) ?? c : undefined,
    canDrawSketch: canDraw,
  };
  return (
    <CanvasUiContext.Provider value={value}>
      <SketchBody node={node} selected={selected} />
    </CanvasUiContext.Provider>
  );
}

/** Saves the way the server does: the change since `base`, applied to `base` (edits go last). */
const serverSave = () =>
  vi.fn(async (_id: string, c: SketchContent, base: SketchContent) => ({
    ...applyChange(base, diffSketch(base, c)),
    title: c.title.trim(),
  }));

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

  it("sends what changed since the stored drawing and shows the strokes the server merged in", async () => {
    const theirs = { c: "destructive" as const, w: 6, p: [600, 600, 50, 700, 650, 50] };
    const save = vi.fn(async (_id: string, c: SketchContent, base: SketchContent) => {
      expect(base).toEqual(stored); // measured from what the board had
      return { ...c, strokes: [stored.strokes[0], theirs, ...c.strokes.slice(1)] } as SketchContent;
    });
    render(<Harness startEditing save={save} />);
    penStroke([
      [200, 300, 0.5],
      [260, 320, 0.5],
    ]);
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    expect(save).toHaveBeenCalledTimes(1);
    expect(livePaths()).toHaveLength(3); // stored, theirs and mine
  });

  it("someone else's save joins the open page and undo leaves it alone", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const { rerender } = render(<Harness startEditing save={save} />);
    penStroke([
      [200, 300, 0.5],
      [260, 320, 0.5],
    ]);
    const theirs = { c: "destructive" as const, w: 6, p: [600, 600, 50, 700, 650, 50] };
    rerender(
      <Harness
        startEditing
        save={save}
        node={sketchNode({ ...stored, strokes: [...stored.strokes, theirs] })}
      />,
    );
    expect(livePaths()).toHaveLength(3); // stored, theirs and mine (not saved yet)
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect(livePaths()).toHaveLength(2); // mine went, theirs stayed
  });

  it("undo never jams on a step that changes nothing (two identical dots)", () => {
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    penStroke([[500, 500, 0.5]]);
    penStroke([[500, 500, 0.5]]);
    expect(livePaths()).toHaveLength(3);
    const undoButton = screen.getByRole("button", { name: "Undo" }) as HTMLButtonElement;
    fireEvent.click(undoButton);
    expect(livePaths()).toHaveLength(1); // only the stored stroke
    expect(undoButton.disabled).toBe(true);
  });

  it("the title being typed keeps its trailing space when the server answers trimmed", async () => {
    render(<Harness startEditing save={serverSave()} />);
    const title = screen.getByRole("textbox", { name: "Sketch title" });
    fireEvent.change(title, { target: { value: "Pier " } });
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    expect(title).toHaveValue("Pier ");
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

  it("each tool stores its kind and width; the pen stores none", async () => {
    const save = serverSave();
    render(<Harness startEditing save={save} />);
    fireEvent.click(screen.getByRole("button", { name: "Highlighter" }));
    fireEvent.click(screen.getByRole("button", { name: "Width: Thick" }));
    penStroke([
      [200, 300, 0.5],
      [300, 300, 0.5],
      [400, 300, 0.5],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Pen" }));
    penStroke([
      [200, 400, 0.5],
      [300, 400, 0.5],
    ]);
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const content = save.mock.calls[0]?.[1] as SketchContent;
    expect(content.strokes[1]).toMatchObject({ t: "highlighter", w: 36 });
    expect(content.strokes[2]).not.toHaveProperty("t");
    expect(content.strokes[2]?.w).toBe(10);
  });

  it("a shape is dragged out as one closed stroke; the area eraser cuts strokes", async () => {
    const save = serverSave();
    render(<Harness startEditing save={save} />);
    fireEvent.click(screen.getByRole("button", { name: "Shapes" }));
    fireEvent.click(screen.getByRole("button", { name: "Shapes" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Rectangle" }));
    fireEvent.pointerDown(surface(), ptr("mouse", 500, 400));
    fireEvent.pointerMove(surface(), ptr("mouse", 700, 600));
    fireEvent.pointerUp(surface(), ptr("mouse", 700, 600, { buttons: 0 }));
    expect(livePaths()).toHaveLength(2);
    fireEvent.click(screen.getByRole("button", { name: "Eraser" }));
    fireEvent.click(screen.getByRole("button", { name: "Eraser" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Area eraser" }));
    fireEvent.pointerDown(surface(), ptr("mouse", 600, 400));
    fireEvent.pointerUp(surface(), ptr("mouse", 600, 400, { buttons: 0 }));
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const content = save.mock.calls.at(-1)?.[1] as SketchContent;
    const shapes = content.strokes.filter((s) => s.t === "shape");
    // the rectangle, cut through its top side, is one open piece now
    expect(shapes).toHaveLength(1);
    const p = shapes[0]?.p ?? [];
    expect(p.slice(0, 2)).not.toEqual(p.slice(-3, -1));
  });

  it("a fast eraser swipe still catches a line it jumps over between two samples", async () => {
    const save = serverSave();
    render(<Harness startEditing save={save} />);
    penStroke([
      [200, 500, 0.5],
      [500, 500, 0.5],
      [800, 500, 0.5],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Eraser" }));
    fireEvent.click(screen.getByRole("button", { name: "Eraser" }));
    fireEvent.click(screen.getByRole("menuitemradio", { name: "Area eraser" }));
    // one move from well above the line to well below it: no sample lands near the line
    fireEvent.pointerDown(surface(), ptr("mouse", 500, 300));
    fireEvent.pointerMove(surface(), ptr("mouse", 500, 700));
    fireEvent.pointerUp(surface(), ptr("mouse", 500, 700, { buttons: 0 }));
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const content = save.mock.calls.at(-1)?.[1] as SketchContent;
    // the line is cut in two where the swipe crossed it
    const pieces = content.strokes.filter((s) => s.p[1] === 500);
    expect(pieces).toHaveLength(2);
  });

  it("the lasso takes strokes, moves them and deletes them", async () => {
    const save = serverSave();
    render(<Harness startEditing save={save} />);
    penStroke([
      [600, 500, 0.5],
      [700, 500, 0.5],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Lasso" }));
    fireEvent.pointerDown(surface(), ptr("mouse", 550, 450));
    for (const [x, y] of [
      [750, 450],
      [750, 550],
      [550, 550],
    ]) {
      fireEvent.pointerMove(surface(), ptr("mouse", x as number, y as number));
    }
    fireEvent.pointerUp(surface(), ptr("mouse", 550, 550, { buttons: 0 }));
    expect(screen.getByTestId("sketch-selection")).toBeInTheDocument();
    fireEvent.pointerDown(surface(), ptr("mouse", 650, 500));
    fireEvent.pointerMove(surface(), ptr("mouse", 650, 600));
    fireEvent.pointerUp(surface(), ptr("mouse", 650, 600, { buttons: 0 }));
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const moved = save.mock.calls.at(-1)?.[1] as SketchContent;
    expect(moved.strokes.at(-1)?.p.slice(0, 2)).toEqual([600, 600]);
    fireEvent.click(screen.getByRole("button", { name: "Delete selection" }));
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    expect((save.mock.calls.at(-1)?.[1] as SketchContent).strokes).toHaveLength(1);
  });

  it("a save arriving mid-drag of the lasso never removes the other person's strokes", async () => {
    const save = serverSave();
    const { rerender } = render(<Harness startEditing save={save} />);
    penStroke([
      [600, 500, 0.5],
      [700, 500, 0.5],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Lasso" }));
    fireEvent.pointerDown(surface(), ptr("mouse", 550, 450));
    for (const [x, y] of [
      [750, 450],
      [750, 550],
      [550, 550],
    ]) {
      fireEvent.pointerMove(surface(), ptr("mouse", x as number, y as number));
    }
    fireEvent.pointerUp(surface(), ptr("mouse", 550, 550, { buttons: 0 }));
    fireEvent.pointerDown(surface(), ptr("mouse", 650, 500));
    fireEvent.pointerMove(surface(), ptr("mouse", 650, 550));
    const theirs = { c: "destructive" as const, w: 6, p: [100, 600, 50, 200, 650, 50] };
    rerender(
      <Harness
        startEditing
        save={save}
        node={sketchNode({ ...stored, strokes: [...stored.strokes, theirs] })}
      />,
    );
    fireEvent.pointerMove(surface(), ptr("mouse", 650, 600));
    fireEvent.pointerUp(surface(), ptr("mouse", 650, 600, { buttons: 0 }));
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const [, sent, base] = save.mock.calls.at(-1) as [string, SketchContent, SketchContent];
    const change = diffSketch(base, sent);
    expect(change.remove_strokes).not.toContainEqual(theirs);
    expect(sent.strokes).toContainEqual(theirs);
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

describe("on a phone (narrow, coarse pointer)", () => {
  afterEach(() => vi.unstubAllGlobals());
  const stubPhone = (narrow: boolean, coarse = true) =>
    vi.stubGlobal(
      "matchMedia",
      (query: string) =>
        ({
          matches: query.includes("coarse") ? coarse : query.includes("max-width") ? narrow : false,
          addEventListener: () => {},
          removeEventListener: () => {},
        }) as unknown as MediaQueryList,
    );

  it("takes the whole screen: close, title and Export on top, the bar below, no Done in the bar", () => {
    stubPhone(true);
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    const page = screen.getByTestId("sketch-phone");
    expect(page.className).toContain("inset-0");
    const bar = within(page).getByRole("toolbar", { name: "Drawing tools" });
    expect(within(bar).queryByRole("button", { name: "Done" })).toBeNull();
    expect(within(bar).queryByRole("button", { name: "Export" })).toBeNull();
    expect(within(page).getByRole("button", { name: "Done" })).toBeInTheDocument();
    expect(within(page).getByRole("button", { name: /Export/ })).toBeInTheDocument();
    expect(within(page).getByTestId("sketch-surface")).toBeInTheDocument();
  });

  it("opens Export as a bottom sheet", () => {
    stubPhone(true);
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    fireEvent.click(
      within(screen.getByTestId("sketch-phone")).getByRole("button", { name: /Export/ }),
    );
    expect(screen.getByRole("menu", { name: "Export sketch" }).className).toContain("rounded-t");
  });

  it("a narrow window with a mouse keeps the editor inside the node", () => {
    stubPhone(true, false);
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    expect(screen.queryByTestId("sketch-phone")).toBeNull();
    expect(screen.getByTestId("sketch-node")).toContainElement(
      screen.getByTestId("sketch-surface"),
    );
  });

  it("draws with a finger and ignores a second finger landing mid-stroke", () => {
    stubPhone(true);
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    fireEvent.pointerDown(surface(), ptr("touch", 100, 100, { pointerId: 1 }));
    fireEvent.pointerMove(surface(), ptr("touch", 200, 150, { pointerId: 1 }));
    fireEvent.pointerDown(surface(), ptr("touch", 600, 600, { pointerId: 2 }));
    fireEvent.pointerMove(surface(), ptr("touch", 620, 640, { pointerId: 2 }));
    fireEvent.pointerUp(surface(), ptr("touch", 620, 640, { pointerId: 2, buttons: 0 }));
    fireEvent.pointerMove(surface(), ptr("touch", 300, 200, { pointerId: 1 }));
    fireEvent.pointerUp(surface(), ptr("touch", 300, 200, { pointerId: 1, buttons: 0 }));
    expect(livePaths()).toHaveLength(2); // the first stroke survived, the second finger drew nothing
  });

  it("the surface takes no scroll or zoom, and the Draw button is on the card without selecting", () => {
    stubPhone(true);
    const onEdit = vi.fn();
    render(<Harness save={vi.fn()} onEdit={onEdit} />);
    fireEvent.click(screen.getByRole("button", { name: "Draw" }));
    expect(onEdit).toHaveBeenCalledWith("s1");
    expect(screen.getByTestId("sketch-phone").style.touchAction).toBe("none");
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

describe("text", () => {
  const pickText = () => fireEvent.click(screen.getByRole("button", { name: "Text" }));
  const clickAt = (x: number, y: number) => {
    fireEvent.pointerDown(surface(), ptr("mouse", x, y, { button: 0 }));
    fireEvent.pointerUp(surface(), ptr("mouse", x, y, { button: 0, buttons: 0 }));
  };
  const field = () => screen.getByRole("textbox", { name: "Sketch text" });
  const savedOf = async (save: ReturnType<typeof vi.fn>) => {
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    return save.mock.calls.at(-1)?.[1] as SketchContent;
  };

  it("a click places a text box; typing and Enter store it with the ink and the default size", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    pickText();
    clickAt(300, 400);
    fireEvent.change(field(), { target: { value: "enter the boat, 6:40" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    expect(screen.queryByRole("textbox", { name: "Sketch text" })).toBeNull();
    expect(surface().querySelector("text")).toHaveTextContent("enter the boat, 6:40");
    const out = await savedOf(save);
    expect(out.texts).toEqual([{ x: 300, y: 381, s: 16, c: "fg", t: "enter the boat, 6:40" }]);
  });

  it("the press that places a text box does not move focus (the board's node is focusable and would take it)", () => {
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    // pen: the default stays (nothing to protect)
    expect(fireEvent.mouseDown(surface(), { button: 0 })).toBe(true);
    pickText();
    clickAt(300, 400);
    expect(field()).toHaveFocus();
    // a browser would run the default of this mousedown: focus to the nearest focusable ancestor
    expect(fireEvent.mouseDown(surface(), { button: 0 })).toBe(false);
    expect(field()).toHaveFocus();
  });

  it("typing in the box never reaches the board's shortcuts; Esc ends the box and keeps the editor open", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const onWindowKey = vi.fn();
    window.addEventListener("keydown", onWindowKey);
    render(<Harness startEditing save={save} />);
    pickText();
    clickAt(300, 400);
    fireEvent.keyDown(field(), { key: "a" });
    fireEvent.change(field(), { target: { value: "a" } });
    expect(onWindowKey).not.toHaveBeenCalled();
    fireEvent.keyDown(field(), { key: "Escape" });
    window.removeEventListener("keydown", onWindowKey);
    expect(screen.queryByRole("textbox", { name: "Sketch text" })).toBeNull();
    expect(screen.getByTestId("sketch-surface")).toBeInTheDocument();
    expect((await savedOf(save)).texts[0]?.t).toBe("a");
  });

  it("A+ and A- change the size of the text being typed, and the size is kept for the next one", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    pickText();
    clickAt(300, 400);
    fireEvent.change(field(), { target: { value: "big" } });
    fireEvent.click(screen.getByRole("button", { name: "Bigger text" }));
    fireEvent.click(screen.getByRole("button", { name: "Bigger text" }));
    expect(screen.getByTestId("sketch-text-chip")).toHaveTextContent("20");
    fireEvent.keyDown(field(), { key: "Enter" });
    clickAt(300, 600);
    expect(screen.getByTestId("sketch-text-chip")).toHaveTextContent("20");
    fireEvent.click(screen.getByRole("button", { name: "Smaller text" }));
    fireEvent.change(field(), { target: { value: "small" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    const out = await savedOf(save);
    expect(out.texts.map((t) => [t.t, t.s])).toEqual([
      ["big", 20],
      ["small", 18],
    ]);
  });

  it("a text can be edited afterwards, and emptying it removes it; Undo brings it back", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const withText = {
      ...stored,
      texts: [{ x: 300, y: 381, s: 16, c: "destructive", t: "old" }],
    } as SketchContent;
    render(<Harness node={sketchNode(withText)} startEditing save={save} />);
    pickText();
    clickAt(310, 390);
    expect(field()).toHaveValue("old");
    fireEvent.change(field(), { target: { value: "new" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    expect((await savedOf(save)).texts[0]).toMatchObject({ t: "new", c: "destructive" });
    clickAt(310, 390);
    fireEvent.change(field(), { target: { value: "" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    expect((await savedOf(save)).texts).toEqual([]);
    fireEvent.click(screen.getByRole("button", { name: "Undo" }));
    expect((await savedOf(save)).texts[0]?.t).toBe("new");
  });

  it("a save that reorders the texts while another box is open never edits the wrong text", async () => {
    const save = serverSave();
    const two = {
      ...stored,
      texts: [
        { x: 300, y: 381, s: 16, c: "fg", t: "first" },
        { x: 300, y: 581, s: 16, c: "fg", t: "second" },
      ],
    } as SketchContent;
    render(<Harness node={sketchNode(two)} startEditing save={save} />);
    pickText();
    clickAt(310, 390);
    fireEvent.change(field(), { target: { value: "first 2" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    clickAt(310, 590); // opens "second" before the save lands
    expect(field()).toHaveValue("second");
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS)); // stored order: second, first 2
    fireEvent.change(field(), { target: { value: "second 2" } });
    fireEvent.keyDown(field(), { key: "Enter" });
    const out = await savedOf(save);
    expect(out.texts.map((t) => t.t).sort()).toEqual(["first 2", "second 2"]);
  });

  it("an empty box that is never typed in leaves nothing behind, and Esc ends the box only", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    const onEdit = vi.fn();
    render(<Harness startEditing save={save} onEdit={onEdit} />);
    pickText();
    clickAt(300, 400);
    fireEvent.keyDown(document, { key: "Escape" });
    expect(screen.queryByRole("textbox", { name: "Sketch text" })).toBeNull();
    expect(onEdit).not.toHaveBeenCalled(); // still editing the sketch
    expect(screen.getByTestId("sketch-surface").querySelector("text")).toBeNull();
  });
});

describe("paper and ink", () => {
  it("offers five inks (no amber) and a paper menu with four papers; the choice is stored as a token", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} node={sketchNode({ ...stored, style: "classic" })} />);
    const inks = within(screen.getByRole("group", { name: "Ink colour" }));
    expect(inks.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "Black",
      "Red",
      "Blue",
      "Green",
      "Violet",
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Paper" }));
    expect(screen.getByText(/the strokes stay as they are/)).toBeInTheDocument();
    for (const name of ["Paper", "Ivory", "Flat blue", "Light grey"]) {
      expect(within(screen.getByRole("dialog")).getByRole("button", { name })).toBeInTheDocument();
    }
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Ivory" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    expect((save.mock.calls.at(-1)?.[1] as SketchContent).paper).toBe("ivory");
  });

  it("with no style of its own a sketch follows the theme: slate in dark, notebook in light", () => {
    const { unmount } = render(<Harness startEditing save={vi.fn()} />);
    expect(surface().parentElement?.dataset.sketchStyle).toBe("slate");
    const inks = within(screen.getByRole("group", { name: "Ink colour" }));
    expect(inks.getAllByRole("button").map((b) => b.getAttribute("aria-label"))).toEqual([
      "Chalk",
      "Red",
      "Blue",
      "Green",
      "Violet",
      "Amber",
    ]);
    unmount();
    document.documentElement.dataset.theme = "light";
    try {
      render(<Harness startEditing save={vi.fn()} />);
      expect(surface().parentElement?.dataset.sketchStyle).toBe("notebook");
    } finally {
      delete document.documentElement.dataset.theme;
    }
  });

  it("the style picker stores the style and recolours without touching a stroke", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    fireEvent.click(screen.getByRole("button", { name: "Paper" }));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getByRole("button", { name: "Film slate" })).toHaveAttribute(
      "aria-pressed",
      "true",
    );
    expect(dialog.getByRole("button", { name: "Graphite" })).toBeInTheDocument(); // slate papers
    fireEvent.click(dialog.getByRole("button", { name: "Notebook ink" }));
    expect(surface().parentElement?.dataset.sketchStyle).toBe("notebook");
    expect(dialog.getByRole("button", { name: "White" })).toBeInTheDocument();
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const out = save.mock.calls.at(-1)?.[1] as SketchContent;
    expect(out.style).toBe("notebook");
    expect(out.strokes).toEqual(stored.strokes);
  });

  it("changing the ink only colours the strokes drawn afterwards", async () => {
    const save = vi.fn().mockResolvedValue(undefined);
    render(<Harness startEditing save={save} />);
    penStroke([
      [100, 100, 0.5],
      [200, 120, 0.5],
    ]);
    fireEvent.click(screen.getByRole("button", { name: "Violet" }));
    penStroke([
      [100, 300, 0.5],
      [200, 320, 0.5],
    ]);
    await act(() => vi.advanceTimersByTimeAsync(SAVE_DEBOUNCE_MS));
    const strokes = (save.mock.calls.at(-1)?.[1] as SketchContent).strokes;
    expect(strokes.map((s) => s.c)).toEqual(["info", "fg", "violet"]);
  });

  it("a stroke drawn with the old amber ink is still painted", () => {
    const old = { ...stored, strokes: [{ c: "warn", w: 6, p: [1, 1, 50, 9, 9, 50] }] };
    render(<Harness node={sketchNode(old)} />);
    expect(screen.getByRole("img", { name: "Pier" }).querySelector("path")).toHaveAttribute(
      "fill",
      "var(--sketch-ink-warn)",
    );
  });
});

describe("export", () => {
  let anchors: HTMLAnchorElement[];
  let blobs: Blob[];
  beforeEach(() => {
    anchors = [];
    blobs = [];
    URL.createObjectURL = vi.fn((b: Blob) => {
      blobs.push(b);
      return "blob:x";
    });
    URL.revokeObjectURL = vi.fn();
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (
      this: HTMLAnchorElement,
    ) {
      anchors.push(this);
    });
  });
  afterEach(() => vi.restoreAllMocks());

  const openExport = () => fireEvent.click(screen.getByRole("button", { name: /^Export$/ }));

  it("lists PNG and SVG with the file name, and SVG downloads the vector without paper", async () => {
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    openExport();
    expect(screen.getByText("sketch-pier")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Export as SVG/ }));
    expect(anchors[0]?.download).toBe("sketch-pier.svg");
    const text = await blobs[0]?.text();
    expect(text).toContain("<svg");
    expect(text).toContain("<path");
    expect(text).not.toContain("<rect");
    expect(screen.queryByRole("menu")).toBeNull();
  });

  it("PNG paints paper and strokes on a 2x canvas and downloads it", async () => {
    const fills: unknown[] = [];
    const ctx = {
      save: vi.fn(),
      restore: vi.fn(),
      scale: vi.fn(),
      fillRect: vi.fn(),
      fill: vi.fn((p: unknown) => fills.push(p)),
      fillText: vi.fn(),
    };
    class FakePath {
      constructor(public d: string) {}
    }
    vi.stubGlobal("Path2D", FakePath);
    let canvas: HTMLCanvasElement | undefined;
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockImplementation(function (
      this: HTMLCanvasElement,
    ) {
      canvas = this;
      return ctx as unknown as CanvasRenderingContext2D;
    });
    vi.spyOn(HTMLCanvasElement.prototype, "toBlob").mockImplementation((cb) =>
      cb(new Blob(["png"], { type: "image/png" })),
    );
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    openExport();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Export as PNG/ }));
    });
    expect(canvas?.width).toBe(2000);
    expect(canvas?.height).toBe(1500);
    expect(ctx.scale).toHaveBeenCalledWith(2, 2);
    expect(ctx.fillRect).toHaveBeenCalledWith(0, 0, 1000, 750);
    expect(fills).toHaveLength(1);
    expect(anchors[0]?.download).toBe("sketch-pier.png");
    vi.unstubAllGlobals();
  });

  it("says so when the PNG cannot be made", async () => {
    vi.spyOn(HTMLCanvasElement.prototype, "getContext").mockReturnValue(null);
    render(<Harness startEditing save={vi.fn().mockResolvedValue(undefined)} />);
    openExport();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Export as PNG/ }));
    });
    expect(screen.getByRole("alert")).toHaveTextContent("Could not export the sketch");
  });
});
