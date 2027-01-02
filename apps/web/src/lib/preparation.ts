// SPDX-License-Identifier: AGPL-3.0-or-later
// The pure parts of the Preparation screen: tabs, grouping, counters, date text, undo payloads and
// the drafts of the two sheets. Days are calendar days (`YYYY-MM-DD`), computed and formatted in
// UTC; only «today» depends on a zone, and it is the project's.
import type { Locale } from './i18n/index.ts';
import type {
  ChecklistRow,
  ImageRelease,
  Permit,
  PermitKind,
  PermitPatch,
  PermitStatus,
  PersonPatch,
  PersonRole,
  ProjectKind,
  ProjectPerson,
  Shot,
} from './types.ts';

export const TABS = ['permits', 'people', 'lists'] as const;
export type Tab = (typeof TABS)[number];

/** Links without a query (the bell, the bulk bar) mean the permits. */
export const parseTab = (value: string | null | undefined): Tab =>
  (TABS as readonly string[]).includes(value ?? '') ? (value as Tab) : 'permits';

// ── Permits ─────────────────────────────────────────────────────────────────

export const PERMIT_STATUSES: readonly PermitStatus[] = [
  'not_requested',
  'requested',
  'granted',
  'denied',
  'not_needed',
];
export const PERMIT_KINDS: readonly PermitKind[] = ['place', 'drone', 'image_rights', 'other'];

export type PermitGroupKey = 'unrequested' | 'waiting' | 'resolved';

export interface PermitRow extends Permit {
  shots: string[];
}

/** Each permit with the codes of the shots that need it, in shot order. */
export function permitRows(permits: readonly Permit[], shots: readonly Shot[]): PermitRow[] {
  return permits.map((permit) => ({
    ...permit,
    shots: shots.filter((s) => s.permits.includes(permit.entity)).map((s) => s.code),
  }));
}

const groupOf = (status: string): PermitGroupKey =>
  status === 'not_requested' ? 'unrequested' : status === 'requested' ? 'waiting' : 'resolved';

export interface PermitGroup {
  key: PermitGroupKey;
  rows: PermitRow[];
  /** Distinct shots the group's permits are needed for. */
  shots: number;
}

/** The three groups in order, without the empty ones. A denied permit leads «resolved». */
export function groupPermits(rows: readonly PermitRow[]): PermitGroup[] {
  return (['unrequested', 'waiting', 'resolved'] as const).flatMap((key) => {
    const own = rows.filter((r) => groupOf(r.status) === key);
    if (own.length === 0) return [];
    if (key === 'resolved')
      own.sort((a, b) => Number(b.status === 'denied') - Number(a.status === 'denied'));
    return [{ key, rows: own, shots: new Set(own.flatMap((r) => r.shots)).size }];
  });
}

/** Shots marked «with permit» that no permit covers. */
export const shotsMissingPermit = (shots: readonly Shot[]): string[] =>
  shots.filter((s) => s.reality.status === 'permit' && s.permits.length === 0).map((s) => s.code);

/** The date a row shows: when it was asked while waiting, the day it covers once granted. */
export function permitDate(permit: Permit): { key: 'requestedOn' | 'onDate'; day: string } | null {
  if (permit.status === 'requested' && permit.requested_on)
    return { key: 'requestedOn', day: permit.requested_on };
  if (permit.status === 'granted' && permit.on_date) return { key: 'onDate', day: permit.on_date };
  return null;
}

// ── Undo ────────────────────────────────────────────────────────────────────

export interface PermitItem {
  id: string;
  status?: PermitStatus;
  requested_on?: string | null;
}

/** Only the status goes forward: the server stamps «requested on». */
export const permitBulk = (rows: readonly Permit[], status: PermitStatus): PermitItem[] =>
  rows.filter((r) => r.status !== status).map((r) => ({ id: r.id, status }));

/** `requested_on` is always present, `null` included: absent, the server would stamp today again. */
export const permitUndo = (before: readonly Permit[], items: readonly PermitItem[]): PermitItem[] =>
  items.flatMap(({ id }) => {
    const old = before.find((r) => r.id === id);
    return old
      ? [{ id, status: old.status as PermitStatus, requested_on: old.requested_on ?? null }]
      : [];
  });

export interface ReleaseItem {
  id: string;
  image_release: ImageRelease;
}

/** The people on camera whose release nobody has asked for. Shared contacts are left out. */
export const releasesToRequest = (people: readonly ProjectPerson[]): ReleaseItem[] =>
  people
    .filter(
      (p) => p.role === 'character' && !p.workspace_level && p.image_release === 'not_requested',
    )
    .map((p) => ({ id: p.id, image_release: 'requested' }));

export const releaseUndo = (
  before: readonly ProjectPerson[],
  items: readonly ReleaseItem[],
): ReleaseItem[] =>
  items.flatMap(({ id }) => {
    const old = before.find((p) => p.id === id);
    return old ? [{ id, image_release: old.image_release }] : [];
  });

// ── People ──────────────────────────────────────────────────────────────────

export const PERSON_ROLES: readonly PersonRole[] = [
  'character',
  'crew',
  'guide',
  'contact',
  'client',
];
export const RELEASES: readonly ImageRelease[] = [
  'not_requested',
  'requested',
  'granted',
  'denied',
  'not_needed',
];

export type PeopleGroupKey = 'camera' | 'crew' | 'contacts';

const peopleGroup = (role: PersonRole): PeopleGroupKey =>
  role === 'character' ? 'camera' : role === 'crew' ? 'crew' : 'contacts';

export function groupPeople(
  people: readonly ProjectPerson[],
): { key: PeopleGroupKey; people: ProjectPerson[] }[] {
  return (['camera', 'crew', 'contacts'] as const).flatMap((key) => {
    const own = people.filter((p) => peopleGroup(p.role) === key);
    return own.length ? [{ key, people: own }] : [];
  });
}

const signed = (release: ImageRelease) => release === 'granted' || release === 'not_needed';

export const unsignedReleases = (people: readonly ProjectPerson[]): number =>
  people.filter((p) => p.role === 'character' && !signed(p.image_release)).length;

/** What the «shots» column says: none, all, the codes, or how many when they would not fit. */
export type ShotsSummary =
  | { kind: 'none' }
  | { kind: 'all' }
  | { kind: 'codes'; codes: string[] }
  | { kind: 'count'; n: number };

export function shotsSummary(codes: readonly string[], total: number): ShotsSummary {
  if (codes.length === 0) return { kind: 'none' };
  if (total > 1 && codes.length === total) return { kind: 'all' };
  if (codes.length > 6) return { kind: 'count', n: codes.length };
  return { kind: 'codes', codes: [...codes] };
}

// ── Lists ───────────────────────────────────────────────────────────────────

export type ShownList = 'before_leaving' | 'sounds';

/** A photo shoot records no sound. */
export const shownLists = (kind: ProjectKind): ShownList[] =>
  kind === 'photo' ? ['before_leaving'] : ['before_leaving', 'sounds'];

export const listRows = (rows: readonly ChecklistRow[], list: ShownList): ChecklistRow[] =>
  rows.filter((r) => r.list === list).sort((a, b) => a.order - b.order);

export const undoneLines = (rows: readonly ChecklistRow[], kind: ProjectKind): number =>
  shownLists(kind)
    .flatMap((list) => listRows(rows, list))
    .filter((r) => !r.done).length;

/** `ids` with the one at `from` moved to `to`; unchanged when `to` is outside. */
export function moved(ids: readonly string[], from: number, to: number): string[] {
  const out = [...ids];
  if (from < 0 || from >= out.length || to < 0 || to >= out.length) return out;
  const [id] = out.splice(from, 1);
  out.splice(to, 0, id as string);
  return out;
}

/** The rows with the ones just made; a line that was already there is not repeated. */
export function withLines<T extends { id: string }>(rows: readonly T[], made: readonly T[]): T[] {
  return [...rows, ...made.filter((m) => !rows.some((r) => r.id === m.id))];
}

/** Whether a list already has that line, whatever the case it was written in. */
export const isOnList = (
  rows: readonly Pick<ChecklistRow, 'list' | 'text'>[],
  list: ChecklistRow['list'],
  text: string,
): boolean => {
  const typed = text.trim().toLocaleLowerCase();
  return rows.some((r) => r.list === list && r.text.trim().toLocaleLowerCase() === typed);
};

/** The order after a deleted line comes back under a new id, where it was. */
export function restoredOrder(before: readonly string[], old: string, now: string): string[] {
  return before.map((id) => (id === old ? now : id));
}

// ── Dates ───────────────────────────────────────────────────────────────────

const DAY_MS = 86_400_000;
const at = (day: string) => new Date(`${day}T00:00:00Z`);
export const addDays = (day: string, n: number): string =>
  new Date(at(day).getTime() + n * DAY_MS).toISOString().slice(0, 10);
export const daysBetween = (from: string, to: string): number =>
  Math.round((at(to).getTime() - at(from).getTime()) / DAY_MS);

/** Today in the project's timezone, as a calendar day. */
export function todayIn(timezone: string | null | undefined, now = new Date()): string {
  const format = (zone: string) =>
    new Intl.DateTimeFormat('en-CA', {
      timeZone: zone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(now);
  try {
    return format(timezone || 'UTC');
  } catch {
    return format('UTC');
  }
}

export interface ShootDates {
  from: string;
  to: string;
}

/** A project with only one end set shoots that one day. */
export function shootDates(
  from: string | null | undefined,
  to: string | null | undefined,
): ShootDates | null {
  const first = from || to;
  if (!first) return null;
  return { from: first, to: to && to > first ? to : first };
}

export type Countdown =
  | { kind: 'before'; days: number }
  | { kind: 'today' }
  | { kind: 'during'; day: number }
  | { kind: 'after'; days: number };

export function countdown(dates: ShootDates, today: string): Countdown {
  if (today < dates.from) return { kind: 'before', days: daysBetween(today, dates.from) };
  if (today > dates.to) return { kind: 'after', days: daysBetween(dates.to, today) };
  if (today === dates.from) return { kind: 'today' };
  return { kind: 'during', day: daysBetween(dates.from, today) + 1 };
}

export const shootLength = (dates: ShootDates): number => daysBetween(dates.from, dates.to) + 1;

function parts(locale: Locale, day: string, options: Intl.DateTimeFormatOptions) {
  const out: Record<string, string> = {};
  const format = new Intl.DateTimeFormat(locale, { ...options, timeZone: 'UTC' });
  for (const part of format.formatToParts(at(day))) out[part.type] = part.value;
  return out;
}

/** «viernes 15 de enero»; `short` gives «vie 15». The month and year are optional. */
export function longDay(
  locale: Locale,
  day: string,
  { month = true, year = false, short = false } = {},
): string {
  const p = parts(locale, day, {
    weekday: short ? 'short' : 'long',
    day: 'numeric',
    month: 'long',
    year: 'numeric',
  });
  const head = `${p.weekday} ${p.day}`;
  if (!month) return head;
  const joined = locale === 'es' ? `${head} de ${p.month}` : `${head} ${p.month}`;
  if (!year) return joined;
  return locale === 'es' ? `${joined} de ${p.year}` : `${joined} ${p.year}`;
}

/** The two ends of a range: the month is said once when both share it, the year when not this one. */
export function rangeWords(
  locale: Locale,
  dates: ShootDates,
  today: string,
  short = false,
): { from: string; to: string } {
  const sameMonth = dates.from.slice(0, 7) === dates.to.slice(0, 7);
  const year =
    dates.from.slice(0, 4) !== today.slice(0, 4) && dates.from.slice(0, 4) !== nextYear(today);
  const single = dates.from === dates.to;
  return {
    from: longDay(locale, dates.from, { month: single || !sameMonth, year: single && year, short }),
    to: longDay(locale, dates.to, { year, short }),
  };
}

const nextYear = (day: string) => String(Number(day.slice(0, 4)) + 1);

/** «28 dic». */
export function shortDay(locale: Locale, day: string): string {
  const p = parts(locale, day, { day: 'numeric', month: 'short' });
  return `${p.day} ${(p.month ?? '').replace('.', '')}`;
}

/** Shots whose own dates keep them where they are when the shoot moves. */
export const shotsWithOwnDates = (shots: readonly Shot[]): string[] =>
  shots.filter((s) => (s.window?.dates?.length ?? 0) > 0).map((s) => s.code);

// ── The range calendar ──────────────────────────────────────────────────────

/**
 * What picking `day` makes of the dates: a first click is a single day, a later one on a single day
 * closes the range, and anything else starts again.
 */
export function pickDay(current: ShootDates | null, day: string): ShootDates {
  if (current && current.from === current.to && day > current.from)
    return { from: current.from, to: day };
  return { from: day, to: day };
}

/** The first day of the month `n` months away. */
export function addMonths(day: string, n: number): string {
  const date = at(`${day.slice(0, 7)}-01`);
  date.setUTCMonth(date.getUTCMonth() + n);
  return date.toISOString().slice(0, 10);
}

/** The month of `day` as weeks that start on Monday; `null` outside the month. */
export function monthGrid(day: string): (string | null)[][] {
  const first = `${day.slice(0, 7)}-01`;
  const lead = (at(first).getUTCDay() + 6) % 7;
  const length = daysBetween(first, addMonths(first, 1));
  const cells: (string | null)[] = Array.from({ length: lead }, () => null);
  for (let i = 0; i < length; i += 1) cells.push(addDays(first, i));
  while (cells.length % 7 !== 0) cells.push(null);
  return Array.from({ length: cells.length / 7 }, (_, w) => cells.slice(w * 7, w * 7 + 7));
}

export const monthTitle = (locale: Locale, day: string): string => {
  const p = parts(locale, day, { month: 'long', year: 'numeric' });
  const text = locale === 'es' ? `${p.month} de ${p.year}` : `${p.month} ${p.year}`;
  return text.charAt(0).toLocaleUpperCase(locale) + text.slice(1);
};

/** Monday to Sunday, narrow («L M X J V S D»). */
export const weekdayNames = (locale: Locale): { narrow: string; long: string }[] =>
  Array.from({ length: 7 }, (_, i) => {
    const day = addDays('2024-01-01', i); // a Monday
    const narrow = parts(locale, day, { weekday: 'narrow' }).weekday ?? '';
    return { narrow, long: parts(locale, day, { weekday: 'long' }).weekday ?? '' };
  });

// ── The sheets ──────────────────────────────────────────────────────────────

export interface PermitDraft {
  entity: string;
  kind: PermitKind;
  status: PermitStatus;
  requested_on: string;
  on_date: string;
  scope: string;
  contact: string;
  notes: string;
  shots: string[];
}

export const emptyPermit = (shots: string[] = []): PermitRow => ({
  id: '',
  updated_at: '',
  entity: '',
  scope: null,
  kind: 'place',
  contact: null,
  status: 'not_requested',
  requested_on: null,
  on_date: null,
  notes: null,
  shots,
});

export const permitDraft = (row: PermitRow): PermitDraft => ({
  entity: row.entity,
  kind: (row.kind ?? 'place') as PermitKind,
  status: row.status as PermitStatus,
  requested_on: row.requested_on ?? '',
  on_date: row.on_date ?? '',
  scope: row.scope ?? '',
  contact: row.contact ?? '',
  notes: row.notes ?? '',
  shots: row.shots,
});

export interface PersonDraft {
  name: string;
  role: PersonRole;
  image_release: ImageRelease;
  contact: string;
  notes: string;
  shots: string[];
}

export const emptyPerson = (): ProjectPerson => ({
  id: '',
  name: '',
  role: 'character',
  planned: true,
  contact: null,
  notes: null,
  image_release: 'not_requested',
  workspace_level: false,
  shots: [],
});

export const personDraft = (row: ProjectPerson): PersonDraft => ({
  name: row.name,
  role: row.role,
  image_release: row.image_release,
  contact: row.contact ?? '',
  notes: row.notes ?? '',
  shots: row.shots,
});

/** Text fields that are stored as `null` when empty. */
const NULLABLE = new Set(['requested_on', 'on_date', 'contact', 'notes']);

/** One changed field of a sheet as a patch; `null` when it cannot be saved as it is (no name). */
export function fieldPatch<D extends object>(
  field: keyof D & string,
  draft: D,
  base: D,
): Record<string, unknown> | null {
  const value = draft[field];
  if (JSON.stringify(value) === JSON.stringify(base[field])) return {};
  if (typeof value !== 'string') return { [field]: value };
  const text = value.trim();
  if (!text && (field === 'entity' || field === 'name')) return null;
  return { [field]: !text && NULLABLE.has(field) ? null : text };
}

/** The body that creates the permit of a sheet; dates left empty are not sent. */
export function permitBody(draft: PermitDraft): PermitPatch & { entity: string } {
  return {
    entity: draft.entity.trim(),
    kind: draft.kind,
    status: draft.status,
    scope: draft.scope.trim(),
    contact: draft.contact.trim() || null,
    notes: draft.notes.trim() || null,
    shots: draft.shots,
    ...(draft.requested_on ? { requested_on: draft.requested_on } : {}),
    ...(draft.on_date ? { on_date: draft.on_date } : {}),
  };
}

export function personBody(draft: PersonDraft): PersonPatch & { name: string } {
  return {
    name: draft.name.trim(),
    role: draft.role,
    image_release: draft.image_release,
    contact: draft.contact.trim() || null,
    notes: draft.notes.trim() || null,
  };
}
