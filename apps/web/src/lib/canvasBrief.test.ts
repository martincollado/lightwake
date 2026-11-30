// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { CanvasNode, CanvasView } from '@lightwake/canvas-ui';
import type { Brief } from './brief.ts';
import { briefNodeContent, deliverableChips, isBriefNode, withLiveBrief } from './canvasBrief.ts';

const brief = (extra: Partial<Brief> = {}): Brief => ({
  id: 'b',
  exists: true,
  project_id: 'p',
  client: 'Turismo Costa Norte',
  self_initiated: false,
  product: '',
  piece_type: '',
  due_date: null,
  launch_date: null,
  budget_amount: null,
  budget_currency: null,
  objective: 'Que quieran ir',
  key_points: ['a', 'b', 'c', 'd'],
  audience: '',
  tone: '',
  reference_ids: [],
  constraints: { max_duration_s: null, formats: [], mandatory: [] },
  deliverables: [
    { name: 'Principal', format: 'MP4', duration_s: 60, orientation: 'landscape' },
    { name: 'Vertical', format: '', duration_s: 30, orientation: 'portrait' },
    { name: 'Solo nombre', format: '', duration_s: null, orientation: null },
  ],
  raw_text: null,
  raw_text_at: null,
  updated_at: '2026-11-26T10:12:00+00:00',
  updated_by: null,
  updated_by_name: null,
  written: ['client', 'objective'],
  total_fields: 11,
  ...extra,
});

const node = (id: string, kind: string, content: unknown): CanvasNode =>
  ({
    id,
    kind,
    x: 0,
    y: 0,
    width: 360,
    height: 260,
    content,
    origin: 'manual',
    proposal: null,
    data: null,
  }) as CanvasNode;

const view = (nodes: CanvasNode[]): CanvasView => ({
  canvas: { id: 'c', name: 'main', viewport: null },
  nodes,
  edges: [],
});

test('the chips say aspect and length, then fall back to the name', () => {
  assert.deepEqual(deliverableChips(brief()), ['16:9 · 60 s', '9:16 · 30 s', 'Solo nombre']);
});

test('only a view node that says brief is a Brief node', () => {
  assert.equal(isBriefNode(node('1', 'view', { view: 'brief' })), true);
  assert.equal(isBriefNode(node('2', 'view', { view: 'board' })), false);
  assert.equal(isBriefNode(node('3', 'note', 'brief')), false);
  assert.equal(isBriefNode(node('4', 'view', null)), false);
});

test('the node is painted from the live brief and links to its page', () => {
  const content = briefNodeContent(brief(), 'faro de invierno', 'es');
  assert.equal(content.href, '/p/faro%20de%20invierno/brief');
  assert.equal(content.empty, false);
  assert.equal(content.objective, 'Que quieran ir');
  assert.equal(typeof content.edited, 'string');
  assert.equal(briefNodeContent(brief({ written: [] }), 's', 'es').empty, true);
});

test('withLiveBrief repaints Brief nodes only and leaves the rest of the board alone', () => {
  const board = view([node('1', 'view', { view: 'brief' }), node('2', 'view', { view: 'board' })]);
  const out = withLiveBrief(board, brief(), 'faro', 'es');
  const [first, second] = out.nodes;
  assert.ok(first && second);
  assert.equal((first.content as { objective: string }).objective, 'Que quieran ir');
  assert.deepEqual(second.content, { view: 'board' });
  // without a brief (the read failed), or without a Brief node, the board is returned as it was
  assert.equal(withLiveBrief(board, null, 'faro', 'es'), board);
  const plain = view([node('2', 'view', { view: 'board' })]);
  assert.equal(withLiveBrief(plain, brief(), 'faro', 'es'), plain);
});
