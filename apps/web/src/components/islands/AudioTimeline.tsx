// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · Audio timeline (video projects). Five lanes (voice, real sound, ambience 1, music,
// ambience 2) under a ruler of shots, with no-music / silence / real-sound spans, markers, the
// placed voice of each block and the music envelope, a transport to listen to it (Web Audio),
// waveforms inside the clips and mute / solo per lane. Every clip is a button: Tab walks the
// lanes, Enter selects, the detail edits. Space plays and pauses; the ruler seeks.
import {
  Ban,
  Flag,
  Maximize2,
  MicOff,
  Music,
  Sparkles,
  Star,
  StickyNote,
  Type,
  VolumeX,
  Waves,
  ZoomIn,
  ZoomOut,
} from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError, browserApi } from '../../lib/api.ts';
import {
  box,
  DEFAULT_ZOOM,
  envelopePoints,
  LANES,
  type Lane,
  type MarkerKind,
  markerTone,
  type SpanKind,
  type AudioTimeline as Timeline,
  tickStep,
  ticks,
  ZOOM_STEPS,
} from '../../lib/audio.ts';
import {
  defaultMusicPrompt,
  defaultMusicSeconds,
  defaultSfxPrompt,
  defaultSfxSeconds,
} from '../../lib/audioGenerate.ts';
import { followScroll, formatTransport, seekTime } from '../../lib/audioPlayback.ts';
import { formatDuration, formatNumber } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave } from '../../lib/leaveGuard.ts';
import { withProjectNarrator } from '../../lib/narratorVoice.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import {
  type AudioCopy,
  CuePanel,
  type Listen,
  NewSegmentButton,
  SegmentPanel,
  SideArea,
  VoicePanel,
} from './AudioPanels.tsx';
import { AudioTransport } from './AudioTransport.tsx';
import { CueVersionsCard, MusicVersionsCard } from './AudioVersions.tsx';
import { Waveform } from './AudioWaveform.tsx';
import GenerateAudio, { type GeneratedOutcome } from './GenerateAudio.tsx';
import ProjectNarratorRow from './ProjectNarratorRow.tsx';
import { type ClockSubscribe, SoundMonitor } from './SoundMonitor.tsx';
import { SoundScript } from './SoundScript.tsx';
import { useAudioPlayer } from './useAudioPlayer.ts';

type Selection =
  | { kind: 'cue'; id: string }
  | { kind: 'voice'; id: string }
  | { kind: 'segment'; id: string }
  | { kind: 'new-segment' };

/** Width of the sticky track header: full on a desktop, just the track code on a phone. */
const LABEL_FULL = 256;
const LABEL_COMPACT = 104;
const COMPACT_BELOW = 640;
const ROW_H = 52;
const LANE_FILL: Record<Lane, string> = {
  voice: 'bg-tl-voice',
  real_sound: 'bg-tl-real',
  ambience_1: 'bg-tl-ambience',
  music: 'bg-tl-music',
  ambience_2: 'bg-tl-ambience',
};
const SPAN_ICON: Record<SpanKind, typeof Ban> = {
  no_music: Ban,
  real_sound_only: Waves,
  silence: VolumeX,
};
const SPAN_STYLE: Record<SpanKind, string> = {
  no_music: 'border-destructive bg-destructive/20 text-destructive',
  real_sound_only: 'border-info bg-info/15 text-info',
  silence: 'border-warn bg-warn/15 text-warn',
};
const MARKER_ICON: Record<MarkerKind, typeof Flag> = {
  part: Flag,
  moment: Star,
  title: Type,
  note: StickyNote,
};
const TONE_TEXT = {
  info: 'text-info',
  warn: 'text-warn',
  destructive: 'text-destructive',
  purple: 'text-tl-purple',
  muted: 'text-fg-muted',
} as const;
const TONE_LINE = {
  info: 'bg-info',
  warn: 'bg-warn',
  destructive: 'bg-destructive',
  purple: 'bg-tl-purple',
  muted: 'bg-fg-muted',
} as const;

const clipClass = (fill: string, selected: boolean) =>
  cn(
    'absolute top-1 bottom-1 flex items-center gap-1 overflow-hidden rounded-sm px-0.5 text-left text-xs text-tl-fg outline-none focus-visible:ring-2 focus-visible:ring-accent',
    fill,
    selected && 'ring-2 ring-accent',
  );

const FOLLOW_TEXT_KEY = 'lightwake.sound.followText';

export default function AudioTimeline({
  slug,
  initial,
  copy,
  locale,
  canEdit,
  project,
}: {
  slug: string;
  initial: Timeline;
  copy: AudioCopy;
  locale: Locale;
  canEdit: boolean;
  /** What the generate dialogs start from (title, vision, subtitle, target length). */
  project?: {
    title: string;
    angle: string | null;
    subtitle: string | null;
    targetDurationS: number | null;
  };
}) {
  const t = copy.audio;
  const [view, setView] = useState<Timeline>(initial);
  const [zoom, setZoom] = useState(DEFAULT_ZOOM);
  const [fit, setFit] = useState(true);
  const [available, setAvailable] = useState(0);
  const timelineRef = useRef<HTMLElement | null>(null);
  const triggerRef = useRef<HTMLElement | null>(null);
  const measure = useCallback((node: HTMLElement | null) => {
    timelineRef.current = node;
  }, []);
  useEffect(() => {
    const node = timelineRef.current;
    if (!node) return;
    const observer = new ResizeObserver(() => setAvailable(node.clientWidth));
    observer.observe(node);
    setAvailable(node.clientWidth);
    return () => observer.disconnect();
  }, []);
  const [selected, setSelected] = useState<Selection | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: 'ok' | 'error'; text: string } | null>(null);
  const [follow, setFollow] = useState(true);
  // «Follow text» is a reading preference, kept per browser.
  const [followText, setFollowTextState] = useState(() => {
    try {
      return localStorage.getItem(FOLLOW_TEXT_KEY) !== '0';
    } catch {
      return true;
    }
  });
  const setFollowText = useCallback((on: boolean) => {
    setFollowTextState(on);
    try {
      localStorage.setItem(FOLLOW_TEXT_KEY, on ? '1' : '0');
    } catch {
      // Private mode: the switch still works for this visit.
    }
  }, []);
  const [generating, setGenerating] = useState<'music' | 'sfx' | null>(null);

  const headRef = useRef<HTMLDivElement | null>(null);
  const readoutRef = useRef<HTMLOutputElement | null>(null);
  const headAt = useRef({ seconds: 0, visible: true });
  const pxRef = useRef(8);
  const labelRef = useRef(LABEL_FULL);
  const followRef = useRef(follow);
  followRef.current = follow;
  // The animatic monitor (E110i) listens to the same clock as the playhead.
  const clockListeners = useRef(new Set<(seconds: number) => void>());
  // An audition of one take runs on the take's own clock, not the project's: the monitor holds still.
  const headShown = useRef(true);
  const subscribeClock = useCallback<ClockSubscribe>((listener) => {
    clockListeners.current.add(listener);
    listener(headAt.current.seconds);
    return () => {
      clockListeners.current.delete(listener);
    };
  }, []);

  // Playhead and clock move outside React: one DOM write per animation frame.
  const placeHead = useCallback((seconds: number, visible: boolean, running: boolean) => {
    headAt.current = { seconds, visible };
    const head = headRef.current;
    if (head) {
      head.style.display = visible ? '' : 'none';
      head.style.transform = `translateX(${Math.round(seconds * pxRef.current)}px)`;
    }
    if (readoutRef.current) readoutRef.current.textContent = formatTransport(seconds);
    // A seek (not a running frame) says itself whether the head is shown: the render that copies
    // `headVisible` into the ref comes after, and the first seek after an audition must not be lost.
    if (!running) headShown.current = visible;
    if (headShown.current) for (const listener of clockListeners.current) listener(seconds);
    const box = timelineRef.current;
    if (running && visible && followRef.current && box) {
      const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      const to = followScroll(
        seconds * pxRef.current,
        box.scrollLeft,
        box.clientWidth - labelRef.current,
        {
          reduced,
        },
      );
      if (to !== null && Math.abs(to - box.scrollLeft) >= 1) box.scrollLeft = to;
    }
  }, []);
  const player = useAudioPlayer(view, placeHead);
  headShown.current = player.headVisible;

  const compact = available > 0 && available < COMPACT_BELOW;
  const labelPx = compact ? LABEL_COMPACT : LABEL_FULL;
  labelRef.current = labelPx;
  const fitPx =
    available > labelPx + 48 && view.duration_s > 0
      ? (available - labelPx - 24) / view.duration_s
      : (ZOOM_STEPS[DEFAULT_ZOOM] ?? 8);
  // Fit never goes below the smallest zoom step: on a phone the timeline scrolls instead.
  const px = fit ? Math.max(ZOOM_STEPS[0], Math.round(fitPx * 100) / 100) : (ZOOM_STEPS[zoom] ?? 8);
  pxRef.current = px;
  const width = Math.ceil(view.duration_s * px) + 24;
  const step = tickStep(px);
  const time = (s: number) => formatDuration(s);

  // Keep the playhead on the same second when the zoom changes, and set the clock once.
  // biome-ignore lint/correctness/useExhaustiveDependencies: `px` is the signal to re-place it
  useEffect(() => {
    placeHead(headAt.current.seconds, headAt.current.visible, false);
  }, [px, placeHead]);

  // Space plays and pauses from anywhere except where it types or a keyboard-focused control uses it.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.code !== 'Space' || event.repeat || event.defaultPrevented) return;
      if (event.ctrlKey || event.metaKey || event.altKey) return;
      const target = event.target instanceof HTMLElement ? event.target : null;
      if (target?.closest('input, textarea, select, [contenteditable="true"]')) return;
      // A button the keyboard focused keeps its own Space; one the mouse left focused does not.
      const pressable = target?.closest('button, a, summary, [role="tab"]');
      if (
        pressable &&
        !pressable.hasAttribute('data-clip') &&
        pressable.matches(':focus-visible')
      ) {
        return;
      }
      event.preventDefault();
      player.toggle();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [player.toggle]);

  async function run(action: () => Promise<Timeline>, close = false): Promise<boolean> {
    setBusy(true);
    setMessage(null);
    try {
      setView(await action());
      setMessage({ tone: 'ok', text: copy.common.saved });
      if (close) closePanel();
      return true;
    } catch (error) {
      const kind = error instanceof ApiError ? error.kind : 'unknown';
      setMessage({ tone: 'error', text: copy.errors[kind] ?? t.failed });
      return false;
    } finally {
      setBusy(false);
    }
  }

  /** Repaints the timeline with what a panel saved and answers with its row. */
  function found<T extends { id: string }>(
    next: Timeline,
    pick: (timeline: Timeline) => T[],
    id: string,
  ): T {
    setView(next);
    const row = pick(next).find((entry) => entry.id === id);
    if (!row) throw new ApiError({ status: 404, title: 'not found' });
    return row;
  }
  const cuesOf = (timeline: Timeline) => timeline.cues;
  const segmentsOf = (timeline: Timeline) => timeline.music.segments;

  /** A generation finished (or failed): show the new version, and say what happened. */
  async function generated(outcome: GeneratedOutcome) {
    if (!outcome.ok) {
      setMessage({ tone: 'error', text: outcome.error ?? t.failed });
      return;
    }
    try {
      setView(await browserApi().audio(slug));
    } catch {
      // the next visit shows it; the version is already recorded
    }
    const done = copy.audio.generate;
    setMessage({
      tone: 'ok',
      text:
        outcome.kind === 'sfx'
          ? done.sfx.done
          : outcome.active
            ? done.music.doneActive
            : done.music.done,
    });
  }

  function zoomBy(direction: 1 | -1) {
    if (fit) {
      const index =
        direction === 1
          ? ZOOM_STEPS.findIndex((z) => z > px)
          : ZOOM_STEPS.findLastIndex((z) => z < px);
      setZoom(index === -1 ? (direction === 1 ? ZOOM_STEPS.length - 1 : 0) : index);
      setFit(false);
    } else {
      setZoom((z) => Math.min(ZOOM_STEPS.length - 1, Math.max(0, z + direction)));
    }
  }

  // what the open panel has waiting is saved before another takes its place
  const leaving: LeaveRef = useRef(null);
  const select = async (next: Selection, trigger?: HTMLElement) => {
    if (!(await mayLeave(leaving))) return;
    triggerRef.current = trigger ?? null;
    setMessage(null);
    setSelected(next);
  };
  // Closing returns focus to the clip that opened the panel (or the timeline if it is gone).
  const closePanel = useCallback(async () => {
    if (!(await mayLeave(leaving))) return;
    setSelected(null);
    queueMicrotask(() => {
      const back = triggerRef.current?.isConnected ? triggerRef.current : timelineRef.current;
      back?.focus();
    });
  }, []);
  useEffect(() => {
    if (!selected) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') closePanel();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [selected, closePanel]);
  const isSel = (kind: Selection['kind'], id: string) =>
    selected !== null && selected.kind === kind && 'id' in selected && selected.id === id;

  const listen: Listen = {
    can: player.canAudition,
    playing: player.isAuditioning,
    toggle: player.audition,
  };
  const panelProps = {
    copy,
    locale,
    canEdit,
    busy,
    onClose: closePanel,
    listen,
  };
  const cue = selected?.kind === 'cue' ? view.cues.find((c) => c.id === selected.id) : undefined;
  const voice =
    selected?.kind === 'voice' ? view.voice.find((v) => v.id === selected.id) : undefined;
  const segment =
    selected?.kind === 'segment'
      ? view.music.segments.find((s) => s.id === selected.id)
      : undefined;

  const unplaced = view.voice.filter((v) => v.hole === null);
  const laneLabel = (lane: Lane) => t.lanes[lane];
  const cuesIn = (lane: Lane) => view.cues.filter((c) => c.lane === lane);

  const monitor = copy.stage && view.shots.length > 0;
  const hasScript = view.voice.some((v) => !v.alternative_of && v.text.trim() !== '');
  return (
    <div className="@container/sound grid gap-4">
      {copy.narrator && view.narrators !== undefined ? (
        <ProjectNarratorRow
          slug={slug}
          locale={locale}
          narrator={view.default_narrator ?? null}
          updatedAt={view.project_updated_at}
          options={view.narrators}
          voice={view.voice}
          canEdit={canEdit}
          onSaved={(saved) => setView((v) => withProjectNarrator(v, saved))}
          onReload={async () => setView(await browserApi().audio(slug))}
          copy={{ narrator: copy.narrator, common: copy.common, errors: copy.errors }}
        />
      ) : null}
      <div className="@container flex min-w-0 flex-col overflow-hidden rounded-lg border border-border bg-surface">
        <div className="order-3 flex flex-wrap items-center gap-2 px-4 py-3 @3xl:order-1 @3xl:pb-0">
          <p className="data-mono text-xs text-fg-muted">
            {fmt(t.summary, {
              duration: time(view.duration_s),
              blocks: view.voice.length,
              cues: view.cues.length,
            })}
            {view.content_end_s != null && view.content_end_s < view.duration_s
              ? ` · ${fmt(t.contentEnd, { at: time(view.content_end_s) })}`
              : null}
          </p>
          <fieldset className="ml-auto flex items-center gap-1 border-0 p-0">
            <legend className="sr-only">{t.zoom}</legend>
            <Button
              variant="outline"
              size="icon"
              aria-label={t.zoomOut}
              disabled={!fit && zoom === 0}
              onClick={() => zoomBy(-1)}
            >
              <ZoomOut aria-hidden="true" />
            </Button>
            <span className="data-mono w-16 text-center text-xs text-fg-muted">
              {fmt(t.zoomLevel, { n: formatNumber(locale, px, px < 10 ? 1 : 0) })}
            </span>
            <Button
              variant="outline"
              size="icon"
              aria-label={t.zoomIn}
              disabled={!fit && zoom === ZOOM_STEPS.length - 1}
              onClick={() => zoomBy(1)}
            >
              <ZoomIn aria-hidden="true" />
            </Button>
            <Button variant="outline" size="sm" aria-pressed={fit} onClick={() => setFit(true)}>
              <Maximize2 aria-hidden="true" />
              {t.fit}
            </Button>
          </fieldset>
          {canEdit && project ? (
            <Button variant="outline" size="sm" onClick={() => setGenerating('music')}>
              <Sparkles aria-hidden="true" />
              {t.generate.music.open}
            </Button>
          ) : null}
          {canEdit ? (
            <NewSegmentButton
              label={t.segment.add}
              disabled={view.pieces.length === 0 || busy}
              onClick={(event) => select({ kind: 'new-segment' }, event.currentTarget)}
            />
          ) : null}
        </div>
        {view.pieces.length === 0 && canEdit ? (
          <p className="order-3 px-4 pb-3 text-xs text-fg-muted @3xl:order-1 @3xl:pb-0">
            {t.segment.noPiece}
          </p>
        ) : null}

        {monitor || hasScript ? (
          <div
            className={cn(
              'order-1 grid gap-4 px-4 pt-4 pb-4 @3xl:order-2 @3xl:pt-3',
              monitor && '@3xl:grid-cols-[minmax(16rem,26rem)_minmax(0,1fr)]',
            )}
          >
            {monitor && copy.stage ? (
              <SoundMonitor
                shots={view.shots}
                subscribe={subscribeClock}
                stage={copy.stage}
                label={t.monitorLabel}
                locale={locale}
                className="mx-auto w-full max-w-md @3xl:max-w-none"
              />
            ) : null}
            {monitor || hasScript ? (
              <div className={cn('min-w-0', monitor && '@3xl:relative')}>
                <SoundScript
                  voice={view.voice}
                  subscribe={subscribeClock}
                  onSeek={player.seek}
                  follow={followText}
                  onFollow={setFollowText}
                  t={t.play.script}
                  className={cn(
                    'max-h-72',
                    monitor && '@3xl:absolute @3xl:inset-0 @3xl:max-h-none',
                  )}
                />
              </div>
            ) : null}
          </div>
        ) : null}
        <AudioTransport
          t={t}
          player={player}
          duration={view.duration_s}
          readoutRef={readoutRef}
          follow={follow}
          onFollow={setFollow}
          hasMix={Boolean(view.mix_file)}
          className="order-2 rounded-none border-x-0 bg-transparent px-4 @3xl:order-3"
        />
        <div className="order-4 min-w-0 border-t border-border @3xl:border-t-0">
          <section
            ref={measure}
            // biome-ignore lint/a11y/noNoninteractiveTabindex: a keyboard-scrollable region
            tabIndex={0}
            aria-label={t.timelineLabel}
            className="isolate overflow-x-auto bg-surface outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
          >
            <div className="relative" style={{ width: labelPx + width }}>
              {/* Marker lines through every row */}
              <div
                className="pointer-events-none absolute inset-y-0 z-10"
                style={{ left: labelPx, width }}
                aria-hidden="true"
              >
                {view.markers.map((m) => (
                  <span
                    key={m.id}
                    className={cn(
                      'absolute inset-y-0 w-px opacity-60',
                      TONE_LINE[markerTone(m.color)],
                    )}
                    style={{ left: Math.round(m.time_s * px) }}
                  />
                ))}
              </div>

              {/* Playhead: the accent line across every row, moved by the player */}
              <div
                className="pointer-events-none absolute inset-y-0 z-20"
                style={{ left: labelPx, width }}
                aria-hidden="true"
              >
                <div ref={headRef} className="absolute inset-y-0 left-0 w-0 will-change-transform">
                  <span className="absolute inset-y-0 -left-px w-0.5 bg-accent" />
                  <span className="absolute -top-px -left-1.5 size-3 rounded-b-full bg-accent" />
                </div>
              </div>

              {/* Ruler: click or drag to seek, arrows to step */}
              <Row labelPx={labelPx} compact={compact} label={t.ruler} height={30}>
                <Ruler
                  label={t.play.transport.position}
                  hint={t.play.transport.positionHint}
                  duration={view.duration_s}
                  position={player.position}
                  px={px}
                  onMove={(seconds) => placeHead(seconds, true, false)}
                  onSeek={player.seek}
                >
                  {ticks(view.duration_s, step).map((s) => (
                    <span
                      key={s}
                      aria-hidden="true"
                      className="data-mono pointer-events-none absolute top-0 bottom-0 border-l border-border pl-1 pt-2 text-[0.625rem] text-fg-muted"
                      style={{ left: Math.round(s * px) }}
                    >
                      {time(s)}
                    </span>
                  ))}
                </Ruler>
              </Row>

              {/* Markers */}
              <Row labelPx={labelPx} compact={compact} label={t.markersRow} height={28}>
                {view.markers.length === 0 ? (
                  <span className="text-fg-muted sticky left-2 top-1.5 text-[0.6875rem] whitespace-nowrap">
                    {t.noMarkers}
                  </span>
                ) : null}
                {view.markers.map((m) => {
                  const Icon = MARKER_ICON[m.kind];
                  const tone = markerTone(m.color);
                  return (
                    <span
                      key={m.id}
                      role="img"
                      aria-label={fmt(t.markerLabel, {
                        kind: t.markers[m.kind],
                        name: m.name,
                        time: time(m.time_s),
                      })}
                      title={`${m.name} · ${time(m.time_s)}`}
                      className={cn(
                        'absolute top-1 z-20 flex max-w-40 items-center gap-1 rounded-sm bg-surface px-1 text-[0.6875rem]',
                        TONE_TEXT[tone],
                      )}
                      style={{ left: Math.round(m.time_s * px) + 2 }}
                    >
                      <Icon className="size-3 shrink-0" aria-hidden="true" />
                      <span className="truncate">{m.name}</span>
                    </span>
                  );
                })}
              </Row>

              {/* Shots */}
              <Row labelPx={labelPx} compact={compact} label={t.shotsRow} height={32}>
                {view.shots.map((s, i) => {
                  const b = box(s.start_s, s.end_s, px, 6);
                  return (
                    <span
                      key={s.code}
                      title={`${s.code} · ${time(s.start_s)}–${time(s.end_s)}`}
                      className={cn(
                        'data-mono absolute top-1 bottom-1 overflow-hidden rounded-sm border border-border px-1 text-[0.6875rem] leading-6',
                        i % 2 === 0 ? 'bg-surface-2' : 'bg-bg',
                      )}
                      style={{ left: b.left, width: b.width }}
                    >
                      {b.width >= 22 ? s.code : null}
                    </span>
                  );
                })}
              </Row>

              {/* Spans: label chips (icon + text), the bands themselves go behind the lanes */}
              <Row labelPx={labelPx} compact={compact} label={t.spansRow} height={32}>
                {view.spans.length === 0 ? (
                  <span className="text-fg-muted sticky left-2 top-2 text-[0.6875rem] whitespace-nowrap">
                    {t.noSpans}
                  </span>
                ) : null}
                {view.spans.map((s) => {
                  const Icon = SPAN_ICON[s.kind];
                  const b = box(s.start_s, s.end_s, px, 24);
                  return (
                    <span
                      key={s.id}
                      title={`${t.spans[s.kind]}${s.name ? ` · ${s.name}` : ''} · ${time(s.start_s)}–${time(s.end_s)}`}
                      className={cn(
                        'absolute top-1 bottom-1 flex items-center gap-1 overflow-hidden rounded-sm border border-dashed px-1.5 text-[0.6875rem]',
                        SPAN_STYLE[s.kind],
                      )}
                      style={{ left: b.left, width: b.width }}
                    >
                      <Icon className="size-3 shrink-0" aria-hidden="true" />
                      <span className="truncate">{s.name ?? t.spans[s.kind]}</span>
                    </span>
                  );
                })}
              </Row>

              {/* Lanes */}
              <div className="relative">
                <div
                  className="pointer-events-none absolute inset-y-0"
                  style={{ left: labelPx, width }}
                  aria-hidden="true"
                >
                  {view.spans
                    .filter((s) => s.kind !== 'no_music')
                    .map((s) => {
                      const b = box(s.start_s, s.end_s, px, 2);
                      return (
                        <span
                          key={s.id}
                          className={cn(
                            'absolute inset-y-0 border-x border-dashed opacity-60',
                            SPAN_STYLE[s.kind],
                          )}
                          style={{ left: b.left, width: b.width }}
                        />
                      );
                    })}
                </div>
                {LANES.map((lane) => (
                  <Row
                    key={lane}
                    labelPx={labelPx}
                    compact={compact}
                    label={laneLabel(lane)}
                    height={ROW_H}
                    group
                    controls={{
                      muted: player.muted.has(lane),
                      solo: player.solo.has(lane),
                      muteLabel: fmt(t.play.track.mute, { lane: laneLabel(lane) }),
                      soloLabel: fmt(t.play.track.solo, { lane: laneLabel(lane) }),
                      muteShort: t.play.track.muteShort,
                      soloShort: t.play.track.soloShort,
                      disabled: player.mode === 'mix',
                      onMute: () => player.toggleMute(lane),
                      onSolo: () => player.toggleSolo(lane),
                    }}
                  >
                    {lane === 'voice'
                      ? view.voice
                          .filter((v) => v.hole !== null)
                          .map((v) => {
                            const hole = v.hole as NonNullable<typeof v.hole>;
                            const hb = box(hole.start_s, hole.end_s, px, 10);
                            const pb = v.placed
                              ? box(v.placed.start_s, v.placed.end_s, px, 20)
                              : null;
                            const active = v.takes.find((x) => x.active);
                            const clips = (v.clips ?? []).filter((c) => c.asset_id);
                            const silent = clips.length === 0;
                            return (
                              <span key={v.id}>
                                <span
                                  aria-hidden="true"
                                  className="absolute top-0.5 bottom-0.5 rounded-sm border border-dashed border-control-border"
                                  style={{ left: hb.left, width: hb.width }}
                                />
                                <button
                                  type="button"
                                  data-clip=""
                                  aria-pressed={isSel('voice', v.id)}
                                  aria-label={fmt(t.voice.clipLabel, {
                                    code: v.code,
                                    take: active ? active.voice : t.voice.noTake,
                                  })}
                                  className={
                                    pb
                                      ? clipClass(LANE_FILL.voice, isSel('voice', v.id))
                                      : cn(
                                          'absolute top-1 bottom-1 flex items-center gap-1 overflow-hidden rounded-sm border border-warn px-1.5 text-left text-xs text-warn outline-none focus-visible:ring-2 focus-visible:ring-accent',
                                          isSel('voice', v.id) && 'ring-2 ring-accent',
                                        )
                                  }
                                  style={
                                    pb
                                      ? { left: pb.left, width: pb.width }
                                      : { left: hb.left, width: hb.width }
                                  }
                                  onClick={(event) =>
                                    select({ kind: 'voice', id: v.id }, event.currentTarget)
                                  }
                                >
                                  {pb
                                    ? clips.map((c) => {
                                        const cb = box(c.start_s, c.end_s, px, 4);
                                        return (
                                          <Waveform
                                            key={`${c.take_id}:${c.start_s}`}
                                            engine={player.engine}
                                            assetId={c.asset_id as string}
                                            fromS={c.start_s - c.file_start_s}
                                            toS={c.end_s - c.file_start_s}
                                            width={cb.width}
                                            height={ROW_H - 10}
                                            version={player.decodedVersion}
                                            className="pointer-events-none absolute top-0 text-tl-fg opacity-50"
                                            style={{ left: cb.left - pb.left }}
                                          />
                                        );
                                      })
                                    : null}
                                  <ClipLabel plain={!pb}>
                                    {pb ? null : (
                                      <MicOff className="size-3 shrink-0" aria-hidden="true" />
                                    )}
                                    <span className="data-mono shrink-0">{v.code}</span>
                                    <span className="truncate">
                                      {active ? active.voice : t.voice.noTake}
                                    </span>
                                    {silent && pb ? (
                                      <span className="label-mono shrink-0 text-[0.5625rem]">
                                        {t.cue.noAudioShort}
                                      </span>
                                    ) : null}
                                  </ClipLabel>
                                </button>
                              </span>
                            );
                          })
                      : null}
                    {lane === 'music' ? (
                      <>
                        {view.spans
                          .filter((s) => s.kind === 'no_music')
                          .map((s) => {
                            const b = box(s.start_s, s.end_s, px, 2);
                            return (
                              <span
                                key={s.id}
                                aria-hidden="true"
                                className={cn(
                                  'pointer-events-none absolute inset-y-1 rounded-sm border border-dashed',
                                  SPAN_STYLE.no_music,
                                )}
                                style={{ left: b.left, width: b.width }}
                              />
                            );
                          })}
                        {view.music.segments.map((g) => {
                          const b = box(g.start_s, g.end_s, px, 20);
                          return (
                            <button
                              key={g.id}
                              type="button"
                              data-clip=""
                              aria-pressed={isSel('segment', g.id)}
                              aria-label={fmt(t.segment.clipLabel, {
                                piece: g.piece,
                                start: time(g.start_s),
                                end: time(g.end_s),
                              })}
                              className={clipClass(LANE_FILL.music, isSel('segment', g.id))}
                              style={{ left: b.left, width: b.width }}
                              onClick={(event) =>
                                select({ kind: 'segment', id: g.id }, event.currentTarget)
                              }
                            >
                              {g.asset_id ? (
                                <Waveform
                                  engine={player.engine}
                                  assetId={g.asset_id}
                                  fromS={g.source_start_s}
                                  toS={g.source_end_s}
                                  width={b.width}
                                  height={ROW_H - 10}
                                  version={player.decodedVersion}
                                  className="pointer-events-none absolute top-0 left-0 text-tl-fg opacity-45"
                                />
                              ) : null}
                              <ClipLabel>
                                <Music className="size-3 shrink-0" aria-hidden="true" />
                                <span className="truncate">{g.piece}</span>
                                <span className="data-mono ml-auto shrink-0 pl-1">
                                  {formatNumber(locale, g.gain_db, 1)} dB
                                </span>
                                {g.asset_id ? null : (
                                  <span className="label-mono shrink-0 text-[0.5625rem]">
                                    {t.cue.noAudioShort}
                                  </span>
                                )}
                              </ClipLabel>
                            </button>
                          );
                        })}
                        {/* The ducking envelope, over the clips so it reads against the waveform */}
                        <svg
                          aria-hidden="true"
                          className="pointer-events-none absolute top-1 left-0"
                          width={width}
                          height={ROW_H - 8}
                        >
                          <polyline
                            points={envelopePoints(view, px, ROW_H - 8)}
                            fill="none"
                            className="stroke-tl-fg"
                            strokeWidth="1.5"
                            strokeLinejoin="round"
                          />
                        </svg>
                      </>
                    ) : null}
                    {lane !== 'voice' && lane !== 'music'
                      ? cuesIn(lane).map((c) => {
                          const b = box(c.start_s, c.end_s, px, 20);
                          return (
                            <button
                              key={c.id}
                              type="button"
                              data-clip=""
                              aria-pressed={isSel('cue', c.id)}
                              aria-label={fmt(t.cue.clipLabel, {
                                code: c.code,
                                name: c.name,
                                start: time(c.start_s),
                                end: time(c.end_s),
                              })}
                              className={clipClass(LANE_FILL[lane], isSel('cue', c.id))}
                              style={{ left: b.left, width: b.width }}
                              onClick={(event) =>
                                select({ kind: 'cue', id: c.id }, event.currentTarget)
                              }
                            >
                              {c.asset_id ? (
                                <Waveform
                                  engine={player.engine}
                                  assetId={c.asset_id}
                                  fromS={0}
                                  toS={c.end_s - c.start_s}
                                  width={b.width}
                                  height={ROW_H - 10}
                                  version={player.decodedVersion}
                                  className="pointer-events-none absolute top-0 left-0 text-tl-fg opacity-45"
                                />
                              ) : null}
                              <ClipLabel>
                                <span className="data-mono shrink-0">{c.code}</span>
                                <span className="truncate">{c.name}</span>
                                {c.has_asset ? null : (
                                  <span className="label-mono shrink-0 text-[0.5625rem]">
                                    {t.cue.noAudioShort}
                                  </span>
                                )}
                              </ClipLabel>
                            </button>
                          );
                        })
                      : null}
                  </Row>
                ))}
              </div>
            </div>
          </section>

          <p className="mt-2 text-xs text-fg-muted">{t.keyboardHint}</p>
          {unplaced.length > 0 ? (
            <div className="mt-3">
              <p className="label-mono mb-1.5">{t.voice.unplaced}</p>
              <ul className="flex flex-wrap gap-2">
                {unplaced.map((v) => (
                  <li key={v.id}>
                    <Button
                      variant="outline"
                      size="sm"
                      data-clip=""
                      aria-pressed={isSel('voice', v.id)}
                      onClick={(event) => select({ kind: 'voice', id: v.id }, event.currentTarget)}
                    >
                      <span className="data-mono">{v.code}</span>
                      {v.alternative_of
                        ? fmt(t.voice.alternativeShort, { code: v.alternative_of })
                        : t.voice.noHole}
                    </Button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </div>

      <div className="grid items-start gap-4 @3xl/sound:grid-cols-[minmax(0,1fr)_minmax(20rem,26rem)]">
        <section aria-label={t.play.inspector.title} className="grid min-w-0 gap-3">
          <p
            role="status"
            className={cn(
              'min-h-4 text-xs',
              message?.tone === 'error' ? 'text-destructive' : 'text-fg-muted',
            )}
          >
            {message?.text ?? ''}
          </p>
          {cue ? (
            <>
              <CuePanel
                key={cue.id}
                {...panelProps}
                cue={cue}
                leaving={leaving}
                onSave={async (patch) =>
                  found(await browserApi().patchCue(slug, cue.id, patch), cuesOf, cue.id)
                }
                reload={async () => found(await browserApi().audio(slug), cuesOf, cue.id)}
              />
              {project ? (
                <CueVersionsCard
                  versions={view.cue_versions?.[cue.id] ?? []}
                  copy={copy}
                  locale={locale}
                  canEdit={canEdit}
                  busy={busy}
                  onGenerate={() => setGenerating('sfx')}
                  onUse={(assetId) =>
                    run(() => browserApi().setCueAsset(slug, cue.id, assetId)).then(
                      (ok) =>
                        ok &&
                        setMessage({ tone: 'ok', text: copy.audio.generate.cueVersions.used }),
                    )
                  }
                />
              ) : null}
            </>
          ) : voice ? (
            <VoicePanel
              key={voice.id}
              {...panelProps}
              block={voice}
              mixDuckDb={view.mix.duck_db}
              onActivate={(takeId) =>
                run(() => browserApi().setActiveTake(slug, voice.code, takeId))
              }
              narrators={view.narrators}
              defaultNarrator={view.default_narrator ?? null}
              onNarrator={(narratorId) =>
                run(() => browserApi().setBlockNarrator(slug, voice.code, narratorId))
              }
            />
          ) : segment || selected?.kind === 'new-segment' ? (
            <SegmentPanel
              key={segment?.id ?? 'new'}
              {...panelProps}
              segment={segment ?? null}
              pieces={view.pieces}
              leaving={leaving}
              onSave={async (patch) =>
                found(
                  await browserApi().patchSegment(slug, segment?.id ?? '', patch),
                  segmentsOf,
                  segment?.id ?? '',
                )
              }
              reload={async () =>
                found(await browserApi().audio(slug), segmentsOf, segment?.id ?? '')
              }
              onCreate={(body) => run(() => browserApi().addSegment(slug, body), true)}
              onDelete={() => run(() => browserApi().deleteSegment(slug, segment?.id ?? ''), true)}
            />
          ) : (
            <div className="max-w-3xl rounded-lg border border-dashed border-control-border p-4">
              <p className="label-mono">{t.play.inspector.emptyTitle}</p>
              <p className="mt-1 text-sm text-fg-muted">{t.play.inspector.emptyBody}</p>
            </div>
          )}
        </section>
        <div className="grid min-w-0 gap-4">
          <SideArea
            music={
              project ? (
                <MusicVersionsCard
                  bare
                  versions={view.music_versions ?? []}
                  copy={copy}
                  canEdit={canEdit}
                  busy={busy}
                  onGenerate={() => setGenerating('music')}
                  onActivate={(name) =>
                    run(() => browserApi().activateMusicPiece(slug, name)).then(
                      (ok) =>
                        ok &&
                        setMessage({ tone: 'ok', text: copy.audio.generate.versions.activated }),
                    )
                  }
                />
              ) : undefined
            }
            view={view}
            copy={copy}
            locale={locale}
            listenMix={player.listenMix}
            mixPlaying={player.mixPlaying}
            slug={slug}
            canEdit={canEdit}
            busy={busy}
            fix={(kind) =>
              run(() =>
                kind === 'trim'
                  ? browserApi().trimToContent(slug)
                  : browserApi().coverWithMusic(slug, kind === 'cover-head' ? 'head' : 'tail'),
              )
            }
          />
        </div>
      </div>
      {project ? (
        <GenerateAudio
          kind={generating ?? 'music'}
          open={generating !== null}
          onClose={() => setGenerating(null)}
          onGenerated={(outcome) => void generated(outcome)}
          slug={slug}
          projectTitle={project.title}
          locale={locale}
          copy={copy}
          cue={generating === 'sfx' && cue ? { id: cue.id, name: cue.name } : undefined}
          defaults={
            generating === 'sfx' && cue
              ? { prompt: defaultSfxPrompt(cue), seconds: defaultSfxSeconds(cue) }
              : {
                  prompt: defaultMusicPrompt(project.angle, project.subtitle),
                  seconds: defaultMusicSeconds(project.targetDurationS, view.duration_s),
                }
          }
        />
      ) : null}
    </div>
  );
}

/** The label of a clip: a dark chip so the code and name read over the waveform. */
/** `plain`: no dark backing, for a label that sits on the lane itself and not on a clip fill. */
function ClipLabel({ plain, children }: { plain?: boolean; children: React.ReactNode }) {
  return (
    <span
      className={cn(
        'relative z-10 flex min-w-0 flex-1 items-center gap-1 rounded-sm px-1 py-px',
        !plain && 'bg-[var(--overlay)]',
      )}
    >
      {children}
    </span>
  );
}

function Ruler({
  label,
  hint,
  duration,
  position,
  px,
  onMove,
  onSeek,
  children,
}: {
  label: string;
  hint: string;
  duration: number;
  position: number;
  px: number;
  /** Visual only, while dragging. */
  onMove: (seconds: number) => void;
  onSeek: (seconds: number) => void;
  children: React.ReactNode;
}) {
  const dragging = useRef(false);
  const at = (event: React.PointerEvent<HTMLElement>) =>
    seekTime(event.clientX - event.currentTarget.getBoundingClientRect().left, px, duration);
  return (
    <div
      role="slider"
      tabIndex={0}
      aria-label={label}
      title={hint}
      aria-valuemin={0}
      aria-valuemax={Math.round(duration)}
      aria-valuenow={Math.round(position)}
      aria-valuetext={formatTransport(position)}
      className="absolute inset-0 cursor-pointer touch-none outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-accent"
      onPointerDown={(event) => {
        dragging.current = true;
        event.currentTarget.setPointerCapture(event.pointerId);
        onMove(at(event));
      }}
      onPointerMove={(event) => {
        if (dragging.current) onMove(at(event));
      }}
      onPointerUp={(event) => {
        if (!dragging.current) return;
        dragging.current = false;
        onSeek(at(event));
      }}
      onPointerCancel={() => {
        dragging.current = false;
      }}
      onKeyDown={(event) => {
        const big = event.shiftKey ? 10 : 1;
        const to =
          event.key === 'ArrowRight'
            ? position + big
            : event.key === 'ArrowLeft'
              ? position - big
              : event.key === 'Home'
                ? 0
                : event.key === 'End'
                  ? duration
                  : null;
        if (to === null) return;
        event.preventDefault();
        onSeek(Math.min(Math.max(0, to), duration));
      }}
    >
      {children}
    </div>
  );
}

interface LaneControls {
  muted: boolean;
  solo: boolean;
  muteLabel: string;
  soloLabel: string;
  muteShort: string;
  soloShort: string;
  disabled: boolean;
  onMute: () => void;
  onSolo: () => void;
}

function Row({
  label,
  height,
  group = false,
  controls,
  labelPx,
  compact,
  children,
}: {
  label: string;
  height: number;
  group?: boolean;
  controls?: LaneControls;
  labelPx: number;
  /** A phone: lanes show only their code («A1»), the full name stays in the accessible label. */
  compact: boolean;
  children: React.ReactNode;
}) {
  return (
    <div
      className="flex border-t border-border first:border-t-0"
      style={{ height }}
      {...(group ? { role: 'group', 'aria-label': label } : {})}
    >
      <div
        className="label-mono sticky left-0 z-30 flex shrink-0 items-center gap-1 border-r border-border bg-surface pr-1.5 pl-3 text-[0.6875rem]"
        style={{ width: labelPx }}
      >
        <span className="min-w-0 flex-1 truncate" title={label}>
          {compact && controls ? (label.split(' · ')[0] ?? label) : label}
        </span>
        {controls ? (
          <>
            <LaneToggle
              pressed={controls.muted}
              label={controls.muteLabel}
              short={controls.muteShort}
              disabled={controls.disabled}
              tone="destructive"
              onClick={controls.onMute}
            />
            <LaneToggle
              pressed={controls.solo}
              label={controls.soloLabel}
              short={controls.soloShort}
              disabled={controls.disabled}
              tone="accent"
              onClick={controls.onSolo}
            />
          </>
        ) : null}
      </div>
      <div className="relative flex-1">{children}</div>
    </div>
  );
}

function LaneToggle({
  pressed,
  label,
  short,
  disabled,
  tone,
  onClick,
}: {
  pressed: boolean;
  label: string;
  short: string;
  disabled: boolean;
  tone: 'destructive' | 'accent';
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      aria-label={label}
      title={label}
      disabled={disabled}
      onClick={onClick}
      className={cn(
        'data-mono flex size-6 shrink-0 items-center justify-center rounded-sm border text-[0.6875rem] outline-none focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-40',
        pressed
          ? tone === 'destructive'
            ? 'border-destructive bg-destructive/20 text-destructive'
            : 'border-accent bg-accent-soft text-accent'
          : 'border-control-border text-fg-muted hover:bg-surface-2',
      )}
    >
      {short}
    </button>
  );
}
