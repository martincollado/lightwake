// SPDX-License-Identifier: AGPL-3.0-or-later
// E10/E11 · The form of a site (create and edit) as a dialog, and the save call behind it. The
// draft lives in the host (the map island fills `place` from a pin; the sheet keeps its own), so
// this is a controlled component. Every field of the location is here; the reality of a site is
// not one of them, because it is the worst of its shots and is noted shot by shot.
import { MapPin } from 'lucide-react';
import type { ReactNode } from 'react';
import { useId, useMemo } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { bodyFromDraft, diffBody, isShortMapsLink, type SiteDraft } from '../../lib/siteForm.ts';
import { guarded, type StaleInfo, staleFrom } from '../../lib/stale.ts';
import type { SiteLocation, SiteWrite } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label, Textarea } from '../ui/input.tsx';

/** `live` is only needed where the sheet can show the «alguien cambió esta ficha» banner. */
export type SiteFormCopy = Pick<Messages, 'sitesEdit' | 'common' | 'errors'> & {
  live?: Messages['live'];
};

export type SaveResult =
  | { ok: true; location: SiteLocation }
  | {
      ok: false;
      message: string;
      /** Someone saved this site since the sheet read it (ADR-038 §3): the row as it is now. */
      stale?: { info: StaleInfo; patch: Partial<SiteWrite> };
    };

/** Validates the draft and creates (no `location`) or patches (by id) the site. */
export async function saveSite(
  slug: string,
  draft: SiteDraft,
  location: SiteLocation | null,
  copy: SiteFormCopy,
  /** To overwrite: the revision the save is checked against (default: the one the sheet read). */
  expected: string | null | undefined = location?.updated_at,
): Promise<SaveResult> {
  const t = copy.sitesEdit.errors;
  const parsed = bodyFromDraft(draft);
  if (!parsed.ok) {
    const first = parsed.errors[0];
    if (first === 'place' && isShortMapsLink(draft.place))
      return { ok: false, message: t.shortLink };
    return { ok: false, message: first ? t[first] : t.saveFailed };
  }
  try {
    const api = browserApi();
    if (!location) return { ok: true, location: await api.createLocation(slug, parsed.body) };
    const patch = diffBody(location, parsed.body);
    if (Object.keys(patch).length === 0) return { ok: true, location };
    return {
      ok: true,
      location: await api.updateLocation(slug, location.id, guarded(patch, expected)),
    };
  } catch (error) {
    const stale = staleFrom(error);
    if (stale) {
      const lost = copy.live
        ? fmt(copy.live.stale.title, { name: copy.live.stale.someone })
        : undefined;
      return {
        ok: false,
        message: lost ?? copy.errors.conflict,
        stale: { info: stale, patch: diffBody(location as SiteLocation, parsed.body) },
      };
    }
    if (error instanceof ApiError) {
      return {
        ok: false,
        message: error.status === 409 ? t.nameTaken : (copy.errors[error.kind] ?? t.saveFailed),
      };
    }
    return { ok: false, message: t.saveFailed };
  }
}

interface Props {
  open: boolean;
  /** The saved site when editing, null when creating. */
  location: SiteLocation | null;
  draft: SiteDraft;
  onDraftChange: (draft: SiteDraft) => void;
  saving: boolean;
  error: string | null;
  onSubmit: () => void;
  onClose: () => void;
  /** Only the map screen can pick a point on the map. */
  onPickOnMap?: () => void;
  /** Anything that belongs between the error line and the buttons (the stale banner). */
  notice?: ReactNode;
  copy: SiteFormCopy;
}

const COMMON_ZONES = ['Europe/Madrid', 'Atlantic/Canary', 'Europe/Lisbon', 'Europe/Paris'];

function timezoneOptions(): string[] {
  try {
    const all = (Intl as { supportedValuesOf?: (key: string) => string[] }).supportedValuesOf?.(
      'timeZone',
    );
    return all && all.length > 0 ? all : COMMON_ZONES;
  } catch {
    return COMMON_ZONES;
  }
}

export function SiteFormDialog({
  open,
  location,
  draft,
  onDraftChange,
  saving,
  error,
  onSubmit,
  onClose,
  onPickOnMap,
  notice,
  copy,
}: Props) {
  const t = copy.sitesEdit;
  const id = useId();
  const zones = useMemo(timezoneOptions, []);
  const set = <K extends keyof SiteDraft>(key: K, value: SiteDraft[K]) =>
    onDraftChange({ ...draft, [key]: value });
  const title = location ? fmt(t.editTitle, { name: location.name }) : t.createTitle;
  const errorId = `${id}-error`;

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent
        closeLabel={copy.common.close}
        className="max-h-[90dvh] max-w-xl overflow-y-auto"
      >
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{location ? t.editBody : t.createBody}</DialogDescription>
        <form
          className="mt-4 space-y-4"
          onSubmit={(event) => {
            event.preventDefault();
            onSubmit();
          }}
        >
          <div>
            <Label htmlFor={`${id}-name`}>{t.fields.name}</Label>
            <Input
              id={`${id}-name`}
              value={draft.name}
              autoComplete="off"
              required
              maxLength={300}
              onChange={(event) => set('name', event.target.value)}
            />
          </div>

          <div>
            <Label htmlFor={`${id}-place`}>{t.fields.place}</Label>
            <div className="flex gap-2">
              <Input
                id={`${id}-place`}
                inputMode="text"
                autoComplete="off"
                spellCheck={false}
                placeholder={t.fields.placePlaceholder}
                value={draft.place}
                aria-describedby={`${id}-place-help`}
                onChange={(event) => set('place', event.target.value)}
              />
              {onPickOnMap ? (
                <Button type="button" variant="outline" className="shrink-0" onClick={onPickOnMap}>
                  <MapPin aria-hidden="true" />
                  {t.pick.action}
                </Button>
              ) : null}
            </div>
            <p id={`${id}-place-help`} className="text-fg-muted mt-1.5 text-xs">
              {t.fields.placeHelp}
            </p>
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <Label htmlFor={`${id}-tz`}>{t.fields.timezone}</Label>
              <Input
                id={`${id}-tz`}
                list={`${id}-zones`}
                autoComplete="off"
                spellCheck={false}
                value={draft.timezone}
                aria-describedby={`${id}-tz-help`}
                onChange={(event) => set('timezone', event.target.value)}
              />
              <datalist id={`${id}-zones`}>
                {zones.map((zone) => (
                  <option key={zone} value={zone} />
                ))}
              </datalist>
              <p id={`${id}-tz-help`} className="text-fg-muted mt-1.5 text-xs">
                {t.fields.timezoneHelp}
              </p>
            </div>
            <fieldset className="border-0 p-0">
              <legend className="label-mono pb-1.5">{t.fields.visibility}</legend>
              <div className="flex gap-2">
                {[
                  { value: true, label: t.fields.public },
                  { value: false, label: t.fields.private },
                ].map(({ value, label }) => (
                  <button
                    key={label}
                    type="button"
                    aria-pressed={draft.public === value}
                    onClick={() => set('public', value)}
                    className={`h-10 flex-1 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent ${
                      draft.public === value
                        ? 'border-accent bg-accent-soft text-fg'
                        : 'border-control-border text-fg-muted hover:text-fg'
                    }`}
                  >
                    {label}
                  </button>
                ))}
              </div>
            </fieldset>
          </div>

          <div>
            <Label htmlFor={`${id}-access`}>{t.fields.access}</Label>
            <Textarea
              id={`${id}-access`}
              value={draft.access}
              aria-describedby={`${id}-access-help`}
              onChange={(event) => set('access', event.target.value)}
            />
            <p id={`${id}-access-help`} className="text-fg-muted mt-1.5 text-xs">
              {t.fields.accessHelp}
            </p>
          </div>

          <div>
            <Label htmlFor={`${id}-notes`}>{t.fields.notes}</Label>
            <Textarea
              id={`${id}-notes`}
              value={draft.notes}
              aria-describedby={`${id}-notes-help`}
              onChange={(event) => set('notes', event.target.value)}
            />
            <p id={`${id}-notes-help`} className="text-fg-muted mt-1.5 text-xs">
              {t.fields.notesHelp}
            </p>
          </div>

          <div>
            <Label htmlFor={`${id}-query`}>{t.fields.mapQuery}</Label>
            <Input
              id={`${id}-query`}
              autoComplete="off"
              value={draft.mapQuery}
              aria-describedby={`${id}-query-help`}
              onChange={(event) => set('mapQuery', event.target.value)}
            />
            <p id={`${id}-query-help`} className="text-fg-muted mt-1.5 text-xs">
              {t.fields.mapQueryHelp}
            </p>
          </div>

          <p
            id={errorId}
            role="alert"
            aria-live="polite"
            className="text-destructive min-h-5 text-sm"
          >
            {error}
          </p>
          {notice}
          <div className="flex justify-end gap-2">
            <Button type="button" variant="ghost" onClick={onClose}>
              {t.actions.cancel}
            </Button>
            <Button type="submit" disabled={saving}>
              {saving ? t.actions.saving : location ? t.actions.save : t.actions.create}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
