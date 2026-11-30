// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

// a controllable viewport: the real store only exists inside a mounted flow
const view = vi.hoisted(() => ({ transform: [0, 0, 1] as number[], width: 1000, height: 700 }));
vi.mock("@xyflow/react", () => ({
  ViewportPortal: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useViewportStore: (select: (s: typeof view) => unknown) => select(view),
}));

import { AnchoredWindow, placeWindow, WINDOW_WIDTH } from "../src/AnchoredWindow";

const SIZE = { width: WINDOW_WIDTH, height: 300 };
const PANE = { width: 1000, height: 700 };

describe("placeWindow", () => {
  it("sits to the right of the pin, a little above its tip", () => {
    const p = placeWindow({ x: 200, y: 200 }, SIZE, PANE);
    expect(p).toMatchObject({ side: "right", left: 216, top: 170, hidden: false });
  });

  it("flips to the left of the pin near the right edge", () => {
    const p = placeWindow({ x: 900, y: 200 }, SIZE, PANE);
    expect(p.side).toBe("left");
    expect(p.left).toBe(900 - 16 - WINDOW_WIDTH);
  });

  it("flips before it would run under a panel on the right (insets)", () => {
    expect(placeWindow({ x: 500, y: 200 }, SIZE, PANE, { right: 400 }).side).toBe("left");
    expect(placeWindow({ x: 500, y: 200 }, SIZE, PANE).side).toBe("right");
  });

  it("stays inside the free area, clear of the top bar, the left panel and the bottom", () => {
    const insets = { top: 80, left: 100 };
    const up = placeWindow({ x: 300, y: 10 }, SIZE, PANE, insets);
    expect(up.top).toBe(88);
    const down = placeWindow({ x: 300, y: 690 }, SIZE, PANE, insets);
    expect(down.top).toBe(700 - 300 - 8);
    const left = placeWindow({ x: 30, y: 300 }, SIZE, PANE, insets);
    expect(left.left).toBeGreaterThanOrEqual(108);
  });

  it("hides once the anchor is well off the screen, in any direction", () => {
    for (const point of [
      { x: -60, y: 100 },
      { x: 1100, y: 100 },
      { x: 100, y: -60 },
      { x: 100, y: 800 },
    ])
      expect(placeWindow(point, SIZE, PANE).hidden).toBe(true);
    // a pin just at the edge still has its window
    expect(placeWindow({ x: -10, y: 100 }, SIZE, PANE).hidden).toBe(false);
  });

  it("docks to the top-right of the free area when the anchor is not on this canvas", () => {
    const p = placeWindow(null, SIZE, PANE, { top: 80, right: 200 });
    expect(p).toEqual({
      left: 1000 - 200 - WINDOW_WIDTH - 8,
      top: 88,
      side: "docked",
      hidden: false,
    });
  });
});

describe("AnchoredWindow", () => {
  const shotBox = (code: string) => (code === "1.1" ? { x: 100, y: 100, w: 200, h: 100 } : null);
  const draw = () => (
    <AnchoredWindow anchor={{ kind: "shot", code: "1.1" }} shotBox={shotBox} label="Hilo">
      <textarea aria-label="Responder" />
    </AnchoredWindow>
  );
  const win = () => screen.getByTestId("anchored-window");

  it("follows the anchor when the view pans and zooms", () => {
    view.transform = [0, 0, 1];
    const { rerender } = render(draw());
    // pin tip = top-right of the card = (300, 100)
    expect(win().style.left).toBe("316px");
    expect(win().style.top).toBe("70px");
    view.transform = [50, 120, 1];
    rerender(draw());
    expect(win().style.left).toBe("366px");
    expect(win().style.top).toBe("190px");
    view.transform = [0, 0, 0.5];
    rerender(draw());
    expect(win().style.left).toBe("166px");
    expect(win().style.top).toBe("20px");
  });

  it("flips and clamps near the edges while the view moves", () => {
    view.transform = [560, 0, 1]; // tip at x=860: no room on the right
    const { rerender } = render(draw());
    expect(win().dataset.side).toBe("left");
    view.transform = [0, 600, 1]; // tip at y=700: pushed up so the whole window shows
    rerender(draw());
    expect(Number.parseInt(win().style.top, 10) + 380).toBeLessThanOrEqual(700);
  });

  it("hides, without unmounting, when the anchor scrolls away, and keeps what was typed", () => {
    view.transform = [0, 0, 1];
    const { rerender } = render(draw());
    const field = screen.getByLabelText("Responder") as HTMLTextAreaElement;
    field.value = "a reply in progress";
    view.transform = [-2000, 0, 1];
    rerender(draw());
    expect(win().dataset.hidden).toBe("");
    expect(win().getAttribute("aria-hidden")).toBe("true");
    expect(win().style.visibility).toBe("hidden");
    view.transform = [0, 0, 1];
    rerender(draw());
    expect(win().dataset.hidden).toBeUndefined();
    expect((screen.getByLabelText("Responder") as HTMLTextAreaElement).value).toBe(
      "a reply in progress",
    );
  });

  it("never takes or drops keyboard focus when the view moves", () => {
    view.transform = [0, 0, 1];
    const { rerender } = render(draw());
    const field = screen.getByLabelText("Responder");
    act(() => field.focus());
    view.transform = [30, 40, 1.2];
    rerender(draw());
    expect(document.activeElement).toBe(screen.getByLabelText("Responder"));
    expect(win().getAttribute("role")).toBe("dialog");
    expect(win().getAttribute("aria-label")).toBe("Hilo");
  });

  it("docks when the row has no card on this canvas", () => {
    view.transform = [0, 0, 1];
    render(
      <AnchoredWindow anchor={{ kind: "shot", code: "9.9" }} shotBox={shotBox} label="Hilo">
        <p>x</p>
      </AnchoredWindow>,
    );
    expect(win().dataset.side).toBe("docked");
  });
});
