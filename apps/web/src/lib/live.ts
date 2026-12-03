// SPDX-License-Identifier: AGPL-3.0-or-later
// The live socket of one project (ADR-038 §3): presence, data events and reconnection.
// One socket per page: `liveFor(slug)` returns the same client to every island, which share it
// through retain/release. Pure TypeScript over an injectable WebSocket so node:test can drive it.
import { browserApi } from './api.ts';
import type { ProjectChanges } from './collab.ts';
import { type LiveArea, pickRefreshers } from './liveMap.ts';
import { type Clock, createThrottle, realClock } from './liveThrottle.ts';

/** What a live agent says it is doing (ADR-052). Plain text from the wire, never HTML. */
export interface AgentActivity {
  status: 'working' | 'idle';
  tool: string;
  label: string;
  /** Node ids (at most 20). */
  targets: string[];
}

export interface PeerState {
  /** Only an agent has one (ADR-052). */
  activity?: AgentActivity | null;
  cursor?: { x: number; y: number } | null;
  selection?: string[];
  viewport?: { x: number; y: number; zoom: number } | null;
  /** The sheet (and the field of it) this person is typing in. */
  editing?: { kind: string; id: string; field?: string } | null;
  /** The screen of the project they are on (a `NavKey`). */
  page?: string | null;
  /** Order of the part of the board their view is on. */
  part?: number | null;
  /** A node they are dragging right now (absolute flow coordinates and where it came from). */
  moving?: {
    id: string;
    x: number;
    y: number;
    fromX: number;
    fromY: number;
    label?: string;
  } | null;
}

export interface LivePeer {
  /** One socket (two tabs of one person are two peers). */
  peer: string;
  user: string;
  member: string | null;
  name: string;
  image: string | null;
  /** Index 0..7 into the person colours (`--presence-1` … `--presence-8`), chosen by the server. */
  color: number;
  state: PeerState;
  /** `agent` for Claude and the like (ADR-052); an old peer without `kind` is a person. */
  kind: 'person' | 'agent';
  /** The client behind an agent (`{kind: 'mcp', client: 'Claude'}`); null for people. */
  agent: { kind: string; client: string } | null;
  /** The person an agent acts for; its colour is theirs. Null for people. */
  onBehalfOf: { user: string; member: string | null; name: string } | null;
  /** Local clock (ms) of the last beacon with an `activity`; null before one arrives. */
  activityAt: number | null;
}

export interface LiveEvent {
  id: string;
  kind: string;
  /** Rows that changed; null: ask again for the whole kind. */
  ids: string[] | null;
  by: string | null;
  via: string | null;
  /** The agent that caused it (ADR-052), when one did. */
  agent: { peer: string; name: string } | null;
}

export type LiveStatus = 'idle' | 'connecting' | 'open' | 'reconnecting' | 'denied';

export interface LiveSnapshot {
  status: LiveStatus;
  you: LivePeer | null;
  /** The others (never `you`). */
  peers: readonly LivePeer[];
  /** Reconnection attempt in progress (1 for the first retry), 0 while connected. */
  attempt: number;
  /** When the socket was lost after having worked (ms clock), null while connected. */
  offlineSince: number | null;
  /** When the socket came back after a loss (ms clock), null if it never went away. */
  reconnectedAt: number | null;
  /** The server refused or dropped the person AFTER the socket had worked (access removed). */
  deniedAfterOpen: boolean;
  /** Whose view this page follows (canvas), or null: a person's `user`, or an agent's `peer` id (`followKey`). */
  following: string | null;
  /**
   * What other people changed while this socket was down (the count in «RECONECTADO · 3 CAMBIOS
   * NUEVOS»), once the server has said so. Null until it answers, when it could not, or while
   * connected without a loss.
   */
  missed: ProjectChanges | null;
}

export const initialSnapshot = (): LiveSnapshot => ({
  status: 'idle',
  you: null,
  peers: [],
  attempt: 0,
  offlineSince: null,
  reconnectedAt: null,
  deniedAfterOpen: false,
  following: null,
  missed: null,
});

/** Closes the browser must not retry: not signed in, may not see it, or no such project. */
export const TERMINAL_CODES: readonly number[] = [4401, 4403, 4404];
export const PRESENCE_INTERVAL_MS = 100;
const BACKOFF_MS = [500, 1000, 2000, 4000, 8000, 15000];

export interface SocketLike {
  readyState: number;
  onopen: ((ev: unknown) => void) | null;
  onmessage: ((ev: { data: unknown }) => void) | null;
  onclose: ((ev: { code: number }) => void) | null;
  onerror: ((ev: unknown) => void) | null;
  send(data: string): void;
  close(code?: number): void;
}
export type SocketFactory = (url: string) => SocketLike;

/** Why the handlers of `onResync` run: a socket that came back, or the server saying «you fell behind». */
export type ResyncReason = 'reconnect' | 'server';
/** Asks the server what others changed since an ISO time (server clock). */
export type ChangesFetcher = (since: string) => Promise<ProjectChanges>;

export interface LiveOptions {
  url: string;
  socket?: SocketFactory;
  clock?: Clock;
  random?: () => number;
  /** Without it a reconnection just says «something may have changed» (the old behaviour). */
  fetchChanges?: ChangesFetcher;
}

type Handler<T> = (value: T) => void;

export class LiveClient {
  private snapshot: LiveSnapshot = initialSnapshot();
  /** Everything this person has told the others, kept across reconnections (the server forgets it). */
  private ownState: PeerState = {};
  private listeners = new Set<() => void>();
  private eventHandlers = new Set<Handler<LiveEvent>>();
  private resyncHandlers = new Set<(reason: ResyncReason) => void>();
  private missedHandlers = new Set<Handler<ProjectChanges | null>>();
  private refreshers = new Set<{ areas: readonly LiveArea[]; run: () => Promise<void> | void }>();
  private socket: SocketLike | null = null;
  private refs = 0;
  private attempt = 0;
  private everOpened = false;
  private retryTimer: unknown = null;
  private watchdog: unknown = null;
  private heartbeatMs = 25_000;
  /** Server clock minus ours, from the last `t` the server sent (hello, ping). */
  private serverOffset: number | null = null;
  /** The server time of the last frame that arrived, ms. */
  private lastSeen: number | null = null;
  /** Where the current gap began (the first loss, kept over failed retries) until a summary lands. */
  private gapSince: number | null = null;
  private gapRun = 0;
  private lastByKind = new Map<string, { by: string | null; at: number }>();
  private closeTimer: unknown = null;
  private readonly clock: Clock;
  private readonly make: SocketFactory;
  private readonly random: () => number;
  private readonly presence;

  private readonly options: LiveOptions;

  constructor(options: LiveOptions) {
    this.options = options;
    this.clock = options.clock ?? realClock;
    this.random = options.random ?? Math.random;
    this.make = options.socket ?? ((url) => new WebSocket(url) as unknown as SocketLike);
    this.presence = createThrottle<PeerState>(
      (patch) => this.sendRaw({ type: 'presence', ...patch }),
      PRESENCE_INTERVAL_MS,
      this.clock,
    );
  }

  // ── useSyncExternalStore ─────────────────────────────────────────────────

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  getSnapshot = (): LiveSnapshot => this.snapshot;

  private set(next: Partial<LiveSnapshot>) {
    this.snapshot = { ...this.snapshot, ...next };
    for (const l of this.listeners) l();
  }

  /** Data events of other people, the MCP, the worker… and also your own (see `by`). */
  onEvent(handler: Handler<LiveEvent>): () => void {
    this.eventHandlers.add(handler);
    return () => this.eventHandlers.delete(handler);
  }

  /**
   * Who last changed any of `kinds` (a user id, or null when unknown), ignoring yourself: the name
   * in «X cambió esta ficha mientras la editabas».
   */
  lastChangedBy(kinds: readonly string[]): string | null {
    let best: { by: string | null; at: number } | null = null;
    for (const kind of kinds) {
      const seen = this.lastByKind.get(kind);
      if (seen && (!best || seen.at >= best.at)) best = seen;
    }
    return best?.by ?? null;
  }

  /** Called after a reconnection: events may have been missed, so refetch what you show. */
  onResync(handler: (reason: ResyncReason) => void): () => void {
    this.resyncHandlers.add(handler);
    return () => this.resyncHandlers.delete(handler);
  }

  /**
   * After a reconnection, once the server has said what OTHER people changed in the gap (count,
   * kinds, who); null when it could not (no clock, an error): the page then assumes anything may
   * have changed. Not called when the socket never went away.
   */
  onMissed(handler: Handler<ProjectChanges | null>): () => void {
    this.missedHandlers.add(handler);
    return () => this.missedHandlers.delete(handler);
  }

  /**
   * An island that holds data and can fetch it again says so: the pill's «Actualizar» then refetches
   * in place instead of reloading the page. `areas` are the kinds of change it shows (`liveMap.ts`).
   */
  registerRefresher(areas: readonly LiveArea[], run: () => Promise<void> | void): () => void {
    const entry = { areas, run };
    this.refreshers.add(entry);
    return () => this.refreshers.delete(entry);
  }

  /**
   * Refetches in place what `kinds` touched. False means nothing could do it (a page that is only
   * server-rendered, or a kind no island shows) or an island failed: the caller reloads.
   */
  async refreshInPlace(kinds: readonly string[], everything = false): Promise<boolean> {
    const all = [...this.refreshers];
    const picked = pickRefreshers(kinds, all);
    if (!picked) return false;
    // `everything`: events may have been missed, so every island asks again, not only those named
    if (everything) picked.splice(0, picked.length, ...all);
    try {
      await Promise.all(picked.map((r) => r.run()));
      return true;
    } catch {
      return false;
    }
  }

  // ── lifecycle ────────────────────────────────────────────────────────────

  /** Opens the socket for the first holder; the last `release` closes it. */
  retain(): () => void {
    this.refs += 1;
    if (this.closeTimer !== null) {
      this.clock.clearTimeout(this.closeTimer);
      this.closeTimer = null;
    }
    if (this.refs === 1 && this.snapshot.status !== 'denied') this.connect();
    let released = false;
    return () => {
      if (released) return;
      released = true;
      this.refs -= 1;
      // a page swaps islands: wait a beat before closing so the socket survives the handover
      if (this.refs === 0) this.closeTimer = this.clock.setTimeout(() => this.shutdown(), 1000);
    };
  }

  private connect() {
    if (this.socket) return;
    this.set({ status: this.everOpened ? 'reconnecting' : 'connecting' });
    let socket: SocketLike;
    try {
      socket = this.make(this.options.url);
    } catch {
      this.scheduleRetry();
      return;
    }
    this.socket = socket;
    socket.onopen = () => {
      this.armWatchdog();
    };
    socket.onmessage = (ev) => {
      this.armWatchdog();
      if (typeof ev.data === 'string') this.handle(ev.data);
    };
    socket.onclose = (ev) => {
      if (this.socket !== socket) return;
      this.dropSocket();
      if (TERMINAL_CODES.includes(ev.code)) {
        this.set({
          status: 'denied',
          you: null,
          peers: [],
          deniedAfterOpen: this.everOpened,
          following: null,
        });
        return;
      }
      if (this.refs > 0) this.scheduleRetry();
    };
    socket.onerror = () => {
      // `onclose` follows and decides
    };
  }

  private dropSocket() {
    if (this.watchdog !== null) this.clock.clearTimeout(this.watchdog);
    this.watchdog = null;
    this.presence.cancel();
    this.socket = null;
    // the gap starts at the last frame we saw, and a failed retry does not move it
    if (this.everOpened && this.gapSince === null) this.gapSince = this.lastSeen;
    this.gapRun += 1; // a summary still on its way belongs to a connection that is gone
    // «reconnecting» (and its hint) only after the socket worked once: where the upgrade can never
    // succeed (a stack without the proxy) the page just stays quiet in «connecting»
    if (this.snapshot.status !== 'denied')
      this.set({
        status: this.everOpened ? 'reconnecting' : 'connecting',
        peers: [],
        offlineSince: this.everOpened ? (this.snapshot.offlineSince ?? this.clock.now()) : null,
        missed: null,
      });
  }

  private scheduleRetry() {
    if (this.retryTimer !== null) return;
    const base = BACKOFF_MS[Math.min(this.attempt, BACKOFF_MS.length - 1)] ?? 15000;
    this.attempt += 1;
    if (this.everOpened) this.set({ attempt: this.attempt });
    const jitter = 0.5 + this.random() * 0.5;
    this.retryTimer = this.clock.setTimeout(
      () => {
        this.retryTimer = null;
        if (this.refs > 0) this.connect();
      },
      Math.round(base * jitter),
    );
  }

  /** No frame (the server pings every heartbeat) for 2.5 heartbeats: the connection is dead. */
  private armWatchdog() {
    if (this.watchdog !== null) this.clock.clearTimeout(this.watchdog);
    this.watchdog = this.clock.setTimeout(() => this.socket?.close(), this.heartbeatMs * 2.5);
  }

  private shutdown() {
    this.closeTimer = null;
    if (this.retryTimer !== null) this.clock.clearTimeout(this.retryTimer);
    this.retryTimer = null;
    const socket = this.socket;
    this.socket = null;
    this.presence.cancel();
    if (this.watchdog !== null) this.clock.clearTimeout(this.watchdog);
    this.watchdog = null;
    socket?.close(1000);
    this.set({
      ...initialSnapshot(),
      status: this.snapshot.status === 'denied' ? 'denied' : 'idle',
      deniedAfterOpen: this.snapshot.deniedAfterOpen,
    });
    this.everOpened = false;
    this.attempt = 0;
    this.ownState = {};
    this.serverOffset = null;
    this.lastSeen = null;
    this.gapSince = null;
    this.gapRun += 1;
  }

  // ── protocol ─────────────────────────────────────────────────────────────

  private handle(text: string) {
    let msg: Record<string, unknown>;
    try {
      msg = JSON.parse(text) as Record<string, unknown>;
    } catch {
      return;
    }
    // `since` of a reconnection is the last server time we saw: taken BEFORE this frame moves it
    const sinceThen = this.gapSince ?? this.lastSeen;
    if ((msg.type === 'hello' || msg.type === 'ping') && Number.isFinite(Number(msg.t))) {
      this.serverOffset = Number(msg.t) - this.clock.now();
    }
    if (this.serverOffset !== null) this.lastSeen = this.clock.now() + this.serverOffset;
    switch (msg.type) {
      case 'hello': {
        const first = !this.everOpened;
        this.everOpened = true;
        this.attempt = 0;
        const hb = Number(msg.heartbeat_s);
        if (Number.isFinite(hb) && hb > 0) this.heartbeatMs = hb * 1000;
        this.armWatchdog();
        const now = this.clock.now();
        const you = asPeer(msg.you, now);
        const peers = (Array.isArray(msg.peers) ? msg.peers : [])
          .map((raw) => asPeer(raw, now))
          .filter((p): p is LivePeer => p !== null);
        // a new socket is a new peer with an empty state: say again what we were doing, and keep
        // «typing in a sheet» in our own entry so the page's guards (the pill) do not forget it
        const mine = { ...this.ownState, cursor: undefined };
        this.set({
          status: 'open',
          you: you
            ? {
                ...you,
                state: { ...you.state, ...(mine.editing ? { editing: mine.editing } : {}) },
              }
            : you,
          peers,
          attempt: 0,
          offlineSince: null,
          reconnectedAt: first ? null : this.clock.now(),
          missed: null,
        });
        if (Object.values(mine).some((v) => v !== undefined && v !== null))
          this.presence.push(mine);
        if (!first) {
          for (const h of this.resyncHandlers) h('reconnect'); // missed events: refetch
          this.summarizeGap(sinceThen);
        }
        break;
      }
      case 'joined': {
        const peer = asPeer(msg.peer, this.clock.now());
        if (peer)
          this.set({ peers: [...this.snapshot.peers.filter((p) => p.peer !== peer.peer), peer] });
        break;
      }
      case 'left':
        this.set({ peers: this.snapshot.peers.filter((p) => p.peer !== msg.peer) });
        break;
      case 'presence': {
        const state = cleanState(msg.state);
        const now = this.clock.now();
        this.set({
          peers: this.snapshot.peers.map((p) =>
            p.peer === msg.peer
              ? {
                  ...p,
                  state: { ...p.state, ...state },
                  // «en espera» counts from the last beacon with an activity
                  activityAt: 'activity' in state ? now : p.activityAt,
                }
              : p,
          ),
        });
        break;
      }
      case 'event': {
        const event: LiveEvent = {
          id: String(msg.id ?? ''),
          kind: String(msg.kind ?? ''),
          ids: Array.isArray(msg.ids) ? msg.ids.map(String) : null,
          by: typeof msg.by === 'string' ? msg.by : null,
          via: typeof msg.via === 'string' ? msg.via : null,
          agent: asEventAgent(msg.agent),
        };
        if (event.by !== (this.snapshot.you?.user ?? null)) {
          this.lastByKind.set(event.kind, { by: event.by, at: this.clock.now() });
        }
        for (const h of this.eventHandlers) h(event);
        break;
      }
      case 'resync':
        for (const h of this.resyncHandlers) h('server');
        break;
      case 'ping':
        this.sendRaw({ type: 'pong' });
        break;
      default:
    }
  }

  /**
   * Asks what others changed since the gap began. Any failure (no server clock, an error, a gone
   * project) is silent and ends in `null`: the page keeps today's «anything may have changed».
   */
  private summarizeGap(since: number | null) {
    const fetchChanges = this.options.fetchChanges;
    if (!fetchChanges || since === null) {
      this.gapSince = null;
      for (const h of this.missedHandlers) h(null);
      return;
    }
    this.gapSince = since;
    const run = ++this.gapRun;
    const done = (missed: ProjectChanges | null) => {
      if (run !== this.gapRun) return; // another loss (or a shutdown) since: that one will ask again
      this.gapSince = null;
      // the RECONECTADO window starts when its number arrives, not before
      this.set({ missed, ...(missed ? { reconnectedAt: this.clock.now() } : {}) });
      for (const h of this.missedHandlers) h(missed);
    };
    let pending: Promise<ProjectChanges>;
    try {
      pending = fetchChanges(new Date(since).toISOString());
    } catch {
      done(null);
      return;
    }
    pending.then(
      (r) => done(validChanges(r)),
      () => done(null),
    );
  }

  private sendRaw(message: object) {
    if (this.socket && this.socket.readyState === 1) this.socket.send(JSON.stringify(message));
  }

  /** «Reintentar»: tries again now instead of waiting for the backoff. */
  retryNow(): void {
    if (this.refs === 0 || this.socket || this.snapshot.status === 'denied') return;
    if (this.retryTimer !== null) this.clock.clearTimeout(this.retryTimer);
    this.retryTimer = null;
    this.connect();
  }

  /** Follow (or, with null, stop following) a person's view; shared by every island of the page. */
  setFollowing(key: string | null): void {
    if (this.snapshot.following !== key) this.set({ following: key });
  }

  /** Tells the others where you are: throttled to ~10 a second, the last state always goes out. */
  sendPresence(patch: PeerState): void {
    this.ownState = { ...this.ownState, ...patch };
    if (this.snapshot.status !== 'open') return;
    // what you are typing in is kept in your own entry too: the page uses it (the pill waits)
    const you = this.snapshot.you;
    if (you && 'editing' in patch)
      this.set({ you: { ...you, state: { ...you.state, editing: patch.editing } } });
    this.presence.push(patch);
  }
}

function validChanges(raw: unknown): ProjectChanges | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.count !== 'number' || !Number.isFinite(r.count) || r.count < 0) return null;
  return {
    count: Math.floor(r.count),
    kinds: Array.isArray(r.kinds) ? r.kinds.map(String) : [],
    by: Array.isArray(r.by) ? (r.by as ProjectChanges['by']) : [],
    until: String(r.until ?? ''),
  };
}

const MAX_TARGETS = 20;
const text = (v: unknown, max: number): string => String(v ?? '').slice(0, max);

/** `activity` of an agent, as plain text and bounded; anything that does not fit is dropped. */
export function asActivity(raw: unknown): AgentActivity | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  return {
    status: r.status === 'working' ? 'working' : 'idle',
    tool: text(r.tool, 80),
    label: text(r.label, 200),
    targets: (Array.isArray(r.targets) ? r.targets : [])
      .filter((t): t is string => typeof t === 'string')
      .slice(0, MAX_TARGETS),
  };
}

/** A state patch off the wire: `activity` is checked, the rest passes as before. */
function cleanState(raw: unknown): PeerState {
  const state = (raw && typeof raw === 'object' ? { ...raw } : {}) as PeerState;
  if ('activity' in state) state.activity = asActivity(state.activity);
  return state;
}

function asEventAgent(raw: unknown): LiveEvent['agent'] {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  return typeof r.peer === 'string' ? { peer: r.peer, name: text(r.name, 40) || '?' } : null;
}

export function asPeer(raw: unknown, now: number = Date.now()): LivePeer | null {
  if (!raw || typeof raw !== 'object') return null;
  const r = raw as Record<string, unknown>;
  if (typeof r.peer !== 'string') return null;
  const state = cleanState(r.state);
  const isAgent = r.kind === 'agent';
  const agent =
    r.agent && typeof r.agent === 'object' ? (r.agent as Record<string, unknown>) : null;
  const behalf =
    r.onBehalfOf && typeof r.onBehalfOf === 'object'
      ? (r.onBehalfOf as Record<string, unknown>)
      : null;
  return {
    peer: r.peer,
    user: String(r.user ?? ''),
    member: typeof r.member === 'string' ? r.member : null,
    name: isAgent ? text(r.name ?? '?', 40) : String(r.name ?? '?'),
    image: typeof r.image === 'string' ? r.image : null,
    color: Number.isInteger(r.color) ? Number(r.color) % 8 : 0,
    state,
    kind: isAgent ? 'agent' : 'person',
    agent: isAgent
      ? { kind: text(agent?.kind ?? 'mcp', 20), client: text(agent?.client ?? r.name ?? '?', 40) }
      : null,
    onBehalfOf:
      isAgent && behalf
        ? {
            user: String(behalf.user ?? ''),
            member: typeof behalf.member === 'string' ? behalf.member : null,
            name: text(behalf.name, 80),
          }
        : null,
    activityAt: state.activity ? now : null,
  };
}

/** `wss://host/api/v1/projects/<slug>/live` for this page (override: `window.__LW_LIVE__`). */
export function liveUrl(
  slug: string,
  loc: { protocol: string; host: string },
  override?: string | null,
): string {
  const base =
    override?.replace(/\/+$/, '') ??
    `${loc.protocol === 'https:' ? 'wss:' : 'ws:'}//${loc.host}/api`;
  return `${base}/v1/projects/${encodeURIComponent(slug)}/live`;
}

const clients = new Map<string, LiveClient>();

/** The one client of this page for `slug` (created on first use, in the browser only). */
export function liveFor(slug: string): LiveClient {
  let client = clients.get(slug);
  if (!client) {
    const override = (globalThis as { __LW_LIVE__?: string }).__LW_LIVE__ ?? null;
    client = new LiveClient({
      url: liveUrl(slug, globalThis.location, override),
      fetchChanges: (since) => browserApi().projectChanges(slug, since),
    });
    clients.set(slug, client);
  }
  return client;
}
