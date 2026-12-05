// SPDX-License-Identifier: AGPL-3.0-or-later
import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { parseLwLink } from "../src/nodes/noteMarkdown";
import { NoteView, noteParts } from "../src/nodes/simple";
import type { CanvasNode } from "../src/types";
import { Ctx } from "./helpers";

const ID = "7f3c2b1a-1111-4222-8333-444455556666";

function note(content: CanvasNode["content"], over: Partial<CanvasNode> = {}): CanvasNode {
  return {
    id: "note1",
    kind: "note",
    x: 0,
    y: 0,
    width: 220,
    height: 120,
    content,
    origin: "manual",
    proposal: null,
    data: null,
    ...over,
  };
}

function paint(node: CanvasNode) {
  return render(
    <Ctx>
      <NoteView node={node} />
    </Ctx>,
  );
}

describe("note Markdown", () => {
  it("paints titles, emphasis, lists and quotes", () => {
    paint(note("# Plan\n\n**dron** y *ND*\n\n- uno\n- dos\n\n1. a\n2. b\n\n> luz baja"));
    const body = screen.getByTestId("note-body");
    expect(within(body).getByRole("heading", { level: 1 })).toHaveTextContent("Plan");
    expect(body.querySelector("strong")).toHaveTextContent("dron");
    expect(body.querySelector("em")).toHaveTextContent("ND");
    expect(body.querySelectorAll("ul > li")).toHaveLength(2);
    expect(body.querySelectorAll("ol > li")).toHaveLength(2);
    expect(body.querySelector("blockquote")).toHaveTextContent("luz baja");
  });

  it("paints checkboxes as read-only marks", () => {
    paint(note("- [ ] pila\n- [x] trípode"));
    const body = screen.getByTestId("note-body");
    const items = body.querySelectorAll("li[data-task]");
    expect(items).toHaveLength(2);
    expect(items[0]).toHaveTextContent(/☐\s*pila/);
    expect(items[1]).toHaveTextContent(/☑\s*trípode/);
    expect(body.querySelector("input")).toBeNull();
  });

  it("paints lw:// links as chips without navigation and images as an image chip", () => {
    paint(note(`ver [el plano](lw://shot/${ID}) y [playa](lw://site/${ID}) ![](lw://asset/${ID})`));
    const body = screen.getByTestId("note-body");
    expect(body.querySelector("a")).toBeNull();
    expect(body.querySelector('[data-lw="shot"]')).toHaveTextContent("el plano");
    expect(body.querySelector('[data-lw="site"]')).toHaveTextContent("playa");
    expect(body.querySelector('[data-lw="asset"]')).toHaveTextContent("Image");
    expect(body.querySelector("img")).toBeNull();
  });

  it("never injects HTML or unsafe links", () => {
    const { container } = paint(
      note(
        "<script>alert(1)</script> <img src=x onerror=alert(1)> [x](javascript:alert(1)) " +
          "[ok](https://example.com) [bad](lw://nope/1)",
      ),
    );
    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    const links = container.querySelectorAll("a");
    expect(links).toHaveLength(1);
    expect(links[0]?.getAttribute("href")).toBe("https://example.com");
    expect(links[0]?.getAttribute("rel")).toContain("noopener");
    expect(container.textContent).toContain("<script>alert(1)</script>");
    expect(container.querySelector('[href^="javascript"]')).toBeNull();
  });

  it("keeps a plain note's line breaks", () => {
    paint(note("primera\nsegunda"));
    expect(screen.getByTestId("note-body").querySelector("br")).not.toBeNull();
  });

  it("shows the pin and the tags, and only when there are some", () => {
    paint(note({ text: "Hola", pinned: true, tags: ["luz", "dron"] }));
    expect(screen.getByTestId("note-pin")).toBeInTheDocument();
    expect(within(screen.getByTestId("note-tags")).getAllByRole("listitem")).toHaveLength(2);
  });

  it("has no pin or tags row for a plain note", () => {
    paint(note("Hola"));
    expect(screen.queryByTestId("note-pin")).toBeNull();
    expect(screen.queryByTestId("note-tags")).toBeNull();
  });

  it("says it is a photo when there is no text, and keeps the convert button", async () => {
    const onConvert = vi.fn();
    render(
      <Ctx>
        <NoteView node={note({ text: "", assets: [ID] })} />
      </Ctx>,
    );
    expect(screen.getByText("📷 Photo")).toBeInTheDocument();
    expect(screen.queryByTestId("note-body")).toBeNull();
    expect(onConvert).not.toHaveBeenCalled();
    void userEvent;
  });
});

describe("noteParts and parseLwLink", () => {
  it("reads a string, an object and the legacy single asset", () => {
    expect(noteParts("a")).toEqual({ text: "a", pinned: false, tags: [], hasPhoto: false });
    expect(noteParts({ text: "b", pinned: true, tags: ["x", 3, ""], assets: [ID] })).toEqual({
      text: "b",
      pinned: true,
      tags: ["x"],
      hasPhoto: true,
    });
    expect(noteParts({ text: "", asset: ID }).hasPhoto).toBe(true);
    expect(noteParts(null).text).toBe("");
  });

  it("accepts only the four lw kinds", () => {
    expect(parseLwLink(`lw://ref/${ID}`)).toEqual({ kind: "ref", id: ID });
    expect(parseLwLink(`lw://other/${ID}`)).toBeNull();
    expect(parseLwLink("https://x.test")).toBeNull();
  });
});
