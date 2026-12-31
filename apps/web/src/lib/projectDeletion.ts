// SPDX-License-Identifier: AGPL-3.0-or-later
// Archiving, recovering and deleting a project (docs/project-deletion.md): what the confirmation
// says and what each refusal means.
import { ApiError } from './api.ts';
import { type Locale, type Messages, plural } from './i18n/index.ts';

/** What deleting the project would take, counted by the API. */
export interface ProjectDeletionPreview {
  title: string;
  shots: number;
  frames: number;
  voice_blocks: number;
  montage_takes: number;
  permits: number;
  people: number;
  files: number;
  share_links: number;
  /** Generations approved or running: already paid for, they hold the deletion. */
  generating: number;
}

type Copy = Messages['projectDeletion'];

/** Same comparison as the server: the title, spaces around it aside. */
export function confirmsTitle(typed: string, title: string): boolean {
  return typed.trim() !== '' && typed.trim() === title.trim();
}

/** «Se borran sus 34 planos con sus viñetas, el guion y las voces y 126 archivos.»: only what it has. */
export function whatGoes(locale: Locale, t: Copy, p: ProjectDeletionPreview): string {
  const parts = [
    p.shots > 0
      ? plural(locale, p.frames > 0 ? t.goes.shotsWithFrames : t.goes.shots, p.shots)
      : '',
    ...(p.voice_blocks > 0 ? [t.goes.script, t.goes.voices] : []),
    p.montage_takes > 0 ? t.goes.montage : '',
    p.permits > 0 ? t.goes.permits : '',
    p.people > 0 ? t.goes.people : '',
    p.files > 0 ? plural(locale, t.goes.files, p.files) : '',
  ].filter(Boolean);
  if (parts.length === 0) return t.goes.empty;
  const list = new Intl.ListFormat(locale, { type: 'conjunction' }).format(parts);
  return t.goes.line.replace('{list}', () => list);
}

/** Why archiving or recovering did not work, in the person's words. */
export function moveError(copy: Pick<Messages, 'projectDeletion' | 'errors'>, e: unknown): string {
  if (!(e instanceof ApiError)) return copy.errors.unknown;
  if (e.code === 'project_limit') return copy.projectDeletion.planFull;
  return copy.errors[e.kind];
}

const KEY = 'lw:project-archived';

/** The archived project, carried to the list it lands on, which offers to undo it. */
export function rememberArchived(project: { slug: string; title: string }): void {
  try {
    sessionStorage.setItem(KEY, JSON.stringify(project));
  } catch {
    // Without storage the project is still in «Archivados».
  }
}

export function takeArchived(): { slug: string; title: string } | null {
  try {
    const raw = sessionStorage.getItem(KEY);
    sessionStorage.removeItem(KEY);
    return raw ? JSON.parse(raw) : null;
  } catch {
    return null;
  }
}
