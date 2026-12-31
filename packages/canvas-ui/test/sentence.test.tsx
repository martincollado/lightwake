// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { boardOverview, isBoardProposal } from "../src/board";
import { FromSentence } from "../src/FromSentence";
import { defaultMessages, flattenKeys } from "../src/i18n";
import { ProposalPanel } from "../src/ProposalPanel";
import type { Proposal, ProposalChange } from "../src/types";

const en = defaultMessages("en");
const es = defaultMessages("es");

describe("FromSentence (E25 empty state)", () => {
  it("shows the big sentence box with its label, title and hint", () => {
    render(<FromSentence messages={es} onSubmit={() => {}} />);
    expect(screen.getByText("PIDE AL LIENZO · TABLERO VACÍO")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "Cuenta el proyecto en una frase" }),
    ).toBeInTheDocument();
    expect(screen.getByRole("textbox")).toHaveFocus();
    expect(screen.getByRole("button", { name: "Proponer el tablero" })).toBeDisabled();
  });

  it("sends the trimmed sentence with Enter and keeps Shift+Enter for a new line", async () => {
    const onSubmit = vi.fn();
    render(<FromSentence messages={en} onSubmit={onSubmit} />);
    const box = screen.getByRole("textbox");
    await userEvent.type(box, "  A 3 minute film  {Shift>}{Enter}{/Shift}more");
    expect(onSubmit).not.toHaveBeenCalled();
    await userEvent.type(box, "{Enter}");
    expect(onSubmit).toHaveBeenCalledTimes(1);
    expect(onSubmit).toHaveBeenCalledWith("A 3 minute film  \nmore");
  });

  it("sends with the button too, and never an empty sentence", async () => {
    const onSubmit = vi.fn();
    render(<FromSentence messages={en} onSubmit={onSubmit} />);
    await userEvent.type(screen.getByRole("textbox"), "   {Enter}");
    expect(onSubmit).not.toHaveBeenCalled();
    await userEvent.type(screen.getByRole("textbox"), "x y z");
    await userEvent.click(screen.getByRole("button", { name: "Propose the board" }));
    expect(onSubmit).toHaveBeenCalledWith("x y z");
  });

  it("while busy it locks the box and lists the streamed steps, the last one active", () => {
    render(
      <FromSentence
        messages={en}
        initial="my sentence"
        busy
        steps={[
          { id: "reading_project", text: "Reading the project" },
          { id: "structuring", text: "Sketching the whole structure" },
        ]}
        onSubmit={() => {}}
      />,
    );
    expect(screen.getByRole("textbox")).toBeDisabled();
    expect(screen.getByRole("textbox")).toHaveValue("my sentence");
    const steps = within(screen.getByTestId("from-sentence-steps")).getAllByRole("listitem");
    expect(steps.map((s) => s.textContent)).toEqual([
      "Reading the project",
      "Sketching the whole structure",
    ]);
    expect(steps.map((s) => s.getAttribute("data-state"))).toEqual(["done", "active"]);
    expect(screen.getByRole("button", { name: "Propose the board" })).toBeDisabled();
  });

  it("before the first step it still says that it works", () => {
    render(<FromSentence messages={es} busy initial="algo" steps={[]} onSubmit={() => {}} />);
    expect(screen.getByText("Esbozando el tablero")).toBeInTheDocument();
  });

  it("shows the assistant's question, or a failure as an alert", () => {
    const { rerender } = render(
      <FromSentence
        messages={en}
        notice={{ kind: "reply", text: "Tell me more." }}
        onSubmit={() => {}}
      />,
    );
    expect(screen.getByRole("status")).toHaveTextContent("Tell me more.");
    rerender(<FromSentence messages={en} notice={{ kind: "reply" }} onSubmit={() => {}} />);
    expect(screen.getByRole("status")).toHaveTextContent(en.sentence.tooShort);
    rerender(<FromSentence messages={en} notice={{ kind: "error" }} onSubmit={() => {}} />);
    expect(screen.getByRole("alert")).toHaveTextContent(en.sentence.error);
  });
});

const change = (op: string, data: Record<string, unknown> = {}, extra = {}): ProposalChange => ({
  op,
  data,
  why: "because",
  paid: false,
  ...extra,
});

const BOARD: ProposalChange[] = [
  change("update_project", {
    angle: "Dawn",
    contrasts: ["Dark versus light", "Voice versus real sound"],
    target_duration_s: 180,
  }),
  change("create_part", { order: 1, name: "One", start_s: 0 }),
  change("create_part", { order: 2, name: "Two", start_s: 90 }),
  change("create_location", { name: "Harbour", notes: "To check" }),
  change("upsert_shot", { part: 1, order: 1, what: "A", end_s: 40, voice_block: "V1" }),
  change("upsert_shot", { part: 1, order: 2, what: "B", end_s: 90 }),
  change("upsert_shot", { part: 2, order: 1, what: "C", end_s: 180, voice_block: "V2" }),
];

describe("boardOverview", () => {
  it("counts parts, shots, places, voice slots and the target length", () => {
    expect(isBoardProposal(BOARD)).toBe(true);
    expect(boardOverview(BOARD)).toEqual({
      vision: true,
      contrasts: 2,
      parts: 2,
      shots: 3,
      places: 1,
      voiceSlots: 2,
      durationS: 180,
    });
  });

  it("falls back to where the last shot ends, and a plain proposal is not a board", () => {
    const noLength = BOARD.slice(1).map((c) => c);
    expect(boardOverview(noLength).durationS).toBe(180);
    expect(boardOverview(noLength).vision).toBe(false);
    expect(isBoardProposal([change("add_note", { text: "x" })])).toBe(false);
  });
});

describe("ProposalPanel for a whole board", () => {
  const proposal: Proposal = {
    id: "p1",
    summary: "Whole structure from your sentence.",
    criteria: [],
    estimated_cost: null,
    changes: BOARD,
  };
  const panel = (over: Partial<Parameters<typeof ProposalPanel>[0]> = {}) =>
    render(
      <ProposalPanel
        proposal={proposal}
        locale="en"
        messages={en}
        onAccept={() => {}}
        onDiscard={() => {}}
        {...over}
      />,
    );

  it("summarises the board like the approved screen and hides the list until asked", async () => {
    panel();
    expect(screen.getByText("PROPOSAL · NEW BOARD")).toBeInTheDocument();
    expect(
      screen.getByRole("heading", { name: "From one sentence to 3 shots" }),
    ).toBeInTheDocument();
    const overview = screen.getByTestId("board-overview");
    expect(within(overview).getByText("idea in one sentence and 2 contrasts")).toBeInTheDocument();
    expect(within(overview).getByText("2 · 3:00")).toBeInTheDocument();
    expect(within(overview).getByText("1, to check")).toBeInTheDocument();
    expect(within(overview).getByText("2 slots, no text")).toBeInTheDocument();
    expect(screen.getByTestId("board-not-done")).toHaveTextContent("It wrote no voice");
    expect(screen.queryAllByRole("checkbox")).toHaveLength(0); // list hidden
    await userEvent.click(screen.getByRole("button", { name: "Review one by one" }));
    expect(screen.getAllByRole("checkbox")).toHaveLength(BOARD.length);
  });

  it("«Accept the board» sends every unpaid change", async () => {
    const onAccept = vi.fn();
    panel({ onAccept });
    await userEvent.click(screen.getByRole("button", { name: "Accept the board" }));
    expect(onAccept).toHaveBeenCalledWith([0, 1, 2, 3, 4, 5, 6]);
  });

  it("accepting piecemeal sends only the checked cards, never a paid or decided one", async () => {
    const onAccept = vi.fn();
    const changes = [
      ...BOARD.slice(0, 5),
      change("upsert_shot", { part: 2, order: 2, what: "paid" }, { paid: true }),
      change("add_note", { text: "done" }, { state: "applied" }),
    ];
    panel({ onAccept, proposal: { ...proposal, changes } });
    await userEvent.click(screen.getByRole("button", { name: "Review one by one" }));
    const boxes = screen.getAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes.map((b) => b.disabled)).toEqual([false, false, false, false, false, true, true]);
    expect(screen.getByTestId("decided-label")).toHaveTextContent("Accepted");
    await userEvent.click(boxes[1] as HTMLInputElement); // not the first part
    await userEvent.click(screen.getByRole("button", { name: "Accept 4 changes" }));
    expect(onAccept).toHaveBeenCalledWith([0, 2, 3, 4]);
  });

  it("offers another version only when the host handles it", async () => {
    const onAnother = vi.fn();
    const { unmount } = panel();
    expect(screen.queryByRole("button", { name: "Ask for another version" })).toBeNull();
    unmount();
    panel({ onAnother });
    await userEvent.click(screen.getByRole("button", { name: "Ask for another version" }));
    expect(onAnother).toHaveBeenCalledTimes(1);
  });

  it("a plain proposal keeps its list and none of the board extras", () => {
    panel({ proposal: { ...proposal, changes: [change("add_note", { text: "x" })] } });
    expect(screen.queryByTestId("board-overview")).toBeNull();
    expect(screen.getAllByRole("checkbox")).toHaveLength(1);
  });
});

describe("catalogue parity for the new texts", () => {
  it("es and en have the same keys", () => {
    expect(flattenKeys(es.sentence).sort()).toEqual(flattenKeys(en.sentence).sort());
    expect(flattenKeys(es.board).sort()).toEqual(flattenKeys(en.board).sort());
  });
});
