// SPDX-License-Identifier: AGPL-3.0-or-later
// The connection indicator of the top bar (DESIGN.md §6f · E75): a pill with an icon AND text, never
// colour alone. Quiet (nothing drawn) while the socket has never worked.
import { CircleCheck, Loader, Lock, Radio, RotateCw, WifiOff } from 'lucide-react';
import { fmt, type Messages } from '../../lib/i18n/index.ts';
import type { ConnectionView } from '../../lib/liveConnection.ts';

const base =
  'label-mono inline-flex h-7 items-center gap-2 rounded-full border px-3 whitespace-nowrap';

/** The server stops counting at 999: it reads «999+». */
const MANY = 999;

function reconnectedText(changes: number | null, copy: Messages['live']['connection']): string {
  if (!changes) return copy.reconnected;
  if (changes === 1) return copy.reconnectedOne;
  return fmt(copy.reconnectedMany, { n: changes >= MANY ? `${MANY}+` : changes });
}

export default function ConnectionBadge({
  view,
  copy,
  onRetry,
}: {
  view: ConnectionView;
  copy: Messages['live']['connection'];
  onRetry: () => void;
}) {
  switch (view.kind) {
    case 'quiet':
      return null;
    case 'live':
      return (
        <span className={`${base} border-control-border`} role="status" data-kind="live">
          <Radio className="size-3.5" aria-hidden="true" />
          <span data-label>{fmt(copy.live, { n: view.people })}</span>
        </span>
      );
    case 'reconnecting':
      return (
        <span className={`${base} border-warn text-warn`} role="status" data-kind="reconnecting">
          <Loader className="size-3.5 motion-safe:animate-spin" aria-hidden="true" />
          {fmt(copy.reconnecting, { n: view.attempt })}
        </span>
      );
    case 'offline':
      return (
        <span
          className={`${base} border-destructive text-destructive pr-1`}
          role="alert"
          data-kind="offline"
        >
          <WifiOff className="size-3.5" aria-hidden="true" />
          {copy.offline}
          <button
            type="button"
            onClick={onRetry}
            className="border-control-border text-fg hover:bg-surface-2 focus-visible:ring-accent inline-flex h-5 items-center gap-1 rounded-md border px-2 text-[0.75rem] tracking-normal normal-case outline-none focus-visible:ring-2"
          >
            <RotateCw className="size-3" aria-hidden="true" />
            {copy.retry}
          </button>
        </span>
      );
    case 'reconnected':
      return (
        <span className={`${base} border-ok text-ok`} role="status" data-kind="reconnected">
          <CircleCheck className="size-3.5" aria-hidden="true" />
          {reconnectedText(view.changes, copy)}
        </span>
      );
    case 'denied':
      return (
        <span
          className={`${base} border-destructive text-destructive`}
          role="alert"
          data-kind="denied"
        >
          <Lock className="size-3.5" aria-hidden="true" />
          {copy.denied}
        </span>
      );
  }
}
