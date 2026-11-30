// SPDX-License-Identifier: AGPL-3.0-or-later
// The avatar stack of the top bar and «Ahora en el proyecto · n» (DESIGN.md §6f · E70): a pill with up
// to four overlapped avatars and «+n»; you first, ringed in the accent; a click opens the list of
// everyone with what they are doing and, on the canvas, «Seguir» for each.
import { ChevronDown, Eye, EyeOff, UserPlus } from 'lucide-react';
import { useEffect, useId, useRef, useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { LivePeer } from '../../lib/live.ts';
import { activityOf, describeActivity, people, stackOf } from '../../lib/presence.ts';
import { PresenceAvatar } from './PresenceAvatar.tsx';

const MAX_AVATARS = 4;

export default function PresenceStack({
  me,
  peers,
  copy,
  pageLabel,
  canFollow = false,
  following = null,
  onFollow,
}: {
  me: LivePeer | null;
  /** Everyone else (the live snapshot's peers: one per socket). */
  peers: readonly LivePeer[];
  copy: Messages['live']['presence'];
  /** Name of a screen of the project (`nav.*`). */
  pageLabel: (page: string) => string | undefined;
  /** Only the canvas has a view to follow. */
  canFollow?: boolean;
  following?: string | null;
  onFollow?: (user: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const panelId = useId();
  const others = people(peers).filter((p) => p.user !== me?.user);
  const everyone = me ? [me, ...others] : others;

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      if (box.current && !box.current.contains(e.target as Node)) setOpen(false);
    };
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') setOpen(false);
    };
    document.addEventListener('mousedown', onDown);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('mousedown', onDown);
      document.removeEventListener('keydown', onKey);
    };
  }, [open]);

  if (!me && others.length === 0) return null;

  // Solo: a dashed circle with the invite glyph and «SOLO TÚ» (the list adds nothing to say)
  if (others.length === 0) {
    return (
      <div
        className="border-border bg-surface flex h-11 items-center gap-2 rounded-full border pr-3 pl-1.5"
        data-testid="presence-solo"
        title={copy.soloHint}
      >
        <span className="border-control-border text-fg-muted flex size-8 items-center justify-center rounded-full border border-dashed">
          <UserPlus className="size-4" aria-hidden="true" />
        </span>
        <span className="label-mono">{copy.solo}</span>
      </div>
    );
  }

  const { shown, rest } = stackOf(me, others, MAX_AVATARS);
  return (
    <div ref={box} className="relative" data-testid="presence-stack">
      <button
        type="button"
        aria-expanded={open}
        aria-controls={panelId}
        aria-label={copy.open}
        onClick={() => setOpen((v) => !v)}
        className="border-border bg-surface hover:bg-surface-2 focus-visible:ring-accent flex h-11 items-center gap-2 rounded-full border pr-3 pl-1.5 outline-none focus-visible:ring-2"
      >
        <span className="flex items-center">
          {shown.map((p, i) => (
            <span
              key={p.user}
              className="rounded-full"
              style={{ marginLeft: i === 0 ? 0 : -8, boxShadow: '0 0 0 2px var(--bg)' }}
            >
              <PresenceAvatar
                id={p.user}
                name={p.name}
                image={p.image}
                color={p.color}
                ring={p.user === me?.user ? 'var(--accent)' : undefined}
                label={fmt(copy.avatarOf, { name: p.name })}
              />
            </span>
          ))}
          {rest > 0 ? (
            <span
              role="img"
              aria-label={fmt(copy.more, { n: rest })}
              className="bg-surface-2 text-fg-muted data-mono flex size-8 items-center justify-center rounded-full text-[0.6875rem]"
              style={{ marginLeft: -8, boxShadow: '0 0 0 2px var(--bg)' }}
            >
              +{rest}
            </span>
          ) : null}
        </span>
        <ChevronDown className="text-fg-muted size-4" aria-hidden="true" />
      </button>
      {open ? (
        <div
          id={panelId}
          role="dialog"
          aria-label={fmt(copy.header, { n: everyone.length })}
          className="border-border bg-surface absolute top-[calc(100%+0.5rem)] right-0 z-50 w-[22rem] rounded-lg border p-2 shadow-xl"
          data-testid="presence-panel"
        >
          <p className="label-mono px-2 pt-1 pb-2">{fmt(copy.header, { n: everyone.length })}</p>
          <ul className="m-0 flex list-none flex-col p-0">
            {everyone.map((p) => {
              const mine = p.user === me?.user;
              const line = describeActivity(activityOf(p), copy.activity, pageLabel);
              const followed = following === p.user;
              const hasView = Boolean(p.state.viewport);
              return (
                <li key={p.user} className="flex items-center gap-3 rounded-md px-2 py-2">
                  <PresenceAvatar
                    id={p.user}
                    name={p.name}
                    image={p.image}
                    color={p.color}
                    ring={mine ? 'var(--accent)' : undefined}
                    label={fmt(copy.avatarOf, { name: p.name })}
                  />
                  <span className="flex min-w-0 flex-1 flex-col">
                    <span className="truncate text-sm font-medium">
                      {mine ? fmt(copy.youTag, { name: p.name }) : p.name}
                    </span>
                    {line ? <span className="text-fg-muted truncate text-xs">{line}</span> : null}
                  </span>
                  {canFollow && !mine ? (
                    <button
                      type="button"
                      aria-pressed={followed}
                      aria-label={followed ? copy.unfollow : fmt(copy.followName, { name: p.name })}
                      title={hasView ? undefined : copy.noView}
                      disabled={!hasView && !followed}
                      onClick={() => {
                        onFollow?.(followed ? null : p.user);
                        setOpen(false);
                      }}
                      className="border-control-border text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border px-2.5 text-[0.8125rem] outline-none focus-visible:ring-2 disabled:opacity-50"
                    >
                      {followed ? (
                        <EyeOff className="size-4" aria-hidden="true" />
                      ) : (
                        <Eye className="size-4" aria-hidden="true" />
                      )}
                      {followed ? copy.unfollow : copy.follow}
                    </button>
                  ) : null}
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}
    </div>
  );
}
