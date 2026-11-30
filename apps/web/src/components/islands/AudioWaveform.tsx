// SPDX-License-Identifier: AGPL-3.0-or-later
// E15 · The waveform drawn inside a clip, from the peaks of its decoded file. Bars scaled to the
// loudest peak of the file, in the track's text colour; nothing until the file is decoded.
import { useEffect, useRef } from 'react';
import type { AudioEngine } from '../../lib/audioEngine.ts';
import { windowPeaks } from '../../lib/audioPlayback.ts';

const BAR = 2;
const GAP = 1;
/** Browsers refuse canvases past about 16k device pixels. */
const MAX_DEVICE_PX = 16000;

export function Waveform({
  engine,
  assetId,
  fromS,
  toS,
  width,
  height,
  version,
  className,
  style,
}: {
  engine: AudioEngine;
  assetId: string;
  /** The window of the file the clip shows, in file seconds. */
  fromS: number;
  toS: number;
  width: number;
  height: number;
  /** Changes when a file was decoded, to redraw. */
  version: number;
  className?: string;
  style?: React.CSSProperties;
}) {
  const ref = useRef<HTMLCanvasElement | null>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: `version` is the redraw signal
  useEffect(() => {
    const canvas = ref.current;
    const decoded = engine.get(assetId);
    if (!canvas || !decoded || width < 4) return;
    const dpr = Math.min(window.devicePixelRatio || 1, MAX_DEVICE_PX / width);
    canvas.width = Math.max(1, Math.round(width * dpr));
    canvas.height = Math.max(1, Math.round(height * dpr));
    const ctx = canvas.getContext('2d');
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.fillStyle = getComputedStyle(canvas).color;
    const bars = Math.floor(width / (BAR + GAP));
    const peaks = windowPeaks(decoded.peaks, fromS, toS, bars);
    const scale = decoded.max > 0 ? 1 / Math.max(decoded.max, 0.125) : 1;
    for (let i = 0; i < bars; i++) {
      const amp = Math.min(1, (peaks[i] ?? 0) * scale);
      const h = Math.max(1, amp * height);
      ctx.fillRect(
        Math.round(i * (BAR + GAP) * dpr),
        Math.round(((height - h) / 2) * dpr),
        Math.round(BAR * dpr),
        Math.round(h * dpr),
      );
    }
  }, [engine, assetId, fromS, toS, width, height, version]);
  return (
    // biome-ignore lint/a11y/noAriaHiddenOnFocusable: a canvas is not focusable
    <canvas
      ref={ref}
      aria-hidden="true"
      className={className}
      style={{ ...style, width, height }}
    />
  );
}
