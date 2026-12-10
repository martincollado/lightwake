// SPDX-License-Identifier: AGPL-3.0-or-later
// E73c · Pending invitations: who, to what, with which role, when and until when. «Reenviar»
// makes a new invitation (a new link): the instance emails it when it has SMTP, and the link is
// copied too (or offered to copy when the browser refuses). «Revocar» closes the link at once.
// Inviting lives in the page's «Invitar personas» (top bar, or full width on the phone).
import { CircleAlert, Hourglass, Link as LinkIcon, Mail, RotateCw } from 'lucide-react';
import { useState } from 'react';
import { elapsedSince, invitationLink, invitePayload, type ProjectRole } from '../../lib/access.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, plural } from '../../lib/i18n/index.ts';
import { invitationExpiry, invitationTone } from '../../lib/invitationState.ts';
import type { Invitation, ProjectSummary, Role, Team } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { PersonAvatar } from './Avatar.tsx';
import type { AccessCopy } from './TeamsPanel.tsx';

export default function InvitationsPanel({
  initial,
  teams,
  projects,
  locale,
  copy,
}: {
  initial: Invitation[];
  teams: Team[];
  projects: ProjectSummary[];
  locale: 'es' | 'en';
  copy: AccessCopy;
}) {
  const t = copy.access.invitations;
  const share = copy.access.share;
  const [items, setItems] = useState(initial);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  /** A renewed link the browser would not copy and no email carried: offered as a button. */
  const [pendingLink, setPendingLink] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const scope = (inv: Invitation): string => {
    if (inv.project_id) {
      const project = projects.find((p) => p.id === inv.project_id);
      return project ? fmt(t.scopeProject, { name: project.title }) : t.scopeGone;
    }
    if (inv.team_id) {
      const team = teams.find((entry) => entry.id === inv.team_id);
      if (team) return fmt(t.scopeTeam, { name: team.name });
    }
    return t.scopeSpace;
  };
  const roleOf = (inv: Invitation): Role => inv.project_role ?? inv.role;
  const sent = (iso: string | null | undefined) => {
    const ago = elapsedSince(iso);
    return ago ? plural(locale, share.ago[ago.unit], ago.n) : copy.common.noValue;
  };

  async function act(inv: Invitation, action: 'resend' | 'revoke') {
    setBusy(inv.id);
    setMessage(null);
    setPendingLink(null);
    setCopied(false);
    const api = browserApi();
    try {
      if (action === 'resend') {
        const made = await api.invite(
          invitePayload({
            email: inv.email,
            role: inv.role,
            teamId: inv.team_id ?? undefined,
            projectId: inv.project_id ?? undefined,
            projectRole: (inv.project_role ?? undefined) as ProjectRole | undefined,
          }),
        );
        await api.revokeInvitation(inv.id);
        // The new link is copied as well. A browser may refuse the clipboard after the awaits (no
        // user gesture left): then, unless the email carried it, the link stays on screen to copy.
        let copiedNow = false;
        const link = made.token ? invitationLink(window.location.origin, made.token) : null;
        if (link) {
          try {
            await navigator.clipboard.writeText(link);
            copiedNow = true;
          } catch {
            copiedNow = false;
          }
        }
        if (made.email_sent) setMessage({ tone: 'ok', text: t.resentSent });
        else if (copiedNow || !link) setMessage({ tone: 'ok', text: t.resent });
        else {
          setPendingLink(link);
          setMessage({ tone: 'ok', text: t.resentCopy });
        }
      } else {
        await api.revokeInvitation(inv.id);
        setMessage({ tone: 'ok', text: t.revoked });
      }
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? t.failed });
    } finally {
      // Read the list again either way: a resend whose revoke failed leaves two rows, and the owner
      // must see both to revoke the extra one.
      try {
        setItems(await api.invitations());
      } catch {
        /* keep the list shown */
      }
      setBusy(null);
    }
  }

  return (
    <div>
      {message ? (
        <p
          role={message.tone === 'error' ? 'alert' : 'status'}
          className={cn('mb-3 text-sm', message.tone === 'error' ? 'text-destructive' : 'text-ok')}
        >
          {message.text}
        </p>
      ) : null}
      {pendingLink ? (
        <Button
          type="button"
          variant="outline"
          className="mb-3 h-11"
          onClick={() => {
            void navigator.clipboard.writeText(pendingLink).then(() => setCopied(true));
          }}
        >
          <LinkIcon aria-hidden="true" />
          {copied ? share.linkCopied : copy.access.invite.copy}
        </Button>
      ) : null}
      {items.length > 0 ? (
        <ul className="border-border bg-surface divide-border divide-y overflow-hidden rounded-lg border">
          {items.map((inv) => {
            const role = copy.roles[roleOf(inv)] ?? roleOf(inv);
            const expiry = invitationExpiry(inv.expires_at);
            const warn = invitationTone(expiry) === 'warn';
            const left = expiry.kind === 'days' ? expiry.days : 0;
            const expiryText =
              expiry.kind === 'days'
                ? fmt(t.pending, { days: plural(locale, share.days, left) })
                : expiry.kind === 'soon'
                  ? t.soon
                  : t.expired;
            const ExpiryIcon = warn ? CircleAlert : Hourglass;
            return (
              <li
                key={inv.id}
                className="flex flex-col gap-3 px-5 py-3.5 @xl:flex-row @xl:items-center @xl:justify-between"
              >
                <div className="flex min-w-0 items-center gap-3">
                  <PersonAvatar id={inv.email} name={null} email={inv.email} size={36} />
                  <div className="min-w-0">
                    <p className="flex flex-wrap items-baseline gap-x-2.5 text-sm">
                      <span className="font-medium break-all">{inv.email}</span>
                      <span className="text-fg-muted">{role}</span>
                    </p>
                    <p
                      className={cn(
                        'mt-0.5 flex items-center gap-1.5 text-sm',
                        warn ? 'text-warn' : 'text-fg',
                      )}
                    >
                      <ExpiryIcon className="size-4 shrink-0" aria-hidden="true" />
                      {expiryText}
                    </p>
                    <p className="text-fg-muted mt-0.5 text-xs">
                      {scope(inv)}
                      {' · '}
                      {fmt(t.sentAgo, { when: sent(inv.created_at) })}
                    </p>
                  </div>
                </div>
                <div className="flex shrink-0 flex-wrap items-center gap-2 @max-xl:pl-12">
                  <Button
                    variant="outline"
                    className="h-11 @xl:h-10"
                    disabled={busy === inv.id}
                    aria-label={fmt(t.resendLabel, { email: inv.email })}
                    onClick={() => void act(inv, 'resend')}
                  >
                    <RotateCw aria-hidden="true" />
                    {t.resend}
                  </Button>
                  <Button
                    variant="ghost"
                    className="h-11 @xl:h-10"
                    disabled={busy === inv.id}
                    aria-label={fmt(t.revokeLabel, { email: inv.email })}
                    onClick={() => void act(inv, 'revoke')}
                  >
                    {t.revoke}
                  </Button>
                </div>
              </li>
            );
          })}
        </ul>
      ) : null}
      {items.length === 0 ? (
        <div className="border-border bg-surface flex flex-col gap-4 rounded-lg border border-dashed p-5 @xl:flex-row @xl:items-center @xl:justify-between">
          <div className="flex items-center gap-3">
            <Mail className="text-fg-muted size-5 shrink-0" aria-hidden="true" />
            <div>
              <p className="text-sm font-medium">{t.emptyTitle}</p>
              <p className="text-fg-muted text-sm">{t.emptyBody}</p>
            </div>
          </div>
        </div>
      ) : null}
      <p className="text-fg-muted mt-4 max-w-3xl text-xs">{t.note}</p>
    </div>
  );
}
