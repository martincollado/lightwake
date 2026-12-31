// SPDX-License-Identifier: AGPL-3.0-or-later
// Editing a project's site: the same dialog as creating one, without a Save button. Every field
// saves itself (lib/useAutosave.ts); closing saves what is still waiting, and stays open if it
// cannot, so nothing typed is lost without saying so.
import { useCallback, useEffect, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import type { SitePoint } from '../../lib/geocode.ts';
import type { Locale } from '../../lib/i18n/index.ts';
import type { LatLon } from '../../lib/mapGeo.ts';
import {
  bodyFromDraft,
  diffBody,
  draftFromLocation,
  isShortMapsLink,
  type SiteDraft,
} from '../../lib/siteForm.ts';
import type { SiteLocation, SiteWrite } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import { useEditingPresence } from '../live/useLive.ts';
import { type SiteFormCopy, SiteFormDialog } from './SiteForm.tsx';

/** The fields that are chosen, not typed: they save at once. */
const CHOICES = new Set<keyof SiteDraft>(['setting', 'public']);

interface Props {
  slug: string;
  location: SiteLocation;
  copy: SiteFormCopy;
  locale: Locale;
  cloud?: { workspaceId: string } | null;
  near?: LatLon | null;
  sites?: readonly SitePoint[];
  /** Kept mounted but out of sight (the big map is picking a point). */
  hidden?: boolean;
  /** A point picked on the big map. */
  picked?: { place: string } | null;
  onPickOnMap?: (place: string) => void;
  onSaved: (row: SiteLocation) => void;
  onClose: () => void;
}

export default function SiteAutosaveDialog({
  slug,
  location,
  copy,
  locale,
  cloud,
  near,
  sites,
  hidden = false,
  picked,
  onPickOnMap,
  onSaved,
  onClose,
}: Props) {
  const t = copy.sitesEdit;
  const auto = useAutosave<SiteDraft, SiteLocation, Partial<SiteWrite>>({
    row: location,
    draftOf: (row) => draftFromLocation(row),
    patchOf: (field, draft, row) => {
      const parsed = bodyFromDraft({ ...draftFromLocation(row), [field]: draft[field] });
      if (parsed.ok) return { ok: true, patch: diffBody(row, parsed.body) };
      const code = parsed.errors[0] ?? 'saveFailed';
      return {
        ok: false,
        message:
          code === 'place' && isShortMapsLink(draft.place) ? t.errors.shortLink : t.errors[code],
      };
    },
    revisionOf: (row) => row.updated_at,
    save: (patch) => browserApi().updateLocation(slug, location.id, patch),
    reload: () => browserApi().location(slug, location.id),
    describe: (error) => {
      if (!(error instanceof ApiError)) return t.errors.saveFailed;
      if (error.status === 409) return t.errors.nameTaken;
      return copy.errors[error.kind] ?? t.errors.saveFailed;
    },
    onSaved,
  });
  const { controller, draft } = auto;
  /** Closing failed to save: a second way out that says it gives the change up. */
  const [unsaved, setUnsaved] = useState(false);
  useEditingPresence(slug, hidden ? null : { kind: 'site', id: location.id });

  useEffect(() => {
    if (picked) controller.set('place', picked.place, true);
  }, [picked, controller]);

  const change = (next: SiteDraft) => {
    setUnsaved(false);
    for (const key of Object.keys(next) as (keyof SiteDraft)[]) {
      if (next[key] !== controller.snapshot().draft[key]) {
        controller.set(key, next[key], CHOICES.has(key));
      }
    }
  };

  const close = useCallback(async () => {
    if (await controller.flush()) onClose();
    else setUnsaved(true);
  }, [controller, onClose]);

  return (
    <SiteFormDialog
      open={!hidden}
      location={location}
      draft={draft}
      onDraftChange={change}
      saving={auto.status === 'saving'}
      error={Object.values(auto.invalid)[0] ?? null}
      onSubmit={() => void controller.flush()}
      onClose={() => void close()}
      onPickOnMap={onPickOnMap ? () => onPickOnMap(draft.place) : undefined}
      autosave={{
        status: auto.status,
        error: auto.error,
        onBlur: () => void controller.flush(),
        onRetry: () => void controller.retry(),
        onKeepMine: () => void controller.keepMine(),
        onUseTheirs: () => void controller.takeTheirs(),
        onDiscard: unsaved ? onClose : undefined,
      }}
      locale={locale}
      cloud={cloud}
      near={near}
      sites={sites}
      copy={copy}
    />
  );
}
