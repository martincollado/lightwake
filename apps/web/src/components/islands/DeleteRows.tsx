// SPDX-License-Identifier: AGPL-3.0-or-later
// A delete button with a confirmation that says an automatic snapshot is taken first (ADR-036).
import { Trash2 } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';

export type DeleteKind = 'shots' | 'parts' | 'locations' | 'permits' | 'documents' | 'people';
export type DeleteCopy = Pick<Messages, 'deletes' | 'common' | 'errors'>;

export default function DeleteRows({
  slug,
  kind,
  refs,
  name,
  shotCount = 0,
  redirect = null,
  canEdit,
  copy,
  className,
  compact = false,
  label,
  remove,
  open: controlled,
  onOpenChange,
}: {
  slug: string;
  kind: DeleteKind;
  refs: string[];
  name: string;
  /** For a part: how many shots it still has (they go with it). */
  shotCount?: number;
  /** Where to go after deleting (the row's own page is gone); null reloads the current page. */
  redirect?: string | null;
  canEdit: boolean;
  copy: DeleteCopy;
  className?: string;
  /** Icon only (label kept for screen readers) until the container reaches `@xl`. */
  compact?: boolean;
  /** Overrides the button's text, e.g. the full «Borrar el plano 1.1» at the end of a sheet. */
  label?: string;
  /** Deletes and updates the screen itself, instead of the bulk delete and a reload. */
  remove?: () => Promise<unknown>;
  /** Opened from somewhere else (a menu): no button of its own. */
  open?: boolean;
  onOpenChange?: (open: boolean) => void;
}) {
  const t = copy.deletes;
  const text = t.kinds[kind];
  const [own, setOwn] = useState(false);
  const open = controlled ?? own;
  const setOpen = onOpenChange ?? setOwn;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!canEdit) return null;

  const body =
    kind === 'parts' && shotCount > 0
      ? fmt(t.kinds.parts.bodyWithShots, { n: shotCount })
      : text.body;

  async function run() {
    setBusy(true);
    setError(null);
    try {
      if (remove) {
        await remove();
        setOpen(false);
        setBusy(false);
        return;
      }
      await browserApi().deleteRows(slug, kind, refs, shotCount > 0);
      if (redirect) window.location.assign(redirect);
      else window.location.reload();
    } catch (failure) {
      const errorKind = failure instanceof ApiError ? failure.kind : 'unknown';
      setError(copy.errors[errorKind] ?? t.failed);
      setBusy(false);
    }
  }

  return (
    <>
      {controlled === undefined ? (
        <Button
          variant="destructive"
          size="sm"
          className={cn(compact && 'size-11 p-0 @xl:h-auto @xl:w-auto @xl:px-3', className)}
          onClick={() => setOpen(true)}
        >
          <Trash2 aria-hidden="true" />
          {compact ? (
            <span className="sr-only @xl:not-sr-only">{label ?? t.action}</span>
          ) : (
            (label ?? t.action)
          )}
        </Button>
      ) : null}
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{fmt(text.title, { name })}</DialogTitle>
          <DialogDescription>
            {body} {t.snapshotNote}
          </DialogDescription>
          <p aria-live="polite" className="mt-3 text-sm text-destructive">
            {error}
          </p>
          <div className="mt-6 flex justify-end gap-2">
            <DialogClose asChild>
              <Button variant="ghost">{copy.common.cancel}</Button>
            </DialogClose>
            <Button variant="destructive" onClick={run} disabled={busy}>
              {busy ? t.deleting : t.confirm}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
