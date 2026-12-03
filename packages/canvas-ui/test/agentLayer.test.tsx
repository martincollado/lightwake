// SPDX-License-Identifier: AGPL-3.0-or-later
import { act, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { CanvasApi } from "../src/api";
import { ShotCardView } from "../src/nodes/ShotCard";
import { ProjectCanvas } from "../src/ProjectCanvas";
import type { CanvasPeer, CanvasView } from "../src/types";
import { Ctx, shotNode } from "./helpers";

function makeApi(view: () => CanvasView): CanvasApi {
  const nothing = async () => {};
  return {
    getCanvas: async () => structuredClone(view()),
    placeNodes: nothing,
    addEdges: nothing,
    moveNodes: nothing,
    removeNode: nothing,
    removeEdge: nothing,
    layout: nothing,
    ask: async () => ({ id: "p", summary: "", criteria: [], estimated_cost: null, changes: [] }),
    acceptProposal: nothing,
    discardProposal: nothing,
    subscribe: () => () => {},
  };
}

const VIEW: CanvasView = {
  canvas: { id: "c1", name: "Ideas", viewport: { x: 0, y: 0, zoom: 1 } },
  nodes: [
    shotNode({ id: "a", x: 0, y: 0 }, { code: "1.1" }),
    shotNode({ id: "b", x: 400, y: 0 }, { code: "1.2" }),
  ],
  edges: [],
};

const claude = (
  over: Partial<CanvasPeer> = {},
  activity?: Partial<NonNullable<CanvasPeer["agent"]>>,
): CanvasPeer => ({
  id: "agent:g1:s1",
  user: "u-lucia",
  name: "Claude",
  image: null,
  color: 4,
  cursor: null,
  selection: [],
  viewport: null,
  agent: {
    behalf: "Lucía Ferrer",
    updatedAt: Date.now(),
    activity: {
      status: "working",
      tool: "move_shots",
      label: "Moving 3 shots",
      targets: ["a", "b"],
    },
    ...activity,
  },
  ...over,
});

function media(over: { wide?: boolean; reduce?: boolean }) {
  vi.stubGlobal("matchMedia", (q: string) => ({
    matches: q.includes("reduce")
      ? Boolean(over.reduce)
      : q.includes("min-width")
        ? over.wide !== false
        : false,
    media: q,
    addEventListener() {},
    removeEventListener() {},
    addListener() {},
    removeListener() {},
    onchange: null,
    dispatchEvent: () => false,
  }));
}

afterEach(() => vi.unstubAllGlobals());

describe("agent cursor", () => {
  it("shows «Claude · for Lucía», the action, the colour of the person, at the centre of its targets", async () => {
    media({});
    render(<ProjectCanvas api={makeApi(() => VIEW)} locale="en" peers={[claude()]} />);
    const cursor = await screen.findByTestId("agent-cursor");
    expect(within(cursor).getByTestId("agent-byline")).toHaveTextContent("Claude · for Lucía");
    expect(within(cursor).getByTestId("agent-action")).toHaveTextContent("Moving 3 shots");
    expect(cursor).toHaveAttribute("data-idle", "false");
    expect(cursor.style.opacity).toBe("1");
    // nodes are 220 x 190: centres (110,95) and (510,95) -> (310,95)
    expect(cursor.style.transform).toContain("translate(310px, 95px)");
    expect(cursor.style.transition).toContain("600ms");
    expect(within(cursor).getByTestId("agent-byline").style.background).toBe("var(--presence-5)");
  });

  it("jumps with reduced motion", async () => {
    media({ reduce: true });
    render(<ProjectCanvas api={makeApi(() => VIEW)} locale="en" peers={[claude()]} />);
    expect((await screen.findByTestId("agent-cursor")).style.transition).toBe("none");
  });

  it("goes to 60 % with «Waiting · 40 s ago» after 30 s of silence", async () => {
    media({});
    vi.useFakeTimers({ toFake: ["Date", "setInterval", "clearInterval"] });
    try {
      const p = claude({}, { updatedAt: Date.now() - 40_000 });
      render(<ProjectCanvas api={makeApi(() => VIEW)} locale="en" peers={[p]} />);
      const cursor = await screen.findByTestId("agent-cursor");
      expect(cursor).toHaveAttribute("data-idle", "true");
      expect(cursor.style.opacity).toBe("0.6");
      expect(within(cursor).getByTestId("agent-action")).toHaveTextContent("Waiting · 40 s ago");
      expect(screen.queryByTestId("agent-halo")).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("has no cursor and no strip on a phone, but still the halo", async () => {
    media({ wide: false });
    render(<ProjectCanvas api={makeApi(() => VIEW)} locale="en" peers={[claude()]} />);
    await waitFor(() => expect(screen.getAllByTestId("agent-halo")).toHaveLength(2));
    expect(screen.queryByTestId("agent-cursor")).toBeNull();
    expect(screen.queryByTestId("agent-strip")).toBeNull();
  });

  it("is never drawn as a person's cursor", async () => {
    media({});
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        peers={[claude({ cursor: { x: 5, y: 5 } })]}
      />,
    );
    await screen.findByTestId("agent-cursor");
    expect(screen.queryByTestId("remote-cursor")).toBeNull();
  });
});

describe("agent halo", () => {
  it("rings each target in the colour while it works, with the glow", async () => {
    media({});
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        peers={[
          claude(
            {},
            { activity: { status: "working", tool: "t", label: "x", targets: ["a", "gone"] } },
          ),
        ]}
      />,
    );
    const halos = await screen.findAllByTestId("agent-halo");
    expect(halos).toHaveLength(1);
    expect(halos[0]).toHaveAttribute("data-node", "a");
    expect(halos[0]?.style.boxShadow).toContain("0 0 0 2px var(--presence-5)");
    expect(halos[0]?.style.boxShadow).toContain(
      "color-mix(in srgb, var(--presence-5) 35%, transparent)",
    );
  });

  it("is removed when it goes idle", async () => {
    media({});
    const api = makeApi(() => VIEW);
    const { rerender } = render(<ProjectCanvas api={api} locale="en" peers={[claude()]} />);
    await screen.findAllByTestId("agent-halo");
    const idle = claude({}, { activity: { status: "idle", tool: "", label: "", targets: ["a"] } });
    rerender(<ProjectCanvas api={api} locale="en" peers={[idle]} />);
    await waitFor(() => expect(screen.queryByTestId("agent-halo")).toBeNull());
  });
});

describe("activity strip", () => {
  it("lists the actions seen, newest first and highlighted, and folds", async () => {
    media({});
    const api = makeApi(() => VIEW);
    const step = (label: string) =>
      claude({}, { activity: { status: "working", tool: "t", label, targets: ["a"] } });
    const { rerender } = render(<ProjectCanvas api={api} locale="en" peers={[step("One")]} />);
    for (const l of ["Two", "Three", "Four", "Five", "Six", "Seven"])
      rerender(<ProjectCanvas api={api} locale="en" peers={[step(l)]} />);
    const strip = await screen.findByTestId("agent-strip");
    const items = within(strip).getAllByTestId("agent-strip-item");
    expect(items.map((i) => i.textContent?.replace(/(now|\d+ s ago)$/, ""))).toEqual([
      "Seven",
      "Six",
      "Five",
      "Four",
      "Three",
    ]);
    expect(items[0]).toHaveAttribute("data-current", "true");
    expect(items[1]).not.toHaveAttribute("data-current");
    expect(within(strip).getByText("What Claude is doing")).toBeInTheDocument();
    const toggle = within(strip).getByRole("button");
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    act(() => toggle.click());
    expect(within(strip).queryAllByTestId("agent-strip-item")).toHaveLength(0);
  });
});

describe("following an agent", () => {
  it("keys on the peer id, shows the square avatar and «Following Claude · for Lucía»", async () => {
    media({});
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        peers={[claude()]}
        followingUser="agent:g1:s1"
      />,
    );
    const banner = await screen.findByTestId("follow-banner");
    expect(banner).toHaveTextContent("Following Claude · for Lucía");
    expect(banner).toHaveTextContent("Moving 3 shots");
    expect(within(banner).getByTestId("follow-agent-avatar")).toBeInTheDocument();
  });

  it("does not follow an agent by the user it acts for", async () => {
    media({});
    render(
      <ProjectCanvas
        api={makeApi(() => VIEW)}
        locale="en"
        peers={[claude()]}
        followingUser="u-lucia"
      />,
    );
    await screen.findByTestId("agent-cursor");
    expect(screen.queryByTestId("follow-banner")).toBeNull();
  });
});

describe("targets by row id", () => {
  it("puts the cursor and the halo on the node that stands for a row an agent names", async () => {
    media({});
    const view: CanvasView = {
      ...VIEW,
      nodes: [
        shotNode({ id: "a", x: 0, y: 0, ref: "shot-row-1" }, { code: "1.1" }),
        shotNode({ id: "b", x: 400, y: 0, ref: "shot-row-2" }, { code: "1.2" }),
      ],
    };
    const p = claude(
      {},
      { activity: { status: "working", tool: "t", label: "x", targets: ["shot-row-2"] } },
    );
    render(<ProjectCanvas api={makeApi(() => view)} locale="en" peers={[p]} />);
    const halo = await screen.findByTestId("agent-halo");
    expect(halo.style.left).toBe("400px"); // the box of node b
    expect((await screen.findByTestId("agent-cursor")).style.transform).toContain(", 95px)"); // y of node b
  });

  it("an agent that has said nothing yet waits, plainly, without counting from 1970", async () => {
    media({});
    const p = claude({}, { updatedAt: 0, activity: null });
    render(<ProjectCanvas api={makeApi(() => VIEW)} locale="en" peers={[p]} />);
    expect(await screen.findByTestId("agent-action")).toHaveTextContent(/^Waiting$/);
  });
});

describe("typing reveal", () => {
  const write = (ids: string[] | null = null) => [
    { at: Date.now(), name: "Claude", behalf: "Lucía", ids },
  ];
  const card = (what: string, agentWrites: ReturnType<typeof write>, ref = "row-1") => (
    <Ctx agentWrites={agentWrites}>
      <ShotCardView node={shotNode({ ref }, { what })} />
    </Ctx>
  );

  it("types the new text of a card after an agent event and says who wrote it", async () => {
    media({});
    const { rerender } = render(card("old text", write(["row-1"])));
    expect(screen.queryByTestId("agent-written-by")).toBeNull();
    rerender(card("a brand new sentence written by the agent", write(["row-1"])));
    // typed: the whole sentence is not there on the first frame
    expect(screen.queryByText("a brand new sentence written by the agent")).toBeNull();
    expect(screen.getByTestId("agent-written-by")).toHaveTextContent(
      "Written by Claude (for Lucía)",
    );
    await waitFor(
      () =>
        expect(screen.getByText("a brand new sentence written by the agent")).toBeInTheDocument(),
      { timeout: 2500 },
    );
  });

  it("shows the text at once, with the attribution, under reduced motion", () => {
    media({ reduce: true });
    const { rerender } = render(card("old text", write()));
    rerender(card("brand new", write()));
    expect(screen.getByText("brand new")).toBeInTheDocument();
    expect(screen.getByTestId("agent-written-by")).toBeInTheDocument();
  });

  it("leaves a card alone when the agent event names other rows (a person's own edit)", () => {
    media({});
    const { rerender } = render(card("old text", write(["row-9"])));
    rerender(card("brand new", write(["row-9"])));
    expect(screen.getByText("brand new")).toBeInTheDocument();
    expect(screen.queryByTestId("agent-written-by")).toBeNull();
  });

  it("does nothing when there is no agent event at all", () => {
    media({});
    const { rerender } = render(card("old text", []));
    rerender(card("brand new", []));
    expect(screen.getByText("brand new")).toBeInTheDocument();
    expect(screen.queryByTestId("agent-written-by")).toBeNull();
  });
});
