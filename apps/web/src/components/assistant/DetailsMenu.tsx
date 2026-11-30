// SPDX-License-Identifier: AGPL-3.0-or-later
// The three dots of an answer and its «Detalles» (Pen E92c, E92d, M92d). Everyone in the project
// sees the specialist, the model, the tokens, the cost and the time; the trace id and the Lens link
// show only when the API sent them, which it does for the workspace owner alone. A model without a
// price says so in words and never shows a zero. On a phone the dialog is a sheet from the bottom.
import { Check, Copy as CopyIcon, ExternalLink, MoreHorizontal } from 'lucide-react';
import { useState } from 'react';
import { fmt, type Locale, type Messages } from '../../lib/i18n/index.ts';
import { cn } from '../../lib/utils.ts';
import { Dialog, DialogContent, DialogDescription, DialogTitle } from '../ui/dialog.tsx';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '../ui/dropdown-menu.tsx';
import type { Message, Specialist } from './assistantModel.ts';
import { useCopied } from './CodeBlock.tsx';
import { formatCost } from './chatFormat.ts';
import { detailsOf, safeUrl, shortTrace } from './details.ts';

export function DetailsMenu({
  message,
  specialist,
  copy,
  specialistName,
  locale,
  className,
}: {
  message: Message;
  specialist: Specialist;
  copy: Messages['quality']['details'];
  specialistName: string;
  locale: Locale;
  className?: string;
}) {
  const [open, setOpen] = useState(false);
  const [copied, doCopy] = useCopied();
  const d = detailsOf(message);
  const lens = safeUrl(d.lensUrl);
  const time = d.createdAt ? new Date(d.createdAt) : null;
  const when =
    time && !Number.isNaN(time.getTime())
      ? new Intl.DateTimeFormat(locale, {
          day: 'numeric',
          month: 'short',
          hour: '2-digit',
          minute: '2-digit',
        }).format(time)
      : null;

  const rows: { label: string; value: string; muted?: boolean }[] = [
    { label: copy.specialist, value: specialistName },
    { label: copy.model, value: d.model ?? copy.unknown, muted: d.model === null },
    {
      label: copy.tokens,
      value:
        d.tokens === null
          ? copy.unknown
          : fmt(copy.tokensValue, { n: d.tokens.toLocaleString(locale) }),
      muted: d.tokens === null,
    },
    {
      label: copy.cost,
      value: d.cost === null ? copy.noPrice : formatCost(d.cost, locale),
      muted: d.cost === null,
    },
    { label: copy.time, value: when ?? copy.unknown, muted: when === null },
  ];

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger asChild>
          <button
            type="button"
            aria-label={copy.menu}
            data-specialist={specialist}
            className={cn(
              'text-fg-muted hover:text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex size-7 items-center justify-center rounded-sm focus-visible:ring-2 focus-visible:outline-none',
              className,
            )}
          >
            <MoreHorizontal aria-hidden="true" className="size-4" />
          </button>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-40">
          <DropdownMenuItem onSelect={() => setOpen(true)}>{copy.open}</DropdownMenuItem>
        </DropdownMenuContent>
      </DropdownMenu>
      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          closeLabel={copy.close}
          className="max-w-sm p-5 max-sm:top-auto max-sm:bottom-0 max-sm:left-0 max-sm:w-full max-sm:max-w-none max-sm:translate-x-0 max-sm:translate-y-0 max-sm:rounded-b-none"
        >
          <DialogTitle className="text-base">{copy.title}</DialogTitle>
          <DialogDescription className="sr-only">{copy.title}</DialogDescription>
          <dl className="m-0 mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
            {rows.map((row) => (
              <div key={row.label} className="contents">
                <dt className="text-fg-muted">{row.label}</dt>
                <dd className={cn('data-mono m-0 text-right', row.muted && 'text-fg-muted')}>
                  {row.value}
                </dd>
              </div>
            ))}
            {d.traceId ? (
              <div className="contents">
                <dt className="text-fg-muted">{copy.trace}</dt>
                <dd className="data-mono m-0 flex items-center justify-end gap-1.5 text-right">
                  <span title={d.traceId}>{shortTrace(d.traceId)}</span>
                  <button
                    type="button"
                    aria-label={copied ? copy.copiedTrace : copy.copyTrace}
                    onClick={() => void doCopy(d.traceId ?? '')}
                    className="text-fg-muted hover:text-fg focus-visible:ring-accent rounded-sm focus-visible:ring-2 focus-visible:outline-none"
                  >
                    {copied ? (
                      <Check aria-hidden="true" className="size-3.5" />
                    ) : (
                      <CopyIcon aria-hidden="true" className="size-3.5" />
                    )}
                  </button>
                </dd>
              </div>
            ) : null}
          </dl>
          {lens ? (
            <div className="mt-4 space-y-1.5">
              <a
                href={lens}
                target="_blank"
                rel="noopener noreferrer"
                className="border-control-border hover:bg-surface-2 focus-visible:ring-accent flex h-9 items-center justify-center gap-2 rounded-md border text-sm font-medium focus-visible:ring-2 focus-visible:outline-none"
              >
                <ExternalLink aria-hidden="true" className="size-4" />
                {copy.lens}
              </a>
              <p className="text-fg-muted m-0 text-[0.6875rem]">{copy.lensNote}</p>
            </div>
          ) : null}
        </DialogContent>
      </Dialog>
    </>
  );
}
