// SPDX-License-Identifier: AGPL-3.0-or-later
// The assistant's data model (ADR-025): every type of the wire contract, a runtime validator for
// each, and the pure rules the UI follows (badge segments, card transitions, key `A`).
// The validators never throw: a payload that does not match returns null, and the caller turns
// that into the `off` state instead of crashing. Keep ALL contract types in this one file so the
// reconciliation with the backend is a single diff.
import { fmt, type Locale, type Messages, type PluralForms, plural } from '../../lib/i18n/index.ts';

// ---------------------------------------------------------------------------------------------
// Vocabulary
// ---------------------------------------------------------------------------------------------

export const SPECIALISTS = [
  'writer',
  'director',
  'location_scout',
  'art_director',
  'sound_editor',
  'first_ad',
] as const;
export type Specialist = (typeof SPECIALISTS)[number];

export const SCREENS = [
  'canvas',
  'shots',
  'shot',
  'locations',
  'permits',
  'texts',
  'sound',
  'export',
  'spend',
  'project',
  'projects',
  'settings',
] as const;
export type Screen = (typeof SCREENS)[number];

/**
 * The backend's `state` (active, no_key, cap, offline, off) plus `unpriced`: the server reports it
 * as `priced: false` on an `active` status, because a paid model without a price is refused.
 */
export const STATUSES = ['active', 'no_key', 'cap', 'offline', 'off', 'unpriced'] as const;
export type AssistantStatus = (typeof STATUSES)[number];

export const isSpecialist = (v: unknown): v is Specialist =>
  typeof v === 'string' && (SPECIALISTS as readonly string[]).includes(v);
export const isScreen = (v: unknown): v is Screen =>
  typeof v === 'string' && (SCREENS as readonly string[]).includes(v);
export const isStatus = (v: unknown): v is AssistantStatus =>
  typeof v === 'string' && (STATUSES as readonly string[]).includes(v);

/** The screen picks the specialist, never the model (ADR-025 §2). Screens without a stage: Director. */
export const SPECIALIST_BY_SCREEN: Record<Screen, Specialist> = {
  canvas: 'director',
  shots: 'director',
  shot: 'director',
  locations: 'location_scout',
  permits: 'location_scout',
  texts: 'writer',
  sound: 'sound_editor',
  export: 'first_ad',
  spend: 'art_director',
  project: 'director',
  projects: 'director',
  settings: 'director',
};
export const specialistForScreen = (screen: Screen): Specialist => SPECIALIST_BY_SCREEN[screen];

/** Specialists that carry the fixed footnote (they never grant permits or say "you can shoot"). */
export const FOOTNOTE_SPECIALISTS: readonly Specialist[] = ['location_scout', 'first_ad'];
export const hasFootnote = (s: Specialist): boolean => FOOTNOTE_SPECIALISTS.includes(s);

// ---------------------------------------------------------------------------------------------
// Entities: what a finding points at and what the screen has selected
// ---------------------------------------------------------------------------------------------

/**
 * A reference to a domain entity, as the backend sends it in a finding: `shot` (`code`), `shots`
 * (`codes`), `voice_block` (`code`), and `location`, `permit`, `cue`, `checklist` (`name`).
 * `project` carries nothing. What the screen SELECTS (and the context sent with a message) holds
 * only single entities: `{kind, code}` or `{kind, name}`.
 */
export interface EntityRef {
  kind: string;
  code?: string;
  codes?: string[];
  name?: string;
}

/** The `data-entity` value of a single entity: `shot:1.3`, `location:Lonja`. */
export function entityKey(ref: EntityRef): string | null {
  const value = ref.code ?? ref.name;
  return value ? `${ref.kind}:${value}` : null;
}

/**
 * Every `data-entity` value a finding anchors on. `shots` (a voice overlap names two shots) anchors
 * on each shot row; entities with nothing to point at (`project`) anchor on none.
 */
export function entityKeys(ref: EntityRef): string[] {
  if (ref.kind === 'shots') return (ref.codes ?? []).map((code) => `shot:${code}`);
  const key = entityKey(ref);
  return key ? [key] : [];
}

/** What clicking a finding selects on the page: one single entity per anchor (the first shot of `shots`). */
export function selectionOf(ref: EntityRef): EntityRef[] {
  if (ref.kind === 'shots') {
    const [code] = ref.codes ?? [];
    return code ? [{ kind: 'shot', code }] : [];
  }
  const key = entityKey(ref);
  if (!key) return [];
  return [ref.code ? { kind: ref.kind, code: ref.code } : { kind: ref.kind, name: ref.name }];
}

export function parseEntityRef(raw: unknown): EntityRef | null {
  if (!isObject(raw) || typeof raw.kind !== 'string' || raw.kind === '') return null;
  const code = str(raw.code) ?? undefined;
  const name = str(raw.name) ?? undefined;
  const codes = Array.isArray(raw.codes)
    ? raw.codes.filter((c): c is string => typeof c === 'string' && c !== '')
    : [];
  if (!code && !name && codes.length === 0) return null;
  return {
    kind: raw.kind,
    ...(code ? { code } : {}),
    ...(codes.length > 0 ? { codes } : {}),
    ...(name ? { name } : {}),
  };
}

/** Event pages listen to; the panel dispatches it when a finding is clicked. */
export const SELECT_EVENT = 'lightwake:select';
export type SelectDetail = EntityRef;

// ---------------------------------------------------------------------------------------------
// Wire types and validators
// ---------------------------------------------------------------------------------------------

const isObject = (v: unknown): v is Record<string, unknown> =>
  typeof v === 'object' && v !== null && !Array.isArray(v);
const str = (v: unknown): string | null => (typeof v === 'string' && v !== '' ? v : null);
const count = (v: unknown): number =>
  typeof v === 'number' && Number.isFinite(v) && v > 0 ? Math.floor(v) : 0;

export interface AssistantUsage {
  used: number;
  cap: number;
}

/** `GET /v1/assistant/status`, reshaped for the UI. */
export interface StatusPayload {
  specialist: Specialist;
  status: AssistantStatus;
  counts: { warnings: number; notes: number; proposals: number };
  usage: AssistantUsage | null;
}

export function parseUsage(raw: unknown): AssistantUsage | null {
  if (!isObject(raw)) return null;
  const { used, cap } = raw;
  if (typeof used !== 'number' || typeof cap !== 'number') return null;
  if (!Number.isFinite(used) || !Number.isFinite(cap) || cap < 0 || used < 0) return null;
  return { used: Math.floor(used), cap: Math.floor(cap) };
}

const BACKEND_STATES = ['active', 'no_key', 'cap', 'offline', 'off'] as const;

/**
 * Backend shape: `{specialist, state, used, cap, has_key, network_enabled, priced, findings:
 * {warning, note} | null, proposals}`. `active` with `priced: false` is `unpriced`: the model is
 * paid and a message would be refused with `assistant_unpriced`.
 */
export function parseStatus(raw: unknown, fallback: Specialist): StatusPayload | null {
  if (!isObject(raw)) return null;
  const state = (BACKEND_STATES as readonly unknown[]).includes(raw.state)
    ? (raw.state as (typeof BACKEND_STATES)[number])
    : null;
  if (!state) return null;
  const findings = isObject(raw.findings) ? raw.findings : {};
  return {
    specialist: isSpecialist(raw.specialist) ? raw.specialist : fallback,
    status: state === 'active' && raw.priced === false ? 'unpriced' : state,
    counts: {
      warnings: count(findings.warning),
      notes: count(findings.note),
      proposals: count(raw.proposals),
    },
    usage: parseUsage(raw),
  };
}

export const offStatus = (specialist: Specialist): StatusPayload => ({
  specialist,
  status: 'off',
  counts: { warnings: 0, notes: 0, proposals: 0 },
  usage: null,
});

/** The backend refuses a message over 2000 characters or a context over 20 entities (422). */
export const MAX_TEXT_CHARS = 2000;
export const MAX_SELECTION = 20;

export type Severity = 'warning' | 'note';

/** A number with its unit key (`s`, `shots`, `%`...); formatted with `formatFigure`. */
export interface Figure {
  value: number;
  unit: string | null;
}

/** A deterministic finding. One without a `source` is never painted (ADR-025 §3). */
export interface Finding {
  id: string;
  severity: Severity;
  /** Already localised by the server (`?locale=`). */
  title: string;
  figure: Figure | null;
  /** The localised source label ("sol calculado"), not the key. */
  source: string;
  entity: EntityRef | null;
}

export function parseFinding(raw: unknown): Finding | null {
  if (!isObject(raw)) return null;
  const id = str(raw.id);
  const title = str(raw.title);
  const source = str(raw.source_label);
  if (!id || !title || !source) return null;
  const severity: Severity | null =
    raw.severity === 'warning' || raw.severity === 'note' ? raw.severity : null;
  if (!severity) return null;
  const figure =
    typeof raw.figure === 'number' && Number.isFinite(raw.figure)
      ? { value: raw.figure, unit: str(raw.unit) }
      : null;
  return { id, severity, title, figure, source, entity: parseEntityRef(raw.entity) };
}

/** `{findings: [...]}`; drops each invalid finding without failing the list. */
export function parseFindings(raw: unknown): Finding[] | null {
  const list = isObject(raw) ? raw.findings : null;
  if (!Array.isArray(list)) return null;
  return list.map(parseFinding).filter((f): f is Finding => f !== null);
}

/** "12 s", "3 planos", "62,5 %": the unit key goes through the catalogue, unknown keys show as is. */
export function formatFigure(
  figure: Figure,
  locale: Locale,
  units: Messages['assistant']['units'],
): string {
  const template = figure.unit
    ? (units as Record<string, string | PluralForms>)[figure.unit]
    : null;
  const shown = new Intl.NumberFormat(locale, { maximumFractionDigits: 2 }).format(figure.value);
  if (typeof template === 'string') return fmt(template, { n: shown });
  if (template) return plural(locale, template, figure.value);
  return figure.unit ? `${shown} ${figure.unit}` : shown;
}

export const CARD_STATES = ['pending', 'applied', 'discarded', 'error'] as const;
export type CardState = (typeof CARD_STATES)[number];
const isCardState = (v: unknown): v is CardState =>
  typeof v === 'string' && (CARD_STATES as readonly string[]).includes(v);

export interface Cost {
  amount: number;
  currency: string;
}

export interface Card {
  index: number;
  title: string;
  why: string | null;
  criterion: string | null;
  /** A paid change: never preselected, never applied together with others (ADR-013). */
  paid: boolean;
  /** The cost, when the server gives one; a paid card without it says `de pago`. */
  cost: Cost | null;
  state: CardState;
  reason: string | null;
}

function parseCost(raw: unknown): Cost | null {
  if (!isObject(raw)) return null;
  const { amount, currency } = raw;
  if (typeof amount !== 'number' || !Number.isFinite(amount) || amount < 0) return null;
  if (typeof currency !== 'string' || !/^[A-Za-z]{3}$/.test(currency)) return null;
  return { amount, currency: currency.toUpperCase() };
}

export function parseCard(raw: unknown, position: number): Card | null {
  if (!isObject(raw)) return null;
  const title = str(raw.title);
  if (!title) return null;
  return {
    index: typeof raw.index === 'number' && Number.isInteger(raw.index) ? raw.index : position,
    title,
    why: str(raw.why),
    criterion: str(raw.criterion),
    paid: raw.paid === true,
    cost: parseCost(raw.cost),
    state: isCardState(raw.state) ? raw.state : 'pending',
    reason: str(raw.reason),
  };
}

/** One tool the model used in a turn (ADR-025 chat): a read, or a proposal it made. */
export interface ToolCall {
  id: string;
  name: string;
  kind: 'read' | 'propose';
  args: Record<string, unknown>;
  /** One human line in the turn's locale ("Leyó 29 planos"), written by the server. */
  summary: string;
  ok: boolean;
  /** The bounded JSON the model got back (possibly cut). Untrusted text: shown in a `<pre>` only. */
  output: string;
}

const MAX_TOOL_CALLS = 60;

export function parseToolCall(raw: unknown): ToolCall | null {
  if (!isObject(raw)) return null;
  const id = str(raw.id);
  const name = str(raw.name);
  const kind = raw.kind === 'read' || raw.kind === 'propose' ? raw.kind : null;
  if (!id || !name || !kind) return null;
  return {
    id,
    name,
    kind,
    args: isObject(raw.args) ? raw.args : {},
    summary: str(raw.summary) ?? name,
    ok: raw.ok !== false,
    output: typeof raw.output === 'string' ? raw.output : '',
  };
}

export interface Message {
  id: string;
  role: 'user' | 'assistant';
  text: string;
  cards: Card[];
  /** The output filter held the reply back: its text is never shown (ADR-025 §4). */
  withheld: boolean;
  /** Seconds the turn took, when the server says (only on the `final` event of that turn). */
  thoughtSeconds: number | null;
  // The chat fields below are optional so a Message built before the chat (older callers and
  // fixtures) still type-checks; `parseMessage` always fills them.
  /** The user stopped the turn: the text is what was recorded until then. */
  stopped?: boolean;
  /** The tools the model used; empty for a withheld reply (nothing of it shows). */
  toolCalls?: ToolCall[];
  /** USD spent by this message, when the instance prices the model. */
  cost?: number | null;
  threadId?: string | null;
  /** The chips of a user message, as the server stored them. Absent on answers and on messages
   * made before the server kept them (then retry and edit resend none). */
  mentions?: Mention[];
  /** What the answer ran on and what it weighed: the details everyone in the project sees. */
  model?: string | null;
  tokens?: number | null;
  createdAt?: string | null;
  /** The turn's trace and its Lens page: the workspace owner's only (the API sends them to nobody else). */
  traceId?: string | null;
  lensUrl?: string | null;
  /** The thumbs this person gave the answer, as the server keeps it. */
  feedback?: Feedback | null;
  /** A user message that never reached the model: a guardrail refused it (`blocked`, with the
   * coarse reason while this session knows it) or could not check it (`failed`). */
  unsent?: Unsent | null;
}

/** 1 up, 0 down. */
export interface Feedback {
  score: 0 | 1;
  comment: string | null;
}

export type UnsentReason = 'secrets' | 'other';
export type Unsent =
  | { kind: 'blocked'; reason: UnsentReason | null }
  | { kind: 'failed'; reason: null; replace?: boolean };

export function parseFeedback(raw: unknown): Feedback | null {
  if (!isObject(raw)) return null;
  const score = raw.score === 1 ? 1 : raw.score === 0 ? 0 : null;
  if (score === null) return null;
  return { score, comment: typeof raw.comment === 'string' && raw.comment ? raw.comment : null };
}

/**
 * Backend shape: `{id, role, content, status: ok|held|error|stopped, held, cards, tool_calls, cost,
 * thought_s, thread_id, ...}`. A held reply (`held` or status `held`) loses its text, cards and
 * tool calls; a failed turn (`error`) is a trace for the audit, not something to paint.
 */
export function parseMessage(raw: unknown): Message | null {
  if (!isObject(raw)) return null;
  const id = str(raw.id);
  const role = raw.role === 'user' || raw.role === 'assistant' ? raw.role : null;
  if (!id || !role || raw.status === 'error') return null;
  // A user message a guardrail refused: the server kept no text, only that it was not sent.
  if (role === 'user' && raw.status === 'blocked') {
    return {
      id,
      role,
      text: '',
      cards: [],
      withheld: false,
      thoughtSeconds: null,
      stopped: false,
      toolCalls: [],
      cost: null,
      threadId: str(raw.thread_id),
      mentions: [],
      unsent: { kind: 'blocked', reason: null },
    };
  }
  const withheld = raw.held === true || raw.status === 'held';
  const cards = Array.isArray(raw.cards)
    ? raw.cards.map(parseCard).filter((c): c is Card => c !== null)
    : [];
  const toolCalls = Array.isArray(raw.tool_calls)
    ? raw.tool_calls
        .slice(0, MAX_TOOL_CALLS)
        .map(parseToolCall)
        .filter((t): t is ToolCall => t !== null)
    : [];
  // A withheld reply loses its text, cards and tools here, so no later code can paint them.
  const text = withheld ? '' : typeof raw.content === 'string' ? raw.content : '';
  if (!withheld && role === 'user' && text === '') return null;
  const thought = raw.thought_s;
  const cost = raw.cost;
  return {
    id,
    role,
    text,
    ...(role === 'user' ? { mentions: parseMentions(raw.mentions) } : {}),
    cards: withheld ? [] : cards,
    withheld,
    thoughtSeconds: typeof thought === 'number' && thought >= 0 ? Math.round(thought) : null,
    stopped: !withheld && raw.status === 'stopped',
    toolCalls: withheld ? [] : toolCalls,
    cost: typeof cost === 'number' && Number.isFinite(cost) && cost > 0 ? cost : null,
    threadId: str(raw.thread_id),
    ...(role === 'assistant' && !withheld
      ? {
          model: str(raw.model),
          tokens: count(raw.tokens) > 0 ? count(raw.tokens) : null,
          createdAt: str(raw.created_at),
          traceId: str(raw.trace_id),
          lensUrl: str(raw.lens_url),
          feedback: parseFeedback(raw.feedback),
        }
      : {}),
  };
}

/** `[{kind, ref, label}]`: what the server stored with a user message. Unknown kinds, bad refs and
 * extras are dropped, never trusted; a missing label falls back to the reference. */
export function parseMentions(raw: unknown): Mention[] {
  if (!Array.isArray(raw)) return [];
  const out: Mention[] = [];
  for (const item of raw.slice(0, MAX_MENTIONS)) {
    if (!isObject(item)) continue;
    const kind = MENTION_KINDS.find((k) => k === item.kind);
    const ref = str(item.ref);
    if (!kind || !ref || ref.length > MAX_MENTION_REF) continue;
    out.push({ kind, ref, label: str(item.label) ?? ref });
  }
  return out;
}

export interface ThreadPayload {
  messages: Message[];
  usage: AssistantUsage | null;
  threadId?: string | null;
  title?: string | null;
}

/** `{thread_id, title, specialist, messages, usage}` */
export function parseThread(raw: unknown): ThreadPayload | null {
  if (!isObject(raw) || !Array.isArray(raw.messages)) return null;
  return {
    messages: raw.messages.map(parseMessage).filter((m): m is Message => m !== null),
    usage: parseUsage(raw.usage),
    threadId: str(raw.thread_id),
    title: str(raw.title),
  };
}

/** One row of the history: `{id, title, updated_at, message_count, preview}`. */
export interface ThreadSummary {
  id: string;
  title: string;
  updatedAt: string | null;
  messageCount: number;
  preview: string;
}

export function parseThreadSummary(raw: unknown): ThreadSummary | null {
  if (!isObject(raw)) return null;
  const id = str(raw.id);
  if (!id) return null;
  return {
    id,
    title: typeof raw.title === 'string' ? raw.title : '',
    updatedAt: str(raw.updated_at),
    messageCount: count(raw.message_count),
    preview: typeof raw.preview === 'string' ? raw.preview : '',
  };
}

/** `{threads: [...]}`; drops each invalid row without failing the list. */
export function parseThreadList(raw: unknown): ThreadSummary[] | null {
  const list = isObject(raw) ? raw.threads : null;
  if (!Array.isArray(list)) return null;
  return list.map(parseThreadSummary).filter((t): t is ThreadSummary => t !== null);
}

// --- Streaming events -----------------------------------------------------------------------

/** A tool the model is using, as the live `tool` event reports it. */
export interface LiveTool {
  id: string;
  name: string;
  kind: 'read' | 'propose';
  args: Record<string, unknown>;
  summary: string;
  state: 'running' | 'done';
  /** Null while running. */
  ok: boolean | null;
}

export type StreamEvent =
  | { type: 'turn'; turnId: string; threadId: string | null }
  | { type: 'step'; id: string; text: string }
  | { type: 'tool'; tool: LiveTool }
  | { type: 'text'; delta: string }
  | { type: 'heartbeat' }
  | { type: 'final'; message: Message }
  | { type: 'stopped'; message: Message }
  | { type: 'error'; code: string; message: string | null; reason?: UnsentReason };

/** Unknown or malformed events return null: the stream keeps going, nothing throws. */
export function parseStreamEvent(raw: unknown): StreamEvent | null {
  if (!isObject(raw)) return null;
  switch (raw.event) {
    case 'turn': {
      const turnId = str(raw.turn_id);
      return turnId ? { type: 'turn', turnId, threadId: str(raw.thread_id) } : null;
    }
    case 'step': {
      const id = str(raw.id);
      const text = str(raw.text);
      return id && text ? { type: 'step', id, text } : null;
    }
    case 'tool': {
      const id = str(raw.id);
      const name = str(raw.name);
      const kind = raw.kind === 'read' || raw.kind === 'propose' ? raw.kind : null;
      if (!id || !name || !kind) return null;
      const done = raw.state === 'done';
      return {
        type: 'tool',
        tool: {
          id,
          name,
          kind,
          args: isObject(raw.args) ? raw.args : {},
          summary: str(raw.summary) ?? name,
          state: done ? 'done' : 'running',
          ok: done ? raw.ok !== false : null,
        },
      };
    }
    case 'text':
      return typeof raw.delta === 'string' && raw.delta !== ''
        ? { type: 'text', delta: raw.delta }
        : null;
    case 'heartbeat':
      return { type: 'heartbeat' };
    case 'final': {
      const message = parseMessage(raw.message);
      return message ? { type: 'final', message } : null;
    }
    case 'stopped': {
      const message = parseMessage(raw.message);
      return message ? { type: 'stopped', message } : null;
    }
    case 'error':
      return {
        type: 'error',
        code: str(raw.code) ?? 'unknown',
        message: str(raw.message),
        ...(raw.reason === 'secrets' || raw.reason === 'other' ? { reason: raw.reason } : {}),
      };
    default:
      return null;
  }
}

const MAX_LIVE_TOOLS = 60;

/** Adds a tool or updates the one with the same id (`start` then `done`). Bounded. */
export function applyToolEvent(tools: LiveTool[], tool: LiveTool): LiveTool[] {
  if (tools.some((t) => t.id === tool.id)) return tools.map((t) => (t.id === tool.id ? tool : t));
  return [...tools, tool].slice(-MAX_LIVE_TOOLS);
}

/** The answer of `accept` / `discard` is the card itself: `{state, reason, ...}`. */
export interface CardResult {
  state: CardState;
  reason: string | null;
}

export function parseCardResult(raw: unknown): CardResult | null {
  if (!isObject(raw)) return null;
  return isCardState(raw.state) ? { state: raw.state, reason: str(raw.reason) } : null;
}

// ---------------------------------------------------------------------------------------------
// Errors: the client returns codes, the UI maps them through the catalogue
// ---------------------------------------------------------------------------------------------

export const ERROR_CODES = [
  'cap',
  'off',
  'unpriced',
  'forbidden',
  'spendOwnerOnly',
  'userCap',
  'network',
  'unreadable',
  'cut',
  'server',
  'lastApplied',
  'busy',
  'notFound',
  'blocked',
  'guardrail',
] as const;
export type AssistantErrorCode = (typeof ERROR_CODES)[number];

/**
 * Maps the backend's `code` (problem+json of a refusal, or the `error` event) to a code the
 * catalogue knows: 409 `assistant_cap|assistant_off|assistant_unpriced`, 403 `forbidden`;
 * everything else (`provider_error`, `internal`, 502, 404, 422) is a plain failure.
 * `guardrail_blocked` is the gateway's guardrail refusing the message (ADR-040); the request is refused before a model runs.
 */
export function errorCodeOf(code: string | null | undefined, status = 0): AssistantErrorCode {
  switch (code) {
    case 'assistant_cap':
      return 'cap';
    case 'assistant_off':
      return 'off';
    case 'assistant_unpriced':
      return 'unpriced';
    case 'forbidden':
      return 'forbidden';
    case 'spend_owner_only':
      return 'spendOwnerOnly';
    case 'spend_user_cap':
      return 'userCap';
    case 'assistant_last_applied':
      return 'lastApplied';
    case 'not_found':
      return 'notFound';
    case 'guardrail_blocked':
      return 'blocked';
    case 'guardrail_error':
      return 'guardrail';
    default:
      if (status === 404) return 'notFound';
      return status === 403 ? 'forbidden' : 'server';
  }
}

/** The status an error implies for the panel, or null when it does not change it. */
export function statusAfterError(code: AssistantErrorCode): AssistantStatus | null {
  return code === 'cap' || code === 'off' || code === 'unpriced' ? code : null;
}

// ---------------------------------------------------------------------------------------------
// Badge: a list of segments (E21 shows `▲ 2 avisos ◆ 1 propuesta` side by side)
// ---------------------------------------------------------------------------------------------

export type Tone = 'warn' | 'muted' | 'accent';
export interface BadgeSegment {
  glyph: string;
  text: string;
  tone: Tone;
}
export interface BadgeModel {
  name: string;
  segments: BadgeSegment[];
}

type Copy = Messages['assistant'];

/**
 * Glyph and text on every state, never colour alone (DESIGN §6b). Findings are deterministic, so
 * they show with `no_key`, `cap` and `offline` too; `off` shows only the state. The badge never
 * says "all good", "ready" or "no problems": zero findings read `sin hallazgos`.
 */
export function badgeModel(
  status: StatusPayload | null,
  specialist: Specialist,
  copy: Copy,
  locale: Locale,
): BadgeModel {
  const name = copy.specialists[specialist];
  if (!status) return { name, segments: [{ glyph: '◐', text: copy.badge.loading, tone: 'muted' }] };
  const segments: BadgeSegment[] = [];
  if (status.status === 'off') {
    return { name, segments: [{ glyph: '○', text: copy.badge.off, tone: 'muted' }] };
  }
  if (status.status === 'no_key') {
    segments.push({ glyph: '○', text: copy.badge.noKey, tone: 'muted' });
  } else if (status.status === 'cap') {
    segments.push({ glyph: '▲', text: copy.badge.cap, tone: 'warn' });
  } else if (status.status === 'offline') {
    segments.push({ glyph: '○', text: copy.badge.offline, tone: 'muted' });
  } else if (status.status === 'unpriced') {
    segments.push({ glyph: '○', text: copy.badge.unpriced, tone: 'muted' });
  }
  const { warnings, notes, proposals } = status.counts;
  if (warnings > 0) {
    segments.push({
      glyph: '▲',
      text: plural(locale, copy.badge.warnings, warnings),
      tone: 'warn',
    });
  }
  if (notes > 0) {
    segments.push({ glyph: '◇', text: plural(locale, copy.badge.notes, notes), tone: 'muted' });
  }
  if (warnings === 0 && notes === 0 && status.status === 'active') {
    segments.push({ glyph: '◇', text: copy.badge.none, tone: 'muted' });
  }
  if (proposals > 0 && status.status === 'active') {
    segments.push({
      glyph: '◆',
      text: plural(locale, copy.badge.proposals, proposals),
      tone: 'accent',
    });
  }
  return { name, segments };
}

/** Whether the panel can take a message right now. */
export const canSend = (status: AssistantStatus | undefined): boolean => status === 'active';

// ---------------------------------------------------------------------------------------------
// Cards: states and transitions (ADR-025 §5)
// ---------------------------------------------------------------------------------------------

export type CardAction = 'accept' | 'discard' | 'undo';

/**
 * The state a card moves to, or null when the action does not apply. Only a pending card can be
 * accepted or discarded; `undo` is only for a discarded card and returns it to pending. An applied
 * change has no undo here: the contract has no endpoint for it.
 */
export function nextCardState(state: CardState, action: CardAction): CardState | null {
  if (state === 'pending' && action === 'accept') return 'applied';
  if (state === 'pending' && action === 'discard') return 'discarded';
  if (state === 'discarded' && action === 'undo') return 'pending';
  return null;
}

export const isPaid = (card: Card): boolean => card.paid || card.cost !== null;

/** Applies a server answer to a card. The server may refuse an accept (`error`). */
export function withCardResult(card: Card, result: CardResult): Card {
  return { ...card, state: result.state, reason: result.reason };
}

/** A failed accept/discard call: the card cannot apply, with the reason if the server gave one. */
export function withCardFailure(card: Card, reason: string | null): Card {
  return { ...card, state: 'error', reason };
}

export function replaceCard(messages: Message[], messageId: string, next: Card): Message[] {
  return messages.map((m) =>
    m.id === messageId
      ? { ...m, cards: m.cards.map((c) => (c.index === next.index ? next : c)) }
      : m,
  );
}

/** A card is "pending" for the badge/proposal count only while nobody decided it. */
export const pendingCards = (messages: Message[]): number =>
  messages.reduce((n, m) => n + m.cards.filter((c) => c.state === 'pending').length, 0);

// ---------------------------------------------------------------------------------------------
// Key `A` (ADR-025 §1): toggles the panel everywhere, except in editable fields or with modifiers
// ---------------------------------------------------------------------------------------------

export interface KeyLike {
  key: string;
  ctrlKey: boolean;
  metaKey: boolean;
  altKey: boolean;
  shiftKey: boolean;
  repeat?: boolean;
  isComposing?: boolean;
  defaultPrevented?: boolean;
  target?: unknown;
}

interface TargetLike {
  tagName?: string;
  isContentEditable?: boolean;
  getAttribute?: (name: string) => string | null;
  closest?: (selector: string) => unknown;
}

export function isEditableTarget(target: unknown): boolean {
  if (!isObject(target)) return false;
  const el = target as TargetLike;
  const tag = typeof el.tagName === 'string' ? el.tagName.toUpperCase() : '';
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  if (el.isContentEditable === true) return true;
  const role = el.getAttribute?.('role');
  if (role === 'textbox' || role === 'combobox' || role === 'searchbox') return true;
  const editable = el.getAttribute?.('contenteditable');
  return editable === '' || editable === 'true';
}

/** True when this key press must toggle the assistant panel. */
export function shouldToggleOnKey(event: KeyLike): boolean {
  if (event.key.toLowerCase() !== 'a') return false;
  if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return false;
  if (event.repeat || event.isComposing || event.defaultPrevented) return false;
  return !isEditableTarget(event.target);
}

/** ⌘↵ / Ctrl↵ sends from the input. */
export const isSendShortcut = (e: {
  key: string;
  metaKey: boolean;
  ctrlKey: boolean;
  isComposing?: boolean;
}): boolean => e.key === 'Enter' && (e.metaKey || e.ctrlKey) && !e.isComposing;

// ---------------------------------------------------------------------------------------------
// Thinking indicator helpers
// ---------------------------------------------------------------------------------------------

export interface ThinkingStep {
  id: string;
  text: string;
  state: 'done' | 'active';
}

/** Seconds after which the "usually takes 10–30 s" note appears. */
export const SLOW_AFTER_S = 20;

/** Adds a step: the previous active one becomes done; a repeated id only updates its text. */
export function addStep(steps: ThinkingStep[], id: string, text: string): ThinkingStep[] {
  if (steps.some((s) => s.id === id)) {
    return steps.map((s) => (s.id === id ? { ...s, text } : s));
  }
  return [...steps.map((s) => ({ ...s, state: 'done' as const })), { id, text, state: 'active' }];
}

// ---------------------------------------------------------------------------------------------
// Chat: mentions and the last turn (retry / edit)
// ---------------------------------------------------------------------------------------------

/** What `@` can attach (`MentionIn.kind`). The server resolves each chip; the label is ours only. */
export const MENTION_KINDS = [
  'shot',
  'part',
  'site',
  'permit',
  'person',
  'reference',
  'voice_block',
  'gear',
] as const;
export type MentionKind = (typeof MENTION_KINDS)[number];
export const MAX_MENTIONS = 10;
/** `MentionIn.ref` is 1..80 characters. */
export const MAX_MENTION_REF = 80;

export interface Mention {
  kind: MentionKind;
  ref: string;
  /** What the chip says; never sent. */
  label: string;
}

/** The wire shape of a chip: kind and reference only. */
export const mentionBody = (m: Mention): { kind: MentionKind; ref: string } => ({
  kind: m.kind,
  ref: m.ref,
});

export interface LastTurn {
  /** Index of the user message that opened the turn. */
  userIndex: number;
  userText: string;
  /** The answer, or null when the turn has none (it is still being read). */
  answer: Message | null;
}

/**
 * The last turn of a thread, for retry and edit: the last user message and the answer after it.
 * Null when there is no user message. A local message (`local-…`) has no server row yet, so it
 * cannot be superseded.
 */
export function lastTurn(thread: Message[]): LastTurn | null {
  for (let i = thread.length - 1; i >= 0; i -= 1) {
    const m = thread[i] as Message;
    if (m.role !== 'user') continue;
    if (m.id.startsWith('local-') || m.unsent) return null;
    const next = thread[i + 1];
    return { userIndex: i, userText: m.text, answer: next?.role === 'assistant' ? next : null };
  }
  return null;
}

/** The chips to resend with the last turn (retry, or edit without new chips): the ones the server
 * stored with that user message. None for a message made before the server kept them. */
export function mentionsOfTurn(turn: LastTurn | null, thread: Message[]): Mention[] {
  if (!turn) return [];
  return thread[turn.userIndex]?.mentions ?? [];
}

/** An applied proposal cannot be taken back, so the server refuses to supersede that turn. */
export function turnHasApplied(turn: LastTurn | null, thread: Message[]): boolean {
  if (!turn) return false;
  return thread.slice(turn.userIndex).some((m) => m.cards.some((c) => c.state === 'applied'));
}
