// SPDX-License-Identifier: AGPL-3.0-or-later

import type { TargetProject, TargetShot } from './api';

/** Lower case without accents, so `plano` finds `Plano` and `luz` finds `Luz`. */
export function fold(text: string): string {
  return text
    .normalize('NFD')
    .replace(/\p{Diacritic}/gu, '')
    .toLowerCase();
}

export function shotMatches(shot: TargetShot, query: string): boolean {
  const q = fold(query.trim());
  if (!q) return true;
  return fold(`${shot.code} ${shot.label} ${shot.part}`).includes(q);
}

export interface PickerProject {
  project: TargetProject;
  /** Shots to show under the project, or null when it is collapsed. */
  shots: TargetShot[] | null;
}

/**
 * What the picker lists for a search. A project shows when its title matches, or when one of its
 * already-loaded shots does (shots are fetched per project, so a search cannot see the others).
 * The expanded project lists the shots that match, or all of them when the title matches.
 */
export function visibleProjects(
  projects: TargetProject[],
  loaded: Record<string, TargetShot[]>,
  expanded: string | null,
  query: string,
): PickerProject[] {
  const q = fold(query.trim());
  const out: PickerProject[] = [];
  for (const project of projects) {
    const titleHit = !q || fold(`${project.title} ${project.kind}`).includes(q);
    const shots = loaded[project.id] ?? [];
    const shotHits = q ? shots.filter((s) => shotMatches(s, q)) : shots;
    if (!titleHit && shotHits.length === 0) continue;
    const open = expanded === project.id || (q !== '' && !titleHit);
    out.push({ project, shots: open ? (titleHit ? shots : shotHits) : null });
  }
  return out;
}
