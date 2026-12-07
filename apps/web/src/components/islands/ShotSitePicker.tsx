// SPDX-License-Identifier: AGPL-3.0-or-later
// M5 · The site of a shot, from its sheet: the primary site and the plan B places, chosen among the
// project's sites, plus «Nuevo sitio» (the same dialog as the site screens) to make one and link it
// in the same step. Every change is the link API of the site sheet (`PUT/DELETE locations/{id}/shots/{code}`)
// and the state shown is always re-read from the server. The page's sun and weather cards were
// computed for the old site, so a change offers a reload instead of reloading under the reader.
import { MapPin, Plus, X } from 'lucide-react';
import { useCallback, useEffect, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { centroidOf } from '../../lib/geocode.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import {
  addAlternativeOps,
  alternativeChoices,
  type LinkOp,
  removeOps,
  type ShotSites,
  setPrimaryOps,
  sitesOfShot,
} from '../../lib/shotSites.ts';
import { emptyDraft, type SiteDraft } from '../../lib/siteForm.ts';
import type { SiteLocation } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Label, Select } from '../ui/input.tsx';
import { SectionHeading } from '../ui/SectionHeading.tsx';
import { SiteFormDialog, saveSite } from './SiteForm.tsx';

export type ShotSitePickerCopy = Pick<Messages, 'shotSites' | 'sitesEdit' | 'common' | 'errors'>;

type Target = 'primary' | 'alternative';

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
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [changed, setChanged] = useState(false);
  const [dialog, setDialog] = useState<Target | null>(null);
  const [draft, setDraft] = useState<SiteDraft>(emptyDraft);
  const [saving, setSaving] = useState(false);
  const [dialogError, setDialogError] = useState<string | null>(null);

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

  useEffect(() => {
    void load();
  }, [load]);

  const current: ShotSites = locations
    ? sitesOfShot(locations, code)
    : { primary: null, alternatives: [] };

  useEffect(() => {
    if (locations) onSites?.(sitesOfShot(locations, code));
  }, [locations, code, onSites]);

  const failure = (error: unknown) =>
    error instanceof ApiError ? (copy.errors[error.kind] ?? t.failed) : t.failed;

  /** Runs the link calls in order; the list is re-read either way, so what shows is what the server has. */
  async function run(ops: LinkOp[]): Promise<boolean> {
    if (ops.length === 0) return true;
    setBusy(true);
    setMessage(null);
    let ok = true;
    try {
      const api = browserApi();
      for (const op of ops) {
        if (op.op === 'link') await api.linkShot(slug, op.siteId, code, op.role);
        else await api.unlinkShot(slug, op.siteId, code);
      }
      setMessage({ tone: 'ok', text: t.saved });
      setChanged(true);
    } catch (error) {
      ok = false;
      setMessage({ tone: 'error', text: failure(error) });
    } finally {
      await load();
      setBusy(false);
    }
    return ok;
  }

  async function createAndLink() {
    if (!dialog) return;
    setSaving(true);
    setDialogError(null);
    const result = await saveSite(slug, draft, null, copy);
    if (!result.ok) {
      setDialogError(result.message);
      setSaving(false);
      return;
    }
    const ops =
      dialog === 'primary'
        ? setPrimaryOps(current, result.location.id)
        : addAlternativeOps(current, result.location.id);
    setDialog(null);
    setSaving(false);
    await run(ops);
  }

  const openDialog = (target: Target) => {
    setDraft(emptyDraft());
    setDialogError(null);
    setDialog(target);
  };

  const sites = locations ?? [];
  const choices = alternativeChoices(sites, current);
  const sheet = (site: SiteLocation) =>
    `/p/${encodeURIComponent(slug)}/sitios/${encodeURIComponent(site.slug)}`;

  return (
    <section
      className="rounded-lg border border-border bg-surface p-4"
      aria-label={t.heading}
      aria-busy={busy}
    >
      <SectionHeading icon={MapPin}>{t.heading}</SectionHeading>

      {locations === null && !loadFailed ? (
        <p role="status" className="mt-2 text-sm text-fg-muted">
          {t.loading}
        </p>
      ) : loadFailed && locations === null ? (
        <div className="mt-2 flex flex-wrap items-center gap-3">
          <p role="alert" className="text-sm text-warn">
            {t.loadFailed}
          </p>
          <Button variant="outline" size="sm" onClick={() => void load()}>
            {t.retry}
          </Button>
        </div>
      ) : !canEdit ? (
        <dl className="mt-3 grid grid-cols-[7rem_1fr] gap-x-4 gap-y-2 text-sm">
          <dt className="label-mono pt-0.5">{t.primary}</dt>
          <dd>
            {current.primary ? (
              <a
                className="text-accent hover:underline focus-visible:outline-2 focus-visible:outline-accent"
                href={sheet(current.primary)}
                aria-label={fmt(t.open, { name: current.primary.name })}
              >
                {current.primary.name}
              </a>
            ) : (
              t.noneAssigned
            )}
          </dd>
          <dt className="label-mono pt-0.5">{t.alternatives}</dt>
          <dd>
            {current.alternatives.length === 0
              ? t.noAlternatives
              : current.alternatives.map((site, i) => (
                  <span key={site.id}>
                    {i > 0 ? ', ' : ''}
                    <a
                      className="text-accent hover:underline focus-visible:outline-2 focus-visible:outline-accent"
                      href={sheet(site)}
                      aria-label={fmt(t.open, { name: site.name })}
                    >
                      {site.name}
                    </a>
                  </span>
                ))}
          </dd>
        </dl>
      ) : (
        <div className="mt-3 flex flex-col gap-4">
          <div>
            <Label htmlFor="f-site-primary">{t.primary}</Label>
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <Select
                  id="f-site-primary"
                  value={current.primary?.id ?? ''}
                  disabled={busy}
                  onChange={(e) => void run(setPrimaryOps(current, e.target.value))}
                >
                  <option value="">{t.none}</option>
                  {sites.map((site) => (
                    <option key={site.id} value={site.id}>
                      {site.name}
                    </option>
                  ))}
                </Select>
              </div>
              <Button
                variant="secondary"
                disabled={busy}
                aria-label={t.newSitePrimaryLabel}
                onClick={() => openDialog('primary')}
              >
                <Plus aria-hidden="true" />
                {t.newSiteFor}
              </Button>
            </div>
            {sites.length === 0 ? (
              <p className="mt-1.5 text-xs text-fg-muted">{t.noSites}</p>
            ) : null}
          </div>

          <div>
            <Label htmlFor="f-site-alt">{t.alternatives}</Label>
            {current.alternatives.length === 0 ? (
              <p className="mb-2 text-sm text-fg-muted">{t.noAlternatives}</p>
            ) : (
              <ul className="mb-2 flex flex-wrap gap-2">
                {current.alternatives.map((site) => (
                  <li
                    key={site.id}
                    className="inline-flex items-center gap-1 rounded-md border border-border bg-surface-2 py-0.5 pr-0.5 pl-2.5 text-sm"
                  >
                    <a
                      className="hover:underline focus-visible:outline-2 focus-visible:outline-accent"
                      href={sheet(site)}
                      aria-label={fmt(t.open, { name: site.name })}
                    >
                      {site.name}
                    </a>
                    <Button
                      variant="ghost"
                      size="icon"
                      className="size-7"
                      disabled={busy}
                      aria-label={fmt(t.removeLabel, { name: site.name })}
                      onClick={() => void run(removeOps(site.id))}
                    >
                      <X aria-hidden="true" />
                    </Button>
                  </li>
                ))}
              </ul>
            )}
            <div className="flex items-center gap-2">
              <div className="min-w-0 flex-1">
                <Select
                  id="f-site-alt"
                  aria-label={t.addAlternative}
                  value=""
                  disabled={busy || choices.length === 0}
                  onChange={(e) => void run(addAlternativeOps(current, e.target.value))}
                >
                  <option value="">{t.pick}</option>
                  {choices.map((site) => (
                    <option key={site.id} value={site.id}>
                      {site.name}
                    </option>
                  ))}
                </Select>
              </div>
              <Button
                variant="secondary"
                disabled={busy}
                aria-label={t.newSiteAlternativeLabel}
                onClick={() => openDialog('alternative')}
              >
                <Plus aria-hidden="true" />
                {t.newSiteFor}
              </Button>
            </div>
          </div>
        </div>
      )}

      <p
        role={message?.tone === 'error' ? 'alert' : 'status'}
        aria-live="polite"
        className={
          message?.tone === 'error'
            ? 'mt-3 min-h-5 text-sm text-destructive'
            : 'mt-3 min-h-5 text-sm text-ok'
        }
      >
        {message?.text}
      </p>
      {changed ? (
        <Button
          variant="ghost"
          size="sm"
          className="-ml-2"
          onClick={() => window.location.reload()}
        >
          {t.reload}
        </Button>
      ) : null}

      <SiteFormDialog
        open={dialog !== null}
        location={null}
        draft={draft}
        onDraftChange={setDraft}
        saving={saving}
        error={dialogError}
        onSubmit={() => void createAndLink()}
        onClose={() => setDialog(null)}
        locale={locale}
        cloud={cloud}
        near={centroidOf(locations ?? [])}
        sites={locations ?? []}
        copy={copy}
      />
    </section>
  );
}
