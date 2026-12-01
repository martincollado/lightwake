// SPDX-License-Identifier: AGPL-3.0-or-later
// Side card of Integraciones (E90a): this month's spend against the cap, and the way to change it
// (the cap itself lives in Gasto). Static: rendered by the page, no island.
import { Lock, SlidersHorizontal, Wallet } from 'lucide-react';
import type { FormatLocale } from '../../lib/format.ts';
import { buttonVariants } from '../ui/button.tsx';
import { CapBar, type MeterCopy } from './CapBar.tsx';
import { Panel } from './Panel.tsx';

export function SpendCapCard({
  spent,
  cap,
  isOwner,
  href,
  locale,
  copy,
}: {
  spent: number;
  cap: number | null;
  isOwner: boolean;
  href: string;
  locale: FormatLocale;
  copy: MeterCopy;
}) {
  return (
    <Panel
      title={copy.title}
      aside={<Wallet className="text-fg-muted size-[1.125rem]" aria-hidden="true" />}
    >
      <CapBar spent={spent} cap={cap} locale={locale} copy={copy} />
      {isOwner ? (
        <a href={href} className={`${buttonVariants({ variant: 'outline' })} mt-4 w-full`}>
          <SlidersHorizontal aria-hidden="true" />
          {cap === null ? copy.set : copy.change}
        </a>
      ) : (
        <p className="text-fg-muted mt-3 text-[0.8125rem]">{copy.ownerOnly}</p>
      )}
    </Panel>
  );
}

/** Side card of Integraciones: how keys are stored and what never starts without a yes. */
export function KeysStoreCard({
  title,
  body,
  body2,
}: {
  title: string;
  body: string;
  body2: string;
}) {
  return (
    <Panel title={title} aside={<Lock className="text-fg-muted size-4" aria-hidden="true" />}>
      <p className="text-fg-muted text-[0.8125rem] leading-snug">{body}</p>
      <p className="text-fg-muted mt-3 text-[0.8125rem] leading-snug">{body2}</p>
    </Panel>
  );
}
