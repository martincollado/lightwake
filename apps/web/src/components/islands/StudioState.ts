// SPDX-License-Identifier: AGPL-3.0-or-later
// Voice studio · shared hooks: the view and its mutations, the selected cue, per-browser prefs,
// the microphone (one AudioContext for capture and listening), take playback and waveforms.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, assetUrl, browserApi } from '../../lib/api.ts';
import type { Messages } from '../../lib/i18n/index.ts';
import { type LeaveRef, mayLeave } from '../../lib/leaveGuard.ts';
import { type StaleInfo, staleFrom } from '../../lib/stale.ts';
import {
  type Check,
  createRecorder,
  type Levels,
  openMicrophone,
  type Recorder,
} from '../../lib/studio/index.ts';
import {
  createStudioApi,
  type FlatCue,
  pickCue,
  punchSegments,
  type StudioTake,
  type StudioView,
} from '../../lib/studio-api.ts';
import { DEFAULT_PREFS, loadPrefs, type StudioPrefs, savePrefs } from '../../lib/studio-prefs.ts';
import { useLiveRefresher } from '../live/useLive.ts';

export type StudioCopy = Pick<Messages, 'studio' | 'common' | 'errors' | 'live'> & {
  /** The take's narrator picker (E110f); without it the free-text speaker field stays. */
  narrator?: Messages['narrator'];
};

export interface Notice {
  tone: 'ok' | 'error';
  text: string;
}

/** The view, plus `run` to apply a mutation (it answers with the fresh view) with busy and notice. */
export function useStudioView(slug: string, initial: StudioView, copy: StudioCopy) {
  const api = useMemo(() => createStudioApi(browserApi()), []);
  const [view, setView] = useState<StudioView>(initial);
  // The pill's «Actualizar» fetches the voice studio again in place instead of reloading the page.
  useLiveRefresher(slug, ['studio'], async () => setView(await api.view(slug)));
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const run = useCallback(
    async (
      action: () => Promise<StudioView>,
      okText?: string,
      /** A guarded save that lost the race (409 stale): the caller shows the way out. */
      onStale?: (info: StaleInfo) => void,
    ): Promise<boolean> => {
      setBusy(true);
      setNotice(null);
      try {
        setView(await action());
        if (okText) setNotice({ tone: 'ok', text: okText });
        return true;
      } catch (error) {
        const stale = onStale ? staleFrom(error) : null;
        if (stale && onStale) {
          onStale(stale);
          return false;
        }
        const kind = error instanceof ApiError ? error.kind : 'unknown';
        setNotice({ tone: 'error', text: copy.errors[kind] ?? copy.studio.failed });
        return false;
      } finally {
        setBusy(false);
      }
    },
    [copy],
  );

  const refresh = useCallback(() => run(() => api.view(slug)), [api, run, slug]);
  return { api, view, setView, busy, notice, setNotice, run, refresh };
}

/** What is being typed in the studio: saved before the cue it belongs to leaves the screen. */
const holds = new Set<LeaveRef>();

export function useStudioHold(ref: LeaveRef) {
  useEffect(() => {
    holds.add(ref);
    return () => {
      holds.delete(ref);
    };
  }, [ref]);
}

export const mayLeaveStudio = async () =>
  (await Promise.all([...holds].map((ref) => mayLeave(ref)))).every(Boolean);

/** The selected cue lives in `?take=V7.2`, so the three screens and a reload agree. */
const SELECT_EVENT = 'lightwake:studio-select';

export function useSelectedCue(view: StudioView) {
  const [code, setCode] = useState<string | null>(() =>
    typeof window === 'undefined' ? null : new URLSearchParams(window.location.search).get('take'),
  );
  const flat: FlatCue | null = useMemo(() => pickCue(view, code), [view, code]);
  // another island of the same page (Sala and its Direction tab) may move the selection
  useEffect(() => {
    const sync = () => setCode(new URLSearchParams(window.location.search).get('take'));
    window.addEventListener(SELECT_EVENT, sync);
    return () => window.removeEventListener(SELECT_EVENT, sync);
  }, []);
  const select = useCallback(async (next: string) => {
    if (!(await mayLeaveStudio())) return;
    setCode(next);
    const url = new URL(window.location.href);
    url.searchParams.set('take', next);
    window.history.replaceState(null, '', url);
    window.dispatchEvent(new Event(SELECT_EVENT));
  }, []);
  return { flat, select };
}

export function usePrefs(): [StudioPrefs, (patch: Partial<StudioPrefs>) => void] {
  const [prefs, setPrefs] = useState<StudioPrefs>(DEFAULT_PREFS);
  useEffect(() => setPrefs(loadPrefs(window.localStorage)), []);
  const update = useCallback((patch: Partial<StudioPrefs>) => {
    setPrefs((current) => {
      const next = { ...current, ...patch };
      savePrefs(window.localStorage, next);
      return next;
    });
  }, []);
  return [prefs, update];
}

// ── Microphone ──────────────────────────────────────────────────────────────────

export interface Meter {
  peakDb: number;
  rmsDb: number;
  /** Peak hold, 1.5 s. */
  holdDb: number;
  /** Latched until cleared: a sample at or above −0.1 dBFS. */
  clipped: boolean;
  maxPeakDb: number;
}

const SILENT: Meter = { peakDb: -120, rmsDb: -120, holdDb: -120, clipped: false, maxPeakDb: -120 };

export interface Microphone {
  state: 'closed' | 'opening' | 'ready' | 'error';
  errorName: string | null;
  ctx: AudioContext | null;
  recorder: Recorder | null;
  settings: MediaTrackSettings | null;
  checks: Check[];
  deviceLabel: string;
  meter: Meter;
  inputs: MediaDeviceInfo[];
  outputs: MediaDeviceInfo[];
  /** `setSinkId` exists on AudioContext (Safari has no such thing). */
  canChooseOutput: boolean;
  open: () => Promise<boolean>;
  close: () => void;
  setSink: (id: string | null) => Promise<void>;
  clearClip: () => void;
  resetMax: () => void;
  /** The live context and recorder, read from refs: safe right after `await open()`. */
  current: () => {
    ctx: AudioContext | null;
    recorder: Recorder | null;
    settings: MediaTrackSettings | null;
    deviceLabel: string;
  };
}

/** One AudioContext for capture and listening, so both share a clock (spec §6.1, §7.4). */
export function useMicrophone(prefs: StudioPrefs, update: (p: Partial<StudioPrefs>) => void) {
  const [state, setState] = useState<Microphone['state']>('closed');
  const [errorName, setErrorName] = useState<string | null>(null);
  const [settings, setSettings] = useState<MediaTrackSettings | null>(null);
  const [checks, setChecks] = useState<Check[]>([]);
  const [deviceLabel, setDeviceLabel] = useState('');
  const [meter, setMeter] = useState<Meter>(SILENT);
  const [inputs, setInputs] = useState<MediaDeviceInfo[]>([]);
  const [outputs, setOutputs] = useState<MediaDeviceInfo[]>([]);
  const ctxRef = useRef<AudioContext | null>(null);
  const recorderRef = useRef<Recorder | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const holdRef = useRef<{ db: number; at: number }>({ db: -120, at: 0 });
  const clippedRef = useRef(false);
  const maxRef = useRef(-120);
  const openingRef = useRef<Promise<boolean> | null>(null);
  const settingsRef = useRef<MediaTrackSettings | null>(null);
  const labelRef = useRef('');

  const listDevices = useCallback(async () => {
    if (!navigator.mediaDevices?.enumerateDevices) return;
    const all = await navigator.mediaDevices.enumerateDevices();
    setInputs(all.filter((d) => d.kind === 'audioinput'));
    setOutputs(all.filter((d) => d.kind === 'audiooutput'));
  }, []);

  const close = useCallback(() => {
    recorderRef.current?.close();
    recorderRef.current = null;
    for (const track of streamRef.current?.getTracks() ?? []) track.stop();
    streamRef.current = null;
    void ctxRef.current?.close();
    ctxRef.current = null;
    setState('closed');
    setMeter(SILENT);
  }, []);

  const open = useCallback((): Promise<boolean> => {
    if (state === 'ready' && recorderRef.current) return Promise.resolve(true);
    if (openingRef.current) return openingRef.current;
    const job = (async () => {
      setState('opening');
      setErrorName(null);
      try {
        recorderRef.current?.close();
        for (const track of streamRef.current?.getTracks() ?? []) track.stop();
        const mic = await openMicrophone(prefs.micId ?? undefined);
        if (!ctxRef.current) {
          ctxRef.current = new AudioContext({ sampleRate: 48000, latencyHint: 'interactive' });
        }
        const ctx = ctxRef.current;
        await ctx.resume();
        if (prefs.sinkId && 'setSinkId' in ctx) {
          await (ctx as AudioContext & { setSinkId(id: string): Promise<void> })
            .setSinkId(prefs.sinkId)
            .catch(() => undefined);
        }
        const recorder = await createRecorder(ctx, mic.stream);
        recorder.onLevel((r: Levels) => {
          const now = performance.now();
          if (r.peakDb >= holdRef.current.db || now - holdRef.current.at > 1500) {
            holdRef.current = { db: r.peakDb, at: now };
          }
          if (r.peakDb >= -0.1) clippedRef.current = true;
          if (r.peakDb > maxRef.current) maxRef.current = r.peakDb;
          setMeter({
            peakDb: r.peakDb,
            rmsDb: r.rmsDb,
            holdDb: holdRef.current.db,
            clipped: clippedRef.current,
            maxPeakDb: maxRef.current,
          });
        });
        recorderRef.current = recorder;
        streamRef.current = mic.stream;
        settingsRef.current = mic.settings;
        labelRef.current = mic.track.label;
        setSettings(mic.settings);
        setChecks(mic.checks);
        setDeviceLabel(mic.track.label);
        await listDevices();
        setState('ready');
        return true;
      } catch (error) {
        setErrorName(error instanceof Error ? error.name : 'unknown');
        setState('error');
        return false;
      } finally {
        openingRef.current = null;
      }
    })();
    openingRef.current = job;
    return job;
  }, [state, prefs.micId, prefs.sinkId, listDevices]);

  const setSink = useCallback(
    async (id: string | null) => {
      update({ sinkId: id });
      const ctx = ctxRef.current;
      if (ctx && 'setSinkId' in ctx) {
        await (ctx as AudioContext & { setSinkId(id: string): Promise<void> })
          .setSinkId(id ?? '')
          .catch(() => undefined);
      }
    },
    [update],
  );

  // Labels only exist after permission; keep the lists fresh when a device is plugged in.
  useEffect(() => {
    void listDevices();
    navigator.mediaDevices?.addEventListener?.('devicechange', listDevices);
    return () => navigator.mediaDevices?.removeEventListener?.('devicechange', listDevices);
  }, [listDevices]);
  useEffect(() => close, [close]);

  // A different microphone means opening again.
  const lastMic = useRef(prefs.micId);
  useEffect(() => {
    if (lastMic.current !== prefs.micId) {
      lastMic.current = prefs.micId;
      if (state === 'ready') {
        recorderRef.current = null;
        setState('closed');
        void open();
      }
    }
  }, [prefs.micId, state, open]);

  const mic: Microphone = {
    state,
    errorName,
    ctx: ctxRef.current,
    recorder: recorderRef.current,
    settings,
    checks,
    deviceLabel,
    meter,
    inputs,
    outputs,
    canChooseOutput: typeof AudioContext !== 'undefined' && 'setSinkId' in AudioContext.prototype,
    open,
    close,
    setSink,
    clearClip: () => {
      clippedRef.current = false;
      setMeter((m) => ({ ...m, clipped: false }));
    },
    resetMax: () => {
      maxRef.current = -120;
    },
    current: () => ({
      ctx: ctxRef.current,
      recorder: recorderRef.current,
      settings: settingsRef.current,
      deviceLabel: labelRef.current,
    }),
  };
  return mic;
}

// ── Playback and waveforms ──────────────────────────────────────────────────────

const buffers = new Map<string, Promise<AudioBuffer | null>>();

function bufferOf(ctx: BaseAudioContext, assetId: string): Promise<AudioBuffer | null> {
  let job = buffers.get(assetId);
  if (!job) {
    job = fetch(assetUrl(assetId))
      .then((r) => (r.ok ? r.arrayBuffer() : Promise.reject(new Error(String(r.status)))))
      .then((b) => ctx.decodeAudioData(b))
      .catch(() => null);
    buffers.set(assetId, job);
  }
  return job;
}

const PUNCH_FADE = 0.01; // 10 ms crossfades at a punch-in's edges (spec §8.1)

/**
 * Plays one take at a time from its asset; `1`–`9` and the play buttons share it. A take with
 * punch-ins plays composed: the mother, and each child over the range it replaces.
 */
export function useTakePlayer() {
  const audioRef = useRef<HTMLAudioElement | null>(null);
  const frameRef = useRef<number | null>(null);
  const mixRef = useRef<{
    ctx: AudioContext;
    sources: AudioScheduledSourceNode[];
    timer: number;
  } | null>(null);
  const token = useRef(0);
  const [playingId, setPlayingId] = useState<string | null>(null);
  const [position, setPosition] = useState(0);
  const [duration, setDuration] = useState(0);

  const halt = useCallback(() => {
    token.current += 1;
    if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
    frameRef.current = null;
    audioRef.current?.pause();
    audioRef.current = null;
    const mix = mixRef.current;
    if (mix) {
      clearInterval(mix.timer);
      for (const src of mix.sources) {
        try {
          src.stop();
        } catch {
          // not started yet
        }
      }
      void mix.ctx.close();
      mixRef.current = null;
    }
  }, []);

  const stop = useCallback(() => {
    halt();
    setPlayingId(null);
    setPosition(0);
  }, [halt]);

  const playMix = useCallback(
    async (take: StudioTake, fromS: number, untilS?: number) => {
      if (!take.asset_id) return;
      const mine = token.current;
      const ctx = new AudioContext({ latencyHint: 'playback' });
      const segments = punchSegments(take);
      const [mother, ...kids] = await Promise.all([
        bufferOf(ctx, take.asset_id),
        ...segments.map((g) => bufferOf(ctx, g.assetId)),
      ]);
      if (mine !== token.current || !mother) {
        void ctx.close();
        if (mine === token.current) setPlayingId(null);
        return;
      }
      const end = Math.min(untilS ?? mother.duration, mother.duration);
      const t0 = ctx.currentTime + 0.05;
      const at = (m: number) => t0 + (m - fromS);
      const gain = ctx.createGain();
      gain.connect(ctx.destination);
      const main = ctx.createBufferSource();
      main.buffer = mother;
      main.connect(gain);
      main.start(t0, fromS, end - fromS);
      const sources: AudioScheduledSourceNode[] = [main];
      segments.forEach((g, i) => {
        const buf = kids[i];
        if (!buf || g.motherOut <= fromS || g.motherIn >= end) return;
        const a = Math.max(g.motherIn, fromS);
        const b = Math.min(g.motherOut, end);
        gain.gain.setValueAtTime(1, Math.max(t0, at(a) - PUNCH_FADE));
        gain.gain.linearRampToValueAtTime(0, at(a));
        gain.gain.setValueAtTime(0, at(b));
        gain.gain.linearRampToValueAtTime(1, at(b) + PUNCH_FADE);
        const kg = ctx.createGain();
        kg.connect(ctx.destination);
        kg.gain.setValueAtTime(0, Math.max(t0, at(a) - PUNCH_FADE));
        kg.gain.linearRampToValueAtTime(1, at(a));
        kg.gain.setValueAtTime(1, at(b));
        kg.gain.linearRampToValueAtTime(0, at(b) + PUNCH_FADE);
        const src = ctx.createBufferSource();
        src.buffer = buf;
        src.connect(kg);
        const lead = Math.min(PUNCH_FADE, a - fromS, g.childAt + (a - g.motherIn));
        const offset = g.childAt + (a - g.motherIn) - lead;
        src.start(at(a) - lead, Math.max(0, offset), b - a + lead + PUNCH_FADE);
        sources.push(src);
      });
      setDuration(mother.duration);
      const timer = window.setInterval(() => {
        const p = fromS + (ctx.currentTime - t0);
        if (p >= end) {
          stop();
        } else setPosition(Math.max(fromS, p));
      }, 50);
      mixRef.current = { ctx, sources, timer };
    },
    [stop],
  );

  const play = useCallback(
    (take: StudioTake, fromS = 0, untilS?: number) => {
      if (!take.asset_id) return;
      halt();
      setPlayingId(take.id);
      setPosition(fromS);
      if (take.children.length > 0 || untilS !== undefined) {
        void playMix(take, fromS, untilS).catch(() => setPlayingId(null));
        return;
      }
      // A plain «play» hears what the mix plays: the voice window, never the pre-roll and beeps.
      // A ranged one (from a line) starts where asked but never before the window.
      const piece = take.play ?? null;
      const from = piece ? Math.max(fromS, piece.src_in_s) : fromS;
      const windowEnd = piece ? piece.src_in_s + piece.length_s : null;
      const until = windowEnd !== null && from < windowEnd ? windowEnd : null;
      setPosition(from);
      const audio = new Audio(assetUrl(take.asset_id));
      audio.currentTime = from;
      // `timeupdate` fires about four times a second: the highlighted line needs a frame clock.
      const tick = () => {
        if (audioRef.current !== audio) return;
        if (until !== null && audio.currentTime >= until) {
          audio.pause();
          audio.dispatchEvent(new Event('ended'));
          return;
        }
        setPosition(audio.currentTime);
        frameRef.current = requestAnimationFrame(tick);
      };
      frameRef.current = requestAnimationFrame(tick);
      audio.addEventListener('loadedmetadata', () => setDuration(audio.duration));
      audio.addEventListener('ended', () => {
        if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
        frameRef.current = null;
        setPlayingId(null);
        setPosition(0);
      });
      audioRef.current = audio;
      void audio.play().catch(() => {
        // the browser refused: stop the frame clock and let go of the element
        if (audioRef.current !== audio) return;
        if (frameRef.current !== null) cancelAnimationFrame(frameRef.current);
        frameRef.current = null;
        audioRef.current = null;
        setPlayingId(null);
        setPosition(0);
      });
    },
    [halt, playMix],
  );

  const toggle = useCallback(
    (take: StudioTake) => (playingId === take.id ? stop() : play(take)),
    [playingId, play, stop],
  );
  useEffect(() => stop, [stop]);
  return { playingId, position, duration, play, stop, toggle };
}

const peaksCache = new Map<string, Promise<{ peaks: number[]; durationS: number } | null>>();

function decodedPeaks(assetId: string) {
  let job = peaksCache.get(assetId);
  if (!job) {
    job = (async () => {
      try {
        const response = await fetch(assetUrl(assetId));
        if (!response.ok) return null;
        const ctx = new OfflineAudioContext(1, 1, 48000);
        const buffer = await ctx.decodeAudioData(await response.arrayBuffer());
        return { peaks: peaksOf(buffer.getChannelData(0), 400), durationS: buffer.duration };
      } catch {
        return null;
      }
    })();
    peaksCache.set(assetId, job);
  }
  return job;
}

/** Peaks (0..1) of an asset for the waveform, decoded once per page. Null when it cannot be read. */
export function useWaveform(assetId: string | null, bars = 90): number[] | null {
  const [peaks, setPeaks] = useState<number[] | null>(null);
  useEffect(() => {
    if (!assetId) return;
    let live = true;
    void decodedPeaks(assetId).then((all) => {
      if (live) setPeaks(all ? resample(all.peaks, bars) : null);
    });
    return () => {
      live = false;
    };
  }, [assetId, bars]);
  return peaks;
}

/** Length of an asset's whole FILE in seconds (pre-roll and tail included), once decoded. */
export function useFileDuration(assetId: string | null): number | null {
  const [seconds, setSeconds] = useState<number | null>(null);
  useEffect(() => {
    if (!assetId) return;
    let live = true;
    void decodedPeaks(assetId).then((all) => {
      if (live) setSeconds(all ? all.durationS : null);
    });
    return () => {
      live = false;
    };
  }, [assetId]);
  return seconds;
}

export function peaksOf(samples: Float32Array, bars: number): number[] {
  const size = Math.max(1, Math.floor(samples.length / bars));
  const out: number[] = [];
  for (let b = 0; b < bars; b++) {
    let peak = 0;
    for (let i = b * size; i < Math.min(samples.length, (b + 1) * size); i++) {
      const v = Math.abs(samples[i] as number);
      if (v > peak) peak = v;
    }
    out.push(peak);
  }
  const max = Math.max(...out, 1e-6);
  return out.map((p) => p / max);
}

function resample(values: number[], bars: number): number[] {
  if (values.length === bars) return values;
  return Array.from({ length: bars }, (_, i) => {
    const from = Math.floor((i * values.length) / bars);
    const to = Math.max(from + 1, Math.floor(((i + 1) * values.length) / bars));
    return Math.max(...values.slice(from, to));
  });
}

/** True while focus is in a field where typing must not trigger a shortcut. */
export function isEditable(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false;
  return (
    target.isContentEditable ||
    ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) ||
    target.closest('[role="textbox"]') !== null
  );
}

/** Decodes a recorded blob to its first channel, for the calibration tests. */
export async function decodeMono(
  ctx: BaseAudioContext,
  blob: Blob,
): Promise<{ samples: Float32Array; sampleRate: number }> {
  const buffer = await ctx.decodeAudioData(await blob.arrayBuffer());
  return { samples: buffer.getChannelData(0), sampleRate: buffer.sampleRate };
}

/** Space and Enter belong to a focused button or link: the window shortcuts leave them alone. */
export function isInteractive(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && target.closest('button, a, [role="button"]') !== null;
}

/** True when a window shortcut must not act: modifiers, an editable field, or Space/Enter on a button. */
export function ignoreKey(event: KeyboardEvent): boolean {
  if (event.metaKey || event.ctrlKey || event.altKey || isEditable(event.target)) return true;
  return (event.key === ' ' || event.key === 'Enter') && isInteractive(event.target);
}

/** Input and output devices by name, without opening the microphone (labels need a past permission). */
export function useDeviceLists() {
  const [inputs, setInputs] = useState<MediaDeviceInfo[]>([]);
  const [outputs, setOutputs] = useState<MediaDeviceInfo[]>([]);
  useEffect(() => {
    const list = async () => {
      if (!navigator.mediaDevices?.enumerateDevices) return;
      try {
        const all = await navigator.mediaDevices.enumerateDevices();
        setInputs(all.filter((d) => d.kind === 'audioinput'));
        setOutputs(all.filter((d) => d.kind === 'audiooutput'));
      } catch {
        // no devices to name: the summary reads «sin medir»
      }
    };
    void list();
    navigator.mediaDevices?.addEventListener?.('devicechange', list);
    return () => navigator.mediaDevices?.removeEventListener?.('devicechange', list);
  }, []);
  return { inputs, outputs };
}

/** `true` while the media query matches (false on the server and before the first paint). */
export function useMediaQuery(query: string): boolean {
  const [matches, setMatches] = useState(false);
  useEffect(() => {
    const list = window.matchMedia(query);
    setMatches(list.matches);
    const on = () => setMatches(list.matches);
    list.addEventListener('change', on);
    return () => list.removeEventListener('change', on);
  }, [query]);
  return matches;
}
