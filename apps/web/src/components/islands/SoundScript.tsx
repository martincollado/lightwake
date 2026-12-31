// SPDX-License-Identifier: AGPL-3.0-or-later
// Sound page · the voice script beside the animatic monitor (E110j): every block's text in
// timeline order, the block and sentence being said lit up, a click on a block jumps there, and
// «Follow text» keeps the block being said in view as it plays.
import { Mic } from 'lucide-react';
import { useEffect, useId, useMemo, useRef, useState } from 'react';
import type { AudioVoice } from '../../lib/audio.ts';
import { formatDuration } from '../../lib/format.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { blockSaid, scriptBlocks, scriptPosition } from '../../lib/soundScript.ts';
import { cn } from '../../lib/utils.ts';
import { Switch } from '../ui/switch.tsx';
import type { ClockSubscribe } from './SoundMonitor.tsx';

type ScriptCopy = Messages['audio']['play']['script'];

export function SoundScript({
  voice,
  subscribe,
  onSeek,
  follow,
  onFollow,
  t,
  className,
}: {
  voice: readonly AudioVoice[];
  subscribe: ClockSubscribe;
  onSeek: (seconds: number) => void;
  follow: boolean;
  onFollow: (on: boolean) => void;
  t: ScriptCopy;
  className?: string;
}) {
  const followId = useId();
  const blocks = useMemo(() => scriptBlocks(voice), [voice]);
  const [seconds, setSeconds] = useState(0);
  // Re-render only when what is lit changes, not on every animation frame.
  const key = useRef('');
  useEffect(
    () =>
      subscribe((s) => {
        const p = scriptPosition(blocks, s);
        const said = blocks.filter((b) => blockSaid(b, s)).length;
        const next = `${p.active}|${p.sentence}|${p.focus}|${said}`;
        if (next !== key.current) {
          key.current = next;
          setSeconds(s);
        }
      }),
    [subscribe, blocks],
  );
  const pos = scriptPosition(blocks, seconds);

  const list = useRef<HTMLOListElement | null>(null);
  useEffect(() => {
    if (!follow || !pos.focus || !list.current) return;
    const el = list.current.querySelector<HTMLElement>(`[data-block="${pos.focus}"]`);
    if (!el) return;
    const reduce = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    list.current.scrollTo({
      top: Math.max(0, el.offsetTop - 8),
      behavior: reduce ? 'auto' : 'smooth',
    });
  }, [follow, pos.focus]);

  const index = pos.focus ? blocks.findIndex((b) => b.id === pos.focus) : -1;
  const focusBlock = index >= 0 ? blocks[index] : undefined;

  return (
    <section
      aria-label={t.label}
      className={cn(
        'grid min-h-0 grid-cols-[minmax(0,1fr)] grid-rows-[auto_minmax(0,1fr)] overflow-hidden rounded-md border border-border bg-bg',
        className,
      )}
    >
      <header className="flex items-center gap-3 border-b border-border px-3 py-2">
        <h3 className="label-mono min-w-0 flex-1 truncate text-[0.6875rem]">
          {t.label}
          {focusBlock ? (
            <span className="text-fg-muted">
              {' · '}
              {fmt(t.position, { code: focusBlock.code, n: blocks.length })}
            </span>
          ) : null}
        </h3>
        <div className="flex shrink-0 items-center gap-2 text-xs text-fg-muted">
          <span id={followId}>{t.follow}</span>
          <Switch
            checked={follow}
            onCheckedChange={onFollow}
            aria-labelledby={followId}
            title={t.followHint}
          />
        </div>
      </header>
      {blocks.length === 0 ? (
        <p className="p-3 text-sm text-fg-muted">{t.empty}</p>
      ) : (
        <ol ref={list} className="relative grid content-start gap-1 overflow-y-auto p-2">
          {blocks.map((b) => {
            const active = b.id === pos.active;
            const said = blockSaid(b, seconds);
            return (
              <li key={b.id} data-block={b.id}>
                <button
                  type="button"
                  disabled={b.at === null}
                  aria-current={active ? 'true' : undefined}
                  title={
                    b.at !== null
                      ? fmt(t.jump, { code: b.code, at: formatDuration(b.at) })
                      : undefined
                  }
                  onClick={() => b.at !== null && onSeek(b.at)}
                  className={cn(
                    'grid w-full gap-1 rounded-sm border-l-2 px-2.5 py-2 text-left outline-none transition-colors focus-visible:ring-2 focus-visible:ring-accent disabled:cursor-default',
                    active
                      ? 'border-accent bg-accent-soft'
                      : 'border-transparent enabled:hover:bg-surface-2',
                  )}
                >
                  <span className="data-mono flex flex-wrap items-center gap-2 text-[0.6875rem] text-fg-muted">
                    <span className={cn(active && 'text-accent')}>{b.code}</span>
                    <span>
                      {b.placed
                        ? `${formatDuration(b.placed.start_s)}–${formatDuration(b.placed.end_s)}`
                        : t.unplaced}
                    </span>
                    {b.who ? (
                      <span className="flex min-w-0 items-center gap-1 uppercase">
                        <Mic className="size-3 shrink-0" aria-hidden="true" />
                        <span className="truncate">{b.who}</span>
                      </span>
                    ) : null}
                  </span>
                  <span className="text-sm leading-relaxed">
                    {b.sentences.map((s, i) => (
                      <span
                        // biome-ignore lint/suspicious/noArrayIndexKey: sentences have no id and never reorder
                        key={i}
                        className={cn(
                          active
                            ? i < pos.sentence
                              ? 'text-fg-muted'
                              : i === pos.sentence
                                ? 'font-semibold text-fg'
                                : 'text-fg'
                            : said || !b.placed
                              ? 'text-fg-muted'
                              : 'text-fg',
                        )}
                      >
                        {i > 0 ? ' ' : ''}
                        {s.text}
                      </span>
                    ))}
                  </span>
                </button>
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
