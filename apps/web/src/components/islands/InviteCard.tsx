// SPDX-License-Identifier: AGPL-3.0-or-later
// E27 · «Invitar por correo»: the invite form as a card in the side column. Same call as
// InviteDialog (POST /v1/invitations). Lightwake may not send email, so the link is offered to copy.
import { Link as LinkIcon, Mail, Send, UserPlus } from 'lucide-react';
import { useState } from 'react';
import { invitationLink } from '../../lib/access.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { Role } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input, Label, Select } from '../ui/input.tsx';
import type { InviteCopy } from './InviteDialog.tsx';

// The owner is the first user of the instance; it is not invitable.
const INVITABLE: Role[] = ['editor', 'viewer', 'client'];

export default function InviteCard({
  copy,
  teams = [],
}: {
  copy: InviteCopy;
  /** The teams the person can join with the invitation (the owner's list). */
  teams?: { id: string; name: string }[];
}) {
  const t = copy.team;
  const i = copy.access.invite;
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('editor');
  const [teamId, setTeamId] = useState('');
  const [link, setLink] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    setCopied(false);
    try {
      const made = await browserApi().invite({
        email: email.trim(),
        role,
        ...(teamId ? { team_id: teamId } : {}),
      });
      setMessage({ tone: 'ok', text: made.email_sent ? i.createdSent : i.created });
      setLink(made.token ? invitationLink(window.location.origin, made.token) : null);
      setEmail('');
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? t.inviteFailed });
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="border-border bg-surface rounded-lg border p-5">
      <h2 className="font-display flex items-center gap-2.5 text-base font-semibold">
        <UserPlus className="text-fg-muted size-4" aria-hidden="true" />
        {i.cardTitle}
      </h2>
      <form onSubmit={submit} className="mt-4 flex flex-col gap-3">
        <div>
          <Label htmlFor="invite-card-email" className="sr-only">
            {i.emailLabel}
          </Label>
          <div className="relative">
            <Mail
              className="text-fg-muted pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
              aria-hidden="true"
            />
            <Input
              id="invite-card-email"
              type="email"
              required
              autoComplete="off"
              placeholder={i.emailPlaceholder}
              className="h-11 pl-9"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </div>
        </div>
        <div>
          <Label htmlFor="invite-card-role" className="sr-only">
            {i.roleLabel}
          </Label>
          <Select
            id="invite-card-role"
            className="h-11"
            value={role}
            onChange={(event) => setRole(event.target.value as Role)}
          >
            {INVITABLE.map((value) => (
              <option key={value} value={value}>
                {copy.roles[value]}
              </option>
            ))}
          </Select>
        </div>
        {teams.length > 0 ? (
          <div>
            <Label htmlFor="invite-card-team" className="sr-only">
              {i.team}
            </Label>
            <Select
              id="invite-card-team"
              className="h-11"
              value={teamId}
              onChange={(event) => setTeamId(event.target.value)}
            >
              <option value="">{`${i.team}: ${i.noTeam}`}</option>
              {teams.map((team) => (
                <option key={team.id} value={team.id}>
                  {team.name}
                </option>
              ))}
            </Select>
          </div>
        ) : null}
        <Button type="submit" className="h-11" disabled={busy || email.trim() === ''}>
          <Send aria-hidden="true" />
          {i.send}
        </Button>
      </form>
      <p className="text-fg-muted mt-3 text-sm">{i.note}</p>
      {message ? (
        <p
          role={message.tone === 'error' ? 'alert' : 'status'}
          className={
            message.tone === 'error' ? 'text-destructive mt-3 text-sm' : 'text-ok mt-3 text-sm'
          }
        >
          {message.text}
        </p>
      ) : null}
      {link ? (
        <div className="mt-3 flex flex-wrap gap-2">
          <Button
            type="button"
            variant="outline"
            className="h-11"
            onClick={() => {
              void navigator.clipboard.writeText(link).then(() => setCopied(true));
            }}
          >
            <LinkIcon aria-hidden="true" />
            {copied ? i.copied : i.copy}
          </Button>
          {/* A new invitation changes the lists behind this card. */}
          <Button
            type="button"
            variant="ghost"
            className="h-11"
            onClick={() => window.location.reload()}
          >
            {i.done}
          </Button>
        </div>
      ) : null}
    </section>
  );
}
