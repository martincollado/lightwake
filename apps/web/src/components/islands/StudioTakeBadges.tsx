// SPDX-License-Identifier: AGPL-3.0-or-later
// Measurements and warning badges of a take, shared by the control room's takes list and the
// direction screen.
import { Clock, OctagonAlert, TriangleAlert } from 'lucide-react';
import { formatNumber } from '../../lib/format.ts';
import { fmt, type Locale } from '../../lib/i18n/index.ts';
import type { StudioBlock, StudioTake } from '../../lib/studio-api.ts';
import type { StudioCopy } from './StudioState.ts';

const db = (locale: Locale, v: number | undefined) =>
  v === undefined || !Number.isFinite(v) ? null : formatNumber(locale, v, 1);

/** Peak, LUFS and noise of a take, or "unmeasured" while the worker has not finished. */
export function TakeMeasures({
  take,
  locale,
  copy,
}: {
  take: StudioTake;
  locale: Locale;
  copy: StudioCopy;
}) {
  const t = copy.studio.takes;
  const m = take.measurements;
  if (!m || m.peak_dbfs === undefined) return <p className="label-mono">{t.unmeasured}</p>;
  const parts = [
    db(locale, m.peak_dbfs) !== null ? fmt(t.peak, { v: db(locale, m.peak_dbfs) ?? '' }) : null,
    db(locale, m.lufs) !== null ? fmt(t.lufs, { v: db(locale, m.lufs) ?? '' }) : null,
    db(locale, m.noise_floor_dbfs) !== null
      ? fmt(t.noise, { v: db(locale, m.noise_floor_dbfs) ?? '' })
      : null,
  ].filter(Boolean);
  return <p className="label-mono">{parts.join(' · ')}</p>;
}

/** The hole of the block now, against the one the take was recorded with. */
export function holeDelta(take: StudioTake, block: StudioBlock): number | null {
  const was = take.capture?.hole_duration_s;
  if (was === undefined || !block.hole) return null;
  return block.hole.end_s - block.hole.start_s - was;
}

export function TakeBadges({
  take,
  block,
  locale,
  copy,
}: {
  take: StudioTake;
  block: StudioBlock;
  locale: Locale;
  copy: StudioCopy;
}) {
  const t = copy.studio.badges;
  const clipped = take.measurements?.clipped_samples ?? 0;
  const delta = holeDelta(take, block);
  return (
    <>
      {clipped > 0 ? (
        <span className="label-mono border-destructive text-destructive flex items-center gap-1 rounded-full border px-2 py-0.5">
          <OctagonAlert className="size-3" aria-hidden="true" />
          {fmt(t.clipped, { n: clipped })}
        </span>
      ) : null}
      {take.latency_estimated ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <TriangleAlert className="size-3" aria-hidden="true" />
          {t.latencyEstimated}
        </span>
      ) : null}
      {take.lossy ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <TriangleAlert className="size-3" aria-hidden="true" />
          {t.lossy}
        </span>
      ) : null}
      {take.stale ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <Clock className="size-3" aria-hidden="true" />
          {take.stale === 'recorded_before_split' ? t.staleSplit : t.staleMerge}
        </span>
      ) : null}
      {take.needs_review ? (
        <span className="label-mono border-warn text-warn flex items-center gap-1 rounded-full border px-2 py-0.5">
          <Clock className="size-3" aria-hidden="true" />
          {delta === null
            ? t.review
            : fmt(t.reviewDelta, { s: `${delta > 0 ? '+' : ''}${formatNumber(locale, delta, 1)}` })}
        </span>
      ) : null}
    </>
  );
}
