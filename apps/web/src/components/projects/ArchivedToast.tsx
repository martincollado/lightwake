// SPDX-License-Identifier: AGPL-3.0-or-later
// Pen E111d · «X» está archivado · Deshacer, on the list the person lands on after archiving.
import { useCallback, useEffect, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { moveError, takeArchived } from '../../lib/projectDeletion.ts';
import UndoToast from '../ui/UndoToast.tsx';
import type { ProjectDeletionCopy } from './DeleteProjectDialog.tsx';

export default function ArchivedToast({ copy }: { copy: ProjectDeletionCopy }) {
  const [project, setProject] = useState<{ slug: string; title: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setProject(takeArchived()), []);
  const close = useCallback(() => setProject(null), []);
  if (!project) return null;
  return (
    <UndoToast
      message={error ?? fmt(copy.projectDeletion.archivedToast, { title: project.title })}
      undoLabel={copy.projectDeletion.undo}
      closeLabel={copy.common.close}
      busy={busy}
      onClose={close}
      onUndo={async () => {
        setBusy(true);
        try {
          await browserApi().recoverProject(project.slug);
          window.location.reload();
        } catch (e) {
          setError(moveError(copy, e));
          setBusy(false);
        }
      }}
    />
  );
}
