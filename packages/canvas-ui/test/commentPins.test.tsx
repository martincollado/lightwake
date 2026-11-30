// SPDX-License-Identifier: AGPL-3.0-or-later
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";

// the viewport portal only exists inside a mounted flow: here its children are drawn in place
vi.mock("@xyflow/react", () => ({
  ViewportPortal: ({ children }: { children: React.ReactNode }) => <>{children}</>,
  useViewportStore: (select: (s: { transform: number[] }) => number) =>
    select({ transform: [0, 0, 1] }),
}));

import {
  type CommentPin,
  CommentPins,
  groupPins,
  type PinItem,
  pinPoint,
} from "../src/CommentPins";
import { defaultMessages } from "../src/i18n";

const pin = (id: string, over: Partial<CommentPin> = {}): CommentPin => ({
  id,
  anchor: { kind: "shot", code: "1.1" },
  initials: "LF",
  color: 1,
  count: 1,
  status: "open",
  unread: false,
  ...over,
});

describe("groupPins", () => {
  it("keeps one drop per thread and folds a shot with several threads into one pill", () => {
    const items = groupPins([
      pin("a", { anchor: { kind: "shot", code: "1.1" } }),
      pin("b", { anchor: { kind: "shot", code: "1.2" } }),
      pin("c", { anchor: { kind: "shot", code: "1.2" }, unread: true }),
      pin("d", { anchor: { kind: "canvas", x: 5, y: 6 } }),
      pin("e", { anchor: { kind: "shot", code: "1.2" } }),
    ]);
    expect(items.map((i: PinItem) => i.type)).toEqual(["pin", "pill", "pin"]);
    const pill = items[1];
    expect(pill?.type === "pill" && pill.pins.map((p) => p.id)).toEqual(["b", "c", "e"]);
    expect(pill?.type === "pill" && pill.unread).toBe(1);
  });

  it("never folds empty-canvas threads: they have no shot", () => {
    const items = groupPins([
      pin("a", { anchor: { kind: "canvas", x: 1, y: 1 } }),
      pin("b", { anchor: { kind: "canvas", x: 2, y: 2 } }),
    ]);
    expect(items.map((i) => i.type)).toEqual(["pin", "pin"]);
  });
});

describe("pins on location, permit and other reference cards", () => {
  const loc = (id: string, ref = "loc-1", over: Partial<CommentPin> = {}) =>
    pin(id, { anchor: { kind: "node", type: "location", ref }, ...over });
  const nodeBox = (type: string, ref: string) =>
    type === "location" && ref === "loc-1"
      ? { x: 10, y: 20, w: 100, h: 60 }
      : type === "permit" && ref === "per-1"
        ? { x: 400, y: 20, w: 100, h: 60 }
        : null;

  it("sits on the top-right corner of the card of its row, like a shot", () => {
    const shotBox = () => null;
    expect(pinPoint({ kind: "node", type: "location", ref: "loc-1" }, shotBox, nodeBox)).toEqual({
      x: 110,
      y: 20,
    });
    expect(pinPoint({ kind: "node", type: "permit", ref: "per-1" }, shotBox, nodeBox)).toEqual({
      x: 500,
      y: 20,
    });
    // a row with no card here, or a host that cannot place rows, draws nothing
    expect(pinPoint({ kind: "node", type: "location", ref: "other" }, shotBox, nodeBox)).toBeNull();
    expect(pinPoint({ kind: "node", type: "location", ref: "loc-1" }, shotBox)).toBeNull();
  });

  it("folds several threads of one place into one pill, apart from a permit with the same id", () => {
    const items = groupPins([
      loc("a"),
      loc("b", "loc-1", { unread: true }),
      pin("c", { anchor: { kind: "node", type: "permit", ref: "loc-1" } }),
      loc("d", "loc-2"),
    ]);
    expect(items.map((i) => i.type)).toEqual(["pill", "pin", "pin"]);
    const pill = items[0];
    expect(pill?.type === "pill" && pill.pins.map((p) => p.id)).toEqual(["a", "b"]);
    expect(pill?.type === "pill" && pill.unread).toBe(1);
  });

  it("draws the pin and the «n hilos» pill on those cards and opens the thread on click", () => {
    const onOpen = vi.fn();
    render(
      <CommentPins
        pins={[
          loc("a"),
          loc("b"),
          pin("c", { anchor: { kind: "node", type: "permit", ref: "per-1" } }),
          loc("off", "gone"),
        ]}
        shotBox={() => null}
        nodeBox={nodeBox}
        messages={defaultMessages("es")}
        onOpen={onOpen}
      />,
    );
    expect(screen.getByTestId("comment-pill").textContent).toContain("2 hilos");
    expect(screen.getAllByTestId("comment-pin")).toHaveLength(1); // the permit's; "gone" has no card
    fireEvent.click(screen.getByTestId("comment-pin"));
    expect(onOpen).toHaveBeenLastCalledWith("c");
    fireEvent.click(screen.getByTestId("comment-pill"));
    expect(onOpen).toHaveBeenLastCalledWith("a");
  });
});

describe("pinPoint", () => {
  const box = (code: string) => (code === "1.1" ? { x: 100, y: 50, w: 220, h: 190 } : null);
  it("sits on the top-right corner of a shot card and on the spot of a canvas thread", () => {
    expect(pinPoint({ kind: "shot", code: "1.1" }, box)).toEqual({ x: 320, y: 50 });
    expect(pinPoint({ kind: "canvas", x: 7, y: 9 }, box)).toEqual({ x: 7, y: 9 });
  });
  it("has no point for a shot that is not on this canvas", () => {
    expect(pinPoint({ kind: "shot", code: "9.9" }, box)).toBeNull();
  });
});

describe("CommentPins", () => {
  const messages = defaultMessages("es");
  const shotBox = () => ({ x: 0, y: 0, w: 200, h: 100 });
  const renderPins = (props: Partial<Parameters<typeof CommentPins>[0]> = {}) => {
    const onOpen = vi.fn();
    render(
      <CommentPins pins={[]} shotBox={shotBox} messages={messages} onOpen={onOpen} {...props} />,
    );
    return onOpen;
  };

  it("draws state by shape: resolved is a check, unread has a dot, selected is pressed", () => {
    renderPins({
      pins: [
        pin("open", { anchor: { kind: "canvas", x: 1, y: 1 } }),
        pin("done", { anchor: { kind: "canvas", x: 2, y: 2 }, status: "resolved" }),
        pin("new", { anchor: { kind: "canvas", x: 3, y: 3 }, unread: true, count: 3 }),
      ],
      selectedId: "open",
    });
    const pins = screen.getAllByTestId("comment-pin");
    expect(pins.map((p) => p.dataset.status)).toEqual(["open", "resolved", "open"]);
    expect(pins[0]?.getAttribute("aria-pressed")).toBe("true");
    expect(pins[1]?.getAttribute("aria-label")).toContain("resuelto");
    expect(pins[2]?.getAttribute("aria-label")).toContain("sin leer");
    expect(pins[2]?.textContent).toContain("3");
  });

  it("opens the thread of a pin on click, and of a pill", () => {
    const onOpen = renderPins({
      pins: [
        pin("a", { anchor: { kind: "shot", code: "1.1" } }),
        pin("b", { anchor: { kind: "shot", code: "1.1" } }),
        pin("c", { anchor: { kind: "canvas", x: 1, y: 1 } }),
      ],
    });
    fireEvent.click(screen.getByTestId("comment-pill"));
    expect(onOpen).toHaveBeenLastCalledWith("a");
    fireEvent.click(screen.getByTestId("comment-pin"));
    expect(onOpen).toHaveBeenLastCalledWith("c");
    expect(screen.getByTestId("comment-pill").textContent).toContain("2 hilos");
  });

  it("draws no pins when «Pines en el lienzo» is off, but always the draft", () => {
    renderPins({
      visible: false,
      pins: [pin("a", { anchor: { kind: "canvas", x: 1, y: 1 } })],
      draft: { anchor: { kind: "canvas", x: 4, y: 4 } },
    });
    expect(screen.queryAllByTestId("comment-pin")).toHaveLength(0);
    expect(screen.getByTestId("comment-draft")).toBeTruthy();
  });
});
