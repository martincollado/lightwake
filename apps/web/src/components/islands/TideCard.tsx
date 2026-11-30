// SPDX-License-Identifier: AGPL-3.0-or-later
// E11 · Tide of a site: the high and low waters of a day, in the site's own time zone, from the IHM
// tide table (a prediction, never a measurement), the port and its distance, the credit the
// source asks for, and an approximate curve. Without a figure it says why and «compruébalo»: no
// coordinates, no port near, no source connected, the source down. It follows the day of the sun
// chart (`siteDate`), and the first day comes from the server render.
import { ArrowDown, ArrowUp, ChevronLeft, ChevronRight, CircleAlert, MapPin } from 'lucide-react';
import { useEffect, useMemo, useRef, useState } from 'react';
import { browserApi } from '../../lib/api.ts';
import { formatClock, formatNumber } from '../../lib/format.ts';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { announceSiteDate, onSiteDate } from '../../lib/siteDate.ts';
import { shiftDay } from '../../lib/sunChart.ts';
import { dependsOnDate, tideCurve, tideView } from '../../lib/tides.ts';
import type { LocationTides } from '../../lib/types.ts';
import { Button } from '../ui/button.tsx';
import { Input } from '../ui/input.tsx';

export type TideCardCopy = Pick<Messages, 'siteTides' | 'siteSheet'>;

interface Props {
  slug: string;
  locationId: string;
  timeZone: string;
  locale: Locale;
  copy: TideCardCopy;
  initialDate: string;
  initial: LocationTides | null;
}

const W = 400;
const H = 170;

export default function TideCard({
  slug,
  locationId,
  timeZone,
  locale,
  copy,
  initialDate,
  initial,
}: Props) {
  const t = copy.siteTides;
  const [date, setDate] = useState(initialDate);
  const [data, setData] = useState<LocationTides | null>(initial);
  const [state, setState] = useState<'ready' | 'loading' | 'failed'>(initial ? 'ready' : 'loading');
  const request = useRef(0);
  // The day last asked for, so a failed call is not asked again in a loop.
  const asked = useRef<string | null>(initial?.date ?? null);

  // The sun chart and this card show the same day.
  useEffect(() => onSiteDate(setDate), []);
  useEffect(() => announceSiteDate(date), [date]);

  useEffect(() => {
    if (date === asked.current) return;
    asked.current = date;
    const mine = ++request.current;
    setState('loading');
    browserApi()
      .locationTides(slug, locationId, date)
      .then((next) => {
        if (mine !== request.current) return;
        setData(next);
        setState('ready');
      })
      .catch(() => {
        if (mine !== request.current) return;
        setData(null);
        setState('failed');
      });
  }, [date, slug, locationId]);

  // While the next day loads, the card keeps the previous one dimmed; a failed call is its own state.
  const view = useMemo(() => tideView(data, state === 'failed'), [data, state]);
  const curve = useMemo(
    () => (view.kind === 'ok' ? tideCurve(view.extremes, { width: W, height: H, padX: 12 }) : null),
    [view],
  );
  const showDate = view.kind === 'ok' || dependsOnDate(view.reason);
  const height = (m: number) => fmt(t.height, { height: formatNumber(locale, m, 2) });

  const stationLine = (() => {
    if (view.kind !== 'ok') return null;
    const { name, match, distance_km: km } = view.station;
    const distance = km == null ? null : formatNumber(locale, km, 1);
    if (match === 'nearest') {
      return distance
        ? fmt(t.stationNearest, { name, km: distance })
        : fmt(t.stationNearestUnknown, { name });
    }
    return distance && (km ?? 0) > 0.5
      ? fmt(t.stationAssignedAway, { name, km: distance })
      : fmt(t.stationAssigned, { name });
  })();

  return (
    <section aria-labelledby="tide-heading" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 id="tide-heading" className="label-mono flex items-center gap-2 text-[0.6875rem]">
          {t.heading}
        </h2>
        {showDate ? (
          <div className="flex items-center gap-1.5">
            <Button
              size="icon"
              variant="outline"
              aria-label={copy.siteSheet.previousDay}
              onClick={() => setDate((d) => shiftDay(d, -1))}
            >
              <ChevronLeft aria-hidden="true" />
            </Button>
            <Input
              type="date"
              aria-label={copy.siteSheet.dateLabel}
              value={date}
              onChange={(event) => event.target.value && setDate(event.target.value)}
              className="h-9 w-40"
            />
            <Button
              size="icon"
              variant="outline"
              aria-label={copy.siteSheet.nextDay}
              onClick={() => setDate((d) => shiftDay(d, 1))}
            >
              <ChevronRight aria-hidden="true" />
            </Button>
          </div>
        ) : null}
      </div>

      <div
        className="border-border bg-surface space-y-3 rounded-lg border p-4"
        aria-busy={state === 'loading'}
      >
        {state === 'loading' && !data ? (
          <p role="status" className="text-fg-muted text-sm">
            {t.loading}
          </p>
        ) : view.kind === 'check' ? (
          <div role="status" className="space-y-1.5">
            <p className="text-warn label-mono flex items-center gap-1.5 text-[0.6875rem]">
              <CircleAlert className="size-3.5" aria-hidden="true" />
              {t.checkTag}
            </p>
            <p className="text-sm">{t.check[view.reason]}</p>
          </div>
        ) : (
          <div className={state === 'loading' ? 'space-y-3 opacity-60' : 'space-y-3'}>
            <p className="text-fg-muted flex items-center gap-2 text-sm">
              <MapPin className="size-4 shrink-0" aria-hidden="true" />
              {stationLine}
            </p>
            <ul className="divide-border divide-y">
              {view.extremes.map((e) => (
                <li key={e.at} className="flex items-center gap-3 py-2 text-sm">
                  {e.type === 'high' ? (
                    <ArrowUp className="size-4 shrink-0" aria-hidden="true" />
                  ) : (
                    <ArrowDown className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
                  )}
                  <span className="min-w-0 flex-1">{e.type === 'high' ? t.high : t.low}</span>
                  <span className="data-mono">
                    {formatClock(locale, e.at, timeZone)}
                    {e.tz ? <span className="text-fg-muted"> {e.tz}</span> : null}
                  </span>
                  <span className="data-mono w-16 text-right">{height(e.height_m)}</span>
                </li>
              ))}
            </ul>
            {curve?.path ? (
              <figure className="space-y-1">
                <svg
                  viewBox={`0 0 ${W} ${H}`}
                  role="img"
                  aria-label={fmt(t.curveLabel, { n: curve.points.length })}
                  className="w-full"
                >
                  <line
                    x1="12"
                    x2={W - 12}
                    y1={curve.baseline}
                    y2={curve.baseline}
                    className="stroke-border"
                    strokeWidth="1"
                  />
                  {curve.ticks.map((tick) => (
                    <text
                      key={tick.label}
                      x={tick.x}
                      y={H - 8}
                      textAnchor={
                        tick.label === '00:00' ? 'start' : tick.label === '24:00' ? 'end' : 'middle'
                      }
                      className="fill-fg-muted font-mono"
                      fontSize="12"
                    >
                      {tick.label}
                    </text>
                  ))}
                  <path
                    d={curve.path}
                    fill="none"
                    className="stroke-fg"
                    strokeWidth="2"
                    strokeDasharray="5 4"
                    strokeLinecap="round"
                    strokeLinejoin="round"
                  />
                  {curve.points.map((p) => (
                    <g key={`${p.time}-${p.type}`}>
                      <circle cx={p.x} cy={p.y} r="4" className="fill-fg" />
                      <text
                        x={p.x}
                        y={p.type === 'high' ? p.y - 9 : p.y + 17}
                        textAnchor="middle"
                        className="fill-fg font-mono"
                        fontSize="12"
                      >
                        {height(p.height_m)}
                      </text>
                    </g>
                  ))}
                </svg>
                <figcaption className="text-fg-muted text-xs">{t.curveNote}</figcaption>
              </figure>
            ) : null}
            <p className="text-fg-muted text-xs">{t.prediction}</p>
            {view.attribution ? (
              <p className="data-mono text-fg-muted text-[0.6875rem]">{view.attribution}</p>
            ) : null}
          </div>
        )}
      </div>
    </section>
  );
}
