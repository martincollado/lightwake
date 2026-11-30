// SPDX-License-Identifier: AGPL-3.0-or-later
// E19 · Snapshots: history, take one, restore with confirmation.
import { History, RotateCcw } from 'lucide-react';
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import type { Snapshot } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogTitle,
} from '../ui/dialog.tsx';
import { Input } from '../ui/input.tsx';

export type SnapshotsCopy = Pick<Messages, 'snapshots' | 'common' | 'errors'>;

export default function SnapshotsPanel({
  slug,
  initial,
  copy,
  locale,
  canEdit,
}: {
  slug: string;
  initial: Snapshot[];
  copy: SnapshotsCopy;
  locale: Locale;
  canEdit: boolean;
}) {
  const t = copy.snapshots;
  const [items, setItems] = useState<Snapshot[]>(initial);
  const [label, setLabel] = useState('');
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<Snapshot | null>(null);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);

  const fail = (error: unknown) => {
    const kind = error instanceof ApiError ? error.kind : 'unknown';
    setMessage({ tone: 'error', text: copy.errors[kind] ?? t.failed });
  };

  async function create(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    try {
      const api = browserApi();
      await api.createSnapshot(slug, label.trim());
      setItems(await api.snapshots(slug));
      setLabel('');
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  }

  async function restore() {
    if (!target) return;
    setBusy(true);
    setMessage(null);
    try {
      const api = browserApi();
      const { report } = await api.restoreSnapshot(slug, target.id);
      setItems(await api.snapshots(slug));
      const skipped = Object.values(report?.skipped ?? {}).reduce((a, b) => a + b, 0);
      setMessage({
        tone: 'ok',
        text: skipped > 0 ? fmt(t.restoredSkipped, { n: skipped }) : t.restored,
      });
      setTarget(null);
    } catch (error) {
      fail(error);
    } finally {
      setBusy(false);
    }
  }

  return (
    <div>
      <p className="max-w-prose text-sm text-fg-muted">{t.intro}</p>
      {canEdit ? (
        <form onSubmit={create} className="mt-4 flex flex-wrap gap-2">
          <Input
            className="w-full sm:w-96"
            aria-label={t.labelPlaceholder}
            placeholder={t.labelPlaceholder}
            value={label}
            maxLength={200}
            onChange={(event) => setLabel(event.target.value)}
          />
          <Button type="submit" disabled={busy}>
            <History aria-hidden="true" />
            {busy ? t.creating : t.create}
          </Button>
        </form>
      ) : null}

      <p
        aria-live="polite"
        className={
          message?.tone === 'error' ? 'mt-3 text-sm text-destructive' : 'mt-3 text-sm text-ok'
        }
      >
        {message?.text}
      </p>

      {items.length === 0 ? (
        <p className="mt-6 rounded-lg border border-dashed border-control-border p-8 text-center text-sm text-fg-muted">
          {t.empty}
        </p>
      ) : (
        <ul className="mt-4 divide-y divide-border rounded-lg border border-border bg-surface">
          {items.map((snapshot) => (
            <li
              key={snapshot.id}
              className="flex flex-wrap items-center justify-between gap-3 px-4 py-3"
            >
              <div>
                <p className="text-sm">{snapshot.label || t.unlabeled}</p>
                <p className="data-mono text-xs text-fg-muted">
                  {fmt(t.createdOn, { date: formatDateTime(locale, snapshot.created_at) })}
                  {snapshot.origin
                    ? ` · ${snapshot.origin === 'mcp' ? t.originMcp : snapshot.origin === 'web' ? t.originWeb : snapshot.origin}`
                    : ''}
                </p>
              </div>
              {canEdit ? (
                <Button variant="outline" size="sm" onClick={() => setTarget(snapshot)}>
                  <RotateCcw aria-hidden="true" />
                  {t.restore}
                </Button>
              ) : null}
            </li>
          ))}
        </ul>
      )}

      <Dialog open={target !== null} onOpenChange={(open) => !open && setTarget(null)}>
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{t.restoreTitle}</DialogTitle>
          <DialogDescription>
            {fmt(t.restoreBody, { label: target?.label || t.unlabeled })}
          </DialogDescription>
          <div className="mt-6 flex justify-end gap-2">
            <DialogClose asChild>
              <Button variant="ghost">{copy.common.cancel}</Button>
            </DialogClose>
            <Button variant="destructive" onClick={restore} disabled={busy}>
              {t.restoreConfirm}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
