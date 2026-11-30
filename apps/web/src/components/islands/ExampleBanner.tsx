// SPDX-License-Identifier: AGPL-3.0-or-later
// E93d · «N de M planos siguen siendo de ejemplo»: a soft-accent notice above the shots table with
// «Borrar los N». The delete asks first and says an automatic snapshot is taken (ADR-036); the page
// reloads afterwards so the server-rendered state (possibly the empty one) is what you see.
import { Info } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';

export type ExampleBannerCopy = Pick<Messages, 'onboarding' | 'deletes' | 'common' | 'errors'>;

export default function ExampleBanner({
  slug,
  examples,
  total,
  copy,
}: {
  slug: string;
  examples: number;
  total: number;
  copy: ExampleBannerCopy;
}) {
  const t = copy.onboarding.examples;
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function run() {
    setBusy(true);
    setError(null);
    try {
      await browserApi().deleteExampleShots(slug);
      window.location.reload();
    } catch (failure) {
      const kind = failure instanceof ApiError ? failure.kind : 'unknown';
      setError(copy.errors[kind] ?? t.failed);
      setBusy(false);
    }
  }

  return (
    <>
      <div
        data-testid="example-banner"
        className="bg-accent-soft border-accent/40 mb-4 flex flex-col gap-3 rounded-lg border px-4 py-3 @xl:flex-row @xl:items-center"
      >
        <Info className="text-accent hidden size-4 shrink-0 @xl:block" aria-hidden="true" />
        <p className="flex-1 text-sm leading-snug">{fmt(t.banner, { n: examples, total })}</p>
        <Button
          variant="ghost"
          size="sm"
          className="text-accent self-start @xl:self-auto pointer-coarse:min-h-11"
          onClick={() => setOpen(true)}
        >
          {fmt(t.deleteAll, { n: examples })}
        </Button>
      </div>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{fmt(t.confirmTitle, { n: examples })}</DialogTitle>
          <DialogDescription>
            {t.confirmBody} {copy.deletes.snapshotNote}
          </DialogDescription>
          <p aria-live="polite" className="text-destructive mt-3 text-sm">
            {error}
          </p>
          <div className="mt-6 flex justify-end gap-2">
            <DialogClose asChild>
              <Button variant="ghost">{copy.common.cancel}</Button>
            </DialogClose>
            <Button variant="destructive" onClick={run} disabled={busy}>
              {busy ? t.deleting : fmt(t.deleteAll, { n: examples })}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}
