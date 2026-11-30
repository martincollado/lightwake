// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { createAssistantClient } from './assistantClient.ts';

const enc = new TextEncoder();

interface Call {
  url: string;
  init: RequestInit;
}

function fakeFetch(respond: (call: Call) => Response | Promise<Response>) {
  const calls: Call[] = [];
  const fn = (async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const call = { url: String(input), init };
    calls.push(call);
    return respond(call);
  }) as typeof fetch;
  return { fn, calls };
}

const json = (body: unknown, status = 200) =>
  new Response(JSON.stringify(body), { status, headers: { 'content-type': 'application/json' } });

const ndjson = (lines: unknown[], chunkSize = 17) => {
  const bytes = enc.encode(`${lines.map((l) => JSON.stringify(l)).join('\n')}\n`);
  let at = 0;
  const body = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (at >= bytes.length) return controller.close();
      controller.enqueue(bytes.slice(at, at + chunkSize));
      at += chunkSize;
    },
  });
  return new Response(body, { headers: { 'content-type': 'application/x-ndjson' } });
};

const BODY = {
  text: 'hola',
  context: { screen: 'shots' as const, selection: [{ kind: 'shot', code: '2.1' }] },
  locale: 'es',
};
const MESSAGE = {
  id: 'm1',
  role: 'assistant',
  content: 'Respuesta',
  status: 'ok',
  held: false,
  cards: [{ title: 'Nuevo plano 2.6b' }],
};
const STATUS = {
  specialist: 'director',
  state: 'active',
  used: 1,
  cap: 30,
  has_key: true,
  network_enabled: true,
  priced: true,
  findings: { warning: 1, note: 0 },
  proposals: 0,
};
const FINDING = {
  id: 'f1',
  severity: 'warning',
  title: 'T',
  source: 'reality',
  source_label: 'estado de realidad',
  figure: null,
  unit: null,
  entity: { kind: 'shot', code: '1.1' },
};

test('status calls the contract URL and validates; a mismatch is off, never a throw', async () => {
  const { fn, calls } = fakeFetch(() => json(STATUS));
  const client = createAssistantClient({ fetch: fn });
  const status = await client.status('shots', 'my project');
  assert.equal(calls[0]?.url, '/api/v1/assistant/status?screen=shots&project=my+project');
  assert.equal(status.status, 'active');
  assert.equal(status.counts.warnings, 1);

  for (const response of [
    json({ nonsense: true }),
    json('x'),
    new Response('<html>', { status: 200 }),
    json({}, 404),
  ]) {
    const bad = createAssistantClient({ fetch: fakeFetch(() => response.clone()).fn });
    assert.equal((await bad.status('shots', null)).status, 'off');
  }
  const down = createAssistantClient({
    fetch: (async () => {
      throw new Error('net');
    }) as typeof fetch,
  });
  assert.equal((await down.status('canvas', null)).status, 'off');
});

test('findings and thread use the per-specialist URLs; a 404 is null', async () => {
  const { fn, calls } = fakeFetch((call) =>
    call.url.endsWith('/thread')
      ? json({ messages: [MESSAGE], usage: { used: 2, cap: 30 } })
      : json({ findings: [FINDING] }),
  );
  const client = createAssistantClient({ fetch: fn });
  assert.equal((await client.findings('p1', 'location_scout', 'en'))?.length, 1);
  assert.equal(calls[0]?.url, '/api/v1/projects/p1/assistant/location_scout/findings?locale=en');
  const thread = await client.thread('p1', 'director');
  assert.equal(thread?.messages.length, 1);
  assert.deepEqual(thread?.usage, { used: 2, cap: 30 });
  const missing = createAssistantClient({ fetch: fakeFetch(() => json({}, 404)).fn });
  assert.equal(await missing.findings('p1', 'director', 'es'), null);
  assert.equal(await missing.thread('p1', 'director'), null);
});

test('send streams NDJSON: steps, text, heartbeat, then final; asks for ndjson', async () => {
  const { fn, calls } = fakeFetch(() =>
    ndjson([
      { event: 'step', id: 's1', text: 'Leyendo los planos' },
      { event: 'heartbeat' },
      { event: 'text', delta: 'Primera frase. ' },
      { event: 'final', message: MESSAGE },
    ]),
  );
  const client = createAssistantClient({ fetch: fn });
  const seen: string[] = [];
  const result = await client.send('p1', 'director', BODY, {
    onStep: (id, text) => seen.push(`step:${id}:${text}`),
    onText: (d) => seen.push(`text:${d}`),
    onHeartbeat: () => seen.push('hb'),
  });
  assert.deepEqual(seen, ['step:s1:Leyendo los planos', 'hb', 'text:Primera frase. ']);
  assert.ok(result.ok);
  assert.equal(result.ok && result.message.cards.length, 1);
  const call = calls[0];
  assert.equal(call?.url, '/api/v1/projects/p1/assistant/director/messages');
  assert.equal(call?.init.method, 'POST');
  const headers = (call?.init.headers ?? {}) as Record<string, string>;
  assert.match(headers.accept ?? '', /application\/x-ndjson/);
  assert.deepEqual(JSON.parse(String(call?.init.body)), BODY);
});

test('send falls back to JSON when the answer is not a stream', async () => {
  const client = createAssistantClient({ fetch: fakeFetch(() => json(MESSAGE)).fn });
  const a = await client.send('p1', 'director', BODY);
  assert.ok(a.ok && a.message.id === 'm1' && a.message.text === 'Respuesta');
  const wrapped = createAssistantClient({ fetch: fakeFetch(() => json({ message: MESSAGE })).fn });
  assert.deepEqual(await wrapped.send('p1', 'director', BODY), {
    ok: false,
    code: 'unreadable',
    reload: true,
  });
});

test('send maps stream errors, HTTP failures and cuts to codes', async () => {
  const streamErr = createAssistantClient({
    fetch: fakeFetch(() => ndjson([{ event: 'error', code: 'provider_error', message: 'x' }])).fn,
  });
  const a = await streamErr.send('p1', 'director', BODY);
  assert.deepEqual(a, { ok: false, code: 'server', reload: true });

  const cut = createAssistantClient({
    fetch: fakeFetch(() => ndjson([{ event: 'step', id: 'a', text: 'b' }])).fn,
  });
  assert.deepEqual(await cut.send('p1', 'director', BODY), {
    ok: false,
    code: 'cut',
    reload: true,
  });

  const badFinal = createAssistantClient({
    fetch: fakeFetch(() => ndjson([{ event: 'final', message: { id: 3 } }])).fn,
  });
  assert.deepEqual(await badFinal.send('p1', 'director', BODY), {
    ok: false,
    code: 'unreadable',
    reload: true,
  });

  const http = (status: number, body: unknown = {}) =>
    createAssistantClient({ fetch: fakeFetch(() => json(body, status)).fn }).send(
      'p1',
      'director',
      BODY,
    );
  assert.deepEqual(await http(409, { code: 'assistant_cap' }), {
    ok: false,
    code: 'cap',
    reload: false,
  });
  assert.deepEqual(await http(409, { code: 'assistant_off' }), {
    ok: false,
    code: 'off',
    reload: false,
  });
  assert.deepEqual(await http(409, { code: 'assistant_unpriced' }), {
    ok: false,
    code: 'unpriced',
    reload: false,
  });
  assert.deepEqual(await http(403, { code: 'forbidden' }), {
    ok: false,
    code: 'forbidden',
    reload: false,
  });
  assert.deepEqual(await http(502, { code: 'provider_error' }), {
    ok: false,
    code: 'server',
    reload: false,
  });
  assert.deepEqual(await http(404), { ok: false, code: 'notFound', reload: false });
  assert.deepEqual(await http(500), { ok: false, code: 'server', reload: false });

  const down = createAssistantClient({
    fetch: (async () => {
      throw new Error('net');
    }) as typeof fetch,
  });
  assert.deepEqual(await down.send('p1', 'director', BODY), {
    ok: false,
    code: 'network',
    reload: false,
  });
});

test('an aborted send rejects with AbortError so the caller can tell', async () => {
  const ctl = new AbortController();
  const client = createAssistantClient({
    fetch: (async (_: unknown, init?: RequestInit) => {
      ctl.abort();
      if (init?.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      return json({});
    }) as typeof fetch,
  });
  await assert.rejects(client.send('p1', 'director', BODY, { signal: ctl.signal }), {
    name: 'AbortError',
  });
});

test('decideCard posts to accept|discard and reads the result', async () => {
  const { fn, calls } = fakeFetch(() => json({ state: 'error', reason: 'cambió' }));
  const client = createAssistantClient({ fetch: fn });
  const r = await client.decideCard('p1', 'director', 'm 1', 2, 'accept');
  assert.equal(calls[0]?.url, '/api/v1/projects/p1/assistant/director/cards/m%201/2/accept');
  assert.deepEqual(r, { ok: true, result: { state: 'error', reason: 'cambió' } });
  const empty = createAssistantClient({
    fetch: fakeFetch(() => new Response(null, { status: 204 })).fn,
  });
  assert.deepEqual(await empty.decideCard('p1', 'director', 'm', 0, 'discard'), {
    ok: true,
    result: { state: 'discarded', reason: null },
  });
  const failed = createAssistantClient({
    fetch: fakeFetch(() => json({ title: 'card already decided', code: 'conflict' }, 409)).fn,
  });
  assert.deepEqual(await failed.decideCard('p1', 'director', 'm', 0, 'accept'), {
    ok: false,
    reason: 'conflict',
    status: 409,
  });
});

// --- the chat routes --------------------------------------------------------------------------

const WIRE = (over: Record<string, unknown> = {}) => ({
  id: 'a1',
  thread_id: 'h1',
  role: 'assistant',
  content: 'Hola',
  status: 'ok',
  held: false,
  cards: [],
  tool_calls: [],
  tokens: 1,
  cost: null,
  model: 'm',
  created_at: null,
  thought_s: 1,
  ...over,
});

test('send sends exactly the MessageIn fields, and only the optional ones that are set', async () => {
  const { fn, calls } = fakeFetch(() => ndjson([{ event: 'final', message: WIRE() }]));
  const client = createAssistantClient({ fetch: fn });
  await client.send('p1', 'director', BODY);
  assert.deepEqual(JSON.parse(String(calls[0]?.init.body)), BODY);
  assert.deepEqual(Object.keys(JSON.parse(String(calls[0]?.init.body))).sort(), [
    'context',
    'locale',
    'text',
  ]);

  const full = {
    ...BODY,
    thread_id: 'h1',
    replace_last: true,
    mentions: [{ kind: 'shot' as const, ref: '1.3' }],
  };
  await client.send('p1', 'director', full);
  assert.deepEqual(JSON.parse(String(calls[1]?.init.body)), full);
});

test('send reads turn, tool and stopped events across chunk boundaries', async () => {
  const events: string[] = [];
  const stoppedMessage = WIRE({ id: 'a2', status: 'stopped', content: 'Empezaba' });
  const { fn } = fakeFetch(() =>
    ndjson(
      [
        { event: 'turn', turn_id: 'T1', thread_id: 'h1' },
        { event: 'step', id: 's', text: 'Leyendo' },
        {
          event: 'tool',
          id: 'k',
          name: 'list_shots',
          kind: 'read',
          state: 'start',
          args: {},
          summary: 'Leyendo planos',
          ok: null,
        },
        { event: 'future-event', x: 1 },
        {
          event: 'tool',
          id: 'k',
          name: 'list_shots',
          kind: 'read',
          state: 'done',
          args: {},
          summary: 'Leyó 29 planos',
          ok: true,
        },
        { event: 'stopped', message: stoppedMessage },
      ],
      7,
    ),
  );
  const client = createAssistantClient({ fetch: fn });
  const result = await client.send('p1', 'director', BODY, {
    onTurn: (turn, thread) => events.push(`turn:${turn}:${thread}`),
    onStep: (id) => events.push(`step:${id}`),
    onTool: (t) => events.push(`tool:${t.id}:${t.state}:${t.summary}`),
  });
  assert.deepEqual(events, [
    'turn:T1:h1',
    'step:s',
    'tool:k:running:Leyendo planos',
    'tool:k:done:Leyó 29 planos',
  ]);
  assert.ok(result.ok);
  assert.equal(result.ok && result.message.stopped, true);
  assert.equal(result.ok && result.message.text, 'Empezaba');
});

test('a stopped event that does not validate is an unreadable reply, like a final', async () => {
  const { fn } = fakeFetch(() => ndjson([{ event: 'stopped', message: { nope: 1 } }]));
  const result = await createAssistantClient({ fetch: fn }).send('p1', 'director', BODY);
  assert.deepEqual(result, { ok: false, code: 'unreadable', reload: true });
});

test('send maps the chat refusals: last turn applied, thread gone', async () => {
  const http = async (status: number, body?: unknown) => {
    const client = createAssistantClient({
      fetch: fakeFetch(() => json(body ?? {}, status)).fn,
    });
    return client.send('p1', 'director', BODY);
  };
  assert.deepEqual(await http(409, { code: 'assistant_last_applied' }), {
    ok: false,
    code: 'lastApplied',
    reload: false,
  });
  assert.deepEqual(await http(404, { code: 'not_found' }), {
    ok: false,
    code: 'notFound',
    reload: false,
  });
});

test('thread asks for a given chat with thread_id, and the default one without it', async () => {
  const { fn, calls } = fakeFetch(() =>
    json({
      thread_id: 'h2',
      title: 'Luz',
      specialist: 'director',
      messages: [],
      usage: { used: 0, cap: 5 },
    }),
  );
  const client = createAssistantClient({ fetch: fn });
  await client.thread('p 1', 'director');
  assert.equal(calls[0]?.url, '/api/v1/projects/p%201/assistant/director/thread');
  const t = await client.thread('p1', 'director', undefined, 'h 2');
  assert.equal(calls[1]?.url, '/api/v1/projects/p1/assistant/director/thread?thread_id=h%202');
  assert.equal(t?.threadId, 'h2');
  assert.equal(t?.title, 'Luz');
});

const SUMMARY = { id: 'h1', title: 'Luz', updated_at: null, message_count: 2, preview: 'hola' };

test('threads: list, create, rename and delete use the contract routes', async () => {
  const { fn, calls } = fakeFetch((call) => {
    if (call.init.method === 'DELETE') return new Response(null, { status: 204 });
    if (call.init.method === 'POST') return json(SUMMARY, 201);
    if (call.init.method === 'PATCH') return json({ ...SUMMARY, title: 'Nuevo' });
    return json({ threads: [SUMMARY, { nope: 1 }] });
  });
  const client = createAssistantClient({ fetch: fn });
  const list = await client.threads('p1', 'director', 'es');
  assert.equal(calls[0]?.url, '/api/v1/projects/p1/assistant/director/threads?locale=es');
  assert.equal(list?.length, 1);
  const created = await client.createThread('p1', 'director', 'en');
  assert.equal(calls[1]?.init.method, 'POST');
  assert.equal(calls[1]?.url, '/api/v1/projects/p1/assistant/director/threads?locale=en');
  assert.equal(created?.id, 'h1');
  const renamed = await client.renameThread('p1', 'director', 'h/1', 'Nuevo', 'es');
  assert.equal(calls[2]?.init.method, 'PATCH');
  assert.equal(calls[2]?.url, '/api/v1/projects/p1/assistant/director/threads/h%2F1?locale=es');
  assert.deepEqual(JSON.parse(String(calls[2]?.init.body)), { title: 'Nuevo' });
  assert.ok(renamed.ok && renamed.thread.title === 'Nuevo');
  const removed = await client.deleteThread('p1', 'director', 'h1');
  assert.equal(calls[3]?.init.method, 'DELETE');
  assert.equal(calls[3]?.url, '/api/v1/projects/p1/assistant/director/threads/h1');
  assert.deepEqual(removed, { ok: true });
});

test('deleting a chat with a live turn is a 409 busy; other failures have their own code', async () => {
  const reply = (status: number, body: unknown = { code: 'conflict' }) =>
    createAssistantClient({ fetch: fakeFetch(() => json(body, status)).fn });
  assert.deepEqual(await reply(409).deleteThread('p', 'director', 'h'), {
    ok: false,
    code: 'busy',
  });
  assert.deepEqual(await reply(404, { code: 'not_found' }).deleteThread('p', 'director', 'h'), {
    ok: false,
    code: 'notFound',
  });
  assert.deepEqual(await reply(403, { code: 'forbidden' }).deleteThread('p', 'director', 'h'), {
    ok: false,
    code: 'forbidden',
  });
  assert.deepEqual(await reply(500, {}).deleteThread('p', 'director', 'h'), {
    ok: false,
    code: 'server',
  });
  assert.deepEqual(await reply(409).renameThread('p', 'director', 'h', 'x', 'es'), {
    ok: false,
    code: 'busy',
  });
});

test('cancel posts to the turn route and says whether something was stopped', async () => {
  const { fn, calls } = fakeFetch(() => json({ stopped: true }));
  const client = createAssistantClient({ fetch: fn });
  assert.equal(await client.cancelTurn('p1', 'director', 'T 1'), true);
  assert.equal(calls[0]?.init.method, 'POST');
  assert.equal(calls[0]?.url, '/api/v1/projects/p1/assistant/director/turns/T%201/cancel');
  const late = createAssistantClient({ fetch: fakeFetch(() => json({ stopped: false })).fn });
  assert.equal(await late.cancelTurn('p1', 'director', 'T'), false);
});

test('the chat calls never throw, whatever the network or the body does', async () => {
  const down = createAssistantClient({
    fetch: (async () => {
      throw new Error('net');
    }) as typeof fetch,
  });
  assert.equal(await down.threads('p', 'director', 'es'), null);
  assert.equal(await down.createThread('p', 'director', 'es'), null);
  assert.deepEqual(await down.renameThread('p', 'director', 'h', 'x', 'es'), {
    ok: false,
    code: 'network',
  });
  assert.deepEqual(await down.deleteThread('p', 'director', 'h'), { ok: false, code: 'network' });
  assert.equal(await down.cancelTurn('p', 'director', 'T'), false);
  assert.equal(await down.thread('p', 'director', undefined, 'h'), null);
  const sources = await down.mentionSources('p');
  assert.deepEqual(sources.shots, []);
  const garbage = createAssistantClient({
    fetch: fakeFetch(() => new Response('<html>', { status: 200 })).fn,
  });
  assert.equal(await garbage.threads('p', 'director', 'es'), null);
  assert.equal(await garbage.createThread('p', 'director', 'es'), null);
  assert.equal(await garbage.cancelTurn('p', 'director', 'T'), false);
  const refused = createAssistantClient({ fetch: fakeFetch(() => json({}, 500)).fn });
  assert.equal(await refused.threads('p', 'director', 'es'), null);
});

test('mention sources read the project, people, references and gear; each one may fail alone', async () => {
  const { fn, calls } = fakeFetch((call) => {
    if (call.url === '/api/v1/projects/p1')
      return json({
        shots: [{ code: '1.1', what: 'Faro' }, { what: 'sin código' }],
        parts: [{ order: 1, name: 'Antes' }],
        locations: [{ name: 'Lonja' }],
        permits: [{ entity: 'Capitanía', contact: 'secreto' }],
        voice_blocks: [{ code: 'V1', text: 'hola' }],
      });
    if (call.url === '/api/v1/projects/p1/people') return json([{ name: 'Ana', role: 'actriz' }]);
    if (call.url === '/api/v1/references') return json({}, 500);
    if (call.url === '/api/v1/gear') return json([{ id: 'g1', name: 'Mavic' }]);
    return json({}, 404);
  });
  const sources = await createAssistantClient({ fetch: fn }).mentionSources('p1');
  assert.deepEqual(calls.map((c) => c.url).sort(), [
    '/api/v1/gear',
    '/api/v1/projects/p1',
    '/api/v1/projects/p1/people',
    '/api/v1/references',
  ]);
  assert.deepEqual(sources.shots, [{ code: '1.1', what: 'Faro' }]);
  assert.deepEqual(sources.parts, [{ order: 1, name: 'Antes' }]);
  assert.deepEqual(sources.sites, [{ name: 'Lonja' }]);
  assert.deepEqual(sources.permits, [{ entity: 'Capitanía' }]); // never the contact
  assert.deepEqual(sources.voiceBlocks, [{ code: 'V1', text: 'hola' }]);
  assert.deepEqual(sources.people, [{ name: 'Ana', role: 'actriz' }]);
  assert.deepEqual(sources.references, []);
  assert.deepEqual(sources.gear, [{ id: 'g1', name: 'Mavic' }]);
});
