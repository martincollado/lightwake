// SPDX-License-Identifier: AGPL-3.0-or-later
// E80a · «Marcar rodado» on a row of the day plan: sets the shot's status to `shot` and reloads the
// page, so the counters, the progress bar and the list all read the new state from the API.
import { Check } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';

export type MarkShotCopy = Pick<Messages, 'dayPlan' | 'errors'>;

export default function MarkShot({
  slug,
  code,
  copy,
}: {
  slug: string;
  code: string;
  copy: MarkShotCopy;
}) {
  const t = copy.dayPlan;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function mark() {
    setBusy(true);
    setError(null);
    try {
      await browserApi().putShots(slug, [{ code, shoot_status: 'shot' }]);
      window.location.reload();
    } catch (caught) {
      const kind = caught instanceof ApiError ? caught.kind : 'unknown';
      setError(copy.errors[kind] ?? t.markFailed);
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-col items-start gap-1 @2xl:items-end">
      <button
        type="button"
        onClick={() => void mark()}
        disabled={busy}
        aria-label={fmt(t.markShotLabel, { code })}
        className="inline-flex h-9 items-center gap-2 rounded-md border border-control-border bg-transparent px-3.5 text-sm whitespace-nowrap outline-none hover:bg-surface-2 focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-60"
      >
        <Check className="size-4" aria-hidden="true" />
        {busy ? t.marking : t.markShot}
      </button>
      {error ? (
        <p role="alert" className="max-w-48 text-xs text-destructive">
          {error}
        </p>
      ) : null}
    </div>
  );
}
