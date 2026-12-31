// SPDX-License-Identifier: AGPL-3.0-or-later
// The quiet line under a form that saves itself: «Saving… / Saved», the error with «Retry», or the
// choice after someone else changed the row.
import type { AutosaveStatus as Status } from '../../lib/useAutosave.ts';
import { Button } from './button.tsx';

export interface AutosaveCopy {
  saving: string;
  saved: string;
  retry: string;
  stale: string;
  keepMine: string;
  useTheirs: string;
}

export default function AutosaveStatus({
  status,
  error,
  copy,
  onRetry,
  onKeepMine,
  onUseTheirs,
}: {
  status: Status;
  error: string | null;
  copy: AutosaveCopy;
  onRetry: () => void;
  onKeepMine: () => void;
  onUseTheirs: () => void;
}) {
  return (
    <div className="min-h-5 text-sm">
      <p aria-live="polite" className="text-fg-muted">
        {status === 'pending' || status === 'saving'
          ? copy.saving
          : status === 'saved'
            ? copy.saved
            : ''}
      </p>
      {status === 'error' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-destructive">
            {error}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={onRetry}>
            {copy.retry}
          </Button>
        </div>
      ) : null}
      {status === 'stale' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="w-full text-warn">
            {copy.stale}
          </p>
          <Button type="button" variant="outline" size="sm" onClick={onUseTheirs}>
            {copy.useTheirs}
          </Button>
          <Button type="button" variant="secondary" size="sm" onClick={onKeepMine}>
            {copy.keepMine}
          </Button>
        </div>
      ) : null}
    </div>
  );
}
