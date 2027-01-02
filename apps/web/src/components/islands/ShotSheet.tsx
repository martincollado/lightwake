// SPDX-License-Identifier: AGPL-3.0-or-later
// E8 · Editable part of the shot sheet: description, reality editor, data rows, quote and prompt.
// Saves with PUT shots (partial with code) and PUT shots/{code}/reality.
import { Check, Flag, Pencil, ShieldCheck, Volume2, VolumeX } from 'lucide-react';
import {
  type CSSProperties,
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useRef,
  useState,
} from 'react';
import { createPortal } from 'react-dom';
import { ApiError, browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { formatDate, todayIn } from '../../lib/format.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave, useLeaveGuard } from '../../lib/leaveGuard.ts';
import type { LivePeer } from '../../lib/live.ts';
import { blocksEditing } from '../../lib/liveConnection.ts';
import { photoRows } from '../../lib/photoFields.ts';
import { editorsByField, firstName, onSheet, presenceVar } from '../../lib/presence.ts';
import { isRealityStatus } from '../../lib/reality.ts';
import {
  DELIVERY_TARGETS,
  fieldText,
  fieldValue,
  hasVocabulary,
  ORIENTATIONS,
  type RealityDraft,
  realityPatch,
  type ShotDraft,
  shotDraft,
  shotPatch,
  VOCABULARY_MAX,
  vocabularyNames,
} from '../../lib/shotForm.ts';
import type { ShotSites } from '../../lib/shotSites.ts';
import { type StaleInfo, staleFrom, threeWayDiff } from '../../lib/stale.ts';
import type { ProjectKind, RealityStatus, ShootStatus, Shot, ShotPatch } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { cn } from '../../lib/utils.ts';
import {
  FieldMarker,
  MarkedField,
  SheetContext,
  SheetThreadList,
  useSheetThreads,
} from '../collab/SheetThreads.tsx';
import type { CollabCopy, Viewer } from '../collab/shared.ts';
import { PresenceAvatar } from '../live/PresenceAvatar.tsx';
import StaleBanner from '../live/StaleBanner.tsx';
import { useConnection, useLive } from '../live/useLive.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';
import { SectionHeading } from '../ui/SectionHeading.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import ShotSitePicker from './ShotSitePicker.tsx';

export type ShotSheetCopy = Pick<
  Messages,
  'shot' | 'enums' | 'common' | 'errors' | 'shotSites' | 'sitesEdit' | 'places' | 'live'
>;

type TextKey =
  | 'camera'
  | 'height'
  | 'light'
  | 'sound'
  | 'when'
  | 'site'
  | 'shot_size'
  | 'movement'
  | 'rig';

const DATA_ROWS: { key: TextKey; label: keyof Messages['shot'] }[] = [
  { key: 'camera', label: 'camera' },
  { key: 'height', label: 'height' },
  { key: 'light', label: 'light' },
  { key: 'sound', label: 'sound' },
  { key: 'when', label: 'when' },
  { key: 'shot_size', label: 'shotSize' },
  { key: 'movement', label: 'movement' },
  { key: 'rig', label: 'rig' },
];

const FieldsContext = createContext<{
  editors: Map<string, LivePeer[]>;
  dirty: Set<string>;
  copy: Messages['live'];
}>({ editors: new Map(), dirty: new Set(), copy: undefined as unknown as Messages['live'] });

/**
 * One field of the sheet. Somebody else typing in it: a 2 px border in their colour and «Nora está
 * editando»; a change of yours not saved: the accent and «TUYO · SIN GUARDAR» (DESIGN.md §6f · E71).
 */
function Field({ name, children }: { name: string; children: ReactNode }) {
  const { editors, dirty, copy } = useContext(FieldsContext);
  const peer = editors.get(name)?.[0];
  const mine = dirty.has(name);
  const tint = peer ? presenceVar(peer.color) : mine ? 'var(--accent)' : null;
  return (
    <div
      data-field={name}
      className={`relative ${
        tint
          ? '[&_input]:outline-2 [&_input]:outline-[var(--field-c)] [&_select]:outline-2 [&_select]:outline-[var(--field-c)] [&_textarea]:outline-2 [&_textarea]:outline-[var(--field-c)]'
          : ''
      }`}
      style={tint ? ({ '--field-c': tint } as CSSProperties) : undefined}
    >
      {peer ? (
        <span
          className="absolute top-0 right-0 inline-flex h-5 items-center gap-1 rounded-full px-2 text-[0.6875rem] font-semibold"
          style={{ background: tint ?? undefined, color: 'var(--presence-fg)' }}
          data-testid="field-editor-tag"
        >
          <Pencil className="size-3" aria-hidden="true" />
          {fmt(copy.presence.editingField, { name: firstName(peer.name) })}
        </span>
      ) : mine ? (
        <span
          className="label-mono text-accent absolute top-0 right-0 inline-flex items-center gap-1.5"
          data-testid="field-mine-tag"
        >
          <span className="bg-accent size-1.5 rounded-full" aria-hidden="true" />
          {copy.stale.fieldMine}
        </span>
      ) : null}
      <MarkedField field={name}>{children}</MarkedField>
    </div>
  );
}

function ShotSheetInner({
  slug,
  shot: initial,
  copy,
  locale,
  canEdit,
  kind = 'video',
  essentials,
  cloud,
  shared,
}: {
  slug: string;
  shot: Shot;
  copy: ShotSheetCopy;
  locale: Locale;
  canEdit: boolean;
  kind?: ProjectKind;
  /** How many shots of the project are essential, of how many (E80d). */
  essentials?: { essential: number; total: number };
  /** Cloud only: the address search of the «nuevo sitio» dialog. */
  cloud?: { workspaceId: string } | null;
  /** More people than the reader see the project. */
  shared?: boolean;
}) {
  const photo = kind === 'photo';
  const t = copy.shot;
  const [shot, setShot] = useState<Shot>(initial);
  const [editing, setEditing] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const editor: LeaveRef = useRef(null);
  const { client, live } = useLive(slug);
  const sheet = { kind: 'shot', id: initial.code };
  const others = onSheet(live.peers, sheet);
  const editors = editorsByField(live.peers, sheet);
  const connection = useConnection(live);
  const offline = blocksEditing(connection);
  // Say «estoy editando esta ficha» while the form is open, and stop when it closes.
  useEffect(() => {
    if (!editing) return;
    client?.sendPresence({ editing: { kind: 'shot', id: initial.code } });
    return () => client?.sendPresence({ editing: null });
  }, [editing, client, initial.code]);

  // Where the shot is shot: a reality check is dated today in that place's zone.
  const [zone, setZone] = useState<string | null>(null);

  const onSites = useCallback((sites: ShotSites) => setZone(sites.primary?.timezone ?? null), []);

  const currentStatus = isRealityStatus(shot.reality.status) ? shot.reality.status : 'to_check';

  return (
    <div className="flex flex-col gap-5">
      <div className="flex flex-wrap items-center gap-3">
        <h1 className="font-display text-5xl">{shot.code}</h1>
        <RealityBadge status={currentStatus} label={copy.enums.reality[currentStatus]} />
        {shot.essential ? (
          <span className="inline-flex items-center gap-1.5 rounded-md border border-control-border px-2 py-0.5 text-xs font-medium">
            <Flag className="size-3.5 shrink-0" aria-hidden="true" />
            {t.essential}
          </span>
        ) : null}
        {others.length > 0 ? (
          <span
            className="border-border bg-surface flex h-9 items-center gap-2 rounded-full border pr-3 pl-1.5"
            data-testid="sheet-presence"
          >
            <span className="flex items-center">
              {others.slice(0, 3).map((p, i) => (
                <span
                  key={p.user}
                  className="rounded-full"
                  style={{ marginLeft: i === 0 ? 0 : -6, boxShadow: '0 0 0 2px var(--bg)' }}
                >
                  <PresenceAvatar
                    id={p.user}
                    name={p.name}
                    image={p.image}
                    color={p.color}
                    size={26}
                    label={fmt(copy.live.presence.avatarOf, { name: p.name })}
                  />
                </span>
              ))}
            </span>
            <span className="label-mono">
              {fmt(copy.live.presence.inSheet, { n: others.length })}
            </span>
          </span>
        ) : null}
        {canEdit && !editing ? (
          <Button
            variant="outline"
            size="sm"
            className="ml-auto"
            disabled={offline}
            onClick={() => {
              setMessage(null);
              setEditing(true);
            }}
          >
            <Pencil aria-hidden="true" />
            {t.edit}
          </Button>
        ) : null}
      </div>

      {editing ? (
        <ShotEditor
          slug={slug}
          shot={shot}
          initialId={initial.code}
          photo={photo}
          copy={copy}
          essentials={essentials}
          essentialAtStart={initial.essential}
          client={client}
          live={live}
          others={others}
          editors={editors}
          leaving={editor}
          onShot={setShot}
          onClose={(text) => {
            setEditing(false);
            if (text) setMessage({ tone: 'ok', text });
          }}
        />
      ) : (
        <>
          <div className="group/field flex items-start justify-between gap-2">
            <p className="text-lg leading-relaxed">{shot.what || copy.common.noValue}</p>
            <FieldMarker field="what" />
          </div>

          <dl className="grid grid-cols-[6rem_1fr] gap-x-4 gap-y-2.5 text-sm">
            {DATA_ROWS.map((row) => {
              const value = shot[row.key];
              if (!value) return null;
              return (
                <div key={row.key} className="contents">
                  <dt className="label-mono pt-0.5">{t[row.label]}</dt>
                  <dd className="group/field flex items-start justify-between gap-2">
                    <span className="min-w-0">{fieldText(copy.enums, row.key, value)}</span>
                    <FieldMarker field={row.key} />
                  </dd>
                </div>
              );
            })}
            {photo
              ? photoRows(shot, {
                  orientation: copy.shot.orientation,
                  takes: copy.shot.takesTarget,
                  delivery: copy.shot.deliveryTarget,
                  orientations: copy.enums.orientation,
                  targets: copy.enums.deliveryTarget,
                }).map(([label, value]) => (
                  <div key={label} className="contents">
                    <dt className="label-mono pt-0.5">{label}</dt>
                    <dd>{value}</dd>
                  </div>
                ))
              : null}
          </dl>

          {shot.why ? (
            <div>
              <h2 className="label-mono">{t.why}</h2>
              <p className="mt-1 text-sm text-fg-muted">{shot.why}</p>
            </div>
          ) : null}
        </>
      )}

      <ShotSitePicker
        slug={slug}
        code={shot.code}
        canEdit={canEdit}
        shared={shared}
        copy={copy}
        locale={locale}
        cloud={cloud}
        onSites={onSites}
      />

      <section
        className="rounded-lg border border-border bg-surface p-4"
        aria-label={t.realityTitle}
      >
        <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1">
          <SectionHeading icon={ShieldCheck}>{t.realityTitle}</SectionHeading>
          <p className="text-xs text-fg-muted">
            {shot.reality.checked_on
              ? fmt(t.realityChecked, { date: formatDate(locale, shot.reality.checked_on) })
              : t.realityNeverChecked}
          </p>
        </div>
        {canEdit ? (
          <RealityEditor
            slug={slug}
            shot={shot}
            zone={zone}
            copy={copy}
            editor={editor}
            onShot={setShot}
          />
        ) : (
          <p className="mt-2 text-sm">{shot.reality.note ?? copy.common.noValue}</p>
        )}
      </section>

      <section className="border-t border-border pt-5">
        <div className="flex flex-wrap items-center gap-3">
          {shot.voice_block ? (
            <span className="label-mono text-info">{shot.voice_block}</span>
          ) : null}
          <span
            className={
              shot.spoken
                ? 'inline-flex items-center gap-1.5 rounded-full border border-info px-2.5 py-0.5 font-mono text-[0.6875rem] tracking-[1.5px] text-info uppercase'
                : 'inline-flex items-center gap-1.5 rounded-full border border-warn px-2.5 py-0.5 font-mono text-[0.6875rem] tracking-[1.5px] text-warn uppercase'
            }
          >
            {shot.spoken ? (
              <Volume2 className="size-3.5" aria-hidden="true" />
            ) : (
              <VolumeX className="size-3.5" aria-hidden="true" />
            )}
            {shot.spoken ? t.spoken : t.notSpokenInspires}
          </span>
        </div>
        {shot.text ? (
          <blockquote className="mt-3 font-display text-xl leading-snug">«{shot.text}»</blockquote>
        ) : null}
        {shot.frame_prompt ? (
          <div className="mt-4 rounded-md bg-surface-2 p-4">
            <h2 className="label-mono text-[0.625rem]">
              {t.framePrompt} · {t.framePromptStyle}
            </h2>
            <p className="mt-2 font-mono text-xs leading-relaxed text-fg-muted">
              {shot.frame_prompt}
            </p>
          </div>
        ) : null}
      </section>

      <p
        role={message?.tone === 'error' ? 'alert' : 'status'}
        aria-live="polite"
        className={message?.tone === 'error' ? 'text-sm text-destructive' : 'text-sm text-ok'}
      >
        {message?.text}
      </p>
    </div>
  );
}

/** The sheet open for editing: every field saves itself. */
function ShotEditor({
  slug,
  shot,
  initialId,
  photo,
  copy,
  essentials,
  essentialAtStart,
  client,
  live,
  others,
  editors,
  leaving,
  onShot,
  onClose,
}: {
  slug: string;
  shot: Shot;
  initialId: string;
  photo: boolean;
  copy: ShotSheetCopy;
  essentials?: { essential: number; total: number } | undefined;
  essentialAtStart: boolean;
  client: ReturnType<typeof useLive>['client'];
  live: ReturnType<typeof useLive>['live'];
  others: LivePeer[];
  editors: Map<string, LivePeer[]>;
  leaving: LeaveRef;
  onShot: (shot: Shot) => void;
  onClose: (message?: string) => void;
}) {
  const t = copy.shot;
  const [busy, setBusy] = useState(false);
  // Someone else saved this shot while the sheet was open (ADR-038 §3).
  const [stale, setStale] = useState<{ info: StaleInfo; since: number } | null>(null);
  const read = async () => {
    const found = (await browserApi().project(slug)).shots.find((s) => s.code === shot.code);
    if (!found) throw new ApiError({ status: 404, title: 'not found' });
    return found;
  };
  const auto = useAutosave<ShotDraft, Shot, Record<string, unknown>>({
    row: shot,
    draftOf: shotDraft,
    patchOf: (key, draft, row) => {
      const made = shotPatch(key, draft, row, photo);
      if (made.ok) return made;
      return {
        ok: false,
        message: hasVocabulary(key) ? fmt(t.tooLong, { n: VOCABULARY_MAX }) : t.takesInvalid,
      };
    },
    revisionOf: (row) => row.updated_at ?? undefined,
    save: async (patch) => {
      try {
        await browserApi().putShots(slug, [{ ...patch, code: shot.code } as unknown as ShotPatch]);
      } catch (error) {
        const info = staleFrom(error);
        if (info) setStale({ info, since: Date.now() });
        throw error;
      }
      setStale(null);
      return read();
    },
    reload: read,
    describe: describeSave(copy.errors, t.saveFailed, t.conflict),
    onSaved: onShot,
  });
  const { controller, draft } = auto;
  const guard = useLeaveGuard(controller, leaving);
  // the reality, saved beside this form, writes the same row
  useEffect(() => controller.adopt(shot), [controller, shot]);
  const set = <K extends keyof ShotDraft>(key: K, value: ShotDraft[K], how?: boolean | 'blur') =>
    controller.set(key, value, how);
  const done = async () => {
    if (await guard.leave()) onClose();
  };

  /** «Descartar mis cambios»: the sheet goes back to the row as it is now. */
  async function discardMine() {
    setBusy(true);
    await controller.takeTheirs();
    setStale(null);
    setBusy(false);
    onClose(copy.live.stale.discarded);
  }

  const changedBy = client?.lastChangedBy(['shots', 'project', 'snapshots', 'proposals']) ?? null;
  const staleWho = live.peers.find((p) => p.kind === 'person' && p.user === changedBy) ?? null;
  const staleLabels: Record<string, string> = {
    what: t.what,
    text: t.text,
    site: t.site,
    why: t.why,
    frame_prompt: t.framePrompt,
    camera: t.camera,
    height: t.height,
    light: t.light,
    sound: t.sound,
    when: t.when,
    shot_size: t.shotSize,
    movement: t.movement,
    rig: t.rig,
    spoken: t.spoken,
    essential: t.essential,
    shoot_status: t.shootStatus,
    orientation: t.orientation,
    takes_target: t.takesTarget,
    delivery_target: t.deliveryTarget,
    delivery: t.deliverySize,
  };

  // The fields you changed and have not saved (a dot and «TUYO · SIN GUARDAR» on each).
  const baseDraft = controller.base;
  const mineDraft: Record<string, unknown> = {};
  const unsaved = [...controller.mine, ...(Object.keys(auto.invalid) as (keyof ShotDraft)[])];
  for (const key of unsaved) if (draft[key] !== baseDraft[key]) mineDraft[key] = draft[key];
  const dirtyKeys = new Set(Object.keys(mineDraft));
  const mineLabels = Object.keys(mineDraft).map((k) => staleLabels[k] ?? k);
  // E71b: what you changed, what they changed and where you clash, field by field. Only fields the
  // row actually carries are compared (the API row may omit photo fields on a video project).
  const staleRows = stale
    ? threeWayDiff(
        baseDraft as unknown as Record<string, unknown>,
        mineDraft,
        shotDraft(stale.info.current as unknown as Shot) as unknown as Record<string, unknown>,
        Object.fromEntries(Object.entries(staleLabels).filter(([k]) => k in stale.info.current)),
      ).map((row) => ({
        ...row,
        base: fieldText(copy.enums, row.key, row.base),
        mine: fieldText(copy.enums, row.key, row.mine),
        theirs: fieldText(copy.enums, row.key, row.theirs),
      }))
    : [];

  /** «Aplicar y guardar»: the row as it is now, with your side kept where you chose «Lo mío». */
  function applyChoices(choices: Record<string, 'mine' | 'theirs'>) {
    if (!stale) return;
    const next = { ...shot, ...(stale.info.current as unknown as Shot) } as Shot;
    const drop = Object.keys(choices).filter((k) => choices[k] === 'theirs') as (keyof ShotDraft)[];
    // a field only they changed that you flip to «mine» goes back to what you had read
    const back = Object.fromEntries(
      Object.keys(choices)
        .filter((k) => choices[k] === 'mine' && !(k in mineDraft))
        .map((k) => [k, baseDraft[k as keyof ShotDraft]]),
    ) as Partial<ShotDraft>;
    setStale(null);
    onShot(next);
    void controller.rebase(next, stale.info.updatedAt ?? undefined, drop, back);
  }

  return (
    <>
      {stale ? (
        <StaleBanner
          key={stale.since}
          copy={copy.live.stale}
          who={staleWho}
          since={stale.since}
          rows={staleRows}
          unsaved={mineLabels}
          busy={busy}
          avatarLabel={fmt(copy.live.presence.avatarOf, { name: staleWho?.name ?? '' })}
          onApply={applyChoices}
          onOverwrite={() => void controller.keepMine()}
          onDiscard={() => void discardMine()}
        />
      ) : null}
      <FieldsContext.Provider value={{ editors, dirty: dirtyKeys, copy: copy.live }}>
        <div
          className="flex flex-col gap-4"
          onFocusCapture={(e) => {
            // tell the others which field this person is in (E71a): the nearest wrapper names it
            const field = (e.target as HTMLElement).closest<HTMLElement>('[data-field]')?.dataset
              .field;
            client?.sendPresence({
              editing: { kind: 'shot', id: initialId, ...(field ? { field } : {}) },
            });
          }}
        >
          <Field name="what">
            <Label htmlFor="f-what">{t.what}</Label>
            <Textarea
              id="f-what"
              value={draft.what}
              onChange={(e) => set('what', e.target.value)}
            />
          </Field>
          {DATA_ROWS.map((row) => (
            <Field key={row.key} name={row.key}>
              <Label htmlFor={`f-${row.key}`}>{t[row.label]}</Label>
              {hasVocabulary(row.key) ? (
                <>
                  <Input
                    id={`f-${row.key}`}
                    list={`f-${row.key}-names`}
                    aria-invalid={auto.invalid[row.key] ? true : undefined}
                    value={fieldText(copy.enums, row.key, draft[row.key])}
                    onChange={(e) => set(row.key, fieldValue(copy.enums, row.key, e.target.value))}
                    onBlur={(e) => {
                      const value = fieldValue(copy.enums, row.key, e.target.value.trim());
                      if (value !== draft[row.key]) set(row.key, value, true);
                    }}
                  />
                  <datalist id={`f-${row.key}-names`}>
                    {vocabularyNames(copy.enums, row.key).map((name) => (
                      <option key={name} value={name} />
                    ))}
                  </datalist>
                  <FieldError message={auto.invalid[row.key]} />
                </>
              ) : (
                <Input
                  id={`f-${row.key}`}
                  value={draft[row.key]}
                  onChange={(e) => set(row.key, e.target.value)}
                />
              )}
            </Field>
          ))}
          {photo ? (
            <fieldset
              className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-border p-4"
              data-testid="photo-fields"
            >
              <legend className="label-mono px-1">{copy.enums.kind.photo}</legend>
              <Field name="orientation">
                <Label htmlFor="f-orientation">{t.orientation}</Label>
                <Select
                  id="f-orientation"
                  value={draft.orientation}
                  onChange={(e) => set('orientation', e.target.value, true)}
                >
                  <option value="">{t.notSet}</option>
                  {ORIENTATIONS.map((value) => (
                    <option key={value} value={value}>
                      {copy.enums.orientation[value]}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field name="takes_target">
                <Label htmlFor="f-takes">{t.takesTarget}</Label>
                <Input
                  id="f-takes"
                  inputMode="numeric"
                  maxLength={2}
                  aria-invalid={auto.invalid.takes_target ? true : undefined}
                  placeholder={t.takesHint}
                  value={draft.takes_target}
                  onChange={(e) => set('takes_target', e.target.value, 'blur')}
                  onBlur={() => void controller.flush()}
                />
                <FieldError message={auto.invalid.takes_target} />
              </Field>
              <Field name="delivery_target">
                <Label htmlFor="f-delivery-target">{t.deliveryTarget}</Label>
                <Select
                  id="f-delivery-target"
                  value={draft.delivery_target}
                  onChange={(e) => set('delivery_target', e.target.value, true)}
                >
                  <option value="">{t.notSet}</option>
                  {DELIVERY_TARGETS.map((value) => (
                    <option key={value} value={value}>
                      {copy.enums.deliveryTarget[value]}
                    </option>
                  ))}
                </Select>
              </Field>
              <Field name="delivery">
                <Label htmlFor="f-delivery">{t.deliverySize}</Label>
                <Input
                  id="f-delivery"
                  maxLength={200}
                  placeholder={t.deliverySizeHint}
                  value={draft.delivery}
                  onChange={(e) => set('delivery', e.target.value)}
                />
              </Field>
            </fieldset>
          ) : null}
          <Field name="site">
            <Label htmlFor="f-site">{t.site}</Label>
            <Textarea
              id="f-site"
              value={draft.site}
              onChange={(e) => set('site', e.target.value)}
            />
          </Field>
          <Field name="text">
            <Label htmlFor="f-text">{t.text}</Label>
            <Textarea
              id="f-text"
              value={draft.text}
              onChange={(e) => set('text', e.target.value)}
            />
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input
              type="checkbox"
              checked={draft.spoken}
              onChange={(e) => set('spoken', e.target.checked, true)}
            />
            {t.spoken}
          </label>
          <Field name="why">
            <Label htmlFor="f-why">{t.why}</Label>
            <Textarea id="f-why" value={draft.why} onChange={(e) => set('why', e.target.value)} />
          </Field>
          <Field name="frame_prompt">
            <Label htmlFor="f-prompt">{t.framePrompt}</Label>
            <Textarea
              id="f-prompt"
              className="font-mono text-xs"
              value={draft.frame_prompt}
              onChange={(e) => set('frame_prompt', e.target.value)}
            />
          </Field>
          <div className="grid grid-cols-2 gap-4">
            <Field name="shoot_status">
              <Label htmlFor="f-shoot">{t.shootStatus}</Label>
              <Select
                id="f-shoot"
                value={draft.shoot_status}
                onChange={(e) => set('shoot_status', e.target.value as ShootStatus, true)}
              >
                {(Object.keys(copy.enums.shootStatus) as ShootStatus[]).map((value) => (
                  <option key={value} value={value}>
                    {copy.enums.shootStatus[value]}
                  </option>
                ))}
              </Select>
            </Field>
          </div>
          <div className="flex items-start gap-3 rounded-md border border-control-border p-3 text-sm">
            <input
              id="f-essential"
              type="checkbox"
              className="mt-1 size-4"
              checked={draft.essential}
              aria-describedby="f-essential-help"
              onChange={(e) => set('essential', e.target.checked, true)}
            />
            <div className="min-w-0">
              <label htmlFor="f-essential" className="flex items-center gap-2 font-medium">
                <Flag className="size-4 shrink-0" aria-hidden="true" />
                {t.essentialTitle}
              </label>
              <p id="f-essential-help" className="mt-1 text-fg-muted">
                {t.essentialHelp}
              </p>
              {essentials ? (
                <p className="mt-3 flex items-center gap-2 border-t border-control-border pt-3 text-fg-muted">
                  <Flag className="size-3.5 shrink-0" aria-hidden="true" />
                  {fmt(t.essentialCount, {
                    essential:
                      essentials.essential - (essentialAtStart ? 1 : 0) + (draft.essential ? 1 : 0),
                    total: essentials.total,
                  })}
                </p>
              ) : null}
            </div>
          </div>
          {others.length > 0 ? (
            <p className="text-fg-muted text-sm" role="status">
              {fmt(copy.live.presence.editingSheet, {
                name: others.map((p) => p.name).join(', '),
              })}
            </p>
          ) : null}
          <AutosaveBar
            // the banner above already asks what to do with a stale sheet
            auto={stale ? { ...auto, status: 'idle' } : auto}
            copy={copy.common.autosave}
            onDiscard={
              guard.unsaved && !stale
                ? () => {
                    guard.discard();
                    onClose();
                  }
                : undefined
            }
          >
            <Button variant="outline" disabled={busy} onClick={() => void done()}>
              {copy.common.done}
            </Button>
          </AutosaveBar>
        </div>
      </FieldsContext.Provider>
    </>
  );
}

/** Status, note and check date of a shot: saved as they change, and the status can be undone. */
function RealityEditor({
  slug,
  shot,
  zone,
  copy,
  editor,
  onShot,
}: {
  slug: string;
  shot: Shot;
  zone: string | null;
  copy: ShotSheetCopy;
  editor: LeaveRef;
  onShot: (shot: Shot) => void;
}) {
  const t = copy.shot;
  const read = async () => {
    const found = (await browserApi().project(slug)).shots.find((s) => s.code === shot.code);
    if (!found) throw new ApiError({ status: 404, title: 'not found' });
    return found;
  };
  const auto = useAutosave<{ reality: RealityDraft }, Shot, ReturnType<typeof realityPatch>>({
    row: shot,
    draftOf: (row) => ({
      reality: {
        status: isRealityStatus(row.reality.status) ? row.reality.status : 'to_check',
        note: row.reality.note ?? '',
      },
    }),
    // a checked state carries the day it was checked; «to check» claims nothing and clears it
    patchOf: (_field, draft, row) => ({
      ok: true,
      patch: realityPatch(draft.reality, row.reality, todayIn(zone)),
    }),
    revisionOf: () => undefined,
    save: async (patch) => {
      // the fields above go first: both write the same row
      await mayLeave(editor);
      await browserApi().putReality(
        slug,
        shot.code,
        patch as Required<ReturnType<typeof realityPatch>>,
      );
      return read();
    },
    reload: read,
    describe: describeSave(copy.errors, t.saveFailed, t.conflict),
    onSaved: onShot,
  });
  const { controller } = auto;
  const { status, note } = auto.draft.reality;
  useEffect(() => controller.adopt(shot), [controller, shot]);
  /** The check as it was before the last change of status. */
  const [previous, setPrevious] = useState<Shot['reality'] | null>(null);
  const closeUndo = useCallback(() => setPrevious(null), []);
  const today = todayIn(zone);

  return (
    <div className="mt-4 flex flex-col gap-3">
      <fieldset className="m-0 flex min-w-0 flex-wrap gap-2 border-0 p-0">
        <legend className="sr-only">{t.realityTitle}</legend>
        {(Object.keys(copy.enums.reality) as RealityStatus[]).map((value) => (
          <button
            key={value}
            type="button"
            aria-pressed={status === value}
            onClick={() => {
              if (value === status) return;
              setPrevious(shot.reality);
              controller.set('reality', { status: value, note }, true);
            }}
            // The chosen state is filled in its own colour; the accent ring is only for the
            // keyboard focus (it used to sit outside the pill and read as a double outline).
            className={cn(
              'inline-flex items-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-accent focus-visible:ring-offset-2 focus-visible:ring-offset-surface pointer-coarse:min-h-11',
              status === value ? '' : 'opacity-55 hover:opacity-100',
            )}
          >
            <RealityBadge
              status={value}
              label={copy.enums.reality[value]}
              className={status === value ? 'bg-current/12 font-semibold' : undefined}
            />
          </button>
        ))}
      </fieldset>
      <div>
        <Label htmlFor="f-reality-note">{t.realityNote}</Label>
        <Textarea
          id="f-reality-note"
          value={note}
          placeholder={t.realityNotePlaceholder}
          onChange={(e) => controller.set('reality', { status, note: e.target.value })}
          onBlur={() => void controller.flush()}
        />
      </div>
      <AutosaveBar auto={auto} copy={copy.common.autosave}>
        {status !== 'to_check' && shot.reality.checked_on !== today ? (
          <Button
            variant="secondary"
            onClick={() =>
              controller.set('reality', { status, note, checkedOn: todayIn(zone) }, true)
            }
          >
            <Check aria-hidden="true" />
            {t.realityToday}
          </Button>
        ) : null}
      </AutosaveBar>
      {previous ? (
        <UndoToast
          message={t.realityUpdated}
          undoLabel={copy.common.undo}
          closeLabel={copy.common.close}
          onUndo={() => {
            controller.set(
              'reality',
              {
                status: isRealityStatus(previous.status) ? previous.status : 'to_check',
                note: controller.snapshot().draft.reality.note,
                checkedOn: previous.checked_on,
              },
              true,
            );
            setPrevious(null);
          }}
          onClose={closeUndo}
        />
      ) : null}
    </div>
  );
}

export default function ShotSheet(
  props: Parameters<typeof ShotSheetInner>[0] & {
    /** Comments (ADR-038 v2): a marker per field and the list of threads under the sheet. */
    collab?: { copy: CollabCopy; viewer: Viewer };
  },
) {
  const { collab, ...rest } = props;
  if (!collab) return <ShotSheetInner {...rest} />;
  return <ShotSheetWithThreads {...rest} collab={collab} />;
}

function ShotSheetWithThreads({
  collab,
  ...rest
}: Parameters<typeof ShotSheetInner>[0] & { collab: { copy: CollabCopy; viewer: Viewer } }) {
  const t = rest.copy.shot;
  const labels: Record<string, string> = {
    what: t.what,
    camera: t.camera,
    height: t.height,
    light: t.light,
    sound: t.sound,
    when: t.when,
    shot_size: t.shotSize,
    movement: t.movement,
    rig: t.rig,
    site: t.site,
    text: t.text,
    why: t.why,
    frame_prompt: t.framePrompt,
  };
  const controller = useSheetThreads({
    slug: rest.slug,
    kind: 'shot',
    targetRef: rest.shot.code,
    where: `${collab.copy.panel.anchors.shot} ${rest.shot.code}`,
    copy: collab.copy,
    viewer: collab.viewer,
    locale: rest.locale,
    labels,
  });
  return (
    <SheetContext.Provider value={controller}>
      <ShotSheetInner {...rest} />
      <ThreadsAtEnd>
        <SheetThreadList controller={controller} fields={Object.keys(labels)} />
      </ThreadsAtEnd>
    </SheetContext.Provider>
  );
}

/**
 * The threads close the sheet's column, after the gear, sun and weather (DESIGN.md §6): the page
 * leaves `#shot-threads` there and the list is portalled into it, so it keeps the sheet's context.
 * Without that slot (another page), it stays under the sheet.
 */
function ThreadsAtEnd({ children }: { children: ReactNode }) {
  // A client-only island: the page's slot is already in the DOM on the first render.
  const [slot] = useState(() => document.getElementById('shot-threads'));
  if (slot) return createPortal(children, slot);
  return <div className="mt-8">{children}</div>;
}
