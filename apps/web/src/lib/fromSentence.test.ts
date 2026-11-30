// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import type { Proposal } from '@lightwake/canvas-ui';
import type { SendResult } from '../components/assistant/assistantClient.ts';
import { BOARD_CONTEXT, BoardError, proposeBoard } from './fromSentence.ts';

const card = {
  index: 0,
  title: 't',
  why: null,
  criterion: null,
  paid: false,
  cost: null,
  state: 'pending' as const,
  reason: null,
};
const message = (over: Record<string, unknown> = {}) => ({
  id: 'm1',
  role: 'assistant' as const,
  text: 'Propongo una estructura.',
  cards: [card, card],
  withheld: false,
  thoughtSeconds: 1.2,
  ...over,
});
const board = (id: string): Proposal => ({
  id,
  summary: '',
  criteria: [],
  estimated_cost: null,
  changes: [],
});

function setup(result: SendResult, pending: { request?: string; proposal: Proposal }[] = []) {
  const calls: { project: string; specialist: string; body: unknown }[] = [];
  const steps: string[] = [];
  let reads = 0;
  const run = () =>
    proposeBoard({
      client: {
        async send(project, specialist, body, handlers) {
          calls.push({ project, specialist, body });
          handlers?.onStep?.('reading_project', 'Leyendo el proyecto');
          handlers?.onStep?.('structuring', 'Esbozando la estructura entera');
          return result;
        },
      },
      slug: 'nuevo',
      sentence: 'Corto de tres minutos sobre el puerto',
      locale: 'es',
      onStep: (s) => steps.push(`${s.id}:${s.text}`),
      pending: async () => {
        reads += 1;
        return pending;
      },
    });
  return { run, calls, steps, reads: () => reads };
}

test('the sentence goes to the Writer with the canvas context and its steps stream back', async () => {
  const t = setup({ ok: true, message: message() }, [
    { request: 'otra cosa', proposal: board('old') },
    { request: 'Corto de tres minutos sobre el puerto', proposal: board('mine') },
    { request: 'más tarde', proposal: board('later') },
  ]);
  const result = await t.run();
  assert.deepEqual(t.calls, [
    {
      project: 'nuevo',
      specialist: 'writer',
      body: {
        text: 'Corto de tres minutos sobre el puerto',
        context: BOARD_CONTEXT,
        locale: 'es',
      },
    },
  ]);
  assert.deepEqual(BOARD_CONTEXT, { screen: 'canvas', selection: [] });
  assert.deepEqual(t.steps, [
    'reading_project:Leyendo el proyecto',
    'structuring:Esbozando la estructura entera',
  ]);
  assert.equal(result.proposal?.id, 'mine');
  assert.equal(result.reply, 'Propongo una estructura.');
});

test('with no pending proposal asked from this sentence it takes the newest one', async () => {
  const t = setup({ ok: true, message: message() }, [
    { request: 'a', proposal: board('first') },
    { request: 'b', proposal: board('newest') },
  ]);
  assert.equal((await t.run()).proposal?.id, 'newest');
});

test('a question without cards gives only the reply and reads no proposal', async () => {
  const t = setup({ ok: true, message: message({ cards: [], text: 'Cuéntame algo más.' }) });
  const result = await t.run();
  assert.deepEqual(result, { proposal: null, reply: 'Cuéntame algo más.' });
  assert.equal(t.reads(), 0);
});

test('a held reply shows no text of the assistant', async () => {
  const t = setup({ ok: true, message: message({ withheld: true, text: 'veredicto' }) });
  assert.deepEqual(await t.run(), { proposal: null, reply: '' });
});

test('a failed turn throws its code (cap, off, network...) for the canvas to show', async () => {
  const t = setup({ ok: false, code: 'cap', reload: false });
  await assert.rejects(t.run(), (error: unknown) => {
    assert.ok(error instanceof BoardError);
    assert.equal(error.code, 'cap');
    return true;
  });
});
