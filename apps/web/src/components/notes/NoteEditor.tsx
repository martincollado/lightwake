// SPDX-License-Identifier: AGPL-3.0-or-later
// An existing note: title and text save themselves. It stays mounted while the row is closed, so
// text that could not be saved is never dropped.
import { useEffect, useId } from 'react';
import { browserApi } from '../../lib/api.ts';
import { NOTE_BODY_MAX, NOTE_TITLE_MAX } from '../../lib/noteFile.ts';
import type { ProjectDocument } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import AutosaveStatus from '../ui/AutosaveStatus.tsx';
import { Input, Textarea } from '../ui/input.tsx';
import { describeFailure, type NotesCopy } from './describe.ts';

type Draft = { title: string; body_md: string };

export default function NoteEditor({
  slug,
  note,
  copy,
  onSaved,
  onUnsaved,
}: {
  slug: string;
  note: ProjectDocument;
  copy: NotesCopy;
  onSaved: (note: ProjectDocument) => void;
  onUnsaved: (id: string, unsaved: boolean) => void;
}) {
  const t = copy.projectNotes;
  const id = useId();
  const { draft, status, error, invalid, controller } = useAutosave<
    Draft,
    ProjectDocument,
    Partial<Draft>
  >({
    row: note,
    draftOf: ({ title, body_md }) => ({ title, body_md }),
    patchOf: (field, next, row) => {
      if (field === 'title' && !next.title.trim()) return { ok: false, message: t.titleRequired };
      if (field === 'body_md' && next.body_md.length > NOTE_BODY_MAX)
        return { ok: false, message: t.tooLong };
      return { ok: true, patch: next[field] === row[field] ? {} : { [field]: next[field] } };
    },
    revisionOf: (row) => row.updated_at,
    save: (patch) => browserApi().updateDocument(slug, note.id, patch),
    reload: async () => {
      const found = (await browserApi().project(slug)).documents.find((d) => d.id === note.id);
      if (!found) throw new Error(t.gone);
      return found;
    },
    describe: (failure) => describeFailure(copy, failure),
    onSaved,
  });

  // What the server does not have yet, a save in flight included.
  const unsaved = controller.dirty;
  useEffect(() => onUnsaved(note.id, unsaved), [note.id, unsaved, onUnsaved]);
  const blur = () => void controller.flush();

  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-title`} className="text-sm font-medium">
          {t.noteTitle}
        </label>
        <Input
          id={`${id}-title`}
          value={draft.title}
          maxLength={NOTE_TITLE_MAX}
          aria-invalid={invalid.title ? true : undefined}
          aria-describedby={invalid.title ? `${id}-title-error` : undefined}
          onChange={(event) => controller.set('title', event.target.value)}
          onBlur={blur}
          className="text-base md:text-sm"
        />
        {invalid.title ? (
          <p id={`${id}-title-error`} role="alert" className="text-destructive text-sm">
            {invalid.title}
          </p>
        ) : null}
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-body`} className="text-sm font-medium">
          {t.noteBody}
        </label>
        <Textarea
          id={`${id}-body`}
          value={draft.body_md}
          onChange={(event) => controller.set('body_md', event.target.value)}
          onBlur={blur}
          className="field-sizing-content max-h-[60dvh] min-h-40 text-base md:text-sm"
        />
        {invalid.body_md ? (
          <p role="alert" className="text-destructive text-sm">
            {invalid.body_md}
          </p>
        ) : null}
      </div>
      <AutosaveStatus
        status={status}
        error={error}
        copy={t.autosave}
        onRetry={() => void controller.retry()}
        onKeepMine={() => void controller.keepMine()}
        onUseTheirs={() => void controller.takeTheirs()}
      />
    </div>
  );
}
