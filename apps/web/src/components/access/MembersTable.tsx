// SPDX-License-Identifier: AGPL-3.0-or-later
// E27 · People of the space: person, role, teams, sign-in method. The owner can change anyone
// else's role (PATCH /v1/members/{id}); everyone else reads. A phone gets stacked rows. Making
// somebody an owner asks first: it is how a sole owner hands the space over before leaving.
import { Crown } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { Role } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import { Select } from '../ui/input.tsx';
import { PersonAvatar } from './Avatar.tsx';
import type { AccessCopy } from './TeamsPanel.tsx';

export interface PersonRow {
  /** The member row id, what `PATCH /v1/members/{id}` points at. */
  id?: string;
  avatarId: string;
  name: string | null;
  email: string;
  role: Role;
  teams: string[];
  /** Sign-in method, already worded; null when the API does not say. */
  enters: string | null;
  /** Status and expiry, already worded. */
  note: string | null;
}

// An owner's row is not editable, so «owner» is a one-way choice from here: it asks first.
const ASSIGNABLE: Role[] = ['editor', 'viewer', 'client', 'owner'];
const COLS = '@xl:grid-cols-[minmax(0,1.7fr)_minmax(0,1.2fr)_minmax(0,1fr)_minmax(0,1fr)]';

export default function MembersTable({
  rows,
  canEdit,
  copy,
}: {
  rows: PersonRow[];
  canEdit: boolean;
  copy: AccessCopy & Pick<Messages, 'accountDeletion'>;
}) {
  const t = copy.access.teams;
  const [items, setItems] = useState(rows);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [promoting, setPromoting] = useState<PersonRow | null>(null);
  const handOver = copy.accountDeletion.makeOwner;

  async function changeRole(row: PersonRow, role: Role) {
    if (!row.id) return;
    setBusy(row.id);
    setMessage(null);
    try {
      await browserApi().setMemberRole(row.id, role);
      setItems((cur) => cur.map((entry) => (entry.id === row.id ? { ...entry, role } : entry)));
      setMessage({ tone: 'ok', text: t.roleChanged });
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? t.roleFailed });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="@container">
      {message ? (
        <p
          role={message.tone === 'error' ? 'alert' : 'status'}
          className={cn('mb-3 text-sm', message.tone === 'error' ? 'text-destructive' : 'text-ok')}
        >
          {message.text}
        </p>
      ) : null}
      <div className="border-border bg-surface overflow-hidden rounded-lg border">
        <div
          aria-hidden="true"
          className={cn(
            'border-border bg-surface-2 text-fg-muted hidden gap-3 border-b px-5 py-3 text-sm @xl:grid',
            COLS,
          )}
        >
          <span>{t.colPerson}</span>
          <span>{t.colRole}</span>
          <span>{t.colTeams}</span>
          <span>{t.colEnters}</span>
        </div>
        <ul className="divide-border divide-y">
          {items.map((row) => {
            const roleName = copy.roles[row.role] ?? row.role;
            const editable = canEdit && row.role !== 'owner' && Boolean(row.id);
            const display = row.name ?? row.email;
            return (
              <li
                key={row.id ?? row.email}
                className={cn('grid grid-cols-1 items-center gap-x-3 gap-y-2 px-5 py-3', COLS)}
              >
                <div className="flex min-w-0 items-center gap-3">
                  <PersonAvatar id={row.avatarId} name={row.name} email={row.email} size={36} />
                  <div className="min-w-0">
                    {row.name ? <p className="truncate text-sm font-medium">{row.name}</p> : null}
                    <p
                      className={cn(
                        'data-mono truncate text-xs',
                        row.name ? 'text-fg-muted' : 'text-fg text-sm font-medium',
                      )}
                    >
                      {row.email}
                    </p>
                  </div>
                </div>
                <div className="min-w-0">
                  {row.role === 'owner' ? (
                    <span className="inline-flex min-h-11 items-center gap-2 text-sm @xl:min-h-0">
                      <Crown className="text-fg-muted size-4" aria-hidden="true" />
                      {t.ownerRole}
                    </span>
                  ) : editable ? (
                    <Select
                      className="h-11 w-full @xl:h-9 @xl:w-36"
                      aria-label={fmt(t.roleOf, { name: display })}
                      value={row.role}
                      disabled={busy === row.id}
                      onChange={(event) => {
                        const role = event.target.value as Role;
                        if (role === 'owner') setPromoting(row);
                        else void changeRole(row, role);
                      }}
                    >
                      {ASSIGNABLE.map((value) => (
                        <option key={value} value={value}>
                          {copy.roles[value]}
                        </option>
                      ))}
                    </Select>
                  ) : (
                    <span className="text-sm">{roleName}</span>
                  )}
                </div>
                <p className="text-fg-muted min-w-0 text-sm @max-xl:pl-12">
                  <span className="sr-only @xl:hidden">{t.colTeams}: </span>
                  {row.teams.length > 0 ? row.teams.join(', ') : '—'}
                </p>
                <p className="text-fg-muted min-w-0 text-sm @max-xl:pl-12">
                  <span className="sr-only @xl:hidden">{t.colEnters}: </span>
                  {[row.enters, row.note].filter(Boolean).join(' · ') || '—'}
                </p>
              </li>
            );
          })}
        </ul>
      </div>
      <Dialog open={promoting !== null} onOpenChange={(next) => !next && setPromoting(null)}>
        {promoting ? (
          <DialogContent closeLabel={copy.common.close}>
            <DialogTitle>
              {fmt(handOver.title, { name: promoting.name ?? promoting.email })}
            </DialogTitle>
            <DialogDescription>{handOver.body}</DialogDescription>
            <div className="mt-6 flex justify-end gap-2">
              <DialogClose asChild>
                <Button variant="ghost">{copy.common.cancel}</Button>
              </DialogClose>
              <Button
                onClick={() => {
                  setPromoting(null);
                  void changeRole(promoting, 'owner');
                }}
              >
                {handOver.confirm}
              </Button>
            </div>
          </DialogContent>
        ) : null}
      </Dialog>
    </div>
  );
}
