// SPDX-License-Identifier: AGPL-3.0-or-later
// E73d · Create a team: a name, people and, optionally, a project to give it. The team only sees
// what is added to it.
import { FolderOpen, Plus, X } from 'lucide-react';
import { useState } from 'react';
import { PROJECT_ROLES } from '../../lib/access.ts';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt } from '../../lib/i18n/index.ts';
import type { TeamsData } from '../../lib/teamsData.ts';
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
import { PersonAvatar } from './Avatar.tsx';
import type { AccessCopy } from './TeamsPanel.tsx';

export default function CreateTeamDialog({
  data,
  copy,
  onCreated,
  variant = 'default',
}: {
  data: TeamsData;
  copy: AccessCopy;
  onCreated: (teamId: string, partial: boolean) => void;
  variant?: 'default' | 'outline';
}) {
  const t = copy.access.teams;
  const [open, setOpen] = useState(false);
  const [name, setName] = useState('');
  const [people, setPeople] = useState<string[]>([]);
  const [project, setProject] = useState('');
  const [role, setRole] = useState<Role>('editor');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const candidates = data.members.filter(
    (m) => m.id && m.role !== 'owner' && !people.includes(m.id),
  );
  const chosen = people
    .map((id) => data.members.find((m) => m.id === id))
    .filter((m): m is NonNullable<typeof m> => !!m);

  function reset() {
    setName('');
    setPeople([]);
    setProject('');
    setRole('editor');
    setError(null);
  }

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setError(null);
    const api = browserApi();
    try {
      const team = await api.createTeam(name.trim());
      let partial = false;
      for (const id of people) {
        try {
          await api.addTeamMember(team.id, id);
        } catch {
          partial = true;
        }
      }
      const picked = data.projects.find((p) => p.id === project);
      if (picked) {
        try {
          await api.addProjectAccess(picked.slug, { role, team_id: team.id });
        } catch {
          partial = true;
        }
      }
      setOpen(false);
      reset();
      onCreated(team.id, partial);
    } catch (err) {
      const duplicate = err instanceof ApiError && err.status === 409;
      const kind = err instanceof ApiError ? err.kind : 'unknown';
      setError(duplicate ? t.nameTaken : (copy.errors[kind] ?? t.saveFailed));
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) reset();
      }}
    >
      <DialogTrigger asChild>
        <Button variant={variant} className="@max-xl:w-full">
          <Plus aria-hidden="true" />
          {t.create}
        </Button>
      </DialogTrigger>
      <DialogContent
        closeLabel={copy.common.close}
        className="max-w-[35rem] p-0 max-md:top-auto max-md:bottom-0 max-md:left-0 max-md:w-full max-md:max-w-none max-md:translate-x-0 max-md:translate-y-0 max-md:rounded-b-none"
      >
        <form onSubmit={submit}>
          <div className="flex flex-col gap-4 px-6 pt-5 pb-5 max-md:px-4">
            <div>
              <p className="label-mono text-[0.625rem]">{t.createEyebrow}</p>
              <DialogTitle className="mt-1.5">{t.createTitle}</DialogTitle>
              <DialogDescription className="sr-only">{t.accessHint}</DialogDescription>
            </div>
            <div>
              <Label htmlFor="team-name">{t.nameLabel}</Label>
              <Input
                id="team-name"
                required
                maxLength={120}
                autoComplete="off"
                placeholder={t.namePlaceholder}
                value={name}
                onChange={(event) => setName(event.target.value)}
              />
            </div>
            <div>
              <p className="label-mono pb-1.5">{fmt(t.peopleLabel, { n: chosen.length })}</p>
              <div className="flex flex-wrap items-center gap-2">
                {chosen.map((m) => (
                  <span
                    key={m.id}
                    className="border-control-border inline-flex h-8 items-center gap-1.5 rounded-full border pr-1 pl-1"
                  >
                    <PersonAvatar id={m.id ?? m.email} name={m.name} email={m.email} size={22} />
                    <span className="text-[0.8125rem]">{m.name ?? m.email}</span>
                    <button
                      type="button"
                      aria-label={fmt(t.peopleRemove, { name: m.name ?? m.email })}
                      className="text-fg-muted hover:text-fg focus-visible:ring-accent inline-flex size-6 items-center justify-center rounded-full outline-none focus-visible:ring-2"
                      onClick={() => setPeople((list) => list.filter((id) => id !== m.id))}
                    >
                      <X className="size-3.5" aria-hidden="true" />
                    </button>
                  </span>
                ))}
                {candidates.length > 0 ? (
                  <div className="w-48">
                    <Select
                      aria-label={t.peopleAdd}
                      value=""
                      onChange={(event) => {
                        const id = event.target.value;
                        if (id) setPeople((list) => [...list, id]);
                      }}
                    >
                      <option value="">{t.peopleAdd}</option>
                      {candidates.map((m) => (
                        <option key={m.id} value={m.id}>
                          {m.name ?? m.email}
                        </option>
                      ))}
                    </Select>
                  </div>
                ) : null}
              </div>
            </div>
            <div>
              <p className="label-mono pb-1.5">{t.accessLabel}</p>
              <div className="flex gap-2">
                <div className="min-w-0 flex-1">
                  <Select
                    aria-label={t.accessProject}
                    value={project}
                    onChange={(event) => setProject(event.target.value)}
                  >
                    <option value="">{t.accessProject}</option>
                    {data.projects.map((p) => (
                      <option key={p.id} value={p.id}>
                        {p.title}
                      </option>
                    ))}
                  </Select>
                </div>
                <div className="w-32">
                  <Select
                    aria-label={t.giveAccessRole}
                    value={role}
                    onChange={(event) => setRole(event.target.value as Role)}
                  >
                    {PROJECT_ROLES.filter((r) => r !== 'client').map((r) => (
                      <option key={r} value={r}>
                        {copy.roles[r]}
                      </option>
                    ))}
                  </Select>
                </div>
              </div>
              <p className="text-fg-muted mt-2 flex items-center gap-1.5 text-xs">
                <FolderOpen className="size-3.5 shrink-0" aria-hidden="true" />
                {t.accessHint}
              </p>
            </div>
            {error ? (
              <p role="alert" className="text-destructive text-sm">
                {error}
              </p>
            ) : null}
          </div>
          <div className="border-border flex justify-end gap-2 border-t px-6 py-4 max-md:px-4">
            <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
              {t.cancel}
            </Button>
            <Button type="submit" disabled={busy || name.trim() === ''}>
              <Plus aria-hidden="true" />
              {busy ? t.creating : t.create}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
