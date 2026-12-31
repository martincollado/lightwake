// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { type AssistantClient, EMPTY_MENTION_SOURCES, type SendResult } from './assistantClient.ts';
import { lastTurn, type Message, parseStatus } from './assistantModel.ts';
import { AssistantController, cardKey, OPEN_STORAGE_KEY } from './assistantStore.ts';

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

const reply: Message = {
  id: 'a1',
  role: 'assistant',
  text: 'Te propongo 2.6b',
  withheld: false,
  thoughtSeconds: null,
  cards: [
    {
      index: 0,
      title: 'Nuevo plano 2.6b',
      why: null,
      criterion: null,
      paid: false,
      cost: null,
      state: 'pending',
      reason: null,
    },
    {
      index: 1,
      title: 'Viñeta',
      why: null,
      criterion: null,
      paid: true,
      cost: null,
      state: 'pending',
      reason: null,
    },
  ],
};

function setup(
  over: Partial<AssistantClient> = {},
  statusRaw: unknown = {
    state: 'active',
    specialist: 'director',
    used: 1,
    cap: 5,
    priced: true,
    findings: { warning: 2, note: 0 },
    proposals: 0,
  },
) {
  const calls: string[] = [];
  const client: AssistantClient = {
    status: async (screen) => {
      calls.push(`status:${screen}`);
      return (
        parseStatus(statusRaw, 'director') ?? {
          specialist: 'director',
          status: 'off',
          counts: { warnings: 0, notes: 0, proposals: 0 },
          usage: null,
        }
      );
    },
    findings: async () => [
      {
        id: 'f',
        severity: 'warning',
        title: 'T',
        figure: null,
        source: 's',
        entity: { kind: 'shot', code: '2.3' },
      },
    ],
    thread: async () => ({ messages: [], usage: null }),
    threads: async () => [],
    createThread: async () => null,
    renameThread: async () => ({ ok: false, code: 'server' }),
    deleteThread: async () => ({ ok: true }),
    cancelTurn: async () => true,
    mentionSources: async () => EMPTY_MENTION_SOURCES,
    send: async (_p, _s, _b, handlers) => {
      handlers?.onStep?.('s1', 'Leyendo');
      handlers?.onText?.('Una frase. ');
      return { ok: true, message: reply } satisfies SendResult;
    },
    decideCard: async (_p, _s, _m, _i, action) => ({
      ok: true,
      result: { state: action === 'accept' ? 'applied' : 'discarded', reason: null },
    }),
    rate: async (_id, score, comment) => ({ ok: true, feedback: { score, comment } }),
    unrate: async () => ({ ok: true, feedback: null }),
    quality: async () => null,
    ...over,
  };
  const store = new Map<string, string>();
  const controller = new AssistantController(
    client,
    { getItem: (k) => store.get(k) ?? null, setItem: (k, v) => void store.set(k, v) },
    () => 0,
  );
  controller.setContext({ screen: 'shots', project: 'demo', locale: 'es' });
  return { controller, calls, store };
}

test('context change reads status then findings; no project means no findings', async () => {
  const { controller } = setup();
  await tick();
  const s = controller.getSnapshot();
  assert.equal(s.status?.status, 'active');
  assert.equal(s.findings.length, 1);
  controller.setContext({ screen: 'settings', project: null, locale: 'es' });
  await tick();
  assert.equal(controller.getSnapshot().findings.length, 0);
});

test('an off status paints no findings and blocks sending', async () => {
  const { controller } = setup({}, { state: 'off' });
  await tick();
  assert.equal(controller.getSnapshot().findings.length, 0);
  assert.equal(await controller.send('hola'), false);
});

test('open state persists and the panel loads the thread when opened', async () => {
  let threads = 0;
  const { controller, store } = setup({
    thread: async () => {
      threads++;
      return { messages: [], usage: { used: 4, cap: 5 } };
    },
  });
  await tick();
  controller.setOpen(true);
  await tick();
  assert.equal(store.get(OPEN_STORAGE_KEY), '1');
  assert.equal(threads, 1);
  assert.deepEqual(controller.getSnapshot().status?.usage, { used: 4, cap: 5 }); // from the thread
  controller.toggle();
  assert.equal(controller.getSnapshot().open, false);
});

test('send: live steps and text, then the message with cards and the new usage', async () => {
  const { controller } = setup();
  await tick();
  const ok = await controller.send('  ¿Y si no subastan?  ');
  assert.equal(ok, true);
  const s = controller.getSnapshot();
  assert.equal(s.sending, false);
  assert.equal(s.liveText, '');
  assert.deepEqual(s.steps, []);
  assert.deepEqual(
    s.thread.map((m) => m.role),
    ['user', 'assistant'],
  );
  assert.equal(s.thread[0]?.text, '¿Y si no subastan?');
  assert.equal(s.thread[1]?.cards.length, 2);
  assert.equal(s.status?.usage?.cap, 5);
});

test('after a message the counter is read again from the status', async () => {
  let reads = 0;
  const { controller } = setup({
    status: async () => {
      reads++;
      return parseStatus(
        { state: 'active', used: reads === 1 ? 1 : 7, cap: 5, priced: true },
        'director',
      ) as NonNullable<ReturnType<typeof parseStatus>>;
    },
  });
  await tick();
  assert.deepEqual(controller.getSnapshot().status?.usage, { used: 1, cap: 5 });
  await controller.send('hola');
  await tick();
  assert.deepEqual(controller.getSnapshot().status?.usage, { used: 7, cap: 5 }); // the server's
});

test('send sends the screen context with the selection', async () => {
  let body: unknown;
  const { controller } = setup({
    send: async (_p, _s, b) => {
      body = b;
      return { ok: true, message: reply };
    },
  });
  await tick();
  controller.setSelection([{ kind: 'shot', code: '2.1' }]);
  await controller.send('hola');
  assert.deepEqual(body, {
    text: 'hola',
    context: { screen: 'shots', selection: [{ kind: 'shot', code: '2.1' }] },
    locale: 'es',
  });
  // Only scalars reach the backend: a plural entity never goes into the context.
  controller.setSelection([{ kind: 'location', name: 'Lonja', codes: ['1.1'] }]);
  await controller.send('otra');
  assert.deepEqual((body as { context: unknown }).context, {
    screen: 'shots',
    selection: [{ kind: 'location', name: 'Lonja' }],
  });
});

test('a cap error flips the status, drops the optimistic message and keeps findings', async () => {
  const { controller } = setup({ send: async () => ({ ok: false, code: 'cap', reload: false }) });
  await tick();
  assert.equal(await controller.send('hola'), false);
  const s = controller.getSnapshot();
  assert.equal(s.error, 'cap');
  assert.equal(s.status?.status, 'cap');
  assert.equal(s.thread.length, 0);
  assert.equal(s.findings.length, 1);
  assert.equal(await controller.send('otra'), false); // no longer sendable
});

test('the context never exceeds what the backend accepts (20 entities)', async () => {
  let body: { context: { selection: unknown[] } } | undefined;
  const { controller } = setup({
    send: async (_p, _s, b) => {
      body = b as typeof body;
      return { ok: true, message: reply };
    },
  });
  await tick();
  controller.setSelection(Array.from({ length: 25 }, (_, i) => ({ kind: 'shot', code: `1.${i}` })));
  await controller.send('hola');
  assert.equal(body?.context.selection.length, 20);
});

test('an unpriced refusal flips the status to unpriced and blocks sending', async () => {
  const { controller } = setup({
    send: async () => ({ ok: false, code: 'unpriced', reload: false }),
  });
  await tick();
  assert.equal(await controller.send('hola'), false);
  const s = controller.getSnapshot();
  assert.equal(s.error, 'unpriced');
  assert.equal(s.status?.status, 'unpriced');
  assert.equal(s.findings.length, 1);
});

test('card decisions: accept applies, discard then undo returns to pending', async () => {
  const { controller } = setup();
  await tick();
  await controller.send('hola');
  await controller.decide('a1', 0, 'accept');
  assert.equal(controller.getSnapshot().thread[1]?.cards[0]?.state, 'applied');
  await controller.decide('a1', 0, 'discard'); // already applied: ignored
  assert.equal(controller.getSnapshot().thread[1]?.cards[0]?.state, 'applied');
  await controller.decide('a1', 1, 'discard');
  assert.equal(controller.getSnapshot().thread[1]?.cards[1]?.state, 'discarded');
  await controller.decide('a1', 1, 'undo');
  assert.equal(controller.getSnapshot().thread[1]?.cards[1]?.state, 'pending');
});

test('a refused or failed accept becomes error with the reason', async () => {
  const { controller } = setup({
    decideCard: async () => ({
      ok: true,
      result: { state: 'error', reason: 'El plano ya no existe' },
    }),
  });
  await tick();
  await controller.send('hola');
  await controller.decide('a1', 0, 'accept');
  const card = controller.getSnapshot().thread[1]?.cards[0];
  assert.equal(card?.state, 'error');
  assert.equal(card?.reason, 'El plano ya no existe');

  const failing = setup({
    decideCard: async () => ({ ok: false, reason: null, status: 0 }),
  });
  await tick();
  await failing.controller.send('hola');
  await failing.controller.decide('a1', 0, 'accept');
  assert.equal(failing.controller.getSnapshot().thread[1]?.cards[0]?.state, 'error');
});

test('a paid card is never decided by itself: nothing is accepted without a call', async () => {
  let accepted = 0;
  const { controller } = setup({
    decideCard: async () => {
      accepted++;
      return { ok: true, result: { state: 'applied', reason: null } };
    },
  });
  await tick();
  await controller.send('hola');
  assert.equal(accepted, 0);
  assert.ok(controller.getSnapshot().thread[1]?.cards.every((c) => c.state === 'pending'));
});

test('a card already decided elsewhere (409) reloads the thread', async () => {
  let threads = 0;
  const { controller } = setup({
    thread: async () => {
      threads++;
      return { messages: [], usage: null };
    },
    decideCard: async () => ({ ok: false, reason: 'conflict', status: 409 }),
  });
  await tick();
  controller.setOpen(true);
  await tick();
  await controller.send('hola');
  const before = threads;
  await controller.decide('a1', 0, 'accept');
  await tick();
  assert.ok(threads > before);
});

test('the first context reads the status even when it equals the initial one (projects, no project)', async () => {
  const calls: string[] = [];
  const client = {
    status: async (screen: string, project: string | null) => {
      calls.push(`${screen}:${project}`);
      return parseStatus({ state: 'active', priced: true }, 'director');
    },
    findings: async () => {
      calls.push('findings');
      return [];
    },
    thread: async () => ({ messages: [], usage: null }),
  } as unknown as AssistantClient;
  const controller = new AssistantController(client);
  controller.setContext({ screen: 'projects', project: null, locale: 'es' });
  await tick();
  assert.deepEqual(calls, ['projects:null']); // no project: no findings call
  assert.equal(controller.getSnapshot().status?.status, 'active');
  // Opening the panel without a project must not try to load a thread.
  controller.setOpen(true);
  await tick();
  assert.equal(controller.getSnapshot().threadLoaded, false);
});

test('a thread that loads after the panel opens does not clear the focused finding', async () => {
  const { controller } = setup({
    thread: async () => ({ messages: [{ ...reply, id: 'old' }], usage: null }),
  });
  await tick();
  controller.focusFinding('f');
  await tick();
  const s = controller.getSnapshot();
  assert.equal(s.open, true);
  assert.equal(s.focusedFinding, 'f');
  assert.equal(s.thread.length, 1);
});

test('cardKey is stable', () => {
  assert.equal(cardKey('m', 2), 'm:2');
});

// --- retry and edit use the chips the server stored -------------------------------------------

const CHIPS = [{ kind: 'shot' as const, ref: '2.6', label: 'Plano 2.6' }];
const STORED: Message = {
  ...reply,
  id: 'u1',
  role: 'user',
  text: 'mira @2.6',
  cards: [],
  mentions: CHIPS,
};

test('retry and edit resend the chips the server stored with the message', async () => {
  const bodies: { text: string; mentions?: unknown; replace_last?: boolean }[] = [];
  const { controller } = setup({
    thread: async () => ({ messages: [STORED, reply], usage: null, threadId: 't1' }),
    send: async (_p, _s, b) => {
      bodies.push(b as (typeof bodies)[number]);
      return { ok: true, message: { ...reply, threadId: 't1' } };
    },
  });
  controller.setOpen(true);
  await tick();
  await tick();
  // nothing was sent from this page: a reloaded thread is enough
  assert.equal(await controller.retry(), true);
  assert.deepEqual(bodies[0]?.mentions, [{ kind: 'shot', ref: '2.6' }]);
  assert.equal(bodies[0]?.replace_last, true);
  await tick();
  await tick();
  assert.equal(await controller.editLast('mira otra vez @2.6'), true);
  assert.deepEqual(bodies[1]?.mentions, [{ kind: 'shot', ref: '2.6' }]);
});

test('an edit with chips of its own wins, and an explicit empty list drops them', async () => {
  const bodies: { mentions?: unknown }[] = [];
  const { controller } = setup({
    thread: async () => ({ messages: [STORED, reply], usage: null, threadId: 't1' }),
    send: async (_p, _s, b) => {
      bodies.push(b as (typeof bodies)[number]);
      return { ok: true, message: { ...reply, threadId: 't1' } };
    },
  });
  controller.setOpen(true);
  await tick();
  await tick();
  await controller.editLast('x', [{ kind: 'part', ref: '1', label: 'Parte 1' }]);
  assert.deepEqual(bodies[0]?.mentions, [{ kind: 'part', ref: '1' }]);
  await tick();
  await tick();
  await controller.editLast('y', []);
  assert.deepEqual(bodies[1]?.mentions, []);
});

test('a message from before the server kept chips sends none on retry', async () => {
  const bodies: { mentions?: unknown }[] = [];
  const old: Message = { ...STORED, mentions: undefined };
  const { controller } = setup({
    thread: async () => ({ messages: [old, reply], usage: null, threadId: 't1' }),
    send: async (_p, _s, b) => {
      bodies.push(b as (typeof bodies)[number]);
      return { ok: true, message: { ...reply, threadId: 't1' } };
    },
  });
  controller.setOpen(true);
  await tick();
  await tick();
  await controller.retry();
  assert.equal('mentions' in (bodies[0] ?? {}), false);
});

test('a message sent from here shows its chips at once and the thread keeps them', async () => {
  const { controller } = setup({
    thread: async () => ({ messages: [], usage: null, threadId: 't1' }),
    send: async () => ({ ok: true, message: { ...reply, threadId: 't1' } }),
  });
  await tick();
  await controller.send('mira @2.6', { mentions: CHIPS });
  const local = controller.getSnapshot().thread.find((m) => m.role === 'user');
  assert.deepEqual(local?.mentions, CHIPS);
});

const refused =
  (code: 'blocked' | 'guardrail', reason: 'secrets' | 'other' | null = null) =>
  async () =>
    ({ ok: false, code, reload: true, reason }) satisfies SendResult;

test('a refused message stays in the thread as «not sent», with its text and why', async () => {
  const { controller } = setup({ send: refused('blocked', 'secrets') });
  await tick();
  // handled, so the box lets go of the text: it lives in the thread now
  assert.equal(await controller.send('mi clave AKIA…'), true);
  const s = controller.getSnapshot();
  assert.equal(s.error, null); // the notice lives in the thread, not in a line of error
  assert.equal(s.sending, false);
  assert.equal(s.thread.length, 1);
  const kept = s.thread[0];
  assert.equal(kept?.role, 'user');
  assert.equal(kept?.text, 'mi clave AKIA…');
  assert.deepEqual(kept?.unsent, { kind: 'blocked', reason: 'secrets' });
  // there is no turn to retry or edit: the server holds no answer for it
  assert.equal(lastTurn(s.thread), null);
});

test('«Editar el mensaje» forgets the text here: it is the box that holds it now', async () => {
  const { controller } = setup({ send: refused('blocked', 'secrets') });
  await tick();
  await controller.send('secreto');
  const id = controller.getSnapshot().thread[0]?.id ?? '';
  controller.forgetUnsentText(id);
  assert.equal(controller.getSnapshot().thread[0]?.text, '');
  assert.ok(controller.getSnapshot().thread[0]?.unsent);
});

test('a guardrail that could not run offers «Reintentar», which sends the same text again', async () => {
  let attempts = 0;
  const { controller } = setup({
    send: async () => {
      attempts += 1;
      return attempts === 1
        ? ({ ok: false, code: 'guardrail', reload: true, reason: null } satisfies SendResult)
        : ({ ok: true, message: reply } satisfies SendResult);
    },
  });
  await tick();
  await controller.send('  hola  ');
  const first = controller.getSnapshot().thread[0];
  assert.deepEqual(first?.unsent, { kind: 'failed', reason: null });
  assert.equal(await controller.retryUnsent(first?.id ?? ''), true);
  assert.equal(attempts, 2);
  const roles = controller.getSnapshot().thread.map((m) => [m.role, m.unsent ?? null]);
  assert.deepEqual(roles, [
    ['user', null],
    ['assistant', null],
  ]); // the notice is gone: only the new turn is left
  assert.equal(controller.getSnapshot().thread[0]?.text, 'hola');
});

test('a blocked message has no retry: only a failed check does', async () => {
  const { controller } = setup({ send: refused('blocked', 'other') });
  await tick();
  await controller.send('algo');
  assert.equal(await controller.retryUnsent(controller.getSnapshot().thread[0]?.id ?? ''), false);
});

test('rating paints the saved thumbs in the thread and taking it back clears it', async () => {
  const rated: unknown[] = [];
  const { controller } = setup({
    rate: async (id, score, comment) => {
      rated.push([id, score, comment]);
      return { ok: true, feedback: { score, comment } };
    },
  });
  await tick();
  await controller.send('hola');
  const answerId = controller.getSnapshot().thread[1]?.id ?? '';
  const result = await controller.rate(answerId, 0, 'falta la marea');
  assert.equal(result.ok, true);
  assert.deepEqual(rated, [[answerId, 0, 'falta la marea']]);
  assert.deepEqual(controller.getSnapshot().thread[1]?.feedback, {
    score: 0,
    comment: 'falta la marea',
  });
  await controller.unrate(answerId);
  assert.equal(controller.getSnapshot().thread[1]?.feedback, null);
});

test('a rating that fails changes nothing on screen', async () => {
  const { controller } = setup({ rate: async () => ({ ok: false, code: 'network' }) });
  await tick();
  await controller.send('hola');
  const answerId = controller.getSnapshot().thread[1]?.id ?? '';
  const result = await controller.rate(answerId, 1, null);
  assert.equal(result.ok, false);
  assert.equal(controller.getSnapshot().thread[1]?.feedback ?? null, null);
});

test('retrying one refused message leaves the other notices alone, and a failed retry brings back only itself', async () => {
  let attempt = 0;
  const { controller } = setup({
    send: async () => {
      attempt += 1;
      return { ok: false, code: 'guardrail', reload: true, reason: null } satisfies SendResult;
    },
  });
  await tick();
  await controller.send('uno');
  await controller.send('dos');
  const [a, b] = controller.getSnapshot().thread;
  assert.deepEqual([a?.text, b?.text], ['uno', 'dos']);
  await controller.retryUnsent(a?.id ?? '');
  const texts = controller.getSnapshot().thread.map((m) => m.text);
  assert.deepEqual(texts.sort(), ['dos', 'uno']); // both notices, none lost, none doubled
  assert.equal(attempt, 3);
  assert.ok(controller.getSnapshot().thread.every((m) => m.unsent));
});

test('a retry that finishes after the person moved to another project does not land in it', async () => {
  let release: (r: SendResult) => void = () => {};
  let calls = 0;
  const { controller } = setup({
    send: async () => {
      calls += 1;
      if (calls === 1) return { ok: false, code: 'guardrail', reload: true, reason: null };
      return new Promise<SendResult>((resolve) => {
        release = resolve;
      });
    },
  });
  await tick();
  await controller.send('hola');
  const id = controller.getSnapshot().thread[0]?.id ?? '';
  const pending = controller.retryUnsent(id);
  controller.setContext({ screen: 'shots', project: 'otro', locale: 'es' });
  await tick();
  release({ ok: false, code: 'guardrail', reload: true, reason: null });
  await pending;
  assert.equal(controller.getSnapshot().project, 'otro');
  assert.deepEqual(
    controller.getSnapshot().thread.map((m) => m.text),
    [], // nothing of the other conversation comes along
  );
});

test('a refused edit keeps the turn it would have replaced, and its retry replaces it again', async () => {
  const bodies: unknown[] = [];
  let refuse = true;
  const turn: Message[] = [
    { ...reply, id: 'u1', role: 'user', text: 'uno', cards: [], mentions: [] },
    { ...reply, id: 'a1', cards: [] },
  ];
  const { controller } = setup({
    thread: async () => ({ messages: turn, usage: { used: 1, cap: 5 } }),
    send: async (_p, _s, body) => {
      bodies.push(body);
      return refuse
        ? ({ ok: false, code: 'guardrail', reload: true, reason: null } satisfies SendResult)
        : ({ ok: true, message: reply } satisfies SendResult);
    },
  });
  await tick();
  controller.setOpen(true);
  await tick();
  assert.deepEqual(
    controller.getSnapshot().thread.map((m) => m.id),
    ['u1', 'a1'],
  );
  await controller.editLast('uno (editado)');
  const after = controller.getSnapshot().thread;
  // the question and its answer are still on screen, with the notice after them
  assert.deepEqual(
    after.map((m) => [m.role, Boolean(m.unsent)]),
    [
      ['user', false],
      ['assistant', false],
      ['user', true],
    ],
  );
  assert.equal(after[2]?.text, 'uno (editado)');
  refuse = false;
  await controller.retryUnsent(after[2]?.id ?? '');
  assert.equal((bodies.at(-1) as { replace_last?: boolean }).replace_last, true);
});

test('recheck reads the notices again without disturbing a chat that is loading', async () => {
  let notices = 1;
  let land: () => void = () => {};
  const { controller } = setup({
    findings: async () =>
      Array.from({ length: notices }, (_, i) => ({
        id: `f${i}`,
        severity: 'warning' as const,
        title: 'T',
        figure: null,
        source: 's',
        entity: null,
      })),
    thread: () =>
      new Promise((resolve) => {
        land = () => resolve({ messages: [reply], usage: null });
      }),
  });
  await tick();
  assert.equal(controller.getSnapshot().findings.length, 1);
  controller.setOpen(true);
  await tick();
  notices = 0;
  await controller.recheck();
  assert.equal(controller.getSnapshot().findings.length, 0);
  land();
  await tick();
  assert.equal(controller.getSnapshot().thread.length, 1);
});

test('recheck keeps the notices on screen when the read fails', async () => {
  let down = false;
  const row = { id: 'f', severity: 'warning' as const, title: 'T', figure: null, source: 's' };
  const { controller } = setup({
    findings: async () => {
      if (down) throw new Error('down');
      return [{ ...row, entity: null }];
    },
  });
  await tick();
  down = true;
  await controller.recheck();
  assert.equal(controller.getSnapshot().findings.length, 1);
});
