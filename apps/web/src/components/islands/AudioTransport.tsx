// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · The transport bar: play or pause, back to the start, the clock, what is being heard
// (project layers or the reference mix), follow-the-playhead and the player's messages.
import { Crosshair, Loader2, Pause, Play, Square } from 'lucide-react';
import { formatTransport } from '../../lib/audioPlayback.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { fmt } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import type { Player } from './useAudioPlayer.ts';

export function AudioTransport({
  t,
  player,
  duration,
  readoutRef,
  follow,
  onFollow,
  hasMix,
  className,
}: {
  t: Messages['audio'];
  player: Player;
  duration: number;
  readoutRef: React.RefObject<HTMLOutputElement | null>;
  follow: boolean;
  onFollow: (next: boolean) => void;
  hasMix: boolean;
  /** Inside the sound desk the transport is a band of the card, not a card of its own. */
  className?: string;
}) {
  const p = t.play.transport;
  const busy = player.status === 'playing' || player.status === 'loading';
  const message =
    player.loading !== null
      ? fmt(p.loading, player.loading)
      : player.problem === 'nothing'
        ? p.nothing
        : player.problem === 'mix'
          ? p.mixMissing
          : player.problem === 'failed'
            ? p.failed
            : player.skipped > 0
              ? fmt(p.partial, { n: player.skipped })
              : null;
  const isError = player.problem !== null;
  return (
    <fieldset
      className={cn(
        'm-0 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-2 rounded-lg border border-border bg-surface px-3 py-2',
        className,
      )}
    >
      <legend className="sr-only">{p.label}</legend>
      <Button
        data-transport="play"
        aria-label={busy ? p.pause : p.play}
        aria-pressed={busy}
        title={`${busy ? p.pause : p.play} (␣)`}
        onClick={player.toggle}
      >
        {player.status === 'loading' ? (
          <Loader2 className="animate-spin motion-reduce:animate-none" aria-hidden="true" />
        ) : busy ? (
          <Pause aria-hidden="true" />
        ) : (
          <Play aria-hidden="true" />
        )}
        {busy ? p.pause : p.play}
      </Button>
      <Button
        variant="outline"
        size="icon"
        aria-label={p.stop}
        title={p.stop}
        disabled={player.status === 'idle' && player.position === 0}
        onClick={player.stop}
      >
        <Square aria-hidden="true" />
      </Button>
      <p className="data-mono text-sm">
        <span className="sr-only">{p.position}: </span>
        <output ref={readoutRef} className="text-fg" />
        <span className="text-fg-muted"> / {formatTransport(duration)}</span>
      </p>
      {hasMix ? (
        <fieldset className="flex items-center gap-1 border-0 p-0">
          <legend className="sr-only">{p.modeLabel}</legend>
          {(['layers', 'mix'] as const).map((m) => (
            <Button
              key={m}
              size="sm"
              variant={player.mode === m ? 'default' : 'outline'}
              aria-pressed={player.mode === m}
              onClick={() => player.setMode(m)}
            >
              {m === 'layers' ? p.modeLayers : p.modeMix}
            </Button>
          ))}
        </fieldset>
      ) : null}
      <Button
        variant="outline"
        size="sm"
        className="ml-auto"
        aria-pressed={follow}
        title={p.followHint}
        onClick={() => onFollow(!follow)}
      >
        <Crosshair aria-hidden="true" />
        {p.follow}
      </Button>
      <p
        role={isError ? 'alert' : 'status'}
        className={cn(
          'basis-full text-xs empty:hidden',
          isError || player.skipped > 0 ? 'text-warn' : 'text-fg-muted',
        )}
      >
        {message}
      </p>
    </fieldset>
  );
}
