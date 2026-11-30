// SPDX-License-Identifier: AGPL-3.0-or-later
// E60 · Import a pasted list (ADR-031 §6): paste, preview what was understood, correct the rows,
// then import. Nothing is created before the preview, and what the parser did not recognise
// enters as a plain piece with its name, never with invented specs.
import { CircleCheck, CircleHelp, ClipboardPaste, X } from 'lucide-react';
import { useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { GEAR_CATEGORIES, type GearCategory, type ImportLine, intOrNull } from '../../lib/gear.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { Feedback, type FeedbackMessage } from '../gear/Feedback.tsx';
import { errorText } from '../gear/gearUi.ts';
import { Button } from '../ui/button.tsx';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '../ui/dialog.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';

export type GearImportCopy = Pick<Messages, 'gear' | 'common' | 'errors'>;

interface Row extends Omit<ImportLine, 'quantity'> {
  id: number;
  quantity: string;
}

export default function GearImportDialog({
  copy,
  locale,
  variant = 'outline',
}: {
  copy: GearImportCopy;
  locale: Locale;
  variant?: 'default' | 'outline';
}) {
  const g = copy.gear;
  const t = g.import;
  const [open, setOpen] = useState(false);
  const [text, setText] = useState('');
  const [rows, setRows] = useState<Row[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);

  const reset = () => {
    setRows(null);
    setMessage(null);
    setBusy(false);
  };

  async function preview() {
    setBusy(true);
    setMessage(null);
    try {
      const lines = await browserApi().previewGearImport(text);
      if (lines.length === 0) {
        setMessage({ tone: 'error', text: t.nothing });
      } else {
        setRows(lines.map((line, id) => ({ ...line, id, quantity: String(line.quantity) })));
      }
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.previewFailed) });
    } finally {
      setBusy(false);
    }
  }

  const patch = (id: number, change: Partial<Row>) =>
    setRows((current) => current?.map((r) => (r.id === id ? { ...r, ...change } : r)) ?? null);
  const qtyOf = (row: Row) => Math.max(1, Math.min(50, intOrNull(row.quantity) ?? 1));
  const clash = (row: Row) => qtyOf(row) > 1 && (row.serial_number ?? '').trim() !== '';
  const total = rows?.reduce((n, r) => n + qtyOf(r), 0) ?? 0;
  const invalid = !rows || rows.length === 0 || rows.some((r) => r.name.trim() === '' || clash(r));

  async function commit() {
    if (!rows || invalid) return;
    setBusy(true);
    setMessage(null);
    try {
      // The API refuses unknown fields: `matched` and the local id stay here.
      const created = await browserApi().importGear(
        rows.map((r) => ({
          raw: r.raw,
          quantity: qtyOf(r),
          category: r.category,
          name: r.name.trim(),
          brand: r.brand,
          model: r.model,
          catalog_key: r.catalog_key,
          serial_number: r.serial_number?.trim() ? r.serial_number.trim() : null,
        })),
      );
      setMessage({ tone: 'ok', text: plural(locale, t.done, created.length) });
      setTimeout(() => window.location.reload(), 700);
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
      setBusy(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) reset();
      }}
    >
      <DialogTrigger asChild>
        <Button variant={variant}>
          <ClipboardPaste aria-hidden="true" />
          {g.actions.importList}
        </Button>
      </DialogTrigger>
      <DialogContent
        closeLabel={copy.common.close}
        className="max-h-[90dvh] max-w-3xl overflow-y-auto"
      >
        <DialogTitle>{t.title}</DialogTitle>
        <DialogDescription>{t.body}</DialogDescription>

        {rows === null ? (
          <div className="mt-4 flex flex-col gap-4">
            <div>
              <Label htmlFor="gear-import-text">{t.paste}</Label>
              <Textarea
                id="gear-import-text"
                className="min-h-40 font-mono text-xs"
                placeholder={t.placeholder}
                value={text}
                onChange={(e) => setText(e.target.value)}
              />
            </div>
            <Feedback message={message} />
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => setOpen(false)}>
                {copy.common.cancel}
              </Button>
              <Button type="button" disabled={busy || text.trim() === ''} onClick={preview}>
                {busy ? t.previewing : t.preview}
              </Button>
            </div>
          </div>
        ) : (
          <div className="mt-4 flex flex-col gap-4">
            <p className="label-mono">{plural(locale, t.summary, rows.length)}</p>
            <ul className="flex flex-col gap-3">
              {rows.map((row) => (
                <li key={row.id} className="rounded-md border border-border p-3">
                  <div className="flex items-start gap-2">
                    <p
                      className={
                        row.matched
                          ? 'inline-flex items-center gap-1.5 label-mono text-ok'
                          : 'inline-flex items-center gap-1.5 label-mono text-warn'
                      }
                    >
                      {row.matched ? (
                        <CircleCheck className="size-3.5" aria-hidden="true" />
                      ) : (
                        <CircleHelp className="size-3.5" aria-hidden="true" />
                      )}
                      {row.matched ? t.matched : t.unmatched}
                    </p>
                    <Button
                      type="button"
                      variant="ghost"
                      size="icon"
                      className="ml-auto size-7"
                      aria-label={fmt(t.remove, { name: row.name })}
                      onClick={() => setRows((cur) => cur?.filter((r) => r.id !== row.id) ?? null)}
                    >
                      <X aria-hidden="true" />
                    </Button>
                  </div>
                  <p className="mt-1 truncate font-mono text-xs text-fg-muted">{row.raw}</p>
                  <div className="mt-2 grid gap-3 sm:grid-cols-[4.5rem_1fr_10rem_10rem]">
                    <div>
                      <Label htmlFor={`imp-q-${row.id}`}>{t.columns.qty}</Label>
                      <Input
                        id={`imp-q-${row.id}`}
                        inputMode="numeric"
                        value={row.quantity}
                        onChange={(e) => patch(row.id, { quantity: e.target.value })}
                      />
                    </div>
                    <div>
                      <Label htmlFor={`imp-n-${row.id}`}>{t.columns.name}</Label>
                      <Input
                        id={`imp-n-${row.id}`}
                        value={row.name}
                        onChange={(e) => patch(row.id, { name: e.target.value })}
                      />
                    </div>
                    <div>
                      <Label htmlFor={`imp-c-${row.id}`}>{t.columns.category}</Label>
                      <Select
                        id={`imp-c-${row.id}`}
                        value={row.category}
                        onChange={(e) =>
                          patch(row.id, { category: e.target.value as GearCategory })
                        }
                      >
                        {GEAR_CATEGORIES.map((value) => (
                          <option key={value} value={value}>
                            {g.category[value]}
                          </option>
                        ))}
                      </Select>
                    </div>
                    <div>
                      <Label htmlFor={`imp-s-${row.id}`}>{t.columns.serial}</Label>
                      <Input
                        id={`imp-s-${row.id}`}
                        autoComplete="off"
                        value={row.serial_number ?? ''}
                        onChange={(e) => patch(row.id, { serial_number: e.target.value })}
                      />
                    </div>
                  </div>
                  {clash(row) ? (
                    <p role="alert" className="mt-2 text-xs text-warn">
                      {t.serialMany}
                    </p>
                  ) : null}
                </li>
              ))}
            </ul>
            <Feedback message={message} />
            <div className="flex justify-between gap-2">
              <Button type="button" variant="ghost" onClick={reset} disabled={busy}>
                {t.back}
              </Button>
              <Button type="button" disabled={busy || invalid} onClick={commit}>
                {busy ? t.importing : plural(locale, t.import, total)}
              </Button>
            </div>
          </div>
        )}
      </DialogContent>
    </Dialog>
  );
}
