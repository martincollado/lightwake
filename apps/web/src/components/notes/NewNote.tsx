// SPDX-License-Identifier: AGPL-3.0-or-later
// A note that does not exist yet: it is created by an explicit action. What is typed stays until
// the server has it or the person discards it.
import { useEffect, useId, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { NOTE_BODY_MAX, NOTE_TITLE_MAX } from '../../lib/noteFile.ts';
import type { ProjectDocument } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input, Textarea } from '../ui/input.tsx';
import { describeFailure, type NotesCopy } from './describe.ts';

export default function NewNote({
  slug,
  copy,
  onCreated,
  onClose,
}: {
  slug: string;
  copy: NotesCopy;
  onCreated: (note: ProjectDocument) => void;
  onClose: () => void;
}) {
  const t = copy.projectNotes;
  const id = useId();
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);
  const dirty = title.trim() !== '' || body.trim() !== '';

  useEffect(() => {
    if (!dirty) return;
    const warn = (event: BeforeUnloadEvent) => event.preventDefault();
    window.addEventListener('beforeunload', warn);
    return () => window.removeEventListener('beforeunload', warn);
  }, [dirty]);

  async function create() {
    if (!title.trim()) return setError(t.titleRequired);
    if (body.length > NOTE_BODY_MAX) return setError(t.tooLong);
    setBusy(true);
    setError(null);
    try {
      onCreated(await browserApi().createDocument(slug, { title, body_md: body }));
    } catch (failure) {
      setError(describeFailure(copy, failure));
      setBusy(false);
    }
  }

  return (
    <form
      aria-labelledby={`${id}-heading`}
      className="flex flex-col gap-3 rounded-lg border bg-surface p-4"
      onSubmit={(event) => {
        event.preventDefault();
        void create();
      }}
    >
      <h3 id={`${id}-heading`} className="font-display text-lg">
        {t.newNote}
      </h3>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-title`} className="text-sm font-medium">
          {t.noteTitle}
        </label>
        <Input
          id={`${id}-title`}
          autoFocus
          value={title}
          readOnly={busy}
          maxLength={NOTE_TITLE_MAX}
          onChange={(event) => {
            setTitle(event.target.value);
            setError(null);
          }}
          className="text-base md:text-sm"
        />
      </div>
      <div className="flex flex-col gap-1.5">
        <label htmlFor={`${id}-body`} className="text-sm font-medium">
          {t.noteBody}
        </label>
        <Textarea
          id={`${id}-body`}
          value={body}
          readOnly={busy}
          onChange={(event) => {
            setBody(event.target.value);
            setError(null);
          }}
          className="field-sizing-content max-h-[60dvh] min-h-40 text-base md:text-sm"
        />
      </div>
      {error ? (
        <p role="alert" className="text-destructive text-sm">
          {error}
        </p>
      ) : null}
      {confirming ? (
        <div className="flex flex-wrap items-center justify-end gap-2">
          <p className="mr-auto text-sm font-medium">{t.discardTitle}</p>
          <Button type="button" variant="ghost" autoFocus onClick={() => setConfirming(false)}>
            {t.keep}
          </Button>
          <Button type="button" variant="destructive" onClick={onClose}>
            {t.discard}
          </Button>
        </div>
      ) : (
        <div className="flex flex-wrap justify-end gap-2">
          <Button
            type="button"
            variant="ghost"
            disabled={busy}
            onClick={() => (dirty ? setConfirming(true) : onClose())}
          >
            {t.cancel}
          </Button>
          <Button type="submit" disabled={busy}>
            {busy ? t.creating : t.create}
          </Button>
        </div>
      )}
    </form>
  );
}
