// SPDX-License-Identifier: AGPL-3.0-or-later
// E63 · Drone papers (ADR-031): operator registration, pilot certificates and insurance, each with
// its expiry, plus the fleet and what each regime asks for. An undated paper never counts as in
// force. The regime copy names the subcategory; it never grants permission.
import { Info, Plus, Trash2 } from 'lucide-react';
import { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { browserApi } from '../../lib/api.ts';
import { formatDay } from '../../lib/format.ts';
import {
  DOCUMENT_KINDS,
  type DocumentKind,
  type DroneProfile,
  type GearDocument,
  maskNumber,
  subcategoryLabel,
} from '../../lib/gear.ts';
import type { Locale, Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Feedback, type FeedbackMessage } from '../gear/Feedback.tsx';
import { DocStateBadge } from '../gear/GearBadges.tsx';
import { errorText } from '../gear/gearUi.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';

export type GearDocumentsCopy = Pick<Messages, 'gear' | 'common' | 'errors'>;

/** What the page needs of a piece: no serial number, no notes. */
export interface PaperItem {
  id: string;
  name: string;
  category: string;
  summary: string;
  profile: DroneProfile | null;
}

interface Form {
  kind: DocumentKind;
  holder: string;
  number: string;
  issuer: string;
  validUntil: string;
  itemId: string;
  notes: string;
}

const EMPTY: Form = {
  kind: 'operator_registration',
  holder: '',
  number: '',
  issuer: '',
  validUntil: '',
  itemId: '',
  notes: '',
};

const toForm = (doc: GearDocument): Form => ({
  kind: doc.kind,
  holder: doc.holder ?? '',
  number: doc.number ?? '',
  issuer: doc.issuer ?? '',
  validUntil: doc.valid_until ?? '',
  itemId: doc.item_id ?? '',
  notes: doc.notes ?? '',
});

const orNull = (v: string) => (v.trim() === '' ? null : v.trim());

export default function GearDocuments({
  initialDocuments,
  items,
  canEdit,
  locale,
  copy,
}: {
  initialDocuments: GearDocument[];
  items: PaperItem[];
  canEdit: boolean;
  locale: Locale;
  copy: GearDocumentsCopy;
}) {
  const g = copy.gear;
  const t = g.papers;
  const [docs, setDocs] = useState<GearDocument[]>(initialDocuments);
  const [editing, setEditing] = useState<GearDocument | 'new' | null>(null);
  const [slot, setSlot] = useState<HTMLElement | null>(null);

  useEffect(() => {
    setSlot(document.getElementById('gear-actions'));
  }, []);

  const names = new Map(items.map((i) => [i.id, i.name]));
  const drones = items.filter((i) => i.category === 'drone');

  return (
    <>
      {slot && canEdit
        ? createPortal(
            <Button onClick={() => setEditing('new')}>
              <Plus aria-hidden="true" />
              {g.actions.addPaper}
            </Button>,
            slot,
          )
        : null}

      <p className="mb-4 max-w-3xl text-sm text-fg-muted">{t.intro}</p>

      {docs.length === 0 ? (
        <div className="rounded-lg border border-dashed border-control-border p-8 text-center">
          <h1 className="font-display text-xl">{t.emptyTitle}</h1>
          <p className="mx-auto mt-2 max-w-md text-sm text-fg-muted">{t.emptyBody}</p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-lg border border-border bg-surface">
          <table className="w-full min-w-[40rem] text-left text-sm">
            <thead>
              <tr className="border-b border-border">
                {(['paper', 'holder', 'number', 'covers', 'expires', 'state'] as const).map(
                  (key) => (
                    <th key={key} scope="col" className="label-mono px-4 py-3 font-normal">
                      {t.columns[key]}
                    </th>
                  ),
                )}
              </tr>
            </thead>
            <tbody>
              {docs.map((doc) => (
                <tr key={doc.id} className="border-b border-border last:border-b-0">
                  <td className="px-4 py-3 font-medium">
                    {canEdit ? (
                      <button
                        type="button"
                        className="text-left hover:underline"
                        onClick={() => setEditing(doc)}
                      >
                        {g.docKind[doc.kind]}
                      </button>
                    ) : (
                      g.docKind[doc.kind]
                    )}
                  </td>
                  <td className="whitespace-nowrap px-4 py-3">
                    {doc.holder ?? g.inventory.noValue}
                  </td>
                  <td className="data-mono px-4 py-3 text-xs text-fg-muted">
                    {maskNumber(doc.number) ?? g.inventory.noValue}
                  </td>
                  <td className="px-4 py-3 text-fg-muted">
                    {doc.item_id ? (names.get(doc.item_id) ?? '') : t.coversWorkspace}
                  </td>
                  <td
                    className={cn(
                      'data-mono whitespace-nowrap px-4 py-3 text-xs',
                      doc.valid_until ? '' : 'text-fg-muted',
                    )}
                  >
                    {doc.valid_until ? formatDay(locale, doc.valid_until) : t.noDate}
                  </td>
                  <td className="px-4 py-3">
                    <DocStateBadge state={doc.state} label={g.docState[doc.state]} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="mt-5 grid gap-5 @3xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]">
        <section className="rounded-lg border border-border bg-surface">
          <h2 className="label-mono border-b border-border px-4 py-3">{t.fleetTitle}</h2>
          {drones.length === 0 ? (
            <p className="px-4 py-4 text-sm text-fg-muted">{t.fleetEmpty}</p>
          ) : (
            <ul className="divide-y divide-border">
              {drones.map((drone) => {
                const profile = drone.profile;
                return (
                  <li
                    key={drone.id}
                    className="flex flex-wrap items-center gap-x-5 gap-y-1 px-4 py-3"
                  >
                    <div className="min-w-0 basis-40">
                      <a
                        href={`/material/${encodeURIComponent(drone.id)}`}
                        className="text-sm font-medium hover:underline"
                      >
                        {drone.name}
                      </a>
                      <p className="data-mono text-xs text-fg-muted">{drone.summary}</p>
                    </div>
                    {profile === null ? (
                      <p className="text-sm text-warn">{t.fleetUnknown}</p>
                    ) : (
                      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-3">
                        <span className="rounded-md border border-fg px-2 py-0.5 font-mono text-sm font-medium">
                          {profile.outside_open
                            ? t.fleetOutside
                            : subcategoryLabel(profile, g.regime.or)}
                        </span>
                        <span className="min-w-0 text-sm text-fg-muted">
                          {profile.requirements
                            .map(
                              (key) =>
                                g.regime.reqShort[key as keyof typeof g.regime.reqShort] ?? key,
                            )
                            .join(' · ')}
                        </span>
                      </div>
                    )}
                  </li>
                );
              })}
            </ul>
          )}
        </section>
        <p className="flex h-fit items-start gap-2 rounded-lg bg-surface-2 p-4 text-sm text-fg-muted">
          <Info className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {t.disclaimer}
        </p>
      </div>

      <PaperDialog
        target={editing}
        items={items}
        copy={copy}
        onClose={() => setEditing(null)}
        onChanged={async () => {
          setEditing(null);
          setDocs(await browserApi().gearDocuments());
        }}
      />
    </>
  );
}

function PaperDialog({
  target,
  items,
  copy,
  onClose,
  onChanged,
}: {
  target: GearDocument | 'new' | null;
  items: PaperItem[];
  copy: GearDocumentsCopy;
  onClose: () => void;
  onChanged: () => Promise<void>;
}) {
  const g = copy.gear;
  const t = g.papers;
  const [form, setForm] = useState<Form>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);
  const open = target !== null;
  const existing = target !== null && target !== 'new' ? target : null;

  useEffect(() => {
    if (target === null) return;
    setForm(target === 'new' ? EMPTY : toForm(target));
    setMessage(null);
    setConfirmDelete(false);
  }, [target]);

  const set = <K extends keyof Form>(key: K, value: Form[K]) =>
    setForm((cur) => ({ ...cur, [key]: value }));

  async function submit(event: React.SyntheticEvent) {
    event.preventDefault();
    setBusy(true);
    setMessage(null);
    // A full body, both for create and for update: the API validates `kind` every time.
    const body = {
      kind: form.kind,
      holder: orNull(form.holder),
      number: orNull(form.number),
      issuer: orNull(form.issuer),
      valid_until: form.validUntil || null,
      item_id: form.itemId || null,
      notes: orNull(form.notes),
    };
    try {
      const api = browserApi();
      if (existing) await api.updateGearDocument(existing.id, body);
      else await api.createGearDocument(body);
      await onChanged();
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  async function remove() {
    if (!existing) return;
    setBusy(true);
    try {
      await browserApi().deleteGearDocument(existing.id);
      await onChanged();
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Dialog open={open} onOpenChange={(o) => !o && onClose()}>
      <DialogContent closeLabel={copy.common.close} className="max-h-[90dvh] overflow-y-auto">
        <DialogTitle>{existing ? t.editTitle : t.addTitle}</DialogTitle>
        {confirmDelete ? (
          <>
            <DialogDescription>{t.deleteBody}</DialogDescription>
            <div className="mt-5 flex justify-end gap-2">
              <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
                {copy.common.cancel}
              </Button>
              <Button variant="destructive" disabled={busy} onClick={remove}>
                {t.deleteConfirm}
              </Button>
            </div>
          </>
        ) : (
          <form onSubmit={submit} className="mt-5 flex flex-col gap-4">
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <Label htmlFor="doc-kind">{t.kind}</Label>
                <Select
                  id="doc-kind"
                  value={form.kind}
                  onChange={(e) => set('kind', e.target.value as DocumentKind)}
                >
                  {DOCUMENT_KINDS.map((value) => (
                    <option key={value} value={value}>
                      {g.docKind[value]}
                    </option>
                  ))}
                </Select>
              </div>
              <div>
                <Label htmlFor="doc-valid">{t.validUntil}</Label>
                <Input
                  id="doc-valid"
                  type="date"
                  value={form.validUntil}
                  onChange={(e) => set('validUntil', e.target.value)}
                />
              </div>
              <div>
                <Label htmlFor="doc-holder">{t.holder}</Label>
                <Input
                  id="doc-holder"
                  value={form.holder}
                  onChange={(e) => set('holder', e.target.value)}
                />
              </div>
              <div>
                <Label htmlFor="doc-number">{t.number}</Label>
                <Input
                  id="doc-number"
                  autoComplete="off"
                  value={form.number}
                  onChange={(e) => set('number', e.target.value)}
                />
              </div>
              <div>
                <Label htmlFor="doc-issuer">{t.issuer}</Label>
                <Input
                  id="doc-issuer"
                  value={form.issuer}
                  onChange={(e) => set('issuer', e.target.value)}
                />
              </div>
              <div>
                <Label htmlFor="doc-covers">{t.covers}</Label>
                <Select
                  id="doc-covers"
                  value={form.itemId}
                  onChange={(e) => set('itemId', e.target.value)}
                >
                  <option value="">{t.coversAll}</option>
                  {items.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                    </option>
                  ))}
                </Select>
              </div>
            </div>
            <div>
              <Label htmlFor="doc-notes">{t.notes}</Label>
              <Textarea
                id="doc-notes"
                value={form.notes}
                onChange={(e) => set('notes', e.target.value)}
              />
            </div>
            <Feedback message={message} />
            <div className="flex items-center justify-between gap-2">
              {existing ? (
                <Button type="button" variant="destructive" onClick={() => setConfirmDelete(true)}>
                  <Trash2 aria-hidden="true" />
                  {t.delete}
                </Button>
              ) : (
                <span />
              )}
              <div className="flex gap-2">
                <Button type="button" variant="ghost" onClick={onClose}>
                  {copy.common.cancel}
                </Button>
                <Button type="submit" disabled={busy}>
                  {busy ? t.saving : t.save}
                </Button>
              </div>
            </div>
          </form>
        )}
      </DialogContent>
    </Dialog>
  );
}
