// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · The Web Audio side of listening: decodes the project's audio files once (with their peaks
// for the waveforms) and schedules a plan from `audioPlayback.ts` as AudioBufferSourceNodes with
// gain automation, one gain node per lane so mute and solo act live. Browser only.

import { audioUrl } from './api.ts';
import type { Lane } from './audio.ts';
import { LANES } from './audio.ts';
import {
  computePeaks,
  type LaneState,
  laneAudible,
  type ScheduledClip,
  trimPlan,
} from './audioPlayback.ts';

export interface Decoded {
  buffer: AudioBuffer;
  peaks: Float32Array;
  /** Loudest peak, to scale the waveform to the clip height. */
  max: number;
}

/** Look ahead before the first sample so every source is scheduled before the clock gets there. */
const LEAD_S = 0.08;

export class AudioEngine {
  private ctx: AudioContext | null = null;
  private decoder: OfflineAudioContext | null = null;
  private lanes = new Map<Lane, GainNode>();
  private nodes: { source: AudioBufferSourceNode; gain: GainNode }[] = [];
  private decoded = new Map<string, Decoded>();
  private pending = new Map<string, Promise<Decoded | null>>();
  private failed = new Set<string>();
  private listeners = new Set<() => void>();
  private t0 = 0;
  private from = 0;
  private running = false;

  /** Called after any file is decoded, so waveforms can redraw. */
  subscribe(listener: () => void): () => void {
    this.listeners.add(listener);
    return () => this.listeners.delete(listener);
  }

  get(assetId: string): Decoded | undefined {
    return this.decoded.get(assetId);
  }

  hasFailed(assetId: string): boolean {
    return this.failed.has(assetId);
  }

  /** Decode a file once. Resolves null when it cannot be fetched or decoded. */
  load(assetId: string, listening = false): Promise<Decoded | null> {
    const ready = this.decoded.get(assetId);
    if (ready) return Promise.resolve(ready);
    const inflight = this.pending.get(assetId);
    if (inflight) return inflight;
    const job = this.fetchAndDecode(assetId, listening).then((out) => {
      this.pending.delete(assetId);
      if (out) this.decoded.set(assetId, out);
      else this.failed.add(assetId);
      for (const l of this.listeners) l();
      return out;
    });
    this.pending.set(assetId, job);
    return job;
  }

  private async fetchAndDecode(assetId: string, listening: boolean): Promise<Decoded | null> {
    // Where a rendition is fine, the Opus one first; if this browser cannot decode it, the original.
    for (const rendition of listening ? [true, false] : [false]) {
      try {
        const response = await fetch(audioUrl(assetId, rendition), { credentials: 'same-origin' });
        if (!response.ok) continue;
        const data = await response.arrayBuffer();
        this.decoder ??= new OfflineAudioContext(2, 1, 48000);
        const buffer = await this.decoder.decodeAudioData(data);
        const channels = Array.from({ length: buffer.numberOfChannels }, (_, i) =>
          buffer.getChannelData(i),
        );
        const peaks = computePeaks(channels, buffer.sampleRate);
        let max = 0;
        for (const p of peaks) if (p > max) max = p;
        return { buffer, peaks, max };
      } catch {
        // try the next URL
      }
    }
    return null;
  }

  /** Loads several files, reporting progress; returns the ids that could not be read. */
  async preload(
    files: readonly { assetId: string; listening: boolean }[],
    onProgress?: (done: number, total: number) => void,
  ) {
    const unique = [...new Map(files.map((f) => [f.assetId, f])).values()];
    let done = 0;
    onProgress?.(0, unique.length);
    const results = await Promise.all(
      unique.map(async (f) => {
        const out = await this.load(f.assetId, f.listening);
        onProgress?.(++done, unique.length);
        return out ? null : f.assetId;
      }),
    );
    return results.filter((id): id is string => id !== null);
  }

  /**
   * Create and resume the audio context. Call it synchronously inside the click or key handler:
   * Safari only lets a context start from a user gesture, not after an await.
   */
  unlock(): void {
    const ctx = this.context();
    if (ctx.state !== 'running') void ctx.resume();
  }

  private context(): AudioContext {
    if (this.ctx) return this.ctx;
    const ctx = new AudioContext({ latencyHint: 'playback' });
    for (const lane of LANES) {
      const node = ctx.createGain();
      node.connect(ctx.destination);
      this.lanes.set(lane, node);
    }
    this.ctx = ctx;
    return ctx;
  }

  /** Mute and solo, applied to the running sound at once. */
  setLanes(state: LaneState | null): void {
    for (const lane of LANES) {
      const node = this.lanes.get(lane);
      if (node) node.gain.value = state === null || laneAudible(lane, state) ? 1 : 0;
    }
    this.pendingLanes = state;
  }
  private pendingLanes: LaneState | null = null;

  /** Starts the plan at timeline second `from`. Must run from a user gesture the first time. */
  async play(plan: readonly ScheduledClip[], from: number): Promise<void> {
    const ctx = this.context();
    if (ctx.state !== 'running') await ctx.resume();
    this.halt();
    this.setLanes(this.pendingLanes);
    this.from = from;
    this.t0 = ctx.currentTime + LEAD_S;
    for (const clip of trimPlan(plan, from)) {
      const loaded = this.decoded.get(clip.assetId);
      const lane = this.lanes.get(clip.lane);
      if (!loaded || !lane || clip.offset_s >= loaded.buffer.duration) continue;
      const first = clip.gain[0];
      if (!first) continue;
      const source = ctx.createBufferSource();
      source.buffer = loaded.buffer;
      const gain = ctx.createGain();
      gain.gain.value = 0;
      const at = (t: number) => this.t0 + Math.max(0, t - from);
      gain.gain.setValueAtTime(first.g, at(first.t));
      for (const p of clip.gain.slice(1)) gain.gain.linearRampToValueAtTime(p.g, at(p.t));
      source.connect(gain).connect(lane);
      const length = Math.min(clip.end_s - clip.start_s, loaded.buffer.duration - clip.offset_s);
      source.start(at(clip.start_s), clip.offset_s, length);
      this.nodes.push({ source, gain });
    }
    this.running = true;
  }

  private halt(): void {
    for (const { source, gain } of this.nodes) {
      try {
        source.stop();
      } catch {
        // already stopped
      }
      source.disconnect();
      gain.disconnect();
    }
    this.nodes = [];
  }

  stop(): void {
    this.halt();
    this.running = false;
  }

  /** Timeline second being heard now (the lead-in before the first sample counts as `from`). */
  position(): number {
    if (!this.ctx || !this.running) return this.from;
    return this.from + Math.max(0, this.ctx.currentTime - this.t0);
  }

  dispose(): void {
    this.stop();
    void this.ctx?.close();
    this.ctx = null;
  }
}
