// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · pieces shared by the four screens: the pautado list, the tab bar, cue states,
// the level bar, the waveform and the take header strip.
import {
  ArrowLeft,
  Circle,
  CircleCheck,
  Eye,
  Layers,
  Mic,
  RotateCcw,
  ScrollText,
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
import { cn } from '../../lib/utils.ts';
import type { StudioCopy } from './StudioState.ts';
import { useWaveform } from './StudioState.ts';

export type Screen = 'reader' | 'takes' | 'direction' | 'room';

export const PATHS: Record<Screen, string> = {
  reader: 'estudio',
  takes: 'estudio/tomas',
  direction: 'estudio/direccion',
  room: 'estudio/sala',
};

export const studioHref = (slug: string, screen: Screen, take?: string | null) =>
  `/p/${encodeURIComponent(slug)}/${PATHS[screen]}${take ? `?take=${encodeURIComponent(take)}` : ''}`;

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

/** Screen switcher: plain links, so each screen is its own page and the take travels in the URL. */
export function StudioTabs({
  slug,
  active,
  take,
  takeCount,
  copy,
}: {
  slug: string;
  active: Screen;
  take: string | null;
  takeCount?: number;
  copy: StudioCopy;
}) {
  const t = copy.studio.tabs;
  const items: { screen: Screen; label: string; icon: typeof Mic }[] = [
    { screen: 'reader', label: t.reader, icon: ScrollText },
    { screen: 'takes', label: takeCount ? fmt(t.takesN, { n: takeCount }) : t.takes, icon: Layers },
    { screen: 'direction', label: t.direction, icon: Eye },
    { screen: 'room', label: t.room, icon: SlidersHorizontal },
  ];
  return (
    <nav
      aria-label={t.label}
      className="border-border bg-surface-2/60 grid w-full min-w-0 grid-cols-4 items-stretch gap-1 rounded-lg border p-1 sm:flex sm:w-auto sm:items-center sm:overflow-x-auto"
    >
      {items.map(({ screen, label, icon: Icon }) => (
        <a
          key={screen}
          href={studioHref(slug, screen, take)}
          aria-current={screen === active ? 'page' : undefined}
          className={cn(
            'flex min-h-8 shrink-0 items-center justify-center gap-2 rounded-md px-1.5 text-center text-[0.75rem] leading-tight outline-none sm:px-3 sm:text-[0.8125rem] sm:whitespace-nowrap focus-visible:ring-2 focus-visible:ring-accent',
            screen === active
              ? 'bg-bg border-control-border border text-fg'
              : 'text-fg-muted hover:text-fg',
          )}
        >
          <Icon className="hidden size-4 sm:block" aria-hidden="true" />
          {label}
        </a>
      ))}
    </nav>
  );
}

export function StudioHeader({
  slug,
  view,
  title,
  kicker,
  children,
}: {
  slug: string;
  view: StudioView;
  title: string;
  kicker: string;
  children?: React.ReactNode;
}) {
  return (
    <header className="border-border flex flex-wrap items-center justify-between gap-3 border-b px-5 py-3">
      <div className="flex items-center gap-3">
        <a
          href={`/p/${encodeURIComponent(slug)}/sonido`}
          aria-label={kicker}
          className="text-fg-muted hover:text-fg rounded-md p-2 outline-none focus-visible:ring-2 focus-visible:ring-accent"
        >
          <ArrowLeft className="size-4" aria-hidden="true" />
        </a>
        <div>
          <p className="label-mono">{`${view.project.title} · ${kicker}`}</p>
          <h1 className="text-base">{title}</h1>
        </div>
      </div>
      <div className="flex max-w-full min-w-0 flex-wrap items-center gap-2">{children}</div>
    </header>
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
  return (
    <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
      <span className="text-[0.9375rem] font-medium">{fmt(t.take.label, { code: cue.code })}</span>
      <span className="data-mono text-[0.75rem]">
        {t.take.tcr} {formatTc(cue.tc_in_s, locale)} → {formatTc(cue.tc_out_s, locale)}
        {cue.tc_estimated ? <span className="text-fg-muted"> {t.take.estimated}</span> : null}
      </span>
      {cue.speaker ? <span className="label-mono">{cue.speaker}</span> : null}
    </div>
  );
}

export const clock = (n: number | null | undefined, locale: Locale) => formatTc(n, locale);
