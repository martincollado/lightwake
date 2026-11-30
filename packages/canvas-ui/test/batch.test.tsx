// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AskBar } from "../src/AskBar";
import { BatchBar } from "../src/BatchBar";
import { defaultMessages } from "../src/i18n";

describe("BatchBar", () => {
  it("says removing never deletes shots and delegates frame generation to the host", async () => {
    const onGenerateFrames = vi.fn();
    const onRemove = vi.fn();
    render(
      <BatchBar
        messages={defaultMessages("en")}
        shotCount={4}
        onGroup={() => {}}
        onCheckReality={() => {}}
        onGenerateFrames={onGenerateFrames}
        onRemove={onRemove}
      />,
    );
    expect(
      screen.getByText("Removing from the canvas never deletes the shots."),
    ).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: /Generate 4 frames/ }));
    expect(onGenerateFrames).toHaveBeenCalledTimes(1);
    await userEvent.click(screen.getByRole("button", { name: /Remove from canvas/ }));
    expect(onRemove).toHaveBeenCalledTimes(1);
    // The host gave no map handler: the action is disabled, not hidden.
    expect(screen.getByRole("button", { name: /Map/ })).toBeDisabled();
  });
});

describe("AskBar", () => {
  it("shows the context chip and focuses on Ctrl+K", async () => {
    const onSubmit = vi.fn();
    const { rerender } = render(
      <AskBar messages={defaultMessages("en")} selectionCount={0} onSubmit={onSubmit} />,
    );
    expect(screen.getByTestId("context-chip")).toHaveTextContent("Whole board");
    rerender(<AskBar messages={defaultMessages("en")} selectionCount={3} onSubmit={onSubmit} />);
    expect(screen.getByTestId("context-chip")).toHaveTextContent("Selection: 3 nodes");
    await userEvent.keyboard("{Control>}k{/Control}");
    const input = screen.getByRole("textbox");
    expect(input).toHaveFocus();
    await userEvent.type(input, "add a plan B{Enter}");
    expect(onSubmit).toHaveBeenCalledWith("add a plan B");
  });
});
