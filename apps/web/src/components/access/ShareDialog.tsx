// SPDX-License-Identifier: AGPL-3.0-or-later
// E72 · Share a project (ADR-038): invite by email with a role, add a whole team, change or remove
// access, pending invitations. The owner manages; anyone who sees the project reads who else has it.
// A dialog on a desktop, a bottom sheet on a phone (M72).
import {
  ArrowDownToLine,
  Crown,
  Link as LinkIcon,
  Lock,
  Mail,
  Plus,
  Send,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import {
  type AccessRow,
  addableTeams,
  buildAccessRows,
  daysLeft,
  elapsedSince,
  invitationLink,
  isEmail,
  memberByEmail,
  PROJECT_ROLES,
  type ProjectRole,
} from '../../lib/access.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import { copyText } from '../../lib/clipboard.ts';
import { fmt, type Messages, plural } from '../../lib/i18n/index.ts';
import type { Invitation, Member, ProjectAccess, Role, Team } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { CopyButton } from '../ui/copy-button.tsx';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '../ui/dialog.tsx';
import { Input, Select } from '../ui/input.tsx';
import { PersonAvatar, TeamTile } from './Avatar.tsx';

export interface ShareCopy {
  access: Messages['access'];
  common: Messages['common'];
  errors: Messages['errors'];
  roles: Messages['enums']['role'];
}

interface Props {
  slug: string;
  projectId: string;
  title: string;
  isOwner: boolean;
  locale: 'es' | 'en';
  copy: ShareCopy;
}

interface Data {
  access: ProjectAccess;
  invitations: Invitation[];
  teams: Team[];
  members: Member[];
}

const label = 'label-mono text-[0.625rem]';
const roleClass = 'font-mono text-[0.6875rem] tracking-[1.5px] uppercase';

export default function ShareDialog({ slug, projectId, title, isOwner, locale, copy }: Props) {
  const t = copy.access.share;
  const [open, setOpen] = useState(false);
  const [data, setData] = useState<Data | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [pendingLink, setPendingLink] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [email, setEmail] = useState('');
  const [role, setRole] = useState<ProjectRole>('client');
  const [teamId, setTeamId] = useState('');
  const [teamRole, setTeamRole] = useState<ProjectRole>('viewer');
  const [confirming, setConfirming] = useState<string | null>(null);
  const [created, setCreated] = useState<{ email: string; link: string; sent: boolean } | null>(
    null,
  );

  const errorText = useCallback(
    (error: unknown, fallback: string) => {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      return copy.errors[kind] ?? fallback;
    },
    [copy.errors],
  );

  const load = useCallback(async () => {
    const api = browserApi();
    try {
      const [access, invitations, teams, members] = await Promise.all([
        api.projectAccess(slug),
        isOwner ? api.invitations() : Promise.resolve<Invitation[]>([]),
        isOwner ? api.teams() : Promise.resolve<Team[]>([]),
        isOwner ? api.members() : Promise.resolve<Member[]>([]),
      ]);
      setData({ access, invitations, teams, members });
      setLoadError(null);
    } catch (error) {
      setLoadError(errorText(error, t.loadFailed));
    }
  }, [slug, isOwner, errorText, t.loadFailed]);

  useEffect(() => {
    if (open) void load();
    else {
      setMessage(null);
      setConfirming(null);
      setCreated(null);
      setPendingLink(null);
    }
  }, [open, load]);

  const roleName = (value: Role) => copy.roles[value] ?? value;
  const days = (n: number) => plural(locale, t.days, n);
  const when = (iso: string | null) => {
    const ago = elapsedSince(iso);
    return ago ? plural(locale, t.ago[ago.unit], ago.n) : '';
  };

  async function run(action: () => Promise<void>, failed = t.saveFailed) {
    setBusy(true);
    setMessage(null);
    setPendingLink(null);
    try {
      await action();
      await load();
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(error, failed) });
    } finally {
      setBusy(false);
    }
  }

  const rows: AccessRow[] = data ? buildAccessRows(data.access, data.invitations, projectId) : [];
  const teamsLeft = data ? addableTeams(data.teams, data.access) : [];

  async function invite(event: React.SyntheticEvent) {
    event.preventDefault();
    if (!data) return;
    const clean = email.trim();
    if (!isEmail(clean)) {
      setMessage({ tone: 'error', text: t.emailInvalid });
      return;
    }
    const known = memberByEmail(data.members, clean);
    if (known?.id && data.access.people.some((p) => p.member_id === known.id)) {
      setMessage({ tone: 'error', text: t.alreadyThere });
      return;
    }
    await run(async () => {
      const api = browserApi();
      if (known?.id) {
        await api.addProjectAccess(slug, { role, member_id: known.id });
        setMessage({ tone: 'ok', text: fmt(t.added, { name: known.name ?? known.email }) });
      } else {
        // The workspace role must be at least the project role, or the API trims the project role.
        const made = await api.invite({
          email: clean,
          role,
          project_id: projectId,
          project_role: role,
        });
        if (made.token) {
          setCreated({
            email: clean,
            link: invitationLink(window.location.origin, made.token),
            sent: made.email_sent === true,
          });
        }
      }
      setEmail('');
    });
  }

  async function addTeam() {
    const team = teamsLeft.find((entry) => entry.id === teamId);
    if (!team) return;
    await run(async () => {
      await browserApi().addProjectAccess(slug, { role: teamRole, team_id: team.id });
      setTeamId('');
      setMessage({ tone: 'ok', text: fmt(t.teamAdded, { team: team.name }) });
    });
  }

  async function resend(row: AccessRow) {
    const old = data?.invitations.find((inv) => inv.id === row.refId);
    if (!old) return;
    await run(async () => {
      const api = browserApi();
      const made = await api.invite({
        email: old.email,
        role: old.role,
        ...(old.team_id ? { team_id: old.team_id } : {}),
        ...(old.project_id
          ? { project_id: old.project_id, project_role: old.project_role ?? old.role }
          : {}),
      });
      await api.revokeInvitation(old.id);
      if (made.token) {
        const link = invitationLink(window.location.origin, made.token);
        // After two requests the browser may no longer count this as a click: then the link is
        // offered with its own button, which is one.
        if (await copyText(link)) setMessage({ tone: 'ok', text: t.resent });
        else {
          setPendingLink(link);
          setMessage({ tone: 'ok', text: copy.access.invitations.resentCopy });
        }
      }
    });
  }

  const eyebrow = isOwner ? t.eyebrow : t.eyebrowView;

  return (
    <Dialog open={open} onOpenChange={setOpen}>
      <DialogTrigger asChild>
        <Button variant="outline" title={isOwner ? t.button : t.viewButton}>
          {isOwner ? <UserPlus aria-hidden="true" /> : <Users aria-hidden="true" />}
          <span className="tb-label-narrow">{isOwner ? t.button : t.viewButton}</span>
        </Button>
      </DialogTrigger>
      <DialogContent
        closeLabel={copy.common.close}
        className={cn(
          'flex max-h-[calc(100dvh-3rem)] w-[calc(100%-2rem)] max-w-[45rem] flex-col gap-0 overflow-hidden p-0',
          'max-md:top-auto max-md:bottom-0 max-md:left-0 max-md:max-h-[94dvh] max-md:w-full max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-b-none',
        )}
      >
        <div className="flex flex-col gap-3 px-6 pt-5 pb-3 max-md:px-4">
          <div>
            <p className={label}>{eyebrow}</p>
            <DialogTitle className="mt-1.5">{title}</DialogTitle>
            <DialogDescription className="sr-only">{t.privateNote}</DialogDescription>
          </div>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto">
          <div className="px-6 pb-4 max-md:px-4">
            <div className="bg-surface-2 flex gap-3 rounded-md px-3.5 py-3">
              <Lock className="text-fg-muted mt-0.5 size-4 shrink-0" aria-hidden="true" />
              <div className="min-w-0">
                <p className={label}>{t.privateTag}</p>
                <p className="text-fg-muted mt-1 text-[0.8125rem] leading-relaxed">
                  {isOwner ? t.privateNote : t.readOnlyNote}
                </p>
              </div>
            </div>
          </div>
          {isOwner ? (
            <div className="border-border flex flex-col gap-4 border-t px-6 pt-4 pb-4 max-md:px-4">
              <form onSubmit={invite} className="flex flex-col gap-2">
                <div className="flex flex-wrap gap-2 sm:flex-nowrap">
                  <div className="relative min-w-0 flex-1 basis-full sm:basis-auto">
                    <Mail
                      className="text-fg-muted pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2"
                      aria-hidden="true"
                    />
                    <Input
                      type="email"
                      autoComplete="off"
                      className="pl-9"
                      aria-label={t.emailLabel}
                      placeholder={t.emailPlaceholder}
                      value={email}
                      onChange={(event) => setEmail(event.target.value)}
                    />
                  </div>
                  <div className="w-40 max-md:flex-1">
                    <Select
                      aria-label={t.roleLabel}
                      value={role}
                      onChange={(event) => setRole(event.target.value as ProjectRole)}
                    >
                      {PROJECT_ROLES.map((value) => (
                        <option key={value} value={value}>
                          {roleName(value)}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <Button type="submit" disabled={busy || email.trim() === ''}>
                    <Send aria-hidden="true" />
                    {t.invite}
                  </Button>
                </div>
                <p className="text-fg-muted flex flex-wrap gap-x-4 gap-y-1 text-xs max-md:flex-col">
                  {PROJECT_ROLES.map((value) => (
                    <span key={value}>
                      <span
                        className={cn(roleClass, value === 'client' ? 'text-accent' : 'text-fg')}
                      >
                        {roleName(value)}
                      </span>{' '}
                      {copy.access.roles[`${value}Note` as 'editorNote']}
                    </span>
                  ))}
                </p>
              </form>

              {created ? (
                <div
                  role="status"
                  className="border-border bg-surface-2 rounded-md border px-3.5 py-3"
                >
                  <p className="text-sm font-medium">{t.invitedTitle}</p>
                  <p className="text-fg-muted mt-1 text-[0.8125rem]">
                    {fmt(created.sent ? t.invitedBodySent : t.invitedBody, {
                      email: created.email,
                    })}
                  </p>
                  <CopyButton
                    key={created.link}
                    size="sm"
                    className="mt-2.5"
                    icon={LinkIcon}
                    value={created.link}
                    label={t.invitedCopy}
                    copiedLabel={t.linkCopied}
                    failedLabel={copy.common.copyByHand}
                    revealOnError
                  />
                </div>
              ) : null}

              <div className="border-border flex flex-wrap gap-2 border-t pt-4 sm:flex-nowrap">
                <div className="min-w-0 flex-1 basis-full sm:basis-auto">
                  <Select
                    aria-label={t.teamLabel}
                    value={teamId}
                    disabled={teamsLeft.length === 0}
                    onChange={(event) => setTeamId(event.target.value)}
                  >
                    <option value="">
                      {teamsLeft.length === 0 ? t.teamNone : t.teamPlaceholder}
                    </option>
                    {teamsLeft.map((team) => (
                      <option key={team.id} value={team.id}>
                        {team.name}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="w-30 max-md:flex-1">
                  <Select
                    aria-label={t.teamRoleLabel}
                    value={teamRole}
                    onChange={(event) => setTeamRole(event.target.value as ProjectRole)}
                  >
                    <option value="editor">{roleName('editor')}</option>
                    <option value="viewer">{roleName('viewer')}</option>
                  </Select>
                </div>
                <Button
                  type="button"
                  variant="outline"
                  disabled={busy || !teamId}
                  onClick={() => void addTeam()}
                >
                  <Plus aria-hidden="true" />
                  {t.teamAdd}
                </Button>
              </div>
            </div>
          ) : null}

          <div className="border-border border-t px-6 pt-4 pb-3 max-md:px-4">
            {message ? (
              <p
                role={message.tone === 'error' ? 'alert' : 'status'}
                className={cn(
                  'mb-3 text-sm',
                  message.tone === 'error' ? 'text-destructive' : 'text-ok',
                )}
              >
                {message.text}
              </p>
            ) : null}
            {pendingLink ? (
              <div className="mb-3">
                <CopyButton
                  key={pendingLink}
                  size="sm"
                  icon={LinkIcon}
                  value={pendingLink}
                  label={t.invitedCopy}
                  copiedLabel={t.linkCopied}
                  failedLabel={copy.common.copyByHand}
                  revealOnError
                />
              </div>
            ) : null}
            {loadError ? (
              <p role="alert" className="text-destructive text-sm">
                {loadError}
              </p>
            ) : !data ? (
              <p role="status" className="text-fg-muted text-sm">
                {t.loading}
              </p>
            ) : (
              <>
                <div className="mb-1 grid grid-cols-[minmax(0,1fr)_auto] items-end gap-3 md:grid-cols-[minmax(0,1fr)_9.5rem_6.5rem_2.5rem]">
                  <p className={label}>{fmt(t.withAccess, { n: rows.length })}</p>
                  <p className={cn(label, 'max-md:hidden')}>{t.colRole}</p>
                  <p className={cn(label, 'max-md:hidden')}>{t.colEffective}</p>
                  <span />
                </div>
                <ul>
                  {rows.map((row) => (
                    <li key={row.key} className="border-border border-b last:border-b-0">
                      <div className="grid grid-cols-[minmax(0,1fr)_auto_auto] items-center gap-x-3 gap-y-1 py-2.5 md:grid-cols-[minmax(0,1fr)_9.5rem_6.5rem_2.5rem]">
                        <Who
                          row={row}
                          copy={copy}
                          locale={locale}
                          when={when}
                          days={days}
                          isMe={isOwner && row.kind === 'owner'}
                        />
                        {row.kind === 'owner' ? (
                          <>
                            <span className={cn(roleClass, 'text-fg-muted max-md:col-start-2')}>
                              {t.fromSpace}
                            </span>
                            <span className={cn(roleClass, 'max-md:hidden')}>
                              {roleName('owner')}
                            </span>
                            <span className="text-fg-muted justify-self-end max-md:col-start-3">
                              <Lock className="size-4" aria-label={t.ownerLocked} role="img" />
                            </span>
                          </>
                        ) : (
                          <RoleCells
                            row={row}
                            copy={copy}
                            isOwner={isOwner}
                            busy={busy}
                            roleName={roleName}
                            onRole={(value) =>
                              row.entryId &&
                              void run(async () => {
                                await browserApi().setProjectAccessRole(
                                  slug,
                                  row.entryId as string,
                                  value,
                                );
                              })
                            }
                            onRemove={() => setConfirming(row.key)}
                            onResend={() => void resend(row)}
                            onRevoke={() =>
                              void run(async () => {
                                await browserApi().revokeInvitation(row.refId);
                                setMessage({ tone: 'ok', text: t.revoked });
                              })
                            }
                          />
                        )}
                      </div>
                      {confirming === row.key ? (
                        <div
                          role="alertdialog"
                          aria-label={fmt(t.removeTitle, { name: row.name })}
                          className="bg-surface-2 mb-2.5 rounded-md px-3.5 py-3"
                        >
                          <p className="text-sm font-medium">
                            {fmt(t.removeTitle, { name: row.name })}
                          </p>
                          <p className="text-fg-muted mt-1 text-[0.8125rem]">
                            {row.kind === 'person' && row.viaTeams.length > 0 && !row.direct
                              ? fmt(t.removeViaTeam, { team: row.viaTeams.join(', ') })
                              : t.removeBody}
                          </p>
                          <div className="mt-2.5 flex gap-2">
                            {row.entryId ? (
                              <Button
                                type="button"
                                size="sm"
                                variant="destructive"
                                disabled={busy}
                                onClick={() =>
                                  void run(async () => {
                                    await browserApi().removeProjectAccess(
                                      slug,
                                      row.entryId as string,
                                    );
                                    setConfirming(null);
                                  })
                                }
                              >
                                {t.removeConfirm}
                              </Button>
                            ) : null}
                            <Button
                              type="button"
                              size="sm"
                              variant="ghost"
                              onClick={() => setConfirming(null)}
                            >
                              {t.removeKeep}
                            </Button>
                          </div>
                        </div>
                      ) : null}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        </div>

        <div className="border-border flex flex-wrap items-center gap-3 border-t px-6 py-3.5 max-md:justify-between max-md:px-4">
          {isOwner ? (
            <>
              <CopyButton
                icon={LinkIcon}
                value={() => `${window.location.origin}/p/${encodeURIComponent(slug)}`}
                label={t.copyLink}
                copiedLabel={t.linkCopied}
                failedLabel={copy.common.copyByHand}
                revealOnError
              />
              <span className="text-fg-muted min-w-0 flex-1 text-xs max-md:hidden">
                {t.copyLinkNote}
              </span>
            </>
          ) : (
            <span className="flex-1" />
          )}
          <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
            {t.close}
          </Button>
        </div>
      </DialogContent>
    </Dialog>
  );
}

/** The left part of a row: who it is and where their access comes from. */
function Who({
  row,
  copy,
  locale,
  when,
  days,
  isMe,
}: {
  isMe: boolean;
  row: AccessRow;
  copy: ShareCopy;
  locale: 'es' | 'en';
  when: (iso: string | null) => string;
  days: (n: number) => string;
}) {
  const t = copy.access.share;
  const left = daysLeft(row.expiresAt);
  let sub: string;
  if (row.kind === 'owner') sub = `${copy.roles.owner} · ${row.email ?? ''}`;
  else if (row.kind === 'team') sub = plural(locale, t.teamPeople, row.count ?? 0);
  else if (row.kind === 'invitation') {
    const sent = when(row.createdAt);
    sub =
      sent && left !== null
        ? fmt(t.pendingSent, { when: sent, days: days(left) })
        : fmt(t.pendingExpiry, { days: days(left ?? 0) });
  } else if (row.viaTeams.length > 0) {
    const names = row.viaTeams.join(', ');
    sub = row.direct ? fmt(t.directAndTeam, { team: names }) : fmt(t.viaTeam, { team: names });
  } else sub = t.direct;

  return (
    <div className="flex min-w-0 items-center gap-3 max-md:row-span-2">
      {row.kind === 'team' ? (
        <TeamTile size={28} />
      ) : row.kind === 'invitation' ? (
        <span
          aria-hidden="true"
          className="border-control-border text-fg-muted inline-flex size-7 shrink-0 items-center justify-center rounded-full border border-dashed"
        >
          <Mail className="size-3.5" />
        </span>
      ) : (
        <PersonAvatar id={row.refId} name={row.name} email={row.email} size={28} />
      )}
      <div className="min-w-0">
        <p className="flex flex-wrap items-center gap-x-2 text-sm font-medium break-words">
          <span className="min-w-0 break-all">
            {row.name}
            {isMe ? ` ${t.you}` : ''}
          </span>
          {row.kind === 'owner' ? (
            <span className="border-control-border inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-mono text-[0.625rem] tracking-[1.5px] uppercase">
              <Crown className="size-3" aria-hidden="true" />
              {t.ownerBadge}
            </span>
          ) : null}
        </p>
        <p className="text-fg-muted text-xs break-words">{sub}</p>
        {row.capped && row.effective ? (
          <p className="text-warn mt-0.5 text-xs">
            {fmt(t.capped, { role: (copy.roles[row.effective] ?? row.effective).toLowerCase() })}
          </p>
        ) : null}
      </div>
    </div>
  );
}

/** Role selector, effective role and the row's action. */
function RoleCells({
  row,
  copy,
  isOwner,
  busy,
  roleName,
  onRole,
  onRemove,
  onResend,
  onRevoke,
}: {
  row: AccessRow;
  copy: ShareCopy;
  isOwner: boolean;
  busy: boolean;
  roleName: (role: Role) => string;
  onRole: (role: ProjectRole) => void;
  onRemove: () => void;
  onResend: () => void;
  onRevoke: () => void;
}) {
  const t = copy.access.share;
  const role = row.role ?? 'viewer';
  const editable = isOwner && row.kind !== 'invitation' && row.entryId !== null;
  const options = row.kind === 'team' ? (['editor', 'viewer'] as const) : PROJECT_ROLES;
  return (
    <>
      <div className="max-md:col-start-2 max-md:row-start-1 max-md:justify-self-end">
        {editable ? (
          <Select
            className="h-9 w-full max-md:w-32"
            aria-label={fmt(t.roleOf, { name: row.name })}
            value={role}
            disabled={busy}
            onChange={(event) => onRole(event.target.value as ProjectRole)}
          >
            {options.map((value) => (
              <option key={value} value={value}>
                {roleName(value)}
              </option>
            ))}
          </Select>
        ) : (
          <span className={roleClass}>{roleName(role)}</span>
        )}
      </div>
      <p
        className={cn(
          roleClass,
          'flex items-center gap-1 max-md:col-start-2 max-md:row-start-2 max-md:justify-self-end max-md:text-[0.625rem]',
          row.capped ? 'text-warn' : 'max-md:hidden',
        )}
      >
        {row.capped && row.effective ? (
          <ArrowDownToLine className="size-3" aria-hidden="true" />
        ) : null}
        {roleName(row.effective ?? role)}
      </p>
      <div
        className={cn(
          'flex justify-end',
          row.kind === 'invitation'
            ? 'max-md:col-span-3 max-md:row-start-3 max-md:justify-start'
            : 'max-md:col-start-3 max-md:row-start-1',
        )}
      >
        <RowAction
          row={row}
          copy={copy}
          isOwner={isOwner}
          busy={busy}
          onRemove={onRemove}
          onResend={onResend}
          onRevoke={onRevoke}
        />
      </div>
    </>
  );
}

function RowAction({
  row,
  copy,
  isOwner,
  busy,
  onRemove,
  onResend,
  onRevoke,
}: {
  row: AccessRow;
  copy: ShareCopy;
  isOwner: boolean;
  busy: boolean;
  onRemove: () => void;
  onResend: () => void;
  onRevoke: () => void;
}) {
  const t = copy.access.share;
  if (!isOwner) return null;
  if (row.kind === 'invitation') {
    return (
      <span className="flex items-center gap-1">
        <Button type="button" variant="ghost" size="sm" disabled={busy} onClick={onResend}>
          {t.resend}
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="sm"
          className="text-destructive hover:text-destructive"
          disabled={busy}
          onClick={onRevoke}
        >
          {t.revoke}
        </Button>
      </span>
    );
  }
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      className="size-9"
      aria-label={fmt(t.remove, { name: row.name })}
      disabled={busy}
      onClick={onRemove}
    >
      <X aria-hidden="true" />
    </Button>
  );
}
