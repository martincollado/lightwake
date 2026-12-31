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
  newPlaceOps,
  type PlaceOption,
  pickerList,
  pickOps,
  type Role,
} from '../../lib/places.ts';
import { type LinkOp, removeOps, type ShotSites, sitesOfShot } from '../../lib/shotSites.ts';
import { draftFromLocation, emptyDraft, type SiteDraft } from '../../lib/siteForm.ts';
import type { Place, SiteLocation } from '../../lib/types.ts';
import { useEditingPresence } from '../live/useLive.ts';
import PlaceCombobox from '../places/PlaceCombobox.tsx';
import { SettingIcon } from '../places/SettingToggle.tsx';
import { Button } from '../ui/button.tsx';
import { SectionHeading } from '../ui/SectionHeading.tsx';
import { SiteFormDialog, saveSite } from './SiteForm.tsx';

export type ShotSitePickerCopy = Pick<Messages, 'shotSites' | 'sitesEdit' | 'common' | 'errors'>;

interface Props {
  slug: string;
  code: string;
  canEdit: boolean;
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

const siteLink = 'hover:underline focus-visible:outline-2 focus-visible:outline-accent break-words';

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
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [changed, setChanged] = useState(false);
  const [mode, setMode] = useState<Mode>('view');
  /** The site whose address is being written, as it was read when the dialog opened. */
  const [addressOf, setAddressOf] = useState<SiteLocation | null>(null);
  const [draft, setDraft] = useState<SiteDraft>(emptyDraft);
  const [saving, setSaving] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);
  /** Where the focus goes once the screen has caught up with a change. */
  const [focus, setFocus] = useState<'change' | 'planB' | 'heading' | null>(null);
  const changeButton = useRef<HTMLButtonElement>(null);
  const planBButton = useRef<HTMLButtonElement>(null);
  const section = useRef<HTMLElement>(null);
  useEditingPresence(slug, addressOf ? { kind: 'site', id: addressOf.id } : null);

  const load = useCallback(async () => {
    try {
      const fresh = await browserApi().locations(slug);
      setLocations(fresh);
      setLoadFailed(false);
    } catch {
      setLoadFailed(true);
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

  const failure = (error: unknown, op: LinkOp) => {
    if (!(error instanceof ApiError)) return t.failed;
    if (error.status === 409 && op.op === 'place' && op.body.new) return t.nameTaken;
    return copy.errors[error.kind] ?? t.failed;
  };

  /** Runs the calls in order; the lists are re-read either way, so what shows is what the server has. */
  async function run(ops: LinkOp[], then?: 'change' | 'planB' | 'heading') {
    setBusy(true);
    setMessage(null);
    let failed: string | null = null;
    const api = browserApi();
    for (const op of ops) {
      try {
        if (op.op === 'place') await api.putShotPlace(slug, code, op.body);
        else if (op.op === 'link') await api.linkShot(slug, op.siteId, code, op.role);
        else await api.unlinkShot(slug, op.siteId, code);
      } catch (error) {
        failed = failure(error, op);
        break;
      }
    }
    await Promise.all([load(), loadPlaces()]);
    setBusy(false);
    if (failed) {
      setMessage({ tone: 'error', text: failed });
      return;
    }
    if (ops.length > 0) {
      setMessage({ tone: 'ok', text: t.saved });
      setChanged(true);
    }
    setMode('view');
    if (then) setFocus(then);
  }

  const pick = (role: Role) => (option: PlaceOption) =>
    void run(pickOps(current, role, option), role === 'primary' ? 'change' : 'planB');
  const add = (role: Role) => (name: string, setting: 'interior' | 'exterior') =>
    void run(newPlaceOps(role, name, setting), role === 'primary' ? 'change' : 'planB');
  const cancel = (back: 'change' | 'planB') => () => {
    setMode('view');
    setFocus(back);
  };

  async function saveAddress() {
    if (!addressOf) return;
    setSaving(true);
    setDialogError(null);
    const result = await saveSite(slug, draft, addressOf, copy);
    setSaving(false);
    if (!result.ok) {
      setDialogError(result.message);
      return;
    }
    setAddressOf(null);
    setMessage({ tone: 'ok', text: t.saved });
    setChanged(true);
    await load();
  }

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
      <SectionHeading icon={MapPin}>{t.heading}</SectionHeading>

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
            <div className="flex flex-col gap-2">
              {combobox('primary', primary ? cancel('change') : undefined)}
              {primary ? (
                <Button variant="ghost" size="sm" className="self-start" onClick={cancel('change')}>
                  {t.cancel}
                </Button>
              ) : null}
            </div>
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
                        className="size-7"
                        disabled={busy}
                        aria-label={fmt(t.removeLabel, { name: site.name })}
                        onClick={() => void run(removeOps(site.id), 'heading')}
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

          {canEdit && mode === 'planB' ? (
            <div className="flex flex-col gap-2">
              {combobox('alternative', cancel('planB'))}
              <Button variant="ghost" size="sm" className="self-start" onClick={cancel('planB')}>
                {t.cancel}
              </Button>
            </div>
          ) : null}

          {canEdit && mode === 'view' && (primary || alternatives.length > 0) ? (
            <div className="flex flex-wrap items-center gap-x-2 gap-y-1 border-t border-border pt-2">
              {primary && lacksAddress(primary) ? (
                <Button
                  variant="ghost"
                  size="sm"
                  className="-ml-2 px-2 text-fg"
                  disabled={busy}
                  onClick={() => {
                    setDraft(draftFromLocation(primary));
                    setDialogError(null);
                    setAddressOf(primary);
                  }}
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
                  onClick={() => void run(removeOps(primary.id), 'heading')}
                >
                  <X aria-hidden="true" />
                  {t.unassign}
                </Button>
              ) : null}
            </div>
          ) : null}
        </div>
      )}

      {/* A saved change is told to screen readers; the screen itself already shows it. */}
      <p role="status" className="sr-only">
        {message?.tone === 'ok' ? message.text : ''}
      </p>
      {message?.tone === 'error' ? (
        <p role="alert" className="mt-3 text-sm text-destructive">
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

      <SiteFormDialog
        open={addressOf !== null}
        location={addressOf}
        draft={draft}
        onDraftChange={setDraft}
        saving={saving}
        error={dialogError}
        onSubmit={() => void saveAddress()}
        onClose={() => setAddressOf(null)}
        locale={locale}
        cloud={cloud}
        near={centroidOf(locations ?? [])}
        sites={locations ?? []}
        copy={copy}
      />
    </section>
  );
}
