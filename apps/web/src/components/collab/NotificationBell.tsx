// SPDX-License-Identifier: AGPL-3.0-or-later
// The bell (DESIGN.md §6g · E78, M78a): a 44 px circle with the unread count and a panel of
// notifications grouped «Hoy / Antes», filtered Todo / Menciones / Aprobaciones. A spend request
// shows «Aprobar y generar · coste» and «Rechazar» inline, only to the owner it was sent to. On a
// phone the panel is a whole screen. The bell refreshes by itself: the live event of the person's
// own socket, a poll every minute while the page is visible, and when it comes back to the front.
// A 401 ends the polling: an expired session would otherwise ask again every minute for ever.
import {
  ArrowRight,
  AtSign,
  Bell,
  BellOff,
  Check,
  CheckCheck,
  CircleDollarSign,
  Diamond,
  LifeBuoy,
  Megaphone,
  Reply,
  Settings,
  UserCheck,
  X,
} from 'lucide-react';
import { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { browserApi } from '../../lib/api.ts';
import { pollWhileVisible, sessionGone } from '../../lib/bellPoll.ts';
import {
  type AnnouncementSeverity,
  type BellFilter,
  groupToday,
  markOpened,
  type NotificationItem,
  type NotificationKind,
  type NotificationList,
  relativeTime,
  requestCost,
} from '../../lib/collab.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { PersonAvatar } from '../access/Avatar.tsx';
import { useLiveRefresh } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { type CollabCopy, errorText } from './shared.ts';

const KIND_ICON: Record<NotificationKind, typeof AtSign> = {
  mention: AtSign,
  reply: Reply,
  approval_request: CircleDollarSign,
  approval_result: CircleDollarSign,
  access_granted: UserCheck,
  proposal_accepted: Diamond,
  announcement: Megaphone,
  support_reply: LifeBuoy,
};
const KIND_TONE: Record<NotificationKind, string> = {
  mention: 'text-fg-muted',
  reply: 'text-fg-muted',
  approval_request: 'text-warn',
  approval_result: 'text-fg-muted',
  access_granted: 'text-fg-muted',
  proposal_accepted: 'text-ok',
  announcement: 'text-info',
  support_reply: 'text-accent',
};
/** A notice takes the colour of its severity: «aviso» in amber (E103d), critical in red. */
const SEVERITY_TONE: Record<AnnouncementSeverity, string> = {
  info: 'text-info',
  warn: 'text-warn',
  critical: 'text-destructive',
};

/** The colour of a row's icon and meta line. */
export function notificationTone(item: NotificationItem): string {
  if (item.kind === 'announcement') {
    const severity = str(item.payload.severity) as AnnouncementSeverity;
    return SEVERITY_TONE[severity] ?? KIND_TONE.announcement;
  }
  return KIND_TONE[item.kind];
}

/** A text the operator wrote in both languages (`{es, en}`), in the reader's, else the other. */
function localized(value: unknown, locale: 'es' | 'en'): string {
  if (!value || typeof value !== 'object') return '';
  const v = value as Record<string, unknown>;
  return str(v[locale]) || str(v[locale === 'es' ? 'en' : 'es']);
}

/** A path inside the studio, never a full URL (the payload is checked on the way in, and here). */
const studioPath = (v: unknown): string | null => {
  const s = str(v);
  return s.startsWith('/') && !s.startsWith('//') ? s : null;
};

const str = (v: unknown): string => (typeof v === 'string' ? v : '');

/** Where a notification leads: the thing it is about. A phone has no canvas: a shot opens its sheet. */
export function notificationHref(item: NotificationItem): string | null {
  if (item.kind === 'announcement') return studioPath(item.payload.href);
  if (item.kind === 'support_reply') {
    const ticket = str(item.payload.ticket_id);
    return (
      studioPath(item.payload.href) ??
      (ticket ? `/cuenta/soporte/${encodeURIComponent(ticket)}` : '/cuenta/soporte')
    );
  }
  const slug = item.project?.slug;
  if (!slug) return null;
  const base = `/p/${encodeURIComponent(slug)}`;
  const p = item.payload;
  switch (item.kind) {
    case 'mention':
    case 'reply': {
      const kind = str(p.anchor_kind);
      const label = str(p.label);
      if (kind === 'shot' && label) return `${base}/planos/${encodeURIComponent(label)}`;
      if (kind === 'location') return `${base}/sitios`;
      if (kind === 'permit') return `${base}/permisos`;
      return `${base}/lienzo`;
    }
    case 'approval_request':
    case 'approval_result':
      return `${base}/gasto`;
    case 'proposal_accepted':
      return `${base}/lienzo`;
    default:
      return base;
  }
}

/** The headline of a row, from the catalogue. */
export function notificationTitle(
  item: NotificationItem,
  copy: CollabCopy,
  locale: 'es' | 'en',
  own: boolean,
): string {
  const t = copy.titles;
  const name = item.by?.name ?? t.someone;
  const p = item.payload;
  const cost = requestCost(p, locale);
  const what = str(p.label) || str(p.generation_kind);
  const kind = str(p.anchor_kind);
  const where =
    kind && kind !== 'canvas'
      ? `${copy.panel.anchors[kind as keyof typeof copy.panel.anchors] ?? ''} ${str(p.label)}`.trim()
      : '';
  switch (item.kind) {
    case 'mention':
      return where ? fmt(t.mention, { name, where }) : fmt(t.mentionCanvas, { name });
    case 'reply':
      return where ? fmt(t.reply, { name, where }) : fmt(t.replyCanvas, { name });
    case 'approval_request':
      if (own) return cost ? fmt(t.requestOwn, { what, cost }) : fmt(t.requestOwnNoCost, { what });
      return cost ? fmt(t.request, { name, what, cost }) : fmt(t.requestNoCost, { name, what });
    case 'approval_result':
      return fmt(p.status === 'approved' ? t.approved : t.rejected, { name, what });
    case 'access_granted':
      return item.by
        ? fmt(t.accessBy, { name, project: item.project?.title ?? '' })
        : fmt(t.access, { project: item.project?.title ?? '' });
    case 'proposal_accepted':
      return fmt(t.proposal, { name });
    case 'announcement':
      return localized(p.title, locale);
    case 'support_reply':
      return t.supportReply;
  }
}

function excerptOf(item: NotificationItem, copy: CollabCopy, locale: 'es' | 'en'): string {
  const p = item.payload;
  if (item.kind === 'announcement') return localized(p.body, locale);
  if (item.kind === 'support_reply') return str(p.subject) ? `«${str(p.subject)}»` : '';
  if (item.kind === 'mention' || item.kind === 'reply')
    return str(p.excerpt) ? `«${str(p.excerpt)}»` : '';
  if (item.kind === 'access_granted')
    return fmt(copy.roleLine, {
      role: (copy.roles as Record<string, string>)[str(p.role)] ?? str(p.role),
    });
  if (item.kind === 'proposal_accepted') return str(p.summary);
  if (item.kind === 'approval_request') return item.project?.title ?? '';
  return item.project?.title ?? '';
}

function Row({
  item,
  copy,
  locale,
  now,
  busy,
  note,
  onOpen,
  onApprove,
  onReject,
}: {
  item: NotificationItem;
  copy: CollabCopy;
  locale: 'es' | 'en';
  now: Date;
  busy: boolean;
  note: string | null;
  onOpen: (item: NotificationItem) => void;
  onApprove: (item: NotificationItem) => void;
  onReject: (item: NotificationItem) => void;
}) {
  const Icon = KIND_ICON[item.kind];
  const own = item.kind === 'approval_request' && item.payload.own === true;
  const status = str(item.payload.status);
  const cost = requestCost(item.payload, locale);
  const by = item.by;
  const tone = notificationTone(item);
  const operator = item.kind === 'announcement' || item.kind === 'support_reply';
  return (
    <li
      className="border-border border-b last:border-b-0"
      data-testid="notification"
      data-kind={item.kind}
      data-read={item.read}
    >
      <div className="hover:bg-surface-2/50 relative flex gap-3 px-4 py-3">
        <button
          type="button"
          onClick={() => onOpen(item)}
          aria-label={notificationTitle(item, copy, locale, own)}
          className="focus-visible:ring-accent absolute inset-0 outline-none focus-visible:ring-2 focus-visible:ring-inset"
        />
        {operator ? (
          // the operator is nobody in the workspace: its icon stands where a face would (E103d)
          <span
            aria-hidden="true"
            className={cn(
              'bg-surface-2 inline-flex size-8 shrink-0 items-center justify-center rounded-full',
              tone,
            )}
          >
            <Icon className="size-4" />
          </span>
        ) : (
          <span className="relative shrink-0">
            <PersonAvatar id={by?.member_id ?? item.id} name={by?.name ?? null} size={32} />
            <span
              aria-hidden="true"
              className={cn(
                'bg-surface border-border absolute -right-1 -bottom-1 inline-flex size-[18px] items-center justify-center rounded-full border',
                tone,
              )}
            >
              <Icon className="size-2.5" />
            </span>
          </span>
        )}
        <span className="pointer-events-none min-w-0 flex-1">
          <span
            className={cn('block text-sm break-words', item.read ? 'font-normal' : 'font-semibold')}
          >
            {notificationTitle(item, copy, locale, own)}
          </span>
          {excerptOf(item, copy, locale) ? (
            <span className="text-fg-muted mt-0.5 line-clamp-2 block text-sm break-words">
              {excerptOf(item, copy, locale)}
            </span>
          ) : null}
          <span
            className={cn(
              'mt-1 flex flex-wrap items-center gap-x-1.5 font-mono text-[0.6875rem] tracking-[1.2px]',
              tone,
            )}
          >
            <Icon className="size-3" aria-hidden="true" />
            {item.kind === 'approval_request' && status !== 'pending'
              ? status === 'approved'
                ? copy.bell.approved.toUpperCase()
                : copy.bell.rejected.toUpperCase()
              : copy.kinds[item.kind]}
            {item.kind === 'announcement' ? (
              <span className="text-fg-muted">· {copy.bell.operator}</span>
            ) : null}
            <span className="text-fg-muted">
              · {relativeTime(item.created_at, now, locale).toUpperCase()}
            </span>
          </span>
        </span>
        {!item.read ? (
          <span className="bg-accent mt-1.5 size-2.5 shrink-0 rounded-full">
            <span className="sr-only">{copy.bell.unread.replace('{n}', '1')}</span>
          </span>
        ) : null}
      </div>
      {item.actionable ? (
        <div className="flex flex-col gap-2 px-4 pb-3 md:flex-row md:flex-wrap md:pl-[3.75rem]">
          <Button
            type="button"
            size="sm"
            className="max-md:h-10 max-md:w-full"
            disabled={busy}
            onClick={() => onApprove(item)}
          >
            <Check aria-hidden="true" />
            {cost ? fmt(copy.bell.approve, { cost }) : copy.bell.approveNoCost}
          </Button>
          <Button
            className="max-md:h-10 max-md:w-full"
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => onReject(item)}
          >
            <X aria-hidden="true" />
            {copy.bell.reject}
          </Button>
        </div>
      ) : own && status === 'pending' ? (
        <p className="text-warn px-4 pb-3 pl-[3.75rem] font-mono text-[0.6875rem] tracking-[1.2px]">
          {copy.bell.pending} · {copy.bell.pendingMine}
        </p>
      ) : null}
      {note ? (
        <p role="status" className="text-fg-muted px-4 pb-3 pl-[3.75rem] text-xs">
          {note}
        </p>
      ) : null}
    </li>
  );
}

export default function NotificationBell({
  slug,
  copy,
  locale,
}: {
  /** The project the page is on, for the live event and «Ver toda la actividad»; none in Settings. */
  slug?: string | null;
  copy: CollabCopy;
  locale: 'es' | 'en';
}) {
  const api = useMemo(() => browserApi(), []);
  const [open, setOpen] = useState(false);
  const [filter, setFilter] = useState<BellFilter>('all');
  const [data, setData] = useState<NotificationList | null>(null);
  const [unread, setUnread] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [now, setNow] = useState(() => new Date());
  // The session ended (a 401): the bell stops asking. Signing in again loads a new page.
  const [signedOut, setSignedOut] = useState(false);
  const rootRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  const load = useCallback(async () => {
    try {
      const list = await api.notifications({ filter });
      setData(list);
      setUnread(list.unread);
      setNow(new Date());
      setError(null);
    } catch (e) {
      if (sessionGone(e)) setSignedOut(true);
      setError(copy.errors.load);
    }
  }, [api, filter, copy.errors.load]);
  const loadCount = useCallback(() => {
    api
      .unreadCount()
      .then((r) => setUnread(r.unread))
      .catch((e: unknown) => {
        if (sessionGone(e)) setSignedOut(true);
      });
  }, [api]);

  useEffect(() => {
    if (open) void load();
    else loadCount();
  }, [open, load, loadCount]);
  useLiveRefresh(slug ?? null, ['notifications'], () => {
    if (signedOut) return;
    if (open) void load();
    else loadCount();
  });
  useEffect(() => {
    if (signedOut) return;
    return pollWhileVisible(() => (open ? void load() : loadCount()), document, window);
  }, [open, load, loadCount, signedOut]);
  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        setOpen(false);
        buttonRef.current?.focus();
      }
    };
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      // The panel lives in <body> (see below), so «outside» is outside both it and the bell.
      if (!rootRef.current?.contains(target) && !panelRef.current?.contains(target)) setOpen(false);
    };
    window.addEventListener('keydown', onKey);
    window.addEventListener('mousedown', onDown);
    return () => {
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('mousedown', onDown);
    };
  }, [open]);

  // A kind this web does not know yet (a newer API, an operator notice) is left out, not crashed on.
  const groups = useMemo(
    () =>
      groupToday(
        (data?.items ?? []).filter((i) => i.kind in KIND_ICON),
        now,
      ),
    [data, now],
  );
  // One unread total for the badge, the header and «mark all»: the count endpoint can be newer
  // than the list, and a row opened here lowers it at once.
  const counts = { ...(data?.counts ?? { all: 0, mentions: 0, approvals: 0 }), unread };

  const markAll = async () => {
    try {
      await api.markAllNotificationsRead();
      await load();
    } catch {
      setError(copy.errors.generic);
    }
  };
  const openItem = async (item: NotificationItem) => {
    if (!item.read) {
      api.markNotificationsRead([item.id]).catch(() => {});
      setData((d) => (d ? markOpened(d, item.id) : d));
      setUnread((n) => Math.max(0, n - 1));
    }
    const href = notificationHref(item);
    if (href) window.location.assign(href);
  };
  const decide = async (item: NotificationItem, approve: boolean) => {
    setBusy(item.id);
    setError(null);
    try {
      if (!approve) {
        await api.rejectRequest(item.id);
      } else {
        const done = await api.approveRequest(item.id);
        const gen = str(item.payload.generation_id);
        let text: string = copy.bell.noRun;
        if (done.project_slug && gen) {
          try {
            await api.runGeneration(done.project_slug, gen);
            text = copy.bell.ranAfterApproval;
          } catch {
            text = copy.bell.noRun; // the run can be refused (network off); the yes stands
          }
        }
        setNotes((n) => ({ ...n, [item.id]: text }));
      }
      await load();
    } catch (e) {
      setError(errorText(e, copy));
    } finally {
      setBusy(null);
    }
  };

  const chips: BellFilter[] = ['all', 'mentions', 'approvals'];
  const label = unread > 0 ? fmt(copy.bell.buttonUnread, { n: unread }) : copy.bell.button;
  const panel: ReactNode = (
    <div
      ref={panelRef}
      role="dialog"
      aria-label={copy.bell.title}
      data-testid="bell-panel"
      className="border-border bg-surface fixed inset-0 z-50 flex flex-col overflow-hidden md:inset-auto md:top-[4.25rem] md:right-[calc(var(--assistant-width,0px)+0.75rem)] md:max-h-[min(40rem,calc(100dvh-5.5rem))] md:w-[min(460px,calc(100vw-var(--assistant-width,0px)-1.5rem))] md:rounded-xl md:border md:shadow-lg"
    >
      <header className="flex items-center gap-2 px-4 pt-4">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-8 md:hidden"
          aria-label={copy.bell.back}
          onClick={() => setOpen(false)}
        >
          <ArrowRight className="size-4 rotate-180" aria-hidden="true" />
        </Button>
        <h2 className="font-display text-base whitespace-nowrap">{copy.bell.title}</h2>
        {counts.unread > 0 ? (
          <span className="text-accent font-mono text-[0.625rem] tracking-[1px] whitespace-nowrap">
            {fmt(copy.bell.unread, { n: counts.unread })}
          </span>
        ) : null}
        <span className="flex-1" />
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="min-w-0 shrink gap-1.5 px-1.5"
          disabled={counts.unread === 0}
          onClick={() => void markAll()}
        >
          <CheckCheck aria-hidden="true" />
          <span className="max-md:sr-only truncate text-xs">{copy.bell.markAll}</span>
        </Button>
      </header>
      <fieldset className="m-0 flex min-w-0 gap-1.5 border-0 px-4 py-3">
        <legend className="sr-only">{copy.bell.filtersLabel}</legend>
        {chips.map((chip) => (
          <button
            key={chip}
            type="button"
            aria-pressed={filter === chip}
            onClick={() => setFilter(chip)}
            className={cn(
              'focus-visible:ring-accent inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-[0.8125rem] outline-none focus-visible:ring-2',
              filter === chip
                ? 'border-accent bg-accent-soft text-accent'
                : 'border-control-border text-fg hover:bg-surface-2',
            )}
          >
            {copy.bell.filters[chip]}
            <span className="font-mono text-[0.6875rem]">{counts[chip]}</span>
          </button>
        ))}
      </fieldset>
      {error ? (
        <p role="alert" className="text-destructive border-border border-t px-4 py-2 text-sm">
          {error}
        </p>
      ) : null}
      <div className="border-border min-h-0 flex-1 overflow-y-auto border-t">
        {data && groups.length === 0 ? (
          <div className="flex flex-col items-center gap-3 px-6 py-14 text-center">
            <BellOff className="text-fg-muted size-8" aria-hidden="true" />
            <p className="font-display text-lg">{copy.bell.empty}</p>
          </div>
        ) : null}
        {groups.map((g) => (
          <section key={g.key} aria-label={g.key === 'today' ? copy.bell.today : copy.bell.before}>
            <h3 className="label-mono border-border border-b px-4 py-2 text-[0.625rem]">
              {g.key === 'today' ? copy.bell.today : copy.bell.before} · {g.items.length}
            </h3>
            <ul>
              {g.items.map((item) => (
                <Row
                  key={item.id}
                  item={item}
                  copy={copy}
                  locale={locale}
                  now={now}
                  busy={busy === item.id}
                  note={notes[item.id] ?? null}
                  onOpen={(i) => void openItem(i)}
                  onApprove={(i) => void decide(i, true)}
                  onReject={(i) => void decide(i, false)}
                />
              ))}
            </ul>
          </section>
        ))}
        {data?.next_before ? (
          <div className="p-3 text-center">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              onClick={async () => {
                const more = await api.notifications({ filter, before: data.next_before ?? '' });
                setData({ ...more, items: [...data.items, ...more.items] });
              }}
            >
              {copy.bell.loadMore}
            </Button>
          </div>
        ) : null}
      </div>
      <footer className="border-border flex flex-wrap items-center justify-between gap-x-2 border-t px-3 py-2">
        <Button asChild variant="ghost" size="sm">
          <a href="/cuenta/notificaciones">
            <Settings aria-hidden="true" />
            {copy.bell.settings}
          </a>
        </Button>
        {slug ? (
          <Button asChild variant="ghost" size="sm">
            <a href={`/p/${encodeURIComponent(slug)}/actividad`}>
              <ArrowRight aria-hidden="true" />
              {copy.bell.activity}
            </a>
          </Button>
        ) : null}
      </footer>
    </div>
  );

  return (
    <div ref={rootRef} className="relative">
      <button
        ref={buttonRef}
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-label={label}
        title={copy.bell.button}
        onClick={() => setOpen((v) => !v)}
        className={cn(
          'focus-visible:ring-accent relative inline-flex size-11 items-center justify-center rounded-full border outline-none focus-visible:ring-2',
          open
            ? 'border-accent bg-accent-soft text-accent'
            : 'border-control-border bg-surface text-fg hover:bg-surface-2',
        )}
      >
        <Bell className="size-5" aria-hidden="true" />
        {unread > 0 ? (
          <span
            data-testid="bell-count"
            aria-hidden="true"
            className="bg-accent text-accent-fg absolute -top-1 -right-1 inline-flex min-w-5 items-center justify-center rounded-full px-1 font-mono text-[0.6875rem]"
          >
            {unread > 99 ? '99+' : unread}
          </span>
        ) : null}
      </button>
      {/* In <body>, not in the bar: the top bar has a backdrop filter, which would make it the
          containing block of this `fixed` panel and let it slide out of the window. */}
      {open ? createPortal(panel, document.body) : null}
    </div>
  );
}
