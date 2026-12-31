// SPDX-License-Identifier: AGPL-3.0-or-later
// Small pieces the three tabs of Preparation share: the status control, the segmented choice, the
// side sheet and the shots field.
import {
  Check,
  ChevronDown,
  Circle,
  CircleCheck,
  CircleX,
  Minus,
  Plus,
  Send,
  X,
} from 'lucide-react';
import { type ReactNode, type RefObject, useEffect, useId, useRef, useState } from 'react';
import { ApiError, type browserApi } from '../../lib/api.ts';
import { fmt, type Locale, type Messages, plural } from '../../lib/i18n/index.ts';
import { type ShotsSummary, shotsSummary } from '../../lib/preparation.ts';
import type { PermitStatus, ProjectDoc, Shot } from '../../lib/types.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from '../ui/button.tsx';
import {
  DropdownMenu,
  DropdownMenuCheckboxItem,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import { Sheet, SheetContent, SheetTitle } from '../ui/sheet.tsx';

export type PrepCopy = Pick<
  Messages,
  'preparation' | 'enums' | 'deletes' | 'common' | 'errors' | 'assistant'
>;

export interface Ctx {
  slug: string;
  canEdit: boolean;
  locale: Locale;
  copy: PrepCopy;
  doc: ProjectDoc;
  api: ReturnType<typeof browserApi>;
  /** Runs a write, then reads everything again; reads that started before it are dropped. */
  write: <T>(run: () => Promise<T>) => Promise<T>;
}

export const errorText = (copy: PrepCopy, error: unknown): string =>
  (error instanceof ApiError ? copy.errors[error.kind] : null) ?? copy.preparation.saveFailed;

export function shotsText(
  ctx: Pick<Ctx, 'copy' | 'locale'>,
  codes: readonly string[],
  total: number,
): string {
  const t = ctx.copy.preparation;
  const s: ShotsSummary = shotsSummary(codes, total);
  if (s.kind === 'none') return '—';
  if (s.kind === 'all') return t.allShots;
  if (s.kind === 'count') return plural(ctx.locale, t.shotCount, s.n);
  return s.codes.join(' · ');
}

const STATUS_ICON = {
  not_requested: { Icon: Circle, tone: 'text-warn' },
  requested: { Icon: Send, tone: 'text-info' },
  granted: { Icon: CircleCheck, tone: 'text-ok' },
  denied: { Icon: CircleX, tone: 'text-destructive' },
  not_needed: { Icon: Minus, tone: 'text-fg-muted' },
} as const;

export function StatusIcon({ status, className }: { status: string; className?: string }) {
  const { Icon, tone } = STATUS_ICON[status as PermitStatus] ?? STATUS_ICON.not_requested;
  return <Icon className={cn('size-4 shrink-0', tone, className)} aria-hidden="true" />;
}

/** The status of a row, changed where it is. A viewer reads it. */
export function StatusSelect({
  value,
  labels,
  label,
  disabled,
  onChange,
  className,
}: {
  value: string;
  labels: Record<string, string>;
  /** Accessible name: «Status of …». */
  label: string;
  disabled?: boolean;
  /** Absent: read-only. */
  onChange?: (status: PermitStatus) => void;
  className?: string;
}) {
  const text = labels[value] ?? value;
  const denied = value === 'denied';
  if (!onChange) {
    return (
      <span
        className={cn(
          'inline-flex h-10 items-center gap-2 text-sm whitespace-nowrap',
          denied && 'text-destructive font-medium',
          className,
        )}
      >
        <StatusIcon status={value} />
        {text}
      </span>
    );
  }
  return (
    <DropdownMenu>
      <DropdownMenuTrigger asChild>
        <button
          type="button"
          disabled={disabled}
          aria-label={`${label}: ${text}`}
          className={cn(
            'focus-visible:ring-accent hover:bg-surface-2 inline-flex h-10 min-w-0 items-center gap-2 rounded-md border px-3 text-sm whitespace-nowrap outline-none focus-visible:ring-2 disabled:opacity-50 pointer-coarse:min-h-11',
            denied ? 'border-destructive text-destructive font-medium' : 'border-control-border',
            className,
          )}
        >
          <StatusIcon status={value} />
          <span className="mr-auto truncate">{text}</span>
          <ChevronDown className="text-fg-muted size-4 shrink-0" aria-hidden="true" />
        </button>
      </DropdownMenuTrigger>
      <DropdownMenuContent align="end">
        {Object.entries(labels).map(([status, name]) => (
          <DropdownMenuItem
            key={status}
            className="pointer-coarse:h-11"
            onSelect={() => status !== value && onChange(status as PermitStatus)}
          >
            <StatusIcon status={status} />
            <span className="mr-auto">{name}</span>
            {status === value ? <Check aria-hidden="true" /> : null}
          </DropdownMenuItem>
        ))}
      </DropdownMenuContent>
    </DropdownMenu>
  );
}

/** One choice out of a few, all in sight: native radios, so arrows and screen readers just work. */
export function Segmented<T extends string>({
  legend,
  value,
  options,
  disabled,
  onChange,
}: {
  legend: string;
  value: T;
  options: { id: T; label: string }[];
  disabled?: boolean;
  onChange: (id: T) => void;
}) {
  const name = useId();
  return (
    <fieldset disabled={disabled} className="min-w-0">
      <legend className="text-fg-muted pb-1.5 text-sm">{legend}</legend>
      <div className="flex flex-wrap gap-1">
        {options.map((option) => (
          <label
            key={option.id}
            className={cn(
              'has-focus-visible:ring-accent inline-flex min-h-11 flex-auto cursor-pointer items-center justify-center rounded-md border px-3 text-center text-sm whitespace-nowrap has-focus-visible:ring-2 has-disabled:cursor-default',
              option.id === value
                ? 'border-accent bg-accent-soft font-medium'
                : 'border-border hover:bg-surface-2',
            )}
          >
            <input
              type="radio"
              className="sr-only"
              name={name}
              checked={option.id === value}
              onChange={() => onChange(option.id)}
            />
            {option.label}
          </label>
        ))}
      </div>
    </fieldset>
  );
}

/** Below `md`. Read at once, so a sheet opened on a phone never starts on the wrong side. */
export function usePhone(): boolean {
  const query = '(max-width: 767.98px)';
  const [phone, setPhone] = useState(
    () => typeof window !== 'undefined' && window.matchMedia(query).matches,
  );
  useEffect(() => {
    const media = window.matchMedia(query);
    const change = () => setPhone(media.matches);
    media.addEventListener('change', change);
    change();
    return () => media.removeEventListener('change', change);
  }, []);
  return phone;
}

/** The sheet of a row: from the right on a wide screen, from the bottom on a phone. */
export function SidePanel({
  title,
  status,
  menu,
  closeLabel,
  onClose,
  returnFocus,
  children,
}: {
  /** Accessible name of the sheet. */
  title: string;
  /** The saving line, at the top left. */
  status: ReactNode;
  menu?: ReactNode;
  closeLabel: string;
  onClose: () => void;
  /** Where the focus goes back to. */
  returnFocus: RefObject<HTMLElement | null>;
  children: ReactNode;
}) {
  const phone = usePhone();
  const content = useRef<HTMLDivElement>(null);
  return (
    <Sheet open onOpenChange={(open) => !open && onClose()}>
      <SheetContent
        ref={content}
        side={phone ? 'bottom' : 'right'}
        aria-describedby={undefined}
        tabIndex={-1}
        className="bg-surface text-fg overflow-y-auto overscroll-contain data-[side=right]:w-full data-[side=right]:max-w-[26rem]"
        onOpenAutoFocus={(event) => {
          // A field that asked for the focus keeps it; otherwise the sheet itself, not «…».
          event.preventDefault();
          const wanted = content.current?.querySelector<HTMLElement>('[data-autofocus]');
          (wanted ?? content.current)?.focus();
        }}
        onCloseAutoFocus={(event) => {
          event.preventDefault();
          returnFocus.current?.focus();
        }}
      >
        <div className="flex items-start gap-2 px-6 pt-4">
          <div className="min-w-0 flex-1 pt-2.5">{status}</div>
          {menu}
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="text-fg size-11"
            aria-label={closeLabel}
            onClick={onClose}
          >
            <X aria-hidden="true" />
          </Button>
        </div>
        <SheetTitle className="sr-only">{title}</SheetTitle>
        <div className="flex flex-col gap-4 px-6 pt-2 pb-[max(1.5rem,env(safe-area-inset-bottom))]">
          {children}
        </div>
      </SheetContent>
    </Sheet>
  );
}

export function ShotsField({
  ctx,
  label,
  value,
  onChange,
}: {
  ctx: Ctx;
  label: string;
  value: string[];
  onChange: (codes: string[]) => void;
}) {
  const t = ctx.copy.preparation.panel;
  const shots: Shot[] = ctx.doc.shots;
  const toggle = (code: string, on: boolean) =>
    onChange(
      // kept in shot order, whatever the order they were ticked in
      shots.map((s) => s.code).filter((c) => (c === code ? on : value.includes(c))),
    );
  return (
    <div>
      <p className="text-fg-muted pb-1.5 text-sm">{label}</p>
      <div className="flex flex-wrap gap-2">
        {value.map((code) => (
          <span
            key={code}
            className="bg-surface-2 data-mono inline-flex min-h-11 items-center gap-1 rounded-md pl-3 text-sm"
          >
            {code}
            {ctx.canEdit ? (
              <button
                type="button"
                aria-label={fmt(t.removeShot, { code })}
                className="focus-visible:ring-accent text-fg-muted hover:text-fg inline-flex size-11 items-center justify-center rounded-md outline-none focus-visible:ring-2"
                onClick={() => toggle(code, false)}
              >
                <X className="size-4" aria-hidden="true" />
              </button>
            ) : (
              <span className="pr-3" />
            )}
          </span>
        ))}
        {!ctx.canEdit && value.length === 0 ? <span className="text-fg-muted">—</span> : null}
        {ctx.canEdit ? (
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <Button type="button" variant="outline" className="min-h-11">
                <Plus aria-hidden="true" />
                {t.addShots}
              </Button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="start" className="max-h-[50dvh] max-w-80 overflow-y-auto">
              {shots.length === 0 ? <p className="text-fg-muted p-3">{t.noShots}</p> : null}
              {shots.map((shot) => (
                <DropdownMenuCheckboxItem
                  key={shot.code}
                  checked={value.includes(shot.code)}
                  onCheckedChange={(on) => toggle(shot.code, on === true)}
                  onSelect={(event) => event.preventDefault()}
                >
                  <span className="data-mono">{shot.code}</span>
                  <span className="text-fg-muted min-w-0 truncate">{shot.what}</span>
                </DropdownMenuCheckboxItem>
              ))}
            </DropdownMenuContent>
          </DropdownMenu>
        ) : null}
      </div>
    </div>
  );
}
