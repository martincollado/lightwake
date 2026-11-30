// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { Message } from './assistantModel.ts';
import { detailsOf, safeUrl, shortTrace } from './details.ts';
import { figuresOf, parseQuality } from './quality.ts';

const base = {
  days: 7,
  traces: true,
  answers: 156,
  up: 38,
  down: 6,
  lens: null,
  instructions: null,
};

test('a member gets the figures and nothing of the owner', () => {
  const q = parseQuality(base);
  assert.ok(q);
  assert.equal(q.lensUrl, undefined); // no Lens row at all, not even «not configured»
  assert.equal(q.instructions, null);
  assert.deepEqual(figuresOf(q), {
    kind: 'some',
    up: 38,
    down: 6,
    rated: 44,
    answers: 156,
    usefulPct: 86,
  });
});

test('the owner gets the Lens page (or null when none is configured) and who serves the prompts', () => {
  const owner = parseQuality({
    ...base,
    lens: { url: 'https://llm.example.org/lens/ui/' },
    instructions: { source: 'litellm', specialists: ['director', 'nope', 'writer'] },
  });
  assert.equal(owner?.lensUrl, 'https://llm.example.org/lens/ui/');
  assert.deepEqual(owner?.instructions, { source: 'litellm', specialists: ['director', 'writer'] });
  assert.equal(parseQuality({ ...base, lens: { url: null } })?.lensUrl, null);
});

test('no traces say «no data»; no ratings say so; counts never go below what was rated', () => {
  assert.deepEqual(figuresOf(parseQuality({ ...base, traces: false }) as never), { kind: 'off' });
  assert.deepEqual(figuresOf(parseQuality({ ...base, up: 0, down: 0 }) as never), { kind: 'none' });
  const odd = figuresOf(parseQuality({ ...base, answers: 2, up: 5, down: 0 }) as never);
  assert.equal(odd.kind === 'some' && odd.answers, 5);
  assert.equal(parseQuality({ nonsense: true }), null);
  assert.equal(parseQuality({ ...base, up: -3, down: 'x' })?.down, 0);
});

const answer: Message = {
  id: 'a',
  role: 'assistant',
  text: 'x',
  cards: [],
  withheld: false,
  thoughtSeconds: null,
  model: 'gemini-3.5-flash',
  tokens: 1552,
  cost: null,
  createdAt: '2026-11-25T10:42:00+00:00',
};

test('the details of an answer: a missing price is null (said in words), a missing trace stays null', () => {
  const d = detailsOf(answer);
  assert.equal(d.model, 'gemini-3.5-flash');
  assert.equal(d.cost, null);
  assert.equal(d.traceId, null); // a member's answer carries none
  assert.equal(detailsOf({ ...answer, traceId: 'f'.repeat(32) }).traceId?.length, 32);
});

test('the trace id is shortened and only http(s) links are ever opened', () => {
  assert.equal(shortTrace('7f3a91c4d5e6f708192a3b4c5d6ee2b0'), '7f3a91c4…e2b0');
  assert.equal(shortTrace('abc'), 'abc');
  assert.equal(
    safeUrl('https://llm.example.org/lens/ui/?trace=1'),
    'https://llm.example.org/lens/ui/?trace=1',
  );
  assert.equal(safeUrl('javascript:alert(1)'), null);
  assert.equal(safeUrl('not a url'), null);
  assert.equal(safeUrl(null), null);
});
