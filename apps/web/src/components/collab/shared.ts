// SPDX-License-Identifier: AGPL-3.0-or-later
// Small pieces the comment, bell and activity components share.
import { ApiError } from '../../lib/api.ts';
import type { Candidate } from '../../lib/collab.ts';
import type { Messages } from '../../lib/i18n/index.ts';

export type CollabCopy = Messages['collab'];

/** Who is looking: their member id (to know what names them) and their effective role. */
export interface Viewer {
  memberId: string | null;
  role: 'owner' | 'editor' | 'viewer' | 'client';
}

/** A readable message for a failed call, from the catalogue. */
export function errorText(error: unknown, copy: CollabCopy): string {
  if (error instanceof ApiError) {
    if (error.status === 403) return copy.errors.forbidden;
    if (error.status === 402) return copy.errors.cap;
    if (error.status === 409) {
      if (error.context.status === 'archived') return copy.errors.archived;
      if (error.context.status === 'resolved') return copy.errors.resolved;
      return copy.errors.answered;
    }
  }
  return copy.errors.generic;
}

/** The people who can be mentioned (those with access to the project), for the `@` list. */
export async function loadCandidates(
  access: () => Promise<{
    people: { member_id: string; email: string; name: string | null; role: string }[];
  }>,
): Promise<Candidate[]> {
  return (await access()).people.map((p) => ({
    member_id: p.member_id,
    name: p.name,
    email: p.email,
    role: p.role,
  }));
}
