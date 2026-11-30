// SPDX-License-Identifier: AGPL-3.0-or-later
// E82 · The Brief node of the canvas is a LIVE view: the node only says «brief» (`{view: "brief"}`)
// and the web fills in what the brief says now each time the board loads. Nothing is copied into
// the canvas, so the node can never disagree with the Brief page.
import type { CanvasNode, CanvasView } from '@lightwake/canvas-ui';
import type { Brief } from './brief.ts';
import { formatDateTime } from './format.ts';
import type { Locale } from './i18n/index.ts';

const ASPECT = { landscape: '16:9', portrait: '9:16', square: '1:1' } as const;

export const isBriefNode = (node: CanvasNode): boolean =>
  node.kind === 'view' &&
  typeof node.content === 'object' &&
  node.content !== null &&
  (node.content as { view?: unknown }).view === 'brief';

/** The chips of the node: «16:9 · 60 s», falling back to the name or the format. */
export function deliverableChips(brief: Brief): string[] {
  return brief.deliverables
    .map((d) => {
      const bits = [
        d.orientation ? ASPECT[d.orientation] : '',
        d.duration_s ? `${d.duration_s} s` : '',
      ];
      const chip = bits.filter(Boolean).join(' · ');
      return chip || d.name || d.format;
    })
    .filter(Boolean);
}

export function briefNodeContent(brief: Brief, slug: string, locale: Locale) {
  return {
    view: 'brief' as const,
    empty: brief.written.length === 0,
    client: brief.client,
    self_initiated: brief.self_initiated,
    objective: brief.objective,
    key_points: brief.key_points,
    deliverables: deliverableChips(brief),
    href: `/p/${encodeURIComponent(slug)}/brief`,
    edited: brief.updated_at ? formatDateTime(locale, brief.updated_at) : null,
  };
}

/** The board with every Brief node painted from the live brief. */
export function withLiveBrief(
  view: CanvasView,
  brief: Brief | null,
  slug: string,
  locale: Locale,
): CanvasView {
  if (!brief || !view.nodes.some(isBriefNode)) return view;
  const content = briefNodeContent(brief, slug, locale);
  return { ...view, nodes: view.nodes.map((n) => (isBriefNode(n) ? { ...n, content } : n)) };
}
