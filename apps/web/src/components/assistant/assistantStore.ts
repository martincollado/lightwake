// SPDX-License-Identifier: AGPL-3.0-or-later
// One shared assistant per page (ADR-025 §1): the badge in the top bar, the panel and the anchored
// findings are separate React islands, so they share THIS store (a module singleton, read with
// `useSyncExternalStore`). It owns the screen context, the status, the findings, the thread, the
// live answer and the card decisions. Plain TypeScript with an injected client, so it is tested
// without React. It is only ever mutated from effects and event handlers, never while rendering
// (on the server the module is shared across requests).
import type { Locale } from '../../lib/i18n/index.ts';
import {
  type AssistantClient,
  createAssistantClient,
  type MentionSources,
  type RateResult,
} from './assistantClient.ts';
import {
  type AssistantErrorCode,
  addStep,
  applyToolEvent,
  canSend,
  type EntityRef,
  entityKey,
  type Feedback,
  type Finding,
  type LiveTool,
  lastTurn,
  MAX_SELECTION,
  MAX_TEXT_CHARS,
  type Mention,
  type Message,
  mentionBody,
  mentionsOfTurn,
  nextCardState,
  replaceCard,
  type Screen,
  SELECT_EVENT,
  SPECIALIST_BY_SCREEN,
  type Specialist,
  type StatusPayload,
  selectionOf,
  shouldToggleOnKey,
  specialistForScreen,
  statusAfterError,
  type ThinkingStep,
  type ThreadSummary,
  turnHasApplied,
  withCardFailure,
  withCardResult,
} from './assistantModel.ts';
import {
  clampWidth,
  DEFAULT_WIDTH,
  dockedWidth,
  FINDINGS_STORAGE_KEY,
  isOverlay,
  loadWidth,
  saveWidth,
  toggledWidth,
} from './panelWidth.ts';

export const OPEN_STORAGE_KEY = 'lightwake.assistant.open';

export interface AssistantState {
  open: boolean;
  screen: Screen;
  project: string | null;
  locale: Locale;
  selection: EntityRef[];
  /** Null while the first read is in flight (the badge shows `◐ …`). */
  status: StatusPayload | null;
  findings: Finding[];
  thread: Message[];
  threadLoaded: boolean;
  sending: boolean;
  /** `performance.now()` of the send, for the thinking counter. */
  startedAt: number | null;
  steps: ThinkingStep[];
  liveText: string;
  error: AssistantErrorCode | null;
  /** Cards with a call in flight, as `messageId:index`. */
  busyCards: string[];
  /** The finding an anchored pill asked the panel to show (highlighted and scrolled into view). */
  focusedFinding: string | null;
  // --- panel geometry (panelWidth.ts) ---
  /** The width the user chose; the panel shows `panelWidthOf(state)`, clamped to the viewport. */
  width: number;
  viewport: number;
  /** The findings section is open (remembered), or collapsed so the transcript gets the room. */
  findingsOpen: boolean;
  // --- the specialist the panel talks to, when it is not the screen's one ---
  override: Specialist | null;
  viewStatus: StatusPayload | null;
  viewFindings: Finding[];
  // --- threads ---
  threadId: string | null;
  threadTitle: string | null;
  threads: ThreadSummary[];
  threadsLoaded: boolean;
  historyOpen: boolean;
  // --- the live turn ---
  liveTools: LiveTool[];
  turnId: string | null;
  stopping: boolean;
  /** The user removed the selection chip: it is not sent until the selection changes. */
  selectionMuted: boolean;
  mentionSources: MentionSources | null;
}

export const INITIAL_STATE: AssistantState = {
  open: false,
  screen: 'projects',
  project: null,
  locale: 'es',
  selection: [],
  status: null,
  findings: [],
  thread: [],
  threadLoaded: false,
  sending: false,
  startedAt: null,
  steps: [],
  liveText: '',
  error: null,
  busyCards: [],
  focusedFinding: null,
  width: DEFAULT_WIDTH,
  viewport: 1280,
  findingsOpen: true,
  override: null,
  viewStatus: null,
  viewFindings: [],
  threadId: null,
  threadTitle: null,
  threads: [],
  threadsLoaded: false,
  historyOpen: false,
  liveTools: [],
  turnId: null,
  stopping: false,
  selectionMuted: false,
  mentionSources: null,
};

export const cardKey = (messageId: string, index: number) => `${messageId}:${index}`;

/** The specialist of the screen (what the badge and the anchored findings show). */
export const screenSpecialistOf = (state: AssistantState): Specialist =>
  state.status?.specialist ?? specialistForScreen(state.screen);

/** The specialist the panel talks to: the one picked in its header, else the screen's. */
export const specialistOf = (state: AssistantState): Specialist =>
  state.override ?? screenSpecialistOf(state);

export const statusOf = (state: AssistantState): StatusPayload | null =>
  state.override ? state.viewStatus : state.status;

export const findingsOf = (state: AssistantState): Finding[] =>
  state.override ? state.viewFindings : state.findings;

/** What the panel occupies in the layout, in px (0 closed or floating). */
export const dockedWidthOf = (state: AssistantState): number =>
  dockedWidth(state.open, state.width, state.viewport);

/** The panel's width on screen: the chosen one, kept inside the viewport. */
export const panelWidthOf = (state: AssistantState): number =>
  clampWidth(state.width, state.viewport);

/** How long Stop waits for the server's `stopped` event before it drops the connection. */
export const STOP_GRACE_MS = 6000;

export interface SendOptions {
  /** Retry or edit: the last turn is replaced. */
  replaceLast?: boolean;
  mentions?: Mention[];
}

interface Storage {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export class AssistantController {
  private state: AssistantState = INITIAL_STATE;
  private listeners = new Set<() => void>();
  private hover: EntityRef | null = null;
  private seq = 0;
  private checks = 0;
  private sendCtl: AbortController | null = null;
  private localId = 0;
  private contextSet = false;
  private stopRequested = false;
  private stopTimer: ReturnType<typeof setTimeout> | null = null;

  private readonly client: AssistantClient;
  private readonly storage: Storage | null;
  private readonly now: () => number;
  private readonly stopGraceMs: number;

  constructor(
    client: AssistantClient,
    storage: Storage | null = null,
    now: () => number = () => performance.now(),
    stopGraceMs: number = STOP_GRACE_MS,
  ) {
    this.client = client;
    this.storage = storage;
    this.now = now;
    this.stopGraceMs = stopGraceMs;
  }

  // --- useSyncExternalStore ---------------------------------------------------------------
  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  };
  getSnapshot = (): AssistantState => this.state;
  getServerSnapshot = (): AssistantState => INITIAL_STATE;

  private set(patch: Partial<AssistantState>) {
    this.state = { ...this.state, ...patch };
    for (const listener of this.listeners) listener();
  }

  private specialist(): Specialist {
    return specialistOf(this.state);
  }
  private activeStatus(): StatusPayload | null {
    return statusOf(this.state);
  }
  /** Writes a change to the status the panel is looking at (the screen's or the picked one). */
  private patchStatus(patch: (status: StatusPayload) => StatusPayload) {
    const { override, status, viewStatus } = this.state;
    if (override) {
      if (viewStatus) this.set({ viewStatus: patch(viewStatus) });
    } else if (status) {
      this.set({ status: patch(status) });
    }
  }

  // --- Panel open/close and layout --------------------------------------------------------
  /** Reads the saved open state; called from an effect so the server render is always closed. */
  restoreOpen(viewport: number = typeof window === 'undefined' ? 1280 : window.innerWidth) {
    // Not as an overlay: a full-screen modal that appears by itself on every page is no help.
    if (this.storage?.getItem(OPEN_STORAGE_KEY) === '1' && !isOverlay(viewport)) this.setOpen(true);
  }
  /** Reads the saved width and the findings fold. Effect-only, like `restoreOpen`. */
  restoreLayout(viewport: number) {
    this.set({
      viewport,
      width: loadWidth(this.storage, viewport),
      findingsOpen: this.storage?.getItem(FINDINGS_STORAGE_KEY) !== '0',
    });
  }
  setOpen(open: boolean) {
    if (open === this.state.open) return;
    this.storage?.setItem(OPEN_STORAGE_KEY, open ? '1' : '0');
    this.set({ open });
    if (open) void this.loadThread();
  }
  toggle = () => this.setOpen(!this.state.open);
  /** An anchored pill was pressed: open the panel on that finding. */
  focusFinding(id: string) {
    this.set({ focusedFinding: id, findingsOpen: true });
    this.setOpen(true);
  }

  /** The window changed size: the chosen width stays, what is shown is re-clamped by `panelWidthOf`. */
  setViewport(viewport: number) {
    if (viewport !== this.state.viewport) this.set({ viewport });
  }
  /** While dragging: the width follows the pointer. Saved on `commitWidth`, not on every move. */
  setWidth(width: number) {
    this.set({ width: clampWidth(width, this.state.viewport) });
  }
  commitWidth() {
    saveWidth(this.storage, this.state.width);
  }
  resetWidth() {
    this.set({ width: clampWidth(DEFAULT_WIDTH, this.state.viewport) });
    this.commitWidth();
  }
  toggleWide() {
    this.set({ width: toggledWidth(panelWidthOf(this.state), this.state.viewport) });
    this.commitWidth();
  }
  setFindingsOpen(open: boolean) {
    this.storage?.setItem(FINDINGS_STORAGE_KEY, open ? '1' : '0');
    this.set({ findingsOpen: open });
  }

  // --- Screen context ---------------------------------------------------------------------
  /** Each page declares its screen, project and (optionally) selection. */
  setContext(context: {
    screen: Screen;
    project: string | null;
    locale: Locale;
    selection?: EntityRef[];
  }) {
    const first = !this.contextSet;
    this.contextSet = true;
    const changed =
      first ||
      context.screen !== this.state.screen ||
      context.project !== this.state.project ||
      context.locale !== this.state.locale;
    const selection = context.selection ?? (changed ? [] : this.state.selection);
    if (!changed) {
      if (context.selection) this.setSelection(selection);
      return;
    }
    const sameProject = context.project === this.state.project;
    this.set({
      screen: context.screen,
      project: context.project,
      locale: context.locale,
      selection,
      selectionMuted: false,
      status: null,
      findings: [],
      override: null,
      viewStatus: null,
      viewFindings: [],
      thread: [],
      threadLoaded: false,
      threadId: null,
      threadTitle: null,
      threads: [],
      threadsLoaded: false,
      historyOpen: false,
      error: null,
      focusedFinding: null,
      ...(sameProject ? {} : { mentionSources: null }),
    });
    void this.refresh().then(() => {
      if (this.state.open) void this.loadThread();
    });
  }

  setSelection = (selection: EntityRef[]) => {
    const key = (list: EntityRef[]) => list.map((r) => entityKey(r) ?? r.kind).join('|');
    // A different selection is new context: the chip comes back.
    this.set({
      selection,
      ...(key(selection) === key(this.state.selection) ? {} : { selectionMuted: false }),
    });
  };
  /** Under the mouse when nothing is selected. Not reactive: it is only read when sending. */
  setHover = (ref: EntityRef | null) => {
    this.hover = ref;
  };
  /** The selection chip's ×: the selection is not sent until it changes. */
  muteSelection = (muted: boolean) => this.set({ selectionMuted: muted });

  /** The panel's click on a finding: pages listen to this event to select the entity. */
  select(ref: EntityRef) {
    if (typeof window === 'undefined') return;
    for (const single of selectionOf(ref)) {
      window.dispatchEvent(new CustomEvent<EntityRef>(SELECT_EVENT, { detail: single }));
    }
  }

  // --- Reads ------------------------------------------------------------------------------
  /** Status first (it names the specialist), then the deterministic findings. */
  async refresh(): Promise<void> {
    const { screen, project, locale } = this.state;
    const mine = ++this.seq;
    let status: StatusPayload;
    try {
      status = await this.client.status(screen, project);
    } catch {
      return;
    }
    if (mine !== this.seq) return;
    // Keep the counter we already have when this read carries none (e.g. after a send).
    this.set({ status: { ...status, usage: status.usage ?? this.state.status?.usage ?? null } });
    if (!project || status.status === 'off') {
      this.set({ findings: [] });
    } else {
      let findings: Finding[] | null;
      try {
        findings = await this.client.findings(project, status.specialist, locale);
      } catch {
        return;
      }
      if (mine !== this.seq) return;
      this.set({ findings: findings ?? [] });
    }
    if (this.state.override) await this.refreshView(mine);
  }

  /**
   * The project changed: reads the notices again. It never bumps `seq`, so a chat that is loading
   * or being answered is left alone; a newer `refresh()` or another `recheck()` wins over it.
   */
  recheck = async (): Promise<void> => {
    const { project, screen, override, locale, status: before } = this.state;
    if (!project || !before || before.status === 'off') return;
    const mine = ++this.checks;
    const seq = this.seq;
    try {
      const status = await this.client.status(
        override ? screenOfSpecialist(override) : screen,
        project,
      );
      const findings = await this.client.findings(project, override ?? status.specialist, locale);
      if (mine !== this.checks || seq !== this.seq || this.state.override !== override) return;
      if (override) {
        const usage = status.usage ?? this.state.viewStatus?.usage ?? null;
        this.set({ viewStatus: { ...status, usage }, viewFindings: findings ?? [] });
      } else {
        const usage = status.usage ?? this.state.status?.usage ?? null;
        this.set({ status: { ...status, usage }, findings: findings ?? [] });
      }
    } catch {
      // The notices on screen stay until the next change.
    }
  };

  /** The picked specialist's own status (read through a screen it owns) and findings. */
  private async refreshView(mine: number = ++this.seq): Promise<void> {
    const { override, project, locale } = this.state;
    if (!override) return;
    let status: StatusPayload;
    try {
      status = await this.client.status(screenOfSpecialist(override), project);
    } catch {
      return;
    }
    if (mine !== this.seq || this.state.override !== override) return;
    this.set({
      viewStatus: { ...status, usage: status.usage ?? this.state.viewStatus?.usage ?? null },
    });
    if (!project || status.status === 'off') {
      this.set({ viewFindings: [] });
      return;
    }
    let findings: Finding[] | null;
    try {
      findings = await this.client.findings(project, override, locale);
    } catch {
      return;
    }
    if (mine !== this.seq || this.state.override !== override) return;
    this.set({ viewFindings: findings ?? [] });
  }

  /** Talk to another specialist from the header. Nothing is sent: it only changes who answers. */
  setSpecialist(next: Specialist) {
    if (this.state.sending || next === this.specialist()) return;
    const own = screenSpecialistOf(this.state);
    this.seq += 1;
    this.set({
      override: next === own ? null : next,
      viewStatus: null,
      viewFindings: [],
      thread: [],
      threadLoaded: false,
      threadId: null,
      threadTitle: null,
      threads: [],
      threadsLoaded: false,
      historyOpen: false,
      error: null,
      liveTools: [],
    });
    if (next !== own) void this.refreshView();
    void this.loadThread();
  }

  /**
   * The current thread (or the default one). With `force` it replaces what is shown, but only
   * with a thread that really carries `expectId` (the reply just received): a read that fails or
   * lags behind never wipes a conversation that is on screen.
   */
  async loadThread(options: { force?: boolean; expectId?: string } = {}): Promise<void> {
    const { project, threadLoaded, sending, threadId } = this.state;
    const status = this.activeStatus() ?? this.state.status;
    if (!project || !status || status.status === 'off' || sending) return;
    if (threadLoaded && !options.force) return;
    const specialist = this.specialist();
    const mine = this.seq;
    let payload = await this.client
      .thread(project, specialist, undefined, threadId)
      .catch(() => null);
    if (!payload && threadId) {
      // The stored thread is gone (deleted elsewhere): fall back to the default one.
      if (mine === this.seq && this.state.threadId === threadId) this.set({ threadId: null });
      payload = await this.client.thread(project, specialist).catch(() => null);
    }
    if (mine !== this.seq || this.state.sending || this.specialist() !== specialist) return;
    if (
      options.force &&
      (!payload || (options.expectId && !payload.messages.some((m) => m.id === options.expectId)))
    ) {
      return;
    }
    const current = this.activeStatus();
    this.set({
      thread: payload?.messages ?? [],
      threadLoaded: true,
      threadId: payload?.threadId ?? null,
      threadTitle: payload?.title ?? null,
      ...(payload?.usage && current
        ? this.state.override
          ? { viewStatus: { ...current, usage: payload.usage } }
          : { status: { ...current, usage: payload.usage } }
        : {}),
    });
  }

  // --- Threads ----------------------------------------------------------------------------
  setHistoryOpen(open: boolean) {
    this.set({ historyOpen: open });
    if (open) void this.loadThreads();
  }

  async loadThreads(): Promise<void> {
    const { project, locale } = this.state;
    if (!project) return;
    const specialist = this.specialist();
    const list = await this.client.threads(project, specialist, locale).catch(() => null);
    if (this.state.project !== project || this.specialist() !== specialist) return;
    if (!list) {
      this.set({ threadsLoaded: true });
      return;
    }
    const title = this.state.threadId
      ? list.find((t) => t.id === this.state.threadId)?.title
      : null;
    this.set({ threads: list, threadsLoaded: true, ...(title ? { threadTitle: title } : {}) });
  }

  /** «Nuevo chat»: an empty thread on the server, which becomes the default one. */
  async newChat(): Promise<boolean> {
    const { project, locale, sending } = this.state;
    const status = this.activeStatus();
    if (!project || sending || !status || status.status === 'off') return false;
    const specialist = this.specialist();
    const created = await this.client.createThread(project, specialist, locale);
    if (this.state.project !== project || this.specialist() !== specialist) return false;
    if (!created) {
      this.set({ error: 'server' });
      return false;
    }
    this.set({
      thread: [],
      threadLoaded: true,
      threadId: created.id,
      threadTitle: created.title || null,
      threads: [created, ...this.state.threads.filter((t) => t.id !== created.id)],
      historyOpen: false,
      error: null,
      liveTools: [],
    });
    return true;
  }

  async openThread(id: string): Promise<boolean> {
    const { project, sending } = this.state;
    if (!project || sending) return false;
    const specialist = this.specialist();
    const payload = await this.client.thread(project, specialist, undefined, id).catch(() => null);
    if (this.state.project !== project || this.specialist() !== specialist) return false;
    if (!payload) {
      this.set({ error: 'notFound' });
      void this.loadThreads();
      return false;
    }
    this.set({
      thread: payload.messages,
      threadLoaded: true,
      threadId: payload.threadId ?? id,
      threadTitle: payload.title,
      historyOpen: false,
      error: null,
    });
    return true;
  }

  async renameThread(id: string, title: string): Promise<boolean> {
    const { project, locale } = this.state;
    const clean = title.trim().replace(/\s+/g, ' ').slice(0, 80);
    if (!project || !clean) return false;
    const result = await this.client.renameThread(project, this.specialist(), id, clean, locale);
    if (!result.ok) {
      this.set({ error: result.code === 'notFound' ? 'notFound' : 'server' });
      return false;
    }
    this.set({
      threads: this.state.threads.map((t) =>
        t.id === id ? { ...t, title: result.thread.title } : t,
      ),
      ...(this.state.threadId === id ? { threadTitle: result.thread.title } : {}),
      error: null,
    });
    return true;
  }

  /** Deleting a thread with a live turn is a 409: it says so and nothing changes. */
  async deleteThread(id: string): Promise<boolean> {
    const { project } = this.state;
    if (!project) return false;
    const result = await this.client.deleteThread(project, this.specialist(), id);
    if (!result.ok && result.code !== 'notFound') {
      this.set({
        error:
          result.code === 'busy' ? 'busy' : result.code === 'forbidden' ? 'forbidden' : 'server',
      });
      return false;
    }
    const wasCurrent = this.state.threadId === id;
    this.set({
      threads: this.state.threads.filter((t) => t.id !== id),
      error: null,
      ...(wasCurrent ? { thread: [], threadId: null, threadTitle: null, threadLoaded: false } : {}),
    });
    // `refresh()` first: it bumps the sequence that `loadThread` checks when it lands.
    void this.refresh();
    if (wasCurrent) void this.loadThread();
    return true;
  }

  /** The lists `@` offers, read once per project. */
  async loadMentionSources(): Promise<void> {
    const { project, mentionSources } = this.state;
    if (!project || mentionSources) return;
    const sources = await this.client.mentionSources(project);
    if (this.state.project === project) this.set({ mentionSources: sources });
  }

  // --- Sending ----------------------------------------------------------------------------
  /** Returns true when the message was accepted, or kept in the thread as «not sent», so the input can clear. */
  async send(raw: string, options: SendOptions = {}): Promise<boolean> {
    const text = raw.trim();
    const { project } = this.state;
    const status = this.activeStatus();
    if (!text || text.length > MAX_TEXT_CHARS) return false;
    if (!project || this.state.sending || !status || !canSend(status.status)) return false;
    const specialist = this.specialist();
    const snapshot = this.state.thread;
    let base = snapshot;
    if (options.replaceLast) {
      const turn = lastTurn(snapshot);
      if (!turn) return false;
      if (turnHasApplied(turn, snapshot)) {
        this.set({ error: 'lastApplied' });
        return false;
      }
      base = snapshot.slice(0, turn.userIndex);
    }
    const userMessage: Message = {
      id: `local-${++this.localId}`,
      role: 'user',
      text,
      cards: [],
      withheld: false,
      thoughtSeconds: null,
      stopped: false,
      toolCalls: [],
      cost: null,
      threadId: this.state.threadId,
      mentions: options.mentions ?? [],
    };
    const startedAt = this.now();
    const ctl = new AbortController();
    this.sendCtl = ctl;
    this.stopRequested = false;
    this.set({
      sending: true,
      startedAt,
      steps: [],
      liveText: '',
      liveTools: [],
      turnId: null,
      stopping: false,
      error: null,
      thread: [...base, userMessage],
    });
    const selection = this.state.selectionMuted ? [] : this.state.selection;
    const context = {
      screen: this.state.screen,
      selection: selection.slice(0, MAX_SELECTION).map(contextRef),
      ...(selection.length === 0 && !this.state.selectionMuted && this.hover
        ? { hover: contextRef(this.hover) }
        : {}),
    };
    const chips = options.mentions ?? [];
    const mentions = chips.map(mentionBody);
    const sentThreadId = this.state.threadId;
    let result: Awaited<ReturnType<AssistantClient['send']>>;
    try {
      result = await this.client.send(
        project,
        specialist,
        {
          text,
          context,
          locale: this.state.locale,
          ...(sentThreadId ? { thread_id: sentThreadId } : {}),
          ...(options.replaceLast ? { replace_last: true } : {}),
          // an explicit list, even an empty one, is the chips of an edit; none lets the server
          // reuse the ones it stored
          ...(mentions.length > 0 || (options.replaceLast && options.mentions) ? { mentions } : {}),
        },
        {
          signal: ctl.signal,
          onTurn: (turnId, threadId) => {
            this.set({ turnId, ...(this.state.threadId ? {} : { threadId }) });
            if (this.stopRequested) void this.cancelTurn(project, specialist, turnId);
          },
          onStep: (id, stepText) => this.set({ steps: addStep(this.state.steps, id, stepText) }),
          onTool: (tool) => this.set({ liveTools: applyToolEvent(this.state.liveTools, tool) }),
          onText: (delta) => this.set({ liveText: this.state.liveText + delta }),
        },
      );
    } catch {
      // Aborted: the page left, or Stop waited in vain. The server finishes and saves anyway.
      const stopped = this.state.stopping;
      this.endTurn();
      if (stopped) {
        this.set({ thread: snapshot, threadLoaded: false });
        // `refresh()` first: it bumps the sequence that `loadThread` checks when it lands.
        void this.refresh();
        void this.loadThread({ force: true });
      }
      return false;
    } finally {
      if (this.sendCtl === ctl) this.sendCtl = null;
    }
    // The page changed under us: this answer belongs to another screen's conversation.
    if (this.state.project !== project || this.specialist() !== specialist) {
      this.endTurn();
      return false;
    }
    const seconds = Math.round((this.now() - startedAt) / 1000);
    if (result.ok) {
      const message: Message = {
        ...result.message,
        thoughtSeconds: result.message.thoughtSeconds ?? seconds,
      };
      // The `final` event carries no counter: count it here, `refresh()` below reads the truth.
      const current = this.activeStatus();
      const usage = bumped(current);
      this.endTurn();
      this.set({
        thread: [...this.state.thread, message],
        threadId: message.threadId ?? this.state.threadId,
      });
      if (current) this.patchStatus((s) => ({ ...s, usage }));
      void this.refresh();
      // Server ids for the user message (retry and edit need them) and the title it got.
      void this.loadThread({ force: true, expectId: message.id }).then(() => this.loadThreads());
      return true;
    }
    // A guardrail refused the message, or could not check it: it stays in the thread as «not sent»
    // (the text is still here to edit or retry), instead of vanishing behind a line of error.
    if (result.code === 'blocked' || result.code === 'guardrail') {
      this.endTurn();
      const unsent: Message = {
        ...userMessage,
        id: `unsent-${++this.localId}`,
        unsent:
          result.code === 'blocked'
            ? { kind: 'blocked', reason: result.reason ?? null }
            : { kind: 'failed', reason: null, ...(options.replaceLast ? { replace: true } : {}) },
      };
      // the server kept the turn an edit or retry would have replaced: so does the screen
      this.set({
        error: null,
        thread: [...snapshot, unsent],
      });
      // the slot was given back: the counter the panel shows is the server's
      void this.refresh();
      // handled: the text now lives in the thread (the box lets go of it; «Editar el mensaje»
      // brings it back), so the composer must not keep a second copy
      return true;
    }
    const implied = statusAfterError(result.code);
    this.endTurn();
    this.set({
      error: result.code,
      thread: options.replaceLast
        ? snapshot
        : this.state.thread.filter((m) => m.id !== userMessage.id),
      ...(result.code === 'notFound' && sentThreadId
        ? { threadId: null, threadLoaded: false }
        : {}),
    });
    if (implied) this.patchStatus((s) => ({ ...s, status: implied }));
    if (result.reload || (result.code === 'notFound' && sentThreadId)) {
      this.set({ threadLoaded: false });
      void this.loadThread();
    }
    return false;
  }

  /** «Reintentar» on a message the guardrail could not check: the same text, sent again. */
  async retryUnsent(id: string): Promise<boolean> {
    const message = this.state.thread.find((m) => m.id === id);
    if (message?.unsent?.kind !== 'failed' || this.state.sending) return false;
    const { project, threadId } = this.state;
    const specialist = this.specialist();
    this.set({ thread: this.state.thread.filter((m) => m.id !== id) });
    const ok = await this.send(message.text, {
      mentions: message.mentions ?? [],
      // it was an edit or a retry of the last turn, and the server still has that turn
      ...(message.unsent.replace ? { replaceLast: true } : {}),
    });
    // `send` returns true when it was sent or left its own «not sent» notice. False means it did
    // not even start (the status refused it): put back THIS message, and only if the person is
    // still in the conversation it came from (a switch of project or chat replaced the thread).
    const same =
      this.state.project === project &&
      this.specialist() === specialist &&
      this.state.threadId === threadId;
    if (!ok && same && !this.state.thread.some((m) => m.id === id)) {
      this.set({ thread: [...this.state.thread, message] });
    }
    return ok;
  }

  /** «Editar el mensaje»: its text is the caller's to put back in the box; here it is forgotten. */
  forgetUnsentText(id: string) {
    this.set({
      thread: this.state.thread.map((m) =>
        m.id === id && m.unsent ? { ...m, text: '', mentions: [] } : m,
      ),
    });
  }

  /** The saved thumbs of an answer, painted in place (null = taken back). */
  setFeedback(messageId: string, feedback: Feedback | null) {
    this.set({
      thread: this.state.thread.map((m) => (m.id === messageId ? { ...m, feedback } : m)),
    });
  }

  /** Thumbs up (1) or down (0), with an optional note. The row keeps its own saving state. */
  async rate(messageId: string, score: 0 | 1, comment: string | null): Promise<RateResult> {
    const result = await this.client.rate(messageId, score, comment, this.state.locale);
    if (result.ok) this.setFeedback(messageId, result.feedback ?? { score, comment });
    return result;
  }

  /** Takes the thumbs back. */
  async unrate(messageId: string): Promise<RateResult> {
    const result = await this.client.unrate(messageId, this.state.locale);
    if (result.ok) this.setFeedback(messageId, null);
    return result;
  }

  /** Clears everything that belongs to a turn in flight. */
  private endTurn() {
    if (this.stopTimer) clearTimeout(this.stopTimer);
    this.stopTimer = null;
    this.stopRequested = false;
    this.set({
      sending: false,
      startedAt: null,
      steps: [],
      liveText: '',
      liveTools: [],
      turnId: null,
      stopping: false,
    });
  }

  /** Retry: the same question again, replacing the last answer. */
  retry(): Promise<boolean> {
    const turn = lastTurn(this.state.thread);
    if (!turn) return Promise.resolve(false);
    const mentions = mentionsOfTurn(turn, this.state.thread);
    return this.send(turn.userText, {
      replaceLast: true,
      ...(mentions.length ? { mentions } : {}),
    });
  }

  /** Edit and resend the last user message. */
  editLast(text: string, mentions?: Mention[]): Promise<boolean> {
    // without chips of its own the edit keeps the ones the server stored with the message
    const chips = mentions ?? mentionsOfTurn(lastTurn(this.state.thread), this.state.thread);
    return this.send(text, {
      replaceLast: true,
      ...(mentions !== undefined || chips.length ? { mentions: chips } : {}),
    });
  }

  // --- Stop -------------------------------------------------------------------------------
  /**
   * Stop: asks the server to cancel the turn (it records what was spent and stores the partial
   * message) and keeps reading for its `stopped` event. If Stop is pressed before the `turn`
   * event gave an id, the request waits for it. If the server says nothing within the grace
   * period, the reader is dropped and the thread is read again.
   */
  stop() {
    const { sending, stopping, turnId, project } = this.state;
    if (!sending || stopping || !project) return;
    this.set({ stopping: true });
    this.stopRequested = true;
    if (turnId) void this.cancelTurn(project, this.specialist(), turnId);
    this.stopTimer = setTimeout(() => this.sendCtl?.abort(), this.stopGraceMs);
  }

  private async cancelTurn(project: string, specialist: Specialist, turnId: string) {
    this.stopRequested = false;
    await this.client.cancelTurn(project, specialist, turnId);
  }

  // --- Cards ------------------------------------------------------------------------------
  async decide(messageId: string, index: number, action: 'accept' | 'discard' | 'undo') {
    const { project } = this.state;
    const status = this.activeStatus();
    const message = this.state.thread.find((m) => m.id === messageId);
    const card = message?.cards.find((c) => c.index === index);
    if (!project || !status || !card) return;
    const next = nextCardState(card.state, action);
    if (!next) return;
    const key = cardKey(messageId, index);
    if (this.state.busyCards.includes(key)) return;
    if (action === 'undo') {
      // The contract has no undo endpoint: it only returns a discarded card to pending here.
      this.set({
        thread: replaceCard(this.state.thread, messageId, { ...card, state: next, reason: null }),
      });
      return;
    }
    this.set({ busyCards: [...this.state.busyCards, key] });
    const answer = await this.client.decideCard(
      project,
      this.specialist(),
      messageId,
      index,
      action,
    );
    const busyCards = this.state.busyCards.filter((k) => k !== key);
    if (this.state.project !== project) {
      this.set({ busyCards });
      return;
    }
    const updated = answer.ok
      ? withCardResult(card, answer.result)
      : withCardFailure(card, answer.reason);
    this.set({ busyCards, thread: replaceCard(this.state.thread, messageId, updated) });
    // `refresh()` first: it bumps the sequence that `loadThread` checks when it lands.
    void this.refresh();
    // 409: the card was decided elsewhere (the canvas shows the same proposal): read it again.
    if (!answer.ok && answer.status === 409) {
      this.set({ threadLoaded: false });
      void this.loadThread();
    }
  }

  // --- Browser wiring ---------------------------------------------------------------------
  /** Key `A` and the page's own selection events. Returns the detach function. */
  attachDom(win: Window): () => void {
    const onKey = (event: KeyboardEvent) => {
      if (!shouldToggleOnKey(event)) return;
      event.preventDefault();
      this.toggle();
    };
    const onSelect = (event: Event) => {
      const detail = (event as CustomEvent<EntityRef>).detail;
      if (detail && typeof detail.kind === 'string') this.setSelection([detail]);
    };
    win.addEventListener('keydown', onKey);
    win.addEventListener(SELECT_EVENT, onSelect);
    return () => {
      win.removeEventListener('keydown', onKey);
      win.removeEventListener(SELECT_EVENT, onSelect);
      this.sendCtl?.abort();
    };
  }
}

/** A screen each specialist owns, to read its status (the route has no specialist parameter). */
export function screenOfSpecialist(specialist: Specialist): Screen {
  for (const screen of Object.keys(SPECIALIST_BY_SCREEN) as Screen[]) {
    // `project` and `shots` both map to the director; prefer the plainest.
    if (SPECIALIST_BY_SCREEN[screen] === specialist) return screen;
  }
  return 'project';
}

/** What the backend takes as context: single entities with scalar values only. */
function contextRef(ref: EntityRef): EntityRef {
  return ref.code ? { kind: ref.kind, code: ref.code } : { kind: ref.kind, name: ref.name };
}

function bumped(status: StatusPayload | null) {
  return status?.usage ? { ...status.usage, used: status.usage.used + 1 } : null;
}

/** The page-wide instance. Storage is touched only from effects, so importing this on the server is harmless. */
export const assistant = new AssistantController(createAssistantClient(), safeStorage());

function safeStorage(): Storage {
  return {
    getItem: (key) => {
      try {
        return typeof localStorage === 'undefined' ? null : localStorage.getItem(key);
      } catch {
        return null;
      }
    },
    setItem: (key, value) => {
      try {
        if (typeof localStorage !== 'undefined') localStorage.setItem(key, value);
      } catch {
        // Storage blocked: the panel just does not remember its state.
      }
    },
  };
}
