// SPDX-License-Identifier: AGPL-3.0-or-later
// E90u / M90e · Where an invitation lands besides the workspace (ADR-038): an optional team, and an
// optional project with its role. Shared by InviteDialog and InviteCard so both forms stay alike.
import { PROJECT_ROLES, type ProjectRole } from '../../lib/access.ts';
import { Label, Select } from '../ui/input.tsx';
import type { InviteCopy } from './InviteDialog.tsx';

export interface Landing {
  teamId: string;
  projectId: string;
  projectRole: ProjectRole;
}

export const NO_LANDING: Landing = { teamId: '', projectId: '', projectRole: 'editor' };

export default function InviteLandingFields({
  idPrefix,
  copy,
  teams,
  projects,
  value,
  onChange,
  compact = false,
}: {
  idPrefix: string;
  copy: InviteCopy;
  teams: { id: string; name: string }[];
  projects: { id: string; title: string }[];
  value: Landing;
  onChange: (next: Landing) => void;
  /** The side card hides the labels (the empty option says what the field is). */
  compact?: boolean;
}) {
  const i = copy.access.invite;
  const label = (htmlFor: string, text: string) => (
    <Label htmlFor={htmlFor} className={compact ? 'sr-only' : undefined}>
      {text}
    </Label>
  );
  const control = compact ? 'h-11' : 'h-11 @xl:h-10';
  return (
    <>
      {teams.length > 0 ? (
        <div>
          {label(`${idPrefix}-team`, i.team)}
          <Select
            id={`${idPrefix}-team`}
            className={control}
            value={value.teamId}
            onChange={(event) => onChange({ ...value, teamId: event.target.value })}
          >
            <option value="">{compact ? `${i.team}: ${i.noTeam}` : i.noTeam}</option>
            {teams.map((team) => (
              <option key={team.id} value={team.id}>
                {team.name}
              </option>
            ))}
          </Select>
        </div>
      ) : null}
      {projects.length > 0 ? (
        <div className="flex flex-col gap-3 @md:flex-row">
          <div className="min-w-0 flex-1">
            {label(`${idPrefix}-project`, i.project)}
            <Select
              id={`${idPrefix}-project`}
              className={control}
              value={value.projectId}
              onChange={(event) => onChange({ ...value, projectId: event.target.value })}
            >
              <option value="">{compact ? `${i.project}: ${i.noProject}` : i.noProject}</option>
              {projects.map((project) => (
                <option key={project.id} value={project.id}>
                  {project.title}
                </option>
              ))}
            </Select>
          </div>
          {value.projectId ? (
            <div className="@md:w-44">
              {label(`${idPrefix}-project-role`, i.projectRole)}
              <Select
                id={`${idPrefix}-project-role`}
                className={control}
                value={value.projectRole}
                onChange={(event) =>
                  onChange({ ...value, projectRole: event.target.value as ProjectRole })
                }
              >
                {PROJECT_ROLES.map((role) => (
                  <option key={role} value={role}>
                    {compact ? `${i.projectRole}: ${copy.roles[role]}` : copy.roles[role]}
                  </option>
                ))}
              </Select>
            </div>
          ) : null}
        </div>
      ) : null}
      <p className="text-fg-muted text-xs">
        {value.projectId ? i.projectHelp : value.teamId ? null : i.noLanding}
      </p>
    </>
  );
}
