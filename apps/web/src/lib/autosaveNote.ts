// SPDX-License-Identifier: AGPL-3.0-or-later
// A film-craft note that saves itself. The API replaces the whole note, so a save sends the stored
// one with only the changed field on top; a title or a text emptied is never saved.
import { type CineNote, type CineNoteInput, formatTopics, parseTopics } from './cine.ts';

export interface NoteDraft {
  title: string;
  body: string;
  language: 'es' | 'en';
  topics: string;
}

export const noteDraft = (note: CineNote): NoteDraft => ({
  title: note.title,
  body: note.body,
  language: note.language,
  topics: formatTopics(note.topics),
});

export type NoteMade = { ok: true; patch: Partial<CineNoteInput> } | { ok: false };

export function notePatch(field: keyof NoteDraft, draft: NoteDraft, note: CineNote): NoteMade {
  if (field === 'title' || field === 'body') {
    const value = draft[field].trim();
    if (!value) return { ok: false };
    return { ok: true, patch: value === note[field] ? {} : { [field]: value } };
  }
  if (field === 'language') {
    return {
      ok: true,
      patch: draft.language === note.language ? {} : { language: draft.language },
    };
  }
  const topics = parseTopics(draft.topics);
  const same = JSON.stringify(topics) === JSON.stringify(note.topics);
  return { ok: true, patch: same ? {} : { topics } };
}

export const noteBody = (note: CineNote, patch: Partial<CineNoteInput>): CineNoteInput => ({
  title: note.title,
  body: note.body,
  language: note.language,
  topics: note.topics,
  ...patch,
});
