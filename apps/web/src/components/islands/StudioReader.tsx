// SPDX-License-Identifier: AGPL-3.0-or-later
// E50 · Reader and E50b · booth mode. The pautado on the left, the animatic stage, the take
// header, the director's retake request and note, the take text (teleprompter) with the line
// being read marked, the countdown (three beeps or streamer) and the record button. Recording
// runs on one AudioContext: beeps go out through it, the recorder is fed from it, and the
// project clock is derived from it, so the take lands where the TCR says (spec §7.4).
import {
  Bell,
  ChevronsRight,
  Circle,
  HardDriveUpload,
  MessageSquareQuote,
  Mic,
  Moon,
  RotateCcw,
  Scissors,
  Square,
  TriangleAlert,
} from 'lucide-react';
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, assetUrl } from '../../lib/api.ts';
import { formatDateTime } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import {
  beepTimes,
  markLive,
  openVault,
  prerollStart,
  sha256Hex,
  streamerProgress,
  type Vault,
  type VaultEntry,
  type VaultMeta,
} from '../../lib/studio/index.ts';
import {
  activeLineIndex,
  buildCapture,
  type FlatCue,
  formatClip,
  layoutTake,
  nextTakeNumber,
  type PunchRequest,
  projectTimeAt,
  punchFromSearch,
  punchOverlaps,
  punchWindow,
  type RecordedTakeBody,
  recordingEndS,
  type StudioView,
  shotAt,
  siblingCue,
  slotOffsetS,
  takeFraction,
  timedShots,
} from '../../lib/studio-api.ts';
import { latencyFor } from '../../lib/studio-prefs.ts';
import { type CounterState, formatProjectTc, lineTones } from '../../lib/studio-room.ts';
import { cn } from '../../lib/utils.ts';
import { useEditingPresence } from '../live/useLive.ts';
import { Button } from '../ui/button.tsx';
import { Select } from '../ui/input.tsx';
import { Switch } from '../ui/switch.tsx';
import {
  LevelBar,
  RoomCounter,
  ScriptList,
  SpaceSwitcher,
  StudioHeader,
  studioHref,
  VerticalLevel,
} from './StudioParts.tsx';
import { BlockWarnings, Stage, TramoBar } from './StudioStage.tsx';
import {
  ignoreKey,
  type StudioCopy,
  useMicrophone,
  usePrefs,
  useSelectedCue,
  useStudioView,
} from './StudioState.ts';

type Phase = 'idle' | 'running' | 'saving';

interface Session {
  vaultId: string;
  meta: VaultMeta;
  vaulted: boolean;
  punch: { takeId: string; inS: number; outS: number; motherStartS: number } | null;
  motherSource: AudioBufferSourceNode | null;
  t0: number;
  pStart: number;
  tcIn: number;
  tcOut: number;
  endS: number;
  beeps: number[];
  cueCode: string;
  holeStart: number;
  holeDuration: number;
  voice: string;
  takeNumber: number;
}

interface Pending {
  meta: VaultMeta;
  wav: Blob;
  /** The WAV is also in this browser's vault (it survives a reload). */
  vaulted: boolean;
  /** The API refused the take itself (not a network failure): retrying cannot help. */
  refused?: boolean;
}

const decoded = new Map<string, Promise<AudioBuffer | null>>();

/** A take's audio decoded on the studio context, once per page (the punch-in pre-roll). */
function decodeTake(ctx: AudioContext, assetId: string): Promise<AudioBuffer | null> {
  let job = decoded.get(assetId);
  if (!job) {
    job = fetch(assetUrl(assetId))
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(String(r.status)))))
      .then((b) => ctx.decodeAudioData(b))
      .catch(() => null);
    decoded.set(assetId, job);
  }
  return job;
}

const round3 = (x: number) => Math.round(x * 1000) / 1000;

function scheduleBeep(ctx: AudioContext, at: number) {
  const osc = ctx.createOscillator();
  const gain = ctx.createGain();
  const level = 10 ** (-18 / 20); // −18 dBFS
  osc.frequency.value = 1000;
  gain.gain.setValueAtTime(0, at);
  gain.gain.linearRampToValueAtTime(level, at + 0.002);
  gain.gain.setValueAtTime(level, at + 0.098);
  gain.gain.linearRampToValueAtTime(0, at + 0.1);
  osc.connect(gain).connect(ctx.destination);
  osc.start(at);
  osc.stop(at + 0.11);
}

function useReducedMotion() {
  const [reduced, setReduced] = useState(false);
  useEffect(() => {
    const query = window.matchMedia('(prefers-reduced-motion: reduce)');
    setReduced(query.matches);
    const on = () => setReduced(query.matches);
    query.addEventListener('change', on);
    return () => query.removeEventListener('change', on);
  }, []);
  return reduced;
}

/** How far the dock reaches up from the bottom of the window, so the assistant badge
 *  (layouts/Studio.astro) rides above it: its height changes when it wraps. */
function trackDock(dock: HTMLDivElement) {
  const root = document.documentElement;
  const update = () => {
    const reach = Math.max(0, window.innerHeight - dock.getBoundingClientRect().top);
    root.style.setProperty('--studio-dock', `${Math.round(reach)}px`);
  };
  const observer = new ResizeObserver(update);
  observer.observe(dock);
  observer.observe(document.body);
  window.addEventListener('resize', update);
  window.addEventListener('scroll', update, { passive: true });
  return () => {
    observer.disconnect();
    window.removeEventListener('resize', update);
    window.removeEventListener('scroll', update);
    root.style.removeProperty('--studio-dock');
  };
}

export default function StudioReader({
  slug,
  initial,
  copy,
  locale,
  canEdit,
  recordist = '',
}: {
  slug: string;
  initial: StudioView;
  copy: StudioCopy;
  locale: Locale;
  canEdit: boolean;
  /** Who is at the microphone: the take's voice when neither the cue nor its block names one. */
  recordist?: string;
}) {
  const t = copy.studio;
  const { api, view, setView, notice } = useStudioView(slug, initial, copy);
  const { flat, select } = useSelectedCue(view);
  const [prefs, update] = usePrefs();
  const mic = useMicrophone(prefs, update);
  const reduced = useReducedMotion();

  const [booth, setBooth] = useState(false);
  const [phase, setPhase] = useState<Phase>('idle');
  const [clock, setClock] = useState(0);
  const [pending, setPending] = useState<Pending | null>(null);
  const [recError, setRecError] = useState<string | null>(null);
  const [punch, setPunch] = useState<PunchRequest | null>(null);
  const [vault, setVault] = useState<Vault | null>(null);
  const [unsent, setUnsent] = useState<VaultEntry[]>([]);
  const session = useRef<Session | null>(null);
  const viewRef = useRef(view);
  viewRef.current = view;
  const raf = useRef<number | null>(null);
  const finishing = useRef(false);

  const shots = useMemo(() => timedShots(view), [view]);
  const cue = flat?.cue ?? null;
  const block = flat?.block ?? null;
  // At the microphone: the pill's «Actualizar» never reloads or replaces the view under a take.
  useEditingPresence(slug, phase !== 'idle' && cue ? { kind: 'take', id: cue.code } : null);
  // ── Punch-in (spec §8.1): `?punch=<take>&in=..&out=..`, from Tomas ──
  useEffect(() => setPunch(punchFromSearch(window.location.search)), []);
  const mother =
    punch && cue
      ? (cue.takes.find((x) => x.id === punch.takeId && x.number !== null) ?? null)
      : null;
  const punchTaken = punch && mother ? punchOverlaps(mother, punch.inS, punch.outS) : false;
  const punchWin =
    punch && mother && !punchTaken ? punchWindow(mother, punch.inS, punch.outS) : null;
  const clearPunch = useCallback(() => {
    setPunch(null);
    const url = new URL(window.location.href);
    for (const key of ['punch', 'in', 'out']) url.searchParams.delete(key);
    window.history.replaceState(null, '', url);
  }, []);
  const winIn = punchWin?.tcIn ?? cue?.tc_in_s ?? null;
  const winOut = punchWin?.tcOut ?? cue?.tc_out_s ?? null;
  const canRecord =
    canEdit &&
    cue !== null &&
    winIn !== null &&
    winOut !== null &&
    phase === 'idle' &&
    (!punch || punchWin !== null);
  const takeNo = cue ? nextTakeNumber(cue) : 1;

  // ── Vault (spec §7.2): takes not yet in the API, kept in this browser ──
  const refreshUnsent = useCallback(
    async (v: Vault | null) => {
      if (!v) return;
      try {
        setUnsent(await v.list(slug));
      } catch {
        setUnsent([]);
      }
    },
    [slug],
  );
  useEffect(() => {
    let live = true;
    void openVault().then((v) => {
      if (!live) return;
      setVault(v);
      void refreshUnsent(v);
    });
    return () => {
      live = false;
    };
  }, [refreshUnsent]);

  /**
   * Why the API refused a punch-in, in the catalog's words: another browser may have recorded an
   * overlapping stretch (or removed the mother) since this page loaded. The fresh view also turns the
   * banner into the overlap notice and stops the same stretch from being recorded again.
   */
  const punchRefusal = useCallback(
    async (body: Pending['meta']['body']): Promise<string | null> => {
      const motherId = body?.punch_of_take_id;
      const inS = body?.punch_in_s;
      const outS = body?.punch_out_s;
      if (!motherId || typeof inS !== 'number' || typeof outS !== 'number') return null;
      try {
        const fresh = await api.view(slug);
        setView(fresh);
        const mother = fresh.blocks
          .flatMap((b) => b.cues)
          .flatMap((c) => c.takes)
          .find((x) => x.id === motherId);
        if (!mother) return t.record.punchGone;
        return punchOverlaps(mother, inS, outS) ? t.takes.punchOverlap : null;
      } catch {
        return null;
      }
    },
    [api, slug, setView, t.record.punchGone, t.takes.punchOverlap],
  );

  const upload = useCallback(
    async (item: Pending) => {
      const code = viewRef.current.blocks
        .flatMap((b) => b.cues)
        .find((c) => c.id === item.meta.cueId)?.code;
      if (!code || !item.meta.body) {
        setRecError(t.record.cueGone);
        return;
      }
      setPhase('saving');
      setRecError(null);
      const meta = item.meta;
      try {
        if (!meta.assetId) {
          const asset = await api.uploadVoice(slug, item.wav, meta.name);
          meta.assetId = asset.id;
          meta.assetSha256 = asset.sha256;
          if (item.vaulted) await vault?.saveMeta(meta);
        }
        setView(
          await api.addTake(slug, code, {
            ...(meta.body as Omit<RecordedTakeBody, 'asset_id'>),
            asset_id: meta.assetId,
          }),
        );
        setPending(null);
        if (meta.body?.punch_of_take_id) clearPunch();
        // the take leaves this browser only when the API holds the same bytes
        if (item.vaulted && vault && meta.assetSha256) {
          if ((await sha256Hex(item.wav)) === meta.assetSha256) await vault.remove(meta.id);
        }
      } catch (error) {
        const kind = error instanceof ApiError ? error.kind : 'network';
        if (kind === 'validation' || kind === 'not_found' || kind === 'conflict') {
          setPending({ ...item, refused: true });
          setRecError(
            fmt(t.record.refused, {
              reason: (await punchRefusal(meta.body)) ?? copy.errors[kind] ?? t.failed,
            }),
          );
        } else {
          setPending(item);
          setRecError(item.vaulted ? t.record.uploadFailedKept : t.record.uploadFailed);
        }
      } finally {
        setPhase('idle');
        void refreshUnsent(vault);
      }
    },
    [
      api,
      slug,
      setView,
      vault,
      refreshUnsent,
      clearPunch,
      punchRefusal,
      copy.errors,
      t.failed,
      t.record,
    ],
  );

  /** The take body: where its file lands and how it was captured (spec §7.4). */
  const bodyFor = useCallback(
    (
      s: Session,
      startContextTime: number,
      rec: { method: 'worklet' | 'mediarecorder'; lossy: boolean; sampleRate: number },
    ) => {
      const { ctx, settings, deviceLabel } = mic.current();
      const measured = latencyFor(prefs, prefs.micId, prefs.sinkId);
      const estimated =
        (ctx?.baseLatency ?? 0) +
        ((ctx as (AudioContext & { outputLatency?: number }) | null)?.outputLatency ?? 0);
      const latencyS = measured?.seconds ?? estimated;
      const projectStartS = projectTimeAt(startContextTime, s.t0, s.pStart);
      const capture = buildCapture({
        method: rec.method,
        lossy: rec.lossy,
        sampleRate: rec.sampleRate,
        settings: { ...(settings ?? {}) } as Record<string, unknown>,
        deviceLabel,
        userAgent: navigator.userAgent,
        latencyS: round3(latencyS),
        latencyMethod: measured?.method ?? 'estimated',
        holeDurationS: round3(s.holeDuration),
        prerollS: round3(s.tcIn - (projectStartS - latencyS)),
      });
      const body: Omit<RecordedTakeBody, 'asset_id'> = {
        voice: s.voice,
        duration_s: round3(s.tcOut - s.tcIn),
        slot_offset_s: slotOffsetS({ projectStartS, latencyS, holeStartS: s.holeStart }),
        capture,
      };
      if (s.punch) {
        body.punch_of_take_id = s.punch.takeId;
        body.punch_in_s = round3(s.punch.inS);
        body.punch_out_s = round3(s.punch.outS);
        // where this file starts from the mother's file start: the child follows her
        capture.parent_offset_s = round3(projectStartS - latencyS - s.punch.motherStartS);
      }
      return body;
    },
    [mic, prefs],
  );

  const finish = useCallback(
    async (discard: boolean) => {
      const s = session.current;
      const { recorder, ctx } = mic.current();
      if (!s || !recorder || !ctx || finishing.current) return;
      finishing.current = true;
      if (raf.current !== null) cancelAnimationFrame(raf.current);
      session.current = null;
      try {
        s.motherSource?.stop();
      } catch {
        // already ended
      }
      try {
        const result = await recorder.stop();
        recorder.onCapture(null);
        const startedBeforeEntry = projectTimeAt(ctx.currentTime, s.t0, s.pStart) < s.tcIn;
        if (discard || startedBeforeEntry) {
          if (s.vaulted) {
            await vault?.finish(s.meta);
            await vault?.remove(s.vaultId);
          }
          setPhase('idle');
          return;
        }
        const meta: VaultMeta = {
          ...s.meta,
          sampleRate: result.sampleRate,
          state: 'done',
          body: bodyFor(s, result.startContextTime, result),
        };
        if (s.vaulted) await vault?.finish(meta);
        await upload({ meta, wav: result.wav, vaulted: s.vaulted });
      } catch {
        setRecError(t.record.failed);
        setPhase('idle');
      } finally {
        markLive(s.vaultId, false);
        finishing.current = false;
      }
    },
    [mic, upload, vault, bodyFor, t.record.failed],
  );

  const start = useCallback(async () => {
    if (!flat || !canRecord || winIn === null || winOut === null) return;
    const { cue: c, block: b } = flat;
    setRecError(null);
    const opened = await mic.open();
    const { ctx, recorder } = mic.current();
    if (!opened || !recorder || !ctx) {
      setRecError(t.record.noMic);
      return;
    }
    const pStart = Math.max(0, prerollStart(winIn, prefs.prerollS));
    // the mother sounds in the pre-roll of a punch-in, so the narrator comes in on her
    const motherBuf = punchWin && mother?.asset_id ? await decodeTake(ctx, mother.asset_id) : null;
    const t0 = ctx.currentTime + 0.2;
    const beeps =
      prefs.countdown === 'beeps'
        ? beepTimes(winIn, { count: prefs.beepCount, spacing: prefs.beepSpacing })
        : [];
    for (const beep of beeps) {
      if (beep >= pStart) scheduleBeep(ctx, t0 + (beep - pStart));
    }
    let motherSource: AudioBufferSourceNode | null = null;
    if (motherBuf && punchWin) {
      const from = Math.max(pStart, punchWin.motherStartS);
      if (winIn > from) {
        motherSource = ctx.createBufferSource();
        motherSource.buffer = motherBuf;
        motherSource.connect(ctx.destination);
        motherSource.start(t0 + (from - pStart), from - punchWin.motherStartS, winIn - from);
      }
    }
    const number = punchWin && mother ? (mother.number ?? 0) : nextTakeNumber(c);
    const vaultId = crypto.randomUUID();
    const meta: VaultMeta = {
      id: vaultId,
      slug,
      cueId: c.id,
      cueCode: c.code,
      takeNumber: number,
      name: punchWin ? `${c.code}-t${number}-punch.wav` : `${c.code}-t${number}.wav`,
      createdAt: new Date().toISOString(),
      sampleRate: ctx.sampleRate,
      minS: winIn - pStart,
      state: 'recording',
    };
    const vaulted = vault !== null && recorder.streams && vault.begin(meta);
    const s: Session = {
      vaultId,
      meta,
      vaulted,
      punch:
        punch && punchWin
          ? {
              takeId: punch.takeId,
              inS: punch.inS,
              outS: punch.outS,
              motherStartS: punchWin.motherStartS,
            }
          : null,
      motherSource,
      t0,
      pStart,
      tcIn: winIn,
      tcOut: winOut,
      endS: punchWin ? winOut + 1 : recordingEndS(winOut),
      beeps,
      cueCode: c.code,
      holeStart: b.hole?.start_s ?? 0,
      holeDuration: b.hole ? b.hole.end_s - b.hole.start_s : 0,
      // `||`: an empty speaker or author falls through (the API refuses an empty voice)
      voice: mother?.voice || c.speaker || b.author || recordist,
      takeNumber: number,
    };
    session.current = s;
    if (vaulted && vault) {
      markLive(vaultId, true);
      let first = true;
      recorder.onCapture((samples, frame) => {
        if (first) {
          first = false;
          // written at the first block: a crash after it still knows where the take goes
          meta.body = bodyFor(s, frame / ctx.sampleRate, {
            method: 'worklet',
            lossy: false,
            sampleRate: ctx.sampleRate,
          });
          void vault.saveMeta(meta);
        }
        vault.write(vaultId, samples);
      });
    }
    recorder.start();
    mic.resetMax();
    setClock(pStart);
    setPhase('running');
    const tick = () => {
      const s = session.current;
      if (!s) return;
      const p = projectTimeAt(ctx.currentTime, s.t0, s.pStart);
      setClock(Math.max(s.pStart, p));
      if (p >= s.endS) void finish(false);
      else raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
  }, [
    flat,
    canRecord,
    winIn,
    winOut,
    punch,
    punchWin,
    mother,
    slug,
    vault,
    bodyFor,
    recordist,
    mic,
    prefs,
    finish,
    t.record.noMic,
  ]);

  useEffect(
    () => () => {
      if (raf.current !== null) cancelAnimationFrame(raf.current);
    },
    [],
  );

  // ── Keyboard (spec §4.5): never inside a field ──
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (ignoreKey(event)) return;
      const key = event.key;
      if (key === 'r' || key === 'R') {
        if (canRecord) {
          event.preventDefault();
          void start();
        }
      } else if (key === ' ') {
        if (phase === 'running') {
          event.preventDefault();
          void finish(false);
        }
      } else if (key === 'ArrowLeft' || key === 'ArrowRight') {
        if (phase !== 'idle' || !cue) return;
        const next = siblingCue(view, cue.code, key === 'ArrowRight' ? 1 : -1);
        if (next) select(next.cue.code);
      } else if (key === 'c' || key === 'C') {
        setBooth((value) => !value);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [canRecord, phase, cue, view, start, finish, select]);

  if (!flat || !cue || !block) {
    return (
      <div className="p-8">
        <p className="text-fg-muted">{t.empty}</p>
      </div>
    );
  }

  const running = phase === 'running';
  const tcIn = winIn ?? 0;
  const tcOut = winOut ?? 0;
  const fraction = running ? takeFraction(clock, tcIn, tcOut) : 0;
  const lines = layoutTake(cue.text, cue.marks, cue.text_start, 40);
  // «Ritmo propuesto» off: the text never advances by time and no line is highlighted.
  const tones = lineTones({
    lines: lines.length,
    followPace: prefs.followPace,
    paced: activeLineIndex(lines, fraction),
    running,
  });
  const beepsPassed = session.current?.beeps.filter((b) => b <= clock).length ?? 0;
  const beepCount = prefs.countdown === 'beeps' ? prefs.beepCount : 0;
  const untilEntry = Math.max(0, tcIn - clock);
  const inCountdown = running && clock < tcIn;
  const stageTime = running ? clock : tcIn;
  const preStart = session.current?.pStart ?? Math.max(0, prerollStart(tcIn, prefs.prerollS));
  const counterState: CounterState = running ? (inCountdown ? 'preroll' : 'recording') : 'standby';
  const takeLength = Math.max(0, tcOut - tcIn);

  const recordLabel = running
    ? t.record.stop
    : phase === 'saving'
      ? t.record.saving
      : punchWin && mother
        ? fmt(t.record.punchButton, { n: mother.number ?? 0 })
        : fmt(t.record.button, { code: cue.code, n: takeNo });

  const recordButton = (
    <button
      type="button"
      onClick={() => (running ? void finish(false) : void start())}
      disabled={running ? false : !canRecord}
      aria-keyshortcuts={running ? 'Space' : 'R'}
      className={cn(
        'inline-flex h-12 w-full items-center justify-center gap-2 whitespace-nowrap rounded-md px-5 text-sm font-medium outline-none transition-colors focus-visible:ring-2 focus-visible:ring-accent disabled:opacity-50 sm:w-auto',
        running
          ? 'border-destructive text-destructive border bg-transparent'
          : 'bg-destructive text-accent-fg hover:opacity-90',
      )}
    >
      {running ? (
        <Square className="size-4" aria-hidden="true" />
      ) : (
        <Circle className="size-3.5 fill-current" aria-hidden="true" />
      )}
      {recordLabel}
      <kbd className="label-mono rounded border border-current px-1.5 opacity-70">
        {running ? '␣' : 'R'}
      </kbd>
    </button>
  );

  const countdownToggle = (
    // biome-ignore lint/a11y/useSemanticElements: a button group, not a form fieldset
    <div
      role="group"
      aria-label={t.countdown.label}
      className="border-border bg-surface-2/60 flex rounded-md border p-0.5"
    >
      {(['beeps', 'streamer'] as const).map((mode) => (
        <button
          key={mode}
          type="button"
          aria-pressed={prefs.countdown === mode}
          disabled={phase !== 'idle'}
          onClick={() => update({ countdown: mode })}
          className={cn(
            'flex h-8 items-center gap-2 whitespace-nowrap rounded px-3 text-[0.8125rem] outline-none focus-visible:ring-2 focus-visible:ring-accent',
            prefs.countdown === mode
              ? 'bg-bg border-control-border border text-fg'
              : 'text-fg-muted',
          )}
        >
          {mode === 'beeps' ? (
            <Bell className="size-3.5" aria-hidden="true" />
          ) : (
            <ChevronsRight className="size-3.5" aria-hidden="true" />
          )}
          {mode === 'beeps' ? fmt(t.countdown.beeps, { n: prefs.beepCount }) : t.countdown.streamer}
        </button>
      ))}
    </div>
  );

  const paceSwitch = (
    <div className="flex items-center gap-3">
      <Switch
        id="studio-pace"
        checked={prefs.followPace}
        onCheckedChange={(on) => update({ followPace: on })}
      />
      <label htmlFor="studio-pace" className="min-w-0">
        <span className="block text-sm font-medium">{t.spaces.cabinUi.pace}</span>
        <span className="text-fg-muted hidden max-w-[17rem] text-[0.75rem] leading-snug md:block">
          {t.spaces.cabinUi.paceHelp}
        </span>
      </label>
    </div>
  );

  const tramo = {
    startS: preStart,
    tcIn,
    tcOut,
    endS: punchWin ? tcOut + 1 : recordingEndS(tcOut),
  };
  const tramoBar =
    winIn !== null && winOut !== null ? (
      <TramoBar
        tramo={tramo}
        now={running ? clock : null}
        cueCode={cue.code}
        copy={copy}
        locale={locale}
      />
    ) : null;

  const stage = (small: boolean) => (
    <Stage
      shot={shotAt(shots, stageTime)}
      time={stageTime}
      suffix={inCountdown ? t.stage.preroll : undefined}
      copy={copy}
      locale={locale}
      small={small}
    >
      {inCountdown && prefs.countdown === 'beeps' ? (
        <div
          data-theme="dark"
          className="bg-bg/80 text-fg absolute bottom-4 left-1/2 flex -translate-x-1/2 items-center gap-3 rounded-full px-4 py-2"
        >
          <div className="flex gap-1.5" aria-hidden="true">
            {Array.from({ length: beepCount }).map((_, i) => (
              <span
                // biome-ignore lint/suspicious/noArrayIndexKey: fixed set of dots
                key={i}
                className={cn(
                  'size-3.5 rounded-full',
                  i < beepsPassed ? 'bg-accent' : 'bg-fg-muted/40',
                )}
              />
            ))}
          </div>
          <p className="text-sm" aria-live="polite">
            {fmt(t.countdown.entersIn, { s: Math.ceil(untilEntry) })}
          </p>
        </div>
      ) : null}
      {inCountdown && prefs.countdown === 'streamer' ? (
        reduced ? (
          <p
            className="absolute inset-0 flex items-center justify-center text-7xl text-tl-fg"
            aria-live="polite"
          >
            {Math.max(1, Math.ceil(untilEntry))}
          </p>
        ) : (
          <div
            aria-hidden="true"
            className="bg-accent absolute top-0 bottom-0 w-1.5"
            style={{
              left: `${streamerProgress(clock, tcIn, 2) * 100}%`,
              boxShadow: '-60px 0 40px -20px var(--accent)',
            }}
          />
        )
      ) : null}
      {running && !inCountdown ? (
        <div className="bg-border absolute right-0 bottom-0 left-0 h-1">
          <div className="bg-accent h-full" style={{ width: `${fraction * 100}%` }} />
        </div>
      ) : null}
    </Stage>
  );

  const unsentRows = unsent.filter((e) => e.meta.id !== pending?.meta.id);
  const unsentBanner =
    unsentRows.length > 0 ? (
      <ul className="space-y-2">
        {unsentRows.map((entry) => {
          const code = view.blocks
            .flatMap((b) => b.cues)
            .find((c) => c.id === entry.meta.cueId)?.code;
          return (
            <li
              key={entry.meta.id}
              className="border-warn bg-surface flex flex-wrap items-center gap-3 rounded-md border px-3.5 py-2"
            >
              <HardDriveUpload className="text-warn size-4" aria-hidden="true" />
              <span className="label-mono text-warn">{t.record.unsentLabel}</span>
              <span className="min-w-0 flex-1 text-sm">
                {code
                  ? fmt(t.record.unsentDetail, {
                      code,
                      n: entry.meta.takeNumber,
                      d: formatClip(entry.durationS, locale),
                      when: formatDateTime(locale, entry.meta.createdAt),
                    })
                  : fmt(t.record.unsentGone, { code: entry.meta.cueCode })}
              </span>
              {code && canEdit ? (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={phase !== 'idle'}
                  onClick={() => void upload({ meta: entry.meta, wav: entry.wav, vaulted: true })}
                >
                  {t.record.unsentUpload}
                </Button>
              ) : null}
              <Button
                variant="ghost"
                size="sm"
                disabled={phase !== 'idle'}
                onClick={async () => {
                  await vault?.remove(entry.meta.id);
                  void refreshUnsent(vault);
                }}
              >
                {t.record.unsentDiscard}
              </Button>
            </li>
          );
        })}
      </ul>
    ) : null;

  const punchBanner =
    punch && cue ? (
      <div className="border-accent bg-surface flex flex-wrap items-center gap-3 rounded-md border px-3.5 py-2">
        <Scissors className="text-accent size-4" aria-hidden="true" />
        <span className="min-w-0 flex-1 text-sm">
          {punchTaken
            ? t.takes.punchOverlap
            : mother && punchWin
              ? fmt(t.record.punchBanner, {
                  n: mother.number ?? 0,
                  k: mother.children.length + 1,
                  from: formatClip(punch.inS, locale),
                  to: formatClip(punch.outS, locale),
                })
              : t.record.punchGone}
        </span>
        <Button variant="ghost" size="sm" disabled={phase !== 'idle'} onClick={clearPunch}>
          {t.record.punchCancel}
        </Button>
      </div>
    ) : null;

  const retakeBanner = cue.retake_request ? (
    <div className="border-warn text-warn flex flex-wrap items-center gap-3 rounded-md border px-4 py-2 text-sm">
      <RotateCcw className="size-4 shrink-0" aria-hidden="true" />
      <span className="label-mono text-warn">{t.take.retakeBanner}</span>
      <span className="text-fg">{cue.retake_request}</span>
    </div>
  ) : null;

  const directionNote = cue.direction ? (
    <div className="border-border bg-surface flex items-start gap-3 rounded-md border px-4 py-3">
      <MessageSquareQuote className="text-info mt-0.5 size-4 shrink-0" aria-hidden="true" />
      <div>
        <p className="label-mono text-info">{`${t.take.direction} · ${cue.code}`}</p>
        <p className="mt-1 text-[0.9375rem]">{cue.direction}</p>
      </div>
    </div>
  ) : null;

  const takeText = (size: string, tall = false) => (
    <section
      className={cn('font-medium leading-[1.3]', tall ? 'space-y-3' : 'space-y-1', size)}
      aria-label={t.take.textLabel}
    >
      {lines.map((line, i) => (
        <p
          // biome-ignore lint/suspicious/noArrayIndexKey: lines are positional
          key={i}
          aria-current={tones[i] === 'current' ? 'true' : undefined}
          className={cn(
            'border-l-4 pl-3',
            tones[i] === 'current' && 'border-accent text-fg',
            tones[i] === 'plain' && 'text-fg border-transparent',
            tones[i] === 'done' && 'text-fg-muted border-transparent',
            tones[i] === 'ahead' && 'text-fg-muted/55 border-transparent',
          )}
        >
          {line.parts.map((part, j) =>
            part.kind === 'text' ? (
              // biome-ignore lint/suspicious/noArrayIndexKey: parts are positional
              <span key={j}>{part.text}</span>
            ) : part.kind === 'cut' ? (
              // biome-ignore lint/suspicious/noArrayIndexKey: parts are positional
              <span key={j} role="img" className="text-fg-muted" aria-label={t.take.cut}>
                ·
              </span>
            ) : (
              // biome-ignore lint/suspicious/noArrayIndexKey: parts are positional
              <span key={j} role="img" className="text-info ml-2" aria-label={t.marks[part.mark]}>
                {part.mark === 'pause' ? '/' : part.mark === 'long_pause' ? '//' : '’'}
              </span>
            ),
          )}
        </p>
      ))}
    </section>
  );

  // ── Booth (E110b): full screen black, always dark ──
  if (booth) {
    const left = running ? Math.max(0, tcOut - clock) : takeLength;
    const sep = locale === 'es' ? ',' : '.';
    return (
      <div
        data-theme="dark"
        className="bg-bg text-fg fixed inset-0 z-50 flex flex-col overflow-hidden"
      >
        <div className="grid grid-cols-[minmax(0,1fr)_auto] items-start gap-x-4 gap-y-2 px-4 pt-4 sm:px-8 lg:grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)]">
          <p
            role="status"
            className={cn(
              'label-mono flex w-fit items-center gap-3 rounded-md px-4 py-2',
              running ? 'bg-destructive text-accent-fg' : 'border-control-border text-fg border',
            )}
          >
            <span
              className={cn('size-2.5 rounded-full', running ? 'bg-accent-fg' : 'bg-fg-muted')}
              aria-hidden="true"
            />
            {running
              ? fmt(t.spaces.boothUi.recording, { code: cue.code, n: takeNo })
              : t.spaces.boothUi.standby}
          </p>
          <div className="order-last col-span-2 text-center lg:order-none lg:col-span-1">
            <p className="label-mono">{fmt(t.spaces.counter.tc, { fps: view.project.fps })}</p>
            <p className="data-mono text-[2.75rem] leading-tight font-medium sm:text-[4.5rem] xl:text-[5.25rem]">
              {formatProjectTc(running ? clock : preStart, view.project.fps)}
            </p>
          </div>
          <div className="text-right">
            <p className="label-mono">{t.spaces.boothUi.left}</p>
            <p className="data-mono text-accent text-[1.75rem] sm:text-[2.5rem]">
              {(Math.round(left * 10) / 10).toFixed(1).replace('.', sep)} s
            </p>
          </div>
        </div>
        <div className="flex min-h-0 flex-1 gap-4 px-4 py-4 sm:px-8">
          <div className="flex min-h-0 min-w-0 flex-1 flex-col gap-6 overflow-y-auto lg:flex-row lg:items-center">
            <div className="w-full shrink-0 lg:w-[38%]">{stage(true)}</div>
            <div className="min-w-0 flex-1 space-y-3">
              {cue.direction ? (
                <p className="label-mono text-info normal-case tracking-wide">
                  {fmt(t.spaces.boothUi.direction, { text: cue.direction })}
                </p>
              ) : null}
              {takeText('text-[1.75rem] sm:text-[2.5rem] xl:text-[2.875rem]', true)}
            </div>
          </div>
          <div className="flex shrink-0 flex-col items-center gap-1" aria-hidden="true">
            <VerticalLevel peakDb={mic.meter.peakDb} label={t.spaces.boothUi.levelLabel} />
          </div>
        </div>
        <div className="border-border space-y-3 border-t px-4 pt-3 pb-4 sm:px-8">
          {tramoBar}
          <div className="flex flex-wrap items-center justify-between gap-3">
            {paceSwitch}
            <div className="flex w-full flex-wrap items-center gap-3 sm:w-auto">
              <div className="flex-1 sm:flex-none">{recordButton}</div>
              <button
                type="button"
                onClick={() => setBooth(false)}
                aria-keyshortcuts="C"
                className="label-mono border-control-border hover:bg-surface-2 text-fg flex h-12 shrink-0 items-center gap-2 rounded-md border px-4 outline-none focus-visible:ring-2 focus-visible:ring-accent"
              >
                {t.spaces.boothUi.leave}
                <kbd className="border-border rounded border px-1.5">C</kbd>
              </button>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // ── Cabina (E110a) ──
  const deviceName = mic.state === 'ready' && mic.deviceLabel ? mic.deviceLabel : '';
  const peakKnown =
    mic.state === 'ready' && Number.isFinite(mic.meter.peakDb) && mic.meter.peakDb > -100;
  const sinkLabel = prefs.sinkId
    ? mic.outputs.find((d) => d.deviceId === prefs.sinkId)?.label ||
      t.spaces.cabinUi.micOutHeadphones
    : t.spaces.cabinUi.micOutSystem;
  const chipText = deviceName
    ? [deviceName, peakKnown ? `${Math.round(mic.meter.peakDb)} dB` : null, sinkLabel]
        .filter(Boolean)
        .join(' · ')
    : t.spaces.cabinUi.micIdle;
  const micChip = (
    <a
      href={studioHref(slug, 'room', cue.code)}
      aria-label={fmt(t.spaces.cabinUi.micChipLabel, { text: chipText })}
      className="border-control-border hover:bg-surface-2 flex h-9 max-w-[22rem] min-w-0 items-center gap-2 rounded-md border px-2.5 text-[0.75rem] outline-none focus-visible:ring-2 focus-visible:ring-accent sm:px-3"
    >
      <span
        aria-hidden="true"
        className={cn(
          'size-2 shrink-0 rounded-full',
          mic.state === 'ready'
            ? 'bg-ok'
            : mic.state === 'error'
              ? 'bg-destructive'
              : 'bg-fg-muted',
        )}
      />
      <span className="hidden min-w-0 truncate sm:inline">{chipText}</span>
      <Mic className="size-4 shrink-0 sm:hidden" aria-hidden="true" />
    </a>
  );
  const darkButton = (
    <Button
      variant="outline"
      onClick={() => setBooth(true)}
      aria-keyshortcuts="C"
      aria-label={t.spaces.cabinUi.dark}
    >
      <Moon aria-hidden="true" />
      <span className="hidden sm:inline">{t.spaces.cabinUi.dark}</span>
      <kbd className="label-mono border-border hidden rounded border px-1 sm:inline">C</kbd>
    </Button>
  );

  return (
    <div className="flex min-h-[calc(100dvh-4rem)] flex-col">
      <StudioHeader
        slug={slug}
        view={view}
        copy={copy}
        title={fmt(t.take.heading, { code: cue.code, index: cue.index, total: cue.total })}
        switcher={<SpaceSwitcher slug={slug} active="cabin" take={cue.code} copy={copy} />}
      >
        {micChip}
        {darkButton}
      </StudioHeader>

      <div className="grid flex-1 xl:grid-cols-[15rem_minmax(0,1fr)]">
        <ScriptList
          locale={locale}
          view={view}
          current={cue.code}
          recordingCode={running ? cue.code : null}
          onSelect={(code) => phase === 'idle' && select(code)}
          copy={copy}
          className="border-border bg-surface/40 hidden border-r py-4 xl:flex"
        />
        <section className="flex min-w-0 flex-col gap-4 p-4 sm:p-6">
          <div className="xl:hidden">
            <Select
              aria-label={t.pautado.label}
              value={cue.code}
              disabled={phase !== 'idle'}
              onChange={(e) => select(e.target.value)}
              className="w-auto"
            >
              {view.blocks
                .flatMap((b) => b.cues)
                .map((c) => (
                  <option key={c.id} value={c.code}>
                    {c.code}
                  </option>
                ))}
            </Select>
          </div>
          {stage(false)}
          <RoomCounter
            time={running ? clock : preStart}
            fps={view.project.fps}
            state={counterState}
            enters={running ? untilEntry : Math.max(0, tcIn - preStart)}
            takeCode={cue.code}
            takeLength={takeLength}
            takeClock={running ? Math.max(0, clock - tcIn) : 0}
            copy={copy}
            locale={locale}
          />
          <div className="hidden sm:block">{tramoBar}</div>
          <BlockWarnings warnings={block.warnings} copy={copy} />
          {unsentBanner}
          {punchBanner}
          {retakeBanner}
          {directionNote}
          {takeText('text-[1.375rem] sm:text-[1.625rem] xl:text-[1.75rem]')}
          {recError || pending ? (
            <div
              role="alert"
              className="border-destructive text-destructive flex flex-wrap items-center gap-3 rounded-md border px-4 py-2 text-sm"
            >
              <TriangleAlert className="size-4" aria-hidden="true" />
              {recError}
              {pending && !pending.refused ? (
                <Button
                  variant="outline"
                  size="sm"
                  onClick={() => void upload(pending)}
                  disabled={phase !== 'idle'}
                >
                  {t.record.retry}
                </Button>
              ) : null}
              {pending?.refused ? (
                <Button
                  variant="outline"
                  size="sm"
                  disabled={phase !== 'idle'}
                  onClick={async () => {
                    if (pending.vaulted) await vault?.remove(pending.meta.id);
                    setPending(null);
                    setRecError(null);
                    void refreshUnsent(vault);
                  }}
                >
                  {t.record.unsentDiscard}
                </Button>
              ) : null}
            </div>
          ) : null}
          {notice ? (
            <p
              role={notice.tone === 'error' ? 'alert' : 'status'}
              className={cn(
                'text-sm',
                notice.tone === 'error' ? 'text-destructive' : 'text-fg-muted',
              )}
            >
              {notice.text}
            </p>
          ) : null}
          <p className="label-mono mt-auto hidden pt-6 normal-case tracking-normal xl:flex xl:justify-between">
            <span>{t.keys.marks}</span>
            <span>{t.keys.shortcuts}</span>
          </p>
        </section>
      </div>

      {/* The dock: pace, countdown, level and the record button. It clears the assistant badge. */}
      <div
        ref={trackDock}
        className="border-border bg-surface @container sticky bottom-0 z-30 border-t px-4 py-3 sm:px-6"
      >
        <div className="flex flex-wrap items-center gap-x-6 gap-y-3 @5xl:flex-nowrap">
          <div className="flex min-w-0 flex-1 items-center justify-between gap-4 @5xl:flex-none @5xl:justify-start">
            {paceSwitch}
          </div>
          <div className="max-w-full shrink-0 overflow-x-auto">{countdownToggle}</div>
          <div className="order-last min-w-0 basis-full @5xl:order-none @5xl:basis-auto @5xl:flex-1">
            <div className="flex items-center gap-3">
              {mic.state === 'ready' ? (
                <p className="label-mono hidden shrink-0 xl:block">
                  {peakKnown
                    ? fmt(t.spaces.cabinUi.levelPeak, { db: Math.round(mic.meter.peakDb) })
                    : t.spaces.cabinUi.levelIdle}
                </p>
              ) : null}
              <div className="min-w-16 flex-1">
                <LevelBar
                  peakDb={mic.meter.peakDb}
                  holdDb={mic.meter.holdDb}
                  thin
                  label={t.room.levelTitle}
                  warn={mic.meter.clipped}
                />
              </div>
              {mic.state !== 'ready' ? (
                <Button
                  variant="ghost"
                  size="sm"
                  className="shrink-0"
                  onClick={() => void mic.open()}
                >
                  <Mic aria-hidden="true" />
                  {t.spaces.cabinUi.activateMic}
                </Button>
              ) : null}
            </div>
            {mic.meter.clipped ? (
              <p role="alert" className="text-destructive label-mono mt-1">
                {t.level.clipShort}
              </p>
            ) : null}
          </div>
          <div className="w-full shrink-0 sm:w-auto">{recordButton}</div>
        </div>
      </div>
    </div>
  );
}

export type { FlatCue };
