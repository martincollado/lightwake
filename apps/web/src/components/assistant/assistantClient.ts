// SPDX-License-Identifier: AGPL-3.0-or-later
// Client of the assistant contract (ADR-025). It talks to the same-origin proxy (`/api/v1/*`) and
// NEVER throws: a payload that does not validate or a route that does not exist becomes the `off`
// state or an error code. The UI maps codes through the catalogue, so this file has no user text.
//
//   GET  /v1/assistant/status?screen=&project=
//   GET  /v1/projects/{ref}/assistant/{specialist}/findings?locale=
//   GET  /v1/projects/{ref}/assistant/{specialist}/thread?thread_id=
//   GET|POST /v1/projects/{ref}/assistant/{specialist}/threads
//   PATCH|DELETE /v1/projects/{ref}/assistant/{specialist}/threads/{id}
//   POST /v1/projects/{ref}/assistant/{specialist}/turns/{turn_id}/cancel
//   POST /v1/projects/{ref}/assistant/{specialist}/messages        (NDJSON or JSON)
//   POST /v1/projects/{ref}/assistant/{specialist}/cards/{message_id}/{index}/accept|discard
//   POST|DELETE /v1/assistant/messages/{id}/feedback                (the thumbs on an answer)
//   GET  /v1/assistant/quality                                      (Settings: traces and thumbs)
import { errorFromResponse } from '../../lib/api.ts';
import { readNdjson } from '../../lib/ndjson.ts';
import {
  type AssistantErrorCode,
  type CardResult,
  type EntityRef,
  errorCodeOf,
  type Feedback,
  type Finding,
  type LiveTool,
  type MentionKind,
  type Message,
  offStatus,
  parseCardResult,
  parseFeedback,
  parseFindings,
  parseMessage,
  parseStatus,
  parseStreamEvent,
  parseThread,
  parseThreadList,
  parseThreadSummary,
  type Screen,
  type Specialist,
  type StatusPayload,
  specialistForScreen,
  type ThreadPayload,
  type ThreadSummary,
  type UnsentReason,
} from './assistantModel.ts';
import { parseQuality, type Quality } from './quality.ts';

export const NDJSON_TYPE = 'application/x-ndjson';

/** What the panel sends with every message (ADR-025 §7). Data, never instructions. */
export interface MessageContext {
  screen: Screen;
  /** Single entities only (`{kind, code}` or `{kind, name}`): the backend takes scalars. */
  selection: EntityRef[];
  hover?: EntityRef;
}

/** The exact fields of `MessageIn` (the backend forbids any other). Optional ones are left out when unset. */
export interface SendBody {
  text: string;
  context: MessageContext;
  locale: string;
  thread_id?: string;
  replace_last?: boolean;
  mentions?: { kind: MentionKind; ref: string }[];
}

export type SendResult =
  | { ok: true; message: Message }
  | {
      ok: false;
      code: AssistantErrorCode;
      /** The connection broke midway: the server may have saved the reply, so re-read the thread. */
      reload: boolean;
      /** With `blocked`: a coarse why (a key or a token), never the pattern. */
      reason?: UnsentReason | null;
    };

/** The answer to a rating: the saved thumbs (null after taking it back), or why it did not save. */
export type RateResult =
  | { ok: true; feedback: Feedback | null }
  | { ok: false; code: 'network' | 'forbidden' | 'notFound' | 'server' };

export interface SendHandlers {
  onStep?: (id: string, text: string) => void;
  /** Only complete sentences that already passed the verdict filter (ADR-025 §6). */
  onText?: (delta: string) => void;
  onHeartbeat?: () => void;
  /** First event of a turn: the id Stop needs and the thread a new chat just created. */
  onTurn?: (turnId: string, threadId: string | null) => void;
  onTool?: (tool: LiveTool) => void;
  signal?: AbortSignal;
}

/** Everything `@` can offer, as plain lists. A source that fails is an empty list. */
export interface MentionSources {
  shots: { code: string; what: string | null }[];
  parts: { order: number; name: string }[];
  sites: { name: string }[];
  permits: { entity: string }[];
  voiceBlocks: { code: string; text: string }[];
  people: { name: string; role: string | null }[];
  references: { id: string; title: string }[];
  gear: { id: string; name: string }[];
}

export const EMPTY_MENTION_SOURCES: MentionSources = {
  shots: [],
  parts: [],
  sites: [],
  permits: [],
  voiceBlocks: [],
  people: [],
  references: [],
  gear: [],
};

export type ThreadFailure = 'busy' | 'notFound' | 'forbidden' | 'network' | 'server';
export type ThreadAction = { ok: true } | { ok: false; code: ThreadFailure };

export interface AssistantClient {
  status(screen: Screen, project: string | null, signal?: AbortSignal): Promise<StatusPayload>;
  findings(
    project: string,
    specialist: Specialist,
    locale: string,
    signal?: AbortSignal,
  ): Promise<Finding[] | null>;
  thread(
    project: string,
    specialist: Specialist,
    signal?: AbortSignal,
    threadId?: string | null,
  ): Promise<ThreadPayload | null>;
  threads(project: string, specialist: Specialist, locale: string): Promise<ThreadSummary[] | null>;
  createThread(
    project: string,
    specialist: Specialist,
    locale: string,
  ): Promise<ThreadSummary | null>;
  renameThread(
    project: string,
    specialist: Specialist,
    threadId: string,
    title: string,
    locale: string,
  ): Promise<{ ok: true; thread: ThreadSummary } | { ok: false; code: ThreadFailure }>;
  deleteThread(project: string, specialist: Specialist, threadId: string): Promise<ThreadAction>;
  /** Stops a live turn. False when it was already over, and on any failure. */
  cancelTurn(project: string, specialist: Specialist, turnId: string): Promise<boolean>;
  mentionSources(project: string): Promise<MentionSources>;
  send(
    project: string,
    specialist: Specialist,
    body: SendBody,
    handlers?: SendHandlers,
  ): Promise<SendResult>;
  decideCard(
    project: string,
    specialist: Specialist,
    messageId: string,
    index: number,
    action: 'accept' | 'discard',
  ): Promise<
    { ok: true; result: CardResult } | { ok: false; reason: string | null; status: number }
  >;
  /** Thumbs up (1) or down (0) on one of the caller's answers, with an optional note. Idempotent. */
  rate(
    messageId: string,
    score: 0 | 1,
    comment: string | null,
    locale: string,
  ): Promise<RateResult>;
  /** Takes the thumbs back. Idempotent. */
  unrate(messageId: string, locale: string): Promise<RateResult>;
  /** Settings: the state of the traces and the thumbs of the last 7 days. Null when unreadable. */
  quality(signal?: AbortSignal): Promise<Quality | null>;
}

const seg = encodeURIComponent;

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

export const isNdjson = (response: Response): boolean =>
  (response.headers.get('content-type') ?? '').toLowerCase().includes(NDJSON_TYPE);

const rows = (v: unknown): Record<string, unknown>[] =>
  Array.isArray(v)
    ? v.filter((r): r is Record<string, unknown> => typeof r === 'object' && r !== null)
    : [];
const nonEmpty = (v: unknown): string | null =>
  typeof v === 'string' && v.trim() !== '' ? v : null;
/** Bounds every list: a huge project must not make a huge menu. */
const LIMIT = 400;

/**
 * Reshapes the project document, the people, the references and the gear into what `@` offers.
 * Anything that does not look right is skipped, never thrown.
 */
export function parseMentionSources(
  doc: unknown,
  people: unknown,
  references: unknown,
  gear: unknown,
): MentionSources {
  const d = typeof doc === 'object' && doc !== null ? (doc as Record<string, unknown>) : {};
  const out: MentionSources = structuredClone(EMPTY_MENTION_SOURCES);
  for (const r of rows(d.shots).slice(0, LIMIT)) {
    const code = nonEmpty(r.code);
    if (code) out.shots.push({ code, what: nonEmpty(r.what) });
  }
  for (const r of rows(d.parts).slice(0, LIMIT)) {
    const name = nonEmpty(r.name);
    if (name && typeof r.order === 'number') out.parts.push({ order: r.order, name });
  }
  for (const r of rows(d.locations).slice(0, LIMIT)) {
    const name = nonEmpty(r.name);
    if (name) out.sites.push({ name });
  }
  for (const r of rows(d.permits).slice(0, LIMIT)) {
    const entity = nonEmpty(r.entity);
    if (entity) out.permits.push({ entity });
  }
  for (const r of rows(d.voice_blocks).slice(0, LIMIT)) {
    const code = nonEmpty(r.code);
    if (code) out.voiceBlocks.push({ code, text: nonEmpty(r.text) ?? '' });
  }
  for (const r of rows(people).slice(0, LIMIT)) {
    const name = nonEmpty(r.name);
    if (name) out.people.push({ name, role: nonEmpty(r.role) });
  }
  for (const r of rows(references).slice(0, LIMIT)) {
    const id = nonEmpty(r.id);
    const title = nonEmpty(r.title);
    if (id && title) out.references.push({ id, title });
  }
  for (const r of rows(gear).slice(0, LIMIT)) {
    const id = nonEmpty(r.id);
    const name = nonEmpty(r.name);
    if (id && name) out.gear.push({ id, name });
  }
  return out;
}

export function createAssistantClient(
  options: { base?: string; fetch?: typeof fetch } = {},
): AssistantClient {
  const base = options.base ?? '/api';
  const doFetch = options.fetch ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const projectBase = (project: string, specialist: Specialist) =>
    `${base}/v1/projects/${seg(project)}/assistant/${seg(specialist)}`;

  /** A failed answer to code: problem+json `code` first, then the HTTP status. */
  async function failure(response: Response): Promise<AssistantErrorCode> {
    const problem = await errorFromResponse(response);
    return errorCodeOf(problem.code, problem.status);
  }

  async function status(screen: Screen, project: string | null, signal?: AbortSignal) {
    const fallback = specialistForScreen(screen);
    try {
      const params = new URLSearchParams({ screen });
      if (project) params.set('project', project);
      const response = await doFetch(`${base}/v1/assistant/status?${params.toString()}`, {
        headers: { accept: 'application/json' },
        cache: 'no-store',
        signal,
      });
      if (!response.ok) return offStatus(fallback);
      return parseStatus(await readJson(response), fallback) ?? offStatus(fallback);
    } catch {
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      return offStatus(fallback);
    }
  }

  async function getList<T>(
    url: string,
    parse: (raw: unknown) => T | null,
    signal?: AbortSignal,
  ): Promise<T | null> {
    try {
      const response = await doFetch(url, {
        headers: { accept: 'application/json' },
        cache: 'no-store',
        signal,
      });
      if (!response.ok) return null;
      return parse(await readJson(response));
    } catch {
      if (signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      return null;
    }
  }

  async function readStream(
    body: ReadableStream<Uint8Array>,
    handlers: SendHandlers,
  ): Promise<SendResult> {
    const box: { result: SendResult | null } = { result: null };
    const end = await readNdjson(
      body,
      (raw) => {
        if (box.result) return;
        const event = parseStreamEvent(raw);
        if (!event) {
          // A `final` (or `stopped`) that does not validate is an unreadable reply, not a silent cut.
          const kind =
            typeof raw === 'object' && raw !== null ? (raw as { event?: unknown }).event : null;
          if (kind === 'final' || kind === 'stopped') {
            box.result = { ok: false, code: 'unreadable', reload: true };
          }
          return;
        }
        if (event.type === 'turn') handlers.onTurn?.(event.turnId, event.threadId);
        else if (event.type === 'step') handlers.onStep?.(event.id, event.text);
        else if (event.type === 'tool') handlers.onTool?.(event.tool);
        else if (event.type === 'text') handlers.onText?.(event.delta);
        else if (event.type === 'heartbeat') handlers.onHeartbeat?.();
        else if (event.type === 'final' || event.type === 'stopped') {
          box.result = { ok: true, message: event.message };
        } else {
          box.result = {
            ok: false,
            code: errorCodeOf(event.code),
            reload: true,
            ...(event.reason ? { reason: event.reason } : {}),
          };
        }
      },
      handlers.signal,
    );
    if (end === 'aborted') throw new DOMException('Aborted', 'AbortError');
    // A stream that just stopped, with no `final` and no `error`, was cut.
    return box.result ?? { ok: false, code: 'cut', reload: true };
  }

  async function send(
    project: string,
    specialist: Specialist,
    body: SendBody,
    handlers: SendHandlers = {},
  ): Promise<SendResult> {
    try {
      const response = await doFetch(`${projectBase(project, specialist)}/messages`, {
        method: 'POST',
        headers: {
          'content-type': 'application/json',
          accept: `${NDJSON_TYPE}, application/json;q=0.9`,
        },
        body: JSON.stringify(body),
        signal: handlers.signal,
      });
      if (!response.ok) return { ok: false, code: await failure(response), reload: false };
      if (response.body && isNdjson(response)) return await readStream(response.body, handlers);
      // JSON fallback: the body is the final message itself.
      const message = parseMessage(await readJson(response));
      if (!message) return { ok: false, code: 'unreadable', reload: true };
      return { ok: true, message };
    } catch {
      if (handlers.signal?.aborted) throw new DOMException('Aborted', 'AbortError');
      return { ok: false, code: 'network', reload: false };
    }
  }

  /** A thread call that failed, as a code the panel translates. 409 on a thread is "a turn is live". */
  async function threadFailure(response: Response): Promise<ThreadFailure> {
    const problem = await errorFromResponse(response);
    if (problem.status === 409) return 'busy';
    if (problem.status === 404) return 'notFound';
    if (problem.status === 403) return 'forbidden';
    return 'server';
  }

  async function createThread(project: string, specialist: Specialist, locale: string) {
    try {
      const response = await doFetch(
        `${projectBase(project, specialist)}/threads?locale=${seg(locale)}`,
        { method: 'POST', headers: { accept: 'application/json' } },
      );
      if (!response.ok) return null;
      return parseThreadSummary(await readJson(response));
    } catch {
      return null;
    }
  }

  async function renameThread(
    project: string,
    specialist: Specialist,
    threadId: string,
    title: string,
    locale: string,
  ) {
    try {
      const response = await doFetch(
        `${projectBase(project, specialist)}/threads/${seg(threadId)}?locale=${seg(locale)}`,
        {
          method: 'PATCH',
          headers: { accept: 'application/json', 'content-type': 'application/json' },
          body: JSON.stringify({ title }),
        },
      );
      if (!response.ok) return { ok: false as const, code: await threadFailure(response) };
      const thread = parseThreadSummary(await readJson(response));
      return thread
        ? { ok: true as const, thread }
        : { ok: false as const, code: 'server' as ThreadFailure };
    } catch {
      return { ok: false as const, code: 'network' as ThreadFailure };
    }
  }

  async function deleteThread(
    project: string,
    specialist: Specialist,
    threadId: string,
  ): Promise<ThreadAction> {
    try {
      const response = await doFetch(
        `${projectBase(project, specialist)}/threads/${seg(threadId)}`,
        {
          method: 'DELETE',
          headers: { accept: 'application/json' },
        },
      );
      if (!response.ok) return { ok: false, code: await threadFailure(response) };
      return { ok: true };
    } catch {
      return { ok: false, code: 'network' };
    }
  }

  async function cancelTurn(project: string, specialist: Specialist, turnId: string) {
    try {
      const response = await doFetch(
        `${projectBase(project, specialist)}/turns/${seg(turnId)}/cancel`,
        { method: 'POST', headers: { accept: 'application/json' } },
      );
      if (!response.ok) return false;
      const body = await readJson(response);
      return (
        typeof body === 'object' &&
        body !== null &&
        (body as { stopped?: unknown }).stopped === true
      );
    } catch {
      return false;
    }
  }

  /** The lists `@` offers. Each source is independent: one that fails is just an empty list. */
  async function mentionSources(project: string): Promise<MentionSources> {
    const get = async (path: string): Promise<unknown> => {
      try {
        const response = await doFetch(`${base}${path}`, {
          headers: { accept: 'application/json' },
          cache: 'no-store',
        });
        return response.ok ? await readJson(response) : null;
      } catch {
        return null;
      }
    };
    const [doc, people, references, gear] = await Promise.all([
      get(`/v1/projects/${seg(project)}`),
      get(`/v1/projects/${seg(project)}/people`),
      get('/v1/references'),
      get('/v1/gear'),
    ]);
    return parseMentionSources(doc, people, references, gear);
  }

  async function decideCard(
    project: string,
    specialist: Specialist,
    messageId: string,
    index: number,
    action: 'accept' | 'discard',
  ) {
    try {
      const response = await doFetch(
        `${projectBase(project, specialist)}/cards/${seg(messageId)}/${index}/${action}`,
        { method: 'POST', headers: { accept: 'application/json' } },
      );
      if (!response.ok) {
        const problem = await errorFromResponse(response);
        // The code, never `title`: that is server prose in English. The UI maps codes.
        return { ok: false as const, reason: problem.code, status: problem.status };
      }
      const parsed = response.status === 204 ? null : parseCardResult(await readJson(response));
      // An empty or unparseable 2xx still means the action happened.
      return {
        ok: true as const,
        result: parsed ?? {
          state: action === 'accept' ? ('applied' as const) : ('discarded' as const),
          reason: null,
        },
      };
    } catch {
      return { ok: false as const, reason: null, status: 0 };
    }
  }

  async function rateCall(
    messageId: string,
    init: RequestInit,
    locale: string,
  ): Promise<RateResult> {
    try {
      const response = await doFetch(
        `${base}/v1/assistant/messages/${seg(messageId)}/feedback?locale=${seg(locale)}`,
        { ...init, headers: { accept: 'application/json', ...init.headers } },
      );
      if (!response.ok) {
        const problem = await errorFromResponse(response);
        const code =
          problem.status === 404 ? 'notFound' : problem.status === 403 ? 'forbidden' : 'server';
        return { ok: false, code };
      }
      const message = (await readJson(response)) as { feedback?: unknown } | null;
      return { ok: true, feedback: parseFeedback(message?.feedback) };
    } catch {
      return { ok: false, code: 'network' };
    }
  }

  const rate = (messageId: string, score: 0 | 1, comment: string | null, locale: string) =>
    rateCall(
      messageId,
      {
        method: 'POST',
        headers: { 'content-type': 'application/json' },
        body: JSON.stringify(comment ? { score, comment } : { score }),
      },
      locale,
    );

  const unrate = (messageId: string, locale: string) =>
    rateCall(messageId, { method: 'DELETE' }, locale);

  const quality = (signal?: AbortSignal) =>
    getList(`${base}/v1/assistant/quality`, parseQuality, signal);

  return {
    status,
    findings: (project, specialist, locale, signal) =>
      getList(
        `${projectBase(project, specialist)}/findings?locale=${seg(locale)}`,
        parseFindings,
        signal,
      ),
    thread: (project, specialist, signal, threadId) =>
      getList(
        `${projectBase(project, specialist)}/thread${threadId ? `?thread_id=${seg(threadId)}` : ''}`,
        parseThread,
        signal,
      ),
    threads: (project, specialist, locale) =>
      getList(`${projectBase(project, specialist)}/threads?locale=${seg(locale)}`, parseThreadList),
    createThread,
    renameThread,
    deleteThread,
    cancelTurn,
    mentionSources,
    send,
    decideCard,
    rate,
    unrate,
    quality,
  };
}
