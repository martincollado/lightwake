// SPDX-License-Identifier: AGPL-3.0-or-later
// `CanvasApi` of @lightwake/canvas-ui over the same-origin proxy (/api/v1/*). The mapping functions
// are pure (API JSON -> canvas-ui shapes) and only import types, so node:test can run them.
import type {
  AskContext,
  CanvasApi,
  CanvasEdge,
  CanvasEvent,
  CanvasNode,
  CanvasView,
  NewEdge,
  NewNode,
  NodeContent,
  NodeData,
  Proposal,
  ProposalChange,
  SentenceStep,
} from '@lightwake/canvas-ui';
import {
  type AssistantClient,
  createAssistantClient,
} from '../components/assistant/assistantClient.ts';
import { createApi } from './api.ts';
import type { Brief } from './brief.ts';
import { isBriefNode, withLiveBrief } from './canvasBrief.ts';
import { proposeBoard } from './fromSentence.ts';
import type { Locale } from './i18n/index.ts';
import type { LiveClient } from './live.ts';
import { createCoalescer } from './liveMap.ts';

type Json = Record<string, unknown>;
type Obj = Record<string, unknown>;

const isObj = (v: unknown): v is Obj => v !== null && typeof v === 'object' && !Array.isArray(v);
const str = (v: unknown): string | undefined => (typeof v === 'string' ? v : undefined);

/** Cards the API stores without a size get the canvas defaults (width fixed, height by kind). */
const DEFAULT_SIZE: Record<string, { width: number; height: number }> = {
  part: { width: 260, height: 520 },
  group: { width: 320, height: 240 },
  heading: { width: 320, height: 60 },
  view: { width: 360, height: 260 },
  note: { width: 220, height: 120 },
  sketch: { width: 360, height: 298 },
};
const FALLBACK_SIZE = { width: 220, height: 190 };

/** Ghost nodes carry `{change, preview}` instead of a domain row: paint them from the preview. */
function ghostData(kind: string, preview: Obj): { data: NodeData; content: NodeContent } {
  if (kind === 'shot') {
    // a new shot has no code until it exists: it is part + order
    const slot =
      typeof preview.part === 'number' && typeof preview.order === 'number'
        ? `${preview.part}.${preview.order}`
        : undefined;
    return {
      data: {
        code: str(preview.code) ?? slot ?? '·',
        what: str(preview.what) ?? '',
        reality: 'to_check',
        start_s: typeof preview.start_s === 'number' ? preview.start_s : null,
        end_s: typeof preview.end_s === 'number' ? preview.end_s : null,
        frame_asset: null,
        essential: preview.essential === true,
      },
      content: null,
    };
  }
  if (kind === 'part') {
    return {
      data: {
        order: typeof preview.order === 'number' ? preview.order : 0,
        name: str(preview.name) ?? '',
        subtitle: str(preview.subtitle) ?? null,
      },
      content: null,
    };
  }
  if (kind === 'location') return { data: null, content: { name: str(preview.name) ?? '' } };
  if (kind === 'note') {
    return { data: null, content: str(preview.text) ?? str(preview.content) ?? '' };
  }
  return { data: null, content: preview };
}

/** `{text}` is how the API stores free text (its content is always an object). */
function readContent(kind: string, content: unknown, data: NodeData): NodeContent {
  if (isObj(content)) {
    const keys = Object.keys(content);
    if (keys.length === 1 && typeof content.text === 'string') return content.text;
    // A note the mobile app linked to a shot or a site, or gave photos (ADR-049), keeps those ids
    // next to its text: the canvas shows the text, as for any note.
    // (a photo-only note keeps its object so the card can say it is a photo; so does a note with
    // a pin or tags, which the card paints)
    if (kind === 'note' && typeof content.text === 'string') {
      const photos =
        Boolean(content.asset) || (Array.isArray(content.assets) && content.assets.length > 0);
      const decorated =
        content.pinned === true || (Array.isArray(content.tags) && content.tags.length > 0);
      if (decorated || (photos && !content.text)) return content;
      return content.text;
    }
    return content;
  }
  if (typeof content === 'string') return content;
  // Domain nodes without stored content: the API sends what to paint in `data`.
  if ((kind === 'location' || kind === 'document' || kind === 'permit') && isObj(data)) return data;
  return null;
}

export function toCanvasNode(raw: Obj): CanvasNode {
  const kind = String(raw.kind) as CanvasNode['kind'];
  let data = (isObj(raw.data) ? raw.data : null) as NodeData;
  let content: unknown = raw.content;
  const proposal = typeof raw.proposal === 'string' ? raw.proposal : null;

  if (proposal && data === null && isObj(content) && isObj(content.preview)) {
    const ghost = ghostData(kind, content.preview);
    data = ghost.data;
    content = ghost.content;
  }
  // A shot node must always carry shot data, or the card cannot render.
  if (kind === 'shot' && data === null) {
    data = ghostData('shot', {}).data;
  }

  const size = DEFAULT_SIZE[kind] ?? FALLBACK_SIZE;
  return {
    id: String(raw.id),
    kind,
    x: Number(raw.x),
    y: Number(raw.y),
    width: typeof raw.width === 'number' ? raw.width : size.width,
    height: typeof raw.height === 'number' ? raw.height : size.height,
    content: readContent(kind, content, data),
    // what undo places back: the stored object, not what the card paints from it
    storedContent: isObj(raw.content) ? raw.content : null,
    origin: (str(raw.origin) ?? 'manual') as CanvasNode['origin'],
    proposal,
    data,
    // the domain row a reference card stands for (place, permit, shot...): what undo places back
    ...(typeof raw.ref === 'string' ? { ref: raw.ref } : {}),
    // free tags (the first decides the column of «Ordenar por etiquetas»)
    ...(Array.isArray(raw.tags) && raw.tags.length > 0 ? { tags: raw.tags.map(String) } : {}),
  };
}

export function toCanvasEdge(raw: Obj): CanvasEdge {
  return {
    id: String(raw.id),
    source: String(raw.source),
    target: String(raw.target),
    kind: (str(raw.kind) ?? 'free') as CanvasEdge['kind'],
    label: str(raw.label) ?? null,
    proposal: typeof raw.proposal === 'string' ? raw.proposal : null,
  };
}

/** `view_canvas` JSON -> `CanvasView`. */
export function toCanvasView(raw: Json): CanvasView {
  const canvas = isObj(raw.canvas) ? raw.canvas : {};
  const vp = canvas.viewport;
  const viewport =
    isObj(vp) && ['x', 'y', 'zoom'].every((k) => typeof vp[k] === 'number')
      ? { x: vp.x as number, y: vp.y as number, zoom: vp.zoom as number }
      : null;
  const nodes = Array.isArray(raw.nodes) ? (raw.nodes as Obj[]) : [];
  const edges = Array.isArray(raw.edges) ? (raw.edges as Obj[]) : [];
  return {
    canvas: { id: String(canvas.id ?? ''), name: String(canvas.name ?? ''), viewport },
    nodes: nodes.map(toCanvasNode),
    edges: edges.map(toCanvasEdge),
  };
}

const ANGLE_TITLE_CHARS = 90;

function changeTitle(data: Obj): string | undefined {
  const angle = str(data.angle);
  // assign_gear (ADR-031): the pieces and the kit are the label; a bare shot code says nothing
  const gear = [
    ...(Array.isArray(data.items) ? data.items.filter((v) => typeof v === 'string') : []),
    ...(str(data.kit) ? [str(data.kit) as string] : []),
  ].join(', ');
  const label =
    str(data.what) ??
    (gear || undefined) ??
    str(data.name) ??
    str(data.text) ??
    str(data.title) ??
    (angle && angle.length > ANGLE_TITLE_CHARS ? `${angle.slice(0, ANGLE_TITLE_CHARS)}…` : angle);
  const slot =
    typeof data.part === 'number' && typeof data.order === 'number' && !str(data.code)
      ? `${data.part}.${data.order}`
      : undefined;
  const title = [str(data.code) ?? slot, label].filter(Boolean).join(' · ');
  return title || undefined;
}

export function toProposal(raw: Obj): Proposal {
  const changes = (Array.isArray(raw.changes) ? raw.changes : []) as Obj[];
  // card-by-card decisions: {"0": "applied", "3": "discarded"}
  const decided = isObj(raw.decided) ? raw.decided : {};
  return {
    id: String(raw.id),
    summary: str(raw.summary) ?? '',
    criteria: Array.isArray(raw.criteria) ? raw.criteria.map(String) : [],
    changes: changes.map((c, i): ProposalChange => {
      const data = isObj(c.data) ? c.data : {};
      const paid = c.paid === true;
      const cost = Number(data.estimated_cost);
      const state = decided[String(i)];
      return {
        ...(state === 'applied' || state === 'discarded' ? { state } : {}),
        op: String(c.op),
        data,
        why: str(c.why) ?? '',
        paid,
        title: changeTitle(data),
        cost: paid && Number.isFinite(cost) ? cost : null,
      };
    }),
    estimated_cost: typeof raw.estimated_cost === 'number' ? raw.estimated_cost : null,
  };
}

/** Outgoing node: free text goes as `{text}`; domain nodes need `ref` (the API resolves the row). */
export function toNodeIn(node: NewNode): Json {
  const content =
    typeof node.content === 'string'
      ? node.content
        ? { text: node.content }
        : null
      : (node.content ?? null);
  return {
    kind: node.kind,
    x: node.x,
    y: node.y,
    width: node.width,
    height: node.height,
    content,
    // a domain card (shot, part, place...) is placed by its row id, as the view gave it
    ...(node.ref ? { ref: node.ref } : {}),
    // a card placed back by undo keeps its tags
    ...(node.tags && node.tags.length > 0 ? { tags: node.tags } : {}),
  };
}

/** SSE `change` action -> what the canvas must do. Pure so it can be tested. */
export function classifyAction(action: string): 'proposal_opened' | 'proposal_decided' | 'changed' {
  if (action === 'proposal.created') return 'proposal_opened';
  if (action === 'proposal.accepted' || action === 'proposal.discarded') return 'proposal_decided';
  return 'changed';
}

export interface CanvasApiOptions {
  fetch?: typeof fetch;
  base?: string;
  EventSourceImpl?: typeof EventSource;
  /** Coalesces the burst of events (the stream replays the audit trail on connect). */
  debounceMs?: number;
  /** Locale of the assistant's answers: with it the canvas can propose a board from a sentence. */
  locale?: string;
  /** Injected for tests; defaults to the same-origin assistant client. */
  assistant?: Pick<AssistantClient, 'send'>;
  /**
   * The project's live socket (ADR-038 §3). With it the canvas refreshes the moment someone else
   * (or the MCP, or a proposal) changes the board, and the audit-trail stream only keeps feeding
   * the proposals while the socket is open.
   */
  live?: Pick<LiveClient, 'onEvent' | 'onResync' | 'getSnapshot'>;
}

export function createCanvasApi(slug: string, options: CanvasApiOptions = {}): CanvasApi {
  const base = options.base ?? '/api';
  const http = createApi({ base, fetch: options.fetch });
  const root = `/v1/projects/${encodeURIComponent(slug)}`;
  const send = (method: string, body?: unknown): RequestInit => ({
    method,
    ...(body === undefined ? {} : { body: JSON.stringify(body) }),
  });
  const getJson = async (path: string, init?: RequestInit): Promise<unknown> => {
    const response = await http.raw(path, init);
    return response.status === 204 ? undefined : response.json();
  };
  const announced = new Set<string>();

  const pending = async (): Promise<Proposal[]> => {
    const rows = (await getJson(`${root}/proposals`)) as Obj[];
    return rows.map(toProposal);
  };

  const api: CanvasApi = {
    async getCanvas(name) {
      const query = name ? `?name=${encodeURIComponent(name)}` : '';
      const view = toCanvasView((await getJson(`${root}/canvas${query}`)) as Json);
      if (!view.nodes.some(isBriefNode)) return view;
      // the Brief node paints the brief as it is now; a failed read leaves it as the board stored it
      const brief = (await getJson(`${root}/brief`).catch(() => null)) as Brief | null;
      return withLiveBrief(view, brief, slug, (options.locale ?? 'es') as Locale);
    },
    async placeNodes(nodes) {
      const r = (await getJson(`${root}/canvas/nodes`, send('POST', nodes.map(toNodeIn)))) as {
        placed?: unknown;
      } | null;
      return Array.isArray(r?.placed) ? r.placed.map(String) : undefined;
    },
    async addEdges(edges: NewEdge[]) {
      const r = (await getJson(
        `${root}/canvas/edges`,
        send(
          'POST',
          edges.map((e) => ({ source: e.source, target: e.target, kind: e.kind, label: e.label })),
        ),
      )) as { ids?: unknown } | null;
      return Array.isArray(r?.ids) ? r.ids.map(String) : undefined;
    },
    async moveNodes(moves) {
      await getJson(`${root}/canvas/nodes/positions`, send('PATCH', moves));
    },
    async saveSketch(id, content) {
      await getJson(`${root}/canvas/nodes/${encodeURIComponent(id)}/sketch`, send('PUT', content));
    },
    async mergeSketch(id, change) {
      const r = (await getJson(
        `${root}/canvas/nodes/${encodeURIComponent(id)}/sketch`,
        send('PATCH', change),
      )) as { content?: unknown } | null;
      return r?.content;
    },
    async removeNode(id) {
      await getJson(`${root}/canvas/nodes/${encodeURIComponent(id)}`, send('DELETE'));
    },
    async removeEdge(id) {
      await getJson(`${root}/canvas/edges/${encodeURIComponent(id)}`, send('DELETE'));
    },
    async layout(mode, ids, within) {
      await getJson(
        `${root}/canvas/layout`,
        send('POST', { mode, ids, ...(within ? { within } : {}) }),
      );
    },
    async setTags(items) {
      await getJson(`${root}/canvas/nodes/tags`, send('PUT', { nodes: items }));
    },
    async ask(request: string, context: AskContext) {
      const proposal = toProposal(
        (await getJson(`${root}/ask`, send('POST', { request, context }))) as Obj,
      );
      announced.add(proposal.id);
      return proposal;
    },
    async acceptProposal(id, only) {
      announced.delete(id);
      await getJson(
        `${root}/proposals/${encodeURIComponent(id)}/accept`,
        send('POST', only ? { only } : {}),
      );
    },
    async discardProposal(id) {
      announced.delete(id);
      await getJson(`${root}/proposals/${encodeURIComponent(id)}/discard`, send('POST'));
    },
    ...(options.locale
      ? {
          // E25: the whole structure of an empty project, from one sentence
          fromSentence: (sentence: string, handlers: { onStep: (step: SentenceStep) => void }) =>
            proposeBoard({
              client: options.assistant ?? createAssistantClient({ base, fetch: options.fetch }),
              slug,
              sentence,
              locale: options.locale ?? 'es',
              onStep: handlers.onStep,
              pending: async () =>
                ((await getJson(`${root}/proposals`)) as Obj[]).map((raw) => ({
                  request: str(raw.request),
                  proposal: toProposal(raw),
                })),
            }),
        }
      : {}),
    subscribe(onEvent: (event: CanvasEvent) => void) {
      const Source =
        options.EventSourceImpl ?? (typeof EventSource === 'undefined' ? null : EventSource);
      if (!Source) return () => {};
      let closed = false;
      let timer: ReturnType<typeof setTimeout> | undefined;

      // A page reload must re-open the panel of a pending proposal.
      const syncProposals = async (decided: boolean) => {
        try {
          const open = await pending();
          if (closed) return;
          const openIds = new Set(open.map((p) => p.id));
          for (const p of open) {
            if (!announced.has(p.id)) {
              announced.add(p.id);
              onEvent({ type: 'proposal_ready', proposal: p });
            }
          }
          if (decided) {
            for (const id of [...announced]) {
              if (!openIds.has(id)) {
                announced.delete(id);
                onEvent({ type: 'proposal_closed', id });
              }
            }
          }
        } catch {
          // The next event retries.
        }
      };
      void syncProposals(false);

      // Live: another actor's change to anything the board draws refreshes it once per burst.
      const live = options.live;
      const offLive: (() => void)[] = [];
      if (live) {
        const burst = createCoalescer(
          () => onEvent({ type: 'canvas_changed' }),
          options.debounceMs ?? 300,
        );
        offLive.push(
          () => burst.cancel(),
          live.onEvent((event) => {
            // Own edits count too: what the board does not redraw by itself (a scouting drop, a
            // card of an assistant proposal, a second tab) arrives only through this event, and
            // the canvas defers a refresh while the person is dragging.
            burst.add(event.kind, ['canvas']);
            if (event.kind === 'proposals') void syncProposals(true);
          }),
          live.onResync(() => {
            onEvent({ type: 'canvas_changed' });
            void syncProposals(true);
          }),
        );
      }

      const source = new Source(`${base}${root}/events`);
      const flush = (kinds: Set<string>) => {
        // while the socket is open it already says what changed, and about the right project only
        if (live?.getSnapshot().status !== 'open') onEvent({ type: 'canvas_changed' });
        if (kinds.has('proposal_opened')) void syncProposals(false);
        if (kinds.has('proposal_decided')) void syncProposals(true);
      };
      const queued = new Set<string>();
      source.addEventListener('change', (e) => {
        let action = '';
        try {
          action = String(JSON.parse((e as MessageEvent<string>).data).action ?? '');
        } catch {
          // Unknown payload: still a change.
        }
        queued.add(classifyAction(action));
        clearTimeout(timer);
        timer = setTimeout(() => {
          const kinds = new Set(queued);
          queued.clear();
          if (!closed) flush(kinds);
        }, options.debounceMs ?? 300);
      });
      return () => {
        closed = true;
        clearTimeout(timer);
        source.close();
        for (const off of offLive) off();
      };
    },
  };
  return api;
}
