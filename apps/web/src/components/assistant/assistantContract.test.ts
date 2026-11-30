// SPDX-License-Identifier: AGPL-3.0-or-later
// The backend is the source of truth of the assistant's wire contract. `fixtures/` holds real
// responses of the API (dumped by `apps/api/tests/test_assistant.py`, which fails when they are
// stale); this test feeds them through the web validators, the client and the store. A backend
// change the web does not follow turns THIS test red instead of turning the panel into «apagado».
import assert from 'node:assert/strict';
import { readdirSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { CATALOGUE } from '../../lib/i18n/index.ts';
import { createAssistantClient, EMPTY_MENTION_SOURCES } from './assistantClient.ts';
import {
  badgeModel,
  entityKeys,
  errorCodeOf,
  formatFigure,
  MAX_MENTION_REF,
  MAX_MENTIONS,
  MAX_TEXT_CHARS,
  MENTION_KINDS,
  parseCardResult,
  parseFindings,
  parseMessage,
  parseStatus,
  parseStreamEvent,
  parseThread,
  parseThreadList,
  parseToolCall,
  SCREENS,
  SPECIALIST_BY_SCREEN,
  statusAfterError,
} from './assistantModel.ts';
import { AssistantController } from './assistantStore.ts';

const DIR = join(import.meta.dirname, 'fixtures');
const raw = (name: string): string => readFileSync(join(DIR, name), 'utf8');
const load = (name: string): Record<string, unknown> => JSON.parse(raw(`${name}.json`));
const lines = (name: string): Record<string, unknown>[] =>
  raw(`${name}.ndjson`)
    .split('\n')
    .filter((l) => l.trim() !== '')
    .map((l) => JSON.parse(l));
const es = CATALOGUE.es.assistant;
const en = CATALOGUE.en.assistant;

test('there are fixtures to test against', () => {
  assert.ok(readdirSync(DIR).length >= 20);
});

// --- status ---------------------------------------------------------------------------------

test('every status the backend can report parses to the state the panel expects', () => {
  const expected: Record<string, string> = {
    'status-offline': 'offline',
    'status-off': 'off',
    'status-cap': 'cap',
    'status-no-key': 'no_key',
    'status-active': 'active',
    'status-active-unpriced': 'unpriced',
  };
  for (const [name, state] of Object.entries(expected)) {
    const parsed = parseStatus(load(name), 'director');
    assert.ok(parsed, name);
    assert.equal(parsed.status, state, name);
    assert.equal(parsed.specialist, 'location_scout', name);
    assert.ok(parsed.usage !== null, `${name} carries used/cap`);
  }
});

test('the badge counts come from findings and proposals of the real status', () => {
  const status = parseStatus(load('status-with-proposals'), 'location_scout');
  assert.ok(status);
  assert.deepEqual(status.counts, { warnings: 8, notes: 1, proposals: 2 });
  assert.deepEqual(
    badgeModel(status, 'location_scout', es, 'es').segments.map((s) => `${s.glyph} ${s.text}`),
    ['○ sin red', '▲ 8 avisos', '◇ 1 nota'], // proposals only show while active
  );
  const active = parseStatus(load('status-active'), 'location_scout');
  assert.ok(active);
  assert.deepEqual(
    badgeModel(active, 'location_scout', es, 'es').segments.map((s) => s.text),
    ['8 avisos', '1 nota'],
  );
});

test('the screen to specialist table equals the backend table', () => {
  const backend = load('screens') as Record<string, string>;
  for (const screen of SCREENS) {
    assert.ok(screen in backend, `the backend does not know the screen ${screen}`);
    assert.equal(SPECIALIST_BY_SCREEN[screen], backend[screen], screen);
  }
});

// --- findings and anchors ---------------------------------------------------------------------

const KNOWN_ENTITY_KINDS = [
  'shot',
  'shots',
  'project',
  'location',
  'permit',
  'cue',
  'voice_block',
  'checklist',
];

const FINDINGS_FIXTURES = readdirSync(DIR)
  .filter((f) => f.startsWith('findings-'))
  .map((f) => f.replace('.json', ''));

test('there are findings fixtures for every specialist, most of them with findings', () => {
  assert.equal(FINDINGS_FIXTURES.length, 6);
  const filled = FINDINGS_FIXTURES.filter((name) => (load(name).findings as unknown[]).length > 0);
  assert.ok(filled.length >= 4, `only ${filled.length} fixtures have findings`);
});

for (const name of FINDINGS_FIXTURES) {
  test(`${name}: no finding is dropped, every one has a source label and an anchor or none`, () => {
    const body = load(name);
    const rawFindings = body.findings as { entity: { kind: string }; unit: string | null }[];
    const parsed = parseFindings(body);
    assert.equal(parsed?.length, rawFindings.length);
    for (const [i, finding] of (parsed ?? []).entries()) {
      const entity = rawFindings[i]?.entity;
      assert.ok(
        entity && KNOWN_ENTITY_KINDS.includes(entity.kind),
        `new entity kind ${entity?.kind}`,
      );
      if (entity.kind !== 'project') {
        assert.ok(finding.entity, `${finding.id}: entity not understood`);
        assert.ok(entityKeys(finding.entity).length > 0, `${finding.id}: nothing to anchor on`);
      }
      if (finding.figure) {
        // The figure's unit must be translatable, in both languages.
        formatFigure(finding.figure, 'es', es.units);
        const unit = finding.figure.unit;
        if (unit) assert.ok(unit in es.units && unit in en.units, `unit ${unit} not in catalogue`);
      }
    }
  });
}

test('anchors use the same keys as the pages: names for locations and permits, codes for shots', () => {
  const findings = parseFindings(load('findings-location-scout')) ?? [];
  const keys = findings.flatMap((f) => (f.entity ? entityKeys(f.entity) : []));
  assert.ok(keys.some((k) => k.startsWith('location:Faro')));
  assert.ok(keys.some((k) => k.startsWith('permit:')));
  const director = parseFindings(load('findings-director')) ?? [];
  const shotKeys = director.flatMap((f) => (f.entity ? entityKeys(f.entity) : []));
  assert.ok(shotKeys.some((k) => /^shot:\d+\.\d+/.test(k)));
});

// --- thread and messages ----------------------------------------------------------------------

test('an empty thread and a thread with cards parse; cards keep their order and state', () => {
  const empty = parseThread(load('thread-empty'));
  assert.deepEqual(empty?.messages, []);
  assert.deepEqual(empty?.usage, { used: 0, cap: 30 });

  const thread = parseThread(load('thread-with-cards'));
  assert.ok(thread);
  const [user, assistant] = thread.messages;
  assert.equal(user?.role, 'user');
  assert.equal(assistant?.role, 'assistant');
  assert.equal(assistant?.text, 'Dos sitios.');
  assert.deepEqual(
    assistant?.cards.map((c) => [c.index, c.state, c.title, c.paid]),
    [
      [0, 'pending', 'Localización Faro API B', false],
      [1, 'pending', 'Localización Faro API C', false],
    ],
  );
  assert.equal(assistant?.cards[0]?.why, 'plan B');
});

test('a plain JSON answer parses', () => {
  const m = parseMessage(load('message-ok'));
  assert.equal(m?.role, 'assistant');
  assert.equal(m?.text, 'Hay avisos. Revisa la luz.');
  assert.equal(m?.withheld, false);
});

// --- the stream -------------------------------------------------------------------------------

test('every NDJSON line of a real turn is understood', () => {
  for (const name of ['stream-ok', 'stream-held', 'stream-error']) {
    for (const line of lines(name)) {
      assert.ok(parseStreamEvent(line), `${name}: ${JSON.stringify(line).slice(0, 80)}`);
    }
  }
  const ok = lines('stream-ok').map((l) => parseStreamEvent(l));
  assert.deepEqual(
    ok.map((e) => e?.type),
    ['turn', 'step', 'step', 'step', 'step', 'text', 'tool', 'tool', 'tool', 'tool', 'final'],
  );
  const final = ok.at(-1);
  assert.ok(final?.type === 'final' && final.message.cards.length === 2);
});

test('a held turn shows nothing of the reply, and still arrives as a final', () => {
  const final = lines('stream-held')
    .map((l) => parseStreamEvent(l))
    .at(-1);
  assert.ok(final?.type === 'final');
  assert.equal(final.message.withheld, true);
  assert.equal(final.message.text, '');
  assert.deepEqual(final.message.cards, []);
  assert.ok(!lines('stream-held').some((l) => l.event === 'text'));
  assert.ok(!raw('stream-held.ndjson').toLowerCase().includes('seguro'));
});

test('provider failures are plain errors, in the stream and in JSON', () => {
  const event = parseStreamEvent(lines('stream-error').at(-1));
  assert.ok(event?.type === 'error');
  assert.equal(errorCodeOf(event.code), 'server');
  const problem = load('problem-provider');
  assert.equal(errorCodeOf(problem.code as string, problem.status as number), 'server');
});

// --- refusals and cards -----------------------------------------------------------------------

test('409 refusals become the cap, off and unpriced states', () => {
  const code = (name: string) => {
    const p = load(name);
    return errorCodeOf(p.code as string, p.status as number);
  };
  assert.equal(code('problem-cap'), 'cap');
  assert.equal(code('problem-off'), 'off');
  assert.equal(code('problem-unpriced'), 'unpriced');
  assert.equal(statusAfterError(code('problem-unpriced')), 'unpriced');
  assert.equal(load('problem-card-decided').status, 409);
});

test('a card that cannot apply carries a machine code the catalogue translates', () => {
  const result = parseCardResult(load('card-error'));
  assert.equal(result?.state, 'error');
  assert.ok(result?.reason && result.reason in es.card.reasons, `reason ${result?.reason}`);
  assert.ok(result?.reason && result.reason in en.card.reasons);
  // The refusals of accept (409 already decided) are coded too, never shown as prose.
  assert.ok((load('problem-card-decided').code as string) in es.card.reasons);
});

test('accept and discard answers are the card itself', () => {
  assert.deepEqual(parseCardResult(load('card-applied')), { state: 'applied', reason: null });
  assert.deepEqual(parseCardResult(load('card-discarded')), { state: 'discarded', reason: null });
});

// --- end to end through the client and the store, on the real bytes ---------------------------

function fixtureFetch(): typeof fetch {
  return (async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = String(input);
    const json = (name: string, status = 200) =>
      new Response(raw(`${name}.json`), {
        status,
        headers: { 'content-type': 'application/json' },
      });
    if (url.includes('/assistant/status')) return json('status-with-proposals');
    if (url.endsWith('/findings?locale=en')) return json('findings-location-scout');
    if (url.endsWith('/thread')) return json('thread-with-cards');
    if (url.endsWith('/messages') && init.method === 'POST') {
      const bytes = new TextEncoder().encode(raw('stream-ok.ndjson'));
      let at = 0;
      return new Response(
        new ReadableStream<Uint8Array>({
          pull(controller) {
            if (at >= bytes.length) return controller.close();
            controller.enqueue(bytes.slice(at, at + 23)); // cuts in the middle of lines
            at += 23;
          },
        }),
        { headers: { 'content-type': 'application/x-ndjson' } },
      );
    }
    if (url.endsWith('/accept')) return json('card-applied');
    throw new Error(`unexpected ${url}`);
  }) as typeof fetch;
}

test('the store reads the real status, findings and thread, sends and accepts a card', async () => {
  const controller = new AssistantController(
    createAssistantClient({ fetch: fixtureFetch() }),
    null,
    () => 0,
  );
  controller.setContext({ screen: 'locations', project: 'demo', locale: 'en' });
  await new Promise((r) => setTimeout(r, 0));
  let s = controller.getSnapshot();
  assert.equal(s.status?.status, 'offline');
  assert.equal(s.status?.specialist, 'location_scout');
  assert.equal(s.status?.counts.proposals, 2);
  assert.ok(s.findings.length > 0);
  assert.ok(s.findings.every((f) => f.source !== ''));

  // The panel opens on the real thread, whose usage replaces the status counter.
  controller.setOpen(true);
  await new Promise((r) => setTimeout(r, 0));
  s = controller.getSnapshot();
  assert.equal(s.thread.length, 2);

  const steps: string[] = [];
  const result = await createAssistantClient({ fetch: fixtureFetch() }).send(
    'demo',
    'location_scout',
    { text: 'hola', context: { screen: 'locations', selection: [] }, locale: 'en' },
    { onStep: (id) => steps.push(id) },
  );
  assert.deepEqual(steps, ['reading_project', 'computing_findings', 'drafting', 'checking_reply']);
  assert.ok(result.ok);
  assert.equal(result.message.cards.length, 2);

  await controller.decide(s.thread[1]?.id ?? '', 0, 'accept');
  assert.equal(controller.getSnapshot().thread[1]?.cards[0]?.state, 'applied');
});

// --- the chat additions, against the real fixtures and the generated JSON Schemas -------------

const CONTRACTS = join(import.meta.dirname, '../../../../api/contracts');
interface Schema {
  properties?: Record<string, Record<string, unknown>>;
  required?: string[];
  $defs?: Record<string, Schema>;
  discriminator?: { mapping: Record<string, string> };
}
const enumOf = (prop: Record<string, unknown> | undefined): string[] =>
  Array.isArray(prop?.enum) ? (prop.enum as string[]) : [];
const schema = (name: string): Schema =>
  JSON.parse(readFileSync(join(CONTRACTS, `assistant-${name}.v1.schema.json`), 'utf8'));

test('the real stream starts with its turn, reads tools live and ends with the tools in the message', () => {
  const events = lines('stream-ok').map((l) => parseStreamEvent(l));
  const first = events[0];
  assert.ok(first?.type === 'turn' && first.turnId && first.threadId);
  const tools = events.filter((e) => e?.type === 'tool');
  assert.ok(tools.length >= 2);
  const [start, done] = tools;
  assert.ok(start?.type === 'tool' && done?.type === 'tool');
  assert.equal(start.tool.state, 'running');
  assert.equal(start.tool.ok, null);
  assert.equal(done.tool.state, 'done');
  assert.equal(done.tool.ok, true);
  assert.equal(start.tool.id, done.tool.id);
  assert.equal(done.tool.kind, 'propose');
  const final = events.at(-1);
  assert.ok(final?.type === 'final');
  assert.equal(final.message.toolCalls?.length, 2);
  assert.equal(final.message.threadId, first.threadId);
  assert.ok(final.message.toolCalls?.every((c) => c.summary !== '' && c.output !== ''));
  assert.equal(final.message.thoughtSeconds, 2); // 1.5 s, rounded
});

test('the real thread carries its id, its title and the tool calls of the answer', () => {
  const thread = parseThread(load('thread-with-cards'));
  assert.equal(thread?.threadId, '00000000-0000-4000-8000-000000000004');
  assert.equal(thread?.title, '¿Qué ves?');
  const answer = thread?.messages[1];
  assert.equal(answer?.toolCalls?.length, 2);
  assert.equal(answer?.toolCalls?.[0]?.kind, 'propose');
  assert.equal(answer?.toolCalls?.[0]?.name, 'create_location');
  assert.equal(answer?.stopped, false);
  assert.equal(thread?.messages[0]?.toolCalls?.length, 0);
});

test('the client reads the turn and tool events of the real bytes', async () => {
  const seen: string[] = [];
  const result = await createAssistantClient({ fetch: fixtureFetch() }).send(
    'demo',
    'location_scout',
    { text: 'hola', context: { screen: 'locations', selection: [] }, locale: 'en' },
    {
      onTurn: (turn, thread) => seen.push(`turn:${turn ? 'id' : ''}:${thread ? 'thread' : ''}`),
      onTool: (t) => seen.push(`${t.name}:${t.state}`),
    },
  );
  assert.ok(result.ok);
  assert.deepEqual(seen.slice(0, 3), [
    'turn:id:thread',
    'create_location:running',
    'create_location:done',
  ]);
});

test('the request schema is exactly what the store can send, with the same limits', async () => {
  const request = schema('message-request');
  const allowed = Object.keys(request.properties ?? {}).sort();
  assert.deepEqual(allowed, ['context', 'locale', 'mentions', 'replace_last', 'text', 'thread_id']);
  assert.equal(request.properties?.text?.maxLength, MAX_TEXT_CHARS);
  // `mentions` is a list or null (null: a retry lets the server reuse the stored chips)
  const options = (request.properties?.mentions?.anyOf ?? []) as {
    type?: string;
    maxItems?: number;
  }[];
  const listed = options.find((a) => a.type === 'array');
  assert.equal(listed?.maxItems, MAX_MENTIONS);
  const mention = request.$defs?.MentionIn;
  assert.equal(mention?.properties?.ref?.maxLength, MAX_MENTION_REF);
  assert.deepEqual([...enumOf(mention?.properties?.kind)].sort(), [...MENTION_KINDS].sort());
  assert.deepEqual(request.required, ['text']);

  // The fullest body the store builds uses only those fields.
  let body: Record<string, unknown> = {};
  const controller = new AssistantController(
    {
      ...createAssistantClient({ fetch: fixtureFetch() }),
      mentionSources: async () => EMPTY_MENTION_SOURCES,
      // The fixture status is `offline`, which cannot send: this one can.
      status: async () =>
        parseStatus({ ...load('status-active'), state: 'active' }, 'location_scout') as NonNullable<
          ReturnType<typeof parseStatus>
        >,
      send: async (_p, _s, b) => {
        body = b as unknown as Record<string, unknown>;
        return { ok: false, code: 'server', reload: false };
      },
    },
    null,
    () => 0,
  );
  controller.setContext({ screen: 'locations', project: 'demo', locale: 'en' });
  await new Promise((r) => setTimeout(r, 0));
  controller.setOpen(true);
  await new Promise((r) => setTimeout(r, 0));
  await controller.send('hola', { mentions: [{ kind: 'site', ref: 'Lonja', label: 'Lonja' }] });
  assert.ok(
    Object.keys(body).every((k) => allowed.includes(k)),
    JSON.stringify(Object.keys(body)),
  );
  assert.ok(typeof body.thread_id === 'string' && body.thread_id.length <= 36);
});

test('every event of the stream schema is one the web understands', () => {
  const mapping = schema('stream').discriminator?.mapping ?? {};
  assert.deepEqual(Object.keys(mapping).sort(), [
    'error',
    'final',
    'heartbeat',
    'step',
    'stopped',
    'text',
    'tool',
    'turn',
  ]);
  const message = load('message-ok');
  const samples: Record<string, unknown> = {
    turn: { event: 'turn', turn_id: 't', thread_id: 'h' },
    step: { event: 'step', id: 's', text: 'x' },
    tool: {
      event: 'tool',
      id: 'k',
      name: 'n',
      kind: 'read',
      state: 'start',
      args: {},
      summary: 's',
      ok: null,
    },
    text: { event: 'text', delta: 'x' },
    heartbeat: { event: 'heartbeat' },
    final: { event: 'final', message },
    stopped: { event: 'stopped', message: { ...message, status: 'stopped' } },
    error: { event: 'error', code: 'provider_error', message: 'x' },
  };
  for (const name of Object.keys(mapping)) {
    assert.ok(parseStreamEvent(samples[name]), `the web ignores a "${name}" event`);
  }
  // The tool event's fields are the ones the parser reads.
  const toolDef = schema('stream').$defs?.ToolEvent;
  assert.deepEqual(Object.keys(toolDef?.properties ?? {}).sort(), [
    'args',
    'event',
    'id',
    'kind',
    'name',
    'ok',
    'state',
    'summary',
  ]);
});

test('every message status of the schema is handled: ok, held, stopped, and error is not painted', () => {
  const statuses = enumOf(schema('message').properties?.status);
  assert.deepEqual([...statuses].sort(), ['blocked', 'error', 'held', 'ok', 'stopped']);
  const base = load('message-ok');
  assert.equal(parseMessage({ ...base, status: 'ok' })?.stopped, false);
  assert.equal(parseMessage({ ...base, status: 'held', held: true })?.withheld, true);
  assert.equal(parseMessage({ ...base, status: 'stopped' })?.stopped, true);
  assert.equal(parseMessage({ ...base, status: 'error' }), null);
  // a user message a guardrail refused is painted, as «not sent», with no text
  const blockedUser = parseMessage({ ...base, role: 'user', content: '', status: 'blocked' });
  assert.deepEqual(blockedUser?.unsent, { kind: 'blocked', reason: null });
  // The message and tool call schemas have no field the web has not heard of.
  const message = schema('message');
  assert.deepEqual(Object.keys(message.properties ?? {}).sort(), [
    'cards',
    'content',
    'cost',
    'created_at',
    'feedback',
    'held',
    'id',
    'lens_url',
    'mentions',
    'model',
    'role',
    'status',
    'thought_s',
    'thread_id',
    'tokens',
    'tool_calls',
    'trace_id',
  ]);
  const tool = message.$defs?.ToolCallOut;
  assert.deepEqual([...(tool?.required ?? [])].sort(), [
    'args',
    'id',
    'kind',
    'name',
    'ok',
    'output',
    'summary',
  ]);
  const call = parseToolCall({
    id: 'a',
    name: 'n',
    kind: 'read',
    args: {},
    summary: 's',
    ok: true,
    output: '',
  });
  assert.ok(call);
});

test('the thread list schema is what the history reads', () => {
  const summary = schema('thread-list').$defs?.ThreadSummary;
  assert.deepEqual([...(summary?.required ?? [])].sort(), [
    'id',
    'message_count',
    'preview',
    'title',
    'updated_at',
  ]);
  const row = {
    id: 'h',
    title: 'T',
    updated_at: '2026-01-01T00:00:00+00:00',
    message_count: 3,
    preview: 'p',
  };
  assert.deepEqual(parseThreadList({ threads: [row] })?.[0], {
    id: 'h',
    title: 'T',
    updatedAt: row.updated_at,
    messageCount: 3,
    preview: 'p',
  });
  const thread = schema('thread');
  assert.ok('title' in (thread.properties ?? {}) && 'thread_id' in (thread.properties ?? {}));
});

test('the catalogue translates every error the chat can show', () => {
  for (const copy of [es, en]) {
    for (const code of [
      'lastApplied',
      'busy',
      'notFound',
      'spendOwnerOnly',
      'userCap',
      'blocked',
    ] as const) {
      assert.ok(copy.errors[code].length > 0, code);
    }
  }
  assert.equal(errorCodeOf('assistant_last_applied', 409), 'lastApplied');
  // ADR-038 §2: the spend rule's two refusals (403 and 402) have their own text
  assert.equal(errorCodeOf('spend_owner_only', 403), 'spendOwnerOnly');
  assert.equal(errorCodeOf('spend_user_cap', 402), 'userCap');
  // ADR-040: the gateway's guardrail refusing a message has its own text
  assert.equal(errorCodeOf('guardrail_blocked', 502), 'blocked');
});

// ── rating, details and guardrails (Pen E92) ────────────────────────────────

test('a refusal by the secrets guardrail says why in one coarse word and never which key', () => {
  const event = lines('stream-blocked').at(-1);
  assert.equal(event?.code, 'guardrail_blocked');
  const parsed = parseStreamEvent(event);
  assert.equal(parsed?.type === 'error' && parsed.reason, 'secrets');
  assert.equal(errorCodeOf(event?.code as string), 'blocked');
  assert.doesNotMatch(JSON.stringify(event), /aws|akia|pattern/i);
  assert.equal(errorCodeOf('guardrail_error', 502), 'guardrail');
  for (const copy of [es, en]) assert.ok(copy.errors.guardrail.length > 0);
});

test('the thread keeps the refused message with no text, and the rated answer with its details', () => {
  const thread = parseThread(load('thread-with-blocked-and-rated'));
  assert.ok(thread);
  const refused = thread.messages.find((m) => m.unsent);
  assert.deepEqual(refused?.unsent, { kind: 'blocked', reason: null });
  assert.equal(refused?.text, ''); // the key is not kept
  assert.doesNotMatch(raw('thread-with-blocked-and-rated.json'), /AKIA/);
  const answer = thread.messages.find((m) => m.role === 'assistant');
  assert.deepEqual(answer?.feedback, { score: 0, comment: 'falta la marea' });
  assert.equal(answer?.model, 'm-1');
  assert.equal(answer?.tokens, 12);
  assert.ok(answer?.createdAt);
});

test('the quality card parses what the API sends', async () => {
  const { parseQuality } = await import('./quality.ts');
  const quality = parseQuality(load('quality'));
  assert.ok(quality);
  assert.equal(quality.traces, false);
  assert.equal(quality.up + quality.down > 0, true);
  const schema = JSON.parse(
    readFileSync(
      join(import.meta.dirname, '../../../../api/contracts/assistant-quality.v1.schema.json'),
      'utf8',
    ),
  ) as { properties: Record<string, unknown> };
  for (const key of ['days', 'traces', 'answers', 'up', 'down', 'lens', 'instructions']) {
    assert.ok(key in schema.properties, key);
  }
});
