// SPDX-License-Identifier: AGPL-3.0-or-later
// E63 · Drone papers (ADR-031): operator registration, pilot certificates and insurance, each with
// its expiry, plus the fleet and what each regime asks for. An undated paper never counts as in
// force. The regime copy names the subcategory; it never grants permission.
import { Info, Plus, Trash2 } from 'lucide-react';
import { type ReactNode, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ApiError, browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { type PaperForm, paperBody, paperForm, paperPatch } from '../../lib/autosaveGear.ts';
import { formatDay } from '../../lib/format.ts';
import {
  DOCUMENT_KINDS,
  type DocumentKind,
  type DroneProfile,
  type GearDocument,
  type GearDocumentBody,
  maskNumber,
  subcategoryLabel,
} from '../../lib/gear.ts';
import type { Locale, Messages } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave, useLeaveGuard } from '../../lib/leaveGuard.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import { Feedback, type FeedbackMessage } from '../gear/Feedback.tsx';
import { DocStateBadge } from '../gear/GearBadges.tsx';
import { errorText } from '../gear/gearUi.ts';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import DateInput from '../ui/DateInput.tsx';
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

const EMPTY: PaperForm = {
  kind: 'operator_registration',
  holder: '',
  number: '',
  issuer: '',
  validUntil: '',
  itemId: '',
  notes: '',
};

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
        onSaved={(saved) =>
          setDocs((current) => current.map((doc) => (doc.id === saved.id ? saved : doc)))
        }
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
  onSaved,
  onChanged,
}: {
  target: GearDocument | 'new' | null;
  items: PaperItem[];
  copy: GearDocumentsCopy;
  onClose: () => void;
  onSaved: (doc: GearDocument) => void;
  onChanged: () => Promise<void>;
}) {
  const t = copy.gear.papers;
  const leaving: LeaveRef = useRef(null);
  const existing = target !== null && target !== 'new' ? target : null;
  const close = async () => {
    if (await mayLeave(leaving)) onClose();
  };
  return (
    <Dialog open={target !== null} onOpenChange={(o) => !o && void close()}>
      <DialogContent closeLabel={copy.common.close} className="max-h-[90dvh] overflow-y-auto">
        <DialogTitle>{existing ? t.editTitle : t.addTitle}</DialogTitle>
        {existing ? (
          <EditPaper
            key={existing.id}
            doc={existing}
            items={items}
            copy={copy}
            leaving={leaving}
            onClose={onClose}
            onSaved={onSaved}
            onChanged={onChanged}
          />
        ) : target === 'new' ? (
          <NewPaper items={items} copy={copy} onClose={onClose} onChanged={onChanged} />
        ) : null}
      </DialogContent>
    </Dialog>
  );
}

/** The seven fields of a paper. `typed` marks text, a choice saves at once. */
function PaperFields({
  form,
  items,
  copy,
  dateError,
  set,
}: {
  form: PaperForm;
  items: PaperItem[];
  copy: GearDocumentsCopy;
  dateError?: string | undefined;
  set: <K extends keyof PaperForm>(key: K, value: PaperForm[K], choice?: boolean) => void;
}) {
  const g = copy.gear;
  const t = g.papers;
  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <Label htmlFor="doc-kind">{t.kind}</Label>
          <Select
            id="doc-kind"
            value={form.kind}
            onChange={(e) => set('kind', e.target.value as DocumentKind, true)}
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
          <DateInput
            id="doc-valid"
            value={form.validUntil}
            onValue={(value) => set('validUntil', value)}
          />
          <FieldError message={dateError} />
        </div>
        <div>
          <Label htmlFor="doc-holder">{t.holder}</Label>
          <Input
            id="doc-holder"
            maxLength={200}
            value={form.holder}
            onChange={(e) => set('holder', e.target.value)}
          />
        </div>
        <div>
          <Label htmlFor="doc-number">{t.number}</Label>
          <Input
            id="doc-number"
            autoComplete="off"
            maxLength={120}
            value={form.number}
            onChange={(e) => set('number', e.target.value)}
          />
        </div>
        <div>
          <Label htmlFor="doc-issuer">{t.issuer}</Label>
          <Input
            id="doc-issuer"
            maxLength={200}
            value={form.issuer}
            onChange={(e) => set('issuer', e.target.value)}
          />
        </div>
        <div>
          <Label htmlFor="doc-covers">{t.covers}</Label>
          <Select
            id="doc-covers"
            value={form.itemId}
            onChange={(e) => set('itemId', e.target.value, true)}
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
    </>
  );
}

/** A stored paper saves itself; deleting it is still asked for. */
function EditPaper({
  doc,
  items,
  copy,
  leaving,
  onClose,
  onSaved,
  onChanged,
}: {
  doc: GearDocument;
  items: PaperItem[];
  copy: GearDocumentsCopy;
  leaving: LeaveRef;
  onClose: () => void;
  onSaved: (doc: GearDocument) => void;
  onChanged: () => Promise<void>;
}) {
  const t = copy.gear.papers;
  const stored = async () => {
    const found = (await browserApi().gearDocuments()).find((d) => d.id === doc.id);
    if (!found) throw new ApiError({ status: 404, title: 'not found' });
    return found;
  };
  const auto = useAutosave<PaperForm, GearDocument, Partial<GearDocumentBody>>({
    row: doc,
    draftOf: paperForm,
    patchOf: (field, draft, row) => {
      const made = paperPatch(field, draft, row);
      return made.ok ? made : { ok: false, message: copy.gear.sheet.problem.date };
    },
    revisionOf: () => undefined,
    // the API takes the whole paper: what changed is laid over the paper as it is stored now
    save: async (patch) => {
      const body = { ...paperBody(paperForm(await stored())), ...patch };
      return browserApi().updateGearDocument(doc.id, body);
    },
    reload: stored,
    describe: describeSave(copy.errors, t.failed),
    onSaved,
  });
  const { controller } = auto;
  const guard = useLeaveGuard(controller, leaving);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);

  async function remove() {
    setBusy(true);
    controller.discard();
    try {
      await browserApi().deleteGearDocument(doc.id);
      await onChanged();
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  if (confirmDelete) {
    return (
      <>
        <DialogDescription>{t.deleteBody}</DialogDescription>
        <Feedback message={message} />
        <div className="mt-5 flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmDelete(false)}>
            {copy.common.cancel}
          </Button>
          <Button variant="destructive" disabled={busy} onClick={remove}>
            {t.deleteConfirm}
          </Button>
        </div>
      </>
    );
  }

  return (
    <FormShell onBlur={() => void controller.flush()} onSubmit={() => void controller.flush()}>
      <PaperFields
        form={auto.draft}
        items={items}
        copy={copy}
        dateError={auto.invalid.validUntil}
        set={(key, value, choice) => controller.set(key, value, choice)}
      />
      <AutosaveBar
        auto={auto}
        copy={copy.common.autosave}
        onDiscard={
          guard.unsaved
            ? () => {
                guard.discard();
                onClose();
              }
            : undefined
        }
      >
        <Button
          type="button"
          variant="outline"
          onClick={async () => {
            if (await guard.leave()) onClose();
          }}
        >
          {copy.common.done}
        </Button>
      </AutosaveBar>
      <Button
        type="button"
        variant="destructive"
        className="self-start"
        onClick={() => setConfirmDelete(true)}
      >
        <Trash2 aria-hidden="true" />
        {t.delete}
      </Button>
    </FormShell>
  );
}

function FormShell({
  children,
  onSubmit,
  onBlur,
}: {
  children: ReactNode;
  onSubmit: () => void;
  onBlur?: () => void;
}) {
  return (
    <form
      noValidate
      onBlur={onBlur}
      onSubmit={(event) => {
        event.preventDefault();
        onSubmit();
      }}
      className="mt-5 flex flex-col gap-4"
    >
      {children}
    </form>
  );
}

/** A new paper: nothing exists until «Save». */
function NewPaper({
  items,
  copy,
  onClose,
  onChanged,
}: {
  items: PaperItem[];
  copy: GearDocumentsCopy;
  onClose: () => void;
  onChanged: () => Promise<void>;
}) {
  const t = copy.gear.papers;
  const [form, setForm] = useState<PaperForm>(EMPTY);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);

  async function submit() {
    if (busy) return;
    setBusy(true);
    setMessage(null);
    try {
      await browserApi().createGearDocument(paperBody(form));
      await onChanged();
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.failed) });
    } finally {
      setBusy(false);
    }
  }

  return (
    <FormShell onSubmit={() => void submit()}>
      <PaperFields
        form={form}
        items={items}
        copy={copy}
        set={(key, value) => setForm((current) => ({ ...current, [key]: value }))}
      />
      <Feedback message={message} />
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onClose}>
          {copy.common.cancel}
        </Button>
        <Button type="submit" disabled={busy}>
          {busy ? t.saving : t.save}
        </Button>
      </div>
    </FormShell>
  );
}
