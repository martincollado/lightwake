// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · The shots of one site, editable: add a shot (primary or plan B), take it off, swap its
// role, and note the reality of each shot with its source and day. The site's own state is the
// worst of its shots, so it is shown here and never typed in. Reality follows «no inventar datos»:
// «por comprobar» claims nothing; any other state asks for a source and a date.
import { Pencil, Plus, Trash2 } from 'lucide-react';
import { useId, useMemo, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import { formatDate, formatRange, todayIn } from '../../lib/format.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { REALITY_STATUSES } from '../../lib/reality.ts';
import {
  checkReality,
  type RealityDraft,
  type RealityError,
  realityBody,
} from '../../lib/siteForm.ts';
import type { RealityStatus, SiteLocation, SiteShot } from '../../lib/types.ts';
import { RealityBadge } from '../RealityBadge.tsx';
import { Button } from '../ui/button.tsx';
import FrameImage from '../ui/FrameImage.tsx';
import { Input, Label, Select, Textarea } from '../ui/input.tsx';

export type SiteShotsCopy = Pick<
  Messages,
  'sitesEdit' | 'siteSheet' | 'enums' | 'common' | 'errors'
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
      setEditing((now) => (now === code ? null : now));
    } catch (error) {
      fail(error, t.sheet.failed);
    } finally {
      setBusy(null);
    }
  }

  async function saveReality(code: string, draft: RealityDraft) {
    setBusy(code);
    setMessage(null);
    try {
      const api = browserApi();
      await api.putReality(slug, code, realityBody(draft));
      const next = await api.location(slug, location.id);
      setLocation(next);
      setEditing(null);
      setMessage({ tone: 'ok', text: fmt(t.reality.saved, { code }) });
      announce(next);
    } catch (error) {
      fail(error, t.reality.failed);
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
                  onEdit={() => setEditing(editing === shot.code ? null : shot.code)}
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
                    shot={shot}
                    saving={busy === shot.code}
                    copy={copy}
                    onCancel={() => setEditing(null)}
                    onSave={(draft) => void saveReality(shot.code, draft)}
                  />
                ) : null}
              </li>
            );
          })}
        </ul>
      )}

      {canEdit ? (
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

function RealityForm({
  shot,
  saving,
  copy,
  onCancel,
  onSave,
}: {
  shot: SiteShot;
  saving: boolean;
  copy: SiteShotsCopy;
  onCancel: () => void;
  onSave: (draft: RealityDraft) => void;
}) {
  const t = copy.sitesEdit.reality;
  const id = useId();
  const today = todayIn();
  const [draft, setDraft] = useState<RealityDraft>({
    status: shot.reality,
    note: shot.reality_note ?? '',
    checkedOn: shot.reality_checked_on ?? '',
  });
  const [errors, setErrors] = useState<RealityError[]>([]);
  const verified = draft.status !== 'to_check';

  return (
    <form
      className="border-border mt-3 space-y-3 border-t pt-3"
      onSubmit={(event) => {
        event.preventDefault();
        const found = checkReality(draft, today);
        setErrors(found);
        if (found.length === 0) onSave(draft);
      }}
    >
      <h3 className="font-medium text-sm">{fmt(t.title, { code: shot.code })}</h3>
      <div>
        <Label htmlFor={`${id}-status`}>{t.status}</Label>
        <Select
          id={`${id}-status`}
          value={draft.status}
          onChange={(e) => {
            setErrors([]);
            setDraft({ ...draft, status: e.target.value as RealityStatus });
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
              onChange={(e) => setDraft({ ...draft, note: e.target.value })}
            />
            {errors.includes('source') ? (
              <p id={`${id}-source-err`} role="alert" className="text-destructive mt-1 text-sm">
                {t.errors.source}
              </p>
            ) : null}
          </div>
          <div>
            <Label htmlFor={`${id}-date`}>{t.checkedOn}</Label>
            <Input
              id={`${id}-date`}
              type="date"
              max={today}
              value={draft.checkedOn}
              aria-invalid={errors.includes('date') || errors.includes('future') || undefined}
              aria-describedby={
                errors.includes('date') || errors.includes('future') ? `${id}-date-err` : undefined
              }
              onChange={(e) => setDraft({ ...draft, checkedOn: e.target.value })}
            />
            {errors.includes('date') || errors.includes('future') ? (
              <p id={`${id}-date-err`} role="alert" className="text-destructive mt-1 text-sm">
                {errors.includes('date') ? t.errors.date : t.errors.future}
              </p>
            ) : null}
          </div>
        </>
      ) : (
        <p className="text-fg-muted text-sm">{t.unverified}</p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" onClick={onCancel}>
          {t.cancel}
        </Button>
        <Button type="submit" disabled={saving}>
          {saving ? t.saving : t.save}
        </Button>
      </div>
    </form>
  );
}
