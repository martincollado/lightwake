// SPDX-License-Identifier: AGPL-3.0-or-later
// E110e · Pase: plays the whole montage (the frame of the shot under the playhead, the chosen
// takes at their placed positions and the music) with the cue text as a subtitle, the spoken part
// bright. The audio is the same Web Audio plan the Sonido page plays; a frame clock drives the
// image, the counter and the subtitle. «Solo voz» leaves the music out.
import { Pause, Play, Repeat, SkipBack, SkipForward, TriangleAlert } from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { AudioTimeline } from '../../lib/audio.ts';
import { AudioEngine } from '../../lib/audioEngine.ts';
import { formatTransport, seekTime } from '../../lib/audioPlayback.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import { mixWarnings } from '../../lib/mixWarnings.ts';
import {
  endedRow,
  type PaseMode,
  type PaseRow,
  paseClips,
  paseLanes,
  paseRows,
  rowAt,
  rowWindow,
  stepRow,
  subtitleParts,
} from '../../lib/pase.ts';
import {
  activeTake,
  flattenCues,
  type StudioView,
  shotAt,
  timedShots,
} from '../../lib/studio-api.ts';
import { type CounterState, speechWindow } from '../../lib/studio-room.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { RoomCounter, SpaceSwitcher, StudioHeader } from './StudioParts.tsx';
import { Stage } from './StudioStage.tsx';
import { ignoreKey, type StudioCopy } from './StudioState.ts';

const KIND_BAR: Record<PaseRow['kind'], string> = {
  recorded: 'bg-tl-voice',
  ai: 'bg-info',
  missing: 'border-warn border bg-transparent',
};

export default function StudioPase({
  slug,
  studio,
  audio,
  copy,
  locale,
}: {
  slug: string;
  studio: StudioView;
  audio: AudioTimeline;
  copy: StudioCopy;
  locale: Locale;
}) {
  const s = copy.studio.spaces;
  const p = s.paseUi;
  const duration = Math.max(audio.duration_s, 0.1);
  const [mode, setMode] = useState<PaseMode>('mix');
  const [playing, setPlaying] = useState(false);
  // a start is waiting for the files: Stop is offered and cancels it
  const [starting, setStarting] = useState(false);
  const [loop, setLoop] = useState(false);
  const [t, setT] = useState(0);
  const [progress, setProgress] = useState<{ done: number; total: number } | null>(null);
  const [unreadable, setUnreadable] = useState(0);
  const [failed, setFailed] = useState(false);
  const engine = useRef<AudioEngine | null>(null);
  const ready = useRef<Promise<void> | null>(null);
  const frame = useRef<number | null>(null);
  const modeRef = useRef(mode);
  modeRef.current = mode;
  // each start takes a number; a stop or a newer start makes the older ones give up
  const startId = useRef(0);
  const lastNow = useRef(0);

  const rows = useMemo(() => paseRows(studio), [studio]);
  const shots = useMemo(() => timedShots(studio), [studio]);
  const flat = useMemo(() => flattenCues(studio), [studio]);
  const warnings = useMemo(() => mixWarnings(audio), [audio]);
  const current = rowAt(rows, t);
  const currentCue = current ? (flat.find((f) => f.cue.code === current.code) ?? null) : null;
  const take = currentCue
    ? (activeTake(currentCue.cue) ?? currentCue.block.block_takes.find((x) => x.active) ?? null)
    : null;
  const empty =
    rows.every((r) => r.kind === 'missing') &&
    audio.music.segments.length === 0 &&
    !audio.cues.some((c) => c.asset_id);

  const eng = useCallback(() => {
    engine.current ??= new AudioEngine();
    return engine.current;
  }, []);

  // decode every file once, with a progress count; unreadable ones play as silence
  const load = useCallback(() => {
    if (ready.current) return ready.current;
    const files = paseClips(audio, 'mix').map((c) => ({
      assetId: c.assetId,
      listening: c.listening,
    }));
    ready.current = eng()
      .preload(files, (done, total) => setProgress({ done, total }))
      .then((bad) => {
        setProgress(null);
        setUnreadable(bad.length);
        if (files.length > 0 && bad.length === files.length) setFailed(true);
      });
    return ready.current;
  }, [audio, eng]);

  const start = useCallback(
    async (from: number) => {
      const e = eng();
      const mine = ++startId.current;
      e.unlock();
      setStarting(true);
      try {
        await load();
        if (mine !== startId.current) return;
        // the mode may have changed while the files were loading: read the current one
        const m = modeRef.current;
        e.setLanes(paseLanes(m));
        await e.play(paseClips(audio, m), from);
      } catch {
        if (mine === startId.current) setStarting(false);
        return;
      }
      if (mine !== startId.current) {
        e.stop();
        return;
      }
      lastNow.current = from;
      setStarting(false);
      setT(from);
      setPlaying(true);
    },
    [audio, eng, load],
  );

  const stop = useCallback(() => {
    startId.current += 1;
    engine.current?.stop();
    setStarting(false);
    setPlaying(false);
  }, []);

  const seek = useCallback(
    (to: number) => {
      const at = Math.min(Math.max(0, to), duration);
      if (playing || starting) void start(at);
      else setT(at);
    },
    [duration, playing, starting, start],
  );

  const toRow = useCallback(
    (row: PaseRow | null) => {
      const w = row ? rowWindow(row) : null;
      if (w) void start(Math.max(0, w.from - 0.2));
    },
    [start],
  );

  // a mode change while playing: the same second, the other set of lanes
  useEffect(() => {
    engine.current?.setLanes(paseLanes(mode));
  }, [mode]);

  // the frame clock: the engine's position drives the picture, the counter and the loop
  useEffect(() => {
    if (!playing) return;
    const tick = () => {
      const e = engine.current;
      if (!e) return;
      const now = e.position();
      // looping restarts the cue that just ended, not the one now under the playhead
      const ended = loop ? endedRow(rows, lastNow.current, now) : null;
      const w = ended ? rowWindow(ended) : null;
      lastNow.current = now;
      if (w) {
        lastNow.current = Math.max(0, w.from - 0.2);
        void start(lastNow.current);
        frame.current = requestAnimationFrame(tick);
        return;
      }
      if (now >= duration) {
        stop();
        setT(duration);
        return;
      }
      setT(now);
      frame.current = requestAnimationFrame(tick);
    };
    frame.current = requestAnimationFrame(tick);
    return () => {
      if (frame.current !== null) cancelAnimationFrame(frame.current);
    };
  }, [playing, loop, rows, duration, start, stop]);

  useEffect(
    () => () => {
      startId.current += 1;
      engine.current?.dispose();
    },
    [],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (ignoreKey(event)) return;
      if (event.key === ' ') {
        event.preventDefault();
        if (playing || starting) stop();
        else void start(t >= duration - 0.05 ? 0 : t);
      } else if (event.key === 'ArrowRight') {
        event.preventDefault();
        toRow(stepRow(rows, t, 1));
      } else if (event.key === 'ArrowLeft') {
        event.preventDefault();
        toRow(stepRow(rows, t, -1) ?? rows[0] ?? null);
      } else if (event.key === 'l' || event.key === 'L') {
        setLoop((v) => !v);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [playing, starting, t, duration, rows, start, stop, toRow]);

  const sub =
    currentCue && take && !current?.shared
      ? subtitleParts(currentCue.cue, take, t)
      : currentCue
        ? { spoken: '', rest: currentCue.cue.text.trim() }
        : null;
  const sourceLabel = (kind: PaseRow['kind']) => (kind === 'ai' ? p.sourceAi : p.sourceMic);
  const chip =
    current && current.kind !== 'missing'
      ? fmt(p.chip, {
          code: current.code,
          n: current.takeNumber ?? 0,
          source: sourceLabel(current.kind),
        }).toUpperCase()
      : current
        ? fmt(p.chipMissing, { code: current.code }).toUpperCase()
        : null;
  const win = take ? speechWindow(take) : null;
  const rowStart = current ? (rowWindow(current)?.from ?? 0) : 0;
  const takeLen = current ? (rowWindow(current)?.to ?? 0) - rowStart : 0;
  const counterState: CounterState = playing ? 'playing' : 'standby';
  const pct = (x: number) => `${Math.min(100, Math.max(0, (x / duration) * 100))}%`;
  const wide = (a: number, b: number) => `${Math.max(0.3, ((b - a) / duration) * 100)}%`;

  const lane = (label: string, children: React.ReactNode) => (
    <div className="grid grid-cols-[3.5rem_minmax(0,1fr)] items-center gap-2 sm:grid-cols-[5rem_minmax(0,1fr)]">
      <span className="label-mono truncate">{label}</span>
      <div className="bg-surface-2 relative h-9 overflow-hidden rounded">{children}</div>
    </div>
  );

  const modeButton = (id: PaseMode, label: string, short: string) => (
    <button
      type="button"
      aria-pressed={mode === id}
      aria-label={label}
      onClick={() => setMode(id)}
      className={cn(
        'h-8 rounded px-2 text-[0.8125rem] sm:px-3 outline-none focus-visible:ring-2 focus-visible:ring-accent',
        mode === id ? 'bg-bg border-control-border border text-fg' : 'text-fg-muted hover:text-fg',
      )}
    >
      {/* on a phone the short word keeps the heading readable beside the group */}
      <span className="sm:hidden">{short}</span>
      <span className="hidden sm:inline">{label}</span>
    </button>
  );

  return (
    <div className="flex min-h-[calc(100dvh-4rem)] flex-col">
      <StudioHeader
        slug={slug}
        view={studio}
        copy={copy}
        title={fmt(s.paseHeading, { dur: formatTransport(duration), n: rows.length })}
        kicker={copy.studio.kicker}
        switcher={
          <SpaceSwitcher slug={slug} active="pase" take={current?.code ?? null} copy={copy} />
        }
      >
        {/* biome-ignore lint/a11y/useSemanticElements: a button group, not a form fieldset */}
        <div
          role="group"
          aria-label={p.modeLabel}
          className="border-border bg-surface-2/60 flex rounded-md border p-0.5"
        >
          {modeButton('mix', p.mixFull, p.mixShort)}
          {modeButton('voice', p.voiceOnly, p.voiceShort)}
        </div>
      </StudioHeader>

      {empty ? (
        <div className="m-6 rounded-lg border border-dashed p-10 text-center">
          <h2 className="text-lg">{p.emptyTitle}</h2>
          <p className="text-fg-muted mt-2 text-sm">{p.emptyBody}</p>
        </div>
      ) : (
        <div className="grid flex-1 gap-6 p-4 sm:p-6 xl:grid-cols-[minmax(0,1fr)_20rem]">
          <div className="min-w-0 space-y-4">
            <Stage shot={shotAt(shots, t)} time={t} copy={copy} locale={locale}>
              {chip ? (
                <p
                  data-theme="dark"
                  className="label-mono bg-bg/80 text-fg absolute top-3 right-3 rounded px-2 py-1"
                >
                  {chip}
                </p>
              ) : null}
              {sub ? (
                <p
                  role="status"
                  aria-label={p.subtitle}
                  className="absolute right-4 bottom-4 left-4 rounded bg-bg/80 px-4 py-2 text-center text-base text-balance sm:text-xl"
                  data-theme="dark"
                >
                  <span className="text-fg">{sub.spoken}</span>
                  <span className="text-fg-muted/70">
                    {sub.spoken && sub.rest ? ' ' : ''}
                    {sub.rest.trimStart()}
                  </span>
                </p>
              ) : null}
            </Stage>

            <RoomCounter
              time={t}
              fps={studio.project.fps}
              state={counterState}
              enters={null}
              takeCode={current ? current.code : '—'}
              takeLength={takeLen > 0 ? takeLen : null}
              takeClock={current ? Math.max(0, t - rowStart - (win?.start ?? 0)) : null}
              leftLabel={s.counter.left}
              left={current ? Math.max(0, rowStart + takeLen - t) : null}
              copy={copy}
              locale={locale}
            />

            {progress ? (
              <p role="status" className="text-fg-muted text-sm">
                {fmt(p.loading, { done: progress.done, total: progress.total })}
              </p>
            ) : null}
            {failed ? (
              <p role="alert" className="text-destructive flex items-center gap-2 text-sm">
                <TriangleAlert className="size-4" aria-hidden="true" />
                {p.audioError}
              </p>
            ) : unreadable > 0 ? (
              <p role="status" className="text-warn flex items-center gap-2 text-sm">
                <TriangleAlert className="size-4" aria-hidden="true" />
                {fmt(p.unreadable, { n: unreadable })}
              </p>
            ) : null}

            <div
              role="toolbar"
              aria-label={p.transportLabel}
              className="flex flex-wrap items-center gap-3"
            >
              <Button
                variant="outline"
                size="icon"
                aria-label={p.prev}
                onClick={() => toRow(stepRow(rows, t, -1) ?? rows[0] ?? null)}
              >
                <SkipBack aria-hidden="true" />
              </Button>
              <button
                type="button"
                aria-label={playing || starting ? p.pause : p.play}
                aria-keyshortcuts="Space"
                onClick={() =>
                  playing || starting ? stop() : void start(t >= duration - 0.05 ? 0 : t)
                }
                className="bg-fg text-bg flex size-12 items-center justify-center rounded-full outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {playing || starting ? (
                  <Pause className="size-5" aria-hidden="true" />
                ) : (
                  <Play className="size-5" aria-hidden="true" />
                )}
              </button>
              <Button
                variant="outline"
                size="icon"
                aria-label={p.next}
                onClick={() => toRow(stepRow(rows, t, 1))}
              >
                <SkipForward aria-hidden="true" />
              </Button>
              <button
                type="button"
                aria-pressed={loop}
                aria-keyshortcuts="L"
                onClick={() => setLoop((v) => !v)}
                className={cn(
                  'flex h-10 items-center gap-2 rounded-md border px-3 text-sm outline-none focus-visible:ring-2 focus-visible:ring-accent',
                  loop ? 'border-accent text-accent' : 'border-control-border text-fg-muted',
                )}
              >
                <Repeat className="size-4" aria-hidden="true" />
                {p.loop}
              </button>
              <p className="label-mono ml-auto hidden normal-case tracking-normal md:block">
                {p.keys}
              </p>
            </div>

            <section aria-label={p.timeline} className="space-y-2">
              <div className="relative space-y-2">
                {lane(
                  p.laneShots,
                  audio.shots.map((shot) => (
                    <span
                      key={shot.code}
                      className="border-border bg-surface text-fg-muted absolute top-1 bottom-1 truncate border-l px-1 text-[0.625rem]"
                      style={{ left: pct(shot.start_s), width: wide(shot.start_s, shot.end_s) }}
                    >
                      {shot.code}
                    </span>
                  )),
                )}
                {lane(
                  p.laneVoice,
                  <>
                    {rows.map((row) => {
                      const w = rowWindow(row);
                      return w ? (
                        <span
                          key={row.cueId}
                          title={
                            row.kind === 'missing'
                              ? fmt(p.missingClip, { code: row.code })
                              : row.code
                          }
                          className={cn(
                            'absolute top-1.5 bottom-1.5 rounded-sm',
                            KIND_BAR[row.kind],
                            current?.cueId === row.cueId && 'ring-fg ring-1',
                          )}
                          style={{ left: pct(w.from), width: wide(w.from, w.to) }}
                        />
                      ) : null;
                    })}
                    {warnings.head ? (
                      <span
                        title={p.silenceHead}
                        className="border-warn absolute top-0.5 bottom-0.5 left-0 rounded-sm border border-dashed"
                        style={{ width: wide(0, warnings.head.seconds) }}
                      />
                    ) : null}
                    {warnings.tail ? (
                      <span
                        title={p.silenceTail}
                        className="border-warn absolute top-0.5 right-0 bottom-0.5 rounded-sm border border-dashed"
                        style={{ width: wide(0, warnings.tail.seconds) }}
                      />
                    ) : null}
                  </>,
                )}
                {lane(
                  p.laneMusic,
                  mode === 'voice'
                    ? null
                    : audio.music.audible.map((seg) => (
                        <span
                          key={`${seg.segment_id}-${seg.start_s}`}
                          className="bg-tl-music absolute top-1.5 bottom-1.5 rounded-sm opacity-80"
                          style={{ left: pct(seg.start_s), width: wide(seg.start_s, seg.end_s) }}
                        />
                      )),
                )}
                <button
                  type="button"
                  aria-label={p.seek}
                  className="absolute inset-y-0 right-0 left-[3.5rem] cursor-pointer outline-none focus-visible:ring-2 focus-visible:ring-accent sm:left-[5.5rem]"
                  onClick={(e) => {
                    const box = e.currentTarget.getBoundingClientRect();
                    seek(seekTime(e.clientX - box.left, box.width / duration, duration));
                  }}
                >
                  <span
                    aria-hidden="true"
                    className="bg-accent pointer-events-none absolute inset-y-0 w-0.5"
                    style={{ left: pct(t) }}
                  />
                </button>
              </div>
              <ul className="label-mono flex flex-wrap gap-x-4 gap-y-1 normal-case tracking-normal">
                <li className="flex items-center gap-1.5">
                  <span className="bg-tl-voice size-2.5 rounded-sm" aria-hidden="true" />
                  {p.legendRecorded}
                </li>
                <li className="flex items-center gap-1.5">
                  <span className="bg-info size-2.5 rounded-sm" aria-hidden="true" />
                  {p.legendAi}
                </li>
                <li className="flex items-center gap-1.5">
                  <span className="border-warn size-2.5 rounded-sm border" aria-hidden="true" />
                  {p.legendMissing}
                </li>
              </ul>
            </section>
          </div>

          <aside aria-label={p.takesList} className="min-w-0">
            <p className="label-mono mb-3">{p.takesList}</p>
            <ul className="space-y-2">
              {rows.map((row) => (
                <li key={row.cueId}>
                  <button
                    type="button"
                    aria-label={fmt(p.listenAt, { code: row.code })}
                    aria-current={current?.cueId === row.cueId ? 'true' : undefined}
                    onClick={() => toRow(row)}
                    className={cn(
                      'flex w-full items-center gap-3 rounded-lg border px-3 py-2.5 text-left outline-none focus-visible:ring-2 focus-visible:ring-accent',
                      current?.cueId === row.cueId
                        ? 'border-accent bg-accent-soft'
                        : 'border-border bg-surface hover:bg-surface-2',
                    )}
                  >
                    <span
                      aria-hidden="true"
                      className={cn('h-8 w-1 shrink-0 rounded-full', KIND_BAR[row.kind])}
                    />
                    <span className="min-w-0">
                      <span className="data-mono block text-sm font-medium">{row.code}</span>
                      <span className="text-fg-muted block truncate text-[0.8125rem]">
                        {row.kind === 'missing'
                          ? p.rowMissing
                          : row.voice
                            ? fmt(p.rowTakeVoice, {
                                n: row.takeNumber ?? 0,
                                source: sourceLabel(row.kind),
                                voice: row.voice,
                              })
                            : fmt(p.rowTake, {
                                n: row.takeNumber ?? 0,
                                source: sourceLabel(row.kind),
                              })}
                      </span>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          </aside>
        </div>
      )}
    </div>
  );
}
