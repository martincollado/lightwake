// SPDX-License-Identifier: AGPL-3.0-or-later
// Sound page · the animatic monitor (E110i): the frame of the shot under the playhead, moved by
// the same clock as the timeline (play, the arrow keys and a click on the ruler).
import { useEffect, useMemo, useState } from 'react';
import type { Locale, Messages } from '../../lib/i18n/index.ts';
import { frameUrl, shotAt, type TimedShot } from '../../lib/studio-api.ts';
import { cn } from '../../lib/utils.ts';
import { Stage } from './StudioStage.tsx';

/** Called with the playhead's second on every move; returns the unsubscribe. */
export type ClockSubscribe = (listener: (seconds: number) => void) => () => void;

interface MonitorShot {
  code: string;
  start_s: number;
  end_s: number;
  place?: string | null;
  frame_asset_id?: string | null;
}

export function SoundMonitor({
  shots,
  subscribe,
  stage,
  label,
  locale,
  className,
}: {
  shots: readonly MonitorShot[];
  subscribe: ClockSubscribe;
  stage: Messages['studio']['stage'];
  label: string;
  locale: Locale;
  className?: string;
}) {
  const timed = useMemo<TimedShot[]>(
    () =>
      shots.map((s) => ({
        code: s.code,
        start_s: s.start_s,
        end_s: s.end_s,
        place: s.place ?? null,
        frame_asset_id: s.frame_asset_id ?? null,
      })),
    [shots],
  );
  const [seconds, setSeconds] = useState(0);
  // The clock ticks every animation frame; the monitor redraws only when the tenth it shows changes.
  useEffect(
    () =>
      subscribe((s) =>
        setSeconds((prev) => (Math.round(prev * 10) === Math.round(s * 10) ? prev : s)),
      ),
    [subscribe],
  );
  // Fetch every frame once so a cut never waits for its image. Keyed on the ids: an edit hands
  // the monitor a new array with the same frames, and that must not fetch them again.
  const frameIds = timed
    .map((s) => s.frame_asset_id)
    .filter(Boolean)
    .join(',');
  useEffect(() => {
    const images = frameIds
      ? frameIds.split(',').map((id) => {
          const img = new Image();
          img.decoding = 'async';
          img.src = frameUrl(id, 960);
          return img;
        })
      : [];
    return () => {
      for (const img of images) img.src = '';
    };
  }, [frameIds]);
  const copy = useMemo(() => ({ studio: { stage } }), [stage]);
  return (
    <section aria-label={label} className={cn('min-w-0', className)}>
      <Stage shot={shotAt(timed, seconds)} time={seconds} copy={copy} locale={locale} small />
    </section>
  );
}
