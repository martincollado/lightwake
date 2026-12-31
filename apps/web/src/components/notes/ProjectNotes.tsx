// SPDX-License-Identifier: AGPL-3.0-or-later
// «Notas del proyecto» on the texts page: the idea in one sentence and the project's documents.
import { ChevronRight, FileText, PencilLine, Upload } from 'lucide-react';
import { useCallback, useRef, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { enumLabel } from '../../lib/i18n/labels.ts';
import {
  freeTitle,
  NOTE_FILE_ACCEPT,
  type NoteFileError,
  readNoteFile,
} from '../../lib/noteFile.ts';
import type { ProjectDocument } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import DeleteRows from '../islands/DeleteRows.tsx';
import { Button } from '../ui/button.tsx';
import { describeFailure, type NotesCopy } from './describe.ts';
import IdeaField from './IdeaField.tsx';
import NewNote from './NewNote.tsx';
import NoteEditor from './NoteEditor.tsx';

const FILE_ERRORS = {
  type: 'fileType',
  size: 'fileSize',
  encoding: 'fileEncoding',
  empty: 'fileEmpty',
} as const satisfies Record<NoteFileError, string>;

/** The first line that is not a heading, for the closed row. */
const preview = (body: string) =>
  body
    .split('\n')
    .map((line) => line.trim())
    .find((line) => line && !line.startsWith('#')) ?? '';

export default function ProjectNotes({
  slug,
  angle,
  documents,
  canEdit,
  isVideo,
  copy,
}: {
  slug: string;
  angle: string;
  documents: ProjectDocument[];
  canEdit: boolean;
  isVideo: boolean;
  copy: NotesCopy;
}) {
  const t = copy.projectNotes;
  const [notes, setNotes] = useState(documents);
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  /** Opened at least once: the editor stays mounted while closed. */
  const [seen, setSeen] = useState<ReadonlySet<string>>(new Set());
  const [unsaved, setUnsaved] = useState<ReadonlySet<string>>(new Set());
  const [writing, setWriting] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const picker = useRef<HTMLInputElement>(null);
  const writeButton = useRef<HTMLButtonElement>(null);

  const toggle = (id: string) => {
    setSeen((set) => new Set(set).add(id));
    setOpen((set) => {
      const next = new Set(set);
      if (!next.delete(id)) next.add(id);
      return next;
    });
  };

  const saved = useCallback((note: ProjectDocument) => {
    setNotes((list) => list.map((n) => (n.id === note.id ? note : n)));
  }, []);

  const mark = useCallback((id: string, is: boolean) => {
    setUnsaved((set) => {
      if (set.has(id) === is) return set;
      const next = new Set(set);
      if (is) next.add(id);
      else next.delete(id);
      return next;
    });
  }, []);

  const added = (note: ProjectDocument) => {
    setNotes((list) => [...list, note]);
    toggle(note.id);
    requestAnimationFrame(() => document.getElementById(`note-${note.id}`)?.focus());
  };

  async function upload(file: File) {
    setUploadError(null);
    setUploading(true);
    try {
      const read = await readNoteFile(file);
      if (!read.ok) {
        setUploadError(t[FILE_ERRORS[read.error]]);
        return;
      }
      const title = freeTitle(
        read.title,
        notes.filter((n) => n.kind === 'note').map((n) => n.title),
      );
      added(await browserApi().createDocument(slug, { title, body_md: read.body }));
    } catch (failure) {
      setUploadError(describeFailure(copy, failure));
    } finally {
      setUploading(false);
    }
  }

  async function remove(note: ProjectDocument) {
    await browserApi().deleteDocument(slug, note.id, note.updated_at);
    setNotes((list) => list.filter((n) => n.id !== note.id));
    mark(note.id, false);
    requestAnimationFrame(() => writeButton.current?.focus());
  }

  return (
    <section aria-labelledby="notes-title" className="flex flex-col gap-4">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div className="min-w-0 flex-1 basis-64">
          <h2 id="notes-title" className="font-display text-2xl">
            {t.title}
          </h2>
          <p className="text-fg-muted mt-1 text-sm">{t.help}</p>
        </div>
        {canEdit ? (
          <div className="flex flex-wrap gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={uploading}
              aria-describedby="upload-help"
              onClick={() => picker.current?.click()}
            >
              <Upload aria-hidden="true" />
              {uploading ? t.uploading : t.upload}
            </Button>
            <Button
              ref={writeButton}
              type="button"
              variant="outline"
              aria-expanded={writing}
              onClick={() => setWriting(true)}
            >
              <PencilLine aria-hidden="true" />
              {t.write}
            </Button>
            <input
              ref={picker}
              type="file"
              accept={NOTE_FILE_ACCEPT}
              className="hidden"
              data-testid="note-file"
              onChange={(event) => {
                const file = event.target.files?.[0];
                event.target.value = '';
                if (file) void upload(file);
              }}
            />
          </div>
        ) : null}
      </div>
      {canEdit ? (
        <p id="upload-help" className="text-fg-muted -mt-2 text-xs">
          {t.uploadHelp}
        </p>
      ) : null}
      {uploadError ? (
        <p role="alert" className="text-destructive text-sm">
          {uploadError}
        </p>
      ) : null}

      <IdeaField slug={slug} angle={angle} canEdit={canEdit} copy={copy} />

      {writing ? (
        <NewNote
          slug={slug}
          copy={copy}
          onClose={() => {
            setWriting(false);
            requestAnimationFrame(() => writeButton.current?.focus());
          }}
          onCreated={(note) => {
            setWriting(false);
            added(note);
          }}
        />
      ) : null}

      {notes.length === 0 ? (
        <p className="text-fg-muted text-sm">{t.empty}</p>
      ) : (
        <ul className="overflow-hidden rounded-lg border bg-surface">
          {notes.map((note) => {
            const isOpen = open.has(note.id);
            // the studio owns the voice direction: shown here, edited there
            const studio = note.kind === 'voice_direction';
            const summary = preview(note.body_md);
            return (
              <li key={note.id} className="border-b last:border-b-0">
                <h3>
                  <button
                    type="button"
                    id={`note-${note.id}`}
                    aria-expanded={isOpen}
                    aria-controls={`note-panel-${note.id}`}
                    onClick={() => toggle(note.id)}
                    className="hover:bg-surface-2 focus-visible:ring-accent flex w-full items-center gap-3 px-4 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset"
                  >
                    <FileText className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
                    <span className="min-w-0 flex-1">
                      {note.kind !== 'note' ? (
                        <span className="label-mono block text-[0.625rem]">
                          {enumLabel(copy.enums.docKind, note.kind)}
                        </span>
                      ) : null}
                      <span className="block text-sm font-semibold break-words">{note.title}</span>
                      <span className="text-fg-muted block truncate text-xs">
                        {summary || t.noBody}
                      </span>
                    </span>
                    {unsaved.has(note.id) && !isOpen ? (
                      <span className="text-warn shrink-0 text-xs">{t.unsaved}</span>
                    ) : null}
                    <ChevronRight
                      className={cn('text-fg-muted size-4 shrink-0', isOpen && 'rotate-90')}
                      aria-hidden="true"
                    />
                  </button>
                </h3>
                <div id={`note-panel-${note.id}`} hidden={!isOpen} className="px-4 pt-1 pb-4">
                  {!seen.has(note.id) ? null : canEdit && !studio ? (
                    <NoteEditor
                      slug={slug}
                      note={note}
                      copy={copy}
                      onSaved={saved}
                      onUnsaved={mark}
                    />
                  ) : (
                    <div className="text-sm leading-relaxed break-words whitespace-pre-wrap">
                      {note.body_md || <span className="text-fg-muted">{t.noBody}</span>}
                    </div>
                  )}
                  {studio && seen.has(note.id) ? (
                    <p className="text-fg-muted mt-3 text-xs">
                      {t.studioOwned}{' '}
                      {isVideo ? (
                        <a className="underline" href={`/p/${encodeURIComponent(slug)}/estudio`}>
                          {t.openStudio}
                        </a>
                      ) : null}
                    </p>
                  ) : null}
                  {canEdit && !studio ? (
                    <div className="mt-3 flex justify-end">
                      <DeleteRows
                        slug={slug}
                        kind="documents"
                        refs={[note.id]}
                        name={note.title}
                        canEdit={canEdit}
                        remove={() => remove(note)}
                        copy={{ deletes: copy.deletes, common: copy.common, errors: copy.errors }}
                      />
                    </div>
                  ) : null}
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
