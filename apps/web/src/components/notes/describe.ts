// SPDX-License-Identifier: AGPL-3.0-or-later
import { ApiError } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';

export type NotesCopy = Pick<Messages, 'projectNotes' | 'deletes' | 'common' | 'errors' | 'enums'>;

/** What to say about a failed write of a note or of the idea sentence. */
export function describeFailure(copy: NotesCopy, error: unknown): string {
  const t = copy.projectNotes;
  if (!(error instanceof ApiError)) return t.failed;
  if (error.status === 403) return t.forbidden;
  if (error.status === 404) return t.gone;
  // the only 409 besides `stale`, which the autosave handles itself
  if (error.status === 409) return t.titleTaken;
  return copy.errors[error.kind] ?? t.failed;
}
