// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · «Editar» on the site sheet: every field of the site. A saved rename changes the slug, so the
// sheet reloads at the new address.
import { Pencil } from 'lucide-react';
import { useState } from 'react';
import type { Locale } from '../../lib/i18n/index.ts';
import { draftFromLocation, type SiteDraft } from '../../lib/siteForm.ts';
import { applyDraft, mineChanges, siteRows } from '../../lib/siteStale.ts';
import type { StaleInfo } from '../../lib/stale.ts';
import type { SiteLocation } from '../../lib/types.ts';
import StaleBanner from '../live/StaleBanner.tsx';
import { useEditingPresence, useLive } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { type SiteFormCopy, SiteFormDialog, saveSite } from './SiteForm.tsx';

export default function SiteEditButton({
  slug,
  location,
  copy,
  locale,
  cloud,
}: {
  slug: string;
  location: SiteLocation;
  copy: SiteFormCopy;
  locale: Locale;
  cloud?: { workspaceId: string } | null;
}) {
  const [open, setOpen] = useState(false);
  const [draft, setDraft] = useState<SiteDraft>(() => draftFromLocation(location));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [stale, setStale] = useState<{ info: StaleInfo; since: number } | null>(null);
  const { client, live } = useLive(slug);
  // The form is open: the others see who is in this sheet, and the pill does not reload under it.
  useEditingPresence(slug, open ? { kind: 'site', id: location.id } : null);

  /** Saves `from` (the form, or the form after choosing field by field) against `over` (the site as it is). */
  async function submit(
    expected?: string | null,
    from: { draft: typeof draft; over: SiteLocation } = { draft, over: location },
  ) {
    setSaving(true);
    setError(null);
    const result = await saveSite(slug, from.draft, from.over, copy, expected);
    if (!result.ok) {
      setStale(result.stale ? { info: result.stale.info, since: Date.now() } : null);
      setError(result.stale ? null : result.message);
      setSaving(false);
      return;
    }
    // The slug follows the name: land on the sheet's new address.
    window.location.assign(
      `/p/${encodeURIComponent(slug)}/sitios/${encodeURIComponent(result.location.slug)}`,
    );
  }

  const siteLabels: Record<string, string> = Object.fromEntries(
    Object.entries(copy.sitesEdit.fields).map(([key, label]) => [key, String(label)]),
  );
  // the 409 carries the stored row (its columns); keep what the sheet already knows beneath it
  const current = stale ? ({ ...location, ...stale.info.current } as SiteLocation) : null;
  const rows = current ? siteRows(location, draft, current, siteLabels) : [];

  /** «Aplicar y guardar»: their site as it is now, with your side kept where you chose «Lo mío». */
  function applyChoices(choices: Record<string, 'mine' | 'theirs'>) {
    if (!stale || !current) return;
    const merged = applyDraft(location, draft, current, choices);
    setDraft(merged);
    void submit(stale.info.updatedAt, { draft: merged, over: current });
  }

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={() => {
          setDraft(draftFromLocation(location));
          setError(null);
          setStale(null);
          setOpen(true);
        }}
      >
        <Pencil aria-hidden="true" />
        {copy.sitesEdit.editSite}
      </Button>
      <SiteFormDialog
        open={open}
        location={location}
        draft={draft}
        onDraftChange={setDraft}
        saving={saving}
        error={error}
        onSubmit={() => void submit()}
        notice={
          stale && copy.live ? (
            <StaleBanner
              key={stale.since}
              copy={copy.live.stale}
              who={live.peers.find((p) => p.user === client?.lastChangedBy(['locations'])) ?? null}
              since={stale.since}
              rows={rows}
              unsaved={Object.keys(mineChanges(location, draft)).map((k) => siteLabels[k] ?? k)}
              avatarLabel=""
              busy={saving}
              onApply={applyChoices}
              onOverwrite={() => void submit(stale.info.updatedAt)}
              onDiscard={() => window.location.reload()}
            />
          ) : null
        }
        onClose={() => setOpen(false)}
        locale={locale}
        cloud={cloud}
        copy={copy}
      />
    </>
  );
}
