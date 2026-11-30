// SPDX-License-Identifier: AGPL-3.0-or-later
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { CATALOGUE } from '../../lib/i18n/index.ts';
import {
  addStep,
  applyToolEvent,
  badgeModel,
  type Card,
  entityKeys,
  errorCodeOf,
  formatFigure,
  type KeyLike,
  type LiveTool,
  lastTurn,
  type Message,
  mentionBody,
  mentionsOfTurn,
  nextCardState,
  parseCard,
  parseCardResult,
  parseFinding,
  parseFindings,
  parseMentions,
  parseMessage,
  parseStatus,
  parseStreamEvent,
  parseThread,
  parseThreadList,
  parseToolCall,
  replaceCard,
  SCREENS,
  SPECIALIST_BY_SCREEN,
  type Specialist,
  selectionOf,
  shouldToggleOnKey,
  specialistForScreen,
  statusAfterError,
  turnHasApplied,
  withCardFailure,
  withCardResult,
} from './assistantModel.ts';

const es = CATALOGUE.es.assistant;
const en = CATALOGUE.en.assistant;

/** The backend's status shape; `findings`/`proposals` override what the badge counts. */
const status = (over: Record<string, unknown> = {}) =>
  parseStatus(
    {
      specialist: 'director',
      state: 'active',
      used: 3,
      cap: 30,
      has_key: true,
      network_enabled: true,
      priced: true,
      findings: { warning: 2, note: 0 },
      proposals: 1,
      ...over,
    },
    'director',
  );
const counts = (warning: number, note = 0) => ({ findings: { warning, note }, proposals: 0 });

// --- validators -----------------------------------------------------------------------------

test('parseStatus accepts the contract and rejects anything else', () => {
  assert.deepEqual(status()?.counts, { warnings: 2, notes: 0, proposals: 1 });
  assert.equal(parseStatus({ state: 'nope' }, 'director'), null);
  assert.equal(parseStatus({ status: 'active' }, 'director'), null); // the field is `state`
  assert.equal(parseStatus(null, 'director'), null);
  assert.equal(parseStatus('x', 'director'), null);
  // An unknown specialist falls back to the one the screen implies.
  assert.equal(
    parseStatus({ state: 'active', specialist: 'wizard' }, 'writer')?.specialist,
    'writer',
  );
  assert.deepEqual(status({ used: 12, cap: 200 })?.usage, { used: 12, cap: 200 });
  assert.equal(status({ used: 'x' })?.usage, null);
  // No project: the backend sends `findings: null` and `proposals: 0`.
  assert.deepEqual(status({ findings: null, proposals: 0 })?.counts, {
    warnings: 0,
    notes: 0,
    proposals: 0,
  });
});

test('active with priced:false is the honest `unpriced` state; other states keep their name', () => {
  assert.equal(status({ priced: false })?.status, 'unpriced');
  assert.equal(status({ state: 'offline', priced: false })?.status, 'offline');
  assert.equal(status({ state: 'cap', priced: false })?.status, 'cap');
  assert.equal(status({ state: 'off' })?.status, 'off');
});

test('a finding without a source or a title is dropped individually', () => {
  const good = {
    id: 'f1',
    severity: 'warning',
    title: 'T',
    source: 'sun.solar_day',
    source_label: 'sol calculado',
  };
  assert.equal(parseFinding({ ...good, source_label: '' }), null);
  assert.equal(parseFinding({ ...good, title: undefined }), null);
  assert.equal(parseFinding({ ...good, id: undefined }), null);
  assert.equal(parseFinding({ ...good, severity: 'blocker' }), null);
  assert.equal(parseFinding(good)?.source, 'sol calculado'); // the label, not the key
  const list = parseFindings({ findings: [good, { ...good, source_label: undefined }, 7] });
  assert.equal(list?.length, 1);
  assert.equal(parseFindings([good]), null);
  assert.equal(parseFindings({ nope: 1 }), null);
});

test('a finding keeps a numeric figure with its unit and formats it per locale', () => {
  const base = { id: 'f', severity: 'note', title: 'T', source_label: 's' };
  assert.deepEqual(parseFinding({ ...base, figure: 62.5, unit: '%' })?.figure, {
    value: 62.5,
    unit: '%',
  });
  assert.equal(parseFinding({ ...base, figure: null, unit: null })?.figure, null);
  assert.equal(parseFinding({ ...base, figure: '12' })?.figure, null);
  assert.equal(formatFigure({ value: 62.5, unit: '%' }, 'es', es.units), '62,5 %');
  assert.equal(formatFigure({ value: 62.5, unit: '%' }, 'en', en.units), '62.5%');
  assert.equal(formatFigure({ value: 1, unit: 'shots' }, 'es', es.units), '1 plano');
  assert.equal(formatFigure({ value: 3, unit: 'shots' }, 'en', en.units), '3 shots');
  assert.equal(formatFigure({ value: 12, unit: 's' }, 'es', es.units), '12 s');
  assert.equal(formatFigure({ value: 4, unit: 'weird' }, 'es', es.units), '4 weird');
  assert.equal(formatFigure({ value: 4, unit: null }, 'es', es.units), '4');
});

test('a finding keeps its entity only when it is well formed', () => {
  const base = { id: 'f', severity: 'note', title: 'T', source_label: 's' };
  assert.deepEqual(parseFinding({ ...base, entity: { kind: 'shot', code: '2.3' } })?.entity, {
    kind: 'shot',
    code: '2.3',
  });
  assert.equal(parseFinding({ ...base, entity: { kind: 'shot' } })?.entity, null);
  assert.equal(parseFinding({ ...base, entity: { kind: 'project' } })?.entity, null);
});

test('entities anchor on the data-entity values the pages set', () => {
  assert.deepEqual(entityKeys({ kind: 'shot', code: '1.1' }), ['shot:1.1']);
  assert.deepEqual(entityKeys({ kind: 'shots', codes: ['1.1', '2.3'] }), ['shot:1.1', 'shot:2.3']);
  assert.deepEqual(entityKeys({ kind: 'location', name: 'Faro de Punta Gris' }), [
    'location:Faro de Punta Gris',
  ]);
  assert.deepEqual(entityKeys({ kind: 'permit', name: 'Puerto' }), ['permit:Puerto']);
  assert.deepEqual(entityKeys({ kind: 'voice_block', code: 'V4' }), ['voice_block:V4']);
  assert.deepEqual(entityKeys({ kind: 'project' }), []);
  // Clicking a finding selects single entities, never the plural.
  assert.deepEqual(selectionOf({ kind: 'shots', codes: ['1.1', '2.3'] }), [
    { kind: 'shot', code: '1.1' },
  ]);
  assert.deepEqual(selectionOf({ kind: 'location', name: 'Lonja' }), [
    { kind: 'location', name: 'Lonja' },
  ]);
});

test('a withheld message loses its text and cards in the validator', () => {
  for (const held of [
    { held: true, status: 'held' },
    { held: true },
    { status: 'held' }, // either flag is enough
  ]) {
    const message = parseMessage({
      id: 'm1',
      role: 'assistant',
      content: 'puedes rodar sin problema',
      cards: [{ title: 'x' }],
      ...held,
    });
    assert.equal(message?.withheld, true);
    assert.equal(message?.text, '');
    assert.deepEqual(message?.cards, []);
  }
});

test('a failed turn (status error) is not a message; thought_s becomes seconds', () => {
  assert.equal(parseMessage({ id: 'e', role: 'assistant', content: '', status: 'error' }), null);
  const m = parseMessage({ id: 'a', role: 'assistant', content: 'hola', thought_s: 14.4 });
  assert.equal(m?.text, 'hola');
  assert.equal(m?.thoughtSeconds, 14);
  assert.equal(
    parseMessage({ id: 'a', role: 'assistant', content: 'x', thought_s: null })?.thoughtSeconds,
    null,
  );
  assert.equal(parseMessage({ id: 'u', role: 'user', content: '' }), null);
});

test('parseThread takes the backend thread and drops invalid messages', () => {
  const m = { id: 'a', role: 'assistant', content: 'hola' };
  const thread = parseThread({
    thread_id: 't',
    specialist: 'director',
    messages: [m, { id: 'b' }, 3],
    usage: { used: 2, cap: 30 },
  });
  assert.equal(thread?.messages.length, 1);
  assert.deepEqual(thread?.usage, { used: 2, cap: 30 });
  assert.equal(parseThread({ messages: [m] })?.usage, null);
  assert.equal(parseThread([m]), null);
  assert.equal(parseThread('x'), null);
});

test('a paid card is paid with or without a cost; the cost shows only when present', () => {
  assert.equal(parseCard({ title: 'T', paid: true }, 0)?.paid, true);
  assert.equal(parseCard({ title: 'T', paid: true }, 0)?.cost, null);
  assert.equal(parseCard({ title: 'T' }, 0)?.paid, false);
});

test('parseCard needs a title, validates cost and defaults to pending', () => {
  assert.equal(parseCard({}, 0), null);
  const card = parseCard({ title: 'T', cost: { amount: 0.21, currency: 'usd' } }, 3);
  assert.equal(card?.index, 3);
  assert.equal(card?.state, 'pending');
  assert.deepEqual(card?.cost, { amount: 0.21, currency: 'USD' });
  assert.equal(parseCard({ title: 'T', cost: { amount: -1, currency: 'USD' } }, 0)?.cost, null);
  assert.equal(parseCard({ title: 'T', state: 'weird' }, 0)?.state, 'pending');
});

test('parseStreamEvent covers the five event types, keyed by `event`', () => {
  assert.deepEqual(parseStreamEvent({ event: 'step', id: 'a', text: 'Leyendo' }), {
    type: 'step',
    id: 'a',
    text: 'Leyendo',
  });
  assert.deepEqual(parseStreamEvent({ event: 'text', delta: 'Hola. ' }), {
    type: 'text',
    delta: 'Hola. ',
  });
  assert.deepEqual(parseStreamEvent({ event: 'heartbeat' }), { type: 'heartbeat' });
  const final = parseStreamEvent({
    event: 'final',
    message: { id: 'm', role: 'assistant', content: 'ok', cards: [{ title: 'c' }] },
  });
  assert.equal(final?.type, 'final');
  assert.equal(final?.type === 'final' && final.message.cards.length, 1);
  assert.deepEqual(parseStreamEvent({ event: 'error', code: 'provider_error', message: 'x' }), {
    type: 'error',
    code: 'provider_error',
    message: 'x',
  });
  // Mismatches are null, never an exception.
  assert.equal(parseStreamEvent({ type: 'heartbeat' }), null); // the old key
  assert.equal(parseStreamEvent({ event: 'final', message: { id: 1 } }), null);
  assert.equal(parseStreamEvent({ event: 'text' }), null);
  assert.equal(parseStreamEvent({ event: 'other' }), null);
  assert.equal(parseStreamEvent(null), null);
  assert.equal(parseStreamEvent([]), null);
});

test('parseCardResult reads the card the backend returns', () => {
  assert.deepEqual(parseCardResult({ index: 0, state: 'error', reason: 'validation_error' }), {
    state: 'error',
    reason: 'validation_error',
  });
  assert.equal(parseCardResult({ state: 'applied', reason: null })?.state, 'applied');
  assert.equal(parseCardResult({ state: 'zzz' }), null);
  assert.equal(parseCardResult({ card: { state: 'applied' } }), null);
});

test('backend refusals map to the codes the catalogue knows', () => {
  assert.equal(errorCodeOf('assistant_cap', 409), 'cap');
  assert.equal(errorCodeOf('assistant_off', 409), 'off');
  assert.equal(errorCodeOf('assistant_unpriced', 409), 'unpriced');
  assert.equal(errorCodeOf('forbidden', 403), 'forbidden');
  assert.equal(errorCodeOf(null, 403), 'forbidden');
  for (const [code, status] of [
    ['provider_error', 502],
    ['internal', 0],
    [null, 422],
    ['validation_error', 422],
  ] as const) {
    assert.equal(errorCodeOf(code, status), 'server', `${code} ${status}`);
  }
  assert.equal(errorCodeOf(null, 404), 'notFound');
  assert.equal(errorCodeOf('not_found', 404), 'notFound');
  assert.equal(errorCodeOf('assistant_last_applied', 409), 'lastApplied');
  assert.equal(statusAfterError('cap'), 'cap');
  assert.equal(statusAfterError('off'), 'off');
  assert.equal(statusAfterError('unpriced'), 'unpriced');
  assert.equal(statusAfterError('server'), null);
  assert.equal(statusAfterError('forbidden'), null);
});

// --- screens and specialists ----------------------------------------------------------------

test('every screen maps to a specialist and the screen picks it, not the model', () => {
  for (const screen of SCREENS) assert.ok(SPECIALIST_BY_SCREEN[screen]);
  assert.equal(specialistForScreen('permits'), 'location_scout');
  assert.equal(specialistForScreen('export'), 'first_ad');
  assert.equal(specialistForScreen('settings'), 'director');
});

// --- status -> badge text, es/en --------------------------------------------------------------

const texts = (
  s: ReturnType<typeof status>,
  specialist: Specialist = 'director',
  lang: 'es' | 'en' = 'es',
) =>
  badgeModel(s, specialist, lang === 'es' ? es : en, lang).segments.map(
    (x) => `${x.glyph} ${x.text}`,
  );

test('badge: loading shows ◐ …', () => {
  assert.deepEqual(texts(null), ['◐ …']);
});

test('badge es: warnings and proposals side by side, plural aware', () => {
  assert.deepEqual(texts(status()), ['▲ 2 avisos', '◆ 1 propuesta']);
  assert.deepEqual(texts(status({ ...counts(1), proposals: 0 })), ['▲ 1 aviso']);
  assert.deepEqual(texts(status({ ...counts(0, 3), proposals: 0 })), ['◇ 3 notas']);
});

test('badge: zero findings never says all good', () => {
  const none = { findings: { warning: 0, note: 0 }, proposals: 0 };
  assert.deepEqual(texts(status(none)), ['◇ sin hallazgos']);
  const all = JSON.stringify([...texts(status(none)), ...texts(status({ state: 'off' }))]);
  assert.ok(!/bien|listo|sin problemas|ok/i.test(all));
});

test('badge es: no_key, cap, offline, off and unpriced', () => {
  const none = { findings: { warning: 0, note: 0 }, proposals: 0 };
  assert.deepEqual(texts(status({ state: 'no_key', ...none })), ['○ sin clave']);
  assert.deepEqual(texts(status({ state: 'cap', ...counts(1) })), ['▲ tope', '▲ 1 aviso']);
  assert.deepEqual(texts(status({ state: 'offline', ...none }))[0], '○ sin red');
  assert.deepEqual(texts(status({ state: 'off', ...counts(5) })), ['○ apagado']);
  assert.deepEqual(texts(status({ priced: false, ...counts(1) })), ['○ sin precio', '▲ 1 aviso']);
});

test('badge en: same states in English', () => {
  assert.deepEqual(texts(status(), 'director', 'en'), ['▲ 2 warnings', '◆ 1 proposal']);
  assert.deepEqual(texts(status({ state: 'no_key' }), 'director', 'en')[0], '○ no key');
  assert.deepEqual(texts(status({ state: 'off' }), 'director', 'en'), ['○ off']);
  assert.deepEqual(texts(status({ priced: false }), 'director', 'en')[0], '○ no price');
  assert.equal(badgeModel(status(), 'location_scout', en, 'en').name, 'Location scout');
  assert.equal(badgeModel(status(), 'location_scout', es, 'es').name, 'Localizador');
});

test('badge tones: warn for warnings, accent for proposals, muted otherwise', () => {
  const tones = badgeModel(status(), 'director', es, 'es').segments.map((s) => s.tone);
  assert.deepEqual(tones, ['warn', 'accent']);
});

// --- card state transitions -------------------------------------------------------------------

test('card transitions: pending decides once, discard can be undone, applied is final', () => {
  assert.equal(nextCardState('pending', 'accept'), 'applied');
  assert.equal(nextCardState('pending', 'discard'), 'discarded');
  assert.equal(nextCardState('pending', 'undo'), null);
  assert.equal(nextCardState('discarded', 'undo'), 'pending');
  assert.equal(nextCardState('discarded', 'accept'), null);
  assert.equal(nextCardState('applied', 'discard'), null);
  assert.equal(nextCardState('applied', 'undo'), null);
  assert.equal(nextCardState('error', 'accept'), null);
});

test('a refused accept becomes error with its reason; a failed call too', () => {
  const card: Card = {
    index: 0,
    title: 'T',
    why: null,
    criterion: null,
    paid: false,
    cost: null,
    state: 'pending',
    reason: null,
  };
  const refused = withCardResult(card, { state: 'error', reason: 'El plano ya no existe' });
  assert.equal(refused.state, 'error');
  assert.equal(refused.reason, 'El plano ya no existe');
  assert.equal(withCardFailure(card, null).state, 'error');
  const messages = [
    {
      id: 'm',
      role: 'assistant' as const,
      text: '',
      cards: [card],
      withheld: false,
      thoughtSeconds: null,
    },
  ];
  assert.equal(replaceCard(messages, 'm', refused)[0]?.cards[0]?.state, 'error');
  assert.equal(messages[0]?.cards[0]?.state, 'pending'); // immutable
});

// --- thinking steps ---------------------------------------------------------------------------

test('addStep marks the previous one done and updates a repeated id in place', () => {
  let steps = addStep([], 'a', 'Leyendo');
  steps = addStep(steps, 'b', 'Calculando');
  assert.deepEqual(
    steps.map((s) => s.state),
    ['done', 'active'],
  );
  steps = addStep(steps, 'b', 'Calculando el sol');
  assert.equal(steps.length, 2);
  assert.equal(steps[1]?.text, 'Calculando el sol');
});

// --- key A ------------------------------------------------------------------------------------

const key = (over: Partial<KeyLike> = {}): KeyLike => ({
  key: 'a',
  ctrlKey: false,
  metaKey: false,
  altKey: false,
  shiftKey: false,
  target: { tagName: 'BODY' },
  ...over,
});

test('key A toggles on a plain press, upper or lower case', () => {
  assert.equal(shouldToggleOnKey(key()), true);
  assert.equal(shouldToggleOnKey(key({ key: 'A' })), true); // caps lock
});

test('key A is ignored with any modifier', () => {
  for (const mod of ['ctrlKey', 'metaKey', 'altKey', 'shiftKey'] as const) {
    assert.equal(shouldToggleOnKey(key({ [mod]: true })), false, mod);
  }
});

test('key A is ignored in editable fields', () => {
  for (const tagName of ['INPUT', 'TEXTAREA', 'SELECT']) {
    assert.equal(shouldToggleOnKey(key({ target: { tagName } })), false, tagName);
  }
  assert.equal(
    shouldToggleOnKey(key({ target: { tagName: 'DIV', isContentEditable: true } })),
    false,
  );
  assert.equal(
    shouldToggleOnKey(
      key({
        target: { tagName: 'DIV', getAttribute: (n: string) => (n === 'role' ? 'textbox' : null) },
      }),
    ),
    false,
  );
});

test('key A ignores other keys, repeats, IME composition and handled events', () => {
  assert.equal(shouldToggleOnKey(key({ key: 'b' })), false);
  assert.equal(shouldToggleOnKey(key({ repeat: true })), false);
  assert.equal(shouldToggleOnKey(key({ isComposing: true })), false);
  assert.equal(shouldToggleOnKey(key({ defaultPrevented: true })), false);
});

// --- chat: tool calls, stopped turns, threads -------------------------------------------------

const wireMessage = (over: Record<string, unknown> = {}) => ({
  id: 'm1',
  thread_id: 't1',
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
  thought_s: 2.4,
  ...over,
});

const wireTool = (over: Record<string, unknown> = {}) => ({
  id: 'k1',
  name: 'list_shots',
  kind: 'read',
  args: { part: 1 },
  summary: 'Leyó 29 planos',
  ok: true,
  output: '{"count":29}',
  ...over,
});

test('a message carries its tool calls, cost, thread and stopped status', () => {
  const m = parseMessage(
    wireMessage({
      tool_calls: [wireTool(), wireTool({ id: 'k2', kind: 'propose', ok: false })],
      cost: 0.0042,
    }),
  );
  assert.equal(m?.toolCalls?.length, 2);
  assert.deepEqual(m?.toolCalls?.[0], {
    id: 'k1',
    name: 'list_shots',
    kind: 'read',
    args: { part: 1 },
    summary: 'Leyó 29 planos',
    ok: true,
    output: '{"count":29}',
  });
  assert.equal(m?.toolCalls?.[1]?.ok, false);
  assert.equal(m?.cost, 0.0042);
  assert.equal(m?.threadId, 't1');
  assert.equal(m?.stopped, false);
  // An unpriced message has no cost to show.
  assert.equal(parseMessage(wireMessage({ cost: 0 }))?.cost, null);
  assert.equal(parseMessage(wireMessage({ cost: 'x' }))?.cost, null);
});

test('a stopped message keeps what was recorded, even with no text at all', () => {
  const m = parseMessage(
    wireMessage({ status: 'stopped', content: 'Estaba mirando', tool_calls: [wireTool()] }),
  );
  assert.equal(m?.stopped, true);
  assert.equal(m?.text, 'Estaba mirando');
  assert.equal(m?.toolCalls?.length, 1);
  const empty = parseMessage(wireMessage({ status: 'stopped', content: '' }));
  assert.equal(empty?.stopped, true);
  assert.equal(empty?.text, '');
});

test('a withheld reply shows nothing of itself: no text, no cards, no tool calls', () => {
  const m = parseMessage(
    wireMessage({
      status: 'held',
      held: true,
      content: 'seguro que puedes rodar',
      tool_calls: [wireTool({ summary: 'Propuso: x' })],
    }),
  );
  assert.equal(m?.withheld, true);
  assert.equal(m?.text, '');
  assert.deepEqual(m?.toolCalls, []);
  assert.equal(m?.stopped, false);
});

test('malformed tool calls are dropped one by one; the list is bounded', () => {
  assert.equal(parseToolCall(null), null);
  assert.equal(parseToolCall({ id: 'a', name: 'n', kind: 'write' }), null);
  assert.equal(parseToolCall({ name: 'n', kind: 'read' }), null);
  const lenient = parseToolCall({ id: 'a', name: 'n', kind: 'read' });
  assert.deepEqual(lenient, {
    id: 'a',
    name: 'n',
    kind: 'read',
    args: {},
    summary: 'n',
    ok: true,
    output: '',
  });
  const many = Array.from({ length: 200 }, (_, i) => wireTool({ id: `k${i}` }));
  const m = parseMessage(wireMessage({ tool_calls: [...many, 'junk', 3] }));
  assert.ok((m?.toolCalls?.length ?? 0) <= 60);
});

test('stream: turn, tool start and done, stopped; unknown or broken events are ignored, never thrown', () => {
  assert.deepEqual(parseStreamEvent({ event: 'turn', turn_id: 'T', thread_id: 'H' }), {
    type: 'turn',
    turnId: 'T',
    threadId: 'H',
  });
  assert.deepEqual(parseStreamEvent({ event: 'turn', turn_id: 'T' }), {
    type: 'turn',
    turnId: 'T',
    threadId: null,
  });
  assert.equal(parseStreamEvent({ event: 'turn' }), null);
  const start = parseStreamEvent({
    event: 'tool',
    id: 'k',
    name: 'list_shots',
    kind: 'read',
    state: 'start',
    args: { a: 1 },
    summary: 'Leyendo',
    ok: null,
  });
  assert.deepEqual(start, {
    type: 'tool',
    tool: {
      id: 'k',
      name: 'list_shots',
      kind: 'read',
      args: { a: 1 },
      summary: 'Leyendo',
      state: 'running',
      ok: null,
    },
  });
  const done = parseStreamEvent({
    event: 'tool',
    id: 'k',
    name: 'list_shots',
    kind: 'read',
    state: 'done',
    args: {},
    summary: 'Leyó',
    ok: false,
  });
  assert.ok(done?.type === 'tool' && done.tool.state === 'done' && done.tool.ok === false);
  const stopped = parseStreamEvent({
    event: 'stopped',
    message: wireMessage({ status: 'stopped' }),
  });
  assert.ok(stopped?.type === 'stopped' && stopped.message.stopped);
  assert.equal(parseStreamEvent({ event: 'stopped', message: { nope: true } }), null);
  for (const odd of [
    null,
    undefined,
    3,
    'x',
    [],
    {},
    { event: 'future' },
    { event: 'tool', id: 'k' },
    { event: 'tool', id: 'k', name: 'n', kind: 'x' },
  ]) {
    assert.doesNotThrow(() => parseStreamEvent(odd));
    assert.equal(parseStreamEvent(odd), null, JSON.stringify(odd));
  }
});

test('live tools: a start then its done is one row, in order, bounded', () => {
  const run: LiveTool = {
    id: 'a',
    name: 'n',
    kind: 'read',
    args: {},
    summary: 'Leyendo',
    state: 'running',
    ok: null,
  };
  let tools = applyToolEvent([], run);
  tools = applyToolEvent(tools, { ...run, id: 'b' });
  tools = applyToolEvent(tools, { ...run, state: 'done', ok: true, summary: 'Leyó' });
  assert.deepEqual(
    tools.map((t) => [t.id, t.state, t.summary]),
    [
      ['a', 'done', 'Leyó'],
      ['b', 'running', 'Leyendo'],
    ],
  );
  let many: LiveTool[] = [];
  for (let i = 0; i < 300; i += 1) many = applyToolEvent(many, { ...run, id: `t${i}` });
  assert.ok(many.length <= 60);
  assert.equal(many.at(-1)?.id, 't299');
});

test('a thread carries its id and title; the list drops broken rows', () => {
  const thread = parseThread({
    thread_id: 'h1',
    title: 'Revisión',
    specialist: 'director',
    messages: [wireMessage()],
    usage: { used: 1, cap: 30 },
  });
  assert.equal(thread?.threadId, 'h1');
  assert.equal(thread?.title, 'Revisión');
  assert.equal(
    parseThread({ thread_id: null, messages: [], usage: { used: 0, cap: 1 } })?.threadId,
    null,
  );
  const list = parseThreadList({
    threads: [
      {
        id: 'a',
        title: 'Uno',
        updated_at: '2026-01-01T00:00:00+00:00',
        message_count: 3,
        preview: 'hola',
      },
      { title: 'sin id' },
      { id: 'b', title: '', updated_at: null, message_count: -4, preview: 7 },
      7,
    ],
  });
  assert.deepEqual(list, [
    {
      id: 'a',
      title: 'Uno',
      updatedAt: '2026-01-01T00:00:00+00:00',
      messageCount: 3,
      preview: 'hola',
    },
    { id: 'b', title: '', updatedAt: null, messageCount: 0, preview: '' },
  ]);
  assert.equal(parseThreadList({ nope: [] }), null);
  assert.equal(parseThreadList(null), null);
});

test('the last turn is what retry and edit replace; a local message cannot be', () => {
  const user = (id: string, text: string): Message => ({
    id,
    role: 'user',
    text,
    cards: [],
    withheld: false,
    thoughtSeconds: null,
  });
  const bot = (id: string, over: Partial<Message> = {}): Message => ({
    id,
    role: 'assistant',
    text: 'r',
    cards: [],
    withheld: false,
    thoughtSeconds: null,
    ...over,
  });
  assert.equal(lastTurn([]), null);
  assert.equal(lastTurn([bot('x')]), null);
  const thread = [user('u1', 'uno'), bot('a1'), user('u2', 'dos'), bot('a2')];
  const turn = lastTurn(thread);
  assert.equal(turn?.userIndex, 2);
  assert.equal(turn?.userText, 'dos');
  assert.equal(turn?.answer, thread[3]);
  // A question with no answer yet (it failed): there is a turn, with no answer.
  assert.equal(lastTurn([user('u1', 'uno'), bot('a1'), user('u2', 'dos')])?.answer, null);
  assert.equal(lastTurn([user('u1', 'uno'), user('local-3', 'dos')]), null);
});

test('an applied change locks the last turn; an earlier turn does not', () => {
  const card = (state: Card['state']): Card => ({
    index: 0,
    title: 't',
    why: null,
    criterion: null,
    paid: false,
    cost: null,
    state,
    reason: null,
  });
  const user = (id: string): Message => ({
    id,
    role: 'user',
    text: 'q',
    cards: [],
    withheld: false,
    thoughtSeconds: null,
  });
  const bot = (id: string, state: Card['state']): Message => ({
    id,
    role: 'assistant',
    text: 'r',
    cards: [card(state)],
    withheld: false,
    thoughtSeconds: null,
  });
  const applied = [user('u1'), bot('a1', 'applied'), user('u2'), bot('a2', 'pending')];
  assert.equal(turnHasApplied(lastTurn(applied), applied), false);
  const locked = [user('u1'), bot('a1', 'pending'), user('u2'), bot('a2', 'applied')];
  assert.equal(turnHasApplied(lastTurn(locked), locked), true);
  assert.equal(turnHasApplied(null, []), false);
});

test('mentions go to the wire as kind and ref only', () => {
  assert.deepEqual(mentionBody({ kind: 'shot', ref: '1.3', label: 'Faro al amanecer' }), {
    kind: 'shot',
    ref: '1.3',
  });
});

test('parseMentions keeps what the server stored and drops the rest', () => {
  assert.deepEqual(
    parseMentions([
      { kind: 'shot', ref: '1.1', label: 'Plano 1.1', extra: 'x' },
      { kind: 'part', ref: '2' }, // no label: the reference stands in
      { kind: 'nope', ref: 'a', label: 'a' }, // unknown kind
      { kind: 'site', ref: '', label: 'x' },
      { kind: 'site', ref: 'x'.repeat(81), label: 'x' },
      'junk',
    ]),
    [
      { kind: 'shot', ref: '1.1', label: 'Plano 1.1' },
      { kind: 'part', ref: '2', label: '2' },
    ],
  );
  assert.deepEqual(parseMentions(undefined), []); // a message from before 0045
  assert.equal(
    parseMentions(Array.from({ length: 30 }, () => ({ kind: 'part', ref: '1' }))).length,
    10,
  );
});

test('a user message carries its stored chips and an answer carries none', () => {
  const chips = [{ kind: 'shot', ref: '1.1', label: 'Plano 1.1' }];
  const user = parseMessage({
    id: 'u',
    role: 'user',
    content: 'hola',
    status: 'ok',
    mentions: chips,
  });
  assert.deepEqual(user?.mentions, chips);
  assert.deepEqual(
    parseMessage({ id: 'u', role: 'user', content: 'hola', status: 'ok' })?.mentions,
    [],
  );
  assert.equal(
    parseMessage({ id: 'a', role: 'assistant', content: 'x', status: 'ok' })?.mentions,
    undefined,
  );
});

test('mentionsOfTurn reads the chips of the turn from the thread, not from memory', () => {
  const chips = [{ kind: 'shot' as const, ref: '1.1', label: 'Plano 1.1' }];
  const base = { cards: [], withheld: false, thoughtSeconds: null };
  const thread = [
    { ...base, id: 'u1', role: 'user' as const, text: 'mira @1.1', mentions: chips },
    { ...base, id: 'a1', role: 'assistant' as const, text: 'vale' },
  ];
  assert.deepEqual(mentionsOfTurn(lastTurn(thread), thread), chips);
  assert.deepEqual(mentionsOfTurn(null, thread), []);
  const old = [{ ...thread[0], mentions: undefined }, thread[1]] as typeof thread;
  assert.deepEqual(mentionsOfTurn(lastTurn(old), old), []); // before the migration: none
});
