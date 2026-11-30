// SPDX-License-Identifier: AGPL-3.0-or-later
// Browser-only capture chain (spec §7.2, §7.3). Not imported by tests.
import { type Levels, measure } from './levels.ts';
import { encodeWav24 } from './wav.ts';

export interface Check {
  id: string;
  ok: boolean;
  value: string | number | boolean | null;
}

export interface MicrophoneResult {
  stream: MediaStream;
  track: MediaStreamTrack;
  settings: MediaTrackSettings;
  checks: Check[];
}

export interface RecordingResult {
  wav: Blob;
  sampleRate: number;
  durationS: number;
  startContextTime: number;
  method: 'worklet' | 'mediarecorder';
  lossy: boolean;
}

export interface Recorder {
  start(): void;
  stop(): Promise<RecordingResult>;
  onLevel(cb: (r: Levels) => void): void;
  /** Every recorded block as it arrives, with its context frame (worklet only: the vault). */
  onCapture(cb: ((samples: Float32Array, frame: number) => void) | null): void;
  /** False for MediaRecorder: its compressed chunks cannot be streamed to the vault. */
  readonly streams: boolean;
  close(): void;
}

export async function openMicrophone(deviceId?: string): Promise<MicrophoneResult> {
  const audio: MediaTrackConstraints = {
    echoCancellation: false,
    noiseSuppression: false,
    autoGainControl: false,
    channelCount: 1,
    sampleRate: { ideal: 48000 },
  };
  if (deviceId) audio.deviceId = { exact: deviceId };
  const stream = await navigator.mediaDevices.getUserMedia({ audio });
  const track = stream.getAudioTracks()[0] as MediaStreamTrack;
  const settings = track.getSettings();
  const checks: Check[] = [
    {
      id: 'echoCancellation',
      ok: settings.echoCancellation === false,
      value: settings.echoCancellation ?? null,
    },
    {
      id: 'noiseSuppression',
      ok: settings.noiseSuppression === false,
      value: settings.noiseSuppression ?? null,
    },
    {
      id: 'autoGainControl',
      ok: settings.autoGainControl === false,
      value: settings.autoGainControl ?? null,
    },
    { id: 'sampleRate', ok: settings.sampleRate === 48000, value: settings.sampleRate ?? null },
    { id: 'channelCount', ok: settings.channelCount === 1, value: settings.channelCount ?? null },
  ];
  return { stream, track, settings, checks };
}

export async function createRecorder(ctx: AudioContext, stream: MediaStream): Promise<Recorder> {
  if (typeof AudioWorkletNode !== 'undefined' && ctx.audioWorklet) {
    try {
      return await workletRecorder(ctx, stream);
    } catch {
      // Falls through to MediaRecorder (lossy).
    }
  }
  return mediaRecorderRecorder(ctx, stream);
}

async function workletRecorder(ctx: AudioContext, stream: MediaStream): Promise<Recorder> {
  await ctx.audioWorklet.addModule('/studio/capture-worklet.js');
  const source = ctx.createMediaStreamSource(stream);
  const node = new AudioWorkletNode(ctx, 'capture', {
    numberOfInputs: 1,
    numberOfOutputs: 1,
    channelCount: 1,
    channelCountMode: 'explicit',
  });
  const mute = ctx.createGain();
  mute.gain.value = 0;
  source.connect(node);
  node.connect(mute);
  mute.connect(ctx.destination);

  let recording = false;
  let chunks: Float32Array[] = [];
  let samples = 0;
  let firstFrame: number | null = null;
  let levelCb: ((r: Levels) => void) | null = null;
  let captureCb: ((samples: Float32Array, frame: number) => void) | null = null;
  let flushed: (() => void) | null = null;

  node.port.onmessage = (e: MessageEvent) => {
    const d = e.data as { type: string; samples?: Float32Array; frame?: number };
    if (d.type === 'block' && d.samples) {
      levelCb?.(measure(d.samples));
      if (recording) {
        if (firstFrame === null) firstFrame = d.frame ?? 0;
        captureCb?.(d.samples, d.frame ?? 0);
        chunks.push(d.samples);
        samples += d.samples.length;
      }
    } else if (d.type === 'flushed') {
      flushed?.();
    }
  };

  return {
    start() {
      chunks = [];
      samples = 0;
      firstFrame = null;
      recording = true;
    },
    async stop() {
      await new Promise<void>((resolve) => {
        flushed = resolve;
        node.port.postMessage({ type: 'flush' });
      });
      recording = false;
      const sr = ctx.sampleRate;
      const out: RecordingResult = {
        wav: new Blob([encodeWav24(chunks, sr)], { type: 'audio/wav' }),
        sampleRate: sr,
        durationS: samples / sr,
        startContextTime: (firstFrame ?? 0) / sr,
        method: 'worklet',
        lossy: false,
      };
      chunks = [];
      return out;
    },
    onLevel(cb) {
      levelCb = cb;
    },
    onCapture(cb) {
      captureCb = cb;
    },
    streams: true,
    close() {
      recording = false;
      node.port.onmessage = null;
      source.disconnect();
      node.disconnect();
      mute.disconnect();
    },
  };
}

function mediaRecorderRecorder(ctx: AudioContext, stream: MediaStream): Recorder {
  const candidates = ['audio/webm;codecs=opus', 'audio/mp4', 'audio/webm'];
  const mimeType = candidates.find((m) => MediaRecorder.isTypeSupported(m));
  const rec = new MediaRecorder(stream, mimeType ? { mimeType } : undefined);
  const parts: Blob[] = [];
  rec.ondataavailable = (e) => {
    if (e.data.size > 0) parts.push(e.data);
  };
  const source = ctx.createMediaStreamSource(stream);
  const analyser = ctx.createAnalyser();
  analyser.fftSize = 2048;
  source.connect(analyser);
  const buf = new Float32Array(analyser.fftSize);
  let levelCb: ((r: Levels) => void) | null = null;
  const timer = setInterval(() => {
    if (!levelCb) return;
    analyser.getFloatTimeDomainData(buf);
    levelCb(measure(buf));
  }, 33);
  let startedAt = 0;

  return {
    start() {
      parts.length = 0;
      startedAt = ctx.currentTime;
      rec.start();
    },
    stop() {
      return new Promise<RecordingResult>((resolve) => {
        rec.onstop = () => {
          resolve({
            wav: new Blob(parts, { type: rec.mimeType || mimeType || 'audio/webm' }),
            sampleRate: ctx.sampleRate,
            durationS: ctx.currentTime - startedAt,
            startContextTime: startedAt,
            method: 'mediarecorder',
            lossy: true,
          });
        };
        rec.stop();
      });
    },
    onLevel(cb) {
      levelCb = cb;
    },
    onCapture() {},
    streams: false,
    close() {
      clearInterval(timer);
      source.disconnect();
      analyser.disconnect();
    },
  };
}
