// SPDX-License-Identifier: AGPL-3.0-or-later
// E103b · «Nueva consulta»: what it is (three options), a subject with its counter, the message and
// the context that goes with it (shown, so nothing is sent behind the person's back). On success the
// thread opens.
import { Bug, CircleHelp, Lightbulb, Paperclip, Send } from 'lucide-react';
import { type FormEvent, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { MAX_BODY, MAX_SUBJECT, SUPPORT_KINDS, type SupportKind } from '../../lib/support.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Input, Textarea } from '../ui/input.tsx';

const KIND_ICON = { problem: Bug, idea: Lightbulb, question: CircleHelp } as const;

export default function NewTicketForm({
  copy,
  locale,
  context,
  cancelHref,
}: {
  copy: Messages['support'];
  locale: 'es' | 'en';
  /** What goes with the ticket: the page it was written from, the workspace and the role. */
  context: { path: string | null; workspace: string; role: string };
  cancelHref: string;
}) {
  const f = copy.form;
  const [kind, setKind] = useState<SupportKind>('problem');
  const [subject, setSubject] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (!subject.trim() || !body.trim()) {
      setError(copy.errors.empty);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const ticket = await browserApi().openSupportTicket({
        kind,
        subject: subject.trim(),
        body: body.trim(),
        path: context.path,
        locale,
      });
      window.location.assign(`/cuenta/soporte/${encodeURIComponent(ticket.id)}`);
    } catch (e) {
      const status = (e as { status?: number }).status;
      setError(status === 409 ? copy.errors.unavailable : copy.errors.generic);
      setBusy(false);
    }
  };

  return (
    <form
      onSubmit={submit}
      className="bg-surface border-border flex max-w-4xl flex-col gap-5 rounded-lg border p-5 sm:p-6"
      data-testid="support-new"
    >
      <fieldset>
        <legend className="pb-2 text-sm font-medium">{f.kind}</legend>
        <div className="grid gap-2 sm:grid-cols-3" role="radiogroup">
          {SUPPORT_KINDS.map((k) => {
            const Icon = KIND_ICON[k];
            const on = kind === k;
            return (
              <label
                key={k}
                className={cn(
                  'focus-within:ring-accent flex min-h-11 cursor-pointer items-center gap-2.5 rounded-md border px-3 text-sm focus-within:ring-2',
                  on
                    ? 'border-accent bg-accent-soft text-fg'
                    : 'border-control-border hover:bg-surface-2',
                )}
              >
                <input
                  type="radio"
                  name="kind"
                  value={k}
                  checked={on}
                  onChange={() => setKind(k)}
                  className="sr-only"
                />
                <Icon
                  className={cn('size-4', on ? 'text-accent' : 'text-fg-muted')}
                  aria-hidden="true"
                />
                {copy.kinds[k]}
              </label>
            );
          })}
        </div>
      </fieldset>

      <div>
        <div className="flex items-baseline justify-between pb-2">
          <label htmlFor="support-subject" className="text-sm font-medium">
            {f.subject}
          </label>
          <span className="text-fg-muted font-mono text-xs" aria-live="polite">
            {subject.length} / {MAX_SUBJECT}
          </span>
        </div>
        <Input
          id="support-subject"
          value={subject}
          maxLength={MAX_SUBJECT}
          required
          onChange={(e) => setSubject(e.target.value)}
          className="h-11"
        />
      </div>

      <div>
        <label htmlFor="support-body" className="block pb-2 text-sm font-medium">
          {f.body}
        </label>
        <Textarea
          id="support-body"
          value={body}
          maxLength={MAX_BODY}
          required
          rows={6}
          placeholder={f.bodyPlaceholder}
          onChange={(e) => setBody(e.target.value)}
        />
      </div>

      <div className="bg-surface-2 rounded-md p-4 text-sm">
        <p className="text-fg-muted flex items-center gap-2">
          <Paperclip className="size-4" aria-hidden="true" />
          {f.context}
        </p>
        <dl className="mt-2 grid grid-cols-[auto_minmax(0,1fr)] gap-x-8 gap-y-1">
          <dt className="text-fg-muted">{f.page}</dt>
          <dd className="truncate font-mono">{context.path ?? f.noPage}</dd>
          <dt className="text-fg-muted">{f.workspace}</dt>
          <dd className="truncate font-mono">{context.workspace}</dd>
          <dt className="text-fg-muted">{f.role}</dt>
          <dd className="font-mono lowercase">{context.role}</dd>
        </dl>
      </div>

      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-3">
        <Button type="submit" disabled={busy} className="max-sm:h-11 max-sm:flex-1">
          <Send aria-hidden="true" />
          {busy ? f.sending : f.send}
        </Button>
        <Button asChild variant="ghost" className="max-sm:h-11">
          <a href={cancelHref}>{f.cancel}</a>
        </Button>
      </div>
    </form>
  );
}
