// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · The player state of the audio timeline: transport (play, pause, stop, seek), auditioning
// one clip, the reference mix, and mute and solo per lane. The clock runs outside React: every
// animation frame calls `onFrame` so the playhead and the time readout move without re-rendering.
import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import type { AudioTimeline, Lane } from '../../lib/audio.ts';
import { AudioEngine } from '../../lib/audioEngine.ts';
import {
  type Auditioned,
  auditionPlan,
  buildPlan,
  planEnd,
  planStart,
  type ScheduledClip,
  toggled,
} from '../../lib/audioPlayback.ts';

export type PlayStatus = 'idle' | 'loading' | 'playing' | 'paused';
export type PlayMode = 'layers' | 'mix';
export type PlayProblem = 'nothing' | 'failed' | 'mix' | null;

export interface Player {
  engine: AudioEngine;
  status: PlayStatus;
  mode: PlayMode;
  setMode: (mode: PlayMode) => void;
  loading: { done: number; total: number } | null;
  problem: PlayProblem;
  skipped: number;
  muted: ReadonlySet<Lane>;
  solo: ReadonlySet<Lane>;
  toggleMute: (lane: Lane) => void;
  toggleSolo: (lane: Lane) => void;
  /** Whether the playhead means something (the audition of a take has no place on the ruler). */
  headVisible: boolean;
  /** Snapshot of the position, refreshed when the clock is not running (seek, pause, stop). */
  position: number;
  hasPlan: boolean;
  toggle: () => void;
  stop: () => void;
  seek: (seconds: number) => void;
  /** Audition one item alone, or stop it if it is the one playing. */
  audition: (what: Auditioned) => void;
  canAudition: (what: Auditioned) => boolean;
  isAuditioning: (what: Auditioned) => boolean;
  /** Switch to the reference mix file and play it (or stop it if it is playing). */
  listenMix: () => void;
  mixPlaying: boolean;
  /** Changes whenever a file was decoded, so the waveforms redraw. */
  decodedVersion: number;
}

const same = (a: Auditioned | null, b: Auditioned) =>
  a !== null && JSON.stringify(a) === JSON.stringify(b);

export function useAudioPlayer(
  view: AudioTimeline,
  onFrame: (seconds: number, visible: boolean, running: boolean) => void,
): Player {
  const engineRef = useRef<AudioEngine | null>(null);
  engineRef.current ??= new AudioEngine();
  const engine = engineRef.current;

  const [status, setStatus] = useState<PlayStatus>('idle');
  const [mode, setModeState] = useState<PlayMode>('layers');
  const [loading, setLoading] = useState<Player['loading']>(null);
  const [problem, setProblem] = useState<PlayProblem>(null);
  const [skipped, setSkipped] = useState(0);
  const [muted, setMuted] = useState<ReadonlySet<Lane>>(new Set());
  const [solo, setSolo] = useState<ReadonlySet<Lane>>(new Set());
  const [auditioned, setAuditioned] = useState<Auditioned | null>(null);
  const [headVisible, setHeadVisible] = useState(true);
  const [position, setPosition] = useState(0);
  const [decodedVersion, setDecodedVersion] = useState(0);

  const frame = useRef(onFrame);
  frame.current = onFrame;
  const mutedRef = useRef(muted);
  const soloRef = useRef(solo);
  mutedRef.current = muted;
  soloRef.current = solo;
  const pos = useRef(0);
  const endRef = useRef(0);
  const raf = useRef(0);
  const ticket = useRef(0);

  const plan = useMemo(() => buildPlan(view), [view]);
  const mixAsset = view.mix_file?.asset_id ?? null;
  const mixLength = view.mix_file?.duration_s ?? view.duration_s;
  const mixPlan = useMemo<ScheduledClip[]>(
    () =>
      mixAsset
        ? [
            {
              key: 'mix',
              lane: 'voice',
              assetId: mixAsset,
              start_s: 0,
              end_s: mixLength,
              offset_s: 0,
              listening: false,
              gain: [
                { t: 0, g: 1 },
                { t: mixLength, g: 1 },
              ],
            },
          ]
        : [],
    [mixAsset, mixLength],
  );
  const activePlan = mode === 'mix' ? mixPlan : plan;

  // Waveforms: decode every file in the background, one after another.
  useEffect(() => {
    let alive = true;
    const unsubscribe = engine.subscribe(() => alive && setDecodedVersion((v) => v + 1));
    const files = [...new Map(plan.map((c) => [c.assetId, c])).values()];
    void (async () => {
      for (const f of files) {
        if (!alive) return;
        await engine.load(f.assetId, f.listening);
      }
    })();
    return () => {
      alive = false;
      unsubscribe();
    };
  }, [engine, plan]);

  const cancelFrames = useCallback(() => {
    cancelAnimationFrame(raf.current);
    raf.current = 0;
  }, []);

  const reset = useCallback((to: number, show = true) => {
    pos.current = to;
    setPosition(to);
    setHeadVisible(show);
    frame.current(to, show, false);
  }, []);

  const finish = useCallback(() => {
    cancelFrames();
    engine.stop();
    setAuditioned(null);
    setStatus('idle');
    reset(0);
  }, [cancelFrames, engine, reset]);

  const tick = useCallback(() => {
    const now = engine.position();
    pos.current = now;
    frame.current(now, true, true);
    if (now >= endRef.current) {
      finish();
      return;
    }
    raf.current = requestAnimationFrame(tick);
  }, [engine, finish]);

  /** Load what the clips need, then start at `from`. A newer call cancels an older one. */
  const run = useCallback(
    async (
      clips: ScheduledClip[],
      from: number,
      opts: { head: boolean; mix: boolean; solo?: boolean },
    ) => {
      const mine = ++ticket.current;
      cancelFrames();
      engine.stop();
      setProblem(null);
      if (clips.length === 0) {
        setProblem(opts.mix ? 'mix' : 'nothing');
        setStatus('idle');
        return;
      }
      setStatus('loading');
      const failed = await engine.preload(clips, (done, total) => {
        if (ticket.current === mine) setLoading(done === total ? null : { done, total });
      });
      if (ticket.current !== mine) return;
      setLoading(null);
      setSkipped(failed.length);
      if (clips.every((c) => failed.includes(c.assetId))) {
        setProblem(opts.mix ? 'mix' : 'failed');
        setStatus('idle');
        return;
      }
      // The mix file and an audition ignore mute and solo: you asked to hear exactly that.
      engine.setLanes(
        opts.mix || opts.solo ? null : { muted: mutedRef.current, solo: soloRef.current },
      );
      try {
        await engine.play(clips, from);
      } catch {
        if (ticket.current === mine) {
          setProblem('failed');
          setStatus('idle');
        }
        return;
      }
      if (ticket.current !== mine) {
        engine.stop();
        return;
      }
      endRef.current = planEnd(clips);
      setHeadVisible(opts.head);
      setStatus('playing');
      raf.current = requestAnimationFrame(tick);
    },
    [cancelFrames, engine, tick],
  );

  // Mute and solo act on the running sound at once (the reference mix ignores them).
  const soloing = auditioned !== null;
  useEffect(() => {
    if (mode === 'layers' && !soloing) engine.setLanes({ muted, solo });
  }, [engine, mode, soloing, muted, solo]);

  const stop = useCallback(() => {
    ticket.current++;
    setLoading(null);
    setProblem(null);
    finish();
  }, [finish]);

  // New data (an edit, another active take) makes what is scheduled stale: stop.
  const lastView = useRef(view);
  useEffect(() => {
    if (lastView.current !== view) {
      lastView.current = view;
      stop();
    }
  }, [view, stop]);
  useEffect(
    () => () => {
      ticket.current++;
      cancelAnimationFrame(raf.current);
      engine.dispose();
    },
    [engine],
  );

  const toggle = useCallback(() => {
    engine.unlock();
    if (status === 'playing' || status === 'loading') {
      ticket.current++;
      const where = engine.position();
      cancelFrames();
      engine.stop();
      setLoading(null);
      if (auditioned !== null) {
        finish(); // an audition has no place to come back to
        return;
      }
      setStatus('paused');
      reset(where);
      return;
    }
    const from = status === 'paused' && pos.current < planEnd(activePlan) ? pos.current : 0;
    setAuditioned(null);
    if (from === 0) reset(0);
    void run(activePlan, from, { head: true, mix: mode === 'mix' });
  }, [status, auditioned, activePlan, mode, engine, cancelFrames, finish, reset, run]);

  const seek = useCallback(
    (seconds: number) => {
      engine.unlock();
      if (auditioned !== null) {
        stop();
        reset(seconds);
        return;
      }
      reset(seconds);
      if (status === 'playing') void run(activePlan, seconds, { head: true, mix: mode === 'mix' });
      else setStatus(seconds > 0 ? 'paused' : 'idle');
    },
    [engine, auditioned, status, activePlan, mode, reset, run, stop],
  );

  const canAudition = useCallback(
    (what: Auditioned) => auditionPlan(view, what).length > 0,
    [view],
  );
  const audition = useCallback(
    (what: Auditioned) => {
      engine.unlock();
      if (same(auditioned, what) && status !== 'idle') {
        stop();
        return;
      }
      const clips = auditionPlan(view, what);
      const head = what.kind !== 'take';
      const from = head && clips.length > 0 ? planStart(clips) : 0;
      setAuditioned(what);
      if (head) reset(from);
      void run(clips, from, { head, mix: false, solo: true });
    },
    [engine, auditioned, status, view, stop, reset, run],
  );

  const setMode = useCallback(
    (next: PlayMode) => {
      stop();
      setModeState(next);
    },
    [stop],
  );

  const mixPlaying = mode === 'mix' && status !== 'idle' && status !== 'paused';
  const listenMix = useCallback(() => {
    engine.unlock();
    if (mixPlaying) {
      stop();
      return;
    }
    ticket.current++;
    setModeState('mix');
    setAuditioned(null);
    reset(0);
    void run(mixPlan, 0, { head: true, mix: true });
  }, [engine, mixPlaying, mixPlan, stop, reset, run]);

  return {
    engine,
    status,
    mode,
    setMode,
    loading,
    problem,
    skipped,
    muted,
    solo,
    toggleMute: (lane) => setMuted((m) => toggled(m, lane)),
    toggleSolo: (lane) => setSolo((s) => toggled(s, lane)),
    headVisible,
    position,
    hasPlan: activePlan.length > 0,
    toggle,
    stop,
    seek,
    audition,
    canAudition,
    isAuditioning: (what) => same(auditioned, what) && status !== 'idle',
    listenMix,
    mixPlaying,
    decodedVersion,
  };
}
