// SPDX-License-Identifier: AGPL-3.0-or-later
// Pen E111b, E111e, M111b · Deleting a project. It asks the API what would go, offers to archive
// instead, and deletes only once the title is typed.
import { Archive, LoaderCircle } from 'lucide-react';
import { useCallback, useEffect, useId, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import {
  confirmsTitle,
  moveError,
  type ProjectDeletionPreview,
  whatGoes,
} from '../../lib/projectDeletion.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import { Input } from '../ui/input.tsx';

export type ProjectDeletionCopy = Pick<Messages, 'projectDeletion' | 'common' | 'errors'>;

export default function DeleteProjectDialog({
  open,
  onOpenChange,
  slug,
  title,
  locale,
  copy,
  onArchive,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  slug: string;
  title: string;
  locale: Locale;
  copy: ProjectDeletionCopy;
  /** Archives instead; absent when the project is archived already. */
  onArchive?: () => Promise<void>;
}) {
  const t = copy.projectDeletion;
  const id = useId();
  const [preview, setPreview] = useState<ProjectDeletionPreview | null>(null);
  const [typed, setTyped] = useState('');
  const [busy, setBusy] = useState<'archive' | 'delete' | null>(null);
  const [error, setError] = useState<string | null>(null);
  /** The last try to delete failed: the button says to try again. */
  const [failed, setFailed] = useState(false);

  const check = useCallback(async () => {
    setError(null);
    try {
      setPreview(await browserApi().projectDeletion(slug));
    } catch (e) {
      if (e instanceof ApiError && e.kind === 'not_found') return window.location.assign('/');
      setError(e instanceof ApiError && e.kind !== 'network' ? copy.errors[e.kind] : t.checkFailed);
    }
  }, [slug, copy, t]);

  useEffect(() => {
    if (!open) return;
    setPreview(null);
    setTyped('');
    setFailed(false);
    void check();
  }, [open, check]);

  // The API's title, in case it was renamed since this page loaded.
  const name = preview?.title ?? title;
  const ready = confirmsTitle(typed, name);

  async function archive() {
    if (!onArchive) return;
    setBusy('archive');
    setError(null);
    try {
      await onArchive();
    } catch (e) {
      setError(moveError(copy, e));
      setBusy(null);
    }
  }

  async function remove() {
    if (!ready || busy) return;
    setBusy('delete');
    setError(null);
    try {
      await browserApi().deleteProject(slug, typed.trim());
    } catch (e) {
      // gone already: a retry after a lost answer, or another tab
      if (!(e instanceof ApiError && e.kind === 'not_found')) {
        setBusy(null);
        setFailed(true);
        if (e instanceof ApiError && e.code === 'project_generating') return void check();
        // a lost answer may hide a deletion that went through; a refusal deleted nothing
        if (e instanceof ApiError && e.kind !== 'network')
          setError(e.kind === 'server' ? t.failed : copy.errors[e.kind]);
        else setError(navigator.onLine ? t.unsure : t.failed);
        return;
      }
    }
    window.location.assign('/');
  }

  return (
    <Dialog open={open} onOpenChange={(next) => !busy && onOpenChange(next)}>
      <DialogContent closeLabel={copy.common.close}>
        <DialogTitle className="pr-8 break-words">
          {fmt(t.dialogTitle, { title: name })}
        </DialogTitle>
        {preview && preview.generating > 0 ? (
          <>
            <DialogDescription className="text-fg pt-3">
              {plural(locale, t.generating, preview.generating)}
            </DialogDescription>
            <div className="mt-5 flex flex-col sm:items-end">
              <Button variant="outline" asChild>
                <a href={`/p/${encodeURIComponent(slug)}/gasto`}>
                  <LoaderCircle aria-hidden="true" />
                  {t.seeGenerating}
                </a>
              </Button>
            </div>
          </>
        ) : preview ? (
          <form
            className="grid gap-3.5 pt-3 text-sm"
            onSubmit={(event) => {
              event.preventDefault();
              void remove();
            }}
          >
            <DialogDescription className="text-fg pt-0">
              {whatGoes(locale, t, preview)}
            </DialogDescription>
            {preview.share_links > 0 ? (
              <p>{plural(locale, t.shareStops, preview.share_links)}</p>
            ) : null}
            <p className="text-fg-muted">{t.stays}</p>
            {onArchive ? (
              <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between sm:rounded-md sm:bg-surface-2 sm:p-3">
                <p className="min-w-0">{t.insteadArchive}</p>
                <Button
                  type="button"
                  variant="outline"
                  disabled={busy !== null}
                  onClick={() => void archive()}
                >
                  <Archive aria-hidden="true" />
                  {busy === 'archive' ? t.archiving : t.archive}
                </Button>
              </div>
            ) : null}
            <div>
              <label htmlFor={id} className="block pb-1.5 text-[0.8125rem] break-words">
                {fmt(t.confirmLabel, { title: name.trim() })}
              </label>
              <Input
                id={id}
                autoComplete="off"
                autoCapitalize="none"
                autoCorrect="off"
                spellCheck={false}
                className="pointer-coarse:min-h-11"
                value={typed}
                readOnly={busy !== null}
                onChange={(event) => setTyped(event.target.value)}
              />
            </div>
            {/* M111b: on a phone the two are stacked, the destructive one on top. */}
            <div className="flex flex-col-reverse gap-2 pt-1 sm:flex-row sm:justify-end">
              <DialogClose asChild>
                <Button type="button" variant="ghost" disabled={busy !== null}>
                  {copy.common.cancel}
                </Button>
              </DialogClose>
              <Button type="submit" variant="destructive" disabled={busy !== null || !ready}>
                {busy === 'delete' ? t.deleting : failed ? t.retry : t.confirm}
              </Button>
            </div>
          </form>
        ) : (
          <>
            <DialogDescription className="pt-3">{error ? '' : t.checking}</DialogDescription>
            {error ? (
              <Button variant="outline" className="mt-2" onClick={() => void check()}>
                {t.retry}
              </Button>
            ) : null}
          </>
        )}
        <p aria-live="polite" className="text-destructive mt-3 text-sm empty:mt-0">
          {error}
        </p>
      </DialogContent>
    </Dialog>
  );
}
