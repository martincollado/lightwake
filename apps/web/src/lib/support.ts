// SPDX-License-Identifier: AGPL-3.0-or-later
// Support tickets in the studio (ADR-046 · E103): what `/v1/support` answers and the pure helpers
// the pages share (which badge a ticket wears, the context frozen with a new one). A ticket is the
// PERSON's: nobody else in the workspace sees it. Without a desk (Community) the studio offers the
// instance's contact address instead of the form.

export const SUPPORT_KINDS = ['problem', 'idea', 'question'] as const;
export type SupportKind = (typeof SUPPORT_KINDS)[number];
export type SupportStatus = 'new' | 'in_progress' | 'resolved';

/** Same limits as the API (`services.support`). */
export const MAX_SUBJECT = 120;
export const MAX_BODY = 4000;

export interface SupportDesk {
  available: boolean;
}

export interface SupportTicket {
  id: string;
  kind: SupportKind;
  subject: string;
  status: SupportStatus;
  created_at: string;
  last_activity_at: string;
  messages: number;
  /** Staff wrote last and the person has not opened the thread since (the list's dot). */
  unread: boolean;
  /** The first line of the first message (empty from a desk that does not send it). */
  preview?: string;
  /** The studio page it was opened from. */
  path?: string | null;
}

export interface SupportMessage {
  id: string;
  sender: 'user' | 'staff';
  body: string;
  created_at: string;
}

export interface SupportThread {
  ticket: SupportTicket;
  messages: SupportMessage[];
}

/** The badge of a ticket: an answer waiting outranks the status (E103a «Te han contestado»). */
export type SupportBadge = 'answered' | SupportStatus;

/** In the list: the desk says whether staff's last answer is still unread. */
export function listBadge(ticket: Pick<SupportTicket, 'status' | 'unread'>): SupportBadge {
  return ticket.unread && ticket.status !== 'resolved' ? 'answered' : ticket.status;
}

/**
 * In the thread: opening it has just marked it read, so `unread` is always false there. The badge
 * says whether the person owes the next word: staff wrote last on a ticket that is still open.
 */
export function threadBadge(thread: SupportThread): SupportBadge {
  const last = thread.messages.at(-1);
  return last?.sender === 'staff' && thread.ticket.status !== 'resolved'
    ? 'answered'
    : thread.ticket.status;
}

/** Tone of each badge (E103a): an answer waiting is the accent, in progress blue, resolved green. */
export const BADGE_TONE: Record<SupportBadge, string> = {
  answered: 'border-accent/60 text-accent',
  in_progress: 'border-info/60 text-info',
  new: 'border-control-border text-fg',
  resolved: 'border-ok/60 text-ok',
};

/**
 * Where a «Escribir a soporte» link came from, kept so the ticket says which page it was opened
 * on: only a path inside the studio (never a full URL), and never the support pages themselves.
 */
export function fromPath(value: string | null | undefined): string | null {
  if (!value) return null;
  const path = value.trim().slice(0, 300);
  if (!path.startsWith('/') || path.startsWith('//') || path.startsWith('/cuenta/soporte'))
    return null;
  return path;
}

/** A client has no bell (`notifications._me` wants a viewer), so staff's answer could not reach them. */
export function canWriteSupport(me: { role?: string | null } | null): boolean {
  return me?.role !== 'client';
}

/** Where support lives in the studio (E103): the list, the form and one thread. */
export const SUPPORT_HOME = '/cuenta/soporte';
export const SUPPORT_NEW = '/cuenta/soporte/nueva';

/**
 * Pages that bring a signed-out person back after signing in (E101f: «Escribir a soporte» from the
 * public help goes to Entrar and returns to the form). Only support's own pages: the rest of the
 * studio keeps landing on the home page, as before.
 */
export function returnsAfterSignIn(path: string): boolean {
  return path === SUPPORT_HOME || path.startsWith(`${SUPPORT_HOME}/`);
}

/**
 * When a message was written, as the thread shows it (E103c): `hoy · 10:05`, else `3 dic · 18:20`.
 * `today` is the catalogue's word; the day is the reader's (the runtime zone, or `timeZone`).
 */
export function messageWhen(
  iso: string,
  now: Date,
  locale: 'es' | 'en',
  today: string,
  timeZone?: string,
): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  const day = (d: Date) =>
    new Intl.DateTimeFormat('en-CA', {
      timeZone,
      year: 'numeric',
      month: '2-digit',
      day: '2-digit',
    }).format(d);
  const clock = new Intl.DateTimeFormat(locale, {
    hour: '2-digit',
    minute: '2-digit',
    hour12: false,
    timeZone,
  }).format(date);
  const label =
    day(date) === day(now)
      ? today
      : new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', timeZone })
          .format(date)
          .replace(/\./g, '');
  return `${label} · ${clock}`;
}

/** A date such as `3 dic` / `Dec 3` (the thread's «abierta el …»). */
export function shortDay(iso: string, locale: 'es' | 'en', timeZone?: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return '';
  return new Intl.DateTimeFormat(locale, { day: 'numeric', month: 'short', timeZone })
    .format(date)
    .replace(/\./g, '');
}
