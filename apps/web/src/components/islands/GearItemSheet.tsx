// SPDX-License-Identifier: AGPL-3.0-or-later
// E61 · Sheet of one piece (ADR-031): photo, editable facts, the regime of a drone crossed with
// the papers, history, kits, shots and papers. The two header buttons are rendered into the
// app bar through a portal (`#gear-actions`), so the sheet keeps the design's top bar.
// Everything computed (regime, alerts) comes from the API; here it is only laid out.
import {
  Check,
  CircleAlert,
  CircleCheck,
  CircleX,
  Cpu,
  Gauge,
  Hammer,
  ImageIcon,
  Info,
  Briefcase as KitIcon,
  Link2,
  Sparkles,
  Trash2,
  Upload,
  Wrench,
} from 'lucide-react';
import { type DragEvent, useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { browserApi } from '../../lib/api.ts';
import { formatDay } from '../../lib/format.ts';
import {
  crossRequirements,
  DOC_STATE_TONE,
  DRONE_CLASSES,
  type DroneClass,
  GEAR_MEDIUM_WIDTH,
  GEAR_PHOTO_MIMES,
  GEAR_STATUSES,
  GEAR_THUMB_WIDTH,
  type GearDocument,
  type GearItemDetail,
  type GearItemPatchBody,
  type GearStatus,
  intOrNull,
  isPhotoJobFinished,
  type MaintenanceKind,
  maskNumber,
  PHOTO_JOB_MAX_POLLS,
  PHOTO_JOB_POLL_MS,
  papersCovering,
  photoLink,
  photoProblem,
  photoSrc,
  type RequirementState,
  rebaseEdits,
  specRows,
} from '../../lib/gear.ts';
import type { GearModelSheet } from '../../lib/gearEnrich.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Feedback, type FeedbackMessage } from '../gear/Feedback.tsx';
import { DocStateBadge, StatusBadge } from '../gear/GearBadges.tsx';
import GearFirmware from '../gear/GearFirmware.tsx';
import { errorText } from '../gear/gearUi.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';
import GearMaintenanceDialog from './GearMaintenanceDialog.tsx';

export type GearSheetCopy = Pick<Messages, 'gear' | 'common' | 'errors'>;

interface Form {
  name: string;
  brand: string;
  model: string;
  serial: string;
  registration: string;
  droneClass: DroneClass | '';
  weight: string;
  nextService: string;
  cycles: string;
  cycleLimit: string;
  status: GearStatus;
  purchased: string;
  notes: string;
}

const toForm = (item: GearItemDetail): Form => ({
  name: item.name,
  brand: item.brand ?? '',
  model: item.model ?? '',
  serial: item.serial_number ?? '',
  registration: item.aircraft_registration ?? '',
  droneClass: item.drone_class ?? '',
  weight: item.weight_g != null ? String(item.weight_g) : '',
  nextService: item.next_service_on ?? '',
  cycles: item.charge_cycles != null ? String(item.charge_cycles) : '',
  cycleLimit: item.cycle_limit != null ? String(item.cycle_limit) : '',
  status: item.status,
  purchased: item.purchased_on ?? '',
  notes: item.notes ?? '',
});

const orNull = (value: string) => (value.trim() === '' ? null : value.trim());

/** Only the fields that changed travel; the API validates the rest. */
function diff(before: Form, after: Form): GearItemPatchBody {
  const out: GearItemPatchBody = {};
  if (after.name.trim() !== '' && after.name !== before.name) out.name = after.name.trim();
  if (after.brand !== before.brand) out.brand = orNull(after.brand);
  if (after.model !== before.model) out.model = orNull(after.model);
  if (after.serial !== before.serial) out.serial_number = orNull(after.serial);
  if (after.registration !== before.registration)
    out.aircraft_registration = orNull(after.registration);
  if (after.droneClass !== before.droneClass) out.drone_class = after.droneClass || null;
  if (after.weight !== before.weight) out.weight_g = intOrNull(after.weight) || null;
  if (after.nextService !== before.nextService) out.next_service_on = after.nextService || null;
  if (after.cycles !== before.cycles) out.charge_cycles = intOrNull(after.cycles);
  if (after.cycleLimit !== before.cycleLimit) out.cycle_limit = intOrNull(after.cycleLimit) || null;
  if (after.status !== before.status) out.status = after.status;
  if (after.purchased !== before.purchased) out.purchased_on = after.purchased || null;
  if (after.notes !== before.notes) out.notes = orNull(after.notes);
  return out;
}

const REQ_ICON: Record<RequirementState, typeof CircleCheck> = {
  ok: CircleCheck,
  expiring: CircleAlert,
  expired: CircleX,
  missing: CircleAlert,
  check: CircleAlert,
  note: Info,
};
const REQ_TONE: Record<RequirementState, string> = {
  ok: 'text-ok',
  expiring: 'text-warn',
  expired: 'text-destructive',
  missing: 'text-warn',
  check: 'text-warn',
  note: 'text-fg-muted',
};

const KIND_ICON: Record<MaintenanceKind, typeof Cpu> = {
  firmware: Cpu,
  service: Wrench,
  repair: Hammer,
  cleaning: Sparkles,
  calibration: Gauge,
  check: CircleCheck,
  other: Info,
};

/** The facts are plain labelled fields: label above, value below, two columns when there is room. */
const FACT_INPUT = 'data-mono';

const FIRMWARE_CATEGORIES = new Set(['drone', 'camera', 'gimbal']);

export default function GearItemSheet({
  initial,
  documents,
  sourceUrl,
  model,
  today,
  canEdit,
  locale,
  openMaintenance,
  copy,
}: {
  initial: GearItemDetail;
  /** Every paper of the workspace (the regime crosses them with the piece). */
  documents: GearDocument[];
  sourceUrl: string | null;
  /** The accepted sheet of this instance behind the piece (`catalog_key` = `model:<id>`), if any. */
  model: GearModelSheet | null;
  /** ISO day, from the server, so the sheet and the API agree on «today». */
  today: string;
  canEdit: boolean;
  locale: Locale;
  openMaintenance: MaintenanceKind | null;
  copy: GearSheetCopy;
}) {
  const g = copy.gear;
  const t = g.sheet;
  const [item, setItem] = useState<GearItemDetail>(initial);
  const photo = photoSrc(item, GEAR_MEDIUM_WIDTH);
  const thumb = photoSrc(item, GEAR_THUMB_WIDTH);
  const [form, setForm] = useState<Form>(() => toForm(initial));
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<FeedbackMessage | null>(null);
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const [maintenanceOpen, setMaintenanceOpen] = useState(openMaintenance !== null);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [linkOpen, setLinkOpen] = useState(false);
  const [link, setLink] = useState('');
  const [fetching, setFetching] = useState(false);

  useEffect(() => {
    setSlot(document.getElementById('gear-actions'));
  }, []);

  const set = <K extends keyof Form>(key: K, value: Form[K]) =>
    setForm((current) => ({ ...current, [key]: value }));
  const patch = diff(toForm(item), form);
  const dirty = Object.keys(patch).length > 0;
  const isDrone = item.category === 'drone';
  const staleFirmware = item.alerts.some(
    (a) => a.kind === 'firmware_stale' || a.kind === 'firmware_outdated',
  );

  /** Re-reads the piece. `keepEdits`: what the user typed and has not saved survives the reload. */
  async function reload(keepEdits = false) {
    const fresh = await browserApi().gearItem(item.id);
    const freshForm = toForm(fresh);
    const before = toForm(item);
    setForm((current) => (keepEdits ? rebaseEdits(before, current, freshForm) : freshForm));
    setItem(fresh);
  }

  async function save() {
    if (!dirty) return;
    setBusy(true);
    setMessage(null);
    try {
      await browserApi().patchGear(item.id, patch);
      await reload();
      setMessage({ tone: 'ok', text: t.saved });
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.saveFailed) });
    } finally {
      setBusy(false);
    }
  }

  async function upload(file: File | undefined) {
    if (!file || busy) return;
    const problem = photoProblem(file);
    if (problem) {
      setMessage({ tone: 'error', text: problem === 'size' ? t.photoTooBig : t.photoOnlyImages });
      return;
    }
    setBusy(true);
    setMessage(null);
    try {
      const updated = await browserApi().uploadGearPhoto(item.id, file);
      setItem((current) => ({ ...current, ...updated }));
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.photoFailed) });
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = '';
    }
  }

  async function fetchLink() {
    if (busy || fetching) return;
    const url = photoLink(link);
    if (!url) {
      setMessage({ tone: 'error', text: t.linkInvalid });
      return;
    }
    setBusy(true);
    setFetching(true);
    setMessage(null);
    try {
      const api = browserApi();
      let job = await api.gearPhotoFromUrl(item.id, url);
      for (let n = 0; !isPhotoJobFinished(job) && n < PHOTO_JOB_MAX_POLLS; n += 1) {
        await new Promise((resolve) => setTimeout(resolve, PHOTO_JOB_POLL_MS));
        job = await api.gearPhotoJob(item.id, job.id);
      }
      if (job.status === 'done') {
        await reload(true);
        setLink('');
        setLinkOpen(false);
      } else {
        setMessage({
          tone: 'error',
          text: job.status === 'failed' ? `${t.linkFailed} ${job.error ?? ''}`.trim() : t.linkSlow,
        });
      }
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.linkFailed) });
    } finally {
      setFetching(false);
      setBusy(false);
    }
  }

  async function removePhoto() {
    if (busy) return;
    setBusy(true);
    setMessage(null);
    try {
      const updated = await browserApi().removeGearPhoto(item.id);
      setItem((current) => ({ ...current, ...updated }));
    } catch (error) {
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.photoRemoveFailed) });
    } finally {
      setBusy(false);
    }
  }

  function onDropPhoto(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    void upload(event.dataTransfer.files[0]);
  }

  async function remove() {
    setBusy(true);
    try {
      await browserApi().deleteGear(item.id);
      window.location.assign('/material');
    } catch (error) {
      setDeleteOpen(false);
      setMessage({ tone: 'error', text: errorText(copy.errors, error, t.deleteFailed) });
      setBusy(false);
    }
  }

  // ── Facts ────────────────────────────────────────────────────────────────
  const factRow = (
    label: string,
    id: string,
    readonly: React.ReactNode,
    editor: React.ReactNode,
  ) => (
    <div className="min-w-0">
      <dt className="label-mono mb-1">
        <label htmlFor={canEdit ? id : undefined}>{label}</label>
      </dt>
      <dd className="data-mono min-w-0 text-sm [overflow-wrap:anywhere]">
        {canEdit ? editor : <span className="flex h-9 items-center">{readonly}</span>}
      </dd>
    </div>
  );
  const none = copy.common.noValue;
  const textRow = (key: 'serial' | 'registration', label: string, empty = none) =>
    factRow(
      label,
      `f-${key}`,
      form[key] || empty,
      <Input
        id={`f-${key}`}
        autoComplete="off"
        className={FACT_INPUT}
        value={form[key]}
        onChange={(e) => set(key, e.target.value)}
      />,
    );
  const numberRow = (key: 'weight' | 'cycles' | 'cycleLimit', label: string, suffix = '') =>
    factRow(
      label,
      `f-${key}`,
      form[key] ? `${form[key]}${suffix}` : none,
      <Input
        id={`f-${key}`}
        inputMode="numeric"
        className={FACT_INPUT}
        value={form[key]}
        onChange={(e) => set(key, e.target.value)}
      />,
    );
  const firmwareText = item.firmware_version
    ? item.firmware_checked_on
      ? fmt(t.firmwareChecked, {
          version: item.firmware_version,
          date: formatDay(locale, item.firmware_checked_on),
        })
      : item.firmware_version
    : item.firmware_checked_on
      ? formatDay(locale, item.firmware_checked_on)
      : t.firmwareNever;

  // ── Regime ───────────────────────────────────────────────────────────────
  const regime = (() => {
    if (!isDrone) return null;
    const profile = item.profile;
    const r = g.regime;
    const headline = profile
      ? profile.outside_open
        ? r.headline.outside_open
        : (r.headline[profile.summary_key as keyof typeof r.headline] ?? '')
      : '';
    const rows = profile ? crossRequirements(profile.requirements, documents, item.id) : [];
    return (
      <section className="rounded-lg border border-border bg-surface" aria-label={r.title}>
        <h2 className="label-mono border-b border-border px-4 py-3">{r.title}</h2>
        <div className="flex flex-col gap-4 p-4">
          {profile === null ? (
            <p className="flex items-start gap-2 text-sm text-warn">
              <CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden="true" />
              {r.unknown}
            </p>
          ) : (
            <>
              <div className="flex items-start gap-3">
                {profile.outside_open ? (
                  <span className="rounded-md border border-control-border px-2.5 py-1 font-mono text-sm">
                    {r.outside}
                  </span>
                ) : (
                  <span className="flex shrink-0 gap-1.5">
                    {profile.subcategories.map((sub) => (
                      <span
                        key={sub}
                        className="rounded-md border border-fg px-2.5 py-1 font-mono text-base font-medium"
                      >
                        {sub}
                      </span>
                    ))}
                  </span>
                )}
                <p className="text-sm text-fg-muted">{headline}</p>
              </div>
              <div>
                <h3 className="label-mono">{r.crossTitle}</h3>
                <ul className="mt-3 flex flex-col gap-3">
                  {rows.map((row) => {
                    const Icon = REQ_ICON[row.state];
                    const doc = row.document;
                    const detail = (() => {
                      if (row.state === 'check')
                        return row.key === 'remote_id'
                          ? r.detail.checkAircraft
                          : r.detail.checkOperation;
                      if (row.state === 'note') return '';
                      if (row.state === 'missing') return r.detail.missing;
                      if (!doc) return '';
                      const number = maskNumber(doc.number);
                      const when = !doc.valid_until
                        ? r.detail.undated
                        : doc.state === 'expired'
                          ? fmt(r.detail.expiredOn, { date: formatDay(locale, doc.valid_until) })
                          : fmt(r.detail.validUntil, { date: formatDay(locale, doc.valid_until) });
                      return [number, when].filter(Boolean).join(' · ');
                    })();
                    return (
                      <li key={row.key} className="flex items-start gap-3">
                        <Icon
                          className={cn('mt-0.5 size-4 shrink-0', REQ_TONE[row.state])}
                          aria-hidden="true"
                        />
                        <div className="min-w-0">
                          <p className="text-sm">
                            {r.req[row.key as keyof typeof r.req] ?? row.key}
                          </p>
                          {detail ? (
                            <p className={cn('text-xs', REQ_TONE[row.state])}>
                              <span className="sr-only">{r.state[row.state]}: </span>
                              {detail}
                            </p>
                          ) : null}
                        </div>
                      </li>
                    );
                  })}
                </ul>
              </div>
            </>
          )}
          <p className="flex items-start gap-2 rounded-md bg-surface-2 p-3 text-xs text-fg-muted">
            <Info className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
            {r.disclaimer}
          </p>
        </div>
      </section>
    );
  })();

  const keyFacts = [
    item.drone_class ? g.droneClass[item.drone_class] : null,
    item.weight_g ? `${item.weight_g} g` : null,
    item.firmware_version ? `${t.facts.firmware} ${item.firmware_version}` : null,
  ].filter((fact): fact is string => fact !== null);
  const covering = papersCovering(item, documents);
  const pendingShots = item.shots.filter((s) => s.shoot_status === 'pending').length;
  const specs = specRows(item.specs, t.specLabels);
  // Fields the owner accepted without an official source stay marked on the sheet (ADR-031 §6 bis).
  const unofficial = new Set(
    Object.entries(model?.fields ?? {})
      .filter(([, entry]) => entry.accepted_unofficial)
      .map(([name]) => name),
  );
  const flagFor = (name: string) => (unofficial.has(name) ? t.acceptedUnofficial : undefined);

  return (
    <>
      {slot && canEdit
        ? createPortal(
            <>
              <Button variant="outline" onClick={() => setMaintenanceOpen(true)}>
                <Wrench aria-hidden="true" />
                {g.actions.logMaintenance}
              </Button>
              <Button onClick={save} disabled={!dirty || busy}>
                <Check aria-hidden="true" />
                {g.actions.saveChanges}
              </Button>
            </>,
            slot,
          )
        : null}

      <div className="@container">
        {/* ── Header band: the photo beside who the piece is ──────────── */}
        <header className="flex flex-col gap-5 @2xl:flex-row @2xl:items-start">
          <div className="flex w-full max-w-xs shrink-0 flex-col gap-2 @2xl:w-80">
            <section
              aria-label={t.photo}
              onDragOver={
                canEdit
                  ? (event) => {
                      event.preventDefault();
                      setOver(true);
                    }
                  : undefined
              }
              onDragLeave={canEdit ? () => setOver(false) : undefined}
              onDrop={canEdit ? onDropPhoto : undefined}
              className={cn(
                'flex aspect-[4/3] w-full items-center justify-center overflow-hidden rounded-lg border bg-surface-2',
                over ? 'border-fg-muted border-dashed' : 'border-border',
              )}
            >
              {photo ? (
                <img
                  src={photo}
                  srcSet={`${thumb} 320w, ${photo} 640w`}
                  sizes="(min-width: 640px) 320px, 100vw"
                  alt={item.name}
                  className="size-full object-cover"
                />
              ) : canEdit ? (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => fileInput.current?.click()}
                  className="flex size-full flex-col items-center justify-center gap-2 px-4 text-center text-fg-muted hover:text-fg focus-visible:outline-2 focus-visible:outline-offset-[-2px] focus-visible:outline-(--accent) disabled:opacity-60"
                >
                  <ImageIcon className="size-8" aria-hidden="true" />
                  <span className="text-sm">{t.photoDrop}</span>
                  <span className="data-mono text-xs">{t.photoHint}</span>
                </button>
              ) : (
                <div className="flex flex-col items-center gap-2 text-fg-muted">
                  <ImageIcon className="size-8" aria-hidden="true" />
                  <span className="text-sm">{t.noPhoto}</span>
                </div>
              )}
            </section>
            {canEdit ? (
              <div className="flex flex-wrap gap-2">
                <input
                  ref={fileInput}
                  type="file"
                  accept={GEAR_PHOTO_MIMES.join(',')}
                  className="sr-only"
                  id="gear-photo"
                  tabIndex={-1}
                  onChange={(e) => upload(e.target.files?.[0])}
                />
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => fileInput.current?.click()}
                >
                  <Upload aria-hidden="true" />
                  {item.photo_asset_id ? t.replacePhoto : t.uploadPhoto}
                </Button>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  aria-expanded={linkOpen}
                  onClick={() => setLinkOpen((open) => !open)}
                >
                  <Link2 aria-hidden="true" />
                  {t.pasteLink}
                </Button>
                {item.photo_asset_id ? (
                  <Button
                    type="button"
                    variant="outline"
                    size="sm"
                    disabled={busy}
                    aria-label={t.removePhotoLabel}
                    onClick={removePhoto}
                  >
                    <Trash2 aria-hidden="true" />
                    {t.removePhoto}
                  </Button>
                ) : null}
              </div>
            ) : null}
            {canEdit && linkOpen ? (
              <form
                className="flex flex-col gap-2"
                onSubmit={(event) => {
                  event.preventDefault();
                  void fetchLink();
                }}
              >
                <Label htmlFor="gear-photo-link">{t.linkLabel}</Label>
                <div className="flex gap-2">
                  <Input
                    id="gear-photo-link"
                    type="url"
                    inputMode="url"
                    autoComplete="off"
                    placeholder={t.linkPlaceholder}
                    value={link}
                    disabled={fetching}
                    onChange={(e) => setLink(e.target.value)}
                  />
                  <Button type="submit" size="sm" disabled={fetching || !link.trim()}>
                    {t.linkFetch}
                  </Button>
                </div>
              </form>
            ) : null}
            {fetching ? (
              <p role="status" className="text-sm text-fg-muted">
                {t.linkFetching}
              </p>
            ) : null}
          </div>
          <div className="min-w-0 flex-1">
            <p className="label-mono">
              {[g.category[item.category], item.brand].filter(Boolean).join(' · ')}
            </p>
            <h1 className="mt-1 font-display text-3xl [overflow-wrap:anywhere]">{item.name}</h1>
            <p className="mt-2 flex flex-wrap items-center gap-2 text-sm text-fg-muted">
              <StatusBadge status={item.status} label={g.status[item.status]} />
              {item.purchased_on
                ? fmt(t.purchasedOn, { date: formatDay(locale, item.purchased_on) })
                : null}
            </p>
            {keyFacts.length > 0 ? (
              <ul className="data-mono mt-3 flex flex-wrap gap-x-4 gap-y-1 text-sm">
                {keyFacts.map((fact) => (
                  <li key={fact}>{fact}</li>
                ))}
              </ul>
            ) : null}
          </div>
        </header>

        <div className="mt-6 grid gap-6 @3xl:grid-cols-12 @3xl:items-start">
          {/* ── Main: regime, the editable details, firmware, notes ───── */}
          <div className="flex min-w-0 flex-col gap-4 @3xl:col-span-8">
            {regime}
            <section
              className="rounded-lg border border-border bg-surface"
              aria-label={t.detailsTitle}
            >
              <h2 className="label-mono border-b border-border px-4 py-3">{t.detailsTitle}</h2>
              <dl className="grid gap-x-4 gap-y-4 p-4 @lg:grid-cols-2">
                {canEdit
                  ? factRow(
                      t.facts.name,
                      'f-name',
                      item.name,
                      <Input
                        id="f-name"
                        className={FACT_INPUT}
                        value={form.name}
                        onChange={(e) => set('name', e.target.value)}
                      />,
                    )
                  : null}
                {canEdit
                  ? factRow(
                      t.facts.brand,
                      'f-brand',
                      item.brand ?? none,
                      <Input
                        id="f-brand"
                        className={FACT_INPUT}
                        value={form.brand}
                        onChange={(e) => set('brand', e.target.value)}
                      />,
                    )
                  : null}
                {canEdit
                  ? factRow(
                      t.facts.model,
                      'f-model',
                      item.model ?? none,
                      <Input
                        id="f-model"
                        className={FACT_INPUT}
                        value={form.model}
                        onChange={(e) => set('model', e.target.value)}
                      />,
                    )
                  : null}
                {textRow('serial', t.facts.serial)}
                {isDrone ? textRow('registration', t.facts.registration, t.notRegistered) : null}
                {isDrone
                  ? factRow(
                      t.facts.class,
                      'f-class',
                      item.drone_class ? g.droneClass[item.drone_class] : none,
                      <Select
                        id="f-class"
                        className={FACT_INPUT}
                        value={form.droneClass}
                        onChange={(e) => set('droneClass', e.target.value as DroneClass | '')}
                      >
                        <option value="">{g.add.noClass}</option>
                        {DRONE_CLASSES.map((value) => (
                          <option key={value} value={value}>
                            {g.droneClass[value]}
                          </option>
                        ))}
                      </Select>,
                    )
                  : null}
                {isDrone ? numberRow('weight', t.facts.weight, ' g') : null}
                {FIRMWARE_CATEGORIES.has(item.category) ? (
                  <div className="min-w-0">
                    <dt className="label-mono mb-1">{t.facts.firmware}</dt>
                    <dd
                      className={cn(
                        'data-mono flex h-9 items-center text-sm',
                        staleFirmware ? 'text-warn' : '',
                      )}
                    >
                      {firmwareText}
                    </dd>
                  </div>
                ) : null}
                {factRow(
                  t.facts.nextService,
                  'f-next',
                  item.next_service_on ? formatDay(locale, item.next_service_on) : none,
                  <Input
                    id="f-next"
                    type="date"
                    className={FACT_INPUT}
                    value={form.nextService}
                    onChange={(e) => set('nextService', e.target.value)}
                  />,
                )}
                {item.category === 'battery' ? numberRow('cycles', t.facts.cycles) : null}
                {item.category === 'battery' ? numberRow('cycleLimit', t.facts.cycleLimit) : null}
                {canEdit
                  ? factRow(
                      t.facts.status,
                      'f-status',
                      g.status[item.status],
                      <Select
                        id="f-status"
                        className={FACT_INPUT}
                        value={form.status}
                        onChange={(e) => set('status', e.target.value as GearStatus)}
                      >
                        {GEAR_STATUSES.map((value) => (
                          <option key={value} value={value}>
                            {g.status[value]}
                          </option>
                        ))}
                      </Select>,
                    )
                  : null}
                {canEdit
                  ? factRow(
                      t.facts.purchased,
                      'f-purchased',
                      item.purchased_on ? formatDay(locale, item.purchased_on) : none,
                      <Input
                        id="f-purchased"
                        type="date"
                        className={FACT_INPUT}
                        value={form.purchased}
                        onChange={(e) => set('purchased', e.target.value)}
                      />,
                    )
                  : null}
              </dl>
              <div className="flex flex-col gap-4 border-t border-border p-4 empty:hidden">
                {FIRMWARE_CATEGORIES.has(item.category) ? (
                  <GearFirmware
                    itemName={item.name}
                    currentVersion={item.firmware_version}
                    alerts={item.alerts}
                    initialModel={model}
                    canEdit={canEdit}
                    locale={locale}
                    gear={g}
                    noValue={copy.common.noValue}
                    onChecked={() => reload(true)}
                  />
                ) : null}
                {canEdit || item.notes ? (
                  <div>
                    <Label htmlFor="f-notes">{t.facts.notes}</Label>
                    {canEdit ? (
                      <Textarea
                        id="f-notes"
                        value={form.notes}
                        onChange={(e) => set('notes', e.target.value)}
                      />
                    ) : (
                      <p className="text-sm text-fg-muted">{item.notes}</p>
                    )}
                  </div>
                ) : null}
              </div>
            </section>
            <Feedback message={message} />
          </div>

          {/* ── Side: sheet, shots, kits, papers, history ─────────────── */}
          <aside className="flex min-w-0 flex-col gap-4 @3xl:col-span-4">
            <section className="rounded-lg border border-border bg-surface">
              <h2 className="label-mono border-b border-border px-4 py-3">{t.specsTitle}</h2>
              <dl className="grid grid-cols-2 gap-x-4 gap-y-3 p-4">
                <SpecCell label={t.specCategory} value={g.category[item.category]} />
                {item.drone_class ? (
                  <SpecCell
                    label={t.specClass}
                    value={g.droneClass[item.drone_class]}
                    flag={flagFor('drone_class')}
                  />
                ) : null}
                {item.weight_g ? (
                  <SpecCell
                    label={t.specWeight}
                    value={`${item.weight_g} g`}
                    flag={flagFor('weight_g')}
                  />
                ) : null}
                {specs.map((row) => (
                  <SpecCell
                    key={row.key}
                    label={row.label}
                    value={row.value}
                    flag={flagFor(row.key)}
                  />
                ))}
              </dl>
              {item.catalog_key ? (
                <p className="border-t border-border px-4 py-3 text-xs text-fg-muted">
                  {model
                    ? fmt(t.catalogNoteInstance, { name: model.name })
                    : sourceUrl
                      ? fmt(t.catalogNoteSource, { url: sourceUrl })
                      : fmt(t.catalogNote, { key: item.catalog_key })}
                </p>
              ) : null}
            </section>
            <section className="rounded-lg border border-border bg-surface">
              <h2 className="label-mono border-b border-border px-4 py-3">{t.kitsTitle}</h2>
              {item.kits.length === 0 ? (
                <p className="px-4 py-3 text-sm text-fg-muted">{t.noKits}</p>
              ) : (
                <ul className="divide-y divide-border">
                  {item.kits.map((kit) => (
                    <li key={kit.id}>
                      <a
                        href={`/material/kits?kit=${encodeURIComponent(kit.id)}`}
                        className="flex items-center gap-2 px-4 py-3 text-sm hover:bg-surface-2"
                      >
                        <KitIcon className="size-4 shrink-0 text-fg-muted" aria-hidden="true" />
                        {kit.name}
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            <section className="rounded-lg border border-border bg-surface">
              <h2 className="label-mono border-b border-border px-4 py-3">
                {plural(locale, t.shotsTitle, pendingShots)}
              </h2>
              {item.shots.length === 0 ? (
                <p className="px-4 py-3 text-sm text-fg-muted">{t.noShots}</p>
              ) : (
                <ul className="divide-y divide-border">
                  {item.shots.map((shot) => (
                    <li key={`${shot.project_slug}:${shot.code}`}>
                      <a
                        href={`/p/${encodeURIComponent(shot.project_slug)}/planos/${encodeURIComponent(shot.code)}`}
                        className="flex items-baseline gap-3 px-4 py-3 hover:bg-surface-2"
                      >
                        <span className="data-mono shrink-0 text-lg">{shot.code}</span>
                        <span className="min-w-0 text-sm text-fg-muted">
                          {shot.project_title}
                          {shot.shoot_status === 'shot' ? ` · ${t.shotDone}` : ''}
                        </span>
                      </a>
                    </li>
                  ))}
                </ul>
              )}
            </section>

            {covering.length > 0 ? (
              <section className="rounded-lg border border-border bg-surface">
                <h2 className="label-mono border-b border-border px-4 py-3">{t.papersTitle}</h2>
                <ul className="divide-y divide-border">
                  {covering.map((doc) => (
                    <li key={doc.id} className="flex items-center justify-between gap-3 px-4 py-3">
                      <span className="min-w-0 text-sm">
                        {g.docKind[doc.kind]}
                        <span className="block text-xs text-fg-muted">
                          {doc.item_id ? t.paperScopeItem : t.paperScopeAll}
                        </span>
                      </span>
                      {doc.valid_until && doc.state !== 'expired' ? (
                        <span
                          className={cn(
                            'data-mono shrink-0 text-xs',
                            DOC_STATE_TONE[doc.state].split(' ')[1],
                          )}
                        >
                          {formatDay(locale, doc.valid_until)}
                        </span>
                      ) : (
                        <DocStateBadge state={doc.state} label={g.docState[doc.state]} />
                      )}
                    </li>
                  ))}
                </ul>
              </section>
            ) : null}
            <section className="rounded-lg border border-border bg-surface">
              <div className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
                <h2 className="label-mono">
                  {plural(locale, t.historyTitle, item.maintenance.length)}
                </h2>
                {canEdit ? (
                  <button
                    type="button"
                    onClick={() => setMaintenanceOpen(true)}
                    className="text-sm text-fg hover:underline"
                  >
                    {t.record}
                  </button>
                ) : null}
              </div>
              {item.maintenance.length === 0 ? (
                <p className="px-4 py-4 text-sm text-fg-muted">{t.noHistory}</p>
              ) : (
                <ul className="divide-y divide-border">
                  {item.maintenance.map((entry) => {
                    const Icon = KIND_ICON[entry.kind] ?? Info;
                    const label = g.maintenanceKind[entry.kind] ?? entry.kind;
                    const title = entry.firmware_version
                      ? fmt(t.historyFirmware, { kind: label, version: entry.firmware_version })
                      : entry.note
                        ? fmt(t.historyNote, { kind: label, note: entry.note })
                        : label;
                    return (
                      <li key={entry.id} className="flex items-start gap-3 px-4 py-3">
                        <Icon className="mt-0.5 size-4 shrink-0 text-fg-muted" aria-hidden="true" />
                        <div className="min-w-0 flex-1">
                          <p className="text-sm [overflow-wrap:anywhere]">{title}</p>
                          {entry.next_due_on ? (
                            <p className="text-xs text-fg-muted">
                              {fmt(t.nextDue, { date: formatDay(locale, entry.next_due_on) })}
                            </p>
                          ) : null}
                        </div>
                        <span className="data-mono shrink-0 text-xs text-fg-muted">
                          {formatDay(locale, entry.done_on)}
                        </span>
                      </li>
                    );
                  })}
                </ul>
              )}
            </section>
          </aside>
        </div>

        {canEdit ? (
          <section
            className="mt-8 flex flex-col gap-3 rounded-lg border border-border p-4 @lg:flex-row @lg:items-center @lg:justify-between"
            aria-label={t.dangerTitle}
          >
            <div className="min-w-0">
              <h2 className="label-mono">{t.dangerTitle}</h2>
              <p className="mt-1 text-sm text-fg-muted">{t.dangerBody}</p>
            </div>
            <Button
              type="button"
              variant="destructive"
              size="sm"
              className="shrink-0"
              disabled={busy}
              onClick={() => setDeleteOpen(true)}
            >
              <Trash2 aria-hidden="true" />
              {t.deleteConfirm}
            </Button>
          </section>
        ) : null}
      </div>

      <GearMaintenanceDialog
        open={maintenanceOpen}
        onOpenChange={setMaintenanceOpen}
        itemId={item.id}
        today={today}
        initialKind={openMaintenance ?? 'service'}
        copy={copy}
        onLogged={() => {
          reload(true).catch(() => setMessage({ tone: 'error', text: t.loadFailed }));
        }}
      />

      <Dialog open={deleteOpen} onOpenChange={setDeleteOpen}>
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>{t.deleteTitle}</DialogTitle>
          <DialogDescription>{t.deleteBody}</DialogDescription>
          <div className="mt-5 flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setDeleteOpen(false)}>
              {copy.common.cancel}
            </Button>
            <Button variant="destructive" disabled={busy} onClick={remove}>
              {t.deleteConfirm}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </>
  );
}

function SpecCell({
  label,
  value,
  flag,
}: {
  label: string;
  value: string;
  /** Accepted without an official source: shown in the destructive colour, with its words. */
  flag?: string | undefined;
}) {
  return (
    <div className="min-w-0">
      <dt className="label-mono">{label}</dt>
      <dd
        className={cn(
          'data-mono mt-0.5 text-sm [overflow-wrap:anywhere]',
          flag && 'text-destructive',
        )}
      >
        {value}
      </dd>
      {flag ? <p className="mt-0.5 text-xs text-destructive">{flag}</p> : null}
    </div>
  );
}
