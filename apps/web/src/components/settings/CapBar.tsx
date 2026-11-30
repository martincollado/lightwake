// SPDX-License-Identifier: AGPL-3.0-or-later
// The month's spend bar (E90): the figure, "of cap", the bar and the sentence that says what it
// means. The state is words and an icon as well as colour. Static (no script): rendered by the
// page, and by the islands that edit the cap.
import { CircleAlert } from 'lucide-react';
import { capMeter, formatReset } from '../../lib/capMeter.ts';
import { type FormatLocale, formatMoney } from '../../lib/format.ts';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';

export type MeterCopy = Messages['settings']['meter'];

export function CapBar({
  spent,
  cap,
  locale,
  copy: t,
  now = new Date(),
  big = false,
}: {
  spent: number;
  cap: number | null;
  locale: FormatLocale;
  copy: MeterCopy;
  now?: Date;
  big?: boolean;
}) {
  const meter = capMeter(spent, cap);
  const money = (value: number) => formatMoney(locale, value);
  if (cap === null) {
    return (
      <div>
        <p className="font-display text-3xl font-medium">{t.noCapTitle}</p>
        <p className="text-fg-muted mt-3 text-[0.8125rem] leading-relaxed">{t.noCapBody}</p>
      </div>
    );
  }
  const barTone = meter.state === 'ok' ? 'bg-accent' : 'bg-warn';
  return (
    <div>
      <p className="flex flex-wrap items-baseline gap-x-2">
        <span className={cn('font-display font-medium', big ? 'text-4xl' : 'text-3xl')}>
          {money(spent)}
        </span>
        <span className="text-fg-muted text-sm">{fmt(t.of, { cap: money(cap) })}</span>
      </p>
      <div
        role="progressbar"
        aria-label={t.bar}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-valuenow={Math.round(meter.pct)}
        className="bg-surface-2 mt-3 h-1.5 overflow-hidden rounded-full"
      >
        <div className={cn('h-full rounded-full', barTone)} style={{ width: `${meter.pct}%` }} />
      </div>
      {meter.state === 'ok' ? (
        <p className="text-fg-muted mt-3 text-[0.8125rem] leading-relaxed">
          {fmt(t.remaining, { left: money(meter.remaining ?? 0), date: formatReset(locale, now) })}
        </p>
      ) : (
        <p className="text-fg mt-3 flex items-start gap-2 text-[0.8125rem] leading-relaxed">
          <CircleAlert className="text-warn mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {meter.state === 'near' ? fmt(t.near, { cap: money(cap) }) : t.full}
        </p>
      )}
    </div>
  );
}
