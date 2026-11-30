// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { ProjectCanvas } from "../src/ProjectCanvas";
import type { CanvasView, FromSentenceResult, Proposal } from "../src/types";

const SENTENCE_BOX = { name: "Tell the project in one sentence" };

const EMPTY: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: null },
  nodes: [],
  edges: [],
};

const BOARD: Proposal = {
  id: "pb",
  summary: "",
  criteria: [],
  estimated_cost: null,
  changes: [
    { op: "update_project", data: { angle: "Dawn", contrasts: [] }, why: "", paid: false },
    { op: "create_part", data: { order: 1, name: "One" }, why: "", paid: false },
    { op: "upsert_shot", data: { part: 1, order: 1, what: "A" }, why: "", paid: false },
  ],
};

function api(over: Partial<CanvasApi> = {}): CanvasApi {
  const nothing = async () => {};
  return {
    getCanvas: async () => structuredClone(EMPTY),
    placeNodes: nothing,
    addEdges: nothing,
    moveNodes: nothing,
    removeNode: nothing,
    removeEdge: nothing,
    layout: nothing,
    ask: async () => BOARD,
    acceptProposal: nothing,
    discardProposal: nothing,
    subscribe: () => () => {},
    ...over,
  };
}

describe("the empty canvas of an empty project (E25)", () => {
  it("asks for one sentence, sends it, streams the steps and opens the board's proposal", async () => {
    let finish: (r: FromSentenceResult) => void = () => {};
    const fromSentence = vi.fn(
      (_text: string, h: { onStep: (s: { id: string; text: string }) => void }) =>
        new Promise<FromSentenceResult>((resolve) => {
          h.onStep({ id: "structuring", text: "Sketching the whole structure" });
          finish = resolve;
        }),
    );
    render(<ProjectCanvas api={api({ fromSentence })} locale="en" emptyProject />);

    const box = await screen.findByRole("textbox", SENTENCE_BOX);
    await userEvent.type(box, "A 3 minute film about the harbour{Enter}");
    expect(fromSentence).toHaveBeenCalledWith(
      "A 3 minute film about the harbour",
      expect.objectContaining({ onStep: expect.any(Function) }),
    );
    expect(await screen.findByText("Sketching the whole structure")).toBeInTheDocument();
    expect(screen.getByRole("textbox", SENTENCE_BOX)).toBeDisabled();

    finish({ proposal: BOARD, reply: "ok" });
    expect(await screen.findByTestId("board-overview")).toBeInTheDocument();
    expect(screen.queryByTestId("from-sentence")).toBeNull(); // the proposal took its place
  });

  it("accepts the whole board through the proposal panel", async () => {
    const acceptProposal = vi.fn(async () => {});
    const fromSentence = async () => ({ proposal: BOARD, reply: "" });
    render(<ProjectCanvas api={api({ fromSentence, acceptProposal })} locale="en" emptyProject />);
    await userEvent.type(
      await screen.findByRole("textbox", SENTENCE_BOX),
      "film about the harbour{Enter}",
    );
    await userEvent.click(await screen.findByRole("button", { name: "Accept the board" }));
    expect(acceptProposal).toHaveBeenCalledWith("pb", [0, 1, 2]);
  });

  it("«ask for another version» throws the board away and brings the sentence back", async () => {
    const discardProposal = vi.fn(async () => {});
    const fromSentence = async () => ({ proposal: BOARD, reply: "" });
    render(<ProjectCanvas api={api({ fromSentence, discardProposal })} locale="en" emptyProject />);
    await userEvent.type(
      await screen.findByRole("textbox", SENTENCE_BOX),
      "film about the harbour{Enter}",
    );
    await userEvent.click(await screen.findByRole("button", { name: "Ask for another version" }));
    expect(discardProposal).toHaveBeenCalledWith("pb");
    await waitFor(() =>
      expect(screen.getByRole("textbox", SENTENCE_BOX)).toHaveValue("film about the harbour"),
    );
  });

  it("shows the assistant's question when the sentence says too little, and a failure as an alert", async () => {
    const fromSentence = vi
      .fn<NonNullable<CanvasApi["fromSentence"]>>()
      .mockResolvedValueOnce({ proposal: null, reply: "Tell me more." })
      .mockRejectedValueOnce(new Error("cap"));
    render(<ProjectCanvas api={api({ fromSentence })} locale="en" emptyProject />);
    await userEvent.type(await screen.findByRole("textbox", SENTENCE_BOX), "hi{Enter}");
    expect(await screen.findByTestId("from-sentence-notice")).toHaveTextContent("Tell me more.");
    await userEvent.type(screen.getByRole("textbox", SENTENCE_BOX), "{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("could not be proposed");
  });

  it("stays out of the way: not for a project with content, nor without a host handler", async () => {
    const fromSentence = vi.fn();
    const { unmount } = render(
      <ProjectCanvas api={api({ fromSentence })} locale="en" emptyProject={false} />,
    );
    await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
    expect(screen.queryByTestId("from-sentence")).toBeNull();
    unmount();
    render(<ProjectCanvas api={api()} locale="en" emptyProject />);
    await waitFor(() => expect(screen.queryByRole("status")).toBeNull());
    expect(screen.queryByTestId("from-sentence")).toBeNull();
  });
});
