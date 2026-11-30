// SPDX-License-Identifier: AGPL-3.0-or-later
// A comment thread (DESIGN.md §6g · E76, E77): the window of the canvas, the card next to a sheet
// field and the opened thread of the panel are this one component. Comments with avatar, name and
// time; @mentions as pills (yours in accent); «Resolver»/«Reabrir»; a composer with the `@` list of
// people who can see the project; a draft mode for a thread that does not exist yet.
import { AtSign, CircleCheck, Link2, Lock, MessageSquare, RotateCcw, X } from 'lucide-react';
import { type KeyboardEvent, useEffect, useMemo, useRef, useState } from 'react';
import {
  type Candidate,
  filterCandidates,
  insertMention,
  mentionQuery,
  mentionSegments,
  relativeTime,
  type ThreadOut,
} from '../../lib/collab.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { PersonAvatar } from '../access/Avatar.tsx';
import { Button } from '../ui/button.tsx';
import type { CollabCopy, Viewer } from './shared.ts';

/** A comment body: text and mention pills (the one that names you in accent). */
export function CommentBody({ body, meId }: { body: string; meId: string | null }) {
  return (
    <p className="text-sm leading-relaxed break-words whitespace-pre-wrap">
      {mentionSegments(body, meId).map((seg, i) =>
        seg.type === 'text' ? (
          // biome-ignore lint/suspicious/noArrayIndexKey: a fixed, ordered split of one string
          <span key={i}>{seg.text}</span>
        ) : (
          <span
            // biome-ignore lint/suspicious/noArrayIndexKey: a fixed, ordered split of one string
            key={i}
            data-mention={seg.me ? 'me' : 'other'}
            className={cn(
              'rounded-[4px] px-1 font-semibold',
              seg.me ? 'bg-accent-soft text-accent' : 'bg-surface-2 text-fg',
            )}
          >
            @{seg.name}
          </span>
        ),
      )}
    </p>
  );
}

/** The composer: a textarea with the `@` list. ⌘↵ / Ctrl↵ sends. */
export function Composer({
  copy,
  people,
  meId,
  placeholder,
  submitLabel,
  busy,
  autoFocus,
  onSubmit,
  onCancel,
  cancelLabel,
}: {
  copy: CollabCopy;
  people: readonly Candidate[];
  meId: string | null;
  placeholder: string;
  submitLabel: string;
  busy?: boolean;
  autoFocus?: boolean;
  onSubmit: (body: string) => void;
  onCancel?: () => void;
  cancelLabel?: string;
}) {
  const t = copy.thread;
  const [text, setText] = useState('');
  const [caret, setCaret] = useState(0);
  const [active, setActive] = useState(0);
  const ref = useRef<HTMLTextAreaElement>(null);
  const query = mentionQuery(text, caret);
  const options = useMemo(
    () => (query ? filterCandidates(people, query.query, meId) : []),
    [people, query, meId],
  );
  useEffect(() => {
    if (autoFocus) ref.current?.focus();
  }, [autoFocus]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: back to the first option when what is typed changes
  useEffect(() => setActive(0), [query?.query]);

  const pick = (person: Candidate) => {
    const next = insertMention(text, caret, person);
    setText(next.text);
    setCaret(next.caret);
    requestAnimationFrame(() => {
      ref.current?.focus();
      ref.current?.setSelectionRange(next.caret, next.caret);
    });
  };
  const send = () => {
    const body = text.trim();
    if (!body || busy) return;
    onSubmit(body);
  };
  const onKey = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((event.metaKey || event.ctrlKey) && event.key === 'Enter') {
      event.preventDefault();
      send();
      return;
    }
    if (options.length > 0) {
      if (event.key === 'ArrowDown') {
        event.preventDefault();
        setActive((i) => (i + 1) % options.length);
      } else if (event.key === 'ArrowUp') {
        event.preventDefault();
        setActive((i) => (i - 1 + options.length) % options.length);
      } else if (event.key === 'Enter' || event.key === 'Tab') {
        event.preventDefault();
        const person = options[active];
        if (person) pick(person);
      } else if (event.key === 'Escape') {
        event.preventDefault();
        event.stopPropagation();
        setCaret(0);
      }
    }
  };

  return (
    <div className="relative flex flex-col gap-2">
      {query && options.length > 0 ? (
        <div
          className="border-border bg-surface absolute bottom-full left-0 z-10 mb-2 w-full rounded-lg border shadow-lg"
          data-testid="mention-list"
        >
          <p className="label-mono border-border border-b px-3 py-2 text-[0.625rem]">
            {fmt(t.mentionLabel, { query: query.query })}
          </p>
          <div role="listbox" aria-label={t.mention} className="max-h-48 overflow-y-auto">
            {options.map((p, i) => (
              <div
                key={p.member_id}
                role="option"
                aria-selected={i === active}
                tabIndex={-1}
                onMouseDown={(e) => {
                  e.preventDefault();
                  pick(p);
                }}
                onKeyDown={() => {}}
                className={cn(
                  'flex cursor-pointer items-center gap-2.5 px-3 py-2',
                  i === active && 'bg-accent-soft',
                )}
              >
                <PersonAvatar id={p.member_id} name={p.name} email={p.email} size={28} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-medium">{p.name ?? p.email}</span>
                  <span className="label-mono block text-[0.625rem]">
                    {(copy.roles as Record<string, string>)[p.role] ?? p.role}
                  </span>
                </span>
              </div>
            ))}
          </div>
          <p className="label-mono border-border border-t px-3 py-1.5 text-[0.5625rem]">
            {t.mentionOnlyAccess}
          </p>
        </div>
      ) : null}
      <textarea
        ref={ref}
        value={text}
        rows={2}
        aria-label={placeholder}
        placeholder={placeholder}
        onChange={(e) => {
          setText(e.target.value);
          setCaret(e.target.selectionStart);
        }}
        onSelect={(e) => setCaret(e.currentTarget.selectionStart)}
        onKeyDown={onKey}
        className="border-control-border placeholder:text-fg-muted focus-visible:border-accent focus-visible:ring-accent min-h-16 w-full resize-none rounded-md border bg-transparent px-3 py-2 text-sm outline-none focus-visible:ring-2"
      />
      <div className="flex items-center justify-between gap-2">
        <span className="text-fg-muted flex items-center gap-1.5 font-mono text-[0.6875rem]">
          <AtSign className="size-3.5" aria-hidden="true" />
          {t.sendHint}
        </span>
        <span className="flex items-center gap-1.5">
          {onCancel ? (
            <Button type="button" variant="ghost" size="sm" onClick={onCancel}>
              {cancelLabel ?? t.cancel}
            </Button>
          ) : null}
          <Button
            type="button"
            variant="outline"
            size="sm"
            disabled={!text.trim() || busy}
            onClick={send}
          >
            {submitLabel}
          </Button>
        </span>
      </div>
    </div>
  );
}

export interface ThreadViewProps {
  copy: CollabCopy;
  locale: 'es' | 'en';
  viewer: Viewer;
  people: readonly Candidate[];
  /** The thread; `null` for a draft that has not been sent yet. */
  thread: ThreadOut | null;
  /** «PLANO V2», «LIENZO»...: where the thread hangs (kicker and footer). */
  where: string;
  /** Draft mode: sends the first comment. */
  onCreate?: (body: string) => Promise<void> | void;
  onReply: (body: string) => Promise<void> | void;
  onResolve: () => Promise<void> | void;
  onReopen: () => Promise<void> | void;
  onClose: () => void;
  error?: string | null;
  busy?: boolean;
  /** `canvas` is 340 px, `sheet` is 276 px (DESIGN.md §6g). */
  size?: 'canvas' | 'sheet' | 'fill';
  now?: Date;
  /** Names that a comment mentioned but cannot see the project (nobody was told). */
  ignored?: readonly string[];
}

export default function ThreadView(props: ThreadViewProps) {
  const { copy, thread, viewer, locale } = props;
  const t = copy.thread;
  const now = props.now ?? new Date();
  const status = thread?.status ?? 'open';
  const mayResolve =
    thread !== null &&
    (viewer.role === 'owner' ||
      viewer.role === 'editor' ||
      (viewer.memberId !== null && thread.created_by?.member_id === viewer.memberId));
  const kicker = !thread
    ? t.newKicker.replace('{where}', props.where)
    : status === 'resolved'
      ? fmt(t.resolvedKicker, { where: props.where })
      : status === 'archived'
        ? fmt(t.archivedKicker, { where: props.where })
        : thread.anchor.field
          ? fmt(t.kickerField, { where: props.where, field: thread.anchor.field })
          : fmt(t.kicker, { where: props.where });
  const tone =
    status === 'resolved' ? 'text-ok' : status === 'archived' ? 'text-fg-muted' : 'text-fg-muted';
  const width = props.size === 'sheet' ? 276 : props.size === 'fill' ? undefined : 340;

  return (
    <section
      aria-label={kicker}
      style={{ width }}
      data-testid="thread-view"
      data-status={status}
      className="border-border bg-surface flex max-w-full flex-col rounded-xl border shadow-lg"
    >
      <header className="flex items-center gap-2 px-4 pt-3 pb-2">
        {status === 'resolved' ? (
          <CircleCheck className="text-ok size-4 shrink-0" aria-hidden="true" />
        ) : status === 'archived' ? (
          <Lock className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
        ) : (
          <MessageSquare className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
        )}
        <h3
          title={kicker}
          className={cn(
            'label-mono min-w-0 flex-1 truncate text-[0.625rem] tracking-[0.5px]',
            tone,
          )}
        >
          {kicker}
        </h3>
        {thread && status === 'open' && mayResolve ? (
          <Button
            className="h-7 gap-1.5 px-2 text-xs"
            type="button"
            variant="outline"
            size="sm"
            onClick={() => void props.onResolve()}
          >
            <CircleCheck aria-hidden="true" />
            {t.resolve}
          </Button>
        ) : null}
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-7"
          aria-label={t.close}
          onClick={props.onClose}
        >
          <X aria-hidden="true" />
        </Button>
      </header>

      {thread && status === 'resolved' && thread.resolved_by ? (
        <div className="bg-surface-2 mx-4 mb-1 flex items-center justify-between gap-2 rounded-md px-3 py-2">
          <span className="text-fg-muted font-mono text-xs">
            {fmt(t.resolvedBy, {
              name: thread.resolved_by.name,
              when: thread.resolved_at ? relativeTime(thread.resolved_at, now, locale) : '',
            })}
          </span>
          {mayResolve ? (
            <Button type="button" variant="outline" size="sm" onClick={() => void props.onReopen()}>
              <RotateCcw aria-hidden="true" />
              {t.reopen}
            </Button>
          ) : null}
        </div>
      ) : null}

      {thread ? (
        <ul className="flex max-h-72 flex-col gap-3 overflow-y-auto px-4 py-2">
          {thread.comments.map((c) => (
            <li key={c.id} className="flex gap-2.5" data-testid="comment">
              <PersonAvatar
                id={c.author?.member_id ?? c.id}
                name={c.author?.name ?? null}
                size={28}
              />
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-baseline gap-x-2">
                  <span className="text-sm font-semibold">{c.author?.name ?? '—'}</span>
                  <time
                    dateTime={c.created_at}
                    className="text-fg-muted font-mono text-[0.6875rem]"
                  >
                    {relativeTime(c.created_at, now, locale)}
                  </time>
                  {c.edited_at ? (
                    <span className="text-fg-muted font-mono text-[0.6875rem]">· {t.edited}</span>
                  ) : null}
                </p>
                {c.deleted || c.body === null ? (
                  <p className="text-fg-muted text-sm italic">{t.deleted}</p>
                ) : (
                  <CommentBody body={c.body} meId={viewer.memberId} />
                )}
              </div>
            </li>
          ))}
        </ul>
      ) : null}

      {status === 'archived' ? (
        <p className="text-fg-muted border-border border-t px-4 py-3 text-xs">{t.archivedNote}</p>
      ) : null}

      {status === 'open' ? (
        <div className="border-border border-t px-4 py-3">
          <Composer
            key={thread?.id ?? 'draft'}
            copy={copy}
            people={props.people}
            meId={viewer.memberId}
            autoFocus={!thread}
            busy={props.busy}
            placeholder={thread ? t.replyPlaceholder : t.placeholder}
            submitLabel={thread ? t.reply : t.comment}
            onSubmit={(body) => void (thread ? props.onReply(body) : props.onCreate?.(body))}
            {...(thread ? {} : { onCancel: props.onClose })}
          />
        </div>
      ) : null}
      {status === 'resolved' ? (
        <p className="label-mono border-border flex items-center gap-2 border-t px-4 py-2.5 text-[0.625rem]">
          <Lock className="size-3.5" aria-hidden="true" />
          {t.reopenToReply}
        </p>
      ) : null}

      {props.ignored && props.ignored.length > 0 ? (
        <p role="status" className="text-warn border-border border-t px-4 py-2 text-xs">
          {fmt(t.ignored, { names: props.ignored.join(', ') })}
        </p>
      ) : null}
      {props.error ? (
        <p role="alert" className="text-destructive border-border border-t px-4 py-2 text-xs">
          {props.error}
        </p>
      ) : null}
      <footer className="border-border text-fg-muted flex items-center gap-1.5 border-t px-4 py-2 font-mono text-[0.6875rem]">
        <Link2 className="size-3.5 shrink-0" aria-hidden="true" />
        <span className="truncate">
          {thread?.anchor.kind === 'canvas' || (!thread && props.where === 'LIENZO')
            ? t.anchoredCanvas
            : fmt(t.anchoredTo, { where: props.where })}
        </span>
      </footer>
    </section>
  );
}
