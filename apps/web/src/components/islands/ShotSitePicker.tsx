// SPDX-License-Identifier: AGPL-3.0-or-later
// M5 · The site of a shot, from its sheet: a picker over «My sites» and the project's sites that
// adds a new one by name, without leaving the planning; the assigned site with its address and plan
// B. Project sites use the link API (`PUT/DELETE locations/{id}/shots/{code}`), «My sites» the
// shot's place (`PUT shots/{code}/place`), and the state shown is always re-read from the server.
// The page's sun and weather cards were computed for the old site, so a change offers a reload
// instead of reloading under the reader.
import { Bookmark, GitBranch, MapPin, X } from 'lucide-react';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { centroidOf } from '../../lib/geocode.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import {
  lacksAddress,
  leftProjectText,
  newPlaceBody,
  type PlaceOption,
  pickBody,
  pickerList,
  type Role,
  undoRefusedText,
} from '../../lib/places.ts';
import { orderedLinks, type ShotSites, sitesOfShot, undoOf } from '../../lib/shotSites.ts';
import { staleFrom } from '../../lib/stale.ts';
import type {
  DroppedSite,
  Place,
  ShotPlaceBody,
  ShotsUndo,
  SiteLocation,
} from '../../lib/types.ts';
import PlaceCombobox from '../places/PlaceCombobox.tsx';
import { SettingIcon } from '../places/SettingToggle.tsx';
import { Button } from '../ui/button.tsx';
import { SectionHeading } from '../ui/SectionHeading.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import SiteAutosaveDialog from './SiteAutosaveDialog.tsx';

export type ShotSitePickerCopy = Pick<
  Messages,
  'shotSites' | 'sitesEdit' | 'places' | 'common' | 'errors'
>;

interface Props {
  slug: string;
  code: string;
  canEdit: boolean;
  /** Others see this project too: what a place of mine says about itself reaches them. */
  shared?: boolean;
  copy: ShotSitePickerCopy;
  locale: Locale;
  cloud?: { workspaceId: string } | null;
  /** Tells the sheet where the shot is (its time zone dates a reality check). */
  onSites?: (sites: ShotSites) => void;
}

/** What the person is doing besides looking: choosing another site, or a plan B. */
type Mode = 'view' | 'change' | 'planB';

const sheetHref = (slug: string, site: SiteLocation) =>
  `/p/${encodeURIComponent(slug)}/sitios/${encodeURIComponent(site.slug)}`;

const siteLink =
  'hover:underline focus-visible:outline-2 focus-visible:outline-accent break-words pointer-coarse:inline-flex pointer-coarse:min-h-11 pointer-coarse:items-center';

const tag =
  'inline-flex items-center gap-1.5 rounded-sm bg-surface-2 px-2 py-0.5 text-xs text-fg-muted';

/** The shot's site as a row: icon, name (to its sheet), indoors or outdoors, «In My sites». */
export function AssignedSite({
  slug,
  site,
  copy,
  children,
}: {
  slug: string;
  site: SiteLocation;
  copy: Pick<ShotSitePickerCopy, 'shotSites' | 'sitesEdit'>;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex items-center gap-3">
      <span className="flex size-11 shrink-0 items-center justify-center rounded-md bg-surface-2">
        <SettingIcon setting={site.setting} className="size-5" />
      </span>
      <div className="min-w-0 flex-1">
        <a
          className={`font-medium ${siteLink}`}
          href={sheetHref(slug, site)}
          aria-label={fmt(copy.shotSites.open, { name: site.name })}
        >
          {site.name}
        </a>
        {site.setting || site.place_linked ? (
          <div className="mt-1 flex flex-wrap gap-2">
            {site.setting ? (
              <span className={tag}>
                <SettingIcon setting={site.setting} className="size-3.5" />
                {copy.sitesEdit.fields[site.setting]}
              </span>
            ) : null}
            {site.place_linked ? (
              <span className={tag}>
                <Bookmark className="size-3.5 shrink-0" aria-hidden="true" />
                {copy.shotSites.inMine}
              </span>
            ) : null}
          </div>
        ) : null}
      </div>
      {children}
    </div>
  );
}

export default function ShotSitePicker({
  slug,
  code,
  canEdit,
  shared = false,
  copy,
  locale,
  cloud,
  onSites,
}: Props) {
  const t = copy.shotSites;
  const [locations, setLocations] = useState<SiteLocation[] | null>(null);
  const [places, setPlaces] = useState<Place[]>([]);
  const [placesFailed, setPlacesFailed] = useState(false);
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'warn' | 'error'; text: string } | null>(
    null,
  );
  const [changed, setChanged] = useState(false);
  const [mode, setMode] = useState<Mode>('view');
  /** The site whose address is being written, as it was read when the dialog opened. */
  const [addressOf, setAddressOf] = useState<SiteLocation | null>(null);
  /** How the last change is undone: what the shot had, and what it has now. */
  const [undo, setUndo] = useState<{ back: ShotsUndo; message: string } | null>(null);
  /** Where the focus goes once the screen has caught up with a change. */
  const [focus, setFocus] = useState<'change' | 'planB' | 'heading' | null>(null);
  const changeButton = useRef<HTMLButtonElement>(null);
  const planBButton = useRef<HTMLButtonElement>(null);
  const section = useRef<HTMLElement>(null);

  const load = useCallback(async () => {
    try {
      const fresh = await browserApi().locations(slug);
      setLocations(fresh);
      setLoadFailed(false);
      return fresh;
    } catch {
      setLoadFailed(true);
      return null;
    }
  }, [slug]);

  const loadPlaces = useCallback(async () => {
    if (!canEdit) return;
    try {
      setPlaces(await browserApi().places());
      setPlacesFailed(false);
    } catch {
      setPlacesFailed(true);
    }
  }, [canEdit]);

  useEffect(() => {
    void load();
    void loadPlaces();
  }, [load, loadPlaces]);

  const current: ShotSites = locations
    ? sitesOfShot(locations, code)
    : { primary: null, alternatives: [] };

  useEffect(() => {
    if (locations) onSites?.(sitesOfShot(locations, code));
  }, [locations, code, onSites]);

  useLayoutEffect(() => {
    if (!focus || busy) return;
    if (focus === 'change') changeButton.current?.focus();
    else if (focus === 'planB') planBButton.current?.focus();
    else section.current?.focus();
    setFocus(null);
  }, [focus, busy]);

  const dismiss = useCallback(() => setUndo(null), []);

  const failure = (error: unknown) => {
    if (staleFrom(error)) return copy.errors.conflict;
    return error instanceof ApiError ? (copy.errors[error.kind] ?? t.failed) : t.failed;
  };

  /** Offers the way back, saying so when a site left the project too. */
  const offerUndo = (
    back: ShotsUndo | null,
    dropped: DroppedSite[] | undefined,
    done = t.saved,
  ) => {
    const left = leftProjectText(locale, copy.places, dropped);
    if (back) setUndo({ back, message: left ? `${done} ${left}` : done });
  };

  /** One change; the lists are re-read either way, so what shows is what the server has. What the
   * action answers is something the person must read. */
  async function run(
    action: (api: ReturnType<typeof browserApi>) => Promise<unknown>,
    then?: 'change' | 'planB' | 'heading',
    done = t.saved,
    refused?: (error: unknown) => string | null,
  ) {
    setBusy(true);
    setMessage(null);
    setUndo(null);
    let failed: string | null = null;
    let warning: unknown;
    try {
      warning = await action(browserApi());
    } catch (error) {
      failed = refused?.(error) ?? failure(error);
    }
    await Promise.all([load(), loadPlaces()]);
    setBusy(false);
    if (failed) {
      setMessage({ tone: 'error', text: failed });
      return;
    }
    setMessage(
      typeof warning === 'string' ? { tone: 'warn', text: warning } : { tone: 'ok', text: done },
    );
    setChanged(true);
    setMode('view');
    if (then) setFocus(then);
  }

  /** Puts a site on the shot. The answer says what it had; empty means nothing changed. */
  const use = (body: ShotPlaceBody) =>
    void run(
      async (api) => {
        const out = await api.putShotsPlace(slug, { ...body, codes: [code] });
        offerUndo(undoOf(out), out.dropped_sites);
      },
      body.role === 'primary' ? 'change' : 'planB',
    );

  const remove = (siteId: string) =>
    void run(
      async (api) => {
        // Only the project document keeps the order of a shot's sites.
        const links = async () => {
          const doc = await api.project(slug);
          const shot = doc.shots.find((s) => s.code === code);
          return orderedLinks(code, shot?.locations ?? [], locations ?? []);
        };
        const before = await links().catch(() => null);
        const out = await api.unlinkShot(slug, siteId, code);
        const after = before ? await links().catch(() => null) : null;
        if (before && after)
          offerUndo({ items: [before], expected: [after] }, out.dropped_sites, t.removed);
      },
      'heading',
      t.removed,
    );

  const revert = () => {
    if (!undo) return;
    void run(
      async (api) => {
        const out = await api.setShotLocations(slug, undo.back);
        return out.kept.length > 0 ? t.undoKept : undefined;
      },
      'heading',
      t.undone,
      (error) => undoRefusedText(copy.places, error),
    );
  };

  const pick = (role: Role) => (option: PlaceOption) => use(pickBody(role, option));
  const add = (role: Role) => (name: string, setting: 'interior' | 'exterior') =>
    use(newPlaceBody(role, name, setting));
  const cancel = (back: 'change' | 'planB') => () => {
    setMode('view');
    setFocus(back);
  };

  const combobox = (role: Role, onCancel?: () => void) => (
    <PlaceCombobox
      key={role}
      label={role === 'primary' ? t.search : t.addAlternative}
      role={role}
      listFor={(query) => pickerList(places, locations ?? [], current, role, query)}
      busy={busy}
      placesFailed={placesFailed}
      onRetry={() => void loadPlaces()}
      onPick={pick(role)}
      onAdd={add(role)}
      onCancel={onCancel}
      autoFocus={onCancel !== undefined}
      shared={shared}
      locale={locale}
      copy={{ shotSites: t, settings: copy.sitesEdit.fields }}
    />
  );

  const { primary, alternatives } = current;

  return (
    <section
      ref={section}
      tabIndex={-1}
      className="@container rounded-lg border border-border bg-surface p-4 outline-none"
      aria-label={t.heading}
      aria-busy={busy}
    >
      <div className="flex min-h-8 items-center justify-between gap-2">
        <SectionHeading icon={MapPin}>{t.heading}</SectionHeading>
        {/* Beside the heading: the floating list opens under the field and must not cover it. */}
        {mode === 'planB' || (mode === 'change' && current.primary) ? (
          <Button variant="ghost" size="sm" onClick={cancel(mode === 'planB' ? 'planB' : 'change')}>
            {t.cancel}
          </Button>
        ) : null}
      </div>

      {locations === null && !loadFailed ? (
        <p role="status" className="mt-2 text-sm text-fg-muted">
          {t.loading}
        </p>
      ) : locations === null ? (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <p role="alert" className="text-sm text-warn">
            {t.loadFailed}
          </p>
          <Button variant="outline" size="sm" onClick={() => void load()}>
            {t.retry}
          </Button>
        </div>
      ) : (
        <div className="mt-3 flex flex-col gap-3">
          {primary && mode !== 'change' ? (
            <AssignedSite slug={slug} site={primary} copy={copy}>
              {canEdit ? (
                <Button
                  ref={changeButton}
                  variant="secondary"
                  disabled={busy}
                  onClick={() => setMode('change')}
                >
                  {t.change}
                </Button>
              ) : null}
            </AssignedSite>
          ) : !canEdit ? (
            <p className="text-sm text-fg-muted">{t.noneAssigned}</p>
          ) : (
            combobox('primary', primary ? cancel('change') : undefined)
          )}

          {alternatives.length > 0 ? (
            <div>
              <h3 className="label-mono pb-1.5">{t.alternatives}</h3>
              <ul className="flex flex-wrap gap-2">
                {alternatives.map((site) => (
                  <li
                    key={site.id}
                    className="inline-flex min-h-8 items-center gap-1.5 rounded-md border border-border bg-surface-2 py-0.5 pr-0.5 pl-2.5 text-sm"
                  >
                    <SettingIcon setting={site.setting} className="size-3.5 text-fg-muted" />
                    <a
                      className={siteLink}
                      href={sheetHref(slug, site)}
                      aria-label={fmt(t.open, { name: site.name })}
                    >
                      {site.name}
                    </a>
                    {canEdit ? (
                      <Button
                        variant="ghost"
                        size="icon"
                        className="size-7 pointer-coarse:size-11"
                        disabled={busy}
                        aria-label={fmt(t.removeLabel, { name: site.name })}
                        onClick={() => remove(site.id)}
                      >
                        <X aria-hidden="true" />
                      </Button>
                    ) : (
                      <span className="w-1.5" />
                    )}
                  </li>
                ))}
              </ul>
            </div>
          ) : null}

          {canEdit && mode === 'planB' ? combobox('alternative', cancel('planB')) : null}

          {canEdit && mode === 'view' && (primary || alternatives.length > 0) ? (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-border pt-2">
              {primary && lacksAddress(primary) ? (
                <Button
                  variant="ghost"
                  size="sm"
                  className="-ml-2 px-2 text-fg"
                  disabled={busy}
                  onClick={() => setAddressOf(primary)}
                >
                  <MapPin aria-hidden="true" />
                  {t.addAddress}
                </Button>
              ) : null}
              <Button
                ref={planBButton}
                variant="ghost"
                size="sm"
                className="px-2 text-fg"
                disabled={busy}
                onClick={() => setMode('planB')}
              >
                <GitBranch aria-hidden="true" />
                {t.addAlternative}
              </Button>
              {primary ? (
                <Button
                  variant="ghost"
                  size="sm"
                  className="ml-auto px-2"
                  disabled={busy}
                  onClick={() => remove(primary.id)}
                >
                  <X aria-hidden="true" />
                  {t.unassign}
                </Button>
              ) : null}
            </div>
          ) : null}
        </div>
      )}

      {/* A reload that failed leaves what was on screen: say it may be out of date. */}
      {loadFailed && locations ? (
        <div className="mt-3 flex flex-wrap items-center gap-3">
          <p role="alert" className="text-sm text-warn">
            {t.loadFailed}
          </p>
          <Button variant="outline" size="sm" onClick={() => void load()}>
            {t.retry}
          </Button>
        </div>
      ) : null}

      {/* A saved change is told to screen readers; the screen itself already shows it. */}
      <p role="status" className="sr-only">
        {message?.tone === 'ok' ? message.text : ''}
      </p>
      {message && message.tone !== 'ok' ? (
        <p
          role="alert"
          className={`mt-3 text-sm ${message.tone === 'warn' ? 'text-warn' : 'text-destructive'}`}
        >
          {message.text}
        </p>
      ) : null}
      {changed ? (
        <Button
          variant="ghost"
          size="sm"
          className="mt-2 -ml-2 h-auto min-h-8 whitespace-normal px-2 py-1 text-left"
          onClick={() => window.location.reload()}
        >
          {primary?.setting === 'interior' ? t.reloadSheet : t.reload}
        </Button>
      ) : null}

      {undo ? (
        <UndoToast
          message={undo.message}
          undoLabel={t.undo}
          closeLabel={copy.common.close}
          busy={busy}
          onUndo={revert}
          onClose={dismiss}
        />
      ) : null}

      {addressOf ? (
        <SiteAutosaveDialog
          key={addressOf.id}
          slug={slug}
          location={addressOf}
          onSaved={(saved) => {
            setLocations((all) => all?.map((l) => (l.id === saved.id ? saved : l)) ?? null);
            setChanged(true);
          }}
          onClose={() => {
            setAddressOf(null);
            void load();
          }}
          locale={locale}
          cloud={cloud}
          near={centroidOf(locations ?? [])}
          sites={locations ?? []}
          copy={copy}
        />
      ) : null}
    </section>
  );
}
