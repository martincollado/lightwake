// SPDX-License-Identifier: AGPL-3.0-or-later
// A value the gateway's guardrail hid, drawn as a small chip with an eye-off icon and a word
// («email oculto», Pen E92e, M92c). It is a button, so it takes the focus: the explanation shows on
// hover, on focus and on tap (a tap outside closes it). Never colour alone: icon plus word.
import { EyeOff } from 'lucide-react';
import { Popover } from 'radix-ui';
import { useState } from 'react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import { type MaskKind, maskKind } from './masked.ts';

type Copy = Messages['quality']['masked'];

export function MaskedChip({ name, copy }: { name: string; copy: Copy }) {
  const kind: MaskKind = maskKind(name);
  const t = copy.kinds[kind];
  const [open, setOpen] = useState(false);
  const [pinned, setPinned] = useState(false);
  return (
    <Popover.Root
      open={open}
      onOpenChange={(next) => {
        setOpen(next);
        if (!next) setPinned(false);
      }}
    >
      <Popover.Trigger asChild>
        <button
          type="button"
          aria-label={fmt(copy.named, { what: t.what })}
          onMouseEnter={() => setOpen(true)}
          onMouseLeave={() => {
            if (!pinned) setOpen(false);
          }}
          onFocus={() => setOpen(true)}
          onBlur={() => {
            if (!pinned) setOpen(false);
          }}
          onClick={(event) => {
            // a tap or a click opens it and keeps it open (Radix would toggle it shut, as the
            // hover or the focus has already opened it)
            event.preventDefault();
            setPinned(true);
            setOpen(true);
          }}
          className="border-control-border bg-surface-2 text-fg-muted hover:text-fg focus-visible:ring-accent mx-0.5 inline-flex h-5 items-center gap-1 rounded-full border px-2 align-baseline text-[0.6875rem] leading-none focus-visible:ring-2 focus-visible:outline-none"
        >
          <EyeOff aria-hidden="true" className="size-3" />
          <span>{t.chip}</span>
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          side="top"
          align="start"
          sideOffset={6}
          onOpenAutoFocus={(event) => event.preventDefault()}
          className="border-border bg-surface text-fg z-50 w-64 rounded-md border p-3 text-xs shadow-[0_20px_60px_rgb(0_0_0/0.5)]"
        >
          <p className="m-0 mb-1 text-[0.8125rem] font-medium">{t.title}</p>
          <p className="text-fg-muted m-0">
            {kind === 'secret' ? copy.explainSecret : copy.explain}
          </p>
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
