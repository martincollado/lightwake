// SPDX-License-Identifier: AGPL-3.0-or-later
// Editing a place of «My sites»: each field saves itself (lib/useAutosave.ts). Closing saves what
// is waiting, and stays open if it cannot.
import { useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { draftFromPlace, type PlaceDraft, placeBody } from '../../lib/places.ts';
import type { Place, PlaceWrite } from '../../lib/types.ts';
import { useAutosave } from '../../lib/useAutosave.ts';
import AutosaveStatus from '../ui/AutosaveStatus.tsx';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogTitle } from '../ui/dialog.tsx';
import PlaceFields from './PlaceFields.tsx';

export default function PlaceEditDialog({
  place,
  copy,
  onSaved,
  onClose,
}: {
  place: Place;
  copy: Pick<Messages, 'places' | 'sitesEdit' | 'common' | 'errors'>;
  onSaved: (place: Place) => void;
  onClose: () => void;
}) {
  const t = copy.places;
  const auto = useAutosave<PlaceDraft, Place, Partial<PlaceWrite>>({
    row: place,
    draftOf: draftFromPlace,
    patchOf: (field, draft, row) => {
      // A time zone cannot be cleared.
      if (field === 'timezone' && !draft.timezone.trim()) {
        return { ok: false, message: copy.sitesEdit.errors.timezone };
      }
      const parsed = placeBody({ ...draftFromPlace(row), [field]: draft[field] }, row);
      return parsed.ok
        ? { ok: true, patch: parsed.body }
        : { ok: false, message: copy.sitesEdit.errors[parsed.error] };
    },
    revisionOf: (row) => row.updated_at,
    save: (patch) => browserApi().updatePlace(place.id, patch),
    reload: async () => {
      const found = (await browserApi().places()).find((p) => p.id === place.id);
      if (!found) throw new ApiError({ status: 404, title: 'not found' });
      return found;
    },
    describe: (error) => {
      if (!(error instanceof ApiError)) return t.saveFailed;
      if (error.status === 409) return t.nameTaken;
      return copy.errors[error.kind] ?? t.saveFailed;
    },
    onSaved,
  });
  const { controller } = auto;
  /** Closing could not save: a second way out that says it gives the change up. */
  const [unsaved, setUnsaved] = useState(false);
  const close = async () => {
    if (await controller.flush()) onClose();
    else setUnsaved(true);
  };

  return (
    <Dialog open onOpenChange={(next) => (next ? undefined : void close())}>
      <DialogContent
        closeLabel={copy.common.close}
        aria-describedby={undefined}
        className="@container max-h-[90dvh] scroll-pb-32 overflow-y-auto"
      >
        <DialogTitle>{fmt(t.form.editTitle, { name: place.name })}</DialogTitle>
        <form
          className="mt-4 space-y-4"
          noValidate
          onBlur={() => void controller.flush()}
          onSubmit={(event) => {
            event.preventDefault();
            void controller.flush();
          }}
        >
          <PlaceFields
            draft={auto.draft}
            onChange={(key, value) => {
              setUnsaved(false);
              controller.set(key, value, key === 'setting');
            }}
            copy={copy}
          />
          <p role="alert" className="text-sm text-destructive">
            {Object.values(auto.invalid)[0]}
          </p>
          {/* Stays in sight: the status and its «Retry» belong to whichever field is being typed. */}
          <div className="sticky -bottom-6 z-10 -mx-6 -mb-6 flex flex-wrap items-end justify-between gap-2 bg-surface px-6 pt-2 pb-6">
            <AutosaveStatus
              status={auto.status}
              error={auto.error}
              copy={copy.sitesEdit.autosave}
              onRetry={() => void controller.retry()}
              onKeepMine={() => void controller.keepMine()}
              onUseTheirs={() => void controller.takeTheirs()}
            />
            <div className="ml-auto flex gap-2">
              {unsaved ? (
                <Button type="button" variant="ghost" onClick={onClose}>
                  {copy.sitesEdit.autosave.discard}
                </Button>
              ) : null}
              <Button type="button" variant="outline" onClick={() => void close()}>
                {copy.common.close}
              </Button>
            </div>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
