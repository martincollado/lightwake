// SPDX-License-Identifier: AGPL-3.0-or-later
import { describe, expect, it } from "vitest";
import { fitViewport, freeRect, normalizeInsets } from "../src/freeArea";

describe("free area", () => {
  it("defaults to the whole canvas", () => {
    expect(freeRect({ width: 1000, height: 800 })).toEqual({
      x: 0,
      y: 0,
      width: 1000,
      height: 800,
    });
  });

  it("subtracts insets and overlays, ignoring negatives", () => {
    expect(normalizeInsets({ left: -5, top: 10 })).toEqual({
      top: 10,
      right: 0,
      bottom: 0,
      left: 0,
    });
    const r = freeRect(
      { width: 1000, height: 800 },
      { left: 252, right: 200, top: 8 },
      { top: 64, bottom: 150 },
    );
    expect(r).toEqual({ x: 252, y: 72, width: 548, height: 578 });
  });

  it("uses the larger of the bottom inset and the measured overlay", () => {
    expect(freeRect({ width: 100, height: 800 }, { bottom: 200 }, { bottom: 150 }).height).toBe(
      600,
    );
  });

  it("keeps a narrow free area between the chrome and only floors a vanishing one", () => {
    expect(freeRect({ width: 1440, height: 900 }, { left: 616, right: 376 }).width).toBe(448);
    expect(freeRect({ width: 600, height: 400 }, { left: 500, right: 500 }).width).toBe(160);
  });

  it("fits bounds centred in the free area, capped at zoom 1", () => {
    const v = fitViewport(
      { x: 0, y: 0, width: 100, height: 100 },
      { x: 200, y: 50, width: 800, height: 500 },
    );
    expect(v.zoom).toBe(1);
    expect(v.x).toBe(550);
    expect(v.y).toBe(250);
    const big = fitViewport(
      { x: 0, y: 0, width: 2000, height: 1000 },
      { x: 0, y: 0, width: 1000, height: 1000 },
    );
    expect(big.zoom).toBeCloseTo((1000 * 0.84) / 2000);
  });
});
