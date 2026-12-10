// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · the animatic stage (the frame of the shot under the playhead), the recording
// range bar (tramo) and the mini timeline of the mix around a take, plus the block warnings.
import { Film, TriangleAlert } from 'lucide-react';
import type { ReactNode } from 'react';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import {
  formatTc,
  frameUrl,
  localizeWarning,
  miniWindow,
  type StudioCue,
  type StudioSpan,
  type StudioTake,
  type StudioView,
  spanRect,
  type TimedShot,
  type Tramo,
  tramoFractions,
} from '../../lib/studio-api.ts';
import { cn } from '../../lib/utils.ts';
import type { StudioCopy } from './StudioState.ts';

/** The frame (viñeta) of a shot with its chips; overlays (countdown, streamer) go in `children`. */
export function Stage({
  shot,
  time,
  suffix,
  copy,
  locale,
  small = false,
  children,
}: {
  shot: TimedShot | null;
  time: number;
  /** Extra text after the shot chip, such as "Pre-roll". */
  suffix?: string;
  /** Only the stage strings: the sound page passes them without the rest of the studio copy. */
  copy: { studio: Pick<StudioCopy['studio'], 'stage'> };
  locale: Locale;
  small?: boolean;
  children?: ReactNode;
}) {
  const t = copy.studio.stage;
  const chip = shot
    ? shot.place
      ? fmt(t.shot, { code: shot.code, place: shot.place })
      : fmt(t.shotNoPlace, { code: shot.code })
    : t.noShot;
  return (
    <div
      className={cn(
        // Never taller than the viewport leaves room for: the take text must stay in view (T50).
        'bg-surface-2 border-border relative mx-auto aspect-video w-full max-w-[calc((100dvh-540px)*16/9)] overflow-hidden rounded-lg border',
        small && 'max-w-[54rem]',
      )}
    >
      {shot?.frame_asset_id ? (
        <img
          src={frameUrl(shot.frame_asset_id, small ? 960 : 1280)}
          alt={fmt(t.frameAlt, { code: shot.code })}
          className="absolute inset-0 size-full object-cover"
          draggable={false}
        />
      ) : (
        <div className="text-fg-muted absolute inset-0 flex items-center justify-center">
          <p className="label-mono">{shot ? fmt(t.noFrame, { code: shot.code }) : t.noShot}</p>
        </div>
      )}
      <span className="data-mono absolute top-3 left-3 flex max-w-[calc(100%-6.5rem)] items-center gap-2 rounded bg-[#0A0A0ACC] px-2 py-1 text-[0.6875rem] tracking-wider text-tl-fg uppercase">
        <Film className="size-3 shrink-0" aria-hidden="true" />
        <span className="truncate">{suffix ? `${chip} · ${suffix}` : chip}</span>
      </span>
      <span className="data-mono absolute top-3 right-3 shrink-0 rounded bg-[#0A0A0ACC] px-2 py-1 text-sm text-tl-fg">
        {formatTc(time, locale)}
      </span>
      {children}
    </div>
  );
}

/** Pre-roll, take range, tail and playhead (E50). `now` is null when nothing is running. */
export function TramoBar({
  tramo,
  now,
  cueCode,
  copy,
  locale,
}: {
  tramo: Tramo;
  now: number | null;
  cueCode: string;
  copy: StudioCopy;
  locale: Locale;
}) {
  const t = copy.studio.tramo;
  const f = tramoFractions(tramo, now ?? tramo.startS);
  const pre = Math.round((tramo.tcIn - tramo.startS) * 10) / 10;
  const tail = Math.round((tramo.endS - tramo.tcOut) * 10) / 10;
  return (
    <div>
      <div
        role="img"
        aria-label={fmt(t.summary, {
          pre,
          from: formatTc(tramo.tcIn, locale),
          to: formatTc(tramo.tcOut, locale),
          tail,
          now: formatTc(now ?? tramo.startS, locale),
        })}
        className="bg-surface-2 relative h-3 w-full overflow-hidden rounded-sm"
      >
        <div
          className="bg-tl-voice absolute top-0 h-full"
          style={{ left: `${f.enter * 100}%`, width: `${(f.exit - f.enter) * 100}%` }}
        />
        {now !== null ? (
          <div
            className="bg-accent absolute top-0 h-full w-0.5"
            style={{ left: `${f.now * 100}%` }}
          />
        ) : null}
      </div>
      <div className="@container">
        <div className="label-mono relative mt-1 grid grid-cols-2 gap-x-4 gap-y-1 whitespace-nowrap normal-case tracking-normal @xl:flex @xl:justify-between">
          <span>
            {formatTc(tramo.startS, locale)} · {fmt(t.preroll, { s: pre })}
          </span>
          <span>
            {formatTc(tramo.tcIn, locale)} · {fmt(t.enters, { cue: cueCode })}
          </span>
          <span>
            {formatTc(tramo.tcOut, locale)} · {t.exits}
          </span>
          <span>
            {formatTc(tramo.endS, locale)} · {t.tail} {tail} s
          </span>
        </div>
      </div>
    </div>
  );
}

function Lane({
  label,
  spans,
  window,
  color,
}: {
  label: string;
  spans: { start_s: number; end_s: number; label: string }[];
  window: { from: number; to: number };
  color: string;
}) {
  return (
    <div className="grid grid-cols-[6rem_minmax(0,1fr)] items-center gap-3">
      <span className="label-mono">{label}</span>
      <div className="bg-surface-2/60 relative h-7 overflow-hidden rounded-sm">
        {spans.map((span) => {
          const rect = spanRect(span.start_s, span.end_s, window);
          if (!rect) return null;
          return (
            <div
              key={`${span.start_s}-${span.label}`}
              className={cn('absolute top-0 flex h-full items-center overflow-hidden px-2', color)}
              style={{ left: `${rect.left}%`, width: `${rect.width}%` }}
              title={span.label}
            >
              <span className="data-mono truncate text-[0.6875rem] uppercase text-tl-fg">
                {span.label}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** A1 take clip, A3/A5 ambience, A4 music and the playhead around a cue (E52). */
export function MiniTimeline({
  view,
  cue,
  take,
  playhead,
  copy,
  locale,
  clipLabel,
}: {
  view: StudioView;
  cue: StudioCue;
  /** Replaces the default clip label (e.g. when A1 shows the block's take). */
  clipLabel?: string;
  /** The take shown on A1: the one playing, else the chosen one. */
  take: StudioTake | null;
  playhead: number;
  copy: StudioCopy;
  locale: Locale;
}) {
  const t = copy.studio.mini;
  if (cue.tc_in_s === null || cue.tc_out_s === null) return null;
  const window = miniWindow(cue.tc_in_s, cue.tc_out_s, view.project.duration_s);
  const voice: StudioSpan[] = take?.placed
    ? [
        {
          start_s: take.placed.start_s,
          end_s: take.placed.end_s,
          label: clipLabel ?? fmt(t.clip, { code: cue.code, n: take.number ?? 0 }),
        },
      ]
    : [];
  const ambience = view.ambience ?? [];
  const head = spanRect(playhead, playhead + 1e-6, window)?.left ?? null;
  const ticks = [window.from, cue.tc_in_s, cue.tc_out_s, window.to];
  return (
    // biome-ignore lint/a11y/useSemanticElements: a labelled set of lanes, not a form fieldset
    <div role="group" aria-label={t.label} className="space-y-2">
      <div className="relative space-y-2">
        <Lane label={t.a1} spans={voice} window={window} color="bg-tl-voice" />
        <Lane
          label={t.a3}
          spans={ambience.filter((s) => s.lane === 'A3')}
          window={window}
          color="bg-tl-ambience"
        />
        <Lane label={t.a4} spans={view.music ?? []} window={window} color="bg-tl-music" />
        <Lane
          label={t.a5}
          spans={ambience.filter((s) => s.lane === 'A5')}
          window={window}
          color="bg-tl-ambience"
        />
        {head !== null ? (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute inset-y-0 right-0 left-[6.75rem]"
          >
            <div className="bg-accent absolute inset-y-0 w-0.5" style={{ left: `${head}%` }} />
          </div>
        ) : null}
      </div>
      <div className="grid grid-cols-[6rem_minmax(0,1fr)] gap-3">
        <span />
        <div>
          <p className="label-mono flex justify-between normal-case tracking-normal">
            <span>{formatTc(ticks[0], locale)}</span>
            <span>{`${formatTc(ticks[1], locale)} ${t.entry}`}</span>
            <span>{`${formatTc(ticks[2], locale)} ${t.exit}`}</span>
            <span>{formatTc(ticks[3], locale)}</span>
          </p>
        </div>
      </div>
      {!take ? <p className="text-fg-muted text-[0.8125rem]">{t.noClip}</p> : null}
    </div>
  );
}

/** What the server warns about for a block, in the interface language. */
export function BlockWarnings({ warnings, copy }: { warnings: string[]; copy: StudioCopy }) {
  if (warnings.length === 0) return null;
  const t = copy.studio.warnings;
  return (
    <div className="border-warn flex items-start gap-3 rounded-md border px-4 py-2 text-sm">
      <TriangleAlert className="text-warn mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <div>
        <p className="label-mono text-warn">{t.title}</p>
        <ul className="mt-1 space-y-0.5">
          {warnings.map((w) => (
            <li key={w}>{localizeWarning(w, t)}</li>
          ))}
        </ul>
      </div>
    </div>
  );
}
