// SPDX-License-Identifier: AGPL-3.0-or-later
// What the teams and invitations screens (E73) read: teams, members, invitations and, for each
// team, the projects it gives access to. The owner's page loads it on the server and the island
// loads it again after every change, so it takes any `Api`.
import type { Api } from './api.ts';
import type {
  Invitation,
  Member,
  Privacy,
  ProjectAccess,
  ProjectSummary,
  Role,
  Team,
} from './types.ts';

export interface TeamProject {
  entryId: string;
  id: string;
  slug: string;
  title: string;
  privacy: Privacy;
  role: Role;
}

export interface TeamsData {
  teams: Team[];
  members: Member[];
  projects: ProjectSummary[];
  /** team id → the projects it can open. */
  teamProjects: Record<string, TeamProject[]>;
  invitations: Invitation[];
}

/** Groups the team entries of every project by team (a team without entries has an empty list). */
export function teamProjectsMap(
  teams: Team[],
  projects: ProjectSummary[],
  access: Record<string, ProjectAccess | undefined>,
): Record<string, TeamProject[]> {
  const out: Record<string, TeamProject[]> = Object.fromEntries(teams.map((t) => [t.id, []]));
  for (const project of projects) {
    for (const entry of access[project.slug]?.entries ?? []) {
      if (entry.kind !== 'team' || !entry.team_id) continue;
      out[entry.team_id]?.push({
        entryId: entry.id,
        id: project.id,
        slug: project.slug,
        title: project.title,
        privacy: project.privacy,
        role: entry.role,
      });
    }
  }
  for (const list of Object.values(out)) list.sort((a, b) => a.title.localeCompare(b.title));
  return out;
}

/**
 * One round of reads. `access` also reads who is on each project (one call per project, fine for a
 * personal workspace) to say which projects each team opens; a project that fails to answer is left
 * out instead of failing the page.
 */
export async function loadTeamsData(api: Api, access = true): Promise<TeamsData> {
  const [teams, members, projects, invitations] = await Promise.all([
    api.teams(),
    api.members(),
    api.projects(),
    api.invitations(),
  ]);
  const entries = access
    ? await Promise.all(
        projects.map(async (p) => {
          try {
            return [p.slug, await api.projectAccess(p.slug)] as const;
          } catch {
            return [p.slug, undefined] as const;
          }
        }),
      )
    : [];
  return {
    teams,
    members,
    projects,
    teamProjects: teamProjectsMap(teams, projects, Object.fromEntries(entries)),
    invitations,
  };
}
