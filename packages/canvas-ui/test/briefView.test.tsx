// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { LiveViewView } from "../src/nodes/LiveViews";
import type { CanvasNode, ViewContent } from "../src/types";
import { Ctx } from "./helpers";

const node = (content: ViewContent): CanvasNode => ({
  id: "n1",
  kind: "view",
  x: 0,
  y: 0,
  width: 380,
  height: 300,
  content,
  origin: "manual",
  proposal: null,
  data: null,
});

describe("the Brief live view (E82)", () => {
  it("shows the client, the objective, only three key points and the deliverables", () => {
    render(
      <Ctx>
        <LiveViewView
          node={node({
            view: "brief",
            client: "Turismo Costa Norte",
            objective: "Que quien lo vea quiera ir",
            key_points: ["uno", "dos", "tres", "cuatro"],
            deliverables: ["16:9 · 60 s", "9:16 · 30 s"],
            href: "/p/faro/brief",
            edited: "hoy, 10:12",
          })}
        />
      </Ctx>,
    );
    const view = screen.getByTestId("view-brief");
    expect(view).toHaveTextContent("Turismo Costa Norte");
    expect(
      within(view)
        .getAllByRole("listitem")
        .map((li) => li.textContent),
    ).toEqual(["uno", "dos", "tres", "16:9 · 60 s", "9:16 · 30 s"]);
    expect(within(view).getByRole("link")).toHaveAttribute("href", "/p/faro/brief");
    expect(view).toHaveTextContent("hoy, 10:12");
  });

  it("says it is still to be written, and never invents a value", () => {
    render(
      <Ctx>
        <LiveViewView node={node({ view: "brief", empty: true })} />
      </Ctx>,
    );
    const view = screen.getByTestId("view-brief");
    expect(view).toHaveTextContent(/to be written|por escribir/i);
    expect(within(view).queryAllByRole("listitem")).toHaveLength(0);
  });

  it("calls a self-initiated piece by that name when there is no client", () => {
    render(
      <Ctx>
        <LiveViewView node={node({ view: "brief", self_initiated: true, objective: "Contar" })} />
      </Ctx>,
    );
    expect(screen.getByTestId("view-brief")).toHaveTextContent(/self-initiated|propio/i);
  });
});
