// SPDX-License-Identifier: AGPL-3.0-or-later
// The one copy button: «Copiar» → «Copiado» with the icon turning into a check, and a visible way
// out when the browser will not copy. Pen: «00c · Botón copiar».
import { Check, Copy, type LucideIcon, TriangleAlert } from 'lucide-react';
import { type ComponentProps, useEffect, useRef, useState } from 'react';
import { copyText, selectForManualCopy } from '../../lib/clipboard.ts';
import { cn } from '../../lib/utils.ts';
import { Button } from './button.tsx';
import { Input } from './input.tsx';

type State = 'idle' | 'copied' | 'error';

/** How long each outcome stays; the failure stays longer because it asks for something. */
const RESET_MS = { copied: 2000, error: 4000 } as const;

const MOTION = 'transition-[opacity,scale,rotate] duration-200 motion-reduce:transition-none';

export type CopyButtonProps = Omit<ComponentProps<typeof Button>, 'value' | 'asChild'> & {
  /** A function when the text only exists in the browser (`window.location`). */
  value: string | (() => string);
  label: string;
  copiedLabel: string;
  failedLabel: string;
  /** The icon at rest (a link, a clipboard); the confirmation is always a check. */
  icon?: LucideIcon;
  iconClassName?: string;
  /** Only the icon on screen; the label becomes the accessible name. */
  iconOnly?: boolean;
  /** A bare `<button>` styled by `className` alone, for toolbars and table cells. */
  unstyled?: boolean;
  /** The element already showing the text: selected when copying fails. */
  source?: () => Element | null;
  /** For a text that is nowhere on screen: show it in a field when copying fails. */
  revealOnError?: boolean;
};

export function CopyButton({
  value,
  label,
  copiedLabel,
  failedLabel,
  icon: Icon = Copy,
  iconClassName = 'size-4',
  iconOnly = false,
  unstyled = false,
  source,
  revealOnError = false,
  variant = 'outline',
  size,
  className,
  onClick,
  ...props
}: CopyButtonProps) {
  const [state, setState] = useState<State>('idle');
  const [revealed, setRevealed] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout>>(undefined);
  useEffect(() => () => clearTimeout(timer.current), []);

  async function copy(button: HTMLElement) {
    const text = typeof value === 'function' ? value() : value;
    const next = (await copyText(text, button)) ? 'copied' : 'error';
    if (next === 'error') selectForManualCopy(source?.());
    setRevealed(next === 'error' && revealOnError ? text : null);
    setState(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => setState('idle'), RESET_MS[next]);
  }

  const current = state === 'copied' ? copiedLabel : state === 'error' ? failedLabel : label;
  const content = (
    <>
      <span
        aria-hidden="true"
        className="grid shrink-0 place-items-center *:col-start-1 *:row-start-1"
      >
        <Icon
          className={cn(
            MOTION,
            iconClassName,
            state === 'copied' && 'scale-50 -rotate-90 opacity-0',
            state === 'error' && 'opacity-0',
          )}
        />
        <Check
          className={cn(
            MOTION,
            iconClassName,
            // Green on a plain button; on a filled one it keeps the label's colour to stay legible.
            variant !== 'default' && 'text-ok',
            state !== 'copied' && 'scale-50 rotate-90 opacity-0',
          )}
        />
        <TriangleAlert
          className={cn(
            MOTION,
            iconClassName,
            'text-destructive',
            state !== 'error' && 'opacity-0',
          )}
        />
      </span>
      {iconOnly ? null : (
        // «Copiar» and «Copiado» share one cell, so confirming moves nothing. The failure is rare and
        // much longer: reserving its width would leave every button lopsided.
        <span className="grid justify-items-start *:col-start-1 *:row-start-1">
          <span className={cn(state !== 'idle' && 'invisible')}>{label}</span>
          <span className={cn(state !== 'copied' && 'invisible')}>{copiedLabel}</span>
          {state === 'error' ? <span>{failedLabel}</span> : null}
        </span>
      )}
    </>
  );
  const shared = {
    type: 'button' as const,
    'data-state': state,
    'aria-label': iconOnly ? current : undefined,
    ...props,
    onClick: (event: React.MouseEvent<HTMLButtonElement>) => {
      onClick?.(event);
      void copy(event.currentTarget);
    },
  };

  return (
    <>
      {unstyled ? (
        <button {...shared} className={className}>
          {content}
        </button>
      ) : (
        <Button {...shared} variant={variant} size={size} className={className}>
          {content}
        </Button>
      )}
      <span role="status" className="sr-only">
        {state === 'idle' ? '' : current}
      </span>
      {revealed !== null && (typeof value === 'function' || revealed === value) ? (
        <Input
          readOnly
          autoFocus
          aria-label={failedLabel}
          value={revealed}
          onFocus={(event) => event.currentTarget.select()}
          className="data-mono w-full min-w-0 basis-full"
        />
      ) : null}
    </>
  );
}
