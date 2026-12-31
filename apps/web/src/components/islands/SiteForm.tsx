// SPDX-License-Identifier: AGPL-3.0-or-later
// E10/E11 · The form of a site (create and edit) as a dialog, and the save call behind it. The
// draft lives in the host (the map island fills `place` from a pin; the sheet keeps its own), so
// this is a controlled component. Every field of the location is here; the reality of a site is
// not one of them, because it is the worst of its shots and is noted shot by shot.
import { MapPin, Search } from 'lucide-react';
import type { ReactNode } from 'react';
import { lazy, Suspense, useCallback, useEffect, useId, useMemo, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { cloudRequest } from '../../lib/cloudApi.ts';
import {
  cleanQuery,
  type GeocodeCandidate,
  nearestSite,
  outcomeForSites,
  type SitePoint,
  searchPlaces,
  shouldAutoSearch,
} from '../../lib/geocode.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { formatLatLon, type LatLon } from '../../lib/mapGeo.ts';
import { bodyFromDraft, isShortMapsLink, parsePlace, type SiteDraft } from '../../lib/siteForm.ts';
import type { SiteLocation } from '../../lib/types.ts';
import type { AutosaveStatus as SaveStatus } from '../../lib/useAutosave.ts';
import { SettingToggle } from '../places/SettingToggle.tsx';
import AutosaveStatus from '../ui/AutosaveStatus.tsx';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label, Textarea } from '../ui/input.tsx';

// MapLibre is heavy: it loads when the dialog opens, not with the page that holds the button.
const SitePointMap = lazy(() => import('./SitePointMap.tsx'));

/** `live` is only needed where the sheet can show the «alguien cambió esta ficha» banner. */
export type SiteFormCopy = Pick<Messages, 'sitesEdit' | 'common' | 'errors'> & {
  live?: Messages['live'];
};

export type SaveResult = { ok: true; location: SiteLocation } | { ok: false; message: string };

/** Validates the draft and creates the site. Editing saves itself (SiteAutosaveDialog). */
export async function createSite(
  slug: string,
  draft: SiteDraft,
  copy: SiteFormCopy,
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
    return { ok: true, location: await browserApi().createLocation(slug, parsed.body) };
  } catch (error) {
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
  /** Only the map screen can pick a point on the big map (the dialog has its own small map). */
  onPickOnMap?: () => void;
  locale: Locale;
  /** Cloud only: the search for a name or an address. Absent (Community): the manual path alone. */
  cloud?: { workspaceId: string } | null;
  /** Where to look first: the centre of the project's other sites, when there are any. */
  near?: LatLon | null;
  /** The project's sites: candidates are ranked by distance to the nearest one that has a point. */
  sites?: readonly SitePoint[];
  /** Anything that belongs between the error line and the buttons. */
  notice?: ReactNode;
  /** Editing a saved site: no Save button, the fields save themselves (SiteAutosaveDialog). */
  autosave?: {
    status: SaveStatus;
    error: string | null;
    onBlur: () => void;
    onRetry: () => void;
    onKeepMine: () => void;
    onUseTheirs: () => void;
    /** Present after closing could not save: leave anyway. */
    onDiscard?: () => void;
  };
  copy: SiteFormCopy;
}

type SearchState =
  | { status: 'idle' }
  | { status: 'loading' }
  | { status: 'hit'; candidate: GeocodeCandidate; others: GeocodeCandidate[]; attribution: string }
  | { status: 'many'; candidates: GeocodeCandidate[]; attribution: string }
  | { status: 'none' }
  | { status: 'unavailable' };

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

/** «a 1,2 km de Faro de Cabo Mayor»: how far the candidate is from the project's nearest site. */
function NearestNote({
  candidate,
  sites,
  locale,
  template,
}: {
  candidate: GeocodeCandidate;
  sites: readonly SitePoint[];
  locale: Locale;
  template: string;
}) {
  const near = nearestSite(candidate, sites);
  if (!near) return null;
  const km = new Intl.NumberFormat(locale, {
    maximumFractionDigits: near.km < 10 ? 1 : 0,
  }).format(near.km);
  return (
    <span className="text-fg-muted block text-xs">{fmt(template, { km, name: near.name })}</span>
  );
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
  locale,
  cloud,
  near,
  sites,
  notice,
  autosave,
  copy,
}: Props) {
  const t = copy.sitesEdit;
  const editing = autosave !== undefined;
  const id = useId();
  const zones = useMemo(timezoneOptions, []);
  const set = <K extends keyof SiteDraft>(key: K, value: SiteDraft[K]) =>
    onDraftChange({ ...draft, [key]: value });
  const title = location ? fmt(t.editTitle, { name: location.name }) : t.createTitle;
  const errorId = `${id}-error`;

  const point = useMemo(() => parsePlace(draft.place), [draft.place]);
  const [query, setQuery] = useState('');
  const [search, setSearch] = useState<SearchState>({ status: 'idle' });
  const draftRef = useRef(draft);
  draftRef.current = draft;
  const nearRef = useRef<LatLon | null>(null);
  nearRef.current = point ?? near ?? null;
  // The site being edited is not a reference for itself (its old point may be what is wrong).
  const refSites = useMemo(
    () => (sites ?? []).filter((x) => !location || x.id !== location.id),
    [sites, location],
  );
  const sitesRef = useRef<readonly SitePoint[]>(refSites);
  sitesRef.current = refSites;
  const running = useRef<AbortController | null>(null);
  const autoTried = useRef(false);
  const placeBefore = useRef<string | null>(null);
  const placeInput = useRef<HTMLInputElement>(null);
  const queryInput = useRef<HTMLInputElement>(null);

  // Every opening starts clean: no old results, one automatic search again, no request in flight.
  // biome-ignore lint/correctness/useExhaustiveDependencies: only the opening matters here.
  useEffect(() => {
    running.current?.abort();
    running.current = null;
    autoTried.current = false;
    placeBefore.current = null;
    setQuery('');
    setSearch({ status: 'idle' });
    return () => running.current?.abort();
  }, [open]);

  /** A proposal goes into the place field like any pasted text; nothing is saved by it. */
  const propose = useCallback(
    (candidate: GeocodeCandidate, others: GeocodeCandidate[], attribution: string) => {
      // Editing saves what is written: a proposal waits for «Use this point».
      if (!editing) {
        if (placeBefore.current === null) placeBefore.current = draftRef.current.place;
        onDraftChange({ ...draftRef.current, place: formatLatLon(candidate) });
      }
      setSearch({ status: 'hit', candidate, others, attribution });
    },
    [onDraftChange, editing],
  );

  const runSearch = useCallback(
    async (text: string, auto: boolean) => {
      if (!cloud) return;
      const clean = cleanQuery(text);
      if (!clean) {
        if (!auto) queryInput.current?.focus();
        return;
      }
      running.current?.abort();
      const controller = new AbortController();
      running.current = controller;
      setSearch({ status: 'loading' });
      let answer: Awaited<ReturnType<typeof searchPlaces>>;
      try {
        answer = await searchPlaces(
          (path, signal) => cloudRequest(path, cloud.workspaceId, { signal }),
          clean,
          nearRef.current,
          locale,
          controller.signal,
        );
      } catch {
        return; // a newer search (or closing) took over
      }
      if (running.current !== controller) return;
      running.current = null;
      // The automatic search never overwrites a point the person placed while it was running.
      if (auto && draftRef.current.place.trim() !== '') {
        setSearch({ status: 'idle' });
        return;
      }
      // The manual path takes the focus on a miss, except after the automatic search: the person
      // has already moved on to the next field and must not be pulled back.
      const manual = () => (auto ? undefined : placeInput.current?.focus());
      if (answer.status === 'unavailable') {
        setSearch({ status: 'unavailable' });
        manual();
        return;
      }
      const { candidates, attribution } = answer.result;
      const outcome = outcomeForSites(clean, candidates, sitesRef.current);
      if (outcome.kind === 'none') {
        setSearch({ status: 'none' });
        manual();
      } else if (outcome.kind === 'one') propose(outcome.candidate, outcome.others, attribution);
      else setSearch({ status: 'many', candidates: outcome.candidates, attribution });
    },
    [cloud, locale, propose],
  );

  /** «No es este»: the proposed point goes away and the place field is as it was before. */
  const rejectHit = () => {
    if (search.status !== 'hit') return;
    if (!editing) onDraftChange({ ...draftRef.current, place: placeBefore.current ?? '' });
    placeBefore.current = null;
    if (search.others.length > 0) {
      setSearch({ status: 'many', candidates: search.others, attribution: search.attribution });
    } else {
      setSearch({ status: 'none' });
      placeInput.current?.focus();
    }
  };

  /** The person moved the point by hand (typing, tapping the map, dragging the pin): the proposal is theirs now. */
  const manualPlace = (text: string) => {
    if (text.trim() !== '') {
      running.current?.abort(); // a search still running would land on top of the person's point
      running.current = null;
      setSearch((cur) => (cur.status === 'loading' ? { status: 'idle' } : cur));
    }
    placeBefore.current = null;
    setSearch((cur) => (cur.status === 'hit' ? { status: 'idle' } : cur));
    set('place', text);
  };

  const clearPoint = () => {
    manualPlace('');
    placeInput.current?.focus();
  };

  const s = t.search;
  const loading = search.status === 'loading';
  const mapCopy = {
    ...t.point,
    pinLabel: t.pick.pinLabel,
  };

  return (
    <Dialog open={open} onOpenChange={(next) => (next ? undefined : onClose())}>
      <DialogContent
        closeLabel={copy.common.close}
        className="max-h-[90dvh] max-w-xl scroll-pb-32 overflow-y-auto"
      >
        <DialogTitle>{title}</DialogTitle>
        <DialogDescription>{location ? t.editBody : t.createBody}</DialogDescription>
        <form
          className="mt-4 space-y-4"
          onBlur={autosave?.onBlur}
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
              onBlur={() => {
                if (
                  cloud &&
                  shouldAutoSearch({
                    isNew: location === null,
                    name: draftRef.current.name,
                    place: draftRef.current.place,
                    alreadyTried: autoTried.current,
                  })
                ) {
                  autoTried.current = true;
                  setQuery(draftRef.current.name.trim());
                  void runSearch(draftRef.current.name, true);
                }
              }}
            />
          </div>

          {cloud ? (
            <div>
              <Label htmlFor={`${id}-search`}>{s.label}</Label>
              <div className="flex gap-2">
                <Input
                  id={`${id}-search`}
                  ref={queryInput}
                  type="text"
                  enterKeyHint="search"
                  autoComplete="off"
                  spellCheck={false}
                  placeholder={s.placeholder}
                  value={query}
                  maxLength={200}
                  aria-describedby={`${id}-search-status`}
                  onChange={(event) => setQuery(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key !== 'Enter' || event.nativeEvent.isComposing) return;
                    event.preventDefault(); // Enter searches; it does not submit the form
                    void runSearch(query, false);
                  }}
                />
                <Button
                  type="button"
                  variant="secondary"
                  className="shrink-0"
                  disabled={loading}
                  aria-busy={loading}
                  onClick={() => void runSearch(query, false)}
                >
                  <Search aria-hidden="true" />
                  {loading ? s.searching : s.action}
                </Button>
              </div>
              <div id={`${id}-search-status`} aria-live="polite" className="mt-2 text-sm">
                {search.status === 'hit' ? (
                  <div className="border-accent bg-accent-soft rounded-md border p-3">
                    <p className="text-fg font-medium">
                      {fmt(s.found, { name: search.candidate.name })}
                    </p>
                    {search.candidate.detail ? (
                      <p className="text-fg-muted text-xs">{search.candidate.detail}</p>
                    ) : null}
                    <NearestNote
                      candidate={search.candidate}
                      sites={refSites}
                      locale={locale}
                      template={s.nearestSite}
                    />
                    <p className="text-fg-muted mt-1 text-xs">
                      {editing ? s.foundHintEdit : s.foundHint}
                    </p>
                    {editing ? (
                      <Button
                        type="button"
                        variant="secondary"
                        size="sm"
                        className="mt-2 mr-2"
                        onClick={() => manualPlace(formatLatLon(search.candidate))}
                      >
                        {t.pick.use}
                      </Button>
                    ) : null}
                    <Button
                      type="button"
                      variant="outline"
                      size="sm"
                      className="mt-2"
                      onClick={rejectHit}
                    >
                      {s.notThis}
                    </Button>
                  </div>
                ) : null}
                {search.status === 'many' ? (
                  <div>
                    <p className="text-fg font-medium">{s.pickTitle}</p>
                    <p className="text-fg-muted text-xs">{s.pickHint}</p>
                    <ul className="mt-2 space-y-1.5">
                      {search.candidates.map((candidate) => (
                        <li key={`${candidate.lat},${candidate.lon},${candidate.name}`}>
                          <button
                            type="button"
                            aria-label={fmt(s.pickItem, {
                              name: [candidate.name, candidate.detail].filter(Boolean).join(', '),
                            })}
                            onClick={() =>
                              propose(
                                candidate,
                                search.candidates.filter((c) => c !== candidate),
                                search.attribution,
                              )
                            }
                            className="border-control-border hover:bg-surface-2 flex min-h-10 w-full flex-col rounded-md border px-3 py-1.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent pointer-coarse:min-h-11"
                          >
                            <span className="text-fg text-sm">{candidate.name}</span>
                            {candidate.detail ? (
                              <span className="text-fg-muted text-xs">{candidate.detail}</span>
                            ) : null}
                            <NearestNote
                              candidate={candidate}
                              sites={refSites}
                              locale={locale}
                              template={s.nearestSite}
                            />
                          </button>
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
                {search.status === 'none' ? <p className="text-fg-muted">{s.none}</p> : null}
                {search.status === 'unavailable' ? (
                  <p className="text-fg-muted">{s.unavailable}</p>
                ) : null}
                {search.status === 'hit' || search.status === 'many' ? (
                  <p className="text-fg-muted mt-2 text-[0.6875rem]">
                    {fmt(s.attribution, { attribution: search.attribution })}
                  </p>
                ) : null}
              </div>
            </div>
          ) : null}

          <Suspense
            fallback={<div className="bg-surface border-border h-56 rounded-lg border sm:h-64" />}
          >
            <SitePointMap
              point={editing && search.status === 'hit' ? search.candidate : point}
              near={near ?? null}
              locale={locale}
              copy={mapCopy}
              onChange={(at) => manualPlace(formatLatLon(at))}
            />
          </Suspense>

          <div>
            <Label htmlFor={`${id}-place`}>{t.fields.place}</Label>
            <div className="flex gap-2">
              <Input
                id={`${id}-place`}
                ref={placeInput}
                inputMode="text"
                autoComplete="off"
                spellCheck={false}
                placeholder={t.fields.placePlaceholder}
                value={draft.place}
                aria-describedby={`${id}-place-help`}
                onChange={(event) => manualPlace(event.target.value)}
              />
              {onPickOnMap ? (
                <Button type="button" variant="outline" className="shrink-0" onClick={onPickOnMap}>
                  <MapPin aria-hidden="true" />
                  {t.pick.action}
                </Button>
              ) : null}
            </div>
            <p id={`${id}-place-help`} className="text-fg-muted mt-1.5 text-xs">
              {!cloud
                ? t.fields.placeHelp
                : editing
                  ? t.fields.placeHelpCloudEdit
                  : t.fields.placeHelpCloud}
            </p>
            <div className="mt-3">
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 text-xs">
                <p className="text-fg font-mono" aria-live="polite">
                  {point
                    ? fmt(t.point.readout, {
                        lat: point.lat.toFixed(6),
                        lon: point.lon.toFixed(6),
                      })
                    : t.point.empty}
                </p>
                {point ? (
                  <Button type="button" variant="ghost" size="sm" onClick={clearPoint}>
                    {t.point.clear}
                  </Button>
                ) : null}
              </div>
            </div>
          </div>

          <div className="@container">
            <SettingToggle
              value={draft.setting}
              onChange={(value) => set('setting', value)}
              copy={t.fields}
            />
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
            <fieldset className="border-0 p-0" aria-describedby={`${id}-access-type-help`}>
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
              <p id={`${id}-access-type-help`} className="text-fg-muted mt-1.5 text-xs">
                {t.fields.visibilityHelp}
              </p>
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
          {autosave ? (
            <div className="sticky -bottom-6 z-10 -mx-6 -mb-6 flex flex-wrap items-end justify-between gap-2 bg-surface px-6 pt-2 pb-6">
              <AutosaveStatus
                status={autosave.status}
                error={autosave.error}
                copy={t.autosave}
                onRetry={autosave.onRetry}
                onKeepMine={autosave.onKeepMine}
                onUseTheirs={autosave.onUseTheirs}
              />
              <div className="ml-auto flex gap-2">
                {autosave.onDiscard ? (
                  <Button type="button" variant="ghost" onClick={autosave.onDiscard}>
                    {t.autosave.discard}
                  </Button>
                ) : null}
                <Button type="button" variant="outline" onClick={onClose}>
                  {copy.common.close}
                </Button>
              </div>
            </div>
          ) : (
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={onClose}>
                {t.actions.cancel}
              </Button>
              <Button type="submit" disabled={saving}>
                {saving ? t.actions.saving : t.actions.create}
              </Button>
            </div>
          )}
        </form>
      </DialogContent>
    </Dialog>
  );
}
