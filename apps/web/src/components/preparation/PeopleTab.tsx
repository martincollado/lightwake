// SPDX-License-Identifier: AGPL-3.0-or-later
// Who is in front of the camera, who comes along and who to call. The image release is only for
// those on camera, and marking it «requested» only notes it: nothing is sent.
import { ChevronRight, Plus, Send } from 'lucide-react';
import { useState } from 'react';
import { fmt, plural } from '../../lib/i18n/index.ts';
import {
  groupPeople,
  type ReleaseItem,
  releasesToRequest,
  releaseUndo,
  shotsSummary,
  unsignedReleases,
} from '../../lib/preparation.ts';
import type { ImageRelease, ProjectPerson } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import UndoToast from '../ui/UndoToast.tsx';
import { type Ctx, errorText, StatusSelect, shotsText } from './shared.tsx';

const columns =
  'grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 @xl:grid-cols-[2.75rem_minmax(0,1fr)_auto_2.25rem] @3xl:grid-cols-[2.75rem_minmax(0,1.6fr)_minmax(0,1fr)_minmax(0,1fr)_10.5rem_2.25rem]';

export default function PeopleTab({
  ctx,
  people,
  onOpen,
  onNew,
}: {
  ctx: Ctx;
  people: ProjectPerson[];
  onOpen: (id: string) => void;
  onNew: () => void;
}) {
  const t = ctx.copy.preparation;
  const p = t.people;
  const { locale } = ctx;
  const [busy, setBusy] = useState<ReadonlySet<string>>(new Set());
  const [bulkBusy, setBulkBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [undo, setUndo] = useState<{ message: string; items: ReleaseItem[] } | null>(null);
  const toRequest = releasesToRequest(people);
  const total = ctx.doc.shots.length;

  const change = async (person: ProjectPerson, image_release: ImageRelease) => {
    setError(null);
    setUndo(null);
    setBusy((now) => new Set(now).add(person.id));
    try {
      await ctx.write(() =>
        ctx.api.updatePerson(ctx.slug, person.id, {
          image_release,
          expected_updated_at: person.updated_at,
        }),
      );
    } catch (failure) {
      const stale = (failure as { code?: string }).code === 'stale';
      setError(stale ? t.permits.changedElsewhere : errorText(ctx.copy, failure));
    } finally {
      setBusy((now) => {
        const next = new Set(now);
        next.delete(person.id);
        return next;
      });
    }
  };

  const bulk = async (items: ReleaseItem[], done: () => void) => {
    setError(null);
    setBulkBusy(true);
    try {
      await ctx.write(() => ctx.api.updatePeople(ctx.slug, items));
      done();
    } catch (failure) {
      setError(errorText(ctx.copy, failure));
    } finally {
      setBulkBusy(false);
    }
  };

  const requestAll = () => {
    const back = releaseUndo(people, toRequest);
    void bulk(toRequest, () =>
      setUndo({ message: plural(locale, p.requested, toRequest.length), items: back }),
    );
  };

  const row = (person: ProjectPerson) => {
    const shared = person.workspace_level;
    const camera = person.role === 'character';
    const codes = shotsSummary(person.shots, total);
    const shortCodes =
      codes.kind === 'codes'
        ? new Intl.ListFormat(locale, { type: 'conjunction' }).format(codes.codes)
        : null;
    return (
      // biome-ignore lint/a11y/useKeyWithClickEvents: the name and the arrow are the controls; the row is a larger target for the pointer
      <li
        key={person.id}
        className={cn(
          columns,
          'border-border min-h-18 border-t px-3 py-2 @xl:px-4',
          !shared && 'hover:bg-surface-2 cursor-pointer',
        )}
        onClick={(event) => {
          if (
            shared ||
            !event.currentTarget.contains(event.target as Node) ||
            (event.target as Element).closest('button, a')
          )
            return;
          onOpen(person.id);
        }}
      >
        <span
          aria-hidden="true"
          className="bg-surface-2 hidden size-11 items-center justify-center rounded-full font-semibold @xl:flex"
        >
          {person.name.trim().charAt(0).toLocaleUpperCase(locale)}
        </span>
        <div className="min-w-0">
          {shared ? (
            <p className="font-semibold break-words">
              {person.name}
              <span className="text-fg-muted ml-2 text-xs font-normal">{p.shared}</span>
            </p>
          ) : (
            <button
              type="button"
              className="focus-visible:ring-accent min-h-8 rounded-sm text-left font-semibold break-words outline-none focus-visible:ring-2 pointer-coarse:min-h-11"
              aria-label={fmt(t.open, { name: person.name })}
              onClick={() => onOpen(person.id)}
            >
              {person.name}
            </button>
          )}
          <p className="text-fg-muted line-clamp-2 text-sm break-words">
            {person.notes}
            {shortCodes ? (
              <span className="@3xl:hidden">
                {person.notes ? ' · ' : ''}
                {shortCodes}
              </span>
            ) : null}
          </p>
        </div>
        <p className="data-mono text-fg-muted hidden text-xs @3xl:block">
          {shotsText(ctx, person.shots, total)}
        </p>
        <div className="hidden min-w-0 text-sm @3xl:block">
          {person.contact ? (
            <p className="truncate" title={person.contact}>
              {person.contact}
            </p>
          ) : ctx.canEdit && !shared ? (
            <Button
              type="button"
              variant="ghost"
              className="-ml-3"
              onClick={() => onOpen(person.id)}
            >
              <Plus aria-hidden="true" />
              {t.addContact}
            </Button>
          ) : (
            <span className="text-fg-muted">—</span>
          )}
        </div>
        <div className={cn('justify-self-end @3xl:w-full', !camera && 'max-@xl:hidden')}>
          {camera ? (
            <StatusSelect
              value={person.image_release}
              labels={t.release}
              label={fmt(p.releaseOf, { name: person.name })}
              disabled={busy.has(person.id) || bulkBusy}
              onChange={
                ctx.canEdit && !shared ? (status) => void change(person, status) : undefined
              }
              className="h-11 @3xl:w-full"
            />
          ) : null}
        </div>
        {shared ? (
          <span />
        ) : (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className={cn('size-9 justify-self-end', camera && 'hidden @xl:inline-flex')}
            aria-label={fmt(t.open, { name: person.name })}
            onClick={() => onOpen(person.id)}
          >
            <ChevronRight aria-hidden="true" />
          </Button>
        )}
      </li>
    );
  };

  return (
    <div>
      {error ? (
        <p role="alert" className="text-destructive mb-3 text-sm">
          {error}
        </p>
      ) : null}
      {people.length === 0 ? (
        <div className="border-border bg-surface rounded-lg border p-6">
          <h2 className="font-display text-lg">{p.emptyTitle}</h2>
          <p className="text-fg-muted mt-1 text-sm">{p.emptyBody}</p>
          {ctx.canEdit ? (
            <Button type="button" variant="secondary" className="mt-4" onClick={onNew}>
              <Plus aria-hidden="true" />
              {p.add}
            </Button>
          ) : null}
        </div>
      ) : (
        <>
          <div className="md:border-border md:bg-surface flex flex-col gap-4 md:gap-0 md:overflow-hidden md:rounded-lg md:border">
            {groupPeople(people).map((group) => (
              <section key={group.key} aria-label={p.groups[group.key]}>
                <div className="md:bg-surface-2 flex flex-wrap items-center gap-x-3 pb-2 text-sm md:min-h-13 md:px-4 md:py-1">
                  <h2 className="max-md:text-fg-muted text-sm font-semibold">
                    {p.groups[group.key]}
                  </h2>
                  <p className="text-fg-muted max-md:sr-only">
                    {plural(locale, p.count, group.people.length)}
                    {group.key === 'camera' && unsignedReleases(group.people) > 0
                      ? ` · ${plural(locale, p.unsigned, unsignedReleases(group.people))}`
                      : ''}
                  </p>
                  {group.key === 'camera' && ctx.canEdit && toRequest.length > 0 ? (
                    <Button
                      type="button"
                      variant="ghost"
                      className="text-fg ml-auto h-auto min-h-11 whitespace-normal max-md:-ml-3 max-md:w-full max-md:justify-start"
                      title={p.requestAllHint}
                      disabled={bulkBusy}
                      onClick={requestAll}
                    >
                      <Send aria-hidden="true" />
                      {p.requestAll}
                    </Button>
                  ) : null}
                </div>
                <ul className="max-md:border-border max-md:bg-surface max-md:overflow-hidden max-md:rounded-lg max-md:border max-md:[&>li:first-child]:border-t-0">
                  {group.people.map(row)}
                </ul>
              </section>
            ))}
          </div>
          <p className="text-fg-muted mt-4 text-sm">{p.footnote}</p>
        </>
      )}
      {undo ? (
        <UndoToast
          message={undo.message}
          undoLabel={ctx.copy.common.undo}
          closeLabel={t.close}
          busy={bulkBusy}
          onUndo={() => void bulk(undo.items, () => setUndo(null))}
          onClose={() => setUndo(null)}
        />
      ) : null}
    </div>
  );
}
