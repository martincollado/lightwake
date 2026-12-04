// SPDX-License-Identifier: AGPL-3.0-or-later
// E103c / M103c · One support thread: the title with its badge, what it is and where it was opened
// from, the messages (staff's with the life buoy and the accent rule) and the reply box. A reply is
// added in place, without reloading; answering a resolved ticket reopens it (the desk does it, and
// the badge follows).
import { LifeBuoy, Send } from 'lucide-react';
import { type FormEvent, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import {
  MAX_BODY,
  messageWhen,
  type SupportThread,
  shortDay,
  threadBadge,
} from '../../lib/support.ts';
import { cn } from '../../lib/utils.ts';
import { PersonAvatar } from '../access/Avatar.tsx';
import { Button } from '../ui/button.tsx';
import { Textarea } from '../ui/input.tsx';
import SupportBadge from './SupportBadge.tsx';

export default function SupportThreadView({
  initial,
  copy,
  locale,
  me,
}: {
  initial: SupportThread;
  copy: Messages['support'];
  locale: 'es' | 'en';
  me: { id: string; name: string | null };
}) {
  const th = copy.thread;
  const [thread, setThread] = useState(initial);
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const { ticket } = thread;
  const badge = threadBadge(thread);
  const now = new Date();
  const opened = fmt(ticket.path ? th.openedFrom : th.opened, {
    kind: copy.kinds[ticket.kind],
    date: shortDay(ticket.created_at, locale),
    path: ticket.path ?? '',
  });

  const send = async (event: FormEvent) => {
    event.preventDefault();
    const text = body.trim();
    if (!text) {
      setError(copy.errors.empty);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const message = await browserApi().replySupport(ticket.id, text);
      setThread((t) => ({
        ticket: {
          ...t.ticket,
          status: t.ticket.status === 'resolved' ? 'in_progress' : t.ticket.status,
          last_activity_at: message.created_at,
          messages: t.ticket.messages + 1,
        },
        messages: [...t.messages, message],
      }));
      setBody('');
    } catch (e) {
      const status = (e as { status?: number }).status;
      setError(status === 409 ? copy.errors.unavailable : copy.errors.generic);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex max-w-4xl flex-col gap-4" data-testid="support-thread" data-badge={badge}>
      <div>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <h2 className="font-display text-2xl font-semibold break-words">{ticket.subject}</h2>
          <SupportBadge badge={badge} label={copy.badges[badge]} />
        </div>
        <p className="text-fg-muted mt-1.5 text-sm break-words">{opened}</p>
      </div>

      <ol className="flex flex-col gap-3">
        {thread.messages.map((m) => {
          const staff = m.sender === 'staff';
          return (
            <li
              key={m.id}
              data-sender={m.sender}
              className={cn(
                'bg-surface border-border rounded-lg border p-4 sm:p-5',
                staff && 'border-l-accent border-l-[3px]',
              )}
            >
              <p className="flex flex-wrap items-center gap-x-2.5 gap-y-1 text-sm">
                {staff ? (
                  <span className="bg-surface-2 text-accent inline-flex size-7 items-center justify-center rounded-full">
                    <LifeBuoy className="size-4" aria-hidden="true" />
                  </span>
                ) : (
                  <PersonAvatar id={me.id} name={me.name} size={28} />
                )}
                <span className="font-semibold">{staff ? th.staff : th.you}</span>
                <span className="text-fg-muted font-mono text-[0.8125rem]">
                  {messageWhen(m.created_at, now, locale, th.today)}
                </span>
              </p>
              <p className="mt-3 text-[0.9375rem] leading-relaxed break-words whitespace-pre-line">
                {m.body}
              </p>
            </li>
          );
        })}
      </ol>

      <form onSubmit={send} className="flex flex-col gap-3">
        <label htmlFor="support-reply" className="sr-only">
          {th.replyLabel}
        </label>
        <Textarea
          id="support-reply"
          value={body}
          rows={4}
          maxLength={MAX_BODY}
          placeholder={th.replyPlaceholder}
          onChange={(e) => setBody(e.target.value)}
        />
        {error ? (
          <p role="alert" className="text-destructive text-sm">
            {error}
          </p>
        ) : null}
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:gap-5">
          <Button type="submit" disabled={busy} className="max-sm:h-11 max-sm:w-full">
            <Send aria-hidden="true" />
            {busy ? th.sending : th.send}
          </Button>
          <p className="text-fg-muted text-sm">{th.reopenHint}</p>
        </div>
      </form>
    </div>
  );
}
