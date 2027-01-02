// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · The shots of one site, editable: add a shot (primary or plan B), take it off, swap its
// role, and note the reality of each shot with its source and day. The site's own state is the
// worst of its shots, so it is shown here and never typed in. Reality follows «no inventar datos»:
// «por comprobar» claims nothing; any other state asks for a source and a date.
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { describeSave } from '../../lib/autosaveError.ts';
import { formatDate, formatRange, todayIn } from '../../lib/format.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave, useLeaveGuard } from '../../lib/leaveGuard.ts';
import { leftProjectText, undoRefusedText } from '../../lib/places.ts';
import { REALITY_STATUSES } from '../../lib/reality.ts';
import {
  type RealityDraft,
  type RealityError,
  type realityBody,
  siteRealityPatch,
  withStatus,
} from '../../lib/siteForm.ts';
import type { RealityStatus, ShotsUndo, SiteLocation, SiteShot } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import AutosaveBar, { FieldError } from '../ui/AutosaveBar.tsx';
import { Button } from '../ui/button.tsx';
import DateInput from '../ui/DateInput.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Label, Select, Textarea } from '../ui/input.tsx';
import UndoToast from '../ui/UndoToast.tsx';

export type SiteShotsCopy = Pick<
  Messages,
  'sitesEdit' | 'siteSheet' | 'places' | 'enums' | 'common' | 'errors'
>;

/** A shot of the project, as the picker needs it. */
export interface ProjectShotRef {
  code: string;
  what: string;
  /** Names of every place the shot is at, primary first. */
  places: string[];
}

/** The header of the sheet listens to this to repaint the site's status without a reload. */
export const SITE_REALITY_EVENT = 'lightwake:site-reality';

interface Props {
  slug: string;
  locale: Locale;
  location: SiteLocation;
  projectShots: ProjectShotRef[];
  canEdit: boolean;
  copy: SiteShotsCopy;
}

export default function SiteShots({
  slug,
  locale,
  location: initial,
  projectShots,
  canEdit,
  copy,
}: Props) {
  const t = copy.sitesEdit;
  const [location, setLocation] = useState(initial);
  const [places, setPlaces] = useState<Record<string, string[]>>(() =>
    Object.fromEntries(projectShots.map((s) => [s.code, s.places])),
  );
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const leaving: LeaveRef = useRef(null);
  /** Opens a shot's reality (or closes it) once what the open one has waiting is saved. */
  async function edit(code: string | null) {
    if (await mayLeave(leaving)) setEditing(code);
  }
  /** Set once the site has left the project with its last shot; `back` undoes it. */
  const [gone, setGone] = useState<{ code: string; text: string; back: ShotsUndo | null } | null>(
    null,
  );
  const [toast, setToast] = useState(false);
  // The sheet around this island is server rendered: its controls act on a site that is not there.
  const isGone = gone !== null;
  useEffect(() => {
    document.documentElement.toggleAttribute('data-site-gone', isGone);
    return () => document.documentElement.removeAttribute('data-site-gone');
  }, [isGone]);
  const closeToast = useCallback(() => setToast(false), []);
  const [pick, setPick] = useState('');
  const [role, setRole] = useState<'primary' | 'alternative'>('alternative');
  const pickId = useId();

  const linked = useMemo(() => new Set(location.shots.map((s) => s.code)), [location.shots]);
  const available = projectShots.filter((s) => !linked.has(s.code));

  const fail = (error: unknown, fallback: string) =>
    setMessage({
      tone: 'error',
      text: error instanceof ApiError ? (copy.errors[error.kind] ?? fallback) : fallback,
    });

  const announce = (next: SiteLocation) => {
    window.dispatchEvent(
      new CustomEvent(SITE_REALITY_EVENT, { detail: { id: next.id, status: next.reality } }),
    );
  };

  const apply = (next: SiteLocation, code: string, text: string) => {
    setLocation(next);
    setPlaces((all) => ({
      ...all,
      [code]: placesAfter(all[code] ?? [], location.name, next, code),
    }));
    setMessage({ tone: 'ok', text });
    announce(next);
  };

  async function link(code: string, as: 'primary' | 'alternative', text: string) {
    setBusy(code);
    setMessage(null);
    try {
      const next = await browserApi().linkShot(slug, location.id, code, as);
      apply(next, code, fmt(text, { code }));
      setPick('');
    } catch (error) {
      fail(error, t.sheet.failed);
    } finally {
      setBusy(null);
    }
  }

  async function unlink(code: string) {
    setBusy(code);
    setMessage(null);
    try {
      const next = await browserApi().unlinkShot(slug, location.id, code);
      apply(next, code, fmt(t.sheet.unlinked, { code }));
      const left = leftProjectText(locale, copy.places, next.dropped_sites);
      if (left) {
        const { previous, current } = next;
        const back = previous && current ? { items: previous, expected: current } : null;
        setGone({ code, text: `${fmt(t.sheet.unlinked, { code })} ${left}`, back });
        setMessage(null);
        setToast(back !== null);
      }
      setEditing((now) => (now === code ? null : now));
    } catch (error) {
      fail(error, t.sheet.failed);
    } finally {
      setBusy(null);
    }
  }

  /** Puts the shot back; the site returns to the project under the same id. */
  async function restore() {
    if (!gone?.back) return;
    setBusy(gone.code);
    try {
      await browserApi().setShotLocations(slug, gone.back);
      const back = await browserApi().location(slug, location.id);
      apply(back, gone.code, fmt(t.sheet.linked, { code: gone.code }));
      setGone(null);
      setToast(false);
    } catch (error) {
      const refused = undoRefusedText(copy.places, error);
      if (refused) setMessage({ tone: 'error', text: refused });
      else fail(error, t.sheet.failed);
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="space-y-3" aria-labelledby="site-shots-title">
      <h2 id="site-shots-title" className="label-mono text-[0.6875rem]">
        {fmt(t.sheet.shotsHeading, { n: location.shots.length })}
      </h2>
      <p role={message?.tone === 'error' ? 'alert' : 'status'} className="text-sm">
        {message ? (
          <span className={message.tone === 'ok' ? 'text-ok' : 'text-destructive'}>
            {message.text}
          </span>
        ) : null}
      </p>

      {gone ? (
        <p role="status" className="text-sm text-warn">
          {gone.text}{' '}
          <a
            className="underline pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center"
            href={`/p/${encodeURIComponent(slug)}/sitios`}
          >
            {copy.places.seeSites}
          </a>
        </p>
      ) : null}
      {gone && toast ? (
        <UndoToast
          message={gone.text}
          undoLabel={copy.common.undo}
          closeLabel={copy.common.close}
          busy={busy !== null}
          onUndo={() => void restore()}
          onClose={closeToast}
        />
      ) : null}

      {location.shots.length === 0 ? (
        <p className="text-fg-muted text-sm">{copy.siteSheet.noShots}</p>
      ) : (
        <ul className="space-y-2">
          {location.shots.map((shot) => {
            const others = (places[shot.code] ?? []).filter((p) => p !== location.name);
            return (
              <li key={shot.code} className="border-border bg-surface rounded-lg border p-2.5">
                <ShotRow
                  slug={slug}
                  shot={shot}
                  others={others}
                  canEdit={canEdit}
                  busy={busy === shot.code}
                  locale={locale}
                  copy={copy}
                  editing={editing === shot.code}
                  onEdit={() => void edit(editing === shot.code ? null : shot.code)}
                  onUnlink={() => void unlink(shot.code)}
                  onSwap={() =>
                    void link(
                      shot.code,
                      shot.role === 'primary' ? 'alternative' : 'primary',
                      t.sheet.moved,
                    )
                  }
                />
                {editing === shot.code ? (
                  <RealityForm
                    key={shot.code}
                    slug={slug}
                    locationId={location.id}
                    shot={shot}
                    leaving={leaving}
                    copy={copy}
                    onSaved={(next) => {
                      setLocation(next);
                      announce(next);
                    }}
                    onClose={() => setEditing(null)}
                  />
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

      {canEdit && !gone ? (
        <form
          className="border-border space-y-3 rounded-lg border border-dashed p-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (pick) void link(pick, role, t.sheet.linked);
          }}
        >
          <h3 className="label-mono text-[0.6875rem]">{t.sheet.addHeading}</h3>
          {projectShots.length === 0 ? (
            <p className="text-fg-muted text-sm">{t.sheet.noShotsInProject}</p>
          ) : available.length === 0 ? (
            <p className="text-fg-muted text-sm">{t.sheet.noneLeft}</p>
          ) : (
            <div className="@container">
              <div className="grid gap-3 @md:grid-cols-[minmax(0,1fr)_9rem_auto] @md:items-end">
                <div>
                  <Label htmlFor={pickId}>{t.sheet.shotField}</Label>
                  <Select id={pickId} value={pick} onChange={(e) => setPick(e.target.value)}>
                    <option value="">{t.sheet.choose}</option>
                    {available.map((s) => (
                      <option key={s.code} value={s.code}>
                        {s.code} · {s.what || '—'}
                      </option>
                    ))}
                  </Select>
                </div>
                <div>
                  <Label htmlFor={`${pickId}-role`}>{t.sheet.role}</Label>
                  <Select
                    id={`${pickId}-role`}
                    value={role}
                    onChange={(e) => setRole(e.target.value as 'primary' | 'alternative')}
                  >
                    <option value="alternative">{t.sheet.alternative}</option>
                    <option value="primary">{t.sheet.primary}</option>
                  </Select>
                </div>
                <Button type="submit" disabled={!pick || busy !== null}>
                  <Plus aria-hidden="true" />
                  {busy && busy === pick ? t.sheet.adding : t.sheet.add}
                </Button>
              </div>
            </div>
          )}
        </form>
      ) : null}
    </section>
  );
}

/** The other places of a shot after a change: this site joins or leaves the list. */
function placesAfter(before: string[], name: string, next: SiteLocation, code: string): string[] {
  const here = next.shots.some((s) => s.code === code);
  const rest = before.filter((p) => p !== name);
  if (!here) return rest;
  const primary = next.shots.find((s) => s.code === code)?.role === 'primary';
  return primary ? [name, ...rest] : [...rest, name];
}

function ShotRow({
  slug,
  shot,
  others,
  canEdit,
  busy,
  locale,
  copy,
  editing,
  onEdit,
  onUnlink,
  onSwap,
}: {
  slug: string;
  shot: SiteShot;
  others: string[];
  canEdit: boolean;
  busy: boolean;
  locale: Locale;
  copy: SiteShotsCopy;
  editing: boolean;
  onEdit: () => void;
  onUnlink: () => void;
  onSwap: () => void;
}) {
  const t = copy.sitesEdit;
  const base = `/p/${encodeURIComponent(slug)}`;
  return (
    <div className="space-y-2">
      <div className="flex items-center gap-3">
        <FrameImage
          src={shot.frame_asset ? assetUrl(shot.frame_asset, 320) : null}
          code={shot.code}
          loading="lazy"
          boxClassName="hidden h-12 w-20 shrink-0 rounded-sm sm:block"
        />
        <a
          href={`${base}/planos/${encodeURIComponent(shot.code)}`}
          className="min-w-0 flex-1 rounded-sm outline-none hover:underline focus-visible:ring-2 focus-visible:ring-accent"
        >
          <span className="data-mono text-sm">
            {shot.code} · {formatRange(shot.start_s, shot.end_s)}
          </span>
          <span className="text-fg-muted block truncate text-sm">{shot.what}</span>
        </a>
        <span className="flex shrink-0 flex-col items-end gap-1">
          <RealityBadge status={shot.reality} label={copy.enums.reality[shot.reality]} />
          <span className="label-mono text-[0.625rem]">
            {shot.role === 'primary' ? t.sheet.primary : t.sheet.alternative}
          </span>
        </span>
      </div>
      <p className="text-fg-muted text-xs">
        {shot.reality_checked_on
          ? fmt(t.reality.checkedLine, { date: formatDate(locale, shot.reality_checked_on) })
          : t.reality.neverChecked}
        {shot.reality_note ? ` · ${shot.reality_note}` : ''}
      </p>
      {others.length > 0 ? (
        <p className="text-fg-muted text-xs">
          {fmt(t.sheet.otherPlace, { places: others.join(', ') })}
        </p>
      ) : null}
      {canEdit ? (
        <div className="flex flex-wrap items-center gap-2">
          <Button size="sm" variant="outline" aria-pressed={editing} onClick={onEdit}>
            <Pencil aria-hidden="true" />
            {t.reality.edit}
          </Button>
          {others.length > 0 ? (
            <Button size="sm" variant="outline" disabled={busy} onClick={onSwap}>
              {shot.role === 'primary' ? t.sheet.makeAlternative : t.sheet.makePrimary}
            </Button>
          ) : null}
          <Button
            size="sm"
            variant="ghost"
            disabled={busy}
            aria-label={fmt(t.sheet.unlinkLabel, { code: shot.code })}
            onClick={onUnlink}
          >
            <Trash2 aria-hidden="true" />
            {t.sheet.unlink}
          </Button>
        </div>
      ) : null}
    </div>
  );
}

/** The reality of one shot: it saves itself once it says where it comes from and from when. */
function RealityForm({
  slug,
  locationId,
  shot,
  leaving,
  copy,
  onSaved,
  onClose,
}: {
  slug: string;
  locationId: string;
  shot: SiteShot;
  leaving: LeaveRef;
  copy: SiteShotsCopy;
  onSaved: (location: SiteLocation) => void;
  onClose: () => void;
}) {
  const t = copy.sitesEdit.reality;
  const id = useId();
  const today = todayIn();
  const fresh = useRef<SiteLocation | null>(null);
  const read = async () => {
    const next = await browserApi().location(slug, locationId);
    fresh.current = next;
    const found = next.shots.find((s) => s.code === shot.code);
    if (!found) throw new ApiError({ status: 404, title: 'not found' });
    return found;
  };
  const stored = (row: SiteShot): RealityDraft => ({
    status: row.reality,
    note: row.reality_note ?? '',
    checkedOn: row.reality_checked_on ?? '',
  });
  const auto = useAutosave<
    { reality: RealityDraft },
    SiteShot,
    Partial<ReturnType<typeof realityBody>>
  >({
    row: shot,
    draftOf: (row) => ({ reality: stored(row) }),
    patchOf: (_field, draft, row) => {
      const made = siteRealityPatch(draft.reality, stored(row), today);
      return made.ok ? made : { ok: false, message: made.errors.join(' ') };
    },
    revisionOf: () => undefined,
    save: async (patch) => {
      await browserApi().putReality(slug, shot.code, patch as ReturnType<typeof realityBody>);
      return read();
    },
    reload: read,
    describe: describeSave(copy.errors, t.failed),
    onSaved: () => {
      if (fresh.current) onSaved(fresh.current);
    },
  });
  const { controller } = auto;
  const guard = useLeaveGuard(controller, leaving);
  const draft = auto.draft.reality;
  const errors = (auto.invalid.reality?.split(' ') ?? []) as RealityError[];
  const dateError = errors.includes('date') || errors.includes('future');
  const verified = draft.status !== 'to_check';
  /** The check a change of state took the day from, to put it back. */
  const [previous, setPrevious] = useState<RealityDraft | null>(null);
  const closeUndo = useCallback(() => setPrevious(null), []);
  const set = (next: RealityDraft, how?: boolean | 'blur') => controller.set('reality', next, how);

  return (
    <form
      noValidate
      className="border-border mt-3 space-y-3 border-t pt-3"
      onBlur={(event) => {
        // only once the form is left: moving between its own fields is not finishing
        if (!event.currentTarget.contains(event.relatedTarget)) void controller.flush();
      }}
      onSubmit={(event) => {
        event.preventDefault();
        void controller.flush();
      }}
    >
      <h3 className="font-medium text-sm">{fmt(t.title, { code: shot.code })}</h3>
      <div>
        <Label htmlFor={`${id}-status`}>{t.status}</Label>
        <Select
          id={`${id}-status`}
          value={draft.status}
          onChange={(e) => {
            const status = e.target.value as RealityStatus;
            const saved = stored(shot);
            const next = withStatus(draft, status, saved);
            setPrevious(saved.checkedOn && !next.checkedOn ? saved : null);
            // «to check» says it all by itself; the rest waits for its day
            set(next, status === 'to_check' ? true : 'blur');
          }}
        >
          {REALITY_STATUSES.map((status) => (
            <option key={status} value={status}>
              {copy.enums.reality[status]}
            </option>
          ))}
        </Select>
      </div>
      {verified ? (
        <>
          <div>
            <Label htmlFor={`${id}-source`}>{t.source}</Label>
            <Textarea
              id={`${id}-source`}
              value={draft.note}
              placeholder={t.sourcePlaceholder}
              aria-invalid={errors.includes('source') || undefined}
              aria-describedby={errors.includes('source') ? `${id}-source-err` : undefined}
              onChange={(e) => set({ ...draft, note: e.target.value })}
            />
            <FieldError
              id={`${id}-source-err`}
              message={errors.includes('source') ? t.errors.source : undefined}
            />
          </div>
          <div>
            <Label htmlFor={`${id}-date`}>{t.checkedOn}</Label>
            <DateInput
              id={`${id}-date`}
              max={today}
              value={draft.checkedOn}
              aria-invalid={dateError || undefined}
              aria-describedby={dateError ? `${id}-date-err` : undefined}
              onValue={(checkedOn) => set({ ...draft, checkedOn })}
            />
            <FieldError
              id={`${id}-date-err`}
              message={
                errors.includes('date')
                  ? t.errors.date
                  : errors.includes('future')
                    ? t.errors.future
                    : undefined
              }
            />
          </div>
        </>
      ) : (
        <p className="text-fg-muted text-sm">{t.unverified}</p>
      )}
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
      {previous ? (
        <UndoToast
          message={t.dateDropped}
          undoLabel={copy.common.undo}
          closeLabel={copy.common.close}
          onUndo={() => {
            set(previous, true);
            setPrevious(null);
          }}
          onClose={closeUndo}
        />
      ) : null}
    </form>
  );
}
