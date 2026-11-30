// SPDX-License-Identifier: AGPL-3.0-or-later
import planos from "../../../fixtures/example/planos.json";
import type { CanvasEdge, CanvasNode, CanvasView, Reality, ShotData } from "../src/types";

// fixtures/example/planos.json is an invented project (see its "nota").
type Plano = (typeof planos.planos)[number];

const REALITY: Record<string, Reality> = {
  seguro: "safe",
  permiso: "permit",
  comprobar: "to_check",
  cambiado: "changed",
};

const FRAMED = new Set(["1.1", "1.2", "2.1"]);
const W = 220;
const H = 190;
const GAP = 30;

function shotNode(p: Plano, x: number, y: number): CanvasNode {
  const data: ShotData = {
    code: p.id,
    what: p.que,
    reality: REALITY[p.realidad.estado] ?? "to_check",
    start_s: p.t[0] ?? null,
    end_s: p.t[1] ?? null,
    frame_asset: FRAMED.has(p.id) ? `frame:${p.id}` : null,
    essential: p.id === "1.2",
  };
  return {
    id: `shot-${p.id}`,
    kind: "shot",
    x,
    y,
    width: W,
    height: H,
    content: null,
    origin: "manual",
    proposal: null,
    data,
  };
}

export function buildExampleView(): CanvasView {
  const nodes: CanvasNode[] = [];
  const edges: CanvasEdge[] = [];

  let cursor = 0;
  const shotIds: string[] = [];
  for (const part of planos.partes) {
    const shots = planos.planos.filter((p) => p.id.startsWith(`${part.n}.`));
    const width = shots.length * (W + GAP) + GAP;
    nodes.push({
      id: `part-${part.n}`,
      kind: "part",
      x: cursor,
      y: 0,
      width,
      height: H + 90,
      content: null,
      origin: "manual",
      proposal: null,
      data: { order: Number(part.n), name: part.nom, subtitle: part.sub },
    });
    shots.forEach((p, i) => {
      nodes.push(shotNode(p, cursor + GAP + i * (W + GAP), 50));
      shotIds.push(`shot-${p.id}`);
    });
    cursor += width + 80;
  }
  for (let i = 0; i < shotIds.length - 1; i++) {
    edges.push({
      id: `seq-${i}`,
      source: shotIds[i] as string,
      target: shotIds[i + 1] as string,
      kind: "sequence",
      label: null,
      proposal: null,
    });
  }

  const voice = (code: string, text: string, x: number): CanvasNode => ({
    id: `voice-${code}`,
    kind: "voice_block",
    x,
    y: 380,
    width: 240,
    height: 100,
    content: null,
    origin: "manual",
    proposal: null,
    data: { code, text, author: "Narrator" },
  });
  nodes.push(
    voice("V1", planos.planos[1]?.texto ?? "", 30),
    voice("V2", planos.planos[3]?.texto ?? "", 820),
  );
  edges.push(
    {
      id: "ins-1",
      source: "voice-V1",
      target: "shot-1.2",
      kind: "inspires",
      label: "inspires",
      proposal: null,
    },
    {
      id: "ins-2",
      source: "voice-V2",
      target: "shot-2.1",
      kind: "inspires",
      label: "inspires",
      proposal: null,
    },
  );

  edges.push(
    {
      id: "alt-1",
      source: "shot-1.2",
      target: "shot-1.3",
      kind: "alternative",
      label: null,
      proposal: null,
    },
    {
      id: "ref-1",
      source: "loc-1",
      target: "shot-1.1",
      kind: "reference",
      label: null,
      proposal: null,
    },
    {
      id: "free-1",
      source: "note-1",
      target: "shot-1.3",
      kind: "free",
      label: "check first",
      proposal: null,
    },
    {
      id: "free-2",
      source: "shot-2.2",
      target: "shot-2.1",
      kind: "free",
      label: null,
      proposal: null,
    },
  );

  nodes.push(
    {
      id: "heading-1",
      kind: "heading",
      x: 0,
      y: -90,
      width: 600,
      height: 50,
      content: planos.proyecto,
      origin: "manual",
      proposal: null,
      data: null,
    },
    {
      id: "loc-1",
      kind: "location",
      x: 330,
      y: 380,
      width: 220,
      height: 150,
      content: { name: "Old pier", reality: "safe", sun: "Sunrise 07:42" },
      origin: "manual",
      proposal: null,
      data: null,
    },
    {
      id: "sketch-1",
      kind: "sketch",
      x: 820,
      y: 380,
      width: 360,
      height: 298,
      content: {
        v: 1,
        h: 750,
        title: "Pier plan",
        strokes: [
          { c: "fg", w: 6, p: [80, 120, 50, 500, 118, 50, 920, 122, 50] },
          { c: "fg", w: 6, p: [160, 130, 50, 162, 400, 50, 164, 700, 50] },
          { c: "destructive", w: 6, p: [300, 330, 50, 420, 380, 50, 540, 470, 50, 620, 560, 50] },
          { c: "info", w: 6, p: [90, 560, 50, 300, 540, 50, 560, 610, 50, 900, 660, 50] },
        ],
      },
      origin: "manual",
      proposal: null,
      data: null,
    },
    {
      id: "note-1",
      kind: "note",
      x: 580,
      y: 380,
      width: 220,
      height: 100,
      content: "Check whether the lighthouse path is open before dawn.",
      origin: "manual",
      proposal: null,
      data: null,
    },
    {
      id: "permit-1",
      kind: "permit",
      x: 330,
      y: 560,
      width: 220,
      height: 90,
      content: { title: "Image-rights release", status: "REQUESTED" },
      origin: "manual",
      proposal: null,
      data: null,
    },
  );

  const summaries = planos.planos.map((p) => ({
    code: p.id,
    what: p.que,
    reality: REALITY[p.realidad.estado] ?? ("to_check" as Reality),
    start_s: p.t[0] ?? null,
    end_s: p.t[1] ?? null,
    frame_asset: FRAMED.has(p.id) ? `frame:${p.id}` : null,
  }));
  const statuses = ["shot", "pending", "pending", "pending", "discarded"] as const;
  nodes.push(
    {
      id: "view-story",
      kind: "view",
      x: 0,
      y: 720,
      width: 640,
      height: 210,
      content: { view: "storyboard", shots: summaries },
      origin: "manual",
      proposal: null,
      data: null,
    },
    {
      id: "view-board",
      kind: "view",
      x: 700,
      y: 720,
      width: 560,
      height: 260,
      content: {
        view: "board",
        shots: summaries.map((s, i) => ({ ...s, shoot_status: statuses[i] ?? "pending" })),
      },
      origin: "manual",
      proposal: null,
      data: null,
    },
    {
      id: "view-compare",
      kind: "view",
      x: 1300,
      y: 720,
      width: 440,
      height: 200,
      content: {
        view: "compare",
        locations: [
          { name: "Old pier", reality: "safe", sun: "Sunrise 07:42" },
          { name: "Slipway", reality: "to_check" },
        ],
      },
      origin: "manual",
      proposal: null,
      data: null,
    },
    {
      id: "view-call",
      kind: "view",
      x: 1300,
      y: 380,
      width: 440,
      height: 200,
      content: {
        view: "callsheet",
        title: "Call sheet · day 1",
        rows: [
          { time: "06:10", code: "1.1", place: "Old pier", sun: "blue hour" },
          { time: "07:20", code: "1.2", place: "Old pier", permit: "release" },
        ],
      },
      origin: "manual",
      proposal: null,
      data: null,
    },
  );

  return {
    canvas: { id: "canvas-demo", name: "Ideas and shots", viewport: null },
    nodes,
    edges,
  };
}

const PALETTE = ["#1b3a4b", "#3d5a6c", "#5b7c8d", "#7a6a53"];

/** Local SVG placeholders so the demo needs no image files. */
export function demoAssetUrl(assetId: string): string {
  const idx = Math.abs([...assetId].reduce((a, c) => a + c.charCodeAt(0), 0)) % PALETTE.length;
  const a = PALETTE[idx];
  const b = PALETTE[(idx + 1) % PALETTE.length];
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="${a}"/><stop offset="1" stop-color="${b}"/></linearGradient></defs><rect width="320" height="180" fill="url(#g)"/></svg>`;
  return `data:image/svg+xml;utf8,${encodeURIComponent(svg)}`;
}
