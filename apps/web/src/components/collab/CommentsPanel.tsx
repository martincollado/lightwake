// SPDX-License-Identifier: AGPL-3.0-or-later
// The «Comentarios» side panel of the canvas (DESIGN.md §6g · E76a/b): the count of threads, the
// chips Sin resolver / Míos / Menciones with their counts, the list (avatar, anchor, time, a
// two-line excerpt, replies, NUEVO and TE MENCIONA), the resolved ones folded, and the switch
// «Pines en el lienzo». It replaces the inspector while it is open.
import { AtSign, ChevronDown, ChevronRight, MessageSquare, X } from 'lucide-react';
import { useMemo, useState } from 'react';
import {
  panelThreads,
  plainText,
  relativeTime,
  type ThreadFilter,
  type ThreadOut,
} from '../../lib/collab.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { PersonAvatar } from '../access/Avatar.tsx';
import { Button } from '../ui/button.tsx';
import type { CollabCopy, Viewer } from './shared.ts';

export function anchorTag(copy: CollabCopy, thread: ThreadOut): string {
  const a = thread.anchor;
  if (a.kind === 'canvas') return copy.panel.anchorCanvas;
  const kind = copy.panel.anchors[a.kind] ?? copy.panel.anchorFallback;
  return a.label ? `${a.label} · ${kind}` : kind;
}

function Row({
  thread,
  copy,
  locale,
  selected,
  now,
  onOpen,
}: {
  thread: ThreadOut;
  copy: CollabCopy;
  locale: 'es' | 'en';
  selected: boolean;
  now: Date;
  onOpen: (id: string) => void;
}) {
  const first = thread.comments.find((c) => !c.deleted) ?? thread.comments[0];
  const last = thread.comments.at(-1) ?? first;
  const replies = Math.max(0, thread.comments.filter((c) => !c.deleted).length - 1);
  return (
    <li>
      <button
        type="button"
        data-testid="panel-thread"
        aria-current={selected ? 'true' : undefined}
        onClick={() => onOpen(thread.id)}
        className={cn(
          'focus-visible:ring-accent relative flex w-full gap-2.5 px-4 py-3 text-left outline-none focus-visible:ring-2 focus-visible:ring-inset',
          selected ? 'bg-accent-soft' : 'hover:bg-surface-2',
        )}
      >
        {selected ? (
          <span aria-hidden="true" className="bg-accent absolute inset-y-0 left-0 w-[3px]" />
        ) : null}
        <PersonAvatar
          id={thread.created_by?.member_id ?? thread.id}
          name={thread.created_by?.name ?? null}
          size={28}
        />
        <span className="min-w-0 flex-1">
          <span className="flex items-baseline justify-between gap-2">
            <span className="label-mono truncate text-[0.625rem]">{anchorTag(copy, thread)}</span>
            <time
              dateTime={(last ?? thread).created_at}
              className="text-fg-muted shrink-0 font-mono text-[0.6875rem]"
            >
              {relativeTime(thread.updated_at, now, locale)}
            </time>
          </span>
          <span className="line-clamp-2 text-sm break-words">
            {first?.deleted || !first?.body ? copy.thread.deleted : plainText(first.body)}
          </span>
          <span className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1">
            {replies > 0 ? (
              <span className="text-fg-muted text-xs">
                {replies === 1 ? copy.panel.repliesOne : fmt(copy.panel.replies, { n: replies })}
              </span>
            ) : null}
            {thread.unread ? (
              <span className="text-accent flex items-center gap-1 font-mono text-[0.625rem] tracking-[1.5px]">
                <span aria-hidden="true" className="bg-accent size-2 rounded-full" />
                {copy.panel.newBadge}
              </span>
            ) : null}
            {thread.mentions_me ? (
              <span className="text-accent flex items-center gap-1 font-mono text-[0.625rem] tracking-[1.5px]">
                <AtSign className="size-3" aria-hidden="true" />
                {copy.panel.mentionsYou}
              </span>
            ) : null}
          </span>
        </span>
      </button>
    </li>
  );
}

export interface CommentsPanelProps {
  copy: CollabCopy;
  locale: 'es' | 'en';
  viewer: Viewer;
  threads: readonly ThreadOut[];
  selectedId: string | null;
  showPins: boolean;
  onShowPins: (on: boolean) => void;
  onOpen: (id: string) => void;
  onClose: () => void;
  now?: Date;
}

export default function CommentsPanel(props: CommentsPanelProps) {
  const { copy, threads, viewer } = props;
  const [filter, setFilter] = useState<ThreadFilter>('open');
  const [showResolved, setShowResolved] = useState(false);
  const now = props.now ?? new Date();
  const view = useMemo(
    () => panelThreads(threads, filter, viewer.memberId),
    [threads, filter, viewer.memberId],
  );
  const total = view.counts.open + view.resolved.length;
  const chips: ThreadFilter[] = ['open', 'mine', 'mentions'];

  return (
    <aside
      aria-label={copy.panel.title}
      data-testid="comments-panel"
      className="border-border bg-surface flex h-full w-[336px] max-w-full flex-col overflow-hidden rounded-xl border shadow-lg"
    >
      <header className="flex items-center justify-between gap-2 px-4 pt-4">
        <h2 className="font-display text-xl">{copy.panel.title}</h2>
        <span className="flex items-center gap-2">
          <span className="text-fg-muted font-mono text-[0.6875rem]">
            {total === 1 ? copy.panel.headingOne : fmt(copy.panel.heading, { n: total })}
          </span>
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="size-8"
            aria-label={copy.panel.close}
            onClick={props.onClose}
          >
            <X aria-hidden="true" />
          </Button>
        </span>
      </header>
      <fieldset className="m-0 flex min-w-0 flex-wrap gap-1.5 border-0 px-4 py-3">
        <legend className="sr-only">{copy.panel.filtersLabel}</legend>
        {chips.map((chip) => (
          <button
            key={chip}
            type="button"
            aria-pressed={filter === chip}
            onClick={() => setFilter(chip)}
            className={cn(
              'focus-visible:ring-accent inline-flex h-8 items-center gap-1.5 rounded-md border px-2.5 text-[0.8125rem] outline-none focus-visible:ring-2',
              filter === chip
                ? 'border-accent bg-accent-soft text-accent'
                : 'border-control-border text-fg hover:bg-surface-2',
            )}
          >
            {copy.panel.filters[chip]}
            <span className="font-mono text-[0.6875rem]">{view.counts[chip]}</span>
          </button>
        ))}
      </fieldset>
      <div className="border-border min-h-0 flex-1 overflow-y-auto border-t">
        {view.list.length === 0 ? (
          filter === 'mentions' ? (
            <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
              <AtSign className="text-fg-muted size-8" aria-hidden="true" />
              <p className="font-display text-lg">{copy.panel.emptyMentionsTitle}</p>
              <p className="text-fg-muted text-sm">{copy.panel.emptyMentionsBody}</p>
              <Button type="button" variant="ghost" size="sm" onClick={() => setFilter('open')}>
                <X aria-hidden="true" />
                {copy.panel.clearFilter}
              </Button>
            </div>
          ) : (
            <div className="flex flex-col items-center gap-2 px-6 py-10 text-center">
              <MessageSquare className="text-fg-muted size-8" aria-hidden="true" />
              <p className="font-display text-lg">{copy.panel.emptyTitle}</p>
              <p className="text-fg-muted text-sm">{copy.panel.emptyBody}</p>
              <kbd className="border-control-border rounded border px-1.5 font-mono text-xs">C</kbd>
            </div>
          )
        ) : (
          <ul className="divide-border divide-y">
            {view.list.map((t) => (
              <Row
                key={t.id}
                thread={t}
                copy={copy}
                locale={props.locale}
                selected={t.id === props.selectedId}
                now={now}
                onOpen={props.onOpen}
              />
            ))}
          </ul>
        )}
        {view.resolved.length > 0 ? (
          <div className="border-border border-t">
            <button
              type="button"
              aria-expanded={showResolved}
              onClick={() => setShowResolved((v) => !v)}
              className="label-mono focus-visible:ring-accent flex w-full items-center gap-1.5 px-4 py-3 text-[0.625rem] outline-none focus-visible:ring-2 focus-visible:ring-inset"
            >
              {showResolved ? (
                <ChevronDown className="size-3.5" aria-hidden="true" />
              ) : (
                <ChevronRight className="size-3.5" aria-hidden="true" />
              )}
              {fmt(copy.panel.resolved, { n: view.resolved.length })}
            </button>
            {showResolved ? (
              <ul className="divide-border divide-y opacity-80">
                {view.resolved.map((t) => (
                  <Row
                    key={t.id}
                    thread={t}
                    copy={copy}
                    locale={props.locale}
                    selected={t.id === props.selectedId}
                    now={now}
                    onOpen={props.onOpen}
                  />
                ))}
              </ul>
            ) : null}
          </div>
        ) : null}
      </div>
      <footer className="border-border border-t px-4 py-3">
        <div className="flex items-center justify-between gap-3 text-sm">
          <span id="pins-switch-label">{copy.pins.toggle}</span>
          <button
            type="button"
            role="switch"
            aria-checked={props.showPins}
            aria-labelledby="pins-switch-label"
            onClick={() => props.onShowPins(!props.showPins)}
            className="focus-visible:ring-accent inline-flex rounded-full outline-none focus-visible:ring-2"
          >
            <span
              aria-hidden="true"
              className={cn(
                'relative inline-block h-5 w-9 rounded-full border transition-colors',
                props.showPins ? 'border-accent bg-accent' : 'border-control-border bg-surface-2',
              )}
            >
              <span
                className={cn(
                  'absolute top-0.5 size-3.5 rounded-full transition-all',
                  props.showPins ? 'bg-accent-fg left-[1.125rem]' : 'bg-fg-muted left-0.5',
                )}
              />
            </span>
          </button>
        </div>
      </footer>
    </aside>
  );
}
