// SPDX-License-Identifier: AGPL-3.0-or-later
// E27 · Invite a person with a role (POST /v1/invitations).
import { Link as LinkIcon, UserPlus } from 'lucide-react';
import { useState } from 'react';
import { invitationLink, invitePayload } from '../../lib/access.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import type { Role } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '../ui/dialog.tsx';
import { Input, Label, Select } from '../ui/input.tsx';
import InviteLandingFields, { type Landing, NO_LANDING } from './InviteLandingFields.tsx';

export type InviteCopy = Pick<Messages, 'team' | 'common' | 'errors' | 'access'> & {
  roles: Messages['enums']['role'];
};

// The owner is the first user of the instance; it is not invitable.
const INVITABLE: Role[] = ['editor', 'viewer', 'client'];

export default function InviteDialog({
  copy,
  teams = [],
  projects = [],
  variant = 'default',
  triggerClassName,
}: {
  copy: InviteCopy;
  /** The teams the person can join with the invitation (the owner's list). */
  teams?: { id: string; name: string }[];
  /** The projects the person can land on, with a project role (E90u). */
  projects?: { id: string; title: string }[];
  variant?: 'default' | 'outline';
  /** Extra classes for the trigger (the phone puts it full width in the content, M90d). */
  triggerClassName?: string;
}) {
  const t = copy.team;
  const [open, setOpen] = useState(false);
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<Role>('editor');
  const [landing, setLanding] = useState<Landing>(NO_LANDING);
  const [link, setLink] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const made = await browserApi().invite(invitePayload({ email, role, ...landing }));
      setMessage({
        tone: 'ok',
        text: made.email_sent ? copy.access.invite.createdSent : copy.access.invite.created,
      });
      if (made.token) setLink(invitationLink(window.location.origin, made.token));
      setEmail('');
      setBusy(false);
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? t.inviteFailed });
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        // A new invitation changes the lists behind this dialog.
        if (!next && link) window.location.reload();
      }}
    >
      <DialogTrigger asChild>
        <Button
          variant={variant}
          className={triggerClassName ? `h-11 ${triggerClassName}` : 'h-11'}
        >
          <UserPlus aria-hidden="true" />
          {copy.access.teams.inviteButton}
        </Button>
      </DialogTrigger>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle>{t.inviteTitle}</DialogTitle>
        <DialogDescription>{t.inviteBody}</DialogDescription>
        <form onSubmit={submit} className="mt-5 flex flex-col gap-4">
          <div>
            <Label htmlFor="inv-email">{t.inviteEmail}</Label>
            <Input
              id="inv-email"
              type="email"
              required
              autoComplete="off"
              value={email}
              onChange={(event) => setEmail(event.target.value)}
            />
          </div>
          <div>
            <Label htmlFor="inv-role">{t.inviteRole}</Label>
            <Select
              id="inv-role"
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
          <InviteLandingFields
            idPrefix="inv"
            copy={copy}
            teams={teams}
            projects={projects}
            value={landing}
            onChange={setLanding}
          />
          {message ? (
            <p
              role={message.tone === 'error' ? 'alert' : 'status'}
              className={message.tone === 'error' ? 'text-sm text-destructive' : 'text-sm text-ok'}
            >
              {message.text}
            </p>
          ) : null}
          {link ? (
            <Button
              type="button"
              variant="outline"
              onClick={() => {
                void navigator.clipboard.writeText(link).then(() => setCopied(true));
              }}
            >
              <LinkIcon aria-hidden="true" />
              {copied ? copy.access.invite.copied : copy.access.invite.copy}
            </Button>
          ) : null}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              {link ? copy.access.invite.done : copy.common.cancel}
            </Button>
            <Button type="submit" disabled={busy || email.trim() === ''}>
              {t.inviteSend}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
