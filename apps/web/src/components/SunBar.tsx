// SPDX-License-Identifier: AGPL-3.0-or-later
// "Mini sun": the day bar with its segments plus sunrise, noon and sunset (DESIGN.md §7).
import { ArrowDown, ArrowUp, Sun as SunIcon } from 'lucide-react';
import { type FormatLocale, formatClock, formatDegrees } from '../lib/format.ts';
import { type SunSegmentKind, sunSegments } from '../lib/sun.ts';
import type { Sun } from '../lib/types.ts';

const COLOR: Record<SunSegmentKind, string> = {
  night: 'var(--sun-night)',
  day: 'var(--sun-day)',
  blue: 'var(--sun-blue)',
  golden: 'var(--sun-golden)',
  raking: 'var(--sun-raking)',
};

export function SunBar({
  sun,
  locale,
  timeZone,
  noonLabel,
}: {
  sun: Sun;
  locale: FormatLocale;
  timeZone?: string | null;
  noonLabel: string;
}) {
  const segments = sunSegments(sun, timeZone);
  return (
    <div>
      <div
        className="relative h-2 w-full overflow-hidden rounded-full"
        role="img"
        aria-label={noonLabel}
      >
        {segments.map((segment) => (
          <span
            key={`${segment.kind}-${segment.left}`}
            className="absolute top-0 h-full"
            style={{
              left: `${segment.left}%`,
              width: `${segment.width}%`,
              background: COLOR[segment.kind],
            }}
          />
        ))}
      </div>
      <div className="mt-2 flex items-center justify-between font-mono text-[0.6875rem] tabular-nums text-fg-muted">
        <span className="inline-flex items-center gap-1">
          <ArrowUp className="size-3" aria-hidden="true" />
          {formatClock(locale, sun.sunrise, timeZone)}
        </span>
        <span className="inline-flex items-center gap-1">
          <SunIcon className="size-3" aria-hidden="true" />
          {formatClock(locale, sun.noon, timeZone)} · {formatDegrees(locale, sun.noon_elevation)}
        </span>
        <span className="inline-flex items-center gap-1">
          <ArrowDown className="size-3" aria-hidden="true" />
          {formatClock(locale, sun.sunset, timeZone)}
        </span>
      </div>
    </div>
  );
}
