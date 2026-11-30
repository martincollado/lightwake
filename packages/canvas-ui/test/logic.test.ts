// SPDX-License-Identifier: AGPL-3.0-or-later
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { catalogues, en, es, flattenKeys } from "../src/i18n";
import { createMoveBatcher } from "../src/moveBatcher";

describe("move batcher", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("debounces and sends one batch with the latest position per node", () => {
    const send = vi.fn();
    const b = createMoveBatcher(send, 400);
    b.queue({ id: "a", x: 1, y: 1 });
    vi.advanceTimersByTime(300);
    b.queue({ id: "a", x: 5, y: 6 });
    b.queue({ id: "b", x: 10, y: 10 });
    vi.advanceTimersByTime(399);
    expect(send).not.toHaveBeenCalled();
    vi.advanceTimersByTime(1);
    expect(send).toHaveBeenCalledTimes(1);
    expect(send).toHaveBeenCalledWith([
      { id: "a", x: 5, y: 6 },
      { id: "b", x: 10, y: 10 },
    ]);
    // nothing left to send
    vi.advanceTimersByTime(5000);
    expect(send).toHaveBeenCalledTimes(1);
  });

  it("exposes unsent positions and flushes on dispose", () => {
    const send = vi.fn();
    const b = createMoveBatcher(send, 400);
    b.queue({ id: "a", x: 2, y: 3 });
    expect(b.pending().get("a")).toEqual({ id: "a", x: 2, y: 3 });
    b.dispose();
    expect(send).toHaveBeenCalledWith([{ id: "a", x: 2, y: 3 }]);
    expect(b.pending().size).toBe(0);
  });
});

describe("i18n catalogues", () => {
  it("es and en have exactly the same keys", () => {
    expect(flattenKeys(es).sort()).toEqual(flattenKeys(en).sort());
    expect(Object.keys(catalogues).sort()).toEqual(["en", "es"]);
  });

  it("has no empty strings", () => {
    for (const cat of [es, en]) {
      for (const key of flattenKeys(cat)) {
        const value = key
          .split(".")
          .reduce<unknown>((o, k) => (o as Record<string, unknown>)[k], cat);
        expect(value, key).not.toBe("");
      }
    }
  });
});
