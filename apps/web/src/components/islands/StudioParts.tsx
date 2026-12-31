// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · pieces shared by the four screens: the pautado list, the tab bar, cue states,
// the level bar, the waveform and the take header strip.
import {
  ArrowLeft,
  Circle,
  CircleCheck,
  Clapperboard,
  Layers,
  Mic,
  RotateCcw,
  SlidersHorizontal,
} from 'lucide-react';
import { type PointerEvent, useRef, useState } from 'react';
import { fmt, type Locale, plural } from '../../lib/i18n/index.ts';
import {
  activeTake,
  type FlatCue,
  formatTc,
  type StudioCue,
  type StudioView,
} from '../../lib/studio-api.ts';
import { meterFraction } from '../../lib/studio-prefs.ts';
import { type CounterState, formatProjectTc, formatTakeClock } from '../../lib/studio-room.ts';
import { type Screen, type Space, studioCrumbs, studioHref } from '../../lib/studioPaths.ts';
import { cn } from '../../lib/utils.ts';
import type { StudioCopy } from './StudioState.ts';
import { useWaveform } from './StudioState.ts';

export type { RoomTab, Screen, Space } from '../../lib/studioPaths.ts';
export { PATHS, studioHref } from '../../lib/studioPaths.ts';

export function StateLine({ cue, copy }: { cue: StudioCue; copy: StudioCopy }) {
  const t = copy.studio.state;
  const take = activeTake(cue);
  const n = take?.number ?? 0;
  switch (cue.state) {
    case 'chosen':
      return (
        <span className="label-mono text-ok flex items-center gap-1">
          <CircleCheck className="size-3" aria-hidden="true" />
          {fmt(t.chosen, { n })}
        </span>
      );
    case 'retake':
      return (
        <span className="label-mono text-warn flex items-center gap-1">
          <RotateCcw className="size-3" aria-hidden="true" />
          {t.retake}
        </span>
      );
    case 'recorded':
      return (
        <span className="label-mono text-info flex items-center gap-1">
          <Mic className="size-3" aria-hidden="true" />
          {t.recorded}
        </span>
      );
    case 'block_take':
      return (
        <span className="label-mono text-info flex items-center gap-1">
          <Layers className="size-3" aria-hidden="true" />
          {t.blockTake}
        </span>
      );
    default:
      return (
        <span className="label-mono flex items-center gap-1">
          <Circle className="size-3" aria-hidden="true" />
          {t.empty}
        </span>
      );
  }
}

const preview = (text: string, max = 30) =>
  text.length > max ? `${text.slice(0, max).trimEnd()}…` : text;

/** The pautado: blocks with their takes, state per take, the current one on `accent-soft`. */
export function StudioSidebar({
  view,
  current,
  onSelect,
  copy,
  locale,
  className,
}: {
  view: StudioView;
  current: string | null;
  onSelect: (code: string) => void;
  copy: StudioCopy;
  locale: Locale;
  className?: string;
}) {
  const t = copy.studio;
  const s = view.summary;
  return (
    <nav
      aria-label={t.pautado.label}
      className={cn('flex flex-col gap-1 overflow-y-auto', className)}
    >
      <div className="px-3 pb-2">
        <p className="label-mono">{plural(locale, t.pautado.title, s.cues)}</p>
        <p className="label-mono mt-1 normal-case tracking-normal">
          {fmt(t.pautado.summary, {
            chosen: s.chosen,
            retake: s.retake,
            block: s.block_take,
            empty: s.empty,
          })}
        </p>
      </div>
      {view.blocks.map((block) => {
        const many = block.cues.length > 1;
        return (
          <div key={block.id} className={cn(block.alternative_of && 'ml-3')}>
            {many || block.alternative_of ? (
              <p className="label-mono px-3 pt-3 pb-1">
                {block.alternative_of
                  ? fmt(t.pautado.alternative, { code: block.code })
                  : plural(locale, t.pautado.blockTakes, block.cues.length, { code: block.code })}
              </p>
            ) : null}
            {block.cues.map((cue) => (
              <button
                key={cue.id}
                type="button"
                aria-current={cue.code === current ? 'true' : undefined}
                onClick={() => onSelect(cue.code)}
                className={cn(
                  'flex w-full items-start gap-3 rounded-md px-3 py-2 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  cue.code === current
                    ? 'bg-accent-soft border-accent border-l-2'
                    : 'hover:bg-surface-2',
                )}
              >
                <span className="data-mono text-fg-muted w-10 shrink-0 pt-0.5 text-[0.6875rem]">
                  {cue.code}
                </span>
                <span className="min-w-0">
                  <span className="block truncate text-[0.8125rem]">{preview(cue.text)}</span>
                  <StateLine cue={cue} copy={copy} />
                </span>
              </button>
            ))}
          </div>
        );
      })}
    </nav>
  );
}

/**
 * The three spaces as a segmented switcher (E110): plain links, so each space is its own page and
 * the cue travels in the URL. At 390 px it takes the full width under the title. Sonido draws it
 * too, with no space current, so each space is one click from there.
 */
export function SpaceSwitcher({
  slug,
  active,
  take,
  copy,
  className,
}: {
  slug: string;
  active: Space | null;
  take: string | null;
  copy: Pick<StudioCopy, 'studio'>;
  className?: string;
}) {
  const t = copy.studio.spaces;
  const items: { space: Space; screen: Screen; label: string; short: string; icon: typeof Mic }[] =
    [
      { space: 'cabin', screen: 'reader', label: t.cabin, short: t.cabin, icon: Mic },
      {
        space: 'room',
        screen: 'takes',
        label: t.room,
        short: t.roomShort,
        icon: SlidersHorizontal,
      },
      { space: 'pase', screen: 'pase', label: t.pase, short: t.pase, icon: Clapperboard },
    ];
  return (
    <nav
      aria-label={t.switcherLabel}
      className={cn(
        'border-border bg-surface-2/60 grid w-full min-w-0 grid-cols-3 items-stretch gap-1 rounded-lg border p-1 sm:inline-grid sm:w-auto',
        className,
      )}
    >
      {items.map(({ space, screen, label, short, icon: Icon }) => (
        <a
          key={space}
          href={studioHref(slug, screen, take)}
          aria-current={space === active ? 'page' : undefined}
          aria-label={label}
          className={cn(
            'flex min-h-9 shrink-0 items-center justify-center gap-2 rounded-md px-3 text-center text-[0.8125rem] leading-tight outline-none focus-visible:ring-2 focus-visible:ring-accent sm:px-4 sm:whitespace-nowrap',
            space === active
              ? 'bg-bg border-control-border border font-medium text-fg'
              : 'text-fg-muted hover:text-fg',
          )}
        >
          <Icon className={cn('size-4', space === active && 'text-accent')} aria-hidden="true" />
          <span className="sm:hidden" aria-hidden="true">
            {short}
          </span>
          <span className="hidden sm:inline" aria-hidden="true">
            {label}
          </span>
        </a>
      ))}
    </nav>
  );
}

/**
 * The top bar of the three spaces: back, breadcrumb (project › Sonido) and title on the left, the switcher in the centre
 * (full width under the title on a phone) and the space's own actions on the right.
 */
export function StudioHeader({
  slug,
  view,
  title,
  switcher,
  copy,
  children,
}: {
  slug: string;
  view: StudioView;
  title: string;
  switcher: React.ReactNode;
  copy: StudioCopy;
  children?: React.ReactNode;
}) {
  const crumbs = studioCrumbs(slug);
  return (
    <header className="border-border grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-3 border-b px-4 py-3 sm:px-5 xl:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
      <div className="flex min-w-0 items-center gap-2 sm:gap-3">
        <a
          href={`/p/${encodeURIComponent(slug)}/sonido`}
          aria-label={copy.studio.spaces.backToSound}
          className="text-fg-muted hover:text-fg shrink-0 rounded-md p-2 outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ArrowLeft className="size-4" aria-hidden="true" />
        </a>
        <div className="min-w-0">
          <nav aria-label={copy.common.breadcrumb} className="hidden min-w-0 sm:block">
            <ol className="label-mono flex min-w-0 items-center gap-1.5">
              <li className="min-w-0 truncate">
                <a
                  href={crumbs.project}
                  className="hover:text-fg rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {view.project.title}
                </a>
              </li>
              <li aria-hidden="true" className="shrink-0">
                ›
              </li>
              <li className="shrink-0">
                <a
                  href={crumbs.sound}
                  className="hover:text-fg rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-accent"
                >
                  {copy.studio.spaces.soundCrumb}
                </a>
              </li>
            </ol>
          </nav>
          <h1 className="truncate text-base">{title}</h1>
        </div>
      </div>
      <div className="col-span-2 row-start-2 xl:col-span-1 xl:col-start-2 xl:row-start-1">
        {switcher}
      </div>
      <div className="col-start-2 row-start-1 flex min-w-0 flex-wrap items-center justify-end gap-2 xl:col-start-3">
        {children}
      </div>
    </header>
  );
}

const STATE_DOT: Record<CounterState, string> = {
  standby: 'bg-fg-muted',
  preroll: 'bg-warn',
  recording: 'bg-destructive',
  listening: 'bg-accent',
  playing: 'bg-ok',
};

/**
 * The cutting-room counter (E110 «Contador de sala»): the project TC at 25 fps, the seconds to the
 * entry in `accent`, the take clock and the state pill. It is ALWAYS dark: its own `data-theme`
 * scope carries the dark tokens, so no colour here is hard-coded. Only the pill is announced;
 * the running numbers are not.
 */
export function RoomCounter({
  time,
  fps,
  state,
  enters,
  takeCode,
  takeLength,
  takeClock,
  leftLabel,
  left,
  copy,
  locale,
  compact = false,
  className,
}: {
  /** Project time in seconds (null shows dashes). */
  time: number | null;
  fps: number;
  state: CounterState;
  /** Seconds to the entry, or null when it does not apply (the pase, the sala). */
  enters: number | null;
  takeCode: string;
  takeLength: number | null;
  /** The take clock in seconds from the take start, or null to show the code only. */
  takeClock: number | null;
  /** Label and seconds of «Queda del take» (the pase and the sala show it instead of the entry). */
  leftLabel?: string;
  left?: number | null;
  copy: StudioCopy;
  locale: Locale;
  compact?: boolean;
  className?: string;
}) {
  const t = copy.studio.spaces.counter;
  const sep = locale === 'es' ? ',' : '.';
  const seconds = (v: number) =>
    `${(Math.round(Math.max(0, v) * 10) / 10).toFixed(1).replace('.', sep)} s`;
  const value = 'data-mono mt-1 text-[1.4rem] leading-none sm:text-[1.9rem]';
  return (
    <section
      data-theme="dark"
      aria-label={t.label}
      className={cn(
        'bg-bg text-fg border-border flex flex-wrap items-center gap-x-6 gap-y-3 rounded-lg border px-4 py-3 sm:px-6 sm:py-4',
        className,
      )}
    >
      <div className="min-w-0">
        <p className="label-mono">{fmt(t.tc, { fps })}</p>
        <p
          className={cn(
            'data-mono mt-2 leading-none font-medium tracking-tight',
            compact
              ? 'text-[1.6rem] sm:text-[1.9rem]'
              : 'text-[1.9rem] sm:text-[2.75rem] xl:text-[3.5rem]',
          )}
        >
          {formatProjectTc(time, fps)}
        </p>
      </div>
      <div className="border-border hidden h-12 self-center border-l sm:block" aria-hidden="true" />
      {enters !== null ? (
        <div>
          <p className="label-mono">{t.entersIn}</p>
          <p className={cn(value, 'text-accent')}>{seconds(enters)}</p>
        </div>
      ) : null}
      {leftLabel && left !== null && left !== undefined ? (
        <div>
          <p className="label-mono">{leftLabel}</p>
          <p className={cn(value, 'text-accent')}>{seconds(left)}</p>
        </div>
      ) : null}
      <div>
        <p className="label-mono">
          {takeLength !== null
            ? fmt(t.take, {
                code: takeCode,
                d: (Math.round(takeLength * 10) / 10).toFixed(1).replace('.', sep),
              })
            : t.takeShort}
        </p>
        <p className={value}>
          {takeClock !== null ? formatTakeClock(takeClock, locale) : takeCode}
        </p>
      </div>
      <span
        role="status"
        className="label-mono border-control-border text-fg ml-auto flex items-center gap-2 rounded-md border px-3 py-1.5"
      >
        <span className={cn('size-2 rounded-full', STATE_DOT[state])} aria-hidden="true" />
        {t.states[state]}
      </span>
    </section>
  );
}

/** Bar from −60 to 0 dBFS with a peak hold and the clip band at the end. */
export function LevelBar({
  peakDb,
  holdDb,
  thin = false,
  warn = false,
  label,
}: {
  peakDb: number;
  holdDb?: number;
  thin?: boolean;
  warn?: boolean;
  label: string;
}) {
  const fill = meterFraction(peakDb);
  const tone = warn || peakDb >= -3 ? (peakDb >= -0.1 ? 'bg-destructive' : 'bg-warn') : 'bg-ok';
  return (
    // biome-ignore lint/a11y/useSemanticElements: a styled bar, <meter> cannot take this look
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={-60}
      aria-valuemax={0}
      aria-valuenow={Math.round(Math.max(-60, peakDb))}
      className={cn(
        'bg-surface-2 relative w-full overflow-hidden rounded-sm',
        thin ? 'h-1' : 'h-3.5',
      )}
    >
      <div className={cn('h-full', tone)} style={{ width: `${fill * 100}%` }} />
      {holdDb !== undefined && holdDb > -60 ? (
        <div
          className="bg-fg absolute top-0 h-full w-0.5"
          style={{ left: `${meterFraction(holdDb) * 100}%` }}
        />
      ) : null}
    </div>
  );
}

export function Waveform({
  assetId,
  className,
  progress,
  selection,
  onSelect,
  label,
}: {
  assetId: string | null;
  className?: string;
  /** 0..1, the played part is drawn in `accent`. */
  progress?: number;
  /** A chosen range as fractions 0..1 of the file, drawn in `accent` over `accent-soft`. */
  selection?: [number, number] | null;
  /** When given, dragging over the waveform chooses a range (fractions of the file). */
  onSelect?: (from: number, to: number) => void;
  label?: string;
}) {
  const peaks = useWaveform(assetId);
  const bars = peaks ?? Array.from({ length: 90 }, () => 0.04);
  const drag = useRef<number | null>(null);
  const [live, setLive] = useState<[number, number] | null>(null);
  const shown = live ?? selection ?? null;
  const at = (e: PointerEvent<SVGSVGElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.min(1, Math.max(0, (e.clientX - r.left) / r.width));
  };
  const svg = (
    <svg
      viewBox="0 0 180 32"
      preserveAspectRatio="none"
      aria-hidden={onSelect ? undefined : 'true'}
      aria-label={onSelect ? label : undefined}
      role={onSelect ? 'img' : undefined}
      className={cn('h-8 w-full', onSelect && 'cursor-text touch-none', className)}
      onPointerDown={
        onSelect
          ? (e) => {
              e.stopPropagation();
              e.currentTarget.setPointerCapture(e.pointerId);
              drag.current = at(e);
              setLive([drag.current, drag.current]);
            }
          : undefined
      }
      onPointerMove={
        onSelect
          ? (e) => {
              if (drag.current === null) return;
              const x = at(e);
              setLive([Math.min(drag.current, x), Math.max(drag.current, x)]);
            }
          : undefined
      }
      onPointerUp={
        onSelect
          ? (e) => {
              if (drag.current === null) return;
              const x = at(e);
              const a = Math.min(drag.current, x);
              const b = Math.max(drag.current, x);
              drag.current = null;
              setLive(null);
              onSelect(a, b);
            }
          : undefined
      }
      onClick={onSelect ? (e) => e.stopPropagation() : undefined}
    >
      {shown && shown[1] > shown[0] ? (
        <rect
          x={shown[0] * 180}
          y={0}
          width={(shown[1] - shown[0]) * 180}
          height={32}
          className="fill-accent-soft"
        />
      ) : null}
      {bars.map((p, i) => {
        const h = Math.max(1, p * 30);
        const f = i / bars.length;
        const played = progress !== undefined && f <= progress;
        const picked = shown !== null && f >= shown[0] && f <= shown[1] && shown[1] > shown[0];
        return (
          <rect
            // biome-ignore lint/suspicious/noArrayIndexKey: bars are positional
            key={i}
            x={i * 2}
            y={16 - h / 2}
            width={1.2}
            height={h}
            className={played || picked ? 'fill-accent' : peaks ? 'fill-fg-muted' : 'fill-border'}
          />
        );
      })}
    </svg>
  );
  return svg;
}

/** "TAKE V7.2 · TCR 02:51,6 → 03:01,4 · NARRADOR · MARTIN" */
export function TakeHeader({
  flat,
  locale,
  copy,
}: {
  flat: FlatCue;
  locale: Locale;
  copy: StudioCopy;
}) {
  const t = copy.studio;
  const { cue } = flat;
  const speaker = cue.speaker ?? cue.voice_narrator?.name;
  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <span className="text-[0.9375rem] font-medium">{fmt(t.take.label, { code: cue.code })}</span>
      <span className="data-mono text-[0.75rem]">
        {t.take.tcr} {formatTc(cue.tc_in_s, locale)} → {formatTc(cue.tc_out_s, locale)}
        {cue.tc_estimated ? <span className="text-fg-muted"> {t.take.estimated}</span> : null}
      </span>
      {speaker ? (
        <span className="label-mono">
          {fmt(copy.narrator?.voiceOf ?? '{name}', { name: speaker })}
          {!cue.speaker && cue.narrator_source === 'project' && copy.narrator
            ? ` · ${copy.narrator.fromProjectTag}`
            : ''}
        </span>
      ) : null}
    </div>
  );
}

export const clock = (n: number | null | undefined, locale: Locale) => formatTc(n, locale);

const CUE_DOT: Record<string, string> = {
  chosen: 'bg-ok',
  retake: 'bg-warn',
  recorded: 'bg-info',
  block_take: 'bg-info',
  empty: 'bg-fg-muted',
};

/** One line of the cabin's pautado: «V7.2 ● Grabando · toma 4». `recordingCode` marks the live one. */
function cueStateText(cue: StudioCue, copy: StudioCopy, recording: boolean) {
  const t = copy.studio;
  const take = activeTake(cue);
  if (recording)
    return fmt(t.spaces.cabinUi.listRecording, { n: take?.number ?? cue.takes.length + 1 });
  if (cue.state === 'chosen') {
    return fmt(
      take?.source === 'generated' ? t.spaces.cabinUi.listChosenAi : t.spaces.cabinUi.listChosen,
      { n: take?.number ?? 0 },
    );
  }
  return cue.state === 'block_take' ? t.state.blockTake : t.state[cue.state];
}

/** The cabin's guion pautado: code, a state dot and what the cue is up to (E110a). */
export function ScriptList({
  view,
  current,
  recordingCode,
  onSelect,
  copy,
  locale,
  className,
}: {
  view: StudioView;
  current: string | null;
  recordingCode: string | null;
  onSelect: (code: string) => void;
  copy: StudioCopy;
  locale: Locale;
  className?: string;
}) {
  const t = copy.studio;
  return (
    <nav
      aria-label={t.pautado.label}
      className={cn('flex flex-col gap-1 overflow-y-auto', className)}
    >
      <p className="label-mono px-3 pb-2">{plural(locale, t.pautado.title, view.summary.cues)}</p>
      {view.blocks
        .flatMap((b) => b.cues)
        .map((cue) => {
          const recording = recordingCode === cue.code;
          return (
            <button
              key={cue.id}
              type="button"
              aria-current={cue.code === current ? 'true' : undefined}
              onClick={() => onSelect(cue.code)}
              className={cn(
                'flex w-full items-center gap-3 rounded-md px-3 py-2 text-left text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent',
                cue.code === current ? 'bg-accent-soft' : 'hover:bg-surface-2',
              )}
            >
              <span className="data-mono text-fg w-10 shrink-0 text-[0.75rem]">{cue.code}</span>
              <span
                aria-hidden="true"
                className={cn(
                  'size-2 shrink-0 rounded-full',
                  recording ? 'bg-destructive' : (CUE_DOT[cue.state] ?? 'bg-fg-muted'),
                )}
              />
              <span className="text-fg-muted min-w-0 truncate">
                {cueStateText(cue, copy, recording)}
              </span>
            </button>
          );
        })}
    </nav>
  );
}

/** The booth's vertical VU: the level fills from the bottom, green, then warn, then destructive. */
export function VerticalLevel({ peakDb, label }: { peakDb: number; label: string }) {
  const fill = meterFraction(peakDb);
  const tone = peakDb >= -0.1 ? 'bg-destructive' : peakDb >= -9 ? 'bg-warn' : 'bg-ok';
  return (
    // biome-ignore lint/a11y/useSemanticElements: a styled bar, <meter> cannot take this look
    <div
      role="meter"
      aria-label={label}
      aria-valuemin={-60}
      aria-valuemax={0}
      aria-valuenow={Math.round(Math.max(-60, peakDb))}
      className="bg-surface-2 relative flex h-full min-h-40 w-3 items-end overflow-hidden rounded-sm"
    >
      <div className={cn('w-full', tone)} style={{ height: `${fill * 100}%` }} />
    </div>
  );
}
