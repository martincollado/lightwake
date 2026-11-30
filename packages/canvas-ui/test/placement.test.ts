// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";
import { toRfNode } from "../src/convert";
import { spotBeside, spotNear } from "../src/placement";
import type { CanvasNode } from "../src/types";

const SIZE = { width: 240, height: 190 };
const shot = { x: 100, y: 100, width: 220, height: 190 };
const part = { x: 80, y: 40, width: 260, height: 700 };

describe("where a reference lands", () => {
  it("goes right of the shot when that is free", () => {
    expect(spotBeside(shot, part, SIZE, [])).toEqual({ x: 360, y: 100 });
  });

  it("never covers the next part's column: left of the shot, else below the part", () => {
    const nextPart = { x: 380, y: 40, width: 260, height: 700 };
    expect(spotBeside(shot, part, SIZE, [nextPart])).toEqual({ x: -180, y: 100 });
    const prevPart = { x: -400, y: 40, width: 460, height: 700 };
    expect(spotBeside(shot, part, SIZE, [nextPart, prevPart])).toEqual({ x: 100, y: 780 });
  });

  it("a second reference to the same shot does not land on the first", () => {
    const first = { x: 360, y: 100, ...SIZE };
    expect(spotBeside(shot, part, SIZE, [first])).toEqual({ x: -180, y: 100 });
  });

  it("a drop on empty canvas is nudged down until clear", () => {
    const card = { x: 0, y: 0, ...SIZE };
    expect(spotNear({ x: 10, y: 10 }, SIZE, [card])).toEqual({ x: 10, y: 224 });
  });
});

describe("an image keeps the box placement reasoned with", () => {
  const node = (kind: CanvasNode["kind"]): CanvasNode => ({
    id: "n1",
    kind,
    x: 0,
    y: 0,
    width: 240,
    height: 190,
    content: { asset: "a1", caption: "A long credit line that would otherwise grow the card" },
    origin: "manual",
    proposal: null,
    data: null,
  });

  it("an image node renders at its stored height, so a tall photo or caption cannot overlap", () => {
    expect(toRfNode(node("image")).style).toEqual({ width: 240, height: 190 });
  });

  it("a note keeps its stored height as a floor, and a shot is pinned to it", () => {
    expect(toRfNode(node("note")).style).toEqual({ width: 240, minHeight: 190 });
    expect(toRfNode(node("shot")).style).toEqual({ width: 240, height: 190 });
  });
});
