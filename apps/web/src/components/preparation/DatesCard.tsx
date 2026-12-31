// SPDX-License-Identifier: AGPL-3.0-or-later
// The shoot dates, always on top: what they are and how long is left, or the question. Picking a
// day saves it.
import { CalendarDays, Check, ChevronRight, Info, Loader } from 'lucide-react';
import { Popover } from 'radix-ui';
import { useRef, useState } from 'react';
import { useIsMobile } from '../../hooks/use-mobile.ts';
import { fmt, plural } from '../../lib/i18n/index.ts';
import {
  countdown,
  rangeWords,
  type ShootDates,
  shootDates,
  shootLength,
  shotsWithOwnDates,
  todayIn,
} from '../../lib/preparation.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import { Sheet, SheetContent, SheetTitle } from '../ui/sheet.tsx';
import RangeCalendar from './RangeCalendar.tsx';
import { type Ctx, errorText } from './shared.tsx';

type Saving = { state: 'idle' | 'saving' | 'saved' } | { state: 'error'; text: string };

export default function DatesCard({ ctx }: { ctx: Ctx }) {
  const t = ctx.copy.preparation.dates;
  const { locale } = ctx;
  const meta = ctx.doc.project;
  const stored = shootDates(
    meta.shoot_from as string | null | undefined,
    meta.shoot_to as string | null | undefined,
  );
  const today = todayIn(meta.timezone as string | undefined);
  const phone = useIsMobile();
  const [open, setOpen] = useState(false);
  const [saving, setSaving] = useState<Saving>({ state: 'idle' });
  // What was picked stays on screen until the server has it, or says why it has not.
  const [picked, setPicked] = useState<{ value: ShootDates | null } | null>(null);
  const shown = picked ? picked.value : stored;
  const queue = useRef<Promise<unknown>>(Promise.resolve());
  const turn = useRef(0);
  const opener = useRef<HTMLButtonElement>(null);

  const save = (value: ShootDates | null) => {
    const mine = ++turn.current;
    setPicked({ value });
    setSaving({ state: 'saving' });
    queue.current = queue.current.then(async () => {
      try {
        await ctx.write(() =>
          ctx.api.patchProject(ctx.slug, {
            shoot_from: value?.from ?? null,
            shoot_to: value?.to ?? null,
          }),
        );
        if (mine !== turn.current) return;
        setSaving({ state: 'saved' });
      } catch (error) {
        if (mine === turn.current) setSaving({ state: 'error', text: errorText(ctx.copy, error) });
      }
    });
  };
  const change = (next: boolean) => {
    setOpen(next);
    if (!next && saving.state !== 'error') {
      setPicked(null);
      setSaving({ state: 'idle' });
    }
  };

  const words = stored ? rangeWords(locale, stored, today) : null;
  const shortWords = stored ? rangeWords(locale, stored, today, true) : null;
  const headline = !stored
    ? t.ask
    : fmt(stored.from === stored.to ? t.single : t.range, words ?? {});
  const headlineShort = !shortWords
    ? t.ask
    : stored?.from === stored?.to
      ? capital(shortWords.from)
      : `${capital(shortWords.from)} – ${shortWords.to}`;
  let left = t.askBody;
  if (stored) {
    const c = countdown(stored, today);
    left =
      c.kind === 'before'
        ? plural(locale, t.before, c.days)
        : c.kind === 'today'
          ? t.today
          : c.kind === 'during'
            ? fmt(t.during, { n: c.day })
            : plural(locale, t.after, c.days);
  }
  const length = stored ? shootLength(stored) : 0;
  const own = shotsWithOwnDates(ctx.doc.shots);

  const body = (
    <>
      <p className="text-fg-muted mb-2 text-xs">{t.hint}</p>
      <RangeCalendar
        value={shown}
        today={today}
        locale={locale}
        previousLabel={t.previous}
        nextLabel={t.next}
        onPick={save}
      />
      {own.length > 0 ? (
        <p className="bg-surface-2 mt-3 flex items-start gap-2 rounded-md p-3 text-sm">
          <Info className="text-info mt-0.5 size-4 shrink-0" aria-hidden="true" />
          {plural(locale, t.ownDates, own.length, {
            codes: new Intl.ListFormat(locale, { type: 'conjunction' }).format(own),
          })}
        </p>
      ) : null}
      <div className="mt-3 flex min-h-11 flex-wrap items-center justify-between gap-2">
        {shown ? (
          <Button
            type="button"
            variant="ghost"
            className="text-fg -ml-3"
            onClick={() => save(null)}
          >
            {t.clear}
          </Button>
        ) : (
          <span />
        )}
        <p aria-live="polite" className="text-fg-muted flex items-center gap-1.5 text-sm">
          {saving.state === 'saving' ? (
            <>
              <Loader className="size-4 motion-safe:animate-spin" aria-hidden="true" />
              {ctx.copy.common.autosave.saving}
            </>
          ) : saving.state === 'saved' ? (
            <>
              <Check className="size-4" aria-hidden="true" />
              {ctx.copy.common.autosave.saved}
            </>
          ) : null}
        </p>
      </div>
      {saving.state === 'error' ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-destructive text-sm">
            {saving.text}
          </p>
          <Button type="button" variant="outline" onClick={() => save(shown)}>
            {ctx.copy.common.autosave.retry}
          </Button>
        </div>
      ) : null}
    </>
  );

  const icon = (
    <span className="bg-surface-2 hidden size-12 shrink-0 items-center justify-center rounded-full @xl:flex">
      <CalendarDays className="size-5" aria-hidden="true" />
    </span>
  );
  const text = (
    <span className="min-w-0 flex-1 text-left">
      <span className="hidden text-base font-semibold @xl:block">{headline}</span>
      <span className="block font-semibold @xl:hidden">{headlineShort}</span>
      <span className="text-fg-muted block text-sm">
        {left}
        {stored && length > 1 ? (
          <span className="hidden @xl:inline"> · {plural(locale, t.length, length)}</span>
        ) : null}
      </span>
    </span>
  );
  const card = 'border-border bg-surface flex w-full items-center gap-4 rounded-lg border p-4';

  if (!ctx.canEdit) {
    return (
      <div className={card}>
        {icon}
        {text}
      </div>
    );
  }

  const trigger = (
    <Button
      ref={opener}
      type="button"
      variant={stored ? 'secondary' : 'default'}
      className="h-11"
      onClick={phone ? () => change(true) : undefined}
    >
      {stored ? t.change : t.set}
    </Button>
  );

  // On a phone the whole card opens the calendar, from the bottom; wider, a popover by the button.
  if (phone) {
    return (
      <>
        {stored ? (
          <button
            ref={opener}
            type="button"
            className={cn(card, 'focus-visible:ring-accent outline-none focus-visible:ring-2')}
            onClick={() => change(true)}
          >
            <CalendarDays className="size-5 shrink-0" aria-hidden="true" />
            {text}
            <ChevronRight className="text-fg-muted size-5 shrink-0" aria-hidden="true" />
            <span className="sr-only">{t.change}</span>
          </button>
        ) : (
          <div className={cn(card, 'flex-wrap')}>
            {text}
            {trigger}
          </div>
        )}
        <Sheet open={open} onOpenChange={change}>
          <SheetContent
            side="bottom"
            aria-describedby={undefined}
            className="bg-surface text-fg overflow-y-auto p-4"
            onCloseAutoFocus={(event) => {
              event.preventDefault();
              opener.current?.focus();
            }}
          >
            <SheetTitle className="sr-only">{t.title}</SheetTitle>
            {body}
          </SheetContent>
        </Sheet>
      </>
    );
  }

  return (
    <div className={card}>
      {icon}
      {text}
      <Popover.Root open={open} onOpenChange={change}>
        <Popover.Trigger asChild>{trigger}</Popover.Trigger>
        <Popover.Portal>
          <Popover.Content
            align="end"
            sideOffset={8}
            collisionPadding={8}
            aria-label={t.title}
            className="border-control-border bg-surface text-fg z-40 max-h-(--radix-popover-content-available-height) w-[24rem] max-w-[calc(100vw-1rem)] overflow-y-auto rounded-lg border p-4 shadow-[0_20px_60px_rgb(0_0_0/0.5)]"
          >
            {body}
          </Popover.Content>
        </Popover.Portal>
      </Popover.Root>
    </div>
  );
}

const capital = (text: string) => text.charAt(0).toLocaleUpperCase() + text.slice(1);
