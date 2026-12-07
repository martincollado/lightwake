// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { test } from 'node:test';
import type { CanvasNode } from '@lightwake/canvas-ui';
import {
  classifyAction,
  createCanvasApi,
  toCanvasView,
  toNodeIn,
  toProposal,
} from './canvasApi.ts';

// Shape of GET /v1/projects/{ref}/canvas (lightwake_domain.services.canvas.view_canvas).
const FIXTURE = {
  canvas: { id: 'c1', name: 'Ideas', viewport: null },
  nodes: [
    {
      id: 'n1',
      kind: 'shot',
      x: 40,
      y: 80,
      width: null,
      height: null,
      content: null,
      origin: 'manual',
      proposal: null,
      data: {
        code: '1.1',
        what: 'Dawn',
        reality: 'safe',
        start_s: 0,
        end_s: 4.5,
        frame_asset: 'a1',
        essential: true,
      },
    },
    {
      id: 'n2',
      kind: 'note',
      x: 10,
      y: 20,
      width: 200,
      height: 100,
      content: { text: 'Remember the tide' },
      origin: 'mcp',
      proposal: null,
      data: null,
    },
    {
      id: 'n3',
      kind: 'location',
      x: 0,
      y: 0,
      width: null,
      height: null,
      content: null,
      origin: 'manual',
      proposal: null,
      data: { name: 'Faro' },
    },
    {
      id: 'g1',
      kind: 'shot',
      x: 900,
      y: 80,
      width: null,
      height: null,
      content: { change: 0, preview: { code: '1.3', what: 'Ghost shot' } },
      origin: 'ai',
      proposal: 'p1',
      data: null,
    },
    {
      id: 'g2',
      kind: 'note',
      x: 900,
      y: 320,
      width: null,
      height: null,
      content: { change: 1, preview: { text: 'Proposed note' } },
      origin: 'ai',
      proposal: 'p1',
      data: null,
    },
  ],
  edges: [
    { id: 'e1', source: 'n1', target: 'n2', kind: 'sequence', label: null, proposal: null },
    { id: 'e2', source: 'n1', target: 'g1', kind: 'free', label: 'note', proposal: 'p1' },
  ],
};

test('toCanvasView maps nodes, sizes, text and domain data', () => {
  const view = toCanvasView(FIXTURE);
  assert.equal(view.canvas.name, 'Ideas');
  assert.equal(view.canvas.viewport, null);
  const [shot, note, location] = view.nodes;
  assert.equal(shot?.width, 220); // null size -> default
  assert.equal(shot?.height, 190);
  assert.equal((shot?.data as { code: string } | undefined)?.code, '1.1');
  assert.equal(note?.content, 'Remember the tide'); // {text} -> string
  assert.equal(note?.width, 200);
  assert.deepEqual(location?.content, { name: 'Faro' }); // data folded into content
  assert.equal(view.edges.length, 2);
  assert.equal(view.edges[1]?.label, 'note');
});

test('ghost nodes are painted from their proposal preview', () => {
  const view = toCanvasView(FIXTURE);
  const ghostShot = view.nodes.find((n) => n.id === 'g1');
  assert.equal(ghostShot?.proposal, 'p1');
  assert.equal((ghostShot?.data as { what: string } | undefined)?.what, 'Ghost shot');
  assert.equal((ghostShot?.data as { reality: string } | undefined)?.reality, 'to_check');
  const ghostNote = view.nodes.find((n) => n.id === 'g2');
  assert.equal(ghostNote?.content, 'Proposed note');
});

test('a shot node without data still renders (never null data)', () => {
  const view = toCanvasView({
    canvas: { id: 'c', name: 'x' },
    nodes: [{ id: 'z', kind: 'shot', x: 0, y: 0, proposal: null, data: null, content: null }],
    edges: [],
  });
  assert.ok(view.nodes[0]?.data);
});

test('toCanvasView keeps a well-formed viewport', () => {
  const view = toCanvasView({
    canvas: { id: 'c', name: 'x', viewport: { x: 1, y: 2, zoom: 0.5 } },
    nodes: [],
    edges: [],
  });
  assert.deepEqual(view.canvas.viewport, { x: 1, y: 2, zoom: 0.5 });
});

test('toProposal keeps changes, marks paid ones and titles them', () => {
  const proposal = toProposal({
    id: 'p1',
    request: 'more',
    summary: 'Adds a shot',
    criteria: ['c1'],
    estimated_cost: 0.5,
    status: 'pending',
    changes: [
      { op: 'upsert_shot', data: { code: '1.3', what: 'C' }, why: 'rhythm', paid: false },
      { op: 'add_note', data: { estimated_cost: 0.5 }, why: '', paid: true },
    ],
  });
  assert.equal(proposal.summary, 'Adds a shot');
  assert.equal(proposal.estimated_cost, 0.5);
  assert.equal(proposal.changes[0]?.title, '1.3 · C');
  assert.equal(proposal.changes[0]?.cost, null);
  assert.equal(proposal.changes[1]?.paid, true);
  assert.equal(proposal.changes[1]?.cost, 0.5);
});

test('a note linked or given a photo by the mobile app still shows its text', () => {
  const view = toCanvasView({
    canvas: { id: 'c1', name: 'Ideas', viewport: null },
    nodes: [
      {
        id: 'n9',
        kind: 'note',
        x: 0,
        y: 0,
        content: { text: 'Hard light at noon', shot: 'abc', site: 'def', asset: 'ghi' },
      },
    ],
    edges: [],
  });
  assert.equal(view.nodes[0]?.content, 'Hard light at noon');
  const photoOnly = toCanvasView({
    canvas: { id: 'c1', name: 'Ideas', viewport: null },
    nodes: [{ id: 'n8', kind: 'note', x: 0, y: 0, content: { text: '', asset: 'ghi' } }],
    edges: [],
  });
  // kept as an object, so the card can say it is a photo instead of showing nothing
  assert.deepEqual(photoOnly.nodes[0]?.content, { text: '', asset: 'ghi' });
});

test('a note with photos in `assets` keeps its text; one with a pin or tags keeps its object', () => {
  const view = toCanvasView({
    canvas: { id: 'c1', name: 'Ideas', viewport: null },
    nodes: [
      { id: 'a', kind: 'note', x: 0, y: 0, content: { text: 'Hola', assets: ['p1', 'p2'] } },
      { id: 'b', kind: 'note', x: 0, y: 0, content: { text: '', assets: ['p1'] } },
      { id: 'c', kind: 'note', x: 0, y: 0, content: { text: 'Fija', pinned: true } },
      {
        id: 'd',
        kind: 'note',
        x: 0,
        y: 0,
        content: { text: 'Con tags', tags: ['luz'], shot: 'x' },
      },
      { id: 'e', kind: 'note', x: 0, y: 0, content: { text: 'Sin nada', tags: [], pinned: false } },
    ],
    edges: [],
  });
  const [a, b, c, d, e] = view.nodes.map((n) => n.content);
  assert.equal(a, 'Hola');
  assert.deepEqual(b, { text: '', assets: ['p1'] });
  assert.deepEqual(c, { text: 'Fija', pinned: true });
  assert.deepEqual(d, { text: 'Con tags', tags: ['luz'], shot: 'x' });
  assert.equal(e, 'Sin nada');
});

test('toNodeIn wraps free text as {text} and drops empty text', () => {
  const base = { kind: 'note', x: 1, y: 2, width: 220, height: 120, data: null } as const;
  assert.deepEqual(toNodeIn({ ...base, content: 'hi' }).content, { text: 'hi' });
  assert.equal(toNodeIn({ ...base, content: '' }).content, null);
});

test('classifyAction routes audit actions', () => {
  assert.equal(classifyAction('proposal.created'), 'proposal_opened');
  assert.equal(classifyAction('proposal.accepted'), 'proposal_decided');
  assert.equal(classifyAction('proposal.discarded'), 'proposal_decided');
  assert.equal(classifyAction('shots.upserted'), 'changed');
});

test('the CanvasApi talks to the project routes through the proxy', async () => {
  const calls: { url: string; method: string; body: string | null }[] = [];
  const fakeFetch = (async (url: string, init?: RequestInit) => {
    calls.push({
      url,
      method: init?.method ?? 'GET',
      body: typeof init?.body === 'string' ? init.body : null,
    });
    const body = url.endsWith('/canvas')
      ? FIXTURE
      : url.endsWith('/ask')
        ? { id: 'p9', changes: [] }
        : {};
    const status = init?.method === 'DELETE' ? 204 : 200;
    return new Response(status === 204 ? null : JSON.stringify(body), {
      status,
      headers: { 'content-type': 'application/json' },
    });
  }) as unknown as typeof fetch;
  const api = createCanvasApi('my-slug', { fetch: fakeFetch });

  const view = await api.getCanvas();
  assert.equal(view.nodes.length, 5);
  await api.removeEdge('e1');
  await api.removeNode('n1');
  await api.moveNodes([{ id: 'n1', x: 1, y: 2 }]);
  await api.saveSketch?.('n1', { v: 1, h: 750, title: '', strokes: [], paper: 'paper', texts: [] });
  await api.layout('sites', ['n1']);
  const proposal = await api.ask('more', { kind: 'board' });
  await api.acceptProposal(proposal.id, [0]);
  await api.discardProposal('p9');
  await api.mergeSketch?.('n1', {
    add_strokes: [{ c: 'fg', w: 6, p: [1, 1, 50] }],
    remove_strokes: [],
    add_texts: [],
    remove_texts: [],
  });

  const seen = calls.map((c) => `${c.method} ${c.url}`);
  assert.deepEqual(seen, [
    'GET /api/v1/projects/my-slug/canvas',
    'DELETE /api/v1/projects/my-slug/canvas/edges/e1',
    'DELETE /api/v1/projects/my-slug/canvas/nodes/n1',
    'PATCH /api/v1/projects/my-slug/canvas/nodes/positions',
    'PUT /api/v1/projects/my-slug/canvas/nodes/n1/sketch',
    'POST /api/v1/projects/my-slug/canvas/layout',
    'POST /api/v1/projects/my-slug/ask',
    'POST /api/v1/projects/my-slug/proposals/p9/accept',
    'POST /api/v1/projects/my-slug/proposals/p9/discard',
    'PATCH /api/v1/projects/my-slug/canvas/nodes/n1/sketch',
  ]);
  assert.equal(JSON.parse(calls[4]?.body ?? '{}').v, 1);
  assert.equal(JSON.parse(calls[9]?.body ?? '{}').add_strokes.length, 1);
  assert.deepEqual(JSON.parse(calls[5]?.body ?? '{}'), { mode: 'sites', ids: ['n1'] });
  assert.deepEqual(JSON.parse(calls[6]?.body ?? '{}'), {
    request: 'more',
    context: { kind: 'board' },
  });
  assert.deepEqual(JSON.parse(calls[7]?.body ?? '{}'), { only: [0] });
});

test('tags go both ways, and «by tags» sends its order inside', async () => {
  const calls: { url: string; method: string; body: string | null }[] = [];
  const fakeFetch = (async (input: string | URL | Request, init?: RequestInit) => {
    calls.push({
      url: String(input),
      method: init?.method ?? 'GET',
      body: typeof init?.body === 'string' ? init.body : null,
    });
    return new Response('{}', { status: 200, headers: { 'content-type': 'application/json' } });
  }) as unknown as typeof fetch;
  const api = createCanvasApi('my-slug', { fetch: fakeFetch });
  await api.setTags?.([{ id: 'n1', tags: ['niebla', 'amanecer'] }]);
  await api.layout('tags', undefined, 'as_is');
  assert.deepEqual(
    calls.map((c) => `${c.method} ${c.url}`),
    [
      'PUT /api/v1/projects/my-slug/canvas/nodes/tags',
      'POST /api/v1/projects/my-slug/canvas/layout',
    ],
  );
  assert.deepEqual(JSON.parse(calls[0]?.body ?? '{}'), {
    nodes: [{ id: 'n1', tags: ['niebla', 'amanecer'] }],
  });
  assert.deepEqual(JSON.parse(calls[1]?.body ?? '{}'), { mode: 'tags', within: 'as_is' });

  const view = toCanvasView({
    canvas: { id: 'c', name: 'x' },
    nodes: [
      { id: 'a', kind: 'note', x: 0, y: 0, content: { text: 'hola' }, tags: ['niebla'] },
      { id: 'g', kind: 'group', x: 0, y: 0, content: { group: 'tag:niebla' }, tags: [] },
    ],
    edges: [],
  });
  assert.deepEqual(view.nodes[0]?.tags, ['niebla']);
  assert.equal(view.nodes[1]?.tags, undefined);
  assert.deepEqual(view.nodes[1]?.content, { group: 'tag:niebla' });
  assert.deepEqual(
    (toNodeIn({ ...(view.nodes[0] as CanvasNode), content: 'hola' }) as { tags?: string[] }).tags,
    ['niebla'],
  );
});

test('the canvas page mounts the island client-only with the user locale', () => {
  const page = readFileSync(new URL('../pages/p/[slug]/lienzo.astro', import.meta.url), 'utf8');
  assert.match(page, /import CanvasMount from '..\/..\/..\/components\/islands\/CanvasMount'/);
  assert.match(page, /<CanvasMount\s+client:only="react"[^>]*locale=\{locale\}/);
  const island = readFileSync(
    new URL('../components/islands/CanvasMount.tsx', import.meta.url),
    'utf8',
  );
  assert.match(island, /from '@lightwake\/canvas-ui'/);
  assert.match(island, /@lightwake\/canvas-ui\/style\.css/);
  assert.match(island, /onShowMap/);
  assert.match(island, /onGuideWithThese/);
});

test('a ghost board paints its parts, its numbered shots and its vision note', () => {
  const view = toCanvasView({
    canvas: { id: 'c', name: 'x' },
    nodes: [
      {
        id: 'gp',
        kind: 'part',
        x: 40,
        y: 40,
        width: 260,
        height: 508,
        content: { change: 1, preview: { order: 2, name: 'La luz llega', start_s: 45 } },
        proposal: 'pb',
        data: null,
      },
      {
        id: 'gs',
        kind: 'shot',
        x: 60,
        y: 104,
        width: 220,
        height: null,
        content: { change: 5, preview: { part: 2, order: 3, what: 'Manos y herramientas' } },
        proposal: 'pb',
        data: null,
      },
      {
        id: 'gv',
        kind: 'note',
        x: 40,
        y: -200,
        width: 320,
        height: 160,
        content: { change: 0, preview: { text: 'Dawn\n· Dark versus light' } },
        proposal: 'pb',
        data: null,
      },
    ],
    edges: [],
  });
  const [part, shot, vision] = view.nodes as [CanvasNode, CanvasNode, CanvasNode];
  assert.deepEqual(part.data, { order: 2, name: 'La luz llega', subtitle: null });
  assert.equal(part.width, 260);
  assert.equal((shot.data as { code: string }).code, '2.3'); // part + order, no code yet
  assert.equal(vision.content, 'Dawn\n· Dark versus light');
});

test('toProposal titles a board change and carries what was decided card by card', () => {
  const proposal = toProposal({
    id: 'pb',
    summary: '',
    criteria: [],
    estimated_cost: null,
    decided: { '0': 'applied', '2': 'discarded' },
    changes: [
      { op: 'update_project', data: { angle: 'Dawn at the harbour' }, why: '', paid: false },
      { op: 'upsert_shot', data: { part: 1, order: 2, what: 'Hands' }, why: '', paid: false },
      { op: 'create_part', data: { order: 1, name: 'One' }, why: '', paid: false },
      { op: 'create_location', data: { name: 'Harbour' }, why: '', paid: false },
    ],
  });
  assert.deepEqual(
    proposal.changes.map((c) => c.title),
    ['Dawn at the harbour', '1.2 · Hands', 'One', 'Harbour'],
  );
  assert.deepEqual(
    proposal.changes.map((c) => c.state),
    ['applied', undefined, 'discarded', undefined],
  );
  const long = toProposal({
    id: 'p',
    changes: [{ op: 'update_project', data: { angle: 'x'.repeat(200) }, why: '' }],
  });
  assert.ok((long.changes[0]?.title ?? '').length <= 91);
});

test('the canvas can propose a board from a sentence only when it knows the locale', async () => {
  assert.equal(createCanvasApi('s', {}).fromSentence, undefined);
  const sent: unknown[] = [];
  const steps: string[] = [];
  const assistant = {
    async send(project: string, specialist: string, body: unknown, handlers?: unknown) {
      sent.push({ project, specialist, body });
      (handlers as { onStep: (id: string, text: string) => void }).onStep(
        'structuring',
        'Sketching',
      );
      return {
        ok: true as const,
        message: {
          id: 'm',
          role: 'assistant' as const,
          text: 'Done.',
          withheld: false,
          thoughtSeconds: null,
          cards: [
            {
              index: 0,
              title: 't',
              why: null,
              criterion: null,
              paid: false,
              cost: null,
              state: 'pending' as const,
              reason: null,
            },
          ],
        },
      };
    },
  };
  const fakeFetch = (async (url: string) => {
    assert.ok(url.endsWith('/v1/projects/s/proposals'));
    return new Response(
      JSON.stringify([
        { id: 'old', request: 'older', changes: [] },
        { id: 'pb', request: 'una frase de tres palabras', changes: [], decided: {} },
      ]),
      { headers: { 'content-type': 'application/json' } },
    );
  }) as unknown as typeof fetch;
  const api = createCanvasApi('s', { fetch: fakeFetch, locale: 'es', assistant });
  const result = await api.fromSentence?.('una frase de tres palabras', {
    onStep: (step) => steps.push(step.id),
  });
  assert.equal(result?.proposal?.id, 'pb'); // the one made from THIS sentence
  assert.deepEqual(steps, ['structuring']);
  assert.deepEqual(sent, [
    {
      project: 's',
      specialist: 'writer',
      body: {
        text: 'una frase de tres palabras',
        context: { screen: 'canvas', selection: [] },
        locale: 'es',
      },
    },
  ]);
});

test('toProposal titles an assign_gear change with its pieces and kit', () => {
  const proposal = toProposal({
    id: 'p2',
    changes: [
      {
        op: 'assign_gear',
        data: { code: '1.3', items: ['Sony α7 IV', 'ND 64'], kit: 'Kit dron' },
        why: '',
      },
    ],
  });
  assert.equal(proposal.changes[0]?.title, '1.3 · Sony α7 IV, ND 64, Kit dron');
});

// Undo/redo on the board (canvas-ui `history.ts`, imported from source: it only imports types)
// driven over this HTTP adapter against a server kept in memory: the requests it sends and that
// the stored board ends where it started.
import {
  applyOp,
  createHistory,
  removedEntry,
  specOf,
} from '../../../../packages/canvas-ui/src/history.ts';

test('undo places back what the API stores, not what the card paints from it', () => {
  const view = toCanvasView({
    canvas: { id: 'c1', name: 'Ideas', viewport: null },
    nodes: [
      { id: 'a', kind: 'note', x: 0, y: 0, content: { text: 'Hola', assets: ['p1'] } },
      { id: 'b', kind: 'location', x: 0, y: 0, content: null, data: { name: 'Faro' }, ref: 'r' },
    ],
    edges: [],
  });
  const [note, place] = view.nodes as [CanvasNode, CanvasNode];
  assert.equal(note.content, 'Hola'); // the card paints the text
  assert.deepEqual(toNodeIn(specOf(note).node).content, { text: 'Hola', assets: ['p1'] });
  assert.deepEqual(place.content, { name: 'Faro' }); // painted from its row
  assert.equal(toNodeIn(specOf(place).node).content, null); // and not frozen into it
});

test('undo of a removed card places it back by its row id, at its box, with its edge; redo removes it', async () => {
  type Row = { id: string; kind: string; x: number; y: number; ref: string | null };
  let nodes: Row[] = [
    { id: 'n1', kind: 'shot', x: 40, y: 80, ref: 'row-1' },
    { id: 'n2', kind: 'note', x: 300, y: 80, ref: null },
  ];
  let edges = [{ id: 'e1', source: 'n1', target: 'n2', kind: 'sequence', label: null }];
  let seq = 0;
  const calls: string[] = [];
  const view = () => ({
    canvas: { id: 'c1', name: 'Ideas', viewport: null },
    nodes: nodes.map((n) => ({
      ...n,
      width: 220,
      height: 190,
      content: n.kind === 'note' ? { text: 'hi' } : null,
      origin: 'manual',
      proposal: null,
      data:
        n.kind === 'shot'
          ? { code: '1.1', what: '', reality: 'safe', frame_asset: null, essential: false }
          : null,
    })),
    edges: edges.map((e) => ({ ...e, proposal: null })),
  });
  const fakeFetch = (async (url: string, init?: RequestInit) => {
    const method = init?.method ?? 'GET';
    const body = typeof init?.body === 'string' ? JSON.parse(init.body) : null;
    const path = url.replace('/api/v1/projects/s', '');
    calls.push(`${method} ${path}`);
    let out: unknown = {};
    if (method === 'GET' && path === '/canvas') out = view();
    else if (method === 'DELETE' && path.startsWith('/canvas/nodes/')) {
      const id = path.split('/').pop();
      nodes = nodes.filter((n) => n.id !== id);
      edges = edges.filter((e) => e.source !== id && e.target !== id);
      return new Response(null, { status: 204 });
    } else if (method === 'POST' && path === '/canvas/nodes') {
      const placed = (body as Row[]).map((n) => {
        const id = `p${++seq}`;
        nodes.push({ id, kind: n.kind, x: n.x + 9, y: n.y, ref: n.ref ?? null }); // nudged
        return id;
      });
      out = { ...view(), placed };
    } else if (method === 'PATCH' && path === '/canvas/nodes/positions') {
      for (const m of body as Row[]) Object.assign(nodes.find((n) => n.id === m.id) ?? {}, m);
    } else if (method === 'POST' && path === '/canvas/edges') {
      const ids = (body as typeof edges).map((e) => {
        const id = `q${++seq}`;
        edges.push({ ...e, id });
        return id;
      });
      out = { count: ids.length, ids };
    }
    return new Response(JSON.stringify(out), {
      status: 200,
      headers: { 'content-type': 'application/json' },
    });
  }) as unknown as typeof fetch;

  const api = createCanvasApi('s', { fetch: fakeFetch });
  const history = createHistory();
  const before = await api.getCanvas();
  assert.equal(before.nodes[0]?.ref, 'row-1'); // the view's row id reaches the canvas
  const step = removedEntry(before, ['n1']);
  assert.ok(step);
  await api.removeNode('n1');

  calls.length = 0;
  await applyOp(step.undo, api, history, await api.getCanvas());
  assert.deepEqual(calls, [
    'GET /canvas',
    'POST /canvas/nodes',
    'PATCH /canvas/nodes/positions',
    'POST /canvas/edges',
  ]);
  const back = nodes.find((n) => n.kind === 'shot');
  assert.deepEqual(back, {
    id: 'p1',
    kind: 'shot',
    x: 40,
    y: 80,
    ref: 'row-1',
    width: 220,
    height: 190,
  });
  assert.deepEqual(
    edges.map((e) => [e.source, e.target]),
    [['p1', 'n2']],
  );

  calls.length = 0;
  await applyOp(step.redo, api, history, await api.getCanvas());
  assert.deepEqual(calls, ['GET /canvas', 'DELETE /canvas/nodes/p1']);
  assert.deepEqual(
    nodes.map((n) => n.id),
    ['n2'],
  );
  assert.deepEqual(edges, []);
});

test('toNodeIn sends a domain card by its row id', () => {
  const node = {
    kind: 'shot',
    x: 1,
    y: 2,
    width: 220,
    height: 190,
    content: null,
    data: null,
    ref: 'row-1',
  };
  assert.equal(toNodeIn(node as never).ref, 'row-1');
});
