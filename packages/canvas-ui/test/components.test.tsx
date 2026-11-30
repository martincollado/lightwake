// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { defaultMessages } from "../src/i18n";
import { ShotCardView } from "../src/nodes/ShotCard";
import { ProposalPanel } from "../src/ProposalPanel";
import { RealityBadge } from "../src/RealityBadge";
import type { Proposal, Reality } from "../src/types";
import { Ctx, shotNode } from "./helpers";

describe("RealityBadge", () => {
  const cases: [Reality, string][] = [
    ["safe", "SAFE"],
    ["permit", "PERMIT"],
    ["to_check", "TO CHECK"],
    ["changed", "CHANGED"],
  ];
  it.each(cases)("%s renders icon, label and colour", (reality, label) => {
    const { container } = render(
      <Ctx>
        <RealityBadge reality={reality} />
      </Ctx>,
    );
    const badge = screen.getByTestId("reality-badge");
    expect(badge).toHaveTextContent(label);
    expect(container.querySelector("svg")).not.toBeNull();
    expect(badge.style.color).toMatch(/var\(--(ok|info|warn|fg-muted)\)/);
  });
});

describe("ghost nodes (proposal != null)", () => {
  it("gets the dashed accent style and the PROPOSAL label", () => {
    render(
      <Ctx>
        <ShotCardView node={shotNode({ proposal: "p1" })} />
      </Ctx>,
    );
    const card = screen.getByTestId("shot-card");
    expect(card).toHaveAttribute("data-ghost", "true");
    expect(card.className).toContain("border-dashed");
    expect(card.className).toContain("var(--accent)");
    expect(within(card).getByTestId("proposal-label")).toHaveTextContent("PROPOSAL");
  });

  it("a normal node is not a ghost", () => {
    render(
      <Ctx>
        <ShotCardView node={shotNode()} />
      </Ctx>,
    );
    const card = screen.getByTestId("shot-card");
    expect(card).not.toHaveAttribute("data-ghost");
    expect(screen.queryByTestId("proposal-label")).toBeNull();
  });
});

describe("semantic zoom", () => {
  it("shows the full card at normal zoom and a compact block when zoomed out", () => {
    const node = shotNode({}, { reality: "permit" });
    const { rerender } = render(
      <Ctx compact={false}>
        <ShotCardView node={node} />
      </Ctx>,
    );
    expect(screen.getByTestId("shot-card")).toBeInTheDocument();
    expect(screen.getByText("A boat leaves the quiet harbour")).toBeInTheDocument();

    rerender(
      <Ctx compact>
        <ShotCardView node={node} />
      </Ctx>,
    );
    expect(screen.queryByTestId("shot-card")).toBeNull();
    expect(screen.queryByText("A boat leaves the quiet harbour")).toBeNull();
    const compact = screen.getByTestId("shot-compact");
    expect(compact).toHaveTextContent("1.1");
    expect(within(compact).getByTestId("reality-stripe")).toHaveAttribute("data-reality", "permit");
  });
});

const proposal: Proposal = {
  id: "p1",
  summary: "Add a plan B for the lighthouse shot",
  criteria: ["Light with a time"],
  estimated_cost: 0.21,
  changes: [
    { op: "create_shot", data: {}, why: "Alternative of 1.3", paid: false, title: "New shot 1.3b" },
    { op: "create_cue", data: {}, why: "Waves on the rocks", paid: false, title: "New sound cue" },
    {
      op: "generate_frame",
      data: {},
      why: "Frame for 1.3b",
      paid: true,
      title: "Frame for 1.3b",
      cost: 0.21,
    },
  ],
};

describe("ProposalPanel", () => {
  it("never preselects paid changes and labels them with their cost", () => {
    render(
      <ProposalPanel
        proposal={proposal}
        locale="en"
        messages={defaultMessages("en")}
        onAccept={() => {}}
        onDiscard={() => {}}
      />,
    );
    const boxes = screen.getAllByRole("checkbox") as HTMLInputElement[];
    expect(boxes.map((b) => b.checked)).toEqual([true, true, false]);
    expect(boxes[2]).toBeDisabled();
    expect(screen.getByTestId("paid-label")).toHaveTextContent("$0.21");
    expect(screen.getByRole("button", { name: "Accept 2 changes" })).toBeEnabled();
  });

  it("accepts only the checked unpaid change indexes", async () => {
    const onAccept = vi.fn();
    render(
      <ProposalPanel
        proposal={proposal}
        locale="en"
        messages={defaultMessages("en")}
        onAccept={onAccept}
        onDiscard={() => {}}
      />,
    );
    await userEvent.click(screen.getByLabelText(/New sound cue/));
    await userEvent.click(screen.getByRole("button", { name: "Accept 1 change" }));
    expect(onAccept).toHaveBeenCalledWith([0]);
  });

  it("cannot accept a paid change even if the proposal marks everything as paid", () => {
    const onlyPaid: Proposal = { ...proposal, changes: proposal.changes.slice(2) };
    render(
      <ProposalPanel
        proposal={onlyPaid}
        locale="en"
        messages={defaultMessages("en")}
        onAccept={() => {}}
        onDiscard={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: "Select changes to accept" })).toBeDisabled();
  });
});

describe("photo shots (ADR-007)", () => {
  it("shows orientation, takes and delivery in place of the screen time", () => {
    render(
      <Ctx>
        <ShotCardView
          node={shotNode(
            {},
            {
              start_s: null,
              end_s: null,
              orientation: "portrait",
              takes_target: 5,
              delivery_target: "instagram_story",
              delivery: "9:16",
            },
          )}
        />
      </Ctx>,
    );
    expect(screen.getByTestId("photo-line")).toHaveTextContent(
      "Portrait · 5 takes · Instagram story 9:16",
    );
  });

  it("speaks Spanish and leaves the line out when nothing is set", () => {
    const { rerender } = render(
      <Ctx locale="es">
        <ShotCardView node={shotNode({}, { orientation: "square", takes_target: 2 })} />
      </Ctx>,
    );
    expect(screen.getByTestId("photo-line")).toHaveTextContent("Cuadrada · 2 tomas");
    rerender(
      <Ctx locale="es">
        <ShotCardView node={shotNode()} />
      </Ctx>,
    );
    expect(screen.queryByTestId("photo-line")).toBeNull();
  });
});
