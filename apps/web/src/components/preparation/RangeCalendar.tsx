// SPDX-License-Identifier: AGPL-3.0-or-later
// A month of days to pick the shoot from: one day, or the first and the last. One tab stop; the
// arrows move by day and week, Page Up/Down by month.
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import type { Locale } from '../../lib/i18n/index.ts';
import {
  addDays,
  addMonths,
  longDay,
  monthGrid,
  monthTitle,
  pickDay,
  type ShootDates,
  weekdayNames,
} from '../../lib/preparation.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';

const STEPS: Record<string, number> = { ArrowLeft: -1, ArrowRight: 1, ArrowUp: -7, ArrowDown: 7 };

export default function RangeCalendar({
  value,
  today,
  locale,
  previousLabel,
  nextLabel,
  onPick,
}: {
  value: ShootDates | null;
  today: string;
  locale: Locale;
  previousLabel: string;
  nextLabel: string;
  onPick: (dates: ShootDates) => void;
}) {
  const [focus, setFocus] = useState(value?.from ?? today);
  const grid = useRef<HTMLTableElement>(null);
  const moved = useRef(false);
  useEffect(() => {
    if (!moved.current) return;
    moved.current = false;
    grid.current?.querySelector<HTMLElement>(`[data-day='${focus}']`)?.focus();
  }, [focus]);
  const go = (day: string) => {
    moved.current = true;
    setFocus(day);
  };
  const names = weekdayNames(locale);
  const month = (n: number) => setFocus((day) => addMonths(day, n));
  return (
    <div>
      <div className="flex items-center justify-between">
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="text-fg size-11"
          aria-label={previousLabel}
          onClick={() => month(-1)}
        >
          <ChevronLeft aria-hidden="true" />
        </Button>
        <p aria-live="polite" className="font-display text-base">
          {monthTitle(locale, focus)}
        </p>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="text-fg size-11"
          aria-label={nextLabel}
          onClick={() => month(1)}
        >
          <ChevronRight aria-hidden="true" />
        </Button>
      </div>
      <table ref={grid} className="w-full table-fixed border-separate border-spacing-y-0.5">
        <thead>
          <tr>
            {names.map((name) => (
              <th
                key={name.long}
                scope="col"
                abbr={name.long}
                className="text-fg-muted h-8 text-center text-xs font-normal"
              >
                {name.narrow}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {monthGrid(focus).map((week, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: the weeks of a month have no other name
            <tr key={index}>
              {week.map((day, column) => {
                if (!day)
                  // biome-ignore lint/suspicious/noArrayIndexKey: an empty cell of that weekday
                  return <td key={column} />;
                const end = value !== null && (day === value.from || day === value.to);
                const inside = value !== null && day > value.from && day < value.to;
                return (
                  <td key={day} className="p-0">
                    <button
                      type="button"
                      data-day={day}
                      tabIndex={day === focus ? 0 : -1}
                      aria-pressed={end || inside}
                      aria-current={day === today ? 'date' : undefined}
                      aria-label={longDay(locale, day, { year: true })}
                      className={cn(
                        'focus-visible:ring-fg h-11 w-full text-sm outline-none focus-visible:ring-2 focus-visible:ring-inset',
                        end
                          ? 'bg-accent text-accent-fg font-semibold'
                          : inside
                            ? 'bg-accent-soft font-semibold'
                            : 'hover:bg-surface-2 rounded-md',
                        end && day === value?.from && 'rounded-l-md',
                        end && day === value?.to && 'rounded-r-md',
                        day === today && !end && 'underline underline-offset-4',
                      )}
                      onClick={() => {
                        setFocus(day);
                        onPick(pickDay(value, day));
                      }}
                      onKeyDown={(event) => {
                        const step = STEPS[event.key];
                        if (step) go(addDays(day, step));
                        else if (event.key === 'PageUp') go(addMonths(day, -1));
                        else if (event.key === 'PageDown') go(addMonths(day, 1));
                        else return;
                        event.preventDefault();
                      }}
                    >
                      {Number(day.slice(8))}
                    </button>
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
