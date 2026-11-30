// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { defaultMessages } from "../src/i18n";
import { Toolbar } from "../src/Toolbar";

function setup(over: Partial<React.ComponentProps<typeof Toolbar>> = {}) {
  const onJump = vi.fn();
  const onLayout = vi.fn();
  render(
    <Toolbar
      messages={defaultMessages("en")}
      tool="select"
      zoom={1}
      parts={[
        { id: "p1", label: "1 · Start" },
        { id: "p2", label: "2 · Bodies" },
      ]}
      minimap={false}
      onTool={() => {}}
      onAddNote={() => {}}
      onFit={() => {}}
      onJump={onJump}
      onLayout={onLayout}
      canArrangeSelection={false}
      canUndoLayout={false}
      onUndoLayout={() => {}}
      onToggleMinimap={() => {}}
      {...over}
    />,
  );
  return { onJump, onLayout };
}

describe("toolbar menus (no native select)", () => {
  it("renders no native <select>", () => {
    setup();
    expect(document.querySelector("select")).toBeNull();
  });

  it("jumps to the picked part and keeps the trigger label", async () => {
    const { onJump } = setup();
    const trigger = screen.getByRole("button", { name: "Jump to part" });
    await userEvent.click(trigger);
    await userEvent.click(await screen.findByRole("menuitem", { name: "2 · Bodies" }));
    expect(onJump).toHaveBeenCalledWith("p2");
    expect(trigger).toHaveTextContent("Jump to part");
  });

  it("works from the keyboard and skips the disabled entry", async () => {
    const { onLayout } = setup();
    screen.getByRole("button", { name: "Arrange" }).focus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByRole("menuitem", { name: "Arrange selection" })).toHaveAttribute(
      "aria-disabled",
      "true",
    );
    await userEvent.keyboard("{Enter}"); // first entry is highlighted
    expect(onLayout).toHaveBeenCalledWith("parts");
  });
});
