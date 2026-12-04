// SPDX-License-Identifier: AGPL-3.0-or-later
// Pure logic of comments, notifications and activity (DESIGN.md §6g): the shapes the API returns,
// @mention parsing and highlighting, grouping by day, filters and the pins of the canvas. No React
// and no fetch, so node:test runs it on its own.
import { colorSlot, initialsOf } from './access.ts';

// ── API shapes ──────────────────────────────────────────────────────────────

export type AnchorKind =
  | 'canvas'
  | 'shot'
  | 'location'
  | 'permit'
  | 'part'
  | 'document'
  | 'person'
  | 'voice_block';
export type ThreadStatus = 'open' | 'resolved' | 'archived';

export interface PersonRef {
  member_id: string;
  name: string;
}

export interface CommentOut {
  id: string;
  author: PersonRef | null;
  /** The text with `@[Name](id)` marks; null once the author deleted it. */
  body: string | null;
  /** The text as read (`@Name`); null once deleted. */
  text: string | null;
  mentions: string[];
  deleted: boolean;
  edited_at: string | null;
  created_at: string;
}

export interface ThreadOut {
  id: string;
  project_id: string;
  anchor: {
    kind: AnchorKind;
    target_id: string | null;
    label: string | null;
    field: string | null;
    x: number | null;
    y: number | null;
  };
  status: ThreadStatus;
  created_by: PersonRef | null;
  resolved_by: PersonRef | null;
  resolved_at: string | null;
  archived_at: string | null;
  created_at: string;
  updated_at: string;
  comments: CommentOut[];
  unread?: boolean;
  mentions_me?: boolean;
  /** Present on create and reply: names mentioned who cannot see the project (nobody was told). */
  ignored_mentions?: string[];
}

export interface ThreadCounts {
  targets: Record<string, { open: number; resolved: number; archived: number }>;
  open: number;
  resolved: number;
  archived: number;
  mine: number;
  mentions: number;
  unread: number;
}

export type NotificationKind =
  | 'mention'
  | 'reply'
  | 'approval_request'
  | 'approval_result'
  | 'access_granted'
  | 'proposal_accepted'
  // written by the operator (Cloud's console), never by a teammate: there is no `by`
  | 'announcement'
  | 'support_reply';

/** The operator's kinds: always in the app and not offered as a preference. */
export const OPERATOR_KINDS = ['announcement', 'support_reply'] as const;
export type OperatorKind = (typeof OPERATOR_KINDS)[number];
/** The kinds a person can turn on or off in Cuenta → Notificaciones. */
export type PrefKind = Exclude<NotificationKind, OperatorKind>;
export type AnnouncementSeverity = 'info' | 'warn' | 'critical';

export interface NotificationItem {
  id: string;
  kind: NotificationKind;
  project: { id: string; slug: string; title: string } | null;
  payload: Record<string, unknown>;
  by: PersonRef | null;
  read: boolean;
  created_at: string;
  /** An approval request the owner can still answer. */
  actionable: boolean;
}

export interface NotificationList {
  items: NotificationItem[];
  counts: { all: number; mentions: number; approvals: number; unread: number };
  unread: number;
  next_before: string | null;
}

/**
 * The list after one notification is opened: that row read, and the unread total one lower in
 * BOTH places it travels (`unread` and `counts.unread`), so the badge and the panel's header
 * never disagree. A row already read changes nothing.
 */
export function markOpened(list: NotificationList, id: string): NotificationList {
  const row = list.items.find((i) => i.id === id);
  if (!row || row.read) return list;
  const unread = Math.max(0, list.unread - 1);
  return {
    ...list,
    items: list.items.map((i) => (i.id === id ? { ...i, read: true } : i)),
    unread,
    counts: { ...list.counts, unread: Math.max(0, list.counts.unread - 1) },
  };
}

export interface NotificationPref {
  kind: PrefKind;
  in_app: boolean;
  email: boolean;
  /** An approval request is always in the app. */
  locked: boolean;
}

export type ActivityType =
  | 'plano'
  | 'sitio'
  | 'comentario'
  | 'hilo_resuelto'
  | 'gasto'
  | 'acceso'
  | 'propuesta'
  | 'lienzo'
  | 'proyecto';
export const ACTIVITY_TYPES: readonly ActivityType[] = [
  'plano',
  'sitio',
  'comentario',
  'hilo_resuelto',
  'gasto',
  'acceso',
  'propuesta',
  'lienzo',
  'proyecto',
];

export interface ActivityItem {
  id: string;
  at: string;
  actor: PersonRef | null;
  via: string;
  action: string;
  type: ActivityType;
  entity: { kind: string; ref: string | null; label: string | null };
  detail: Record<string, string>;
  pending: boolean;
}

/** `GET /projects/{ref}/changes?since=`: what OTHER people did while a client was disconnected. */
export interface ProjectChanges {
  /** Capped at 999 by the server. */
  count: number;
  /** Live kinds (`liveMap.ts`) those changes touched. */
  kinds: string[];
  by: { member_id: string; name: string }[];
  /** The server's now, to chain the next ask. */
  until: string;
}

export interface ActivityPage {
  items: ActivityItem[];
  counts: Record<'all' | ActivityType, number>;
  next: string | null;
}

// ── @mentions ───────────────────────────────────────────────────────────────

const MENTION = /@\[([^\]\n]{1,120})\]\(([0-9a-fA-F-]{36})\)/g;

export type Segment =
  | { type: 'text'; text: string }
  | { type: 'mention'; name: string; memberId: string; me: boolean };

/** The body as a list of plain text and mentions, in order. `me` marks the ones that name you. */
export function mentionSegments(body: string, meId: string | null): Segment[] {
  const out: Segment[] = [];
  let last = 0;
  for (const match of body.matchAll(MENTION)) {
    const at = match.index ?? 0;
    if (at > last) out.push({ type: 'text', text: body.slice(last, at) });
    const memberId = (match[2] ?? '').toLowerCase();
    out.push({
      type: 'mention',
      name: match[1] ?? '',
      memberId,
      me: meId !== null && memberId === meId.toLowerCase(),
    });
    last = at + match[0].length;
  }
  if (last < body.length) out.push({ type: 'text', text: body.slice(last) });
  return out;
}

/** The body as someone reads it: each mark becomes `@Name`. */
export function plainText(body: string): string {
  return body.replace(MENTION, (_m, name: string) => `@${name}`);
}

export interface Candidate {
  member_id: string;
  name: string | null;
  email: string;
  role: string;
}

/** The text after the `@` the caret is in (an `@` at the start or after a space), or null. */
export function mentionQuery(text: string, caret: number): { query: string; start: number } | null {
  const before = text.slice(0, caret);
  const at = before.lastIndexOf('@');
  if (at < 0) return null;
  if (at > 0 && !/\s/.test(before[at - 1] ?? '')) return null;
  const query = before.slice(at + 1);
  if (/[\s[\]()]/.test(query)) return null;
  return { query, start: at };
}

const fold = (s: string) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase();

/** People who match what was typed after `@`, by name or email, accents ignored; yourself last. */
export function filterCandidates(
  people: readonly Candidate[],
  query: string,
  meId: string | null,
): Candidate[] {
  const q = fold(query);
  return people
    .filter((p) => p.role !== 'client')
    .filter((p) => !q || fold(p.name ?? '').includes(q) || fold(p.email).includes(q))
    .sort((a, b) => Number(a.member_id === meId) - Number(b.member_id === meId));
}

/** Replaces the `@query` at the caret with the mention mark and a space; returns the new caret. */
export function insertMention(
  text: string,
  caret: number,
  person: { member_id: string; name: string | null; email: string },
): { text: string; caret: number } {
  const q = mentionQuery(text, caret);
  if (!q) return { text, caret };
  const name = (person.name ?? person.email.split('@')[0] ?? '').replace(/[[\]()]/g, '');
  const mark = `@[${name}](${person.member_id}) `;
  const next = text.slice(0, q.start) + mark + text.slice(caret);
  return { text: next, caret: q.start + mark.length };
}

// ── Time ────────────────────────────────────────────────────────────────────

type Loc = 'es' | 'en';

/** «hace 8 min» / «8 min ago», up to a week; after that the date. */
export function relativeTime(iso: string, now: Date, locale: Loc): string {
  const diff = (new Date(iso).getTime() - now.getTime()) / 1000;
  const rtf = new Intl.RelativeTimeFormat(locale, { numeric: 'always', style: 'short' });
  const abs = Math.abs(diff);
  if (abs < 60) return rtf.format(Math.round(diff), 'second');
  if (abs < 3600) return rtf.format(Math.round(diff / 60), 'minute');
  if (abs < 86400) return rtf.format(Math.round(diff / 3600), 'hour');
  if (abs < 7 * 86400) return rtf.format(Math.round(diff / 86400), 'day');
  return new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short' }).format(new Date(iso));
}

/** `YYYY-MM-DD` of an instant in a time zone (the viewer's own by default). */
export function dayKey(iso: string | Date, timeZone?: string): string {
  const d = typeof iso === 'string' ? new Date(iso) : iso;
  return new Intl.DateTimeFormat('en-CA', {
    timeZone,
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).format(d);
}

// ── Grouping ────────────────────────────────────────────────────────────────

export interface Group<T> {
  key: 'today' | 'before';
  items: T[];
}

/** The bell's two groups: today and before. Order inside each group is kept (newest first). */
export function groupToday<T extends { created_at: string }>(
  items: readonly T[],
  now: Date,
  timeZone?: string,
): Group<T>[] {
  const today = dayKey(now, timeZone);
  const t = items.filter((i) => dayKey(i.created_at, timeZone) === today);
  const b = items.filter((i) => dayKey(i.created_at, timeZone) !== today);
  return [
    ...(t.length ? [{ key: 'today' as const, items: t }] : []),
    ...(b.length ? [{ key: 'before' as const, items: b }] : []),
  ];
}

export interface DayGroup<T> {
  day: string;
  kind: 'today' | 'yesterday' | 'date';
  items: T[];
}

/** Activity by day, newest first; «today» and «yesterday» are named, the rest carry their date. */
export function groupByDay<T extends { at: string }>(
  items: readonly T[],
  now: Date,
  timeZone?: string,
): DayGroup<T>[] {
  const today = dayKey(now, timeZone);
  const yesterday = dayKey(new Date(now.getTime() - 86400_000), timeZone);
  const groups: DayGroup<T>[] = [];
  for (const item of items) {
    const day = dayKey(item.at, timeZone);
    const last = groups.at(-1);
    if (last && last.day === day) last.items.push(item);
    else
      groups.push({
        day,
        kind: day === today ? 'today' : day === yesterday ? 'yesterday' : 'date',
        items: [item],
      });
  }
  return groups;
}

/** «24 NOV» for a `YYYY-MM-DD`, in the language of the page. */
export function dayLabel(day: string, locale: Loc): string {
  const [y, m, d] = day.split('-').map(Number);
  return new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', timeZone: 'UTC' })
    .format(new Date(Date.UTC(y ?? 1970, (m ?? 1) - 1, d ?? 1)))
    .replace('.', '')
    .toUpperCase();
}

// ── Filters ─────────────────────────────────────────────────────────────────

export type ThreadFilter = 'open' | 'mine' | 'mentions';

export interface PanelThreads {
  list: ThreadOut[];
  resolved: ThreadOut[];
  counts: Record<ThreadFilter, number>;
}

/** What the comments panel shows: the unresolved ones by chip, resolved and archived folded apart. */
export function panelThreads(
  threads: readonly ThreadOut[],
  filter: ThreadFilter,
  meId: string | null,
): PanelThreads {
  const live = threads.filter((t) => t.status === 'open');
  const mine = live.filter((t) => meId !== null && t.created_by?.member_id === meId);
  const mentions = live.filter((t) => t.mentions_me);
  const list = filter === 'open' ? live : filter === 'mine' ? mine : mentions;
  return {
    list,
    resolved: threads.filter((t) => t.status !== 'open'),
    counts: { open: live.length, mine: mine.length, mentions: mentions.length },
  };
}

export type BellFilter = 'all' | 'mentions' | 'approvals';

/** Whether a notification belongs to a chip of the bell. */
export function inBellFilter(item: Pick<NotificationItem, 'kind'>, filter: BellFilter): boolean {
  if (filter === 'all') return true;
  if (filter === 'mentions') return item.kind === 'mention';
  return item.kind === 'approval_request' || item.kind === 'approval_result';
}

// ── Pins ────────────────────────────────────────────────────────────────────

/** Thread kinds whose canvas card stands for a row: the card carries the pin (same names as the canvas). */
export type NodeAnchorType = 'location' | 'permit' | 'document' | 'voice_block' | 'part';
const NODE_ANCHOR_TYPES: readonly string[] = [
  'location',
  'permit',
  'document',
  'voice_block',
  'part',
];

export type PinAnchor =
  | { kind: 'shot'; code: string }
  | { kind: 'node'; type: NodeAnchorType; ref: string; label?: string }
  | { kind: 'canvas'; x: number; y: number };

export interface Pin {
  id: string;
  anchor: PinAnchor;
  initials: string;
  color: number;
  count: number;
  status: 'open' | 'resolved';
  unread: boolean;
}

/** Where a thread hangs on the canvas: its card (a shot by code, another row by id) or its spot. */
export function anchorOfThread(t: Pick<ThreadOut, 'anchor'>): PinAnchor | null {
  const a = t.anchor;
  if (a.kind === 'canvas')
    return a.x !== null && a.y !== null ? { kind: 'canvas', x: a.x, y: a.y } : null;
  if (a.kind === 'shot') return a.label ? { kind: 'shot', code: a.label } : null;
  if (a.target_id && NODE_ANCHOR_TYPES.includes(a.kind))
    return {
      kind: 'node',
      type: a.kind as NodeAnchorType,
      ref: a.target_id,
      ...(a.label ? { label: a.label } : {}),
    };
  return null;
}

/** The body of the request that creates a thread at `anchor`: a row anchors to its row, never to a spot. */
export function createInputFor(
  anchor: PinAnchor,
  body: string,
): {
  anchor_kind: AnchorKind;
  body: string;
  target_ref?: string;
  canvas_x?: number;
  canvas_y?: number;
} {
  if (anchor.kind === 'shot') return { anchor_kind: 'shot', target_ref: anchor.code, body };
  if (anchor.kind === 'node') return { anchor_kind: anchor.type, target_ref: anchor.ref, body };
  return { anchor_kind: 'canvas', canvas_x: anchor.x, canvas_y: anchor.y, body };
}

/**
 * The canvas pins of the threads: shots by their code and other rows (places, permits, documents,
 * voice blocks, parts) by their id (their pin sits on the card), empty spots by position. Archived
 * threads and those whose card is not on the board draw no pin (the canvas skips a row it does not
 * have; the panel lists them). The colour is the author's, from their id, and never a state.
 */
export function pinsFromThreads(
  threads: readonly ThreadOut[],
  onBoardShotCodes: ReadonlySet<string>,
): Pin[] {
  const pins: Pin[] = [];
  for (const t of threads) {
    if (t.status === 'archived') continue;
    const first = t.comments.find((c) => !c.deleted) ?? t.comments[0];
    const author = t.created_by ?? first?.author ?? null;
    const base = {
      id: t.id,
      initials: initialsOf(author?.name ?? null),
      color: colorSlot(author?.member_id ?? t.id),
      count: t.comments.filter((c) => !c.deleted).length,
      status: t.status === 'resolved' ? ('resolved' as const) : ('open' as const),
      unread: Boolean(t.unread),
    };
    const anchor = anchorOfThread(t);
    if (!anchor) continue;
    if (anchor.kind === 'shot' && !onBoardShotCodes.has(anchor.code)) continue;
    pins.push({ ...base, anchor });
  }
  return pins;
}

/** Threads of one sheet field, for the marker next to it: counts of open and resolved. */
export function fieldMarkers(
  threads: readonly ThreadOut[],
): Map<string, { open: number; resolved: number; first: ThreadOut }> {
  const out = new Map<string, { open: number; resolved: number; first: ThreadOut }>();
  for (const t of threads) {
    if (t.status === 'archived') continue;
    const key = t.anchor.field ?? '';
    const cur = out.get(key) ?? { open: 0, resolved: 0, first: t };
    if (t.status === 'open') cur.open += 1;
    else cur.resolved += 1;
    out.set(key, cur);
  }
  return out;
}

/** Money of an approval request: «0,90 $» from the `cost` and `unit` of its payload. */
export function requestCost(payload: Record<string, unknown>, locale: Loc): string | null {
  const cost = Number(payload.cost);
  if (!Number.isFinite(cost)) return null;
  const unit = typeof payload.unit === 'string' ? payload.unit : 'USD';
  return new Intl.NumberFormat(locale, { style: 'currency', currency: unit }).format(cost);
}
