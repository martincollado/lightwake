// SPDX-License-Identifier: AGPL-3.0-or-later
// E73a/b · Teams in Settings (M73a/b on a phone): the list, and the detail of one team with its
// people and the projects it can open. Only the owner manages; the list and the detail are two
// screens on a narrow container and sit side by side on a wide one.
import {
  ChevronLeft,
  ChevronRight,
  FolderClosed,
  FolderPlus,
  Lock,
  Pencil,
  Trash2,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { useCallback, useRef, useState } from 'react';
import { PROJECT_ROLES } from '../../lib/access.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { requiredName } from '../../lib/autosaveFields.ts';
import { fmt, type Messages, plural } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave, useLeaveGuard } from '../../lib/leaveGuard.ts';
import { loadTeamsData, type TeamsData } from '../../lib/teamsData.ts';
import type { Role, Team } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import { StatusBadge } from '../StatusBadge.tsx';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Input, Select } from '../ui/input.tsx';
import { AvatarStack, PersonAvatar, TeamTile } from './Avatar.tsx';
import CreateTeamDialog from './CreateTeamDialog.tsx';

export interface AccessCopy {
  access: Messages['access'];
  common: Messages['common'];
  errors: Messages['errors'];
  roles: Messages['enums']['role'];
}

const roleClass = 'font-mono text-[0.6875rem] tracking-[1.5px] uppercase';

export default function TeamsPanel({
  initial,
  selectedId,
  locale,
  copy,
}: {
  initial: TeamsData;
  selectedId: string | null;
  locale: 'es' | 'en';
  copy: AccessCopy;
}) {
  const t = copy.access.teams;
  const [data, setData] = useState(initial);
  const [selected, setSelected] = useState<string | null>(
    initial.teams.some((team) => team.id === selectedId) ? selectedId : null,
  );
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState(false);

  const team = data.teams.find((entry) => entry.id === selected) ?? null;

  const leaving: LeaveRef = useRef(null);
  // a name being typed is saved before its team leaves the screen
  const select = useCallback(async (id: string | null) => {
    if (!(await mayLeave(leaving))) return;
    setSelected(id);
    setMessage(null);
    const url = new URL(window.location.href);
    if (id) url.searchParams.set('team', id);
    else url.searchParams.delete('team');
    window.history.replaceState(null, '', url);
  }, []);

  const reload = useCallback(async () => {
    setData(await loadTeamsData(browserApi()));
  }, []);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setMessage(null);
    try {
      await action();
      await reload();
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? t.saveFailed });
    } finally {
      setBusy(false);
    }
  }

  const onCreated = (id: string, partial: boolean) => {
    void reload().then(() => {
      void select(id);
      setMessage({ tone: partial ? 'error' : 'ok', text: partial ? t.partial : t.created });
    });
  };
  const people = (n: number) => plural(locale, t.people, n);
  const projects = (n: number) => plural(locale, t.projects, n);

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
      <div className="@xl:flex @xl:items-start @xl:gap-7">
        <div
          className={cn('min-w-0', team ? '@xl:w-72 @xl:shrink-0 @max-xl:hidden' : '@xl:w-full')}
        >
          <div className="mb-3 flex items-center justify-between gap-3">
            <p className="label-mono text-[0.625rem]">
              {fmt(t.listLabel, { n: data.teams.length })}
            </p>
            {!team ? (
              <span className="@max-xl:hidden">
                <CreateTeamDialog data={data} copy={copy} onCreated={onCreated} />
              </span>
            ) : null}
          </div>
          {data.teams.length === 0 ? (
            <div className="border-border rounded-lg border border-dashed p-6 text-center">
              <p className="font-display text-lg">{t.emptyTitle}</p>
              <p className="text-fg-muted mt-1 text-sm">{t.emptyBody}</p>
            </div>
          ) : (
            <ul className="border-border bg-surface overflow-hidden rounded-lg border">
              {data.teams.map((entry) => {
                const count = data.teamProjects[entry.id]?.length ?? 0;
                const active = entry.id === selected;
                return (
                  <li key={entry.id} className="border-border border-b last:border-b-0">
                    <button
                      type="button"
                      aria-label={fmt(t.open, { name: entry.name })}
                      aria-current={active ? 'true' : undefined}
                      onClick={() => void select(entry.id)}
                      className={cn(
                        'focus-visible:ring-accent flex min-h-11 w-full items-center gap-3 px-4 py-3.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset',
                        active
                          ? 'bg-accent-soft border-l-accent border-l-[3px]'
                          : 'hover:bg-surface-2/60',
                      )}
                    >
                      <TeamTile size={36} />
                      <span className="min-w-0 flex-1">
                        <span className="font-display block truncate text-[0.9375rem] font-semibold">
                          {entry.name}
                        </span>
                        {team ? null : (
                          <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
                            <AvatarStack
                              people={entry.members}
                              size={24}
                              label={people(entry.members.length)}
                            />
                            <ProjectCount count={count} t={t} projects={projects} />
                          </span>
                        )}
                        {team ? (
                          <span className="text-fg-muted block truncate text-xs">
                            {people(entry.members.length)}
                          </span>
                        ) : null}
                      </span>
                      <ChevronRight className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
          {team ? (
            <div className="mt-4 @max-xl:hidden">
              <CreateTeamDialog variant="outline" data={data} copy={copy} onCreated={onCreated} />
            </div>
          ) : null}
          {!team && data.teams.length > 0 ? (
            <p className="text-fg-muted mt-4 max-w-3xl text-xs">{t.note}</p>
          ) : null}
          <div className="mt-5 @xl:hidden">
            {!team ? <CreateTeamDialog data={data} copy={copy} onCreated={onCreated} /> : null}
          </div>
        </div>

        {team ? (
          <TeamDetail
            key={team.id}
            team={team}
            data={data}
            copy={copy}
            locale={locale}
            busy={busy}
            run={run}
            leaving={leaving}
            onRenamed={() => void reload()}
            onBack={() => void select(null)}
            onDeleted={() => void select(null)}
          />
        ) : null}
      </div>
    </div>
  );
}

function ProjectCount({
  count,
  t,
  projects,
}: {
  count: number;
  t: Messages['access']['teams'];
  projects: (n: number) => string;
}) {
  if (count === 0) {
    return <StatusBadge tone="warn">{t.noProjects}</StatusBadge>;
  }
  return (
    <span className="text-fg-muted inline-flex items-center gap-1.5 text-xs">
      <FolderClosed className="size-3.5" aria-hidden="true" />
      {projects(count)}
    </span>
  );
}

function TeamDetail({
  team,
  data,
  copy,
  locale,
  busy,
  run,
  onBack,
  onDeleted,
  leaving,
  onRenamed,
}: {
  team: Team;
  data: TeamsData;
  copy: AccessCopy;
  locale: 'es' | 'en';
  busy: boolean;
  run: (action: () => Promise<void>) => Promise<void>;
  onBack: () => void;
  onDeleted: () => void;
  leaving: LeaveRef;
  onRenamed: () => void;
}) {
  const t = copy.access.teams;
  const [renaming, setRenaming] = useState(false);
  const [adding, setAdding] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [grant, setGrant] = useState(false);
  const [grantProject, setGrantProject] = useState('');
  const [grantRole, setGrantRole] = useState<Role>('editor');
  const api = browserApi();
  const inTeam = new Set(team.members.map((m) => m.id));
  const candidates = data.members.filter((m) => m.id && !inTeam.has(m.id) && m.role !== 'owner');
  const given = data.teamProjects[team.id] ?? [];
  const givenIds = new Set(given.map((p) => p.id));
  const openProjects = data.projects.filter((p) => !givenIds.has(p.id));

  return (
    <section className="min-w-0 flex-1 @max-xl:mt-0" aria-label={team.name}>
      <button
        type="button"
        onClick={onBack}
        className="text-fg-muted hover:text-fg focus-visible:ring-accent mb-3 inline-flex items-center gap-1 text-sm outline-none focus-visible:ring-2 @xl:hidden"
      >
        <ChevronLeft className="size-4" aria-hidden="true" />
        {t.back}
      </button>

      <header className="flex flex-wrap items-center gap-3">
        <TeamTile size={48} />
        <div className="min-w-0 flex-1">
          {renaming ? (
            <RenameTeam
              team={team}
              copy={copy}
              leaving={leaving}
              onSaved={onRenamed}
              onClose={() => setRenaming(false)}
            />
          ) : (
            <h3 className="font-display truncate text-2xl">{team.name}</h3>
          )}
          <p className="text-fg-muted text-sm">{plural(locale, t.people, team.members.length)}</p>
        </div>
        {!renaming ? (
          <div className="flex flex-wrap items-center gap-2 @max-xl:w-full">
            <Button variant="ghost" size="sm" onClick={() => setRenaming(true)}>
              <Pencil aria-hidden="true" />
              {t.rename}
            </Button>
            <Button variant="ghost" size="sm" onClick={() => setDeleting(true)}>
              <Trash2 aria-hidden="true" />
              {t.delete}
            </Button>
            <Button className="@max-xl:w-full" onClick={() => setAdding((v) => !v)}>
              <UserPlus aria-hidden="true" />
              {t.addPeople}
            </Button>
          </div>
        ) : null}
      </header>

      {deleting ? (
        <div
          role="alertdialog"
          aria-label={fmt(t.deleteTitle, { name: team.name })}
          className="bg-surface-2 mt-4 rounded-md px-4 py-3"
        >
          <p className="text-sm font-medium">{fmt(t.deleteTitle, { name: team.name })}</p>
          <p className="text-fg-muted mt-1 text-[0.8125rem]">{t.deleteBody}</p>
          <div className="mt-3 flex gap-2">
            <Button
              size="sm"
              variant="destructive"
              disabled={busy}
              onClick={() =>
                void run(async () => {
                  await api.deleteTeam(team.id);
                  onDeleted();
                })
              }
            >
              {t.deleteConfirm}
            </Button>
            <Button size="sm" variant="ghost" onClick={() => setDeleting(false)}>
              {t.keep}
            </Button>
          </div>
        </div>
      ) : null}

      {adding ? (
        <div className="border-border mt-4 rounded-md border p-3">
          <p className="label-mono pb-2 text-[0.625rem]">
            {fmt(t.addPeopleTitle, { name: team.name })}
          </p>
          {candidates.length === 0 ? (
            <p className="text-fg-muted text-sm">{t.addPeopleNone}</p>
          ) : (
            <ul>
              {candidates.map((m) => (
                <li key={m.id} className="flex items-center gap-3 py-1.5">
                  <PersonAvatar id={m.id ?? m.email} name={m.name} email={m.email} size={26} />
                  <span className="min-w-0 flex-1 truncate text-sm">{m.name ?? m.email}</span>
                  <Button
                    size="sm"
                    variant="outline"
                    disabled={busy}
                    aria-label={fmt(t.addOne, { name: m.name ?? m.email })}
                    onClick={() =>
                      void run(async () => void (await api.addTeamMember(team.id, m.id as string)))
                    }
                  >
                    {copy.access.share.teamAdd}
                  </Button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ) : null}

      <p className="label-mono mt-6 border-b border-border pb-2 text-[0.625rem]">
        {fmt(t.people_h, { n: team.members.length })}
      </p>
      {team.members.length === 0 ? (
        <p className="text-fg-muted py-3 text-sm">{t.noPeople}</p>
      ) : (
        <ul>
          {team.members.map((m) => (
            <li key={m.id} className="border-border flex items-center gap-3 border-b py-2.5">
              <PersonAvatar id={m.id} name={m.name} email={m.email} size={28} />
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium">{m.name ?? m.email}</p>
                <p className="text-fg-muted truncate text-xs @max-xl:hidden">{m.email}</p>
              </div>
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                aria-label={fmt(t.removeFromTeamLabel, { name: m.name ?? m.email })}
                onClick={() =>
                  void run(async () => void (await api.removeTeamMember(team.id, m.id)))
                }
              >
                <span className="@max-xl:hidden">{t.removeFromTeam}</span>
                <X className="size-4 @xl:hidden" aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      )}

      <div className="mt-6 flex flex-wrap items-center justify-between gap-2 border-b border-border pb-2">
        <p className="label-mono text-[0.625rem]">{fmt(t.projectsHeading, { n: given.length })}</p>
        <Button
          variant="outline"
          size="sm"
          disabled={openProjects.length === 0}
          onClick={() => setGrant((v) => !v)}
        >
          <FolderPlus aria-hidden="true" />
          {openProjects.length === 0 && given.length > 0 ? t.giveAccessNone : t.giveAccess}
        </Button>
      </div>
      {grant && openProjects.length > 0 ? (
        <form
          className="mt-3 flex flex-wrap gap-2"
          onSubmit={(event) => {
            event.preventDefault();
            const project = openProjects.find((p) => p.id === grantProject);
            if (!project) return;
            void run(async () => {
              await api.addProjectAccess(project.slug, { role: grantRole, team_id: team.id });
              setGrant(false);
              setGrantProject('');
            });
          }}
        >
          <div className="min-w-0 flex-1 basis-48">
            <Select
              aria-label={t.giveAccessPick}
              value={grantProject}
              onChange={(e) => setGrantProject(e.target.value)}
            >
              <option value="">{t.accessProject}</option>
              {openProjects.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.title}
                </option>
              ))}
            </Select>
          </div>
          <div className="w-32">
            <Select
              aria-label={t.giveAccessRole}
              value={grantRole}
              onChange={(e) => setGrantRole(e.target.value as Role)}
            >
              {PROJECT_ROLES.filter((r) => r !== 'client').map((r) => (
                <option key={r} value={r}>
                  {copy.roles[r]}
                </option>
              ))}
            </Select>
          </div>
          <Button type="submit" disabled={busy || !grantProject}>
            {copy.access.share.teamAdd}
          </Button>
        </form>
      ) : null}
      {given.length === 0 ? (
        <p className="text-fg-muted py-3 text-sm">{t.noProjectsBody}</p>
      ) : (
        <ul>
          {given.map((p) => (
            <li
              key={p.entryId}
              className="border-border flex flex-wrap items-center gap-x-3 gap-y-2 border-b py-2.5"
            >
              <FolderClosed className="text-fg size-4 shrink-0" aria-hidden="true" />
              <span className="min-w-32 flex-1 truncate text-sm font-medium">
                {p.title}{' '}
                <span
                  className={cn(
                    roleClass,
                    'text-fg-muted ml-1 inline-flex items-center gap-1 text-[0.625rem]',
                  )}
                >
                  {p.privacy === 'private' ? (
                    <Lock className="size-3" aria-hidden="true" />
                  ) : (
                    <Users className="size-3" aria-hidden="true" />
                  )}
                  <span className="@max-xl:sr-only">
                    {p.privacy === 'private' ? t.privateTag : t.sharedTag}
                  </span>
                </span>
              </span>
              <div className="w-28">
                <Select
                  className="h-8"
                  aria-label={fmt(t.roleIn, { name: p.title })}
                  value={p.role}
                  disabled={busy}
                  onChange={(event) =>
                    void run(
                      async () =>
                        void (await api.setProjectAccessRole(
                          p.slug,
                          p.entryId,
                          event.target.value as Role,
                        )),
                    )
                  }
                >
                  {PROJECT_ROLES.filter((r) => r !== 'client').map((r) => (
                    <option key={r} value={r}>
                      {copy.roles[r]}
                    </option>
                  ))}
                </Select>
              </div>
              <Button
                variant="ghost"
                size="sm"
                disabled={busy}
                aria-label={fmt(t.removeAccessLabel, { name: p.title })}
                onClick={() =>
                  void run(async () => void (await api.removeProjectAccess(p.slug, p.entryId)))
                }
              >
                <span className="@max-xl:hidden">{t.removeAccess}</span>
                <X className="size-4 @xl:hidden" aria-hidden="true" />
              </Button>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

/** The team's name, saved when the field is left or «Done»: never half-typed, others see it. */
function RenameTeam({
  team,
  copy,
  leaving,
  onSaved,
  onClose,
}: {
  team: Team;
  copy: AccessCopy;
  leaving: LeaveRef;
  onSaved: () => void;
  onClose: () => void;
}) {
  const t = copy.access.teams;
  const stored = useRef({ name: team.name });
  const auto = useAutosave<{ name: string }, { name: string }, { name?: string }>({
    row: stored.current,
    draftOf: (row) => ({ ...row }),
    patchOf: (_field, draft, row) => {
      const made = requiredName(draft.name, row.name);
      return made.ok ? made : { ok: false, message: t.nameRequired };
    },
    revisionOf: () => undefined,
    save: async ({ name = stored.current.name }) => {
      await browserApi().renameTeam(team.id, name);
      stored.current = { name };
      return stored.current;
    },
    reload: async () => stored.current,
    describe: describeSave(copy.errors, t.saveFailed),
    onSaved,
  });
  const { controller } = auto;
  const guard = useLeaveGuard(controller, leaving);
  return (
    <form
      className="flex flex-col gap-2"
      noValidate
      onSubmit={async (event) => {
        event.preventDefault();
        if (await guard.leave()) onClose();
      }}
    >
      <Input
        aria-label={t.renameLabel}
        aria-invalid={auto.invalid.name ? true : undefined}
        value={auto.draft.name}
        maxLength={120}
        onChange={(event) => controller.set('name', event.target.value, 'blur')}
        onBlur={() => void controller.flush()}
        autoFocus
      />
      <FieldError message={auto.invalid.name} />
      <AutosaveBar
        auto={auto}
        copy={copy.common.autosave}
        onDiscard={
          guard.unsaved
            ? () => {
                guard.discard();
                onClose();
              }
            : undefined
        }
      >
        <Button type="submit" variant="outline">
          {copy.common.done}
        </Button>
      </AutosaveBar>
    </form>
  );
}
