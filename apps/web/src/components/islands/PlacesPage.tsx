// SPDX-License-Identifier: AGPL-3.0-or-later
// «My sites» (/mis-sitios): the person's own places, with the filter, the search, and adding,
// editing and deleting them. There is no sharing here: a place reaches a project only when it is
// put on one of its shots.
import { Lock, Plus, Search } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { ApiError, browserApi } from '../../lib/api.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import {
  draftFromPlace,
  emptyPlaceDraft,
  filterPlaces,
  type PlaceDraft,
  placeBody,
  type SettingFilter,
} from '../../lib/places.ts';
import { guarded, staleFrom } from '../../lib/stale.ts';
import type { Place } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import PlaceList from '../places/PlaceList.tsx';
import { SettingToggle } from '../places/SettingToggle.tsx';
import { Button } from '../ui/button.tsx';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import { Input, Label, Textarea } from '../ui/input.tsx';

export type PlacesPageCopy = Pick<Messages, 'places' | 'sitesEdit' | 'common' | 'errors'>;

interface Props {
  /** null: the server could not read them. */
  initial: Place[] | null;
  locale: Locale;
  copy: PlacesPageCopy;
}

/** The dialog that is open: adding (`place: null`), editing or deleting. */
type Open = { kind: 'form'; place: Place | null } | { kind: 'delete'; place: Place } | null;

export default function PlacesPage({ initial, locale, copy }: Props) {
  const t = copy.places;
  const id = useId();
  const [places, setPlaces] = useState<Place[] | null>(initial);
  const [loading, setLoading] = useState(false);
  const [filter, setFilter] = useState<SettingFilter>('all');
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState<Open>(null);
  const [draft, setDraft] = useState<PlaceDraft>(emptyPlaceDraft);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState('');
  const [slot, setSlot] = useState<HTMLElement | null>(null);
  const search = useRef<HTMLInputElement>(null);

  // The page's top bar belongs to the server; the «Add» button is drawn into it.
  useEffect(() => setSlot(document.getElementById('places-add-slot')), []);

  async function load() {
    setLoading(true);
    try {
      setPlaces(await browserApi().places());
    } catch {
      // What was on screen stays; with nothing, the error state does.
    }
    setLoading(false);
  }

  const openForm = (place: Place | null) => {
    setDraft(place ? draftFromPlace(place) : emptyPlaceDraft());
    setError(null);
    setOpen({ kind: 'form', place });
  };

  const failure = (caught: unknown, fallback: string) => {
    if (staleFrom(caught)) return copy.errors.conflict;
    if (!(caught instanceof ApiError)) return fallback;
    if (caught.status === 409) return t.nameTaken;
    return copy.errors[caught.kind] ?? fallback;
  };

  async function save() {
    if (open?.kind !== 'form') return;
    const parsed = placeBody(draft, open.place);
    if (!parsed.ok) {
      const errors = copy.sitesEdit.errors;
      setError(errors[parsed.error]);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const api = browserApi();
      if (!open.place) await api.createPlace(parsed.body);
      else if (Object.keys(parsed.body).length > 0) {
        await api.updatePlace(open.place.id, guarded(parsed.body, open.place.updated_at));
      }
      await load();
      setNotice(t.saved);
      setOpen(null);
    } catch (caught) {
      setError(failure(caught, t.saveFailed));
      // Someone else saved it: the list shows it as it is now, and reopening starts from there.
      if (staleFrom(caught)) void load();
    }
    setBusy(false);
  }

  async function remove() {
    if (open?.kind !== 'delete') return;
    setBusy(true);
    setError(null);
    try {
      await browserApi().deletePlace(open.place.id);
      await load();
      setNotice(t.deleted);
      setOpen(null);
      setTimeout(() => search.current?.focus(), 0);
    } catch (caught) {
      setError(failure(caught, t.deleteFailed));
    }
    setBusy(false);
  }

  const addButton = (className: string) => (
    <Button className={className} onClick={() => openForm(null)}>
      <Plus aria-hidden="true" />
      {t.add}
    </Button>
  );

  const shown = places ? filterPlaces(places, filter, query) : [];
  const filters: { value: SettingFilter; label: string }[] = [
    { value: 'all', label: t.all },
    { value: 'interior', label: copy.sitesEdit.fields.interior },
    { value: 'exterior', label: copy.sitesEdit.fields.exterior },
  ];
  const form = open?.kind === 'form' ? open : null;
  const hasDetails = Boolean(
    form?.place &&
      (form.place.map_query || form.place.lat != null || form.place.access || form.place.notes),
  );
  const field = (key: keyof PlaceDraft, value: string) => setDraft({ ...draft, [key]: value });

  return (
    <div className="flex flex-col gap-4">
      <h1 className="sr-only">{t.title}</h1>
      {slot && places ? createPortal(addButton(''), slot) : null}
      <p role="status" className="sr-only">
        {notice}
      </p>

      {places === null ? (
        <div className="flex flex-wrap items-center gap-3">
          {loading ? (
            <p role="status" className="text-sm text-fg-muted">
              {t.loading}
            </p>
          ) : (
            <>
              <p role="alert" className="text-sm text-warn">
                {t.loadFailed}
              </p>
              <Button variant="outline" size="sm" onClick={() => void load()}>
                {t.retry}
              </Button>
            </>
          )}
        </div>
      ) : places.length === 0 ? (
        <div className="rounded-lg border border-dashed border-control-border p-8 text-center">
          <h2 className="font-display text-xl">{t.emptyTitle}</h2>
          <p className="mx-auto mt-2 max-w-md text-sm text-fg-muted">{t.emptyBody}</p>
          <div className="mt-5 flex justify-center">{addButton('')}</div>
        </div>
      ) : (
        <>
          {addButton('h-11 md:hidden')}
          <div className="flex flex-wrap items-center justify-between gap-3">
            {/* biome-ignore lint/a11y/useSemanticElements: a group of toggle buttons. */}
            <div role="group" aria-label={t.filterLabel} className="flex gap-2">
              {filters.map((option) => (
                <button
                  key={option.value}
                  type="button"
                  aria-pressed={filter === option.value}
                  onClick={() => setFilter(option.value)}
                  className={cn(
                    'min-h-10 rounded-md border px-3.5 text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent pointer-coarse:min-h-11',
                    filter === option.value
                      ? 'border-surface-2 bg-surface-2 text-fg'
                      : 'border-border text-fg-muted hover:text-fg',
                  )}
                >
                  {option.label}
                </button>
              ))}
            </div>
            <div className="relative min-w-0 flex-1 basis-56 sm:max-w-64">
              <Search
                className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-fg-muted"
                aria-hidden="true"
              />
              <Input
                ref={search}
                type="search"
                aria-label={t.searchLabel}
                placeholder={t.searchLabel}
                autoComplete="off"
                className="pl-9 text-base md:text-sm pointer-coarse:min-h-11 pointer-coarse:text-base"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
              />
            </div>
          </div>

          {shown.length > 0 ? (
            <PlaceList
              places={shown}
              locale={locale}
              copy={{ places: t, settings: copy.sitesEdit.fields }}
              onEdit={openForm}
              onDelete={(place) => {
                setError(null);
                setOpen({ kind: 'delete', place });
              }}
            />
          ) : (
            <div className="flex flex-col items-center gap-2 rounded-lg border border-dashed border-control-border p-8">
              <p className="text-sm">{t.noMatch}</p>
              <Button
                variant="ghost"
                size="sm"
                onClick={() => {
                  setFilter('all');
                  setQuery('');
                }}
              >
                {t.clearFilters}
              </Button>
            </div>
          )}
        </>
      )}

      <p className="flex items-start gap-2 text-xs text-fg-muted">
        <Lock className="mt-0.5 size-3.5 shrink-0" aria-hidden="true" />
        {t.privacy}
      </p>

      <Dialog open={form !== null} onOpenChange={(next) => (next ? undefined : setOpen(null))}>
        <DialogContent
          closeLabel={copy.common.close}
          className="@container max-h-[90dvh] overflow-y-auto"
        >
          <DialogTitle>
            {form?.place ? fmt(t.form.editTitle, { name: form.place.name }) : t.form.createTitle}
          </DialogTitle>
          <DialogDescription>{t.form.body}</DialogDescription>
          <form
            className="mt-4 space-y-4"
            noValidate
            onSubmit={(event) => {
              event.preventDefault();
              void save();
            }}
          >
            <div>
              <Label htmlFor={`${id}-name`}>{t.form.name}</Label>
              <Input
                id={`${id}-name`}
                className="text-base md:text-sm"
                autoComplete="off"
                maxLength={300}
                value={draft.name}
                onChange={(event) => field('name', event.target.value)}
              />
            </div>
            <SettingToggle
              value={draft.setting}
              onChange={(setting) => setDraft({ ...draft, setting })}
              copy={copy.sitesEdit.fields}
            />
            <details open={hasDetails}>
              <summary className="min-h-11 cursor-pointer content-center rounded-sm text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent">
                {t.form.more}
              </summary>
              <div className="space-y-4 pt-2">
                {(
                  [
                    ['mapQuery', t.form.address],
                    ['place', t.form.place],
                    ['timezone', t.form.timezone],
                  ] as const
                ).map(([key, label]) => (
                  <div key={key}>
                    <Label htmlFor={`${id}-${key}`}>{label}</Label>
                    <Input
                      id={`${id}-${key}`}
                      className="text-base md:text-sm"
                      autoComplete="off"
                      spellCheck={false}
                      value={draft[key]}
                      onChange={(event) => field(key, event.target.value)}
                    />
                  </div>
                ))}
                {(
                  [
                    ['access', t.form.access],
                    ['notes', t.form.notes],
                  ] as const
                ).map(([key, label]) => (
                  <div key={key}>
                    <Label htmlFor={`${id}-${key}`}>{label}</Label>
                    <Textarea
                      id={`${id}-${key}`}
                      className="text-base md:text-sm"
                      value={draft[key]}
                      onChange={(event) => field(key, event.target.value)}
                    />
                  </div>
                ))}
              </div>
            </details>
            <p role="alert" className="min-h-5 text-sm text-destructive">
              {form ? error : null}
            </p>
            <div className="flex justify-end gap-2">
              <Button type="button" variant="ghost" onClick={() => setOpen(null)}>
                {t.form.cancel}
              </Button>
              <Button type="submit" disabled={busy}>
                {busy ? t.form.saving : t.form.save}
              </Button>
            </div>
          </form>
        </DialogContent>
      </Dialog>

      <Dialog
        open={open?.kind === 'delete'}
        onOpenChange={(next) => (next ? undefined : setOpen(null))}
      >
        <DialogContent closeLabel={copy.common.close}>
          <DialogTitle>
            {open?.kind === 'delete' ? fmt(t.deleteTitle, { name: open.place.name }) : ''}
          </DialogTitle>
          <DialogDescription>{t.deleteBody}</DialogDescription>
          <p role="alert" className="mt-2 min-h-5 text-sm text-destructive">
            {open?.kind === 'delete' ? error : null}
          </p>
          <div className="flex justify-end gap-2">
            <Button variant="ghost" onClick={() => setOpen(null)}>
              {t.form.cancel}
            </Button>
            <Button variant="destructive" disabled={busy} onClick={() => void remove()}>
              {busy ? t.deleting : t.delete}
            </Button>
          </div>
        </DialogContent>
      </Dialog>
    </div>
  );
}
