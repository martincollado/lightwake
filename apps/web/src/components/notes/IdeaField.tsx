// SPDX-License-Identifier: AGPL-3.0-or-later
// «La idea en una frase» (`project.angle`), edited in place and saved by itself. The project has no
// revision to guard one field with, so the last write wins.
import { useEffect, useRef } from 'react';
import { browserApi } from '../../lib/api.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import AutosaveStatus from '../ui/AutosaveStatus.tsx';
import { Textarea } from '../ui/input.tsx';
import { describeFailure, type NotesCopy } from './describe.ts';

interface Row {
  angle: string;
}

export default function IdeaField({
  slug,
  angle,
  canEdit,
  copy,
}: {
  slug: string;
  angle: string;
  canEdit: boolean;
  copy: NotesCopy;
}) {
  const t = copy.projectNotes;
  const field = useRef<HTMLTextAreaElement>(null);
  const { draft, status, error, controller } = useAutosave<Row, Row, Partial<Row>>({
    row: { angle },
    draftOf: (row) => ({ ...row }),
    patchOf: (_field, next, row) => ({
      ok: true,
      patch: next.angle.trim() === row.angle.trim() ? {} : { angle: next.angle },
    }),
    revisionOf: () => undefined,
    save: async (patch) => {
      const next = (patch.angle ?? '').trim();
      await browserApi().patchProject(slug, { angle: next || null });
      return { angle: next };
    },
    reload: async () => ({ angle: (await browserApi().project(slug)).project.angle ?? '' }),
    describe: (failure) => describeFailure(copy, failure),
  });

  // The guided chain links here; the island may mount after the browser has jumped to the anchor.
  useEffect(() => {
    if (window.location.hash === '#idea') field.current?.focus();
  }, []);

  return (
    <div id="idea" className="flex scroll-mt-24 flex-col gap-1.5">
      <label htmlFor="idea-text" className="text-sm font-semibold">
        {t.idea}
      </label>
      {canEdit ? (
        <>
          <Textarea
            ref={field}
            id="idea-text"
            rows={1}
            value={draft.angle}
            onChange={(event) => controller.set('angle', event.target.value)}
            onBlur={() => void controller.flush()}
            onKeyDown={(event) => {
              // One sentence: Enter ends it.
              if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
              event.preventDefault();
              void controller.flush();
            }}
            className="field-sizing-content min-h-11 resize-none text-base md:text-sm"
          />
          <AutosaveStatus
            status={status}
            error={error}
            copy={t.autosave}
            onRetry={() => void controller.retry()}
            onKeepMine={() => void controller.keepMine()}
            onUseTheirs={() => void controller.takeTheirs()}
          />
        </>
      ) : (
        <p id="idea-text" className="text-sm break-words">
          {angle || <span className="text-fg-muted">{t.ideaEmpty}</span>}
        </p>
      )}
    </div>
  );
}
