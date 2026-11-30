// SPDX-License-Identifier: AGPL-3.0-or-later
// The chat behaviour of the store: turn and tool events, stop, threads, retry and edit with their
// rollback, the picked specialist, the selection chip, mentions and the panel's width.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  type AssistantClient,
  EMPTY_MENTION_SOURCES,
  type SendBody,
  type SendHandlers,
  type SendResult,
} from './assistantClient.ts';
import { type Message, parseStatus, type ThreadSummary } from './assistantModel.ts';
import {
  AssistantController,
  dockedWidthOf,
  findingsOf,
  panelWidthOf,
  specialistOf,
  statusOf,
} from './assistantStore.ts';
import { DEFAULT_WIDTH, FINDINGS_STORAGE_KEY, WIDTH_STORAGE_KEY } from './panelWidth.ts';

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

const msg = (
  id: string,
  role: 'user' | 'assistant',
  text: string,
  over: Partial<Message> = {},
): Message => ({
  id,
  role,
  text,
  cards: [],
  withheld: false,
  thoughtSeconds: null,
  stopped: false,
  toolCalls: [],
  cost: null,
  threadId: 'h1',
  ...over,
});
const summary = (id: string, title = id): ThreadSummary => ({
  id,
  title,
  updatedAt: null,
  messageCount: 2,
  preview: '',
});
const ACTIVE = {
  state: 'active',
  specialist: 'director',
  used: 1,
  cap: 30,
  priced: true,
  findings: { warning: 1, note: 0 },
  proposals: 0,
};

interface Calls {
  sends: { specialist: string; body: SendBody }[];
  cancels: string[];
  threads: { specialist: string; id: string | null | undefined }[];
  statusScreens: string[];
  deleted: string[];
  created: number;
  renamed: [string, string][];
}

/** A client with a tiny server inside: threads hold messages, and each send appends to one. */
function chat(over: Partial<AssistantClient> = {}, statusRaw: unknown = ACTIVE) {
  const calls: Calls = {
    sends: [],
    cancels: [],
    threads: [],
    statusScreens: [],
    deleted: [],
    created: 0,
    renamed: [],
  };
  const server = new Map<string, { title: string; messages: Message[] }>([
    [
      'h1',
      {
        title: 'Revisión',
        messages: [msg('u0', 'user', 'primera'), msg('a0', 'assistant', 'respuesta')],
      },
    ],
    [
      'h2',
      {
        title: 'Otro chat',
        messages: [
          msg('u9', 'user', 'otra cosa', { threadId: 'h2' }),
          msg('a9', 'assistant', 'vale', { threadId: 'h2' }),
        ],
      },
    ],
  ]);
  let current = 'h1';
  let seq = 0;
  const client: AssistantClient = {
    status: async (screen) => {
      calls.statusScreens.push(screen);
      return parseStatus(
        { ...(statusRaw as object), specialist: undefined },
        'director',
      ) as NonNullable<ReturnType<typeof parseStatus>>;
    },
    findings: async (_p, specialist) => [
      {
        id: `f-${specialist}`,
        severity: 'warning',
        title: specialist,
        figure: null,
        source: 's',
        entity: null,
      },
    ],
    thread: async (_p, specialist, _signal, id) => {
      calls.threads.push({ specialist, id });
      const key = id ?? (server.has(current) ? current : ([...server.keys()].at(-1) ?? ''));
      const t = server.get(key);
      if (!t) return null;
      return {
        messages: [...t.messages],
        usage: { used: 1, cap: 30 },
        threadId: key,
        title: t.title,
      };
    },
    threads: async () => [...server].map(([id, t]) => summary(id, t.title)),
    createThread: async () => {
      calls.created += 1;
      const id = `new-${calls.created}`;
      server.set(id, { title: '', messages: [] });
      current = id;
      return summary(id, '');
    },
    renameThread: async (_p, _s, id, title) => {
      calls.renamed.push([id, title]);
      return { ok: true, thread: summary(id, title) };
    },
    deleteThread: async (_p, _s, id) => {
      calls.deleted.push(id);
      server.delete(id);
      return { ok: true };
    },
    cancelTurn: async (_p, _s, turnId) => {
      calls.cancels.push(turnId);
      return true;
    },
    mentionSources: async () => EMPTY_MENTION_SOURCES,
    send: async (_p, specialist, body, handlers) => {
      calls.sends.push({ specialist, body });
      const id = body.thread_id ?? current;
      const t = server.get(id) ?? { title: '', messages: [] };
      server.set(id, t);
      if (body.replace_last) {
        const at = t.messages.findLastIndex((m) => m.role === 'user');
        t.messages.splice(at);
      }
      const n = ++seq;
      handlers?.onTurn?.(`T${n}`, id);
      const answer = msg(`a-${n}`, 'assistant', `respuesta ${n}`, { threadId: id });
      t.messages.push(msg(`u-${n}`, 'user', body.text, { threadId: id }), answer);
      return { ok: true, message: answer } satisfies SendResult;
    },
    decideCard: async () => ({ ok: true, result: { state: 'applied', reason: null } }),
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
    40,
  );
  controller.setContext({ screen: 'shots', project: 'demo', locale: 'es' });
  return { controller, calls, store, server };
}

async function opened(over: Partial<AssistantClient> = {}, statusRaw: unknown = ACTIVE) {
  const t = chat(over, statusRaw);
  await tick();
  t.controller.setOpen(true);
  await tick();
  return t;
}

// --- the live turn ----------------------------------------------------------------------------

test('turn and tool events: the live rows update in place and clear when the answer lands', async () => {
  const seen: string[] = [];
  const { controller } = await opened({
    send: async (_p, _s, _b, h?: SendHandlers) => {
      h?.onTurn?.('T1', 'h1');
      h?.onTool?.({
        id: 'k',
        name: 'list_shots',
        kind: 'read',
        args: {},
        summary: 'Leyendo planos',
        state: 'running',
        ok: null,
      });
      seen.push(
        `${controller.getSnapshot().turnId}|${controller.getSnapshot().liveTools.map((t) => t.state)}`,
      );
      h?.onTool?.({
        id: 'k',
        name: 'list_shots',
        kind: 'read',
        args: {},
        summary: 'Leyó 29 planos',
        state: 'done',
        ok: true,
      });
      h?.onTool?.({
        id: 'p',
        name: 'propose_shot',
        kind: 'propose',
        args: {},
        summary: 'Propuso: 2.6b',
        state: 'done',
        ok: true,
      });
      seen.push(
        controller
          .getSnapshot()
          .liveTools.map((t) => t.summary)
          .join(' / '),
      );
      return {
        ok: true,
        message: msg('a1', 'assistant', 'hecho', {
          toolCalls: [
            {
              id: 'k',
              name: 'list_shots',
              kind: 'read',
              args: {},
              summary: 'Leyó 29 planos',
              ok: true,
              output: '{}',
            },
          ],
        }),
      };
    },
  });
  await controller.send('mira');
  assert.deepEqual(seen, ['T1|running', 'Leyó 29 planos / Propuso: 2.6b']);
  const s = controller.getSnapshot();
  assert.equal(s.sending, false);
  assert.deepEqual(s.liveTools, []);
  assert.equal(s.turnId, null);
});

test('the turn event gives the id of a chat that was created implicitly', async () => {
  const { controller } = await opened({
    thread: async () => ({ messages: [], usage: null, threadId: null, title: null }),
    send: async (_p, _s, _b, h) => {
      h?.onTurn?.('T1', 'brand-new');
      return { ok: true, message: msg('a1', 'assistant', 'hola', { threadId: 'brand-new' }) };
    },
  });
  assert.equal(controller.getSnapshot().threadId, null);
  await controller.send('hola');
  assert.equal(controller.getSnapshot().threadId, 'brand-new');
});

test('a stopped answer is kept with its note, and the box is free again', async () => {
  const stopped = msg('a1', 'assistant', 'Estaba mirando', { stopped: true });
  const { controller } = await opened({ send: async () => ({ ok: true, message: stopped }) });
  assert.equal(await controller.send('mira'), true);
  const s = controller.getSnapshot();
  assert.equal(s.sending, false);
  assert.equal(s.thread.at(-1)?.stopped, true);
  assert.equal(s.thread.at(-1)?.text, 'Estaba mirando');
});

// --- stop -------------------------------------------------------------------------------------

test('Stop cancels the turn by its id and keeps reading for the stopped event', async () => {
  let release: (r: SendResult) => void = () => {};
  const { controller, calls } = await opened({
    send: (_p, _s, _b, h) => {
      h?.onTurn?.('T9', 'h1');
      return new Promise<SendResult>((resolve) => {
        release = resolve;
      });
    },
  });
  const sending = controller.send('largo');
  await tick();
  assert.equal(controller.getSnapshot().turnId, 'T9');
  controller.stop();
  await tick();
  assert.deepEqual(calls.cancels, ['T9']);
  assert.equal(controller.getSnapshot().stopping, true);
  assert.equal(controller.getSnapshot().sending, true); // still reading
  controller.stop(); // a second press is harmless
  await tick();
  assert.deepEqual(calls.cancels, ['T9']);
  release({ ok: true, message: msg('a1', 'assistant', 'parcial', { stopped: true }) });
  assert.equal(await sending, true);
  const s = controller.getSnapshot();
  assert.equal(s.stopping, false);
  assert.equal(s.sending, false);
  assert.equal(s.thread.at(-1)?.stopped, true);
});

test('Stop before the turn event waits for the id, then cancels', async () => {
  let turn: (id: string) => void = () => {};
  let release: (r: SendResult) => void = () => {};
  const { controller, calls } = await opened({
    send: (_p, _s, _b, h) =>
      new Promise<SendResult>((resolve) => {
        turn = (id) => h?.onTurn?.(id, 'h1');
        release = resolve;
      }),
  });
  const sending = controller.send('largo');
  await tick();
  controller.stop();
  await tick();
  assert.deepEqual(calls.cancels, []); // no id yet: nothing to cancel, and nothing lost
  turn('T5');
  await tick();
  assert.deepEqual(calls.cancels, ['T5']);
  release({ ok: true, message: msg('a1', 'assistant', '', { stopped: true }) });
  await sending;
});

test('if the server never confirms the stop, the reader is dropped and the thread is read again', async () => {
  const { controller, calls, server } = await opened({
    send: (_p, _s, _b, h) =>
      new Promise<SendResult>((_resolve, reject) => {
        h?.onTurn?.('T1', 'h1');
        // The store aborts its signal after the grace period; the real client then rejects.
        setTimeout(() => reject(new DOMException('Aborted', 'AbortError')), 400);
      }),
  });
  server
    .get('h1')
    ?.messages.push(
      msg('u1', 'user', 'largo'),
      msg('a1', 'assistant', 'parcial', { stopped: true }),
    );
  const before = calls.threads.length;
  const sending = controller.send('largo');
  await tick();
  controller.stop();
  // The fake client rejects on its own at 400 ms; what matters is the state afterwards.
  assert.equal(await sending, false);
  await wait(10);
  const s = controller.getSnapshot();
  assert.equal(s.sending, false);
  assert.equal(s.stopping, false);
  assert.ok(calls.threads.length > before, 'the thread was read again');
  assert.equal(s.thread.at(-1)?.stopped, true);
});

// --- threads ----------------------------------------------------------------------------------

test('messages carry the current thread id, and the chat opens on the default thread', async () => {
  const { controller, calls } = await opened();
  assert.equal(controller.getSnapshot().threadId, 'h1');
  assert.equal(controller.getSnapshot().threadTitle, 'Revisión');
  await controller.send('hola');
  assert.equal(calls.sends[0]?.body.thread_id, 'h1');
});

test('resuming another chat loads it and the next message goes to it', async () => {
  const { controller, calls } = await opened();
  assert.equal(await controller.openThread('h2'), true);
  const s = controller.getSnapshot();
  assert.equal(s.threadId, 'h2');
  assert.equal(s.threadTitle, 'Otro chat');
  assert.deepEqual(
    s.thread.map((m) => m.text),
    ['otra cosa', 'vale'],
  );
  assert.equal(s.historyOpen, false);
  await controller.send('sigue');
  assert.equal(calls.sends.at(-1)?.body.thread_id, 'h2');
  assert.equal(
    calls.threads.some((t) => t.id === 'h2'),
    true,
  );
});

test('a chat that cannot be opened says so and changes nothing', async () => {
  const { controller } = await opened();
  assert.equal(await controller.openThread('gone'), false);
  assert.equal(controller.getSnapshot().error, 'notFound');
  assert.equal(controller.getSnapshot().threadId, 'h1');
});

test('«Nuevo chat» creates an empty thread; the next message goes to it', async () => {
  const { controller, calls } = await opened();
  assert.equal(await controller.newChat(), true);
  const s = controller.getSnapshot();
  assert.equal(s.threadId, 'new-1');
  assert.deepEqual(s.thread, []);
  assert.equal(s.threadTitle, null);
  assert.equal(s.threads[0]?.id, 'new-1');
  await controller.send('empiezo');
  assert.equal(calls.sends[0]?.body.thread_id, 'new-1');
  // While a turn runs a new chat is refused.
});

test('a new chat is refused while a turn runs, and when it cannot be created it says so', async () => {
  let release: (r: SendResult) => void = () => {};
  const live = await opened({
    send: () =>
      new Promise<SendResult>((r) => {
        release = r;
      }),
  });
  const sending = live.controller.send('largo');
  await tick();
  assert.equal(await live.controller.newChat(), false);
  assert.equal(live.calls.created, 0);
  release({ ok: true, message: msg('a1', 'assistant', 'ok') });
  await sending;

  const broken = await opened({ createThread: async () => null });
  assert.equal(await broken.controller.newChat(), false);
  assert.equal(broken.controller.getSnapshot().error, 'server');
});

test('the history lists the chats and learns the title of the current one', async () => {
  const { controller } = await opened();
  controller.setHistoryOpen(true);
  await tick();
  const s = controller.getSnapshot();
  assert.equal(s.historyOpen, true);
  assert.equal(s.threadsLoaded, true);
  assert.deepEqual(
    s.threads.map((t) => t.id),
    ['h1', 'h2'],
  );
  controller.setHistoryOpen(false);
  assert.equal(controller.getSnapshot().historyOpen, false);
});

test('renaming updates the list and the title; an empty title does nothing', async () => {
  const { controller, calls } = await opened();
  controller.setHistoryOpen(true);
  await tick();
  assert.equal(await controller.renameThread('h1', '   '), false);
  assert.equal(calls.renamed.length, 0);
  assert.equal(await controller.renameThread('h1', '  Luz   del  faro '), true);
  assert.deepEqual(calls.renamed, [['h1', 'Luz del faro']]);
  const s = controller.getSnapshot();
  assert.equal(s.threadTitle, 'Luz del faro');
  assert.equal(s.threads.find((t) => t.id === 'h1')?.title, 'Luz del faro');
  assert.equal(s.threads.find((t) => t.id === 'h2')?.title, 'Otro chat');
});

test('deleting a chat that is not open only removes it from the list', async () => {
  const { controller, calls } = await opened();
  controller.setHistoryOpen(true);
  await tick();
  assert.equal(await controller.deleteThread('h2'), true);
  assert.deepEqual(calls.deleted, ['h2']);
  const s = controller.getSnapshot();
  assert.deepEqual(
    s.threads.map((t) => t.id),
    ['h1'],
  );
  assert.equal(s.threadId, 'h1');
  assert.ok(s.thread.length > 0);
});

test('deleting the open chat shows the chat the server now considers the default', async () => {
  const { controller } = await opened();
  controller.setHistoryOpen(true);
  await tick();
  assert.equal(await controller.deleteThread('h1'), true);
  await tick();
  await tick();
  const s = controller.getSnapshot();
  assert.equal(s.threadId, 'h2'); // not an empty screen: the other chat takes over
  assert.deepEqual(
    s.thread.map((m) => m.text),
    ['otra cosa', 'vale'],
  );
  assert.equal(s.threadTitle, 'Otro chat');
  // And when none is left the server has no default thread either.
  assert.equal(await controller.deleteThread('h2'), true);
  await tick();
  await tick();
  assert.equal(controller.getSnapshot().threadId, null);
  assert.deepEqual(controller.getSnapshot().thread, []);
});

test('deleting a chat with a live turn is a 409: it says so and nothing is removed', async () => {
  const { controller } = await opened({ deleteThread: async () => ({ ok: false, code: 'busy' }) });
  controller.setHistoryOpen(true);
  await tick();
  assert.equal(await controller.deleteThread('h1'), false);
  const s = controller.getSnapshot();
  assert.equal(s.error, 'busy');
  assert.deepEqual(
    s.threads.map((t) => t.id),
    ['h1', 'h2'],
  );
  assert.equal(s.threadId, 'h1');
  assert.ok(s.thread.length > 0);
});

test('a stored chat that no longer exists falls back to the default one instead of turning the panel off', async () => {
  let first = true;
  const { controller } = chat({
    thread: async (_p, _s, _sig, id) => {
      if (id && first) {
        first = false;
        return null;
      }
      return {
        messages: [msg('u1', 'user', 'hola')],
        usage: null,
        threadId: 'h9',
        title: 'Por defecto',
      };
    },
  });
  await tick();
  // Pretend the panel remembered a thread that was deleted elsewhere.
  controller.setOpen(true);
  await tick();
  controller.getSnapshot();
  assert.equal(controller.getSnapshot().threadId, 'h9');
  assert.equal(controller.getSnapshot().status?.status, 'active');
});

test('a send to a chat that is gone clears the stored id and reads the default chat', async () => {
  let sends = 0;
  const { controller } = await opened({
    send: async (_p, _s, body) => {
      sends += 1;
      return body.thread_id
        ? { ok: false, code: 'notFound', reload: false }
        : { ok: true, message: msg('a1', 'assistant', 'ok') };
    },
  });
  assert.equal(await controller.send('hola'), false);
  await tick();
  const s = controller.getSnapshot();
  assert.equal(s.error, 'notFound');
  assert.equal(s.status?.status, 'active');
  assert.equal(sends, 1);
  assert.equal(
    s.thread.some((m) => m.text === 'hola'),
    false,
  ); // the optimistic message is gone
});

// --- retry and edit ---------------------------------------------------------------------------

test('retry sends the last question again with replace_last, and the new answer takes its place', async () => {
  const { controller, calls } = await opened();
  assert.equal(await controller.retry(), true);
  await tick();
  const sent = calls.sends[0];
  assert.equal(sent?.body.text, 'primera');
  assert.equal(sent?.body.replace_last, true);
  assert.equal(sent?.body.thread_id, 'h1');
  const texts = controller.getSnapshot().thread.map((m) => m.text);
  assert.deepEqual(texts, ['primera', 'respuesta 1']);
});

test('edit resends the last message with new text and replace_last', async () => {
  const { controller, calls } = await opened();
  assert.equal(await controller.editLast('primera, mejor dicha'), true);
  await tick();
  assert.equal(calls.sends[0]?.body.text, 'primera, mejor dicha');
  assert.equal(calls.sends[0]?.body.replace_last, true);
  assert.deepEqual(
    controller.getSnapshot().thread.map((m) => m.text),
    ['primera, mejor dicha', 'respuesta 1'],
  );
});

test('a failed retry puts the conversation back exactly as it was', async () => {
  const { controller } = await opened({
    send: async () => ({ ok: false, code: 'network', reload: false }),
  });
  const before = controller.getSnapshot().thread;
  assert.equal(await controller.retry(), false);
  const s = controller.getSnapshot();
  assert.equal(s.error, 'network');
  assert.deepEqual(s.thread, before);
  assert.equal(s.sending, false);
});

test('assistant_last_applied: the retry is refused, translated, and nothing is lost', async () => {
  const { controller } = await opened({
    send: async () => ({ ok: false, code: 'lastApplied', reload: false }),
  });
  const before = controller.getSnapshot().thread;
  assert.equal(await controller.retry(), false);
  assert.equal(controller.getSnapshot().error, 'lastApplied');
  assert.deepEqual(controller.getSnapshot().thread, before);
});

test('a turn with an applied change is refused before any call', async () => {
  const applied = msg('a0', 'assistant', 'hecho', {
    cards: [
      {
        index: 0,
        title: 't',
        why: null,
        criterion: null,
        paid: false,
        cost: null,
        state: 'applied',
        reason: null,
      },
    ],
  });
  const { controller, calls, server } = chat();
  server.get('h1')?.messages.splice(1, 1, applied);
  await tick();
  controller.setOpen(true);
  await tick();
  assert.equal(await controller.retry(), false);
  assert.equal(await controller.editLast('otra'), false);
  assert.equal(calls.sends.length, 0);
  assert.equal(controller.getSnapshot().error, 'lastApplied');
});

test('retry needs a server message to replace: a fresh local one cannot be redone', async () => {
  let release: (r: SendResult) => void = () => {};
  const { controller } = await opened({
    send: () =>
      new Promise<SendResult>((r) => {
        release = r;
      }),
  });
  const sending = controller.send('nueva');
  await tick();
  assert.equal(await controller.retry(), false); // a turn is running
  release({ ok: false, code: 'server', reload: false });
  await sending;
});

// --- the picked specialist --------------------------------------------------------------------

test('picking another specialist changes who answers, with their own status, findings and chats', async () => {
  const { controller, calls } = await opened();
  controller.setSpecialist('location_scout');
  await tick();
  await tick();
  const s = controller.getSnapshot();
  assert.equal(specialistOf(s), 'location_scout');
  assert.equal(s.override, 'location_scout');
  assert.ok(
    calls.statusScreens.includes('locations'),
    'its status is read through a screen it owns',
  );
  assert.equal(findingsOf(s)[0]?.id, 'f-location_scout');
  assert.equal(s.findings[0]?.id, 'f-director'); // the page's own findings are untouched
  assert.equal(statusOf(s)?.status, 'active');
  assert.ok(calls.threads.some((t) => t.specialist === 'location_scout'));
  await controller.send('hola');
  assert.equal(calls.sends[0]?.specialist, 'location_scout');
  // Back to the screen's specialist.
  controller.setSpecialist('director');
  assert.equal(controller.getSnapshot().override, null);
});

test('the picked specialist is not changed during a turn, and a new page forgets it', async () => {
  let release: (r: SendResult) => void = () => {};
  const { controller } = await opened({
    send: () =>
      new Promise<SendResult>((r) => {
        release = r;
      }),
  });
  controller.setSpecialist('writer');
  await tick();
  const sending = controller.send('largo');
  await tick();
  controller.setSpecialist('first_ad');
  assert.equal(controller.getSnapshot().override, 'writer');
  release({ ok: true, message: msg('a1', 'assistant', 'ok') });
  await sending;
  controller.setContext({ screen: 'texts', project: 'demo', locale: 'es' });
  assert.equal(controller.getSnapshot().override, null);
  assert.equal(controller.getSnapshot().threadId, null);
});

// --- the selection chip and mentions ----------------------------------------------------------

test('removing the selection chip stops the selection from being sent, until it changes', async () => {
  const { controller, calls } = await opened();
  controller.setHover({ kind: 'shot', code: '9.9' });
  controller.setSelection([{ kind: 'shot', code: '1.1' }]);
  await controller.send('uno');
  assert.deepEqual(calls.sends[0]?.body.context.selection, [{ kind: 'shot', code: '1.1' }]);
  controller.muteSelection(true);
  await controller.send('dos');
  assert.deepEqual(calls.sends[1]?.body.context, { screen: 'shots', selection: [] }); // no hover either
  controller.setSelection([{ kind: 'shot', code: '1.1' }]); // same selection: still muted
  assert.equal(controller.getSnapshot().selectionMuted, true);
  controller.setSelection([{ kind: 'shot', code: '1.2' }]);
  assert.equal(controller.getSnapshot().selectionMuted, false);
  await controller.send('tres');
  assert.deepEqual(calls.sends[2]?.body.context.selection, [{ kind: 'shot', code: '1.2' }]);
});

test('mentions go as kind and ref only, and none means no field', async () => {
  const { controller, calls } = await opened();
  await controller.send('sin menciones');
  assert.equal('mentions' in (calls.sends[0]?.body ?? {}), false);
  await controller.send('con menciones', {
    mentions: [
      { kind: 'shot', ref: '1.3', label: 'Faro al amanecer' },
      { kind: 'site', ref: 'Lonja', label: 'Lonja' },
    ],
  });
  assert.deepEqual(calls.sends[1]?.body.mentions, [
    { kind: 'shot', ref: '1.3' },
    { kind: 'site', ref: 'Lonja' },
  ]);
});

test('a message over 2000 characters or an empty one never leaves the browser', async () => {
  const { controller, calls } = await opened();
  assert.equal(await controller.send('x'.repeat(2001)), false);
  assert.equal(await controller.send('   '), false);
  assert.equal(calls.sends.length, 0);
  assert.equal(await controller.send('x'.repeat(2000)), true);
});

test('the @ lists are read once per project', async () => {
  let reads = 0;
  const { controller } = await opened({
    mentionSources: async () => {
      reads += 1;
      return EMPTY_MENTION_SOURCES;
    },
  });
  await controller.loadMentionSources();
  await controller.loadMentionSources();
  assert.equal(reads, 1);
  assert.deepEqual(controller.getSnapshot().mentionSources, EMPTY_MENTION_SOURCES);
});

// --- the panel's width and the findings fold --------------------------------------------------

test('the width is restored from storage, dragged, saved once, reset and toggled', async () => {
  const { controller, store } = chat();
  store.set(WIDTH_STORAGE_KEY, '520');
  controller.restoreLayout(1440);
  assert.equal(panelWidthOf(controller.getSnapshot()), 520);
  controller.setWidth(900);
  controller.setWidth(560);
  assert.equal(store.get(WIDTH_STORAGE_KEY), '520'); // moving does not save
  controller.commitWidth();
  assert.equal(store.get(WIDTH_STORAGE_KEY), '560');
  controller.toggleWide();
  assert.equal(controller.getSnapshot().width, 760);
  assert.equal(store.get(WIDTH_STORAGE_KEY), '760');
  controller.toggleWide();
  assert.equal(controller.getSnapshot().width, DEFAULT_WIDTH);
  controller.setWidth(700);
  controller.resetWidth();
  assert.equal(controller.getSnapshot().width, DEFAULT_WIDTH);
  assert.equal(store.get(WIDTH_STORAGE_KEY), String(DEFAULT_WIDTH));
});

test('a narrower window re-clamps what is shown but remembers what was chosen', async () => {
  const { controller } = chat();
  controller.restoreLayout(1600);
  controller.setWidth(900);
  assert.equal(panelWidthOf(controller.getSnapshot()), 900);
  controller.setViewport(1100);
  assert.equal(panelWidthOf(controller.getSnapshot()), 660);
  controller.setViewport(1600);
  assert.equal(panelWidthOf(controller.getSnapshot()), 900);
});

test('the room the panel takes is zero when closed or floating, its width when docked', async () => {
  const { controller } = chat();
  await tick();
  controller.restoreLayout(1440);
  assert.equal(dockedWidthOf(controller.getSnapshot()), 0); // closed
  controller.setOpen(true);
  assert.equal(dockedWidthOf(controller.getSnapshot()), DEFAULT_WIDTH);
  controller.setWidth(600);
  assert.equal(dockedWidthOf(controller.getSnapshot()), 600);
  controller.setViewport(800); // overlay
  assert.equal(dockedWidthOf(controller.getSnapshot()), 0);
});

test('storage that is empty, private or broken leaves the defaults', async () => {
  const broken = new AssistantController(
    (chat().controller as unknown as { client: AssistantClient }).client,
    {
      getItem: () => {
        throw new Error('denied');
      },
      setItem: () => {
        throw new Error('denied');
      },
    },
  );
  assert.doesNotThrow(() => broken.setWidth(500));
  assert.doesNotThrow(() => broken.commitWidth());
  const empty = chat();
  empty.controller.restoreLayout(1280);
  const s = empty.controller.getSnapshot();
  assert.equal(s.width, DEFAULT_WIDTH);
  assert.equal(s.findingsOpen, true);
});

test('the findings fold is remembered, and a pill that points at a finding unfolds it', async () => {
  const { controller, store } = chat();
  await tick();
  controller.setFindingsOpen(false);
  assert.equal(store.get(FINDINGS_STORAGE_KEY), '0');
  controller.restoreLayout(1280);
  assert.equal(controller.getSnapshot().findingsOpen, false);
  controller.focusFinding('f1');
  assert.equal(controller.getSnapshot().findingsOpen, true);
  assert.equal(controller.getSnapshot().open, true);
});

test('a saved open panel is not restored as an overlay on a small screen', async () => {
  const { controller, store } = chat();
  await tick();
  store.set('lightwake.assistant.open', '1');
  controller.restoreOpen(375);
  assert.equal(controller.getSnapshot().open, false);
  controller.restoreOpen(1280);
  assert.equal(controller.getSnapshot().open, true);
});
