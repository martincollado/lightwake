// SPDX-License-Identifier: AGPL-3.0-or-later
// Threads on a sheet (DESIGN.md §6g · E77a/b): a marker next to each field (the thread count, a
// check when resolved, a dashed «+» on a field with none), the 276 px thread card next to it, and
// «Hilos en esta ficha · n» under the sheet listing the threads of every field. The same thread
// shows on the canvas pin of the shot: it belongs to the row, not to the place it is read.
import { CircleCheck, MessageSquare, MessageSquarePlus } from 'lucide-react';
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from 'react';
import {
  type AnchorKind,
  fieldMarkers,
  plainText,
  relativeTime,
  type ThreadOut,
} from '../../lib/collab.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { PersonAvatar } from '../access/Avatar.tsx';
import { Button } from '../ui/button.tsx';
import { Select } from '../ui/input';
import { SectionHeading } from '../ui/SectionHeading.tsx';
import { type CollabCopy, errorText, type Viewer } from './shared.ts';
import ThreadView from './ThreadView.tsx';
import { useThreads } from './useThreads.ts';

export interface SheetController {
  copy: CollabCopy;
  viewer: Viewer;
  locale: 'es' | 'en';
  kind: AnchorKind;
  targetRef: string;
  /** The label of the sheet in the kicker: «PLANO 1.2». */
  where: string;
  threads: ThreadOut[];
  people: ReturnType<typeof useThreads>['people'];
  /** Field key -> label shown in the thread's kicker. */
  fieldLabel: (key: string) => string;
  openId: string | null;
  /** The field of a draft being written (`''` is the sheet itself), or null. */
  draftField: string | null;
  busy: boolean;
  error: string | null;
  ignored: string[];
  open: (id: string) => void;
  startDraft: (field: string) => void;
  close: () => void;
  create: (body: string) => Promise<void>;
  reply: (body: string) => Promise<void>;
  resolve: () => Promise<void>;
  reopen: () => Promise<void>;
}

export function useSheetThreads(input: {
  slug: string;
  kind: AnchorKind;
  targetRef: string;
  where: string;
  copy: CollabCopy;
  viewer: Viewer;
  locale: 'es' | 'en';
  /** Labels of the sheet's own fields (the form's), over the generic names. */
  labels?: Record<string, string>;
}): SheetController {
  const { slug, kind, targetRef, copy } = input;
  const api = useThreads(slug, { anchor_kind: kind, target_ref: targetRef });
  const [openId, setOpenId] = useState<string | null>(null);
  const [draftField, setDraftField] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [ignored, setIgnored] = useState<string[]>([]);
  const names = copy.sheet.fieldNames as Record<string, string>;
  const run = async <T,>(job: () => Promise<T>): Promise<T | null> => {
    setBusy(true);
    setError(null);
    try {
      return await job();
    } catch (e) {
      setError(errorText(e, copy));
      return null;
    } finally {
      setBusy(false);
    }
  };
  const close = () => {
    setOpenId(null);
    setDraftField(null);
    setError(null);
    setIgnored([]);
  };
  return {
    copy,
    viewer: input.viewer,
    locale: input.locale,
    kind,
    targetRef,
    where: input.where,
    threads: api.threads,
    people: api.people,
    fieldLabel: (key) => (key ? (input.labels?.[key] ?? names[key] ?? key) : copy.sheet.general),
    openId,
    draftField,
    busy,
    error,
    ignored,
    open: (id) => {
      setDraftField(null);
      setIgnored([]);
      setOpenId(id);
      void api.open(id).catch(() => {});
    },
    startDraft: (field) => {
      setOpenId(null);
      setError(null);
      setDraftField(field);
    },
    close,
    create: async (body) => {
      if (draftField === null) return;
      const made = await run(() =>
        api.create({
          anchor_kind: kind,
          target_ref: targetRef,
          body,
          ...(draftField ? { field: draftField } : {}),
        }),
      );
      if (made) {
        setDraftField(null);
        setOpenId(made.id);
        setIgnored(made.ignored_mentions ?? []);
      }
    },
    reply: async (body) => {
      if (!openId) return;
      const done = await run(() => api.reply(openId, body));
      if (done) setIgnored(done.ignored_mentions ?? []);
    },
    resolve: async () => {
      if (openId) await run(() => api.resolve(openId));
    },
    reopen: async () => {
      if (openId) await run(() => api.reopen(openId));
    },
  };
}

export const SheetContext = createContext<SheetController | null>(null);
export const useSheet = () => useContext(SheetContext);

/** The card of the open thread or of the draft, for the field it belongs to. */
export function SheetThread({
  controller: c,
  field,
}: {
  controller: SheetController;
  field?: string;
}) {
  const current = c.threads.find((t) => t.id === c.openId) ?? null;
  const mine =
    c.draftField !== null
      ? field === undefined || c.draftField === field
      : current !== null && (field === undefined || (current.anchor.field ?? '') === field);
  // A field's thread opens at its marker, high in the sheet, even when it was asked for from the
  // list at the end of the column: bring it into view (a no-op when it is already there).
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!mine) return;
    const still = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    box.current?.scrollIntoView({ block: 'nearest', behavior: still ? 'auto' : 'smooth' });
  }, [mine]);
  if (!mine) return null;
  const fieldKey = c.draftField !== null ? c.draftField : (current?.anchor.field ?? '');
  const where = fieldKey ? `${c.where} · ${c.fieldLabel(fieldKey)}` : c.where;
  return (
    <div ref={box} className="absolute top-full right-0 z-30 mt-2">
      <ThreadView
        copy={c.copy}
        locale={c.locale}
        viewer={c.viewer}
        people={c.people}
        thread={c.draftField !== null ? null : current}
        where={where}
        size="sheet"
        busy={c.busy}
        error={c.error}
        ignored={c.ignored}
        onClose={c.close}
        onCreate={c.create}
        onReply={c.reply}
        onResolve={c.resolve}
        onReopen={c.reopen}
      />
    </div>
  );
}

/** The 36 px marker at the right of a field. */
export function FieldMarker({ field }: { field: string }) {
  const c = useSheet();
  if (!c) return null;
  const marks = fieldMarkers(c.threads).get(field);
  const t = c.copy.sheet;
  const open = marks?.open ?? 0;
  const resolved = marks?.resolved ?? 0;
  const label = marks
    ? open > 0
      ? fmt(t.openThread, { n: open + resolved })
      : t.resolvedThread
    : t.comment;
  const active =
    c.draftField === field ||
    (c.openId !== null && (c.threads.find((x) => x.id === c.openId)?.anchor.field ?? '') === field);
  return (
    <span className="relative inline-flex">
      <button
        type="button"
        aria-label={label}
        title={label}
        aria-expanded={active}
        data-testid="field-marker"
        data-state={marks ? (open > 0 ? 'open' : 'resolved') : 'none'}
        onClick={() => {
          if (!marks) return c.startDraft(field);
          const first = c.threads.find(
            (x) =>
              x.status !== 'archived' &&
              (x.anchor.field ?? '') === field &&
              x.status === (open > 0 ? 'open' : 'resolved'),
          );
          if (first) c.open(first.id);
        }}
        className={cn(
          'focus-visible:ring-accent relative inline-flex size-9 items-center justify-center rounded-lg outline-none focus-visible:ring-2',
          marks
            ? open > 0
              ? 'bg-accent-soft text-accent border-accent border'
              : 'bg-surface-2 text-ok border-border border'
            : 'border-control-border text-fg-muted hover:text-fg border border-dashed opacity-0 group-focus-within/field:opacity-100 group-hover/field:opacity-100 focus-visible:opacity-100',
        )}
      >
        {marks ? (
          open > 0 ? (
            <>
              <MessageSquare className="size-4" aria-hidden="true" />
              <span
                aria-hidden="true"
                className="absolute -top-1 -right-1 inline-flex min-w-4 items-center justify-center rounded-full bg-accent px-1 font-mono text-[0.625rem] text-accent-fg"
              >
                {open}
              </span>
            </>
          ) : (
            <CircleCheck className="size-4" aria-hidden="true" />
          )
        ) : (
          <MessageSquarePlus className="size-4" aria-hidden="true" />
        )}
      </button>
      <SheetThread controller={c} field={field} />
    </span>
  );
}

/** «Hilos en esta ficha · n»: every thread of the sheet, whichever field it hangs from. */
export function SheetThreadList({
  controller: c,
  fields,
}: {
  controller: SheetController;
  fields: readonly string[];
}) {
  const live = c.threads.filter((t) => t.status !== 'archived');
  const archived = c.threads.filter((t) => t.status === 'archived');
  const now = new Date();
  const [pick, setPick] = useState('');
  return (
    <section
      aria-label={fmt(c.copy.sheet.threadsHere, { n: live.length })}
      className="relative flex flex-col gap-3"
      data-testid="sheet-threads"
    >
      <SectionHeading icon={MessageSquare}>
        {fmt(c.copy.sheet.threadsHere, { n: live.length })}
      </SectionHeading>
      {live.length === 0 ? <p className="text-fg-muted text-sm">{c.copy.thread.empty}</p> : null}
      <ul className="divide-border border-border divide-y rounded-lg border empty:hidden">
        {[...live, ...archived].map((t) => {
          const first = t.comments.find((x) => !x.deleted) ?? t.comments[0];
          return (
            <li key={t.id}>
              <button
                type="button"
                onClick={() => c.open(t.id)}
                className="focus-visible:ring-accent hover:bg-surface-2 flex w-full items-start gap-2.5 px-3 py-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset"
              >
                <PersonAvatar
                  id={t.created_by?.member_id ?? t.id}
                  name={t.created_by?.name ?? null}
                  size={28}
                />
                <span className="min-w-0 flex-1">
                  <span className="flex items-baseline justify-between gap-2">
                    <span className="label-mono truncate text-[0.625rem]">
                      {c.fieldLabel(t.anchor.field ?? '').toUpperCase()}
                    </span>
                    <span className="text-fg-muted shrink-0 font-mono text-[0.6875rem]">
                      {relativeTime(t.updated_at, now, c.locale)}
                    </span>
                  </span>
                  <span className="line-clamp-2 block text-sm break-words">
                    {first?.body ? plainText(first.body) : c.copy.thread.deleted}
                  </span>
                  {t.status !== 'open' ? (
                    <span
                      className={cn(
                        'font-mono text-[0.6875rem] tracking-[1.2px]',
                        t.status === 'resolved' ? 'text-ok' : 'text-fg-muted',
                      )}
                    >
                      {t.status === 'resolved'
                        ? c.copy.thread.statusResolved
                        : c.copy.thread.statusArchived}
                    </span>
                  ) : null}
                </span>
              </button>
            </li>
          );
        })}
      </ul>
      {fields.length > 0 ? (
        // The field and its action share a row with room for both; on a phone they stack, and the
        // label never breaks over two lines (DESIGN.md §6).
        <div className="flex flex-col gap-2 @sm:flex-row @sm:items-center">
          <Select
            aria-label={c.copy.sheet.comment}
            value={pick}
            onChange={(e) => setPick(e.target.value)}
            className="min-w-0 @sm:flex-1"
          >
            <option value="">{c.copy.sheet.general}</option>
            {fields.map((f) => (
              <option key={f} value={f}>
                {c.fieldLabel(f)}
              </option>
            ))}
          </Select>
          <Button
            variant="secondary"
            className="self-start @sm:self-auto"
            onClick={() => c.startDraft(pick)}
          >
            <MessageSquarePlus aria-hidden="true" />
            {c.copy.sheet.comment}
          </Button>
        </div>
      ) : null}
      <SheetThreadAnchor controller={c} />
    </section>
  );
}

/** The card for threads opened from the list (or a general draft), under the list. */
function SheetThreadAnchor({ controller: c }: { controller: SheetController }) {
  const current = c.threads.find((t) => t.id === c.openId) ?? null;
  if (c.draftField === null && !current) return null;
  const fieldKey = c.draftField !== null ? c.draftField : (current?.anchor.field ?? '');
  // threads of a field with a marker open at the marker; the rest (and the whole-sheet ones) here
  if (fieldKey) return null;
  return (
    <div className="relative">
      <div className="relative -mt-1">
        <ThreadView
          copy={c.copy}
          locale={c.locale}
          viewer={c.viewer}
          people={c.people}
          thread={c.draftField !== null ? null : current}
          where={c.where}
          size="sheet"
          busy={c.busy}
          error={c.error}
          ignored={c.ignored}
          onClose={c.close}
          onCreate={c.create}
          onReply={c.reply}
          onResolve={c.resolve}
          onReopen={c.reopen}
        />
      </div>
    </div>
  );
}

/** A form row with the marker at its right (a flex column that exists only with comments). */
export function MarkedField({ field, children }: { field: string; children: ReactNode }) {
  const c = useSheet();
  if (!c) return <>{children}</>;
  return (
    <div className="group/field flex items-start gap-2">
      <div className="min-w-0 flex-1">{children}</div>
      <div className="pt-6">
        <FieldMarker field={field} />
      </div>
    </div>
  );
}

/** For the site sheet: the page has no form, so the island brings its own list of fields. */
export default function SiteSheetThreads(props: {
  slug: string;
  siteName: string;
  copy: CollabCopy;
  viewer: Viewer;
  locale: 'es' | 'en';
  fields: { key: string; label: string; value: string | null }[];
}) {
  const controller = useSheetThreads({
    slug: props.slug,
    kind: 'location',
    targetRef: props.siteName,
    where: `${props.copy.panel.anchors.location} ${props.siteName}`,
    copy: props.copy,
    viewer: props.viewer,
    locale: props.locale,
  });
  const shown = useMemo(() => props.fields, [props.fields]);
  return (
    <SheetContext.Provider value={controller}>
      <div className="flex flex-col gap-5">
        <ul className="flex flex-col gap-3">
          {shown.map((f) => (
            <li key={f.key} className="group/field flex items-start gap-2">
              <div className="min-w-0 flex-1">
                <p className="label-mono text-[0.625rem]">{f.label}</p>
                <p className="text-sm break-words whitespace-pre-wrap">{f.value ?? '—'}</p>
              </div>
              <FieldMarker field={f.key} />
            </li>
          ))}
        </ul>
        <SheetThreadList controller={controller} fields={shown.map((f) => f.key)} />
      </div>
    </SheetContext.Provider>
  );
}
