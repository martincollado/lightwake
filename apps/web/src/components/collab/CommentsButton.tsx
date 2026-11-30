// SPDX-License-Identifier: AGPL-3.0-or-later
// The «Comentarios» button of the board's top bar (DESIGN.md §6g · E76): a 44 px circle with the
// message icon and the count of unresolved threads. It opens the canvas panel (which lives in the
// canvas island) through a window event, and shows that the panel is open.
import { MessageSquare } from 'lucide-react';
import { useCallback, useEffect, useMemo, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { useLiveRefresh } from '../live/useLive.ts';
import type { CollabCopy } from './shared.ts';

export const COMMENTS_TOGGLE = 'lightwake:comments-toggle';
export const COMMENTS_STATE = 'lightwake:comments-state';

export default function CommentsButton({ slug, copy }: { slug: string; copy: CollabCopy }) {
  const api = useMemo(() => browserApi(), []);
  const [open, setOpen] = useState(false);
  const [count, setCount] = useState(0);
  const load = useCallback(() => {
    api
      .threadCounts(slug)
      .then((c) => setCount(c.open))
      .catch(() => {});
  }, [api, slug]);
  useEffect(load, [load]);
  useLiveRefresh(slug, ['comments'], load);
  useEffect(() => {
    const onState = (e: Event) => {
      const d = (e as CustomEvent<{ open?: boolean; count?: number }>).detail;
      if (typeof d?.open === 'boolean') setOpen(d.open);
      if (typeof d?.count === 'number') setCount(d.count);
    };
    window.addEventListener(COMMENTS_STATE, onState);
    return () => window.removeEventListener(COMMENTS_STATE, onState);
  }, []);
  return (
    <button
      type="button"
      aria-pressed={open}
      aria-label={count > 0 ? fmt(copy.panel.buttonCount, { n: count }) : copy.panel.button}
      title={copy.panel.button}
      onClick={() => window.dispatchEvent(new CustomEvent(COMMENTS_TOGGLE))}
      className={cn(
        'focus-visible:ring-accent relative inline-flex size-11 items-center justify-center rounded-full border outline-none focus-visible:ring-2',
        open
          ? 'border-accent bg-accent-soft text-accent'
          : 'border-control-border bg-surface text-fg hover:bg-surface-2',
      )}
    >
      <MessageSquare className="size-5" aria-hidden="true" />
      {count > 0 ? (
        <span
          aria-hidden="true"
          className="bg-accent text-accent-fg absolute -top-1 -right-1 inline-flex min-w-5 items-center justify-center rounded-full px-1 font-mono text-[0.6875rem]"
        >
          {count}
        </span>
      ) : null}
    </button>
  );
}
