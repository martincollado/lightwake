// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { AskBar, askFailureOf } from "../src/AskBar";
import { defaultMessages } from "../src/i18n";

const messages = defaultMessages("en");

describe("what a failed request is", () => {
  it("reads the problem the host's API threw: a refusal, a check that could not run, or a failure", () => {
    expect(askFailureOf({ code: "guardrail_blocked", context: { reason: "secrets" } })).toEqual({
      kind: "blocked",
      reason: "secrets",
    });
    expect(askFailureOf({ code: "guardrail_blocked" })).toEqual({ kind: "blocked", reason: null });
    expect(
      askFailureOf({ code: "guardrail_blocked", context: { reason: "AWS_ACCESS_KEY" } }),
    ).toEqual({ kind: "blocked", reason: null }); // anything but the two coarse words is dropped
    expect(askFailureOf({ code: "guardrail_error" })).toEqual({ kind: "notChecked" });
    expect(askFailureOf({ code: "provider_error" })).toEqual({ kind: "failed" });
    expect(askFailureOf(new Error("x"))).toEqual({ kind: "failed" });
    expect(askFailureOf(null)).toEqual({ kind: "failed" });
  });
});

describe("AskBar when a guardrail answers", () => {
  it("a blocked request says why inside the bar, and «Edit the message» brings the text back", async () => {
    const onSubmit = vi.fn();
    const { rerender } = render(
      <AskBar messages={messages} selectionCount={0} onSubmit={onSubmit} />,
    );
    const input = screen.getByRole("textbox");
    await userEvent.type(input, "use my key{Enter}");
    expect(onSubmit).toHaveBeenCalledWith("use my key");
    expect(input).toHaveValue(""); // cleared on submit, as always
    rerender(
      <AskBar
        messages={messages}
        selectionCount={0}
        onSubmit={onSubmit}
        error
        failure={{ kind: "blocked", reason: "secrets" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("looks like it contains a key or a token");
    expect(screen.queryByText(messages.ask.error)).not.toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Edit the message" }));
    expect(screen.getByRole("textbox")).toHaveValue("use my key");
    expect(screen.getByRole("textbox")).toHaveFocus();
  });

  it("a check that could not run offers «Try again», which sends the same request", async () => {
    const onSubmit = vi.fn();
    const { rerender } = render(
      <AskBar messages={messages} selectionCount={0} onSubmit={onSubmit} />,
    );
    await userEvent.type(screen.getByRole("textbox"), "hello{Enter}");
    rerender(
      <AskBar
        messages={messages}
        selectionCount={0}
        onSubmit={onSubmit}
        error
        failure={{ kind: "notChecked" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("could not be checked");
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(onSubmit).toHaveBeenLastCalledWith("hello");
    expect(onSubmit).toHaveBeenCalledTimes(2);
  });

  it("a plain failure keeps the old line and no action", () => {
    render(
      <AskBar
        messages={messages}
        selectionCount={0}
        onSubmit={() => {}}
        error
        failure={{ kind: "failed" }}
      />,
    );
    expect(screen.getByRole("alert")).toHaveTextContent(messages.ask.error);
    expect(screen.queryByRole("button", { name: "Edit the message" })).not.toBeInTheDocument();
  });
});
