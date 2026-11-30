// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · Sun of a location: elevation bars by hour coloured by light window (blue, golden, raking),
// azimuth under each hour, sunrise / noon / sunset and a date selector. The first day comes from
// the server render; changing the date asks `GET .../locations/{id}/sun?date=`.
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { formatClock, formatDegrees } from '../../lib/format.ts';
import type { Locale, Messages } from '../../lib/i18n/index.ts';
import { announceSiteDate, onSiteDate } from '../../lib/siteDate.ts';
import type { SunSegmentKind } from '../../lib/sun.ts';
import { barGeometry, shiftDay, visibleSamples, windowsOfKind } from '../../lib/sunChart.ts';
import type { LocationSun } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input } from '../ui/input.tsx';

export type SunChartCopy = Pick<Messages, 'siteSheet' | 'common'>;

interface Props {
  slug: string;
  locationId: string;
  timeZone: string;
  locale: Locale;
  copy: SunChartCopy;
  initialDate: string;
  initialSun: LocationSun | null;
}

const COLOR: Record<SunSegmentKind, string> = {
  night: 'var(--sun-night)',
  day: 'var(--sun-day)',
  blue: 'var(--sun-blue)',
  golden: 'var(--sun-golden)',
  raking: 'var(--sun-raking)',
};

const W = 640;
const H = 180;

export default function SunChart({
  slug,
  locationId,
  timeZone,
  locale,
  copy,
  initialDate,
  initialSun,
}: Props) {
  const t = copy.siteSheet;
  const [date, setDate] = useState(initialDate);
  const [sun, setSun] = useState<LocationSun | null>(initialSun);
  const [state, setState] = useState<'ready' | 'loading' | 'failed'>(
    initialSun ? 'ready' : 'loading',
  );
  const request = useRef(0);

  // The tide card shows the same day: moving either one moves both.
  useEffect(() => onSiteDate(setDate), []);
  useEffect(() => announceSiteDate(date), [date]);

  useEffect(() => {
    if (date === sun?.date) return;
    const mine = ++request.current;
    setState('loading');
    browserApi()
      .locationSun(slug, locationId, date)
      .then((next) => {
        if (mine !== request.current) return;
        setSun(next);
        setState('ready');
      })
      .catch(() => {
        if (mine === request.current) setState('failed');
      });
  }, [date, slug, locationId, sun?.date]);

  const bars = useMemo(
    () => (sun ? barGeometry(visibleSamples(sun.hourly), { width: W, height: H }) : []),
    [sun],
  );

  const clock = (iso: string | null) => (iso ? formatClock(locale, iso, timeZone) : '—');
  const ranges = (kind: SunSegmentKind) => {
    const found = sun ? windowsOfKind(sun.windows, kind) : [];
    if (found.length === 0) return t.noWindow;
    return found.map((w) => `${clock(w.start)}–${clock(w.end)}`).join(' · ');
  };
  const legend: { kind: SunSegmentKind; label: string }[] = [
    { kind: 'blue', label: t.legendBlue },
    { kind: 'golden', label: t.legendGolden },
    { kind: 'raking', label: t.legendRaking },
    { kind: 'day', label: t.legendDay },
  ];

  return (
    <section aria-labelledby="sun-heading" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="sun-heading" className="label-mono text-[0.6875rem]">
          {t.sunHeading}
        </h2>
        <div className="flex items-center gap-1.5">
          <Button
            size="icon"
            variant="outline"
            aria-label={t.previousDay}
            onClick={() => setDate((d) => shiftDay(d, -1))}
          >
            <ChevronLeft aria-hidden="true" />
          </Button>
          <Input
            type="date"
            aria-label={t.dateLabel}
            value={date}
            onChange={(event) => event.target.value && setDate(event.target.value)}
            className="h-9 w-40"
          />
          <Button
            size="icon"
            variant="outline"
            aria-label={t.nextDay}
            onClick={() => setDate((d) => shiftDay(d, 1))}
          >
            <ChevronRight aria-hidden="true" />
          </Button>
          <Button size="sm" variant="ghost" onClick={() => setDate(initialDate)}>
            {t.today}
          </Button>
        </div>
      </div>

      <div
        className="border-border bg-surface relative overflow-hidden rounded-lg border p-4"
        aria-busy={state === 'loading'}
      >
        {state === 'failed' && !sun ? (
          <p role="alert" className="text-warn text-sm">
            {t.sunFailed}
          </p>
        ) : (
          <>
            {state === 'failed' ? (
              <p role="alert" className="text-warn mb-2 text-sm">
                {t.sunFailed}
              </p>
            ) : null}
            <svg
              viewBox={`0 0 ${W} ${H + 40}`}
              role="img"
              aria-label={t.chartLabel}
              className={state === 'loading' ? 'w-full opacity-60' : 'w-full'}
            >
              {bars.map((bar) => (
                <g key={bar.time}>
                  <rect
                    x={bar.x}
                    y={bar.y}
                    width={bar.width}
                    height={bar.height}
                    rx="2"
                    fill={COLOR[bar.kind]}
                  />
                  <text
                    x={bar.x + bar.width / 2}
                    y={bar.labelY}
                    textAnchor="middle"
                    className="fill-fg-muted font-mono"
                    fontSize="11"
                  >
                    {formatDegrees(locale, bar.elevation)}
                  </text>
                  <text
                    x={bar.x + bar.width / 2}
                    y={H + 16}
                    textAnchor="middle"
                    className="fill-fg font-mono"
                    fontSize="12"
                  >
                    {bar.time}
                  </text>
                  <text
                    x={bar.x + bar.width / 2}
                    y={H + 32}
                    textAnchor="middle"
                    className="fill-fg-muted font-mono"
                    fontSize="11"
                  >
                    {formatDegrees(locale, bar.azimuth)}
                  </text>
                </g>
              ))}
            </svg>
            <table className="sr-only">
              <caption>{t.chartLabel}</caption>
              <tbody>
                {bars.map((bar) => (
                  <tr key={bar.time}>
                    <th scope="row">{bar.time}</th>
                    <td>{formatDegrees(locale, bar.elevation)}</td>
                    <td>{formatDegrees(locale, bar.azimuth)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <ul className="text-fg-muted mt-3 flex flex-wrap gap-x-5 gap-y-1 text-[0.8125rem]">
              {legend.map(({ kind, label }) => (
                <li key={kind} className="inline-flex items-center gap-2">
                  <span
                    aria-hidden="true"
                    className="inline-block size-3 rounded-sm"
                    style={{ background: COLOR[kind] }}
                  />
                  {label}
                </li>
              ))}
            </ul>
          </>
        )}
      </div>

      {sun && sun.state !== 'normal' ? (
        <p role="status" className="text-fg-muted text-sm">
          {sun.state === 'midnight_sun' ? t.sunMidnight : t.sunPolarNight}
        </p>
      ) : null}

      {sun ? (
        <dl className="data-mono grid grid-cols-[auto_1fr] gap-x-6 gap-y-1 text-[0.8125rem]">
          <dt className="label-mono text-[0.625rem]">{t.sunrise}</dt>
          <dd>
            {clock(sun.sunrise)} · {formatDegrees(locale, sun.sunrise_azimuth)}
          </dd>
          <dt className="label-mono text-[0.625rem]">{t.noon}</dt>
          <dd>
            {clock(sun.noon)} · {formatDegrees(locale, sun.noon_elevation)}
          </dd>
          <dt className="label-mono text-[0.625rem]">{t.sunset}</dt>
          <dd>
            {clock(sun.sunset)} · {formatDegrees(locale, sun.sunset_azimuth)}
          </dd>
          <dt className="label-mono text-[0.625rem]">{t.golden}</dt>
          <dd>{ranges('golden')}</dd>
          <dt className="label-mono text-[0.625rem]">{t.blue}</dt>
          <dd>{ranges('blue')}</dd>
          <dt className="label-mono text-[0.625rem]">{t.raking}</dt>
          <dd>{ranges('raking')}</dd>
        </dl>
      ) : null}
    </section>
  );
}
